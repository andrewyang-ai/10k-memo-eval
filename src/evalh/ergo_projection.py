"""Offline preflight from the measured Ergo Box pilot and the matched Kimi panel."""
import argparse
from collections import Counter
from decimal import Decimal
from dotenv import dotenv_values

from .cost import Budget, cost_usd
from .dataset import ROOT, load, records
from .docs import CLEAN
from .ergo import ORIGINAL, RUN_SPEND_STOP, SWAP_PROJECTION_LIMIT


def project(job):
    directory=ROOT/"runs"/job
    saved=directory/"pilot_projection.json"
    if saved.exists() and any(p.parent.name!=CLEAN[0] for p in directory.glob("raw/ergo/*/*/*.json")):
        return load(saved)
    manifests=[p for p in (ROOT/"runs").glob("ergo-*/manifest.json")]
    config=load(directory/"manifest.json")
    pilot_runs=[directory,ROOT/"runs"/config["parent_pilot"]] if config.get("parent_pilot") else [directory]
    current=config["models"]["ergo"]["effort"]=="high"
    if any(load(d/"manifest.json")["models"]["ergo"]["effort"]!=config["models"]["ergo"]["effort"] for d in pilot_runs):
        raise ValueError("Pilot efforts differ")
    original=[row for row in records(ORIGINAL) if row["model"]=="kimi"]
    rates=config["models"]["ergo"]["pricing"]
    by_condition={}
    pilot_cost=Decimal(0)
    generation=Decimal(0)
    for c in ("A","B"):
        box=None
        for run in pilot_runs:
            path=run/"raw/ergo"/c/CLEAN[0]/"1.json"
            if path.exists() and load(path)["status"]=="answered":
                box=load(path)
                break
        if not box or (c=="B" and not box["tool_log"]):
            raise ValueError("A validated Box pilot is required in both conditions")
        if not all(x["pages"] and all(type(p)==int and 1<=p<=170 for p in x["pages"])
                   for k,x in box["output_json"]["fields"].items() if k.startswith("R") and x["status"]=="answered"):
            raise ValueError("Box smoke missing valid reported-field page indices")
        previous=next(r for r in original if r["item"]==CLEAN[0] and r["condition"]==c)
        def inputs(usage):
            return sum(v for k,v in usage.items() if k!="output")
        total=Counter()
        for row in original:
            if row["condition"]==c:
                total.update(row["usage"])
        # Extrapolate input and output separately. Kimi provides observed relative
        # filing/task sizes and tool-turn volumes; Ergo supplies measured tokens and prices.
        input_scale=Decimal(inputs(total))/inputs(previous["usage"])
        output_scale=Decimal(total["output"])/previous["usage"]["output"]
        measured=box["usage"]
        forecast={k:round(v*(output_scale if k=="output" else input_scale)) for k,v in measured.items()}
        projected=cost_usd(forecast,rates)
        generation+=projected
        pilot_cost+=Decimal(box["cost_usd"])
        by_condition[c]=dict(episodes=sum(r["condition"]==c for r in original),pilot_usage=measured,
            pilot_usd=box["cost_usd"],pilot_tool_calls=len(box["tool_log"]),pilot_latency_s=box["latency_ms"]/1000,
            projected_usage=forecast,projected_usd=str(projected),kimi_input_scale=str(input_scale),
            kimi_output_scale=str(output_scale))
    judge_prices=load(ROOT/"runs"/("judge-final-"+ORIGINAL)/"manifest.json")["model"]["pricing"]
    checks=Counter(); judge=Decimal(0)
    for prefix,criteria in (("judge-final-",{"J1v3","J5","J4v2"}),("judge-",{"J2"})):
        for path in (ROOT/"runs"/(prefix+ORIGINAL)/"judgments").glob("*.json"):
            j=load(path)
            if j["item"].startswith("kimi/") and j["panel"] in ("primary","repeat") and j["criterion"] in criteria:
                checks[j["criterion"]+" "+j["panel"]]+=1
                judge+=cost_usd(j["usage"],judge_prices)/2
    receipts=[r for p in manifests for r in load(p)["budget_records"].values()]
    spent=sum(Decimal(r["actual_usd"]) for r in receipts)
    budget=Budget(ROOT/"runs",dotenv_values(ROOT/".env",interpolate=False))
    totals=budget.totals()
    project_spent=sum(totals.values())
    incremental=generation+judge-pilot_cost
    current_spend=sum(Decimal(r["actual_usd"]) for p in manifests if
                      load(p)["models"]["ergo"]["effort"]==config["models"]["ergo"]["effort"]
                      for r in load(p)["budget_records"].values())
    all_in=current_spend+incremental
    limit=SWAP_PROJECTION_LIMIT if current else Decimal("3.50")
    stop=RUN_SPEND_STOP if current else budget.total
    report=dict(by_condition=by_condition,judge_requests=dict(checks),judge_usd=str(judge),
        generation_usd=str(generation),all_ergo_smoke_spend=str(spent),already_in_generation=str(pilot_cost),
        remaining_usd=str(incremental),swap_total_usd=str(all_in),project_spend=str(project_spent),
        projected_project_total=str(project_spent+incremental),
        cleared=all_in<=limit and project_spent+incremental<=stop)
    if current:
        report.update(superseded_pilot_spend=str(spent-current_spend),swap_including_superseded_usd=str(spent+incremental))
    if report["cleared"]:
        budget.preflight({"bedrock":generation-pilot_cost,"openai":judge})
    budget.save(directory/"pilot_projection.json",report)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    import json
    print(json.dumps(project(parser.parse_args().run),indent=2))
