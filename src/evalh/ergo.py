"""Run the Ergo swap in its own ledger, reusing successful Box pilot episodes."""
import argparse
import json
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import yaml
from dotenv import dotenv_values

from .cost import Budget
from .dataset import ROOT,load,records
from .dispatch import Dispatch
from .docs import CLEAN,Document
from .episode import run_episode
from .providers.bedrock import Adapter
from .run_matrix import OUTPUT_LIMIT,digest
from .prompts import prompt,TOOL_SCHEMAS

ORIGINAL="full-20261201T002519Z-3d45e1ec"
RUN_SPEND_STOP=Decimal("57.00")
SWAP_PROJECTION_LIMIT=Decimal("5.50")


def setup():
    env=dotenv_values(ROOT/".env",interpolate=False)
    if (not env.get("AWS_BEARER_TOKEN_BEDROCK") or env.get("AWS_REGION")!="us-east-1"
            or Decimal(env["EVAL_CAP_AMAZON"])!=7 or Decimal(env["EVAL_BUDGET_USD"])!=58):
        raise ValueError("Ergo run prerequisites failed")
    budget=Budget(ROOT/"runs",env)
    budget.total=min(budget.total,RUN_SPEND_STOP)
    return budget, Adapter(env["AWS_BEARER_TOKEN_BEDROCK"])


def panel():
    return [dict(model="ergo",**{k:r[k] for k in ("condition","item","documents","question","repeat")})
            for r in records(ORIGINAL) if r["model"]=="kimi"]


def execute(budget,job,adapter,spec):
    directory=budget.runs/job
    if load(directory/"manifest.json")["models"]["ergo"]["effort"]!="high":
        raise ValueError("Superseded max-effort pilot cannot supply an episode")
    return execute_episode(budget,job,adapter,spec)


def execute_episode(budget,job,adapter,spec):
    directory=budget.runs/job
    loc=Path(spec["model"])/spec["condition"]/spec["item"]/str(spec["repeat"])
    path=(directory/"raw"/loc).with_suffix(".json")
    if path.exists() and load(path)["status"] in ("answered","format_failure"):
        return load(path)
    docs=[Document.load(k) for k in spec["documents"]]
    cfg=load(directory/"manifest.json")["models"][spec["model"]]
    folder=directory/"calls"/loc
    if folder.exists():
        attempts=sorted(folder.glob("attempt-*"))
        number=len(attempts)+1
    else:
        number=1
    replay=[]
    if number>1:
        previous=load(path)
        if previous["status"]!="interrupted":
            raise ValueError("Another worker may own the episode")
        replay=[budget.runs/p for p in previous.get("replayed_calls",[])]
        replay.extend(sorted((directory/previous["call_directory"]).glob("*.json")))
    dispatch=Dispatch(budget,job,folder/f"attempt-{number:03}",cfg,OUTPUT_LIMIT,previous_calls=replay)
    row=dict(**spec,document_chars=sum(len(d.text) for d in docs),started_utc=datetime.now(timezone.utc).isoformat(),
             prompt_hash=digest([prompt(docs,spec["condition"],spec["question"]),TOOL_SCHEMAS if spec["condition"]=="B" else {}]),
             call_directory=str(dispatch.folder.relative_to(directory)),status="in_progress",batched=False,
             latency_eligible=spec["repeat"]==1)
    path.parent.mkdir(parents=True,exist_ok=True)
    budget.save(path,row)
    telemetry = {}
    try:
        row.update(run_episode(adapter,cfg,docs,spec["condition"],dispatch,OUTPUT_LIMIT,spec["question"],telemetry=telemetry))
    except Exception as err:
        row.update(status="interrupted",error_type=type(err).__name__)
        raise
    finally:
        row.update(telemetry)
        row.update(receipts=dispatch.receipts,replayed_calls=dispatch.replayed_calls,usage=dispatch.usage,cost_usd=str(dispatch.cost),retry_count=dispatch.retry_count,
                   finished_utc=datetime.now(timezone.utc).isoformat(),latency_ms=dispatch.latency_ms+
                   sum(x["latency_ms"] for x in row.get("tool_log",[])) if row["latency_eligible"] else None)
        budget.save(path,row)
    print(spec["condition"],spec["item"],spec["repeat"],row["status"],row["cost_usd"],flush=True)
    return row


def smoke(job=None, repair_tools=False):
    budget,adapter=setup()
    specs=panel()
    if not job or repair_tools:
        parent=job
        job=datetime.now(timezone.utc).strftime("ergo-%Y%m%dT%H%M%SZ-")+uuid4().hex[:8]
        cfg=yaml.safe_load((ROOT/"config/models.yaml").read_text())["models"]["ergo"]
        budget.start_run(job,dict(kind="ergo_swap",parent_pilot=parent,original=ORIGINAL,models={"ergo":cfg},matrix=specs,output_limit=OUTPUT_LIMIT),
                         {"bedrock":Decimal("0.25")})
    print(job,flush=True)
    tools_only=bool(load(budget.runs/job/"manifest.json").get("parent_pilot"))
    for s in specs:
        if s["item"]==CLEAN[0] and (not tools_only or s["condition"]=="B"):
            row=execute(budget,job,adapter,s)
            if row["status"]!="answered" or (s["condition"]=="B" and not row["tool_log"]):
                raise ValueError("Box smoke did not validate")
    return job


ERGO_LABEL = "automated judge"


def completed(job):
    directory=ROOT/"runs"/job
    manifest=load(directory/"manifest.json")
    if manifest["models"]["ergo"]["effort"]!="high" or manifest["matrix"]!=panel():
        raise ValueError("Expected the matched high-effort Ergo panel")
    rows=[]
    for spec in manifest["matrix"]:
        path=directory/"raw/ergo"/spec["condition"]/spec["item"]/f"{spec['repeat']}.json"
        row=load(path)
        if row["status"] not in ("answered","format_failure") or any(row[k]!=v for k,v in spec.items()):
            raise ValueError(f"Unfinished or mismatched episode: {path}")
        rows.append(dict(row,source_run=job))
    return rows


def judge_panel(job):
    from .dataset import eid,filing,GT
    repeat_keys=set()
    for prefix,criteria in (("judge-final-",{"J1v3","J4v2","J5"}),("judge-",{"J2"})):
        for path in (ROOT/"runs"/(prefix+ORIGINAL)/"judgments").glob("*.json"):
            old=load(path)
            if old["item"].startswith("kimi/") and old["panel"]=="repeat" and old["criterion"] in criteria:
                repeat_keys.add((old["item"].replace("kimi/","ergo/",1),old["criterion"]))
    tasks=[]
    for row in completed(job):
        if row["question"] or row["status"]!="answered":
            continue
        doc=filing(row["item"])
        answer=row["output_json"]
        criteria=["J1v3","J2","J5"]
        if load(GT/"notes"/f"{doc}.json")["j4_applicable"]:
            criteria.append("J4v2")
        for c in criteria:
            task=dict(panel="primary",item=eid(row),criterion=c,doc=doc,note=answer["analyst_note"],pages=answer["note_pages"])
            tasks.append(task)
            if (task["item"],c) in repeat_keys:
                tasks.append(dict(task,panel="repeat"))
    return tasks


def full(job):
    import fcntl
    budget,adapter=setup()
    directory=budget.runs/job
    projection=load(directory/"pilot_projection.json")
    if not projection["cleared"] or Decimal(projection["swap_total_usd"])>SWAP_PROJECTION_LIMIT or Decimal(projection["projected_project_total"])>RUN_SPEND_STOP:
        raise ValueError("Pilot projection exceeds the approved spend gates")
    def order(spec):
        item=spec["item"]
        return spec["condition"], 0 if item in ("P1","P2","FP1") else 1, item, spec["repeat"]
    with (directory/".full.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for spec in sorted(panel(),key=order):
            execute(budget,job,adapter,spec)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("stage",choices=("smoke","repair-box-tools","full"))
    cli.add_argument("--run")
    args=cli.parse_args()
    if args.stage=="full":
        full(args.run)
    else:
        smoke(args.run,args.stage=="repair-box-tools")
