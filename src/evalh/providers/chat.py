"""Shared OpenAI-compatible chat transport for Kimi and DeepSeek."""
import json
from openai import OpenAI


class ChatAdapter:
    def __init__(self, key, base_url):
        self.client = OpenAI(api_key=key, base_url=base_url, max_retries=0)

    def prepare(self, cfg, system, context, task, schema, tools, limit):
        params = dict(cfg["params"])
        extra = {"thinking": params.pop("thinking")} if "thinking" in params else {}
        output_instruction = ("After using the supplied tools, return your final answer as JSON matching this schema:"
                              if tools else "Return JSON matching this schema:")
        body = {"model": cfg["model_id"], "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": context + "\n\n" + task + "\n" + output_instruction + "\n"
             + json.dumps(schema)}], "max_tokens": limit, "response_format": {"type": "json_object"},
                **params}
        if extra:
            body["extra_body"] = extra
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": name, "description": name.replace("_", " "), "parameters": spec}}
                for name, spec in tools.items()]
        return body

    def send(self, body):
        return self.client.chat.completions.create(**body).model_dump(mode="json", exclude_none=True)

    def decode(self, raw):
        msg = raw["choices"][0]["message"]
        return msg.get("content", ""), [(c["id"], c["function"]["name"],
                                         json.loads(c["function"]["arguments"]))
                                        for c in msg.get("tool_calls", [])]

    def usage(self, raw):
        u = raw["usage"]
        cached = u.get("prompt_cache_hit_tokens", u.get("cached_tokens",
                       u.get("prompt_tokens_details", {}).get("cached_tokens", 0)))
        return {"input": u["prompt_tokens"] - cached, "cached_input": cached,
                "output": u["completion_tokens"]}

    def advance(self, body, raw, results):
        body["messages"].append(raw["choices"][0]["message"])
        for call_id, _, value in results:
            body["messages"].append({"role": "tool", "tool_call_id": call_id, "content": value})
