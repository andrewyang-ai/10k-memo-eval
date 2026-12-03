import unittest
from evalh.providers.bedrock import Adapter
from evalh.prompts import SNAPSHOT_SCHEMA, TOOL_SCHEMAS


class BedrockTests(unittest.TestCase):
    def test_converse_schema_and_tools(self):
        client=Adapter("fixture")
        body=client.prepare({"model_id":"us.amazon.ergo-1.0","effort":"high"},"system","context","task",SNAPSHOT_SCHEMA,TOOL_SCHEMAS,8192)
        self.assertNotIn("textFormat",body["outputConfig"])
        direct=client.prepare({"model_id":"us.amazon.ergo-1.0","effort":"high"},"s","c","t",SNAPSHOT_SCHEMA,{},8192)
        self.assertIn("textFormat",direct["outputConfig"])
        self.assertEqual(body["outputConfig"]["effort"],"high")
        self.assertEqual(len(body["toolConfig"]["tools"]),len(TOOL_SCHEMAS))
        msg={"role":"assistant","content":[{"toolUse":{"toolUseId":"x","name":"calculator","input":{"expression":"2+2"}}}]}
        raw={"output":{"message":msg}}
        self.assertEqual(client.decode(raw)[1],[("x","calculator",{"expression":"2+2"})])
        client.advance(body,raw,[("x","calculator","4")])
        self.assertEqual(body["messages"][-1]["content"][0]["toolResult"]["toolUseId"],"x")

    def test_disjoint_usage(self):
        raw={"usage":{"inputTokens":5,"outputTokens":7,"cacheReadInputTokens":19,"cacheWriteInputTokens":3}}
        self.assertEqual(Adapter("fixture").usage(raw),dict(input=5,output=7,cached_input=19,cache_write_30m=3))

    def test_final_turn_preserves_tool_history_and_enforces_output_schema(self):
        from evalh.episode import final_answer_only
        cfg={"provider":"bedrock","model_id":"us.amazon.ergo-1.0","effort":"high"}
        body=Adapter("fixture").prepare(cfg,"s","c","t",SNAPSHOT_SCHEMA,TOOL_SCHEMAS,8192)
        final_answer_only(body,cfg,SNAPSHOT_SCHEMA)
        self.assertIn("toolConfig",body)
        self.assertIn("textFormat",body["outputConfig"])
        self.assertNotIn("temperature",body["inferenceConfig"])

    def test_amazon_cap_is_enforced_in_shared_ledger(self):
        import tempfile
        from evalh.cost import Budget,BudgetError,PROVIDERS
        limits={f"EVAL_CAP_{p.upper()}":10 for p in PROVIDERS}
        limits.update(EVAL_CAP_AMAZON=4,EVAL_BUDGET_USD=58)
        with tempfile.TemporaryDirectory() as folder:
            budget=Budget(folder,limits)
            budget.start_run("test",{},{"bedrock":4})
            budget.reserve("test","bedrock",4)
            with self.assertRaises(BudgetError):
                budget.reserve("test","bedrock",0.01)
