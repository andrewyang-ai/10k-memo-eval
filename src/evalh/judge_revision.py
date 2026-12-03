"""Rebuild the segmented-quote scores from v1 responses and compare the two J3 runs."""
from collections import Counter
import sys

from .cost import Budget
from .dataset import ROOT,RESULTS,JUDGE_LABEL,csv_write,load
from .judge import J3_V2_LABEL,aggregate,judge_input,quote_segments,passage_matches,raw_decision


def revalidate(run):
    directory=ROOT/"runs"/("judge-"+run)
    scores={}
    counts={}
    failures=[]
    for path in sorted((directory/"judgments").glob("*.json")):
        j=load(path)
        criterion=j["criterion"]
        if criterion=="J3":continue
        score={k:j[k] for k in ("outcome","review","has_insufficient_evidence") if k in j}
        if j["response"] is not None:
            source=judge_input(criterion,j["note"],j["doc"],j["pages"])[2]
            score=aggregate(criterion,j["response"],source,j["pages"])
        scores[path.stem]=score
        count=counts.setdefault((j["panel"],criterion),Counter())
        count["n"]+=1
        count["previously_unscored"]+=j["outcome"] is None
        count["newly_scoreable"]+=j["outcome"] is None and score["outcome"] is not None
        count["now_unscored"]+=score["outcome"] is None
        if score["outcome"] is not None:continue
        for problem in score["review"]:
            reason=problem["reason"]
            segments=[]
            if reason=="judge_quote_validation":
                parts=quote_segments(problem["evidence_quote"])
                segments=[p for p in parts if not passage_matches(p,source)]
                reason="unmatched_quote_segment" if parts else "empty_required_quote"
            failures.append(dict(panel=j["panel"],criterion=criterion,episode=j["item"],reason=reason,
                    claim=problem.get("claim",problem.get("item","")),
                    unmatched_segments=" | ".join(segments),reporting=JUDGE_LABEL))
    Budget.save(directory/"segmented_scores.json",scores)
    csv_write(RESULTS/"tables/quote_revalidation.csv",
              [dict(panel=p,criterion=c,**v,reporting=JUDGE_LABEL) for (p,c),v in sorted(counts.items())])
    csv_write(RESULTS/"tables/quote_remaining_failures.csv",failures,
              ["panel","criterion","episode","reason","claim","unmatched_segments","reporting"])
    for k,v in sorted(counts.items()):print(k,dict(v))


def compare_j3(run):
    old=ROOT/"runs"/("judge-"+run)/"judgments"
    new=ROOT/"runs"/("judge-j3-v2-"+run)/"judgments"
    rows=[]
    for path in sorted(old.glob("*.json")):
        first=load(path)
        if first["criterion"]!="J3" or first["panel"]=="informal":continue
        second=load(new/path.name)
        for key in ("panel","item","doc","criterion","note","pages"):
            if first[key]!=second[key]:raise ValueError("J3 comparison inputs differ")
        rows.append(dict(panel=first["panel"],episode=first["item"],v1_verdict=raw_decision(first),
                         v2_verdict=raw_decision(second),v1_score=first["outcome"] or "unscored",
                         v2_score=second["outcome"] or "unscored",version=J3_V2_LABEL,reporting=JUDGE_LABEL))
    csv_write(RESULTS/"tables/j3_comparison.csv",rows)
    totals=[]
    for panel in ("primary","repeat"):
        sub=[r for r in rows if r["panel"]==panel]
        for version in ("v1","v2"):
            outcomes=Counter(r[version+"_score"] for r in sub)
            totals.append(dict(panel=panel,version="J3 v1" if version=="v1" else J3_V2_LABEL,
                               n=len(sub),passed=outcomes["pass"],failed=outcomes["fail"],
                               unscored=outcomes["unscored"],reporting=JUDGE_LABEL))
    csv_write(RESULTS/"tables/j3_versions.csv",totals)


if __name__=="__main__":
    if sys.argv[1]=="revalidate":revalidate(sys.argv[2])
    elif sys.argv[1]=="compare":compare_j3(sys.argv[2])
    else:raise SystemExit("Expected revalidate or compare")
