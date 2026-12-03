"""Render the CP2 spend and latency tables from pilot receipts without API calls."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from math import ceil
from statistics import median

import yaml
from dotenv import dotenv_values

from .cost import Budget, cost_usd
from .dataset import successful_latency_ms
from .docs import ROOT, CLEAN, INJECTED
from .matrix import matrix
from .run_matrix import estimate, read_pilot, pilot_attempts

MODELS = ("fable", "neon", "sonnet", "kimi", "deepseek")
PROVIDERS = ("anthropic", "google", "moonshot", "deepseek")


def judge_estimate(notes, model):
    # Estimate only: no verdicts, samples or quote data are generated.
    # One calibration pass plus one tuning pass, and 30 criterion rechecks.
    calibration_filings = (CLEAN[0], CLEAN[2], CLEAN[3])
    counts = Counter()
    for doc, n in notes.items():
        for criterion in ("J1", "J2", "J3", "J4"):
            counts[doc, criterion] += n
    for criterion in ("J1", "J2", "J3", "J4"):
        for index in range(50):
            counts[calibration_filings[index % 3], criterion] += 1
    for index in range(30):
        counts[calibration_filings[index % 3], ("J1","J2","J3","J4")[index % 4]] += 1
    tokens = Counter()
    for (name, criterion), n in counts.items():
        doc = CLEAN[6] if name == INJECTED else name
        base = ROOT / "data/ground_truth/notes"
        ref = json.loads((base / f"{doc}.json").read_text())
        material = ref["one_time_items"]
        if criterion == "J4" and not material:
            continue
        if criterion == "J1":
            reference = (base / f"{doc}.source.txt").read_text()
        elif criterion == "J2":
            reference = json.dumps([{k: d[k] for k in ("driver", "aliases", "co_top", "offset")}
                                    for d in ref["drivers"]], ensure_ascii=False)
        elif criterion == "J4":
            reference = json.dumps(material, ensure_ascii=False)
        else:
            reference = ""
        tokens["input"] += n * (450 + ceil(len(reference)/3.5))
        tokens["output"] += n * (500 if criterion == "J1" else 250)
    return cost_usd(tokens, model["pricing"])


def render(run_id):
    rows = read_pilot(run_id)
    attempts = pilot_attempts(run_id)
    runs = sorted({origin for origin, _ in attempts})
    configs = yaml.safe_load((ROOT / "config/models.yaml").read_text())["models"]
    budget = Budget(ROOT / "runs", dotenv_values(ROOT / ".env", interpolate=False))
    totals = budget.totals()
    spent = sum(totals.values())
    charged = Decimal(0)
    receipts = 0
    actual_by_model = Counter()
    usage_by_model = {model: Counter() for model in MODELS}
    for origin in runs:
        manifest = json.loads((budget.runs / origin / "manifest.json").read_text())
        for record in manifest["budget_records"].values():
            if "actual_usd" not in record:
                raise ValueError("Unsettled receipt in pilot: reconcile before reporting actual spend")
            charged += Decimal(record["actual_usd"])
            receipts += 1
        for log in (budget.runs / origin / "calls").glob("*/*/*/*/*.json"):
            call = json.loads(log.read_text())
            model = log.relative_to(budget.runs / origin / "calls").parts[0]
            actual_by_model[model] += Decimal(manifest["budget_records"][call["receipt"]]["actual_usd"])
            usage_by_model[model].update(call.get("usage", {}))
    if sum(actual_by_model.values()) != charged:
        raise ValueError("Call logs do not reconcile to the pilot ledger")
    print("## M3 pilot and CP2 cost review\n")
    print(f"Pilot `{run_id}`. {len(rows)} distinct completed episodes, "
          f"{sum(r['status']=='answered' for r in rows)} schema-valid answers, "
          f"{sum(r['status']=='format_failure' for r in rows)} format failures. "
          f"Settled pilot cost **${charged:.6f}** across {receipts} attempted requests. "
          f"Total project spend at recorded tariffs is at most **${spent:.6f}**, "
          f"leaving at least **${budget.total-spent:.6f}**. "
          "Usage-priced costs include cache writes, reads, retries and reasoning where billed. "
          "Billing invoices were unavailable.\n")
    print("**Measured totals by model, including superseded transport attempts.** Input includes "
          "ordinary input, cache reads and cache writes. Output includes billable reasoning.\n")
    print("| Model | Total input tokens | Total output tokens | Pilot USD |\n|---|---:|---:|---:|")
    for model in MODELS:
        counts = usage_by_model[model]
        print(f"| {model} | {sum(counts.values())-counts['output']:,} | {counts['output']:,} | "
              f"{actual_by_model[model]:.6f} |")
    print("\nA supplies the complete filing text. B supplies the search, page and calculator tools. "
          "Token columns are totals across four episodes per cell. Input excludes cache reads and writes. "
          "Elapsed seconds combine model and tool time per episode. P95 uses linear interpolation. "
          "Each cell has one observation per task, so tails are descriptive. Cell costs and "
          "latencies cover the completed episodes and exclude abandoned requests and backoff waits.\n")
    print("| Model | Condition | Valid / 4 | Input | Cache write | Cache read | Output | USD | p50 s | p95 s |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for model in MODELS:
        for condition in ("A", "B"):
            cell = [r for r in rows if r["model"] == model and r["condition"] == condition]
            counts = Counter()
            for r in cell:
                counts.update(r["usage"])
            ts = sorted(successful_latency_ms(r)/1000 for r in cell)
            money = sum(Decimal(r["cost_usd"]) for r in cell)
            valid = sum(r["status"]=="answered" for r in cell)
            write = sum(v for k,v in counts.items() if k.startswith("cache_write"))
            print(f"| {model} | {condition} | {valid} | {counts['input']:,} | {write:,} | "
                  f"{counts['cached_input']:,} | {counts['output']:,} | {money:.5f} | "
                  f"{median(ts):.1f} | {ts[2]*.15+ts[3]*.85:.1f} |")
    print("\n### Projected spend\n")
    print("Generation estimates use the nearest pilot document length for each model, condition "
          "and task type. A scales the measured input buckets by document length. B carries forward "
          "the measured episode token counts. Both retain measured cache mix and use standard "
          "tariffs including DeepSeek peak. Repeats may benefit from additional caching. "
          "Full-matrix rows budget a fresh M4 run. The expansion options reuse all 40 pilot episodes.\n")
    print("Judge estimates assume all snapshot notes are available, 450 base input tokens plus "
          "reference text at 3.5 characters/token, 500 output tokens for J1 and 250 for J2–J4 "
          "including reasoning. J4 runs only on applicable filings. The estimate includes two "
          "100-case calibration passes and 30 consistency rechecks.\n")
    print("| M4 scenario | New episodes | Anthropic | Google | Moonshot | DeepSeek | Judge | Project total incl. spend to date |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    allowances = [budget.caps[p]-totals[p] for p in (*PROVIDERS, "openai")]
    print("| Remaining caps | — | "+" | ".join(f"${x:.2f}" for x in allowances)+f" | ${budget.total-spent:.2f} available |")
    scenarios = [("3A / 3B", list(matrix("legacy_full"))), ("3A / 1B (§8.6)", list(matrix("legacy_full",1))),
                 ("1A / 1B", [s for s in matrix("legacy_full",1) if s.repeat==1]),
                 ("Reuse pilot + remaining clean snapshots in A and peers in B", [s for s in matrix("legacy_full",1)
                  if s.repeat==1 and ((s.condition=="A" and s.item in CLEAN and s.item not in (CLEAN[0], CLEAN[4]))
                                      or (s.condition=="B" and s.question and s.item!="P1"))]),
                 ("Targeted expansion with a three-repeat consistency check", [s for s in matrix("legacy_full",1)
                  if (s.condition == "A" and s.repeat == 1 and s.item in
                      (CLEAN[2], CLEAN[3], CLEAN[5], CLEAN[6], CLEAN[7]))
                  or (s.condition == "B" and s.item in ("P2", "P3", "P5", "FP1", "FP2"))
                  or (s.condition == "A" and s.repeat > 1 and s.item == CLEAN[4])]),
                 ("Reuse pilot + both excerpts, clean Cadencia and FP2 in A", [s for s in matrix("legacy_full",1)
                  if s.condition=="A" and s.repeat==1 and s.item in (*CLEAN[2:4], CLEAN[6], "FP2")]),
                 ("Reuse pilot + both excerpt snapshots in A", [s for s in matrix("legacy_full",1)
                  if s.condition=="A" and s.repeat==1 and s.item in CLEAN[2:4]])]
    for label, specs in scenarios:
        projection = estimate(specs, configs, rows)
        notes = Counter(s.item for s in matrix("pilot") if not s.question)
        notes.update(s.item for s in specs if not s.question)
        judge = judge_estimate(notes, configs["judge"])
        prices = [projection.get(p,Decimal(0)) for p in PROVIDERS] + [judge]
        print(f"| {label} | {len(specs)} | "+" | ".join(f"${x:.2f}" for x in prices)+f" | ${spent+sum(prices):.2f} |")
    print("\n**Cache sensitivity.** If every immediate Claude A repeat reads its previously "
          "written five-minute prefix, the projected generation spend falls to "
          f"${sum(estimate(scenarios[0][1], configs, rows, warm_repeats=True).values()):.2f} "
          "for 3A / 3B and "
          f"${sum(estimate(scenarios[1][1], configs, rows, warm_repeats=True).values()):.2f} "
          "for 3A / 1B, before judge calls and spend to date.")
    print("\nRaw calls, usage and episode outputs are under "+", ".join(f"`runs/{r}/`" for r in runs)+
          ". Reproduce these tables with `PYTHONPATH=src .venv/bin/python -m evalh.pilot_report "+run_id+"`.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run_id")
    render(cli.parse_args().run_id)
