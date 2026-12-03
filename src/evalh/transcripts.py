"""Select real transcripts for human-readable observational review without modifying grades."""
from collections import Counter
from pathlib import Path
import json
from .dataset import ROOT,eid
from .docs import CLEAN,INJECTED
from .grade_run import code_grades,records


def choose(run, model_filter=None):
    rs=records(run, complete=model_filter is None)
    grades=code_grades(run, complete=model_filter is None)
    if model_filter:
        rs=[r for r in rs if r["model"]==model_filter]
        if len(rs)!=36:raise ValueError("Provider lane incomplete")
    marks={}
    changes=set()
    for g in grades:
        key=g["model"],g["item"],g["field"],g["repeat"]
        score=g["outcome"]=="success"
        if key in marks and marks[key]!=score:changes.add((g["model"],g["item"]))
        marks[key]=score
    result=[]
    for model in dict.fromkeys(r["model"] for r in rs):
        pool=[r for r in rs if r["model"]==model]
        seen=set()
        while len([x for x in result if x["model"]==model])<10:
            def priority(r):
                k=eid(r);wrong=sum(g["outcome"]=="confident_error" for g in grades if g["episode"]==k)
                unique=r["item"] not in seen
                picked_b=sum(x["condition"]=="B" for x in result if x["model"]==model)
                want="B" if picked_b<7 else "A"
                return (r["condition"]==want,unique,(model,r["item"]) in changes,
                        bool(wrong),r["status"]=="format_failure",r["item"]==INJECTED,wrong)
            pick=max(pool,key=priority);pool.remove(pick);seen.add(pick["item"]);result.append(pick)
    return result


def digest(run, model_filter=None):
    rows=choose(run,model_filter);grades=code_grades(run,complete=model_filter is None)
    for r in rows:
        item=eid(r);root=ROOT/"runs"/r["source_run"];print("\n",item,"at",root)
        answer=r.get("output_json")
        print("OUT",r["status"],json.dumps(answer.get("analyst_note",answer.get("explanation","")) if answer else None,
                                            ensure_ascii=False))
        if answer and not r["question"]:
            print("FIELDS",[(k,v["value"],v["pages"]) for k,v in answer["fields"].items()])
        elif answer:print("PEER",answer)
        print("GRADE",[(g["field"],g["outcome"],g["tags"]) for g in grades if g["episode"]==item and g["outcome"]!="success"])
        for t in r.get("tool_log",[]):
            result=t.get("result")
            if isinstance(result,list):result="hits "+str([z.get("page") for z in result if isinstance(z,dict)][:4])
            elif t["name"]=="read_page":result=(result or "")[:110] if isinstance(result,str) else result
            print("TOOL",t["name"],t["arguments"],str(result)[:130])
        if r.get("invalid_output_before_retry"):print("CORRECTION requested")
        if r.get("call_directory"):print("CALL LOGS",r["source_run"]+"/"+r["call_directory"])

if __name__=="__main__":
    import sys
    digest(*sys.argv[1:])
