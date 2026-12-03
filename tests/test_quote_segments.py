import unittest
from evalh.judge import aggregate,quote_matches


class QuoteSegmentsTest(unittest.TestCase):
    def test_separated_rows(self):
        source="Revenue 400. Operating expense was 100. Net income 60."
        for separator in ("\n","...","…"):
            self.assertTrue(quote_matches("Revenue 400."+separator+"Net income 60.",source))
            self.assertFalse(quote_matches("Revenue 400."+separator+"Sales doubled overnight",source))

    def test_empty_and_j3_unchanged(self):
        self.assertFalse(quote_matches("...\n …", "anything"))
        entry=dict(driver="costs",reasoning="test",evidence_quote="Revenue rose\nExpenses fell",verdict="YES")
        self.assertIsNone(aggregate("J3",{"drivers":[entry]},"Revenue rose while gross margin was stable. Expenses fell",[])["outcome"])

    def test_semicolon_rows(self):
        self.assertTrue(quote_matches("Revenue 400; Net income 60","Revenue 400\nTaxes 12\nNet income 60"))
        self.assertFalse(quote_matches("Revenue 400; invented row","Revenue 400\nTaxes 12\nNet income 60"))

    def test_running_furniture(self):
        source="[PAGE 10]\nTable of Contents\nour strategic\n[PAGE 11]\n58\n[PAGE 12]\nTable of Contents\ndecision to reduce marketing"
        self.assertTrue(quote_matches("our strategic decision to reduce marketing",source))
        self.assertFalse(quote_matches("our strategic acquisition of a competitor",source))

    def test_historical_j1_repair_reuses_the_same_response(self):
        from evalh.ergo_history import segmented_match
        source="Revenue 100\nSeveral intervening rows of other expenses\nOperating income 10"
        row=dict(claim="Income was 10",reasoning="test",verdict="YES",
                 evidence_quote="Revenue 100; Operating income 10")
        response={"claims":[row]}
        self.assertIsNone(aggregate("J1",response,source,[],matcher=segmented_match)["outcome"])
        self.assertEqual(aggregate("J1",response,source,[])["outcome"],"pass")
