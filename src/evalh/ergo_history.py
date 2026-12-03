"""Recover historical judge inputs and model settings for the active open-model slot."""
import hashlib
import json
from collections import Counter
from decimal import Decimal

from .cost import cost_usd
from .dataset import ROOT,eid,load
from .ergo import ORIGINAL,completed
from .judge import SCHEMAS,frozen_rubrics,judge_input

RUNS=ROOT/"runs"
SOURCES=(
    ("judge-","JUDGE_PROMPTS.v1.md",("J1","J3","J4"),"v1"),
    ("judge-j1-v2-","JUDGE_PROMPTS.md",("J1",),"v2"),
    ("judge-j3-v2-","JUDGE_PROMPTS.v2.md",("J3",),"v2"),
)


def plan(run):
    delivered={eid(r).split("/",1)[1]:r["output_json"] for r in completed(run)
               if r["status"]=="answered" and not r["question"]}
    config=load(RUNS/("judge-"+ORIGINAL)/"manifest.json")["model"]
    tasks=[]
    prompts={}
    hashes={}
    costs=Counter()
    for prefix,filename,criteria,version in SOURCES:
        folder=RUNS/(prefix+ORIGINAL)
        manifest=load(folder/"manifest.json")
        raw=(folder/filename).read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        if digest!=manifest["prompt_sha256"] or manifest["model"]!=config:
            raise ValueError("Historical judge archive mismatch")
        hashes[folder.name+"/"+filename]=digest
        document=raw.decode()
        for c in criteria:
            prompts[c+version]=(document.split("\n## J1 v2\n",1)[1].split("```",2)[1].strip()
                                if c+version=="J1v2" else frozen_rubrics(document)[c])
        for p in sorted((folder/"judgments").glob("*.json")):
            r=load(p)
            model,_,suffix=r["item"].partition("/")
            if model!="kimi" or suffix not in delivered or r["criterion"] not in criteria or r["panel"] not in ("primary","repeat"):
                continue
            answer=delivered[suffix]
            c=r["criterion"]
            tasks.append(dict(panel=r["panel"],item="ergo/"+suffix,criterion=c,revision=c+version,
                              doc=r["doc"],note=answer["analyst_note"],pages=answer["note_pages"]))
            costs[c+version]+=cost_usd(r["usage"],config["pricing"])/2
    if len(delivered)!=19 or len(tasks)!=89:
        raise ValueError("Incomplete historical panel")
    return tasks,prompts,config,hashes,sum(costs.values())*Decimal("1.10")


def slug(task):
    return hashlib.sha256(json.dumps(task,sort_keys=True).encode()).hexdigest()[:24]


def segmented_match(quote,source):
    """Validator used before semicolon splitting and PDF page-furniture repair."""
    import re
    from .judge import passage_matches
    parts=[s.strip() for s in re.split(r"[\r\n]+|\.{3}|…",quote) if s.strip()]
    return bool(parts) and all(passage_matches(s,source) for s in parts)


def historical_rows(run):
    from .providers.openai import Adapter
    from .judge import aggregate
    directory=RUNS/("judge-history-"+run)
    tasks,prompts,config,hashes,_=plan(run)
    manifest=load(directory/"manifest.json")
    assert manifest["archived_prompt_hashes"]==hashes and manifest["model"]==config
    first={}
    for path in sorted(directory.glob("batches/*/inputs.jsonl")):
        for line in path.read_text().splitlines():
            r=json.loads(line)
            assert r["url"]=="/v1/responses" and r["method"]=="POST"
            first.setdefault(r["custom_id"],r["body"])
    rows={}
    all_receipts=[]
    for task in tasks:
        ident=slug(task)
        r=load(directory/"judgments"/(ident+".json"))
        c,version=r["criterion"],r["revision"]
        context,question,source=judge_input(c,r["note"],r["doc"],r["pages"])
        assert r["batched"] and all(r[k]==v for k,v in task.items())
        assert first.pop(ident)==Adapter.prepare(None,config,prompts[version],context,question,SCHEMAS[c],{},4096)
        all_receipts.extend(r["receipts"])
        if r["response"] is not None:
            r.update(aggregate(c,r["response"],source,r["pages"],matcher=segmented_match))
        rows[version,r["panel"],r["item"]]=r
    assert not first and Counter(all_receipts)==Counter(list(manifest["budget_records"]))
    assert sum(Decimal(r["cost_usd"]) for r in rows.values())==sum(
        Decimal(r["actual_usd"]) for r in manifest["budget_records"].values())
    return rows


def lineup_panels(run,archived,frozen):
    from .docs import INJECTED
    from .final_report import STRICT,PUBLISHED,V2,FIXED,FINAL,key
    from .judge import aggregate,J1_V2_LABEL,J3_V2_LABEL
    history=historical_rows(run)
    def include(r):
        model,_,item,_=r["item"].split("/")
        return model!="kimi" and item!=INJECTED
    def version(name,repaired=False):
        group={}
        for (v,p,i),r in history.items():
            if v!=name or not include(r):
                continue
            r=dict(r,version={"J1v2":J1_V2_LABEL,"J3v2":J3_V2_LABEL}.get(v,v))
            if repaired and r["response"] is not None:
                source=judge_input("J1",r["note"],r["doc"],r["pages"])[2]
                r.update(aggregate("J1",r["response"],source,r["pages"]))
            group[key(r)]=r
        return group
    latest={key(r):r for r in frozen if include(r)}
    def check(c):
        return {k:r for k,r in latest.items() if k[0]==c}
    strict={**check("J2"),**version("J1v1"),**version("J3v1"),**version("J4v1")}
    published={**strict,**version("J3v2")}
    v2={**published,**version("J1v2")}
    fixed={**v2,**version("J1v2",True)}
    if any(r["response"] is None for r in version("J1v2").values()):
        raise ValueError("An archived-style J1 v2 parse retry is required")
    narrow={**fixed,**check("J1")}
    direction={**narrow,**check("J5")}
    one_time={**direction,**check("J4")}
    ergo={STRICT:strict,"original rubric with repaired quotes":{**strict,**version("J1v1",True)},
          PUBLISHED:published,V2:v2,FIXED:fixed,"narrow J1":narrow,"add direction":direction,
          "revise one-time check":one_time,FINAL:one_time}
    panels={name:{**{k:r for k,r in old.items() if include(r)},**ergo[name]} for name,old in archived.items()}
    # Prior to the repaired stages, Decision 12 left all J1 gaps unresolved if more than five needed review.
    for name in (STRICT,PUBLISHED):
        gaps=[(k,r) for k,r in panels[name].items() if k[:2]==("J1","primary") and r.get("has_insufficient_evidence")]
        if len(gaps)>5:
            panels[name].update({k:dict(r,outcome=None) for k,r in gaps})
    return panels


def write_history_tables(panels,out,reporting):
    from .dataset import csv_write
    from .final_report import STRICT,PUBLISHED,V2,FIXED,FINAL,count_checks,entries
    count_checks(panels,out)
    rows=[]
    for panel in ("primary","repeat"):
        for name,label in ((STRICT,"J3 v1"),(PUBLISHED,"J3 v2, distinguishes drivers from explanations")):
            scores=Counter(r["outcome"] for (c,p,_),r in panels[name].items() if c=="J3" and p==panel)
            rows.append(dict(panel=panel,version=label,n=sum(scores.values()),passed=scores["pass"],
                             failed=scores["fail"],unscored=scores[None],reporting=reporting))
    csv_write(out/"j3_versions.csv",rows)
    changes=[]
    for k,r in sorted(panels[FINAL].items()):
        c,p,item=k
        if c not in ("J1","J4","J5"):
            continue
        prior=panels[FIXED].get(k)
        old=panels[V2].get(k)
        if prior and prior["outcome"]==old["outcome"]==r["outcome"]:
            continue
        changes.append(dict(criterion=c,panel=p,episode=item,old=(prior["outcome"] or "unscored") if prior else "new check",
            new=r["outcome"] or "unscored",archived_old=(old["outcome"] or "unscored") if old else "new check",
            note=r["note"],prior_claims=json.dumps(entries(prior),ensure_ascii=False) if prior else "",
            final_claims=json.dumps(entries(r),ensure_ascii=False),validation=json.dumps(r["review"],ensure_ascii=False),reporting=r["reporting"]))
    csv_write(out/"changed_judgments.csv",changes)
