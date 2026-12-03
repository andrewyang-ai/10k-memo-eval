import tempfile
import unittest
from decimal import Decimal
from evalh.cost import Budget, BudgetError, PROVIDERS, cost_usd


class SpendTests(unittest.TestCase):
    def test_cross_run_and_provider_caps(self):
        with tempfile.TemporaryDirectory() as folder:
            limits = {f"EVAL_CAP_{p.upper()}": 18 for p in PROVIDERS}
            limits["EVAL_BUDGET_USD"] = 30
            ledger = Budget(folder, limits)
            ledger.start_run("pilot", {}, {"google": 12})
            receipt = ledger.reserve("pilot", "google", 12)
            second = Budget(folder, limits)
            with self.assertRaises(BudgetError):
                second.preflight({"google": 7})
            second.settle("pilot", receipt, 10)
            second.settle("pilot", receipt, 10)
            ledger.start_run("full", {}, {"anthropic": 18})
            ledger.reserve("full", "anthropic", 18)
            with self.assertRaises(BudgetError):
                second.reserve("full", "openai", 3)
            second.reserve("full", "openai", 2)

    def test_token_buckets(self):
        self.assertEqual(cost_usd({"input": 1000, "cached_input": 500, "output": 20},
                                  {"input": 2, "cached_input": .1, "output": 10}),
                         Decimal("0.00225"))

    def test_project_ceiling_with_higher_environment_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            limits = {f"EVAL_CAP_{p.upper()}": 100 for p in PROVIDERS}
            ledger = Budget(folder, {**limits, "EVAL_BUDGET_USD": 100})
            ledger.preflight({"google": Decimal("90")})
            with self.assertRaises(BudgetError):
                ledger.preflight({"google": Decimal("90.01")})
