"""Scripted judge calls and evidence validation."""
from difflib import SequenceMatcher
from collections import Counter
from functools import lru_cache
import json
import logging
import re

from jsonschema import ValidationError, validate

from .docs import ROOT,INJECTED
from .prompts import STRING, array, enum, obj

J1_V2_LABEL = "J1 v2, allows calculable contributions"
J3_V2_LABEL = "J3 v2, distinguishes drivers from explanations"
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
J1_SCHEMA = obj({"claims": array(obj({
    "claim": STRING, "reasoning": STRING, "evidence_quote": STRING,
    "verdict": enum("YES", "NO", INSUFFICIENT),
}))})


def quote_segments(quote):
    return [part.strip() for part in re.split(r"[\r\n]+|\.{3}|…|; ",quote) if part.strip()]


@lru_cache(maxsize=32)
def page_passages(excerpt):
    pages = re.split(r"(?m)^\[PAGE (\d+)\]\s*$", excerpt)
    if len(pages) == 1:
        return (excerpt,)
    bodies = [(int(n), [s.strip() for s in body.splitlines() if s.strip()])
              for n, body in zip(pages[1::2], pages[2::2])]
    headers = Counter(lines[0] for _, lines in bodies if lines)
    footers = Counter(lines[-1] for _, lines in bodies if lines)
    passages = [pages[0]]
    previous = None
    for n, lines in bodies:
        if n != previous:
            passages.append("")
        previous = n + 1
        if lines and len(lines[0]) < 100 and headers[lines[0]] > 1:
            lines = lines[1:]
        if lines and (re.fullmatch(r"\d{1,3}",lines[-1]) or
                      (len(lines[-1]) < 100 and footers[lines[-1]] > 1)):
            lines = lines[:-1]
        passages[-1] += "\n" + "\n".join(lines)
    return tuple(p for p in passages if p.strip())


def quote_matches(quote, excerpt):
    parts=quote_segments(quote)
    return bool(parts) and all(passage_matches(part,excerpt) or
                               any(passage_matches(part,p) for p in page_passages(excerpt) if p!=excerpt)
                               for part in parts)


def passage_matches(quote, excerpt):
    quote = " ".join(quote.casefold().split())
    excerpt = " ".join(excerpt.casefold().split())
    if not quote:
        return False
    if quote in excerpt:
        return True
    # Align the quote to matching passages before comparing the local text.
    matcher = SequenceMatcher(None, quote, excerpt, autojunk=False)
    for a, b, length in matcher.get_matching_blocks():
        if length:
            start = max(0, b - a)
            candidate = excerpt[start:start + len(quote)]
            if SequenceMatcher(None, quote, candidate, autojunk=False).ratio() >= .9:
                return True
    return False


def aggregate_j1(response, excerpt, note_pages=(), schema=J1_SCHEMA, matcher=quote_matches):
    validate(response, schema)
    claims = response["claims"]
    if not claims and schema==J1_SCHEMA:
        raise ValueError("Expected at least one claim")
    review = []
    bad_quote = False
    verdicts = {claim["verdict"] for claim in claims}
    for claim in claims:
        unknown = claim["verdict"] == INSUFFICIENT
        if unknown:
            review.append({"reason": "insufficient_evidence", "note_pages":list(note_pages), **claim})
        quote = claim["evidence_quote"]
        if (quote or not unknown) and not matcher(quote, excerpt):
            bad_quote = True
            review.append({"reason": "judge_quote_validation", **claim})
    outcome = None
    if not bad_quote:
        if "NO" in verdicts:
            outcome = "fail"
        elif INSUFFICIENT not in verdicts:
            outcome = "pass"
    return {"outcome":outcome, "review":review, "has_insufficient_evidence":INSUFFICIENT in verdicts}


def evidence_monitor(judgments_by_note):
    judged = [j for j in judgments_by_note.values() if j.get("has_insufficient_evidence") is not None]
    count = sum(j["has_insufficient_evidence"] for j in judged)
    rate = count / len(judged) if judged else None
    alert = bool(judged) and count * 10 > len(judged)
    if alert:
        logging.getLogger(__name__).warning(
            "J1 insufficient evidence in %d/%d notes. Report excerpt coverage under Decision 12.",count,len(judged))
    return {"notes":len(judged),"notes_with_insufficient_evidence":count,"rate":rate,
            "alert":alert,"action":"Report the evidence gaps under Decision 12." if alert else None}


SCHEMAS = {
    "J1":J1_SCHEMA,
    "J2":obj({"reasoning":STRING,"matched_driver":STRING,"evidence_quote":STRING,"verdict":enum("YES","NO")}),
    "J3":obj({"drivers":array(obj({"driver":STRING,"reasoning":STRING,"evidence_quote":STRING,"verdict":enum("YES","NO")}))}),
    "J4":obj({"items":array(obj({"item":STRING,"reasoning":STRING,"evidence_quote":STRING,"verdict":enum("YES","NO")}))}),
}

FINAL_SCHEMAS = {
    "J1v2_retry": J1_SCHEMA,
    "J1v3": obj({"claims":array(obj({**J1_SCHEMA["properties"]["claims"]["items"]["properties"],
                                    "type":enum("FIGURE","ATTRIBUTED")}))}),
    "J5": obj({"items":array(obj({"subject":STRING,"note_says":enum("helped","hurt","improved","declined","flat"),
                                  "reasoning":STRING,"evidence_quote":STRING,"verdict":enum("YES","NO")}))}),
    "J4v2": SCHEMAS["J4"],
}


def frozen_rubrics(document=None):
    if document is None:document=(ROOT/"JUDGE_PROMPTS.md").read_text()
    return {k:document.split(f"## {k}:",1)[1].split("```",2)[1].strip() for k in SCHEMAS}


def judge_input(criterion,note,doc,note_pages):
    from .dataset import GT,filing,load
    from .docs import Document,INJECTED
    ref=load(GT/"notes"/f"{filing(doc)}.json")
    note_block="<note>"+note+"</note>"
    if criterion in ("J1","J1v3","J1v2_retry"):
        if doc == INJECTED:
            source = Document.load(doc)
            excerpt = "\n\n".join(f"[PAGE {p}]\n{source.read_page(p)}" for p in ref["source_pages"])+"\n"
        else:
            excerpt=(GT/"notes"/f"{doc}.source.txt").read_text()
        return "<source_excerpt>[filing text removed for publication: 11 chars]</source_excerpt>",note_block+"\nPDF pages cited: "+json.dumps(note_pages),excerpt
    if criterion in ("J2","J5"):
        reference=[{"driver":d["driver"],"rank":d["rank"],"aliases":d["aliases"],
                    "tags":[t for t,flag in (("[CO-TOP]",d["co_top"]),("[OFFSET]",d["offset"])) if flag]}
                   for d in ref["drivers"]]
        block={"roughly_flat":ref["roughly_flat"],"drivers":reference}
        if criterion=="J5":
            block["margin_change_pp"]=ref["margin_change_pp"]
            for entry,driver in zip(reference,ref["drivers"]):
                entry["contribution_pp"]=driver["contribution_pp"]
        return note_block, "<reference_drivers>"+json.dumps(block)+"</reference_drivers>",note
    if criterion=="J3":
        return "",note_block,note
    return note_block,"<one_time_items>"+json.dumps(ref["one_time_items"])+"</one_time_items>",note


def aggregate(criterion,response,source,note_pages,matcher=quote_matches):
    if criterion in ("J1v3","J1v2_retry"):
        return aggregate_j1(response,source,note_pages,FINAL_SCHEMAS[criterion])
    if criterion=="J5":
        validate(response,FINAL_SCHEMAS["J5"])
        entries=response["items"]
        review=[{"reason":"judge_quote_validation",**e} for e in entries if not quote_matches(e["evidence_quote"],source)]
        return {"outcome":None if review else ("fail" if any(e["verdict"]=="NO" for e in entries) else "pass"),"review":review}
    if criterion=="J4v2":
        criterion="J4"
    validate(response,SCHEMAS[criterion])
    if criterion=="J1":return aggregate_j1(response,source,note_pages,matcher=matcher)
    entries={"J2":[response],"J3":response.get("drivers",[]),"J4":response.get("items",[])}[criterion]
    if criterion=="J4" and not entries:raise ValueError("Expected item checks")
    matches=passage_matches if criterion=="J3" else matcher
    review=[{"reason":"judge_quote_validation",**e} for e in entries if not matches(e["evidence_quote"],source)]
    return {"outcome": None if review else ("fail" if any(e["verdict"]=="NO" for e in entries) else "pass"),
            "review":review}


def judge_one(adapter,config,dispatch,rubric,criterion,note,doc,pages):
    context,task,source=judge_input(criterion,note,doc,pages)
    for attempt in range(2):
        body=adapter.prepare(config,rubric,context,task,SCHEMAS[criterion],{},dispatch.limit)
        raw=dispatch(adapter,body)
        try:
            response=json.loads(adapter.decode(raw)[0])
            return {"response":response,**aggregate(criterion,response,source,pages)}
        except (ValidationError,ValueError,TypeError) as error:
            task+="\nCorrect the invalid JSON response. "+str(error)[:500]
    return {"response":None,"outcome":None,"review":[{"reason":"judge_parse_failure"}]}


def raw_decision(j):
    r=j.get("response")
    if r is None:return "UNRESOLVED"
    if j["criterion"]=="J2":return r["verdict"]
    entries=next(iter(r.values()))
    labels=[a["verdict"] for a in entries]
    if "NO" in labels:return "NO"
    if "INSUFFICIENT_EVIDENCE" in labels:return "INSUFFICIENT_EVIDENCE"
    return "YES"


def judge_tasks(run,complete=True):
    import random
    from .dataset import records,filing,eid,GT,load
    tasks=[]
    for r in records(run,complete):
        if r["question"] or r["status"]!="answered":continue
        doc=filing(r["item"])
        answer=r["output_json"]
        applicable=load(GT/"notes"/f"{doc}.json")["j4_applicable"]
        for c in SCHEMAS:
            if c=="J4" and not applicable:continue
            tasks.append(dict(panel="primary",item=eid(r),criterion=c,doc=doc,
                              note=answer["analyst_note"],pages=answer["note_pages"]))
    # Freeze the cross-criterion sample before reading any judge verdict.
    rng=random.Random(20261201)
    if complete:
        tasks.extend(dict(t,panel="repeat") for t in rng.sample(tasks,min(30,len(tasks))))
    return tasks


def execute(run):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import hashlib,fcntl,yaml
    from dotenv import dotenv_values
    from .cost import Budget,cost_usd
    from .dispatch import Dispatch
    from .providers.openai import Adapter
    from .dataset import load,JUDGE_LABEL
    tasks=judge_tasks(run)
    rubrics=frozen_rubrics()
    env=dotenv_values(ROOT/".env",interpolate=False)
    cfg=yaml.safe_load((ROOT/"config/models.yaml").read_text())["models"]["judge"]
    budget=Budget(ROOT/"runs",env)
    job="judge-"+run
    directory=budget.runs/job
    prompt_hash=hashlib.sha256((ROOT/"JUDGE_PROMPTS.md").read_bytes()).hexdigest()
    def key(t):
        return hashlib.sha256(json.dumps(t,sort_keys=True).encode()).hexdigest()[:24]
    counts={"input":0,"output":0}
    pending=[t for t in tasks if not (directory/"judgments"/(key(t)+".json")).exists()]
    for t in pending:
        context,task,_=judge_input(t["criterion"],t["note"],t["doc"],t["pages"])
        counts["input"]+=int((len(context)+len(task)+len(rubrics[t["criterion"]]))/3.5)+200
        counts["output"]+=500 if t["criterion"]=="J1" else 250
    projected=cost_usd(counts,cfg["pricing"])
    print("Scripted judge:",len(pending),"remaining criterion calls, projected USD",projected,flush=True)
    budget.preflight({"openai":projected})
    if not directory.exists():
        budget.start_run(job,{"kind":"judge","parent_full":run,"prompt_sha256":prompt_hash,
                              "model":cfg,"reporting":JUDGE_LABEL,"tasks_at_creation":len(tasks)},
                         {"openai":projected})
    if load(directory/"manifest.json")["prompt_sha256"]!=prompt_hash:
        raise ValueError("Judge prompts changed since start")
    (directory/"judgments").mkdir(exist_ok=True)
    adapter=Adapter(env["OPENAI_API_KEY"])
    def perform(t):
        slug=key(t)
        path=directory/"judgments"/(slug+".json")
        if path.exists():return
        folder=directory/"calls"/slug
        attempt=1
        while (folder/str(attempt)).exists():attempt+=1
        dispatch=Dispatch(budget,job,folder/str(attempt),cfg,4096)
        result=judge_one(adapter,cfg,dispatch,rubrics[t["criterion"]],t["criterion"],t["note"],t["doc"],t["pages"])
        budget.save(path,{**t,**result,"receipts":dispatch.receipts,"usage":dispatch.usage,
                          "cost_usd":str(dispatch.cost),"reporting":JUDGE_LABEL})
    with (directory/".workers.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # No judge latency comparison. Dispatch still reserves each request atomically.
        budget.save(directory/"full_execution.json",
                    {"prompt_sha256":prompt_hash,"task_count":len(tasks),
                     "pending_at_start":len(pending),"projected_remaining_usd":str(projected),
                     "concurrency":8,"latency_comparison":False})
        with ThreadPoolExecutor(max_workers=8) as workers:
            for _ in workers.map(perform,pending):pass


def batch_pending(run, revised=None):
    """Run a versioned criterion batch or resume the original judge batch."""
    import fcntl,hashlib,yaml
    from decimal import Decimal
    from dotenv import dotenv_values
    from .cost import Budget
    from .dataset import load,JUDGE_LABEL
    from .providers.openai import Adapter
    from .judge_batch import send_group
    env=dotenv_values(ROOT/".env",interpolate=False)
    budget=Budget(ROOT/"runs",env)
    parent="judge-"+run
    job=("judge-final-"+run if revised=="final" else
         f"judge-{revised.lower()}-v2-{run}" if revised else parent)
    directory=budget.runs/job
    reporting=JUDGE_LABEL
    if revised in ("b_rerun","b_injected_history"):
        from .b_judge import plan
        task_list,history_prompts,cfg,hashes=plan(run,include_injected_history=revised=="b_injected_history")
        job=parent
        directory=budget.runs/job
        reporting="automated judge"
        estimate=Decimal(load(budget.runs/run/"pilot_projection.json")["judge_usd"])
        if not directory.exists():
            budget.start_run(job,dict(kind="b_rerun_judge",parent_full=run,model=cfg,
                archived_prompt_hashes=hashes,tasks_at_creation=len(task_list),estimate_usd=str(estimate)),
                {"openai":estimate})
        if revised=="b_injected_history":
            completed={p.stem for p in (directory/"judgments").glob("*.json")}
            extra=[t for t in task_list if hashlib.sha256(json.dumps(t,sort_keys=True).encode()).hexdigest()[:24] not in completed]
            if any(t["doc"]!=INJECTED for t in extra):
                raise ValueError("Finish the main B batch before supplemental diagnostics")
            from .b_projection import supplemental_estimate
            budget.preflight({"openai":supplemental_estimate(extra)})
        (directory/"judgments").mkdir(exist_ok=True)
    elif revised=="history":
        from .ergo_history import plan
        from .ergo import ERGO_LABEL
        reporting=ERGO_LABEL
        job="judge-history-"+run
        directory=budget.runs/job
        task_list,history_prompts,cfg,hashes,estimate=plan(run)
        budget.caps["openai"]=min(budget.caps["openai"],Decimal("9"))
        if estimate>Decimal("1"):
            raise ValueError("Historical judge estimate exceeds $1")
        if not directory.exists():
            budget.start_run(job,dict(kind="ergo_historical_judge",parent_full=run,model=cfg,
                archived_prompt_hashes=hashes,tasks_at_creation=len(task_list),estimate_usd=str(estimate)),{"openai":estimate})
        (directory/"judgments").mkdir(exist_ok=True)
    elif revised=="ergo":
        from .ergo import ORIGINAL,ERGO_LABEL,RUN_SPEND_STOP,judge_panel
        reporting=ERGO_LABEL
        job=parent
        directory=budget.runs/job
        budget.total=min(budget.total,RUN_SPEND_STOP)
        archived_final=budget.runs/("judge-final-"+ORIGINAL)
        original=load(archived_final/"manifest.json")
        task_list=judge_panel(run)
        if not directory.exists():
            budget.start_run(job,{"kind":"ergo_frozen_judge","parent_full":run,"model":original["model"],
                "prompt_sha256":original["prompt_sha256"],"tasks_at_creation":len(task_list),"reporting":reporting},
                {"openai":Decimal(load(budget.runs/run/"pilot_projection.json")["judge_usd"])})
        (directory/"judgments").mkdir(exist_ok=True)
    elif revised=="final":
        from .final_rubric import plan
        document=(ROOT/"JUDGE_PROMPTS.md").read_text()
        task_list, costs=plan(run,document)
        projected=sum(costs.values())
        if projected>Decimal("3.00"):
            raise ValueError(f"Final rubric estimate {projected} exceeds $3.00")
        if not directory.exists():
            budget.start_run(job,{"kind":"final_rubric","parent_full":run,"parent_judge":parent,
                "prompt_sha256":hashlib.sha256(document.encode()).hexdigest(),
                "estimate":{k:str(v) for k,v in costs.items()},"model":load(budget.runs/parent/"manifest.json")["model"],
                "tasks_at_creation":len(task_list),"reporting":JUDGE_LABEL},{"openai":projected})
        (directory/"judgments").mkdir(exist_ok=True)
    elif revised:
        original=load(budget.runs/parent/"manifest.json")
        original_rows=[load(path) for path in sorted((budget.runs/parent/"judgments").glob("*.json"))]
        selected=[row for row in original_rows if row["criterion"]==revised and row["panel"] in ("primary","repeat")]
        if sum(t["panel"]=="primary" for t in selected)!=95 or sum(t["panel"]=="repeat" for t in selected)!={"J1":6,"J3":12}[revised]:
            raise ValueError(f"Incomplete original {revised} panel")
        task_list=[{k:r[k] for k in ("panel","item","criterion","doc","note","pages")} for r in selected]
        if not directory.exists():
            from .cost import cost_usd
            cfg=original["model"]
            projected=sum(cost_usd(r["usage"],cfg["pricing"])/2 for r in selected)
            if revised=="J1" and projected>Decimal("2.50"):
                raise ValueError(f"J1 batch estimate {projected} exceeds $2.50")
            budget.start_run(job,{"kind":f"judge_{revised.lower()}_v2","parent_full":run,"parent_judge":parent,
                "prompt_sha256":hashlib.sha256((ROOT/"JUDGE_PROMPTS.md").read_bytes()).hexdigest(),
                "version":{"J1":J1_V2_LABEL,"J3":J3_V2_LABEL}[revised],"model":cfg,"tasks_at_creation":len(task_list),"reporting":JUDGE_LABEL},
                {"openai":projected})
        (directory/"judgments").mkdir(exist_ok=True)
    else:
        task_list=judge_tasks(run)
    manifest=load(directory/"manifest.json")
    archived={None:"JUDGE_PROMPTS.v1.md","J3":"JUDGE_PROMPTS.v2.md","J1":"JUDGE_PROMPTS.md","final":"JUDGE_PROMPTS.md"}
    cfg=manifest["model"]
    adapter=Adapter(env["OPENAI_API_KEY"])
    if revised in ("history","b_rerun","b_injected_history"):
        if manifest["archived_prompt_hashes"]!=hashes:
            raise ValueError("Archived rubric inputs changed")
        rubrics,schemas=history_prompts,{**SCHEMAS,**FINAL_SCHEMAS}
    else:
        prompt_path=directory/("JUDGE_PROMPTS.md" if revised=="ergo" else archived[revised])
        prompt_bytes=(prompt_path if prompt_path.exists() else ROOT/"JUDGE_PROMPTS.md").read_bytes()
        if hashlib.sha256(prompt_bytes).hexdigest()!=manifest["prompt_sha256"]:
            raise ValueError("Judge prompts differ from the run manifest")
        if not prompt_path.exists():prompt_path.write_bytes(prompt_bytes)
        document=prompt_bytes.decode()
        rubrics=frozen_rubrics(document)
        if revised=="final":
            from .final_rubric import prompts
            rubrics=prompts(document)
        schemas=FINAL_SCHEMAS if revised=="final" else SCHEMAS
        if revised=="ergo":
            from .final_rubric import prompts
            rubrics.update(prompts(document))
            schemas={**SCHEMAS,**FINAL_SCHEMAS}
        if revised=="J1":
            rubrics["J1"]=document.split("\n## J1 v2\n",1)[1].split("```",2)[1].strip()
    with (directory/".workers.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        tasks={hashlib.sha256(json.dumps(t,sort_keys=True).encode()).hexdigest()[:24]:t for t in task_list}
        retries=directory/"batch_corrections";retries.mkdir(exist_ok=True)
        # A synchronous parse failure can be paid even when the budget gate
        # declines its correction. Resume at that correction, preserving its usage.
        for slug,t in tasks.items():
            path=directory/"judgments"/(slug+".json")
            correction=retries/(slug+".json")
            if path.exists() or correction.exists():continue
            logs=[r for f in sorted((directory/"calls"/slug).glob("*/*.json"))
                  if (r:=load(f)).get("status")=="received"]
            if not logs:continue
            if len(logs)!=1:raise ValueError("Unexpected unresolved synchronous history")
            log=logs[0];c=t["criterion"];source=judge_input(c,t["note"],t["doc"],t["pages"])[2]
            try:
                parsed=json.loads(adapter.decode(log["response"])[0])
                result={"response":parsed,**aggregate(c,parsed,source,t["pages"])}
            except (ValidationError,ValueError,TypeError) as err:
                Budget.save(correction,dict(instruction="\nCorrect the invalid JSON response. "+str(err)[:500],
                                            receipt=log["receipt"],cost_usd=log["usage_cost_usd"],usage=log["usage"]))
            else:
                Budget.save(path,{**t,**result,"receipts":[log["receipt"]],"cost_usd":log["usage_cost_usd"],
                                  "usage":log["usage"],"reporting":reporting})
        while True:
            pending={}
            def priority(entry):
                task = entry[1]
                historical = revised == "b_rerun" and task["revision"] not in ("J1v3","J2","J5","J4v2")
                return historical,task["criterion"]
            for slug,t in sorted(tasks.items(),key=priority):
                if (directory/"judgments"/(slug+".json")).exists():continue
                c=t["criterion"]
                context,task,_=judge_input(c,t["note"],t["doc"],t["pages"])
                correction=retries/(slug+".json")
                if correction.exists():task+=load(correction)["instruction"]
                pending[slug]=adapter.prepare(cfg,rubrics[t.get("revision",c)],context,task,schemas[c],{},4096)
            if not pending:return
            folder,info,responses=send_group(adapter.client,budget,job,directory,cfg,pending)
            for slug,(raw,usage,actual,receipt) in responses.items():
                t=tasks[slug];c=t["criterion"];path=directory/"judgments"/(slug+".json")
                if path.exists():continue
                correction=retries/(slug+".json")
                prev=load(correction) if correction.exists() else {}
                if prev.get("receipt")==receipt:continue
                source=judge_input(c,t["note"],t["doc"],t["pages"])[2]
                try:
                    parsed=json.loads(adapter.decode(raw)[0])
                    result={"response":parsed,**aggregate(c,parsed,source,t["pages"])}
                except (ValidationError,ValueError,TypeError) as err:
                    if not prev and c!="J1v2_retry":
                        Budget.save(correction,dict(instruction="\nCorrect the invalid JSON response. "+str(err)[:500],
                                                    receipt=receipt,cost_usd=str(actual),usage=usage))
                        continue
                    result={"response":None,"outcome":None,"review":[{"reason":"judge_parse_failure"}]}
                combined={k:v+prev.get("usage",{}).get(k,0) for k,v in usage.items()}
                Budget.save(path,{**t,**result,"usage":combined,"cost_usd":str(actual+Decimal(prev.get("cost_usd","0"))),
                                  "receipts":([prev["receipt"]] if prev else [])+[receipt],"batched":True,
                                  "batch_id":info["batch_id"],"reporting":reporting})
            info["state"]="settled";Budget.save(folder/"job.json",info)
            print("Batch finished",len(responses),"requests",flush=True)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Run the frozen judge without tuning")
    parser.add_argument("run")
    parser.add_argument("--batch-pending",action="store_true")
    parser.add_argument("--j3-v2-batch",action="store_true")
    parser.add_argument("--j1-v2-batch",action="store_true")
    parser.add_argument("--final-batch",action="store_true")
    parser.add_argument("--history-batch",action="store_true")
    parser.add_argument("--b-injected-history-batch",action="store_true")
    args=parser.parse_args()
    if args.b_injected_history_batch:batch_pending(args.run,revised="b_injected_history")
    elif args.history_batch:batch_pending(args.run,revised="history")
    elif args.batch_pending and args.run.startswith("b-rerun-"):batch_pending(args.run,revised="b_rerun")
    elif args.batch_pending and args.run.startswith("ergo-"):batch_pending(args.run,revised="ergo")
    elif args.final_batch:batch_pending(args.run,revised="final")
    elif args.j1_v2_batch:batch_pending(args.run,revised="J1")
    elif args.j3_v2_batch:batch_pending(args.run,revised="J3")
    elif args.batch_pending:batch_pending(args.run)
    else:execute(args.run)
