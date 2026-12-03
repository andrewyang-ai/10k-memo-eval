import unittest
from evalh.docs import ROOT, Document, CLEAN
from evalh.tools import calculator, Toolbox


class CalculatorTests(unittest.TestCase):
    def test_nested_arithmetic(self):
        self.assertAlmostEqual(calculator("(356.45 - (6.074 + 35.174)) / -2"), -157.601)

    def test_invalid_input(self):
        for value in ["x", "True", "abs(1)", "2**50000", "1/0", "1e999", "(-1)**0.5"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculator(value)

    @unittest.skipUnless((ROOT / "extracted").is_dir(), "needs the filing texts in extracted/")
    def test_episode_boundaries(self):
        doc = Document.load(CLEAN[0])
        tools = Toolbox([doc])
        self.assertIn("35,174", tools.call("read_page", {"doc": doc.name, "page": 115}))
        self.assertIn("error", tools.call("read_page", {"doc": CLEAN[1], "page": 1}))
        for i in range(18):
            tools.call("calculator", {"expression": str(i)})
        self.assertEqual(tools.call("calculator", {"expression": "1"}), 1)
