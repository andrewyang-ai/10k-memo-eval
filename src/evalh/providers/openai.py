"""Structured Responses API for use by the scripted judge."""
from openai import OpenAI


class Adapter:
    def __init__(self, key):
        self.client = OpenAI(api_key=key, max_retries=0)

    def prepare(self, cfg, system, context, task, schema, tools, limit):
        if tools:
            raise ValueError("Judge does not use tools")
        return {"model": cfg["model_id"], **cfg["params"], "store": False,
                "max_output_tokens": limit, "input": [{"role": "developer", "content": system},
                    {"role": "user", "content": context + "\n\n" + task}],
                "text": {"format": {"type": "json_schema", "name": "result",
                                    "strict": True, "schema": schema}}}

    def send(self, body):
        return self.client.responses.create(**body).model_dump(mode="json", exclude_none=True)

    def decode(self, raw):
        return "".join(part["text"] for item in raw["output"] if item["type"] == "message"
                       for part in item["content"] if part["type"] == "output_text"), []

    def usage(self, raw):
        u = raw["usage"]
        details = u["input_tokens_details"]
        cached, written = details["cached_tokens"], details.get("cache_write_tokens", 0)
        return {"input": u["input_tokens"] - cached - written, "cached_input": cached,
                "cache_write_30m": written, "output": u["output_tokens"]}
