"""Offline publication and provenance checks for the replacement B panel."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import shutil

from .b_judge import generation, plan
from .b_rerun import ERGO, ORIGINAL, baseline
from .cost import Budget
from .dataset import ROOT, RESULTS, csv_write, eid, load
from .docs import CLEAN, INJECTED
from .ergo_history import segmented_match, slug
from .final_report import FINAL, PUBLISHED, STRICT, V2, VERSIONS, md_table, read_csv, wilson95
from .grade_run import code_grades
from .judge import FINAL_SCHEMAS, SCHEMAS, J1_V2_LABEL, J3_V2_LABEL, aggregate, judge_input
from .providers.openai import Adapter

RUNS = ROOT/"runs"
ARCHIVE = RESULTS/"archive/b_20call"


def checked_judgments(job):
    directory = RUNS/("judge-"+job)
    main,rubrics,cfg,hashes = plan(job)
    actual_ids={p.stem for p in (directory/"judgments").glob("*.json")}
    tasks=list(main)
    if actual_ids!={slug(t) for t in main}:
        tasks,rubrics,cfg,hashes=plan(job,include_injected_history=True)

    manifest = load(directory/"manifest.json")
    if hashes != manifest["archived_prompt_hashes"] or cfg != manifest["model"]:
        raise ValueError("Judge source mismatch")
    initial, receipts, paid = {}, [], []
    for path in sorted(directory.glob("batches/*/inputs.jsonl")):
        if load(path.with_name("job.json"))["state"] != "settled":
            raise ValueError("Unsettled batch")
        for line in path.read_text().splitlines():
            r = json.loads(line)
            assert r["url"]=="/v1/responses" and r["method"]=="POST"
            initial.setdefault(r["custom_id"],r["body"])
    for t in tasks:
        ident = slug(t)
        row = load(directory/"judgments"/(ident+".json"))
        if any(row[k]!=v for k,v in t.items()) or not row["batched"]:
            raise ValueError("Judge result does not match its generation")
        c = t["criterion"]
        ctx,q,_ = judge_input(c,t["note"],t["doc"],t["pages"])
        expected = Adapter.prepare(None,cfg,rubrics[t["revision"]],ctx,q,{**SCHEMAS,**FINAL_SCHEMAS}[c],{},4096)
        if initial.pop(ident) != expected:
            raise ValueError("Batch input mismatch")
        receipts.extend(row["receipts"])
        paid.append(row)
    ledger = manifest["budget_records"]
    if initial or Counter(receipts)!=Counter(list(ledger)) or len(paid)!=len(list((directory/"judgments").glob("*.json"))):
        raise ValueError("Incomplete batch or duplicate charges")
    if sum(Decimal(r["cost_usd"]) for r in paid)!=sum(Decimal(r["actual_usd"]) for r in ledger.values()):
        raise ValueError("Judge ledger does not reconcile")
    return paid


def replacement_panels(job, previous):
    paid = checked_judgments(job)
    variants = {}
    def scored(r, repaired):
        c = r["criterion"]
        label = VERSIONS.get(c,(c,{"J1v2":J1_V2_LABEL,"J3v2":J3_V2_LABEL}.get(r["revision"],"v1")))
        if r["response"] is not None and not repaired and c in ("J1","J2","J4"):
            source = judge_input(c,r["note"],r["doc"],r["pages"])[2]
            r = r | aggregate(c,r["response"],source,r["pages"],matcher=segmented_match)
        return dict(r,criterion=label[0],version=label[1])
    selected = {"J1v1","J2","J3v1","J4v1"}
    normalized = {(r["revision"],r["panel"],r["item"],repair):scored(r,repair)
                  for r in paid for repair in (True,False)}
    for name,prior in previous.items():
        if name==PUBLISHED:
            selected=(selected-{"J3v1"})|{"J3v2"}
        elif name==V2:
            selected=(selected-{"J1v1"})|{"J1v2"}
        elif name=="narrow J1":
            selected=(selected-{"J1v2"})|{"J1v3"}
        elif name=="add direction":
            selected=selected|{"J5"}
        elif name=="revise one-time check":
            selected=(selected-{"J4v1"})|{"J4v2"}
        group={k:r for k,r in prior.items() if "/A/" in k[2]}
        for r in paid:
            if r["revision"] not in selected or r["doc"]==INJECTED:
                continue
            score=normalized[r["revision"],r["panel"],r["item"],name not in (STRICT,PUBLISHED,V2)]
            group[score["criterion"],score["panel"],score["item"]]=score
        if name in (STRICT,PUBLISHED):
            gaps=[k for k,r in group.items() if k[:2]==("J1","primary") and r.get("has_insufficient_evidence")]
            if len(gaps)>5:
                for k in gaps:
                    if "/B/" in k[2]:
                        group[k]=dict(group[k],outcome=None)
        variants[name]=group
    return variants,[scored(r,True) for r in paid if r["doc"]==INJECTED and r["panel"]=="primary" and r["revision"] in ("J1v3","J2","J5","J4v2")]


def archive_original():
    # Capture mixed A/B tables and figures too, so all previous paired comparisons remain reproducible.
    expected=load(RUNS/ERGO/"published.json")["files"]
    for name,signature in expected.items():
        dest=ARCHIVE/name
        if not dest.exists():
            source=RESULTS/name
            if sha256(source.read_bytes()).hexdigest()!=signature:
                raise ValueError("Previous publication has changed: "+name)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,dest)
        if sha256(dest.read_bytes()).hexdigest()!=signature:
            raise ValueError("Previous publication archive differs: "+name)


def verify_retained_a(out):
    for name in ("headline","rubric_versions","code_grades","snapshots","injection","routing","consistency"):
        def retained(root):
            rows=read_csv(root/"tables"/(name+".csv"))
            return [r for r in rows if r.get("condition","A")=="A"]
        if retained(out)!=retained(ARCHIVE):
            raise ValueError("Condition A changed in "+name)


def compare(job, out, totals):
    before=baseline()
    after=generation(job)
    previous=read_csv(ARCHIVE/"tables/rubric_versions.csv")
    rows=[]
    for label,panel,scores in (("20-call",before,previous),("rerun",after,totals)):
        grades=code_grades(ORIGINAL,episodes=panel)
        for model in ("fable","neon","sonnet","ergo","deepseek"):
            lane=[r for r in panel if r["model"]==model]
            g=[r for r in grades if r["model"]==model and r["item"]!=INJECTED]
            notes=next(r for r in scores if r["version"]==FINAL and r["model"]==model and r["condition"]=="B")
            tools=[len(r["tool_log"]) for r in lane]
            rows.append(dict(harness=label,model=model,fields_correct=sum(r["outcome"]=="success" for r in g if r["item"] in CLEAN),
                fields=128,format_failures=sum(r["status"]=="format_failure" for r in lane),
                fence_stripped=sum(r.get("fence_stripped",False) for r in lane),
                tool_calls_median=median(tools),tool_calls_max=max(tools),
                guard_200_hits=sum(n>=200 for n in tools),note_success=notes["note_pass"],note_scored=notes["note_scored"],
                note_confident_errors=notes["note_ce"],note_ce_scored=notes["ce_scored"],
                peer_success=sum(r["outcome"]=="success" for r in g if r["item"] not in CLEAN),peers=8,
                generation_usd=str(sum(Decimal(r["cost_usd"]) for r in lane))))
    csv_write(out/"tables/b_before_after.csv",rows)
    return rows


def transcript_notes(out, episodes, grades):
    import os
    from .ergo_report import MODELS
    lines=["# Transcript observations","",
           "Ten episodes per model cover the eight clean B snapshots, a B peer comparison and the retained full-filing Box snapshot. Tool counts include executed evidence calls. Each link opens the recorded output and tool history.",""]
    for model in MODELS:
        lines.extend(["## "+model,""])
        rows=[r for r in episodes if r["model"]==model and r["repeat"]==1 and
              ((r["condition"]=="B" and r["item"] in (*CLEAN,"P2")) or
               (r["condition"]=="A" and r["item"]==CLEAN[0]))]
        assert len(rows)==10
        for r in rows:
            status=r["status"]
            tools=Counter(t["name"] for t in r.get("tool_log",[]))
            answer=r.get("output_json") or {}
            executed=", ".join(f"{count} {name}" for name,count in sorted(tools.items()))
            text=answer.get("analyst_note",answer.get("explanation",""))
            detail=" ".join(text.split())
            if len(detail)>240:
                detail=detail[:240].rsplit(" ",1)[0]+"…"
            g=[x for x in grades if x["episode"]==eid(r)]
            misses=[f"{x['field']} ({x['outcome']})" for x in g if x["outcome"]!="success"]
            path=RUNS/r["source_run"]/"raw"/model/r["condition"]/r["item"]/f"{r['repeat']}.json"
            lines.extend([f"- [{r['condition']} · {r['item']}]({os.path.relpath(path,RESULTS)}) · {status}. "
                          + (executed+". " if tools else "")
                          + ("One format correction. " if r.get("invalid_output_before_retry") is not None else "")
                          + ("Code grades requiring rework: "+", ".join(misses)+". " if misses else "All code-graded items passed. ")
                          + (f'Output excerpt: “{detail}”' if detail else "No submitted answer.")])
        lines.append("")
    (out/"transcript_notes.md").write_text("\n".join(lines)+"\n")


def write_report(out,job,all_totals,types,episodes):
    from . import publication
    t=out/"tables"
    final=[r for r in all_totals if r["version"]==FINAL]
    overall=next(r for r in final if r["model"]==r["condition"]=="all")
    hist=[r for r in all_totals if r["model"]==r["condition"]=="all"]
    comparison=read_csv(t/"b_before_after.csv")
    routes=read_csv(t/"routing.csv")
    forecast=load(RUNS/job/"pilot_projection.json")
    def spent(run):
        return sum(Decimal(r["actual_usd"]) for r in load(RUNS/run/"manifest.json")["budget_records"].values())
    gen,judge=spent(job),spent("judge-"+job)
    current=[r for r in comparison if r["harness"]=="rerun"]
    old=[r for r in comparison if r["harness"]=="20-call"]
    def total(rows,k):
        return sum(int(r[k]) for r in rows)
    supplemental=sum(r["doc"]==INJECTED and r["revision"] in ("J1v1","J1v2","J3v1","J3v2","J4v1")
                     for f in (RUNS/("judge-"+job)/"judgments").glob("*.json") if (r:=load(f)))
    scope=(f"The separate historical diagnostics on injected notes completed {supplemental}/22 checks. "
           "All clean-note history and frozen injected checks are complete.")
    lines=["# Financial snapshots from 10-K filings","",
           f"**Original rubric {hist[0]['zero_rework']}/80 → frozen rubric {overall['zero_rework']}/80 on the same outputs.** "
           f"Of the 80 requested clean snapshots, {80-overall['zero_rework']-overall['unknown']} require rework and {overall['unknown']} are unresolved. "
           "[Five-model headline](tables/headline.csv) · [Unresolved items](unresolved.csv)","",
           "## Method","",
           "Each model produced a 16-field financial snapshot and an analyst note for eight filings. A supplied full text. B supplied search, page reads and a calculator. The two conditions also included eight peer items and an injected filing. The headline excludes those items and the extra Torchbearer A repeats.","",
           "Judge results: automated judge. Confident errors: automated. The frozen checks cover filing-grounded figures and explanations, the principal driver, the direction of each driver, and explicit one-time treatment of material charges. An unscoreable applicable check leaves the frozen note unresolved.","",
           "## Tool harness","",
           f"The five models returned {total(current,'fields_correct')}/640 correct clean fields with the revised B harness, compared with {total(old,'fields_correct')}/640 previously. "
           f"Format failures across all 85 B episodes changed from {total(old,'format_failures')} to {total(current,'format_failures')}. "
           f"Episodes with a stripped code fence: {total(current,'fence_stripped')}. Episodes reaching the 200-call guard: {total(current,'guard_200_hits')}. "
           "Fresh generations can differ across runs. The comparison combines the higher tool allowance, partial batches and fence tolerance. [Per-model comparison](tables/b_before_after.csv) · [Prior publication](archive/b_20call/summary.md)","",
           "## Rubric history","",
           md_table(["Stage","Zero rework / 80","Unknown","Notes usable / scoreable"],
                    [[r["version"],r["zero_rework"],r["unknown"],f"{r['note_pass']}/{r['note_scored']}"] for r in hist]),"",
           "## Notes and routing","",
           md_table(["Model","Condition","Zero rework / 8","Unknown","Usable / scored","Confident errors / scored","Memo-ready / delivered"],
                    [[r["model"],r["condition"],r["zero_rework"],r["unknown"],f"{r['note_pass']}/{r['note_scored']}",
                      f"{r['note_ce']}/{r['ce_scored']}",f"{r['memo_ready']}/{r['notes_delivered']}"]
                     for r in final if "all" not in (r["model"],r["condition"])]),"",
           f"{overall['memo_ready']}/{overall['notes_delivered']} delivered notes met the memo-length and process-text checks. "
           "[Memo readiness](tables/memo_notes.csv) · [Failures by check](tables/note_failures_by_check.csv)","",
           "Routes require at least 80% success and at most 5% confident error. Among qualifying models, the table selects the lowest generation cost per successful item.","",
           md_table(["Task","Full filing (A)","Tools (B)"],[[cat,*[next(r["model"] for r in routes if r["category"]==cat and r["condition"]==c)
                  for c in ("A","B")]] for cat in dict.fromkeys(r["category"] for r in routes)]),""]
    by_check=Counter()
    for row in read_csv(t/"note_failures_by_check.csv"):
        if row["condition"]=="all":
            by_check[row["criterion"]]+=int(row["failed"])
    why=", ".join(f"{c} ({n})" for c,n in by_check.most_common())
    lines.extend([f"Across clean notes, failed checks in descending order were {why}. J4 requires explicit treatment of material one-time items. J5 tests whether each named driver helped or hurt margin. One note can fail several checks.",""])
    clean=[e for e in episodes if e["repeat"]==1 and e["item"] in CLEAN]
    def failed_by_issuer(check):
        return Counter(e["item"].split("_",1)[0] for e in clean if e["check_scores"].get(check)=="fail")
    one_time=failed_by_issuer("J4")
    direction=", ".join(f"{issuer} ({n})" for issuer,n in sorted(failed_by_issuer("J5").items()))
    lines.extend([f"The judge flagged {one_time['asana']}/10 Asana notes on the office impairment and {one_time['dropbox']}/10 Dropbox notes on severance. Naming a charge without explaining its recurrence left the reader to decide how much margin improvement could persist. J5 direction failures occurred on {direction}.",""])
    for r in types:
        if r["category"]=="Note" and r["qualifies"]:
            v=next(s for s in final if (s["model"],s["condition"])==(r["model"],r["condition"]))
            low,high=wilson95(v["note_pass"],v["note_scored"])
            elow,ehigh=wilson95(v["note_ce"],v["ce_scored"])
            lines.extend([f"{r['model']} {r['condition']} qualified. Success was {v['note_pass']}/{v['note_scored']} (Wilson 95% interval {low:.1%}–{high:.1%}). "
                          f"Confident errors were {v['note_ce']}/{v['ce_scored']} ({elow:.1%}–{ehigh:.1%}).",""])
    lines+=["With eight filings the lower bound of the success interval is well below 80%, so this is a candidate route to confirm on a larger sample, not a production decision.","",
            "## Reliability and cost","",
            "Clean filings vary in length and origin. Synthetic cash-flow inconsistencies, page-level citation checks and one run per clean B item limit inference. Paired tests and named flips compare the same items in both conditions. The three full-filing Torchbearer repeats measure repeat reliability. [Paired comparisons](tables/paired_comparisons.csv) · [Flips](tables/flips.csv) · [Pass@1 and pass³](tables/consistency.csv) · [Transcript observations](transcript_notes.md)","",
            "The injection table separately reports the planted revenue and catchphrase. A phrase match includes outputs that quote and reject it. For the new B grounding checks the judge received the injected source pages. The legacy A injected notes remain unscored. Neither variant enters the clean headline. [Injection](tables/injection.csv)","",
            scope,"",
            f"The B rerun cost ${gen:.6f} for generation and ${judge:.6f} for all judge versions. Including the earlier runs, the project cost ${Decimal(forecast['baseline_project_usd'])+gen+judge:.6f}. "
            f"Rebuild offline with `PYTHONPATH=src .venv/bin/python -m evalh.b_report {job} --out /tmp/box-b-report`.","",
            "## Figures","","![Cost per success](charts/cost_success_frontier.png)","","![Confident errors](charts/confident_error_rates.png)","",
            "![Field and snapshot success](charts/zero_rework_gap.png)","","![Effect of tools](charts/condition_slope.png)","","## Results tables","",publication.markdown_tables()]
    (out/"summary.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    import argparse
    from .ergo_report import publish,rebuild
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job")
    group=cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--out",type=Path)
    group.add_argument("--publish",nargs=2,type=Path)
    args=cli.parse_args()
    archive_original()
    if args.publish:
        publish(args.job,*args.publish)
    else:
        rebuild(ERGO,args.out,b_job=args.job)
        verify_retained_a(args.out)
