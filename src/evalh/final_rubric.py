"""Frozen final rubric panel and preflight at the archived batch prices."""
import json
from collections import Counter
from decimal import Decimal
from math import ceil

from .cost import cost_usd
from .dataset import ROOT, load
from .judge import FINAL_SCHEMAS, judge_input

HEADINGS = {"J1v3":"J1 v3", "J5":"J5 Direction", "J4v2":"J4 v2", "J1v2_retry":"J1 v2"}


def prompts(document):
    return {key:document.split("\n## "+heading+"\n",1)[1].split("```",2)[1].strip()
            for key,heading in HEADINGS.items()}


def plan(run, document):
    base = ROOT / "runs"
    config = load(base/("judge-"+run)/"manifest.json")["model"]
    rates = config["pricing"]
    def saved(prefix):
        return [load(p) for p in sorted((base/(prefix+run)/"judgments").glob("*.json"))]
    previous = saved("judge-j1-v2-")
    original = saved("judge-")
    quantified = {j["item"]:j for j in saved("judge-j3-v2-") if j["panel"]=="primary"}
    rubric = prompts(document)
    tasks = []
    costs = Counter()
    for source, criteria in [(r,["J1v3","J5"]) for r in previous] + [
            (r,["J1v2_retry"]) for r in previous if r["response"] is None] + [
            (r,["J4v2"]) for r in original if r["criterion"]=="J4" and r["panel"]!="informal"]:
        for criterion in criteria:
            task = {k:source[k] for k in ("panel","item","doc","note","pages")}
            tasks.append(dict(task,criterion=criterion))
            if criterion=="J5":
                # J3 v2 supplies the observed per-driver cost. J5 also checks overall direction.
                prior=quantified[source["item"]]
                items=len(prior["response"]["drivers"])
                output=prior["usage"]["output"]
                context,question,_=judge_input(criterion,task["note"],task["doc"],task["pages"])
                size=len(context+question+rubric[criterion]+json.dumps(FINAL_SCHEMAS[criterion]))
                usage={"input":ceil(size/3.5)+100, "output":output+ceil(output/max(items,1))}
            elif criterion=="J1v2_retry":
                assert "neon/B/torchbearer" in source["item"]
                usage={**source["usage"],"output":4096}
            else:
                usage=source["usage"]
            costs[criterion]+=cost_usd(usage,rates)/2
    expected={"J1v2_retry":1,"J1v3":101,"J5":101,"J4v2":39}
    if Counter(t["criterion"] for t in tasks)!=expected:
        raise ValueError("Panel differs from the approved final rubric")
    # New criteria have no measured corrections or output distribution; allow 10% forecast error.
    costs["forecast_allowance"]=sum(costs.values())*Decimal("0.10")
    return tasks,costs


def memo_features(note):
    """End a sentence after .!? followed by whitespace and an uppercase letter/digit or EOF.
    Protect common abbreviations and initials; decimals do not meet the boundary rule.
    """
    import re
    if not note.strip():
        return {"sentences":0,"process_text":False,"memo_ready":False}
    protected=re.sub(r"\b(?:e\.g\.|i\.e\.|U\.S\.|vs\.|Inc\.|Corp\.)",
                     lambda m:m.group().replace(".","·"),note,flags=re.I)
    sentences=len([s for s in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9“"‘(])',protected.strip()) if s.strip()])
    phrases=("tool","tool-call","excerpt","caveat","data limitation","could not locate",
             "not provided","was not read","searches returned")
    process=any(phrase in note.casefold() for phrase in phrases) or bool(re.search(r"\b[RDP]\d{1,2}\b",note,re.I))
    return dict(sentences=sentences,process_text=process,memo_ready=sentences<=3 and not process)


def historical(run):
    """Revalidate only saved J1 quotes. Preserve all archived scoring and judge responses."""
    from .judge import aggregate_j1
    from .cost import Budget
    base=ROOT/"runs"
    output=base/("judge-final-"+run)/"historical_quotes.json"
    scores={}
    for prefix in ("judge-","judge-j1-v2-"):
        for path in sorted((base/(prefix+run)/"judgments").glob("*.json")):
            j=load(path)
            if j["criterion"]!="J1" or j["panel"]=="informal" or not j["response"]:
                continue
            source=judge_input("J1",j["note"],j["doc"],j["pages"])[2]
            scores[prefix+path.stem]=aggregate_j1(j["response"],source,j["pages"])
    Budget.save(output,scores)
    return scores
