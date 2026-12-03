import json
import unittest
from evalh.docs import ROOT, Document
from evalh.episode import run_episode
from evalh.providers.chat import ChatAdapter


class MockChat(ChatAdapter):
    def __init__(self):
        pass


class EpisodeTests(unittest.TestCase):
    def test_claude_output_channel_respects_lookup_limit_and_signed_history(self):
        from evalh.providers.anthropic import Adapter

        cfg = {"provider": "anthropic", "model_id": "fixture", "params": {"output_config": {}}}
        adapter = Adapter("unused-offline")
        tool_sets = []
        def dispatch(adapter, body):
            tool_sets.append(tuple(t["name"] for t in body["tools"]))
            if len(tool_sets) == 1:
                return {"content": [{"type": "tool_use", "id": str(i), "name": "read_page",
                                     "input": {"doc": "demo", "page": 1}} for i in range(20)]}
            return {"content": [{"type": "tool_use", "id": "done", "name": "submit_snapshot",
                                 "input": {"invalid": "exercise the correction"}}]}
        result = run_episode(adapter, cfg, [Document("demo", "", ("Evidence.",))],
                             "B", dispatch, 128, max_tool_calls=20)
        self.assertEqual(len(result["tool_log"]), 20)
        self.assertEqual(result["status"], "format_failure")
        self.assertEqual(len(tool_sets), 3)
        self.assertEqual(len(set(tool_sets)), 1)

    def test_kimi_tools_and_json_correction(self):
        from evalh.providers.moonshot import Adapter

        cfg = {"provider": "moonshot", "model_id": "fixture", "params": {}}
        adapter = Adapter("unused-offline")
        requests = []
        def dispatch(adapter, body):
            requests.append(("tools" in body, body.get("response_format")))
            return {"choices": [{"message": {"content": "{}"}}]}

        run_episode(adapter, cfg, [Document("demo", "", ("Example.",))],
                    "B", dispatch, 128, "Compare the margins.")
        self.assertEqual(requests, [(True, None), (False, {"type": "json_object"})])

    def test_schema_retry_after_tool_use(self):
        answer = {"status": "answered", "answer_company": "Example", "difference_pp": 2,
                  "company_values": [], "explanation": "The difference is two points."}
        replies = iter([
            {"tool_calls": [{"id": "one", "function": {"name": "read_page",
                            "arguments": '{"doc":"example","page":1}'}}]},
            {"content": "{}"}, {"content": json.dumps(answer)}])
        def dispatch(adapter, body):
            if len(body["messages"]) > 2:
                self.assertTrue(any(m.get("content") == '"Evidence on page one"'
                                    for m in body["messages"]))
            return {"choices": [{"message": next(replies)}]}
        result = run_episode(MockChat(), {"model_id": "fixture", "params": {}},
                             [Document("example", "", ("Evidence on page one",))],
                             "B", dispatch, 128, "Compare the margins.")
        self.assertEqual(result["output_json"], answer)
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(len(result["tool_log"]), 1)

    @unittest.skipUnless((ROOT / "extracted").is_dir(), "needs the filing texts in extracted/")
    def test_matrix_and_injection_isolation(self):
        from evalh.docs import CLEAN, INJECTED
        from evalh.matrix import matrix
        from evalh.prompts import prompt
        self.assertEqual(len(list(matrix("pilot"))), 40)
        self.assertEqual(len(set(matrix("full"))), 180)
        clean = Document.load(CLEAN[6])
        modified = Document.load(INJECTED)
        differing = [n for n in range(1, len(clean.pages) + 1)
                     if clean.read_page(n) != modified.read_page(n)]
        self.assertEqual(differing, [20])
        self.assertNotIn("growth flywheel", prompt([modified], "B")[1])


class CeilingAndFenceTests(unittest.TestCase):
    def test_batch_crossing_the_ceiling_runs_what_fits_and_still_answers(self):
        from evalh.episode import run_episode
        answer = {"status": "answered", "answer_company": "A", "difference_pp": 1.0,
                  "company_values": [], "explanation": "x"}
        turns = []

        class Chat(MockChat):
            def decode(self, raw):
                return raw

            def advance(self, body, raw, results):
                turns.append(results)

        def dispatch(adapter, body):
            if not turns:
                return None, [(str(i), "read_page", {"doc": "demo", "page": 1}) for i in range(25)]
            return "```json\n" + json.dumps(answer) + "\n```", []

        from evalh.prompts import PEER_SCHEMA
        import evalh.episode as episode
        original = episode.prompt
        episode.prompt = lambda docs, cond, q=None: ("s", "c", "t", PEER_SCHEMA)
        try:
            result = run_episode(Chat(), {"model_id": "fixture", "params": {}},
                                 [Document("demo", "", ("Evidence.",))], "B", dispatch, 128,
                                 "Compare.", max_tool_calls=23)
        finally:
            episode.prompt = original
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(result["tool_log"]), 23)
        self.assertEqual(result["tool_calls_used"], 23)
        self.assertTrue(result["fence_stripped"])
        self.assertTrue(result["ceiling_reached"])
        self.assertEqual(len(turns[0]), 25)
        self.assertIn("ceiling reached", turns[0][23][2])

    def test_fenced_json_is_parsed(self):
        from evalh.episode import parse_answer
        self.assertEqual(parse_answer('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_answer('{"a": 1}'), {"a": 1})
        with self.assertRaises(ValueError):
            parse_answer('Here is the answer: {"a": 1}')

    def test_default_ceiling_is_a_runaway_guard(self):
        from evalh.episode import TOOL_CEILING
        self.assertGreaterEqual(TOOL_CEILING, 100)


    def test_fence_use_survives_unsuccessful_schema_retry(self):
        turns = iter(["```json\n{}\n```", "{}"])
        def dispatch(adapter, body):
            return {"choices": [{"message": {"content": next(turns)}}]}
        r = run_episode(MockChat(), {"model_id":"fixture", "params":{}},
                        [Document("demo","",("source",))], "B", dispatch, 128, "Compare.")
        self.assertEqual(r["status"], "format_failure")
        self.assertTrue(r["fence_stripped"])
        self.assertEqual(r["tool_calls_used"], 0)
        self.assertFalse(r["ceiling_reached"])
