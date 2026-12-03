"""Recover only incomplete M4 cells, preserving original attempts and costs."""
import argparse
from dataclasses import asdict
from datetime import datetime,timezone
from decimal import Decimal
import json
from importlib import import_module
from uuid import uuid4
from dotenv import dotenv_values
from .batch import run_repeats
from .cost import Budget
from .dataset import records,load
from .docs import ROOT,Document
from .episode import run_episode
from .dispatch import Dispatch,TransportError
from .matrix import EpisodeSpec
from .run_matrix import episode_key,estimate,read_pilot,OUTPUT_LIMIT
from .runner import KEYS


def repair(run,slot,batch_only):
    root=ROOT/"runs"/run
    m=load(root/"manifest.json")
    completed={episode_key(r) for r in records(run,False)}
    specs=[]
    for d in m["matrix"]:
        if d["model"]!=slot or episode_key(d) in completed:continue
        if batch_only and d["repeat"]==1:continue
        specs.append(EpisodeSpec(**d))
    if not specs:return
    cfg=dict(m["models"][slot]);provider=cfg["provider"]
    env=dotenv_values(ROOT/".env",interpolate=False)
    b=Budget(ROOT/"runs",env)
    adapter=import_module(".providers."+provider,__package__).Adapter(env[KEYS[provider]])
    batch_request=batch_only and slot=="neon"
    if batch_request:
        if any(s.repeat==1 for s in specs):raise ValueError("Only repeat batches")
        job=adapter.client.batches.get(name=load(root/"batches/neon/1/job.json")["id"])
        errors={x.metadata["episode"]:x.error.code for x in job.dest.inlined_responses if x.error}
        for s in specs:
            if errors.get(f"neon-{s.repeat}")!=3:raise ValueError("Expected explicit invalid argument")
            old=load(root/"raw"/s.model/s.condition/s.item/f"{s.repeat}.json")
            for receipt in old["receipts"]:b.settle(run,receipt,0)
        cfg["batch_prompt_schema"]=True
    proj=estimate(specs,m["models"],read_pilot(m["pilot_id"]),cp2=True)
    rid=datetime.now(timezone.utc).strftime("full-repair-%Y%m%dT%H%M%SZ-")+uuid4().hex[:8]
    b.start_run(rid,{"kind":"full-repair","parent_full":run,"model":slot,"matrix":[asdict(s) for s in specs],
                     "config":cfg},proj)
    directory=b.runs/rid
    print(rid,len(specs),flush=True)
    if batch_request:
        run_repeats(specs,cfg,adapter,b,rid,directory,OUTPUT_LIMIT)
        return
    for s in specs:
        parts=(s.model,s.condition,s.item)
        path=directory.joinpath("raw",*parts,f"{s.repeat}.json")
        path.parent.mkdir(parents=True,exist_ok=True)
        dispatch=Dispatch(b,rid,directory.joinpath("calls",*parts,str(s.repeat)),cfg,OUTPUT_LIMIT)
        row=dict(asdict(s),status="in_progress",batched=False,latency_eligible=s.repeat==1)
        b.save(path,row)
        try:
            row.update(run_episode(adapter,cfg,[Document.load(n) for n in s.documents],s.condition,
                                   dispatch,OUTPUT_LIMIT,s.question))
        except TransportError as e:row.update(status="transport_failure",error=str(e))
        finally:
            row.update(usage=dispatch.usage,cost_usd=str(dispatch.cost),receipts=dispatch.receipts,
                       call_directory=str(dispatch.folder.relative_to(directory)),retry_count=dispatch.retry_count,
                       latency_ms=(dispatch.latency_ms+sum(t["latency_ms"] for t in row.get("tool_log",[]))
                                   if s.repeat==1 else None))
            b.save(path,row)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("model")
    parser.add_argument("--batch-only",action="store_true")
    args=parser.parse_args()
    repair(args.run,args.model,args.batch_only)
