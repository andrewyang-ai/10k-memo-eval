"""Cost accounting across all run manifests, including in-flight reservations."""
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

PROVIDERS = ("anthropic", "google", "moonshot", "deepseek", "openai", "bedrock")


class BudgetError(RuntimeError):
    pass


def money(value):
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise BudgetError("Invalid USD amount") from None
    if not result.is_finite() or result < 0:
        raise BudgetError("Expected finite nonnegative USD")
    return result


def cost_usd(counts, prices):
    """Each count is disjoint: uncached input, cache writes, cache hits, output."""
    total = Decimal(0)
    for key, tokens in counts.items():
        if type(tokens) is not int or tokens < 0:
            raise BudgetError("Invalid provider token usage")
        total += tokens * money(prices[key])
    return total / 1_000_000


class Budget:
    def __init__(self, runs, limits):
        self.runs = Path(runs)
        self.runs.mkdir(exist_ok=True, parents=True)
        self.total = min(Decimal(90), money(limits["EVAL_BUDGET_USD"]))
        self.caps = {p: (money(limits.get("EVAL_CAP_AMAZON", 0)) if p == "bedrock" else
                         money(limits[f"EVAL_CAP_{p.upper()}"])) for p in PROVIDERS}

    @contextmanager
    def locked(self):
        with (self.runs / ".budget.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def totals(self):
        sums = {provider: Decimal(0) for provider in PROVIDERS}
        # Superseded runs moved to runs/_archive/ still count toward the budget.
        for path in [*self.runs.glob("*/manifest.json"), *self.runs.glob("_archive/*/manifest.json")]:
            records = json.loads(path.read_text())["budget_records"]
            for record in records.values():
                amount = record.get("actual_usd", record["reserved_usd"])
                sums[record["provider"]] += money(amount)
        return sums

    def check(self, additions):
        totals = self.totals()
        for provider, amount in additions.items():
            totals[provider] += money(amount)
        if sum(totals.values()) > self.total:
            raise BudgetError("Total budget would be exceeded")
        for provider, amount in totals.items():
            if amount > self.caps[provider]:
                raise BudgetError(f"{provider} budget would be exceeded")

    def preflight(self, projection):
        with self.locked():
            self.check(projection)

    def _path(self, run_id):
        if not run_id or Path(run_id).name != run_id or run_id in (".", ".."):
            raise ValueError("Invalid run ID")
        return self.runs / run_id / "manifest.json"

    def start_run(self, run_id, metadata, projection):
        with self.locked():
            self.check(projection)
            path = self._path(run_id)
            path.parent.mkdir()
            self.save(path, dict(metadata, budget_records={}, projected_usd={
                p: str(money(v)) for p, v in projection.items()}))

    @staticmethod
    def save(path, obj):
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            json.dump(obj, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)

    def reserve(self, run_id, provider, maximum):
        """Persist the call's maximum charge before dispatch, across processes."""
        with self.locked():
            self.check({provider: maximum})
            path = self._path(run_id)
            manifest = json.loads(path.read_text())
            receipt = uuid4().hex
            manifest["budget_records"][receipt] = {
                "provider": provider, "reserved_usd": str(money(maximum))}
            self.save(path, manifest)
            return receipt

    def settle(self, run_id, receipt, actual):
        """Ambiguous network failures retain their reservation until reconciled."""
        with self.locked():
            path = self._path(run_id)
            manifest = json.loads(path.read_text())
            record = manifest["budget_records"][receipt]
            actual = money(actual)
            if "actual_usd" in record and actual != money(record["actual_usd"]):
                raise BudgetError("Conflicting charge for settled call")
            record["actual_usd"] = str(actual)
            self.save(path, manifest)
            self.check({})
            if actual > money(record["reserved_usd"]):
                raise BudgetError("Provider charge exceeded call reservation")
