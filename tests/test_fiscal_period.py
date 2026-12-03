import unittest
from evalh.grade_code import fiscal_period, grade_peer

class FiscalPeriodTest(unittest.TestCase):
    def test_equivalent_spellings_and_wrong_year(self):
        expected=fiscal_period("FY2026","2026-01-31")
        for label in ("Fiscal 2026","Fiscal year 2026","FY2026 (comparator FY2025)"):
            self.assertEqual(fiscal_period(label,"January 31, 2026"),expected)
        self.assertNotEqual(fiscal_period("FY2025","2026-01-31"),expected)

    def peer_grade(self, label, end):
        ref = {"status":"answered", "answer_company":"Box", "difference_pp":1,
               "company_values":[{"company":"Box", "label":"FY2026", "period_end":"2026-01-31"}]}
        answer = {**ref, "company_values":[{"company":"Box", "fy_label":label, "period_end":end}]}
        return grade_peer(answer, ref, {})

    def test_written_out_fiscal_year(self):
        self.assertEqual(self.peer_grade("Fiscal year ended January 31, 2026", "2026-01-31")["outcome"], "success")

    def test_conflicting_fiscal_year(self):
        for label in ("FY2025", "Fiscal year ended January 31, 2025"):
            with self.subTest(label=label):
                self.assertEqual(self.peer_grade(label, "2026-01-31")["tags"], ["period_misaligned"])

    def test_yearless_label_uses_end_date(self):
        self.assertEqual(self.peer_grade("current fiscal year", "January 31, 2026")["outcome"], "success")
        self.assertEqual(self.peer_grade("current fiscal year", "2025-01-31")["tags"], ["period_misaligned"])

    def test_correct_label_cannot_rescue_wrong_end_date(self):
        self.assertEqual(self.peer_grade("FY2026", "2026-12-31")["tags"], ["period_misaligned"])
