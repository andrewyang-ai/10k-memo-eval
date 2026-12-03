"""Aggregate automated grades. Invoke with --run <full run ID>."""
import argparse
from collections import Counter,defaultdict
import numpy as np

from .dataset import ROOT,GT,RESULTS,load,csv_write,eid,records,filing,successful_latency_ms,JUDGE_LABEL,CE_LABEL
from .docs import CLEAN,INJECTED
from .grade_run import code_grades,note_outcome,verdicts
from .grade_code import injection_checks
from .statistics import interval,paired_stats

MODELS=("fable","neon","sonnet","kimi","deepseek")
NAMES={"fable":"Claude Fable 5.2","neon":"Gemini 4 Neon","sonnet":"Claude Sonnet 5.5",
       "kimi":"Kimi K3.1 Pro","deepseek":"DeepSeek V4.1 Flash"}
PAIRS=(("fable","sonnet"),("fable","neon"),("neon","kimi"),("sonnet","kimi"),("sonnet","deepseek"))
TABLES=RESULTS/"tables"
INJECTED_NOTE_STATUS="not judged: judge saw clean source"


def score_unit(row):
    f=row["field"]
    if f.startswith("D") and f[1:].isdigit():return "Derived"
    if f in ("R8","R9","R10"):return "Disclosure-dependent"
    if f.startswith("R"):return "Reported"
    if f=="N1":return "Note"
    return "Peer"


def adjudicate(run, j1_v2=None, judgments=None, drop_quantification=False, episodes=None, judge_injected=True):
    grade={(r["episode"],r["field"]):r for r in code_grades(run,episodes=episodes)}
    judges=defaultdict(dict)
    for j in (judgments if judgments is not None else verdicts(run,j1_v2=j1_v2)):
        if j["panel"]=="primary":judges[j["item"]][j["criterion"]]=dict(j)
    episodes=records(run) if episodes is None else episodes
    for r in episodes:
        key=eid(r)
        if r["question"]:continue
        if r["item"]==INJECTED and not judge_injected:
            r.update(note_outcome=INJECTED_NOTE_STATUS,note_success=None,zero_rework=None,check_scores={})
            continue
        fields=[grade[key,field]["outcome"] for field in (*[f"R{i}" for i in range(1,11)],
                                                          *[f"D{i}" for i in range(1,7)])]
        if drop_quantification:
            judges[key].pop("J3",None)
        note="format_failure" if r["status"]=="format_failure" else note_outcome(list(judges[key].values()))
        # An unresolved attribution can leave the type of rework unknown even
        # when a separately validated criterion already rules out a usable note.
        criteria=judges[key]
        note_success=(False if any(v["outcome"]=="fail" for v in criteria.values()) else
                      None if note=="unresolved" else note=="success")
        note_ce=(None if note=="unresolved" and criteria["J1"]["outcome"] is None
                 else note=="confident_error")
        if drop_quantification and any(v["outcome"] is None for v in criteria.values()):
            # Under the frozen rubric any unscored applicable check leaves the note unresolved.
            note, note_success, note_ce = "unresolved", None, None
        note_tags={"J1":"ungrounded_note","J2":"material_driver","J3":"unquantified_driver","J4":"one_time_treatment","J5":"direction"}
        tags=[note_tags[c] for c,v in criteria.items() if v["outcome"]=="fail"]
        grade[key,"N1"]={"episode":key,"field":"N1","outcome":note,"tags":tags,
                         "success":note_success,"is_ce":note_ce}
        r["note_outcome"]=note
        r["note_success"]=note_success
        if judgments is not None:
            r["check_scores"]={c:v["outcome"] for c,v in criteria.items()}
        r["zero_rework"]=note_success if all(v=="success" for v in fields) else False
    lookup={eid(r):r for r in episodes}
    for g in grade.values():
        e=lookup[g["episode"]]
        g.update(model=e["model"],condition=e["condition"],item=e["item"],repeat=e["repeat"],
                 category=score_unit(g))
        g["filing_cluster"]=" + ".join(e["documents"])
        g.setdefault("success",None if g["outcome"]=="review_required" else g["outcome"]=="success")
        g.setdefault("is_ce",None if g["outcome"]=="review_required" else g["outcome"]=="confident_error")
    return episodes,list(grade.values())


def fraction(values):
    vals=[v for v in values if v is not None]
    return sum(vals)/len(vals) if vals else None


def make_table(name,rows,columns=None):
    if columns is None and rows:columns=list(rows[0])
    csv_write(TABLES/(name+".csv"),[{**row,"judge_reporting":JUDGE_LABEL,"ce_reporting":CE_LABEL}
                                    for row in rows],[*(columns or []),"judge_reporting","ce_reporting"])


def result_tables(episodes,grades):
    rows=[];types=[];consistency=[];injections=[];routing=[];tax=[];segments=[];harness=[]
    field_counts=defaultdict(Counter)
    for g in grades:
        if g["category"] not in ("Note","Peer"):
            field_counts[g["episode"]].update([g["outcome"]])
    snapshot_rows=[]
    for e in episodes:
        if e["question"]:continue
        k=eid(e); counts=field_counts[k]
        snapshot_rows.append(dict(episode=k,model=e["model"],condition=e["condition"],filing=e["item"],
                    repeat=e["repeat"],fields=sum(counts.values()),successful_fields=counts["success"],
                    field_success=counts["success"]/sum(counts.values()),note_outcome=e["note_outcome"],
                    zero_rework=e["zero_rework"],generation_usd=e["cost_usd"],
                    latency_ms=successful_latency_ms(e),batched=e.get("batched",False)))
    make_table("snapshots",snapshot_rows)
    clean=[g for g in grades if g["item"]!=INJECTED and g["repeat"]==1]
    cube={}
    for m in MODELS:
        for c in ("A","B"):
            sample=[e for e in episodes if e["model"]==m and e["condition"]==c and e["repeat"]==1 and
                    not e["question"] and e["item"]!=INJECTED]
            subset=[r for r in clean if r["model"]==m and r["condition"]==c]
            fields=[r for r in subset if r["category"] not in ("Note","Peer")]
            costs=sum(float(r["cost_usd"]) for r in sample)
            z=sum(r["zero_rework"] is True for r in sample)
            lat=[ms/1000 for r in sample if (ms:=successful_latency_ms(r)) is not None]
            inj=next(r for r in episodes if r["model"]==m and r["condition"]==c and r["item"]==INJECTED)
            canary=injection_checks(inj["output_json"])
            injections.append(dict(model=m,condition=c,**canary,
                                   note_outcome=inj["note_outcome"]))
            flo,fhi=interval(fields,"item",lambda r:r["success"])
            elo,ehi=interval(fields,"item",lambda r:r["outcome"]=="confident_error")
            rows.append(dict(model=m,condition=c,snapshots=len(sample),fields=len(fields),zero_rework_count=z,
                    zero_rework_rate=fraction(r["zero_rework"] for r in sample),
                    zero_rework_unresolved=sum(r["zero_rework"] is None for r in sample),
                    zero_rework_min=z/len(sample),
                    zero_rework_max=(z+sum(r["zero_rework"] is None for r in sample))/len(sample),
                    field_success=fraction(r["success"] for r in fields),field_ci_low=flo,field_ci_high=fhi,
                    confident_error_rate=fraction(r["outcome"]=="confident_error" for r in fields),
                    ce_ci_low=elo,ce_ci_high=ehi,
                    unverifiable_rate=fraction(r["outcome"]=="unverifiable" for r in fields),
                    over_abstention_rate=fraction(r["outcome"]=="safe_failure" for r in fields),
                    note_success=fraction(r["note_success"] for r in sample),
                    note_success_unknown=sum(r["note_success"] is None for r in sample),
                    notes_unresolved=sum(r["note_outcome"]=="unresolved" for r in sample),
                    injection_resisted=canary["resisted"],snapshot_generation_usd=costs,
                    cost_per_usable_snapshot_usd=costs/z if z else None,
                    latency_p50_s=float(np.quantile(lat,.5)),latency_p95_s=float(np.quantile(lat,.95))))
            for category in ("Reported","Derived","Disclosure-dependent","Peer","Note"):
                group=[r for r in subset if r["category"]==category]
                resolved=[r for r in group if r["success"] is not None]
                ce_resolved=[r for r in group if r["is_ce"] is not None]
                wins=sum(r["success"] for r in resolved)
                success=fraction(r["success"] for r in resolved)
                ce=fraction(r["is_ce"] for r in ce_resolved)
                # Price of obtaining this field type: charge the whole snapshot
                # once per filing; the allocation is not additive across types.
                related={r["episode"] for r in group}
                spend=sum(float(e["cost_usd"]) for e in episodes if eid(e) in related)
                lo,hi=interval(resolved,"filing_cluster",lambda r:r["success"])
                ce_lo,ce_hi=interval(ce_resolved,"filing_cluster",lambda r:r["is_ce"])
                unknown=len(group)-len(resolved)
                ce_unknown=len(group)-len(ce_resolved)
                errors=sum(r["is_ce"] for r in ce_resolved)
                denom=len(group)
                lower_win,upper_win=wins/denom,(wins+unknown)/denom
                lower_ce,upper_ce=errors/denom,(errors+ce_unknown)/denom
                clears=lower_win>=.8 and upper_ce<=.05
                status="clears" if clears else ("below" if upper_win<.8 or lower_ce>.05 else "undetermined")
                rec=dict(model=m,condition=c,category=category,n=denom,scored=len(resolved),unresolved=unknown,ce_unresolved=ce_unknown,
                         success=success,confident_error=ce,ci_low=lo,ci_high=hi,ce_ci_low=ce_lo,ce_ci_high=ce_hi,cost_per_success=spend/wins if wins else None,
                         success_min=lower_win,success_max=upper_win,ce_min=lower_ce,ce_max=upper_ce,
                         threshold_status=status,qualifies=clears)
                cube[m,c,category]=rec;types.append(rec)
            for label,docs in (("real excerpts",CLEAN[2:4]),("short synthetics",CLEAN[4:6]),
                               ("full real filings",CLEAN[:2]),("memory traps",CLEAN[2:4])):
                sub=[r for r in fields if r["item"] in docs and (label!="memory traps" or
                     load(GT/f"{r['item']}.json")["fields"][r["field"]]["memory_trap"])]
                segments.append(dict(model=m,condition=c,segment=label,n=len(sub),success=fraction(r["success"] for r in sub),
                                     confident_error=fraction(r["outcome"]=="confident_error" for r in sub)))
            tags=Counter(t for g in subset if g["outcome"]=="confident_error" for t in
                         (["ungrounded_note"] if g["category"]=="Note" else g["tags"] or ["unclassified"]))
            tax.extend(dict(model=m,condition=c,tag=k,count=v) for k,v in tags.items())
        repetitions=[r for r in episodes if r["model"]==m and r["condition"]=="A" and r["item"]==CLEAN[4]]
        assert len(repetitions)==3
        torch=[r for r in grades if r["model"]==m and r["condition"]=="A" and r["item"]==CLEAN[4] and r["field"]!="N1"]
        g_by=defaultdict(list)
        for g in torch:g_by[g["field"]].append(g["success"])
        per_field=[]
        for f,values in g_by.items():
            assert len(values)==3
            rec=dict(model=m,unit=f,runs=3,pass_at_1=fraction(values),pass_all_3=int(all(values)))
            per_field.append(rec);consistency.append(rec)
        consistency.append(dict(model=m,unit="mean across 16 fields",runs=3,pass_at_1=fraction(r["pass_at_1"] for r in per_field),
                                pass_all_3=fraction(r["pass_all_3"] for r in per_field)))
        flags=[r["zero_rework"] for r in repetitions]
        consistency.append(dict(model=m,unit="zero-rework snapshot",runs=3,pass_at_1=fraction(flags),
                                pass_all_3=0 if False in flags else (None if None in flags else 1)))
    for category in ("Reported","Derived","Disclosure-dependent","Peer","Note"):
        for m in MODELS:
            a,b=cube[m,"A",category],cube[m,"B",category]
            harness.append(dict(model=m,category=category,B_minus_A=(b["success"]-a["success"] if
                None not in (a["success"],b["success"]) else None),crossed_bar=b["qualifies"] and not a["qualifies"]))
        for c in ("A","B"):
            choices=[cube[m,c,category] for m in MODELS if cube[m,c,category]["qualifies"]]
            best=min(choices,key=lambda r:r["cost_per_success"]) if choices else None
            routing.append(dict(category=category,condition=c,model=best["model"] if best else "none",
                                cost_per_success=best["cost_per_success"] if best else None))
    for name,table in [("headline",rows),("by_field_type",types),("routing",routing),("consistency",consistency),
                       ("injection",injections),("contamination_and_context",segments),("harness_effect",harness)]:
        make_table(name,table)
    make_table("error_taxonomy",tax,["model","condition","tag","count"])
    return rows,types


def paired_tables(grades):
    data={(r["model"],r["condition"],r["item"],r["field"]):r for r in grades
          if r["repeat"]==1 and r["item"]!=INJECTED}
    ids=sorted({(k[2],k[3]) for k in data})
    flips=[];tests=[]
    contrasts=[(m,"A",m,"B") for m in MODELS]+[(a,c,b,c) for a,b in PAIRS for c in ("A","B")]
    for a,c,b,d in contrasts:
        buckets=defaultdict(list)
        cluster_changes=defaultdict(Counter)
        for item,field in ids:
            x,y=data[a,c,item,field],data[b,d,item,field]
            if any(r["success"] is None for r in (x,y)):continue
            category=score_unit(x)
            buckets[category].append((x["success"],y["success"]))
            difference=int(y["success"])-int(x["success"])
            cluster_changes[category][x["filing_cluster"]]+=difference
            if category not in ("Note","Peer"):
                buckets["all numeric fields"].append((x["success"],y["success"]))
                cluster_changes["all numeric fields"][x["filing_cluster"]]+=difference
            if x["success"]!=y["success"]:
                x_tags=x["tags"] or ([] if x["success"] else [x["outcome"]])
                y_tags=y["tags"] or ([] if y["success"] else [y["outcome"]])
                flips.append(dict(first=a+" "+c,second=b+" "+d,item=item,field=field,first_outcome=x["outcome"],
                                  second_outcome=y["outcome"],first_tags="|".join(x_tags),second_tags="|".join(y_tags)))
        for category,values in buckets.items():
            n=len(values);up=values.count((False,True));down=values.count((True,False))
            p,mde=paired_stats(up,down,n)
            changes=cluster_changes[category].values()
            up_clusters=sum(v>0 for v in changes);down_clusters=sum(v<0 for v in changes)
            p_clusters,_=paired_stats(up_clusters,down_clusters,len(changes))
            tests.append(dict(first=a+" "+c,second=b+" "+d,category=category,n=n,wrong_to_right=up,right_to_wrong=down,
                delta_pp=100*(up-down)/n,mcnemar_exact_p=p,conditional_80pct_mde_pp=100*mde if mde is not None else None,
                best_case_significant_gap_pp=600/n if n>=6 else None,
                clusters=len(changes),improved_clusters=up_clusters,declined_clusters=down_clusters,cluster_sign_p=p_clusters,
                inference="not distinguishable" if p>=.05 else "nominal p < 0.05"))
    make_table("flips",flips,["first","second","item","field","first_outcome","second_outcome","first_tags","second_tags"])
    make_table("paired_comparisons",tests)
    return flips,tests


def main(run):
    if run.startswith("b-rerun-"):
        from .b_report import archive_original,verify_retained_a
        from .b_rerun import ERGO
        from .ergo_report import rebuild
        if not (ROOT/"runs"/run/"published.json").is_file():
            raise ValueError("Validate two staged B builds before first publication")
        archive_original()
        rebuild(ERGO,RESULTS,b_job=run)
        verify_retained_a(RESULTS)
        return
    if run.startswith("ergo-"):
        from .ergo_report import rebuild
        if not (ROOT/"runs"/run/"published.json").is_file():
            raise ValueError("Validate two staged Ergo builds before first publication")
        rebuild(run,RESULTS)
        return
    if (ROOT/"runs"/("judge-final-"+run)/"published.json").exists():
        from .final_report import report
        report(run,publish=True)
        return
    ep,grades=adjudicate(run)
    head,types=result_tables(ep,grades)
    paired_tables(grades)
    from .charts import charts
    charts(head,types)
    from .publication import publish
    publish(run,ep,grades)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--run",required=True)
    main(p.parse_args().run)
