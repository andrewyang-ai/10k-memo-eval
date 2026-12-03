"""Run six ungraded, non-filing adapter smoke requests under the shared ledger."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module
import hashlib
import json
import os
import time
from uuid import uuid4
from dotenv import dotenv_values
from jsonschema import validate, ValidationError
import yaml
from .cost import Budget, BudgetError, cost_usd
from .docs import ROOT
from .prompts import obj, STRING

KEYS = {"anthropic": "ANTHROPIC_API_KEY", "google": "GEMINI_API_KEY",
        "moonshot": "MOONSHOT_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "openai": "OPENAI_API_KEY",
        "bedrock": "AWS_BEARER_TOKEN_BEDROCK"}
SMOKE_SCHEMA = obj({"echo": STRING})
SMOKE_TASK = 'Copy the word amber into the echo property. Return JSON.'


def maximum_cost(body, cfg, output_limit):
    # For the short text-only smoke prompt, reserve at least 4096 input tokens
    # for service instructions and schema overhead plus one token per UTF-8 byte.
    # Pilot and agent requests require their own sizing before enabling dispatch.
    size = 4096 + len(json.dumps(body, ensure_ascii=False).encode())
    p = cfg["pricing"]
    input_price = max(Decimal(str(v)) for k, v in p.items() if k != "output")
    return cost_usd({"input": size, "output": output_limit},
                    {"input": input_price, "output": p["output"]})


def smoke():
    env = {**dotenv_values(ROOT / ".env", interpolate=False), **os.environ}
    budget = Budget(ROOT / "runs", env)
    configs = yaml.safe_load((ROOT / "config/models.yaml").read_text())["models"]
    run_id = datetime.now(timezone.utc).strftime("smoke-%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    tasks, skipped, projection = {}, {}, {}
    output_limit = 512
    for slot, cfg in configs.items():
        provider = cfg["provider"]
        if not env.get(KEYS[provider]):
            skipped[slot] = "missing credential"
            continue
        adapter = import_module(f".providers.{provider}", __package__).Adapter(env[KEYS[provider]])
        body = adapter.prepare(cfg, "Return only the requested JSON.", "Ungraded transport check.",
                               SMOKE_TASK, SMOKE_SCHEMA, {}, output_limit)
        tasks[slot] = (cfg, adapter, body)
        projection[provider] = projection.get(provider, Decimal(0)) + maximum_cost(body, cfg, output_limit)
    print("Smoke projection (USD upper reservation):", {p: str(v) for p,v in projection.items()}, flush=True)
    budget.start_run(run_id, {"run_id": run_id, "kind": "ungraded_smoke", "git_sha": None,
                              "created_utc": datetime.now(timezone.utc).isoformat(),
                              "concurrency_per_provider": 1, "models": configs, "skipped": skipped,
                              "prompt_hashes": {s: hashlib.sha256(json.dumps(b, sort_keys=True).encode()).hexdigest()
                                                for s, (_, _, b) in tasks.items()}}, projection)
    outcomes = dict(skipped)
    print("Run:", run_id, flush=True)
    for slot, (cfg, adapter, body) in tasks.items():
        path = ROOT / "runs" / run_id / "raw" / slot / "smoke" / "echo" / "1.json"
        path.parent.mkdir(parents=True)
        receipt = budget.reserve(run_id, cfg["provider"], maximum_cost(body, cfg, output_limit))
        record = {"request": body, "receipt": receipt, "started_utc": datetime.now(timezone.utc).isoformat()}
        Budget.save(path, record)
        start = time.monotonic()
        try:
            raw = adapter.send(body)
            record.update(response=raw, latency_ms=(time.monotonic()-start)*1000)
            Budget.save(path, record)
            usage = adapter.usage(raw)
            # Use the documented peak tariff as a conservative liability if the
            # service gives no actual charge. Never label an upper bound as billed.
            charge = cost_usd(usage, cfg["pricing"])
            budget.settle(run_id, receipt, charge)
            record.update(usage=usage, usage_cost_usd_upper_bound=str(charge))
            answer, _ = adapter.decode(raw)
            parsed = json.loads(answer)
            validate(parsed, SMOKE_SCHEMA)
            outcomes[slot] = "pass" if parsed == {"echo":"amber"} else "echo mismatch"
        except BudgetError:
            raise
        except Exception as error:
            # SDK error strings can contain headers. Persist only class and HTTP status.
            status = getattr(error, "status_code", None) or getattr(error, "code", None)
            record["error_type"] = type(error).__name__
            if isinstance(status, int):
                record["http_status"] = status
            if status in (400, 401, 403, 404, 422) and "response" not in record:
                budget.settle(run_id, receipt, 0)
            outcomes[slot] = f"failed ({record['error_type']}, HTTP {record.get('http_status', 'unknown')})"
        record["status"] = outcomes[slot]
        Budget.save(path, record)
        print(slot, outcomes[slot], flush=True)
    print(json.dumps(outcomes), flush=True)
    return all(s == "pass" for s in outcomes.values())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["smoke", "smoke-tools", "pilot", "full"])
    cli.add_argument("--preview", action="store_true")
    cli.add_argument("--pilot-id")
    cli.add_argument("--b-repeats", type=int, choices=(1,2,3), default=3)
    cli.add_argument("--smoke-model", choices=("fable", "sonnet", "neon", "kimi", "deepseek"),
                     help="Run the ungraded tool smoke for this model alone")
    cli.add_argument("--repair-model", choices=("fable", "neon", "sonnet", "kimi", "deepseek"),
                     help="Retry only terminal transport failures in the specified pilot")
    args = cli.parse_args()
    if args.smoke_model and args.mode != "smoke-tools":
        cli.error("--smoke-model applies only to smoke-tools")
    if args.mode == "smoke":
        if args.preview:
            cli.error("Use pilot or full for a matrix preview")
        raise SystemExit(0 if smoke() else 1)
    from .run_matrix import run
    limits = dotenv_values(ROOT / ".env", interpolate=False)
    env = {**os.environ, **limits}
    models = yaml.safe_load((ROOT / "config/models.yaml").read_text())["models"]
    if args.mode == "smoke-tools":
        if args.preview:
            cli.error("Use pilot or full for a matrix preview")
        from .smoke_tools import verify
        slots = [args.smoke_model] if args.smoke_model else None
        raise SystemExit(0 if verify(Budget(ROOT / "runs", limits), models, env, KEYS, slots) else 1)
    try:
        run(args.mode, models, env, KEYS, Budget(ROOT / "runs", limits),
            args.preview, args.pilot_id, args.b_repeats, args.repair_model)
    except (BudgetError, ValueError) as error:
        cli.exit(2, str(error) + "\n")
