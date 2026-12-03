"""Gemini Interactions API with local, stateless tool history."""
from google import genai
from google.genai import types


class Adapter:
    def __init__(self, key):
        self.client = genai.Client(api_key=key, http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1)))

    def prepare(self, cfg, system, context, task, schema, tools, limit):
        body = {"model": cfg["model_id"], "system_instruction": system, "store": False,
                "input": [{"type": "user_input", "content": [
                    {"type": "text", "text": context + "\n\n" + task}]}],
                "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
                "generation_config": {"thinking_level": cfg["thinking_level"], "max_output_tokens": limit}}
        if tools:
            body["tools"] = [{"type": "function", "name": k, "description": k.replace("_", " "),
                              "parameters": v} for k, v in tools.items()]
        return body

    def send(self, body):
        res = self.client.interactions.create(**body, automatic_continuation=False)
        return res.model_dump(mode="json", exclude_none=True, by_alias=True)

    def decode(self, raw):
        steps = raw.get("steps", [])
        calls = [(s["id"], s["name"], s["arguments"]) for s in steps if s["type"] == "function_call"]
        text = "".join(c["text"] for s in steps if s["type"] == "model_output"
                       for c in s.get("content", []) if c["type"] == "text")
        return raw.get("output_text") or text, calls

    def usage(self, raw):
        u = raw["usage"]
        cached = u.get("total_cached_tokens", 0)
        return {"input": u["total_input_tokens"] - cached, "cached_input": cached,
                "output": u["total_output_tokens"] + u.get("total_thought_tokens", 0)}

    def advance(self, body, raw, results):
        body["input"].extend(raw["steps"])
        body["input"].extend({"type": "function_result", "name": name, "call_id": i, "result": value}
                             for i, name, value in results)
