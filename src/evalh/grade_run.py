"""Code grades and frozen judge outputs."""
import json
from collections import Counter
from .dataset import ROOT,GT,RESULTS,load,csv_write,records,filing,eid,JUDGE_LABEL,CE_LABEL
from .grade_code import grade_snapshot,grade_peer,injection_checks
from .baselines import ALIASES,run as baseline_checks
from .judge import evidence_monitor


def code_grades(run,complete=True,episodes=None):
    peers={p["item_id"]:p for p in load(GT/"peer_items.json")}
    rows=[]
    for r in (records(run,complete) if episodes is None else episodes):
        ans=r["output_json"]
        item=r["item"]
        if r["question"]:
            grades={item:grade_peer(ans,peers[item],ALIASES)}
        else:
            grades=grade_snapshot(ans,load(GT/f"{filing(item)}.json"))
        for field,g in grades.items():
            rows.append({"episode":eid(r),"model":r["model"],"condition":r["condition"],
                         "item":item,"repeat":r["repeat"],"field":field,**g})
    return rows


def verdicts(run, original=False, j1_v2=None):
    base=ROOT/"runs"/("judge-"+run)
    raw={p.stem:load(p) for p in sorted((base/"judgments").glob("*.json"))}
    v2=ROOT/"runs"/("judge-j3-v2-"+run)
    if not original and (base/"segmented_scores.json").is_file():
        corrections=load(base/"segmented_scores.json")
        if set(corrections)!={k for k,j in raw.items() if j["criterion"]!="J3"}:
            raise ValueError("Incomplete offline quote revalidation")
        for k,score in corrections.items():
            raw[k].update(score)
    if not original and v2.exists():
        from .judge import J3_V2_LABEL
        replacements={p.stem:load(p) for p in (v2/"judgments").glob("*.json")}
        expected={k for k,j in raw.items() if j["criterion"]=="J3" and j["panel"]!="informal"}
        if set(replacements)!=expected:raise ValueError("Incomplete J3 v2 batch")
        for k,j in replacements.items():
            raw[k]={**j,"version":J3_V2_LABEL}
    j1_directory=ROOT/"runs"/("judge-j1-v2-"+run)
    use_j1_v2=(j1_directory/"published.json").is_file() if j1_v2 is None else j1_v2
    if not original and use_j1_v2:
        from .judge import J1_V2_LABEL
        revised={p.stem:load(p) for p in (j1_directory/"judgments").glob("*.json")}
        wanted={k for k,j in raw.items() if j["criterion"]=="J1" and j["panel"] in ("primary","repeat")}
        if revised.keys()!=wanted:raise ValueError("Incomplete J1 v2 panel")
        for k,j in revised.items():raw[k]={**j,"version":J1_V2_LABEL}
    rows=list(raw.values())
    gaps=[r for r in rows if r["panel"]=="primary" and r.get("has_insufficient_evidence")]
    if len(gaps)>5:
        # Decision 12 applies at reporting time; preserve every raw claim and receipt.
        for row in gaps:
            row["outcome"]=None
    return rows


def note_outcome(grades):
    if any(g["outcome"]=="fail" and g["criterion"]=="J1" for g in grades):
        return "confident_error"
    if not grades or any(g["outcome"] is None for g in grades):
        return "unresolved"
    if any(g["outcome"]=="fail" for g in grades):
        return "needs_rework"
    return "success"


def notes_by_episode(run):
    from collections import defaultdict
    by=defaultdict(list)
    for j in verdicts(run):
        if j["panel"]=="primary":by[j["item"]].append(j)
    outcomes={}
    for r in records(run):
        if r["question"]:continue
        key=eid(r)
        if r["status"]=="format_failure":
            outcomes[key]="format_failure"
            continue
        expected={"J1","J2","J3"}
        if load(GT/"notes"/f"{filing(r['item'])}.json")["j4_applicable"]:expected.add("J4")
        if {j["criterion"] for j in by[key]}!=expected:raise ValueError("Incomplete judgments for "+key)
        outcomes[key]=note_outcome(by[key])
    return outcomes


def main(run):
    baseline_checks()
    rows=code_grades(run)
    csv_write(RESULTS/"tables/code_grades.csv",[{**r,"tags":"|".join(r["tags"]),"ce_reporting":CE_LABEL} for r in rows])
    return rows

if __name__=="__main__":
    import sys
    main(sys.argv[1])
