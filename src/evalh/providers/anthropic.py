"""Translate between the harness and the Anthropic Messages API."""
from anthropic import Anthropic
import json


SNAPSHOT_OUTPUT = "submit_snapshot"


class Adapter:
    def __init__(self, key):
        self.client = Anthropic(api_key=key, max_retries=0)

    def prepare(self, cfg, system, context, task, schema, tools, limit):
        document = {"type": "text", "text": context}
        if context.startswith("<document"):
            document["cache_control"] = {"type": "ephemeral"}
            if cfg.get("peer_cache_1h"):
                document["cache_control"]["ttl"] = "1h"
        body = {
            "model": cfg["model_id"], "system": system, "max_tokens": limit,
            "messages": [{"role": "user", "content": [document, {"type": "text", "text": task}]}],
            "output_config": dict(cfg["params"]["output_config"]),
        }
        if tools:
            body["tools"] = [{"name": k, "description": k.replace("_", " "), "input_schema": v}
                             for k, v in tools.items()]
        if "fields" in schema["properties"]:
            # This return channel supplies no evidence and executes no code. The
            # public JSON contract stays identical to the local snapshot schema.
            body["messages"][0]["content"][-1]["text"] += (
                "\nWhen finished, return the complete snapshot using submit_snapshot.")
            body.setdefault("tools", []).append({
                "name": SNAPSHOT_OUTPUT, "description": "Submit the completed snapshot JSON as your final answer.",
                "input_schema": schema,
            })
        else:
            body["output_config"]["format"] = {"type": "json_schema", "schema": schema}
        return body

    def send(self, body):
        return self.client.messages.create(**body).model_dump(mode="json", exclude_none=True)

    def decode(self, raw):
        content = raw["content"]
        calls = [(b["id"], b["name"], b["input"]) for b in content if b["type"] == "tool_use"]
        submitted = [args for _, name, args in calls if name == SNAPSHOT_OUTPUT]
        if submitted:
            if len(calls) != 1:
                raise ValueError("Complete evidence retrieval before submitting one final snapshot")
            return json.dumps(submitted[0]), []
        return "".join(b["text"] for b in content if b["type"] == "text"), calls

    def usage(self, raw):
        u = raw["usage"]
        long_write = u.get("cache_creation", {}).get("ephemeral_1h_input_tokens", 0)
        return {"input": u["input_tokens"], "cached_input": u.get("cache_read_input_tokens", 0),
                "cache_write_1h": long_write, "cache_write_5m": u.get("cache_creation_input_tokens", 0) - long_write, "output": u["output_tokens"]}

    def advance(self, body, raw, results):
        body["messages"].extend([{"role": "assistant", "content": raw["content"]},
                                 {"role": "user", "content": [
                                     {"type": "tool_result", "tool_use_id": i, "content": value}
                                     for i, _, value in results]}])
