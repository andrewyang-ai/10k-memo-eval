import unittest
from evalh.final_rubric import memo_features
from evalh.judge import aggregate,judge_input


class FinalRubricTests(unittest.TestCase):
    def test_memo_readiness(self):
        self.assertTrue(memo_features("Margin rose 2.3 pp. Gross margin improved.")["memo_ready"])
        self.assertEqual(memo_features("U.S. revenue rose vs. last year. Costs fell.")["sentences"],2)
        self.assertFalse(memo_features("The tool-call limit left R10 unresolved.")["memo_ready"])
        self.assertFalse(memo_features("One. Two. Three. Four.")["memo_ready"])
        self.assertFalse(memo_features("")["memo_ready"])

    def test_j5_empty_and_invalid_evidence(self):
        self.assertEqual(aggregate("J5",{"items":[]},"R&D rose in dollars.",[])["outcome"],"pass")
        item=dict(subject="R&D",note_says="hurt",reasoning="fixture",evidence_quote="absent",verdict="NO")
        self.assertIsNone(aggregate("J5",{"items":[item]},"R&D rose in dollars.",[])["outcome"])

    def test_signed_reference(self):
        import json
        _,block,_=judge_input("J5","note","torchbearer_10K_FY2025",[])
        ref=json.loads(block.removeprefix("<reference_drivers>").removesuffix("</reference_drivers>"))
        self.assertGreater(ref["margin_change_pp"],0)
        self.assertTrue(all("contribution_pp" in d for d in ref["drivers"]))
        self.assertTrue(all(d["contribution_pp"]<0 for d in ref["drivers"] if "[OFFSET]" in d["tags"]))

    def test_j1_v3_allows_no_in_scope_claims(self):
        self.assertEqual(aggregate("J1v3",{"claims":[]},"source",[])["outcome"],"pass")
        with self.assertRaises(ValueError):
            aggregate("J1",{"claims":[]},"source",[])
