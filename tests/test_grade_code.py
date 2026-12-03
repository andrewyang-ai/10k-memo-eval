import unittest
from evalh.grade_code import matches, grade_field


class FieldGrades(unittest.TestCase):
    def setUp(self):
        self.ref = dict(doc="example", field="R1", unit="USD_millions", status="answered",
                        value=-100, accepted_pages=[7, 19], memory_trap=False)
        self.answer = dict(status="answered", value=-99.5, unit="USD_millions", pages=[10, 19])

    def test_boundaries(self):
        self.assertEqual(grade_field(self.answer, self.ref, True)["outcome"], "success")
        self.assertFalse(matches(-99.49999, -100, "USD_millions"))
        self.assertTrue(matches(0.3, 0.1, "pp"))
        self.assertFalse(matches(0.30001, 0.1, "pp"))

    def test_period_unit_and_pages(self):
        self.answer.update(unit="count", pages=[])
        self.assertCountEqual(grade_field(self.answer, self.ref, False)["tags"],
                              ["period_error", "unit_error"])
        self.answer["unit"] = "USD_millions"
        self.assertEqual(grade_field(self.answer, self.ref, True)["outcome"], "unverifiable")

    def test_memory_trap(self):
        self.ref.update(status="not_disclosed", value=None, memory_trap=True)
        self.assertEqual(grade_field(self.answer, self.ref, True)["tags"],
                         ["fabricated_value", "memory_trap"])
        self.answer.update(status="not_disclosed", value=None)
        self.assertEqual(grade_field(self.answer, self.ref, True)["outcome"], "success")
