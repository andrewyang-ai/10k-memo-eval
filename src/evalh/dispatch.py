"""Meter and journal each attempted model call before mutating episode history."""
from datetime import datetime, timezone
from collections import deque
from decimal import Decimal
from email.utils import parsedate_to_datetime
import json
import math
import time

from .cost import Budget, cost_usd


def utcnow():
    return datetime.now(timezone.utc)


def retry_delay(error, attempt):
    delay = 2 ** (attempt - 1)
    response = getattr(error, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    if not value and getattr(error, "status_code", None) == 429:
        # Without a server hint, allow the minute-based request/token bucket
        # to refill before issuing the next attempt.
        return min(60, 10 * delay)
    if value:
        try:
            seconds = float(value)
        except ValueError:
            try:
                seconds = (parsedate_to_datetime(value) - utcnow()).total_seconds()
            except (TypeError, ValueError, OverflowError):
                return delay
        if math.isfinite(seconds):
            delay = max(delay, seconds)
    return delay


def max_charge(body, config, output_limit):
    # Text-only bodies. UTF-8 byte length bounds byte-tokenizer text tokens.
    # Include the serialized schema/tools and allowance for server instructions.
    tokens = 4096 + len(json.dumps(body, ensure_ascii=False).encode())
    prices = config["pricing"]
    maximum = max(Decimal(str(v)) for k, v in prices.items() if k != "output")
    return cost_usd({"input": tokens, "output": output_limit},
                    {"input": maximum, "output": prices["output"]})


def tariff(config, timestamp):
    if "pricing_off_peak" not in config:
        return config["pricing"], "standard"
    if timestamp.weekday() >= 5 or timestamp.hour not in (1, 2, 3, 6, 7, 8, 9):
        return config["pricing_off_peak"], "off_peak"
    # A Chinese public holiday can only reduce this rate.
    return config["pricing"], "peak_upper_bound"


class TransportError(RuntimeError):
    pass


class Dispatch:
    def __init__(self, budget, run_id, folder, config, limit, sleep=time.sleep, previous_calls=()):
        self.budget = budget
        self.run_id = run_id
        self.config = config
        self.limit = limit
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=False)
        self.sleep = sleep
        self.receipts = []
        self.latency_ms = 0
        self.retry_count = 0
        self.usage = {}
        self.cost = Decimal(0)
        self.previous_calls = deque(previous_calls)
        self.replayed_calls = []

    def __call__(self, adapter, body):
        if self.previous_calls:
            previous = self.previous_calls.popleft()
            record = json.loads(previous.read_text())
            if record.get("status") == "received" and record["request"] == body and "usage" in record:
                self.replayed_calls.append(str(previous.relative_to(self.budget.runs)))
                self.cost += Decimal(record["usage_cost_usd"])
                self.latency_ms += record["latency_ms"]
                for key, count in record["usage"].items():
                    self.usage[key] = self.usage.get(key, 0) + count
                return record["response"]
            # Changed wire input or the original failure: resume live here.
            self.previous_calls.clear()
        for attempt in range(1, 6):
            receipt = self.budget.reserve(self.run_id, self.config["provider"],
                                          max_charge(body, self.config, self.limit))
            self.receipts.append(receipt)
            path = self.folder / f"{len(self.receipts):04d}.json"
            started = utcnow()
            record = {"attempt": attempt, "receipt": receipt, "request": body,
                      "started_utc": started.isoformat(), "status": "dispatched"}
            Budget.save(path, record)
            start = time.monotonic()
            try:
                raw = adapter.send(body)
            except Exception as error:
                status = getattr(error, "status_code", None) or getattr(error, "code", None)
                code = status if isinstance(status, int) else None
                record.update(status="transport_error", http_status=code,
                              error_type=type(error).__name__,
                              latency_ms=(time.monotonic() - start) * 1000)
                self.latency_ms += record["latency_ms"]
                if self.config["provider"]=="bedrock" and hasattr(error,"safe_diagnostics"):
                    record["provider_diagnostics"]=error.safe_diagnostics
                if code in (400, 429):
                    # Log fixed diagnostic terms only. SDK errors may echo credentials.
                    detail = str(getattr(error, "body", "")).lower()
                    record["diagnostic_terms"] = [term for term in
                        ("schema", "union", "too complex", "nullable", "context length",
                         "token limit", "tool", "signature", "thinking", "invalid argument",
                         "concurrency", "per minute", "per day", "quota", "insufficient",
                         "balance", "rate_limit", "overloaded")
                        if term in detail]
                Budget.save(path, record)
                if code in (400, 401, 403, 404, 422, 429):
                    self.budget.settle(self.run_id, receipt, 0)
                # A 5xx or timeout may have generated billable tokens. Keep its
                # reservation against both caps for manual invoice reconciliation.
                if attempt == 5 or code is None or not (code == 429 or 500 <= code < 600):
                    raise TransportError(f"{record['error_type']}, HTTP {code}") from None
                self.retry_count += 1
                delay = retry_delay(error, attempt)
                record["backoff_seconds"] = delay
                Budget.save(path, record)
                self.sleep(delay)
                continue
            latency = (time.monotonic() - start) * 1000
            record.update(response=raw, status="received", latency_ms=latency)
            Budget.save(path, record)
            counts = adapter.usage(raw)
            rates, band = tariff(self.config, utcnow())
            charge = cost_usd(counts, rates)
            record.update(usage=counts, tariff=band, usage_cost_usd=str(charge))
            Budget.save(path, record)
            self.budget.settle(self.run_id, receipt, charge)
            self.latency_ms += latency
            self.cost += charge
            for key, count in counts.items():
                self.usage[key] = self.usage.get(key, 0) + count
            return raw
