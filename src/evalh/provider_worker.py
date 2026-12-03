"""Finish disjoint provider lanes of an already funded full run, one call per provider."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import json
from importlib import import_module
import sys

from dotenv import dotenv_values

from .cost import Budget,BudgetError
from .dataset import ROOT,load,eid
from .dispatch import Dispatch,TransportError
from .docs import Document
from .episode import run_episode
from .run_matrix import checkpoints
from .runner import KEYS


def lane(run,model):
    directory=ROOT/"runs"/run
    m=load(directory/"manifest.json")
    if m["kind"]!="full":raise ValueError("Expected an authorized full run")
    checkpoints("full",(ROOT/"WORKLOG.md").read_text())
    cfg=m["models"][model];provider=cfg["provider"];limit=m["output_limit"]
    env=dotenv_values(ROOT/".env",interpolate=False)
    budget=Budget(ROOT/"runs",env)
    adapter=import_module(".providers."+provider,__package__).Adapter(env[KEYS[provider]])
    state=directory/"workers"/(model+".json");state.parent.mkdir(exist_ok=True)
    info={"provider":provider,"model":model,"status":"active","completed":[]}
    budget.save(state,info)
    for spec in m["matrix"]:
        if spec["model"]!=model:continue
        if spec["repeat"]>1 and cfg["batch"]["transport"]!="synchronous":continue
        parts=(model,spec["condition"],spec["item"])
        path=directory.joinpath("raw",*parts,str(spec["repeat"])+".json")
        folder=directory.joinpath("calls",*parts,str(spec["repeat"]))
        if path.exists():
            if load(path)["status"] in ("answered","format_failure"):continue
            raise ValueError("Existing worker owns "+str(path.relative_to(directory)))
        call_config=dict(cfg)
        if provider=="anthropic" and spec["condition"]=="A" and spec["item"] in ("P1","P2","FP1"):
            call_config["peer_cache_1h"]=True
        # Exclusive creation is the shared claim with the original runner.
        # Losing the claim ends the lane before a second request can be sent.
        try:
            dispatch=Dispatch(budget,run,folder,call_config,limit)
        except FileExistsError:
            info["status"]="claimed_by_other_worker";budget.save(state,info)
            return
        docs=[Document.load(n) for n in spec["documents"]]
        path.parent.mkdir(parents=True,exist_ok=True)
        row={**spec,"status":"in_progress","started_utc":datetime.now(timezone.utc).isoformat(),
             "document_chars":sum(len(d.text) for d in docs),"batched":False,
             "latency_eligible":spec["repeat"]==1,"call_directory":str(folder.relative_to(directory))}
        budget.save(path,row)
        try:
            row.update(run_episode(adapter,call_config,docs,spec["condition"],dispatch,limit,spec["question"]))
        except BudgetError:
            row["status"]="budget_stopped"
            raise
        except TransportError as err:
            row.update(status="transport_failure",error=str(err))
        finally:
            row.update(usage=dispatch.usage,cost_usd=str(dispatch.cost),receipts=dispatch.receipts,
                       retry_count=dispatch.retry_count,finished_utc=datetime.now(timezone.utc).isoformat(),
                       latency_ms=dispatch.latency_ms+sum(t["latency_ms"] for t in row.get("tool_log",[]))
                       if row["latency_eligible"] else None)
            budget.save(path,row)
        info["completed"].append(eid(row));budget.save(state,info)
    info["status"]="finished";budget.save(state,info)
    print(model,len(info["completed"]),"episodes processed",flush=True)


if __name__=="__main__":
    run,*slots=sys.argv[1:]
    configs=load(ROOT/"runs"/run/"manifest.json")["models"]
    if not slots or len(slots)!=len({configs[s]["provider"] for s in slots}):
        raise ValueError("Use one lane per provider")
    with ThreadPoolExecutor(max_workers=len(slots)) as workers:
        list(workers.map(lambda s:lane(run,s),slots))
