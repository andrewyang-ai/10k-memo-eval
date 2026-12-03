from .chat import ChatAdapter


class Adapter(ChatAdapter):
    def __init__(self, key):
        super().__init__(key, "https://api.moonshot.ai/v1")

    def prepare(self, cfg, system, context, task, schema, tools, limit):
        body = super().prepare(cfg, system, context, task, schema, tools, limit)
        if tools:
            body.pop("response_format")
        return body

    def usage(self, raw):
        counts = super().usage(raw)
        written = raw["usage"].get("prompt_tokens_details", {}).get("cache_write_tokens", 0)
        counts["input"] -= written
        counts["cache_write_5m"] = written
        return counts
