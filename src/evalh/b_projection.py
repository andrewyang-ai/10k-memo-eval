"""Forecast generation from matched Box pilots and judging from measured batch-token usage."""
from collections import Counter
from decimal import Decimal
from .b_rerun import ERGO, ORIGINAL, PILOTS, baseline
from .cost import Budget, cost_usd
from .dataset import GT, ROOT, load
from .docs import CLEAN, INJECTED
from .grade_run import code_grades


def archived_batch_costs():
    """Match earlier B checks, using A on the same filing where old B failed delivery."""
    indexes = {}
    for prefix, run in (("judge-", ORIGINAL), ("judge-j3-v2-", ORIGINAL),
                        ("judge-j1-v2-", ORIGINAL), ("judge-final-", ORIGINAL),
                        ("judge-", ERGO), ("judge-history-", ERGO)):
        folder = ROOT / "runs" / (prefix + run)
        rates = load(folder / "manifest.json")["model"]["pricing"]
        for path in sorted((folder / "judgments").glob("*.json")):
            row = load(path)
            if row["panel"] not in ("primary", "repeat"):
                continue
            model, cond, item, repeat = row["item"].split("/")
            if model == "kimi" or repeat != "1" or row["criterion"].endswith("_retry"):
                continue
            c = row.get("revision",row["criterion"])
            if c in ("J1","J3","J4"):
                c += "v2" if prefix in ("judge-j3-v2-", "judge-j1-v2-") else "v1"
            indexes[model,cond,item,c,row["panel"]] = cost_usd(row["usage"],rates) / 2
    return indexes


def supplemental_estimate(tasks):
    indexes=archived_batch_costs()
    return sum((indexes[t["item"].split("/")[0],"B",INJECTED,t["revision"],t["panel"]]
                for t in tasks),Decimal(0))


def judge_estimate():
    indexes=archived_batch_costs()
    costs = Counter()
    for model in ("fable","neon","sonnet","ergo","deepseek"):
        for item in (*CLEAN,INJECTED):
            # Historical rubric comparisons use only clean filings. The injected B snapshot
            # gets the frozen checks and remains outside the headline and history.
            versions = ["J1v3","J2","J5"]
            if item != INJECTED:
                versions.extend(("J1v1","J3v1","J1v2","J3v2"))
            reference = CLEAN[6] if item == INJECTED else item
            if load(GT/"notes"/(reference+".json"))["j4_applicable"]:
                versions.append("J4v2")
                if item != INJECTED:
                    versions.append("J4v1")
            for v in versions:
                key = model,"B",item,v,"primary"
                costs[v] += indexes[key] if key in indexes else indexes[model,"A",item,v,"primary"]
                costs[v] += indexes.get((model,"B",item,v,"repeat"),0)
    return costs


def project(job):
    directory = ROOT/"runs"/job
    measured = {model:load(directory/"raw"/model/"B"/CLEAN[0]/"1.json") for model in PILOTS}
    old = baseline()
    box = {r["model"]:Decimal(r["cost_usd"]) for r in old if r["item"] == CLEAN[0]}
    multiplier = {m:Decimal(r["cost_usd"])/box[m] for m,r in measured.items()}
    pooled = sum(Decimal(r["cost_usd"]) for r in measured.values()) / sum(box[m] for m in PILOTS)
    estimates = Counter()
    for row in old:
        model = row["model"]
        # Keep costs for old unconstrained episodes. For previously constrained episodes
        # extrapolate the observed Box cost change, without forecasting a cost saving.
        if model in PILOTS and row["item"] == CLEAN[0]:
            amount = Decimal(measured[model]["cost_usd"])
        else:
            amount = Decimal(row["cost_usd"])
            if len(row["tool_log"]) >= 18 or row["status"] == "format_failure":
                amount *= max(1, multiplier.get(model, pooled))
        estimates[model] += amount
    judges = judge_estimate()
    total = sum(estimates.values()) + sum(judges.values())
    manifest = load(directory/"manifest.json")
    base = Decimal(manifest["initial_spend"])
    actual = sum(Decimal(r["cost_usd"]) for r in measured.values())
    pilot_receipts = [receipt for r in measured.values() for receipt in r["receipts"]]
    if len(pilot_receipts) != len(set(pilot_receipts)) or actual != sum(
            Decimal(manifest["budget_records"][receipt]["actual_usd"]) for receipt in pilot_receipts):
        raise ValueError("Pilot receipts do not reconcile")
    result = dict(pilots={m:{**{k:r[k] for k in ("cost_usd","status","tool_calls_used","fence_stripped","ceiling_reached")},
                             "fields_correct":sum(g["outcome"]=="success" for g in code_grades(ORIGINAL,episodes=[r]))}
                         for m,r in measured.items()},
                  generation_by_model={m:str(v) for m,v in estimates.items()},
                  judge_by_revision={c:str(v) for c,v in judges.items()}, judge_usd=str(sum(judges.values())),
                  generation_usd=str(sum(estimates.values())), rerun_usd=str(total),
                  baseline_project_usd=str(base), projected_project_usd=str(base+total),
                  pilot_actual_usd=str(actual), cleared=total<=32 and base+total<=88)
    Budget.save(directory/"pilot_projection.json",result)
    return result
