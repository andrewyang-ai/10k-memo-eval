"""A provider-independent episode; dispatch owns request logging, retries and billing."""
import json
import re
from pathlib import Path
from jsonschema import validate, ValidationError
from .prompts import prompt, TOOL_SCHEMAS
from .tools import Toolbox


def _configured_ceiling():
    """Runaway guard for condition B. It is not a research limit (DECISIONS §18)."""
    path = Path(__file__).resolve().parents[2] / "config" / "run.yaml"
    match = re.search(r"^max_tool_calls:\s*(\d+)", path.read_text(), re.M) if path.exists() else None
    return int(match.group(1)) if match else 200


TOOL_CEILING = _configured_ceiling()
FENCE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.S)


def parse_answer(text, telemetry=None):
    """Parse the final JSON, tolerating a Markdown code fence around it. Validation stays strict."""
    match = FENCE.match(text or "")
    if match and telemetry is not None:
        telemetry["fence_stripped"] = True
    return json.loads(match.group(1) if match else text)


def validate_answer(answer, schema):
    validate(answer, schema)
    for field, item in answer.get("fields", {}).items():
        if (item["value"] is None) != (item["status"] == "not_disclosed"):
            raise ValueError(f"{field}: value must be null exactly when status is not_disclosed")


def final_answer_only(body, cfg, schema=None):
    if cfg.get("provider") == "anthropic":
        # Signed thinking history is bound to the original tool definitions.
        # Keep them intact and enforce the limit before executing a request.
        return
    body.pop("tools", None)
    if cfg.get("provider") == "bedrock":
        # Converse validates historical toolUse/toolResult against toolConfig.
        body["outputConfig"]["textFormat"]={"type":"json_schema","structure":{"jsonSchema":{
            "name":"result","schema":json.dumps(schema)}}}
    if cfg.get("provider") == "moonshot":
        body["response_format"] = {"type": "json_object"}


def run_episode(adapter, cfg, documents, condition, dispatch, limit, peer_question=None,
                max_tool_calls=None, telemetry=None):
    ceiling = TOOL_CEILING if max_tool_calls is None else max_tool_calls
    system, context, task, schema = prompt(documents, condition, peer_question)
    toolbox = Toolbox(documents)
    if telemetry is None:
        telemetry = {}
    telemetry.update(tool_calls_used=0, fence_stripped=False, ceiling_reached=False)
    body = adapter.prepare(cfg, system, context, task, schema,
                           TOOL_SCHEMAS if condition == "B" else {}, limit)
    invalid_output = None
    calls = 0
    while True:
        raw = dispatch(adapter, body)
        calls += 1
        try:
            answer_text, requests = adapter.decode(raw)
            if requests:
                if invalid_output is not None or condition != "B" or len(toolbox.log) >= ceiling:
                    raise ValueError("Exceeded available tool calls")
                # A batch that crosses the ceiling runs the calls that fit; the rest get a notice,
                # because every requested call needs a result in the provider's history.
                room = ceiling - len(toolbox.log)
                results = [(call_id, name, json.dumps(toolbox.call(name, arguments)) if i < room else
                            json.dumps({"error": "Tool-call ceiling reached. Return the final JSON now."}))
                           for i, (call_id, name, arguments) in enumerate(requests)]
                telemetry.update(tool_calls_used=len(toolbox.log), ceiling_reached=len(toolbox.log) >= ceiling)
                adapter.advance(body, raw, results)
                if len(toolbox.log) >= ceiling:
                    notice = f"The {ceiling} evidence-tool calls are complete. Return the final JSON now."
                    final_answer_only(body, cfg, schema)
                    if cfg.get("provider") == "bedrock":
                        body["messages"][-1]["content"].append({"text": notice})
                    if cfg.get("provider") == "anthropic":
                        body["messages"][-1]["content"].append({"type": "text", "text": notice})
                continue
            answer = parse_answer(answer_text, telemetry) if condition == "B" else json.loads(answer_text)
            validate_answer(answer, schema)
            return {"output_json": answer, "status": "answered", "attempts": calls,
                    "invalid_output_before_retry": invalid_output, "tool_log": toolbox.log, **telemetry}
        except (ValueError, ValidationError, KeyError, TypeError) as exc:
            if invalid_output is not None:
                return {"output_json": None, "status": "format_failure", "attempts": calls,
                        "invalid_output_before_retry": invalid_output, "tool_log": toolbox.log, **telemetry}
            invalid_output = raw
            message = exc.message if isinstance(exc, ValidationError) else str(exc)
            correction = "Return the corrected final JSON. Validation error: " + message[:1600]
            # Preserve tool evidence from this episode for the correction attempt.
            # Provider history already includes all earlier tool calls and results.
            if "messages" in body:
                body["messages"].append({"role": "user", "content": (
                    [{"text": correction}] if cfg.get("provider")=="bedrock" else correction)})
            elif "input" in body:
                body["input"].append({"type": "user_input", "content": [
                    {"type": "text", "text": correction}]})
            final_answer_only(body, cfg, schema)
