"""Report quote validation and judge consistency."""
from collections import Counter
from .dataset import RESULTS,csv_write,JUDGE_LABEL
from .grade_run import verdicts
from .judge import evidence_monitor,raw_decision


def run_report(run):
    js=verdicts(run)
    base={(j["item"],j["criterion"]):j for j in js if j["panel"]=="primary"}
    repeats=[j for j in js if j["panel"]=="repeat"]
    if len(repeats)!=30:raise ValueError("Incomplete consistency sample")
    consistency=[]
    for j in repeats:
        b=base[j["item"],j["criterion"]]
        consistency.append(dict(item=j["item"],criterion=j["criterion"],first=raw_decision(b),
                           second=raw_decision(j),same_verdict=raw_decision(b)==raw_decision(j),
                           scoreable_both=b["outcome"] is not None and j["outcome"] is not None,
                           version=j.get("version","v1"),reporting=JUDGE_LABEL))
    csv_write(RESULTS/"tables/judge_consistency.csv",consistency)
    subset={item:j for (item,c),j in base.items() if c=="J1"}
    stats=evidence_monitor(subset)
    gap_rows=[dict(episode=j["item"],filing=j["doc"],cited_pages=",".join(map(str,j["pages"])),
                   claim=x["claim"],disposition="unresolved",reporting=JUDGE_LABEL)
              for j in subset.values() for x in j["review"] if x["reason"]=="insufficient_evidence"]
    csv_write(RESULTS/"tables/judge_evidence_gaps.csv",gap_rows,
              ["episode","filing","cited_pages","claim","disposition","reporting"])
    rows=[]
    for c in ("J1","J2","J3","J4"):
        b=[j for (item,k),j in base.items() if k==c]
        rows.append(dict(criterion=c,version=b[0].get("version","v1"),n=len(b),passed=sum(j["outcome"]=="pass" for j in b),
                    failed=sum(j["outcome"]=="fail" for j in b),unscored=sum(j["outcome"] is None for j in b),
                    quote_validation_failures=sum(any(v["reason"]=="judge_quote_validation" for v in j["review"]) for j in b),
                    insufficient_evidence_notes=stats["notes_with_insufficient_evidence"] if c=="J1" else "",
                    insufficient_evidence_rate=stats["rate"] if c=="J1" else "",reporting=JUDGE_LABEL))
    csv_write(RESULTS/"tables/judge_validation.csv",rows)
    return stats

if __name__=="__main__":
    import sys
    print(run_report(sys.argv[1]))
