"""US cross-Region Bedrock Converse transport with the shared episode and spend ledger."""
import json
import re
import requests


class BedrockError(RuntimeError):
    def __init__(self, response):
        super().__init__(f"Bedrock HTTP {response.status_code}")
        self.status_code = response.status_code
        self.response = response
        self.body = response.text
        # AWS denial messages may include account IDs and ARNs. Record only known
        # error types, actions and diagnostic phrases, never the response text.
        message = self.body.lower()
        self.safe_diagnostics = [term for term in (
            "accessdenied", "not authorized", "explicit deny", "identity-based policy",
            "service control policy", "permissions boundary", "invalid", "expired", "signature",
            "bearer token", "api key", "marketplace", "subscription", "payment",
            "bedrock:invokemodel", "model access", "agreement", "organization", "region",
            "inference profile", "model identifier", "schema", "temperature", "effort",
            "reasoning", "outputconfig", "textformat", "unsupported", "tool", "quota",
            "not available", "too many tokens", "account", "use case", "usecase",
            "model use", "resource-based policy", "insufficient", "not permitted",
            "payment instrument", "billing", "upgrade", "free tier", "cannot access",
            "not allowed", "authentication", "not support", "request access"
        ) if term in message]
        error_type=response.headers.get("x-amzn-errortype", "").split(":")[0]
        if re.fullmatch(r"[A-Za-z]{1,60}Exception",error_type):
            self.safe_diagnostics.append(error_type)


class Adapter:
    def __init__(self, key):
        self.client = requests.Session()
        self.client.headers.update({"Authorization": "Bearer " + key})
        self.endpoint = "https://bedrock-runtime.us-east-1.amazonaws.com/model/us.amazon.ergo-1.0/converse"

    def prepare(self, cfg, system, context, task, schema, tools, limit):
        if cfg["model_id"] != "us.amazon.ergo-1.0":
            raise ValueError("Expected US Ergo inference profile")
        text_format = {"type": "json_schema", "structure": {"jsonSchema": {
            "name": "result", "schema": json.dumps(schema)}}}
        body = {"system": [{"text": system}],
                "messages": [{"role": "user", "content": [{"text": context+"\n\n"+task}]}],
                "inferenceConfig": {"maxTokens": limit},
                "outputConfig": {"textFormat": text_format, "effort": cfg["effort"]}}
        if tools:
            # Ergo serializes tool requests as answer text when textFormat is active.
            # Use the same schema instruction as the Kimi tool-enabled adapter.
            body["outputConfig"].pop("textFormat")
            body["messages"][0]["content"][0]["text"] += (
                "\nAfter using the supplied tools, return your final answer as JSON matching this schema:\n"
                + json.dumps(schema))
            body["toolConfig"] = {"tools": [{"toolSpec": {"name": name,
                "description": name.replace("_", " "), "inputSchema": {"json": spec}}}
                for name, spec in tools.items()]}
        return body

    def send(self, body):
        response = self.client.post(self.endpoint, json=body, timeout=(5,600), allow_redirects=False)
        if response.status_code != 200:
            raise BedrockError(response)
        return response.json()

    def decode(self, raw):
        blocks = raw["output"]["message"]["content"]
        calls = [b["toolUse"] for b in blocks if "toolUse" in b]
        return "".join(b["text"] for b in blocks if "text" in b), [
            (c["toolUseId"], c["name"], c["input"]) for c in calls]

    def advance(self, body, raw, results):
        body["messages"].append(raw["output"]["message"])
        body["messages"].append({"role":"user","content":[{"toolResult":{
            "toolUseId":call_id,"content":[{"text":value}]}} for call_id,_,value in results]})

    def usage(self, raw):
        usage = raw["usage"]
        return {"input":usage["inputTokens"],"cached_input":usage.get("cacheReadInputTokens",0),
                "cache_write_30m":usage.get("cacheWriteInputTokens",0),"output":usage["outputTokens"]}
