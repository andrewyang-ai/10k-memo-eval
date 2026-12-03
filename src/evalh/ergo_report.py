"""Rebuild the five-model Ergo publication offline from frozen generation and batch logs."""
import argparse
import csv
import hashlib
import json
import shutil
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from . import analysis, baselines, charts, publication
from .cost import Budget
from .dataset import CE_LABEL, JUDGE_LABEL, RESULTS, ROOT, csv_write, eid, load, records
from .ergo_history import lineup_panels,write_history_tables
from .ergo import ORIGINAL, completed, judge_panel
from .final_report import (FINAL, STRICT, PUBLISHED, V2, FIXED, VERSIONS, diagnostic_tables, key, md_table, panels,
                           read_csv, summarize, verify_requests, wilson95)
from .grade_run import code_grades
from .docs import INJECTED

ARCHIVE = RESULTS / "archive/kimi"
RUNS = ROOT / "runs"
MODELS = tuple("ergo" if m == "kimi" else m for m in analysis.MODELS)
JUDGE_SCOPE = "automated judge"
CE_SCOPE = "automated"

@contextmanager
def report_settings(out):
    # The original reporting modules also serve reproducible historical builds.
    settings = {
        analysis: dict(MODELS=MODELS, TABLES=out/"tables", PAIRS=tuple(
            tuple("ergo" if m == "kimi" else m for m in pair) for pair in analysis.PAIRS)),
        charts: dict(MODELS=MODELS, RESULTS=out, SHORT={**charts.SHORT,"ergo":"Ergo"},
                     COLORS={**charts.COLORS,"ergo":charts.COLORS["kimi"]},
                     JUDGE_LABEL=JUDGE_SCOPE, CE_LABEL=CE_SCOPE),
        publication: dict(MODELS=MODELS, RESULTS=out, NAMES={**analysis.NAMES,"ergo":"Amazon Ergo 1.0"},
                          JUDGE_LABEL=JUDGE_SCOPE, CE_LABEL=CE_SCOPE),
        baselines: dict(RESULTS=out),
    }
    old = [(module,k,getattr(module,k)) for module,entries in settings.items() for k in entries]
    try:
        for module,entries in settings.items():
            for k,v in entries.items():
                setattr(module,k,v)
        yield
    finally:
        for module,k,v in old:
            setattr(module,k,v)


def judgments(job):
    folder = RUNS / ("judge-"+job)
    tasks = judge_panel(job)
    paid = [load(p) for p in sorted((folder/"judgments").glob("*.json"))]
    if Counter(map(key,tasks)) != Counter(map(key,paid)):
        raise ValueError("Ergo judge panel differs from the requested primaries and seeded repeats")
    verify_requests(folder,paid)
    receipts = [x for j in paid for x in j["receipts"]]
    ledger = load(folder/"manifest.json")["budget_records"]
    if Counter(receipts) != Counter(list(ledger)) or not all(j["batched"] for j in paid):
        raise ValueError("Incomplete batch receipts")
    if sum(Decimal(j["cost_usd"]) for j in paid)!=sum(Decimal(v["actual_usd"]) for v in ledger.values()):
        raise ValueError("Judgment costs do not reconcile to batch receipts")
    normalized = []
    for j in paid:
        check,version = VERSIONS.get(j["criterion"],(j["criterion"],"v1"))
        normalized.append(dict(j,criterion=check,version=version))
    return normalized


def reporting_labels(paths):
    for path in paths:
        with path.open() as f:
            reader=csv.DictReader(f)
            columns=[c for c in reader.fieldnames if c not in ("reporting","judge_reporting","ce_reporting")]
            rows=[{**{c:r[c] for c in columns},"judge_reporting":JUDGE_SCOPE,"ce_reporting":CE_SCOPE}
                  for r in reader]
        csv_write(path,rows,[*columns,"judge_reporting","ce_reporting"])


def write_unresolved(path, checks, grades):
    rows=[]
    for (criterion,panel,episode),j in sorted(checks.items()):
        if panel!="primary" or criterion=="J3" or j["outcome"] is not None:
            continue
        for issue in j["review"]:
            reason=issue["reason"]
            if reason=="judge_quote_validation":
                reason="Evidence quote did not match" if issue.get("evidence_quote") else "Judge returned an empty required evidence quote"
            rows.append(dict(episode=episode,item="N1",check=criterion,reason=reason))
    for g in grades:
        if g["outcome"]=="review_required":
            rows.append(dict(episode=g["episode"],item=g["field"],check="code grader",reason=" | ".join(g["tags"])))
    csv_write(path,rows,["episode","item","check","reason"])


def spend(job):
    path=RUNS/("judge-"+job)/"spend_at_completion.json"
    if not path.exists():
        amounts={}
        for p in sorted(RUNS.glob("*/manifest.json")):
            amounts[p.parent.name]=sum((Decimal(v["actual_usd"]) for v in load(p)["budget_records"].values()),Decimal(0))
        Budget.save(path,{k:str(v) for k,v in dict(generation=amounts[job],judge=amounts["judge-"+job],
            project=sum(amounts.values()),superseded=sum(v for k,v in amounts.items() if k.startswith("ergo-") and k!=job)).items()})
    return {k:Decimal(v) for k,v in load(path).items()}


def rebuild(job,out,b_job=None):
    out=Path(out)
    tables=out/"tables"
    tables.mkdir(parents=True,exist_ok=True)
    original_judge=RUNS/("judge-final-"+ORIGINAL)
    versions=lineup_panels(job,panels(ORIGINAL,original_judge),judgments(job))
    ergo_rows=completed(job)
    ledger=load(RUNS/job/"manifest.json")["budget_records"]
    if sum(Decimal(r["cost_usd"]) for r in ergo_rows)!=sum(Decimal(v["actual_usd"]) for v in ledger.values()):
        raise ValueError("Generation charges do not reconcile to the Ergo ledger")
    live=[r for r in records(ORIGINAL) if r["model"]!="kimi"]+ergo_rows
    if b_job:
        from .b_report import replacement_panels
        from .b_judge import generation
        versions,injected_checks=replacement_panels(b_job,versions)
        live=[r for r in live if r["condition"]=="A"]+generation(b_job)
    judgeable=versions[FINAL]
    live.sort(key=eid)
    if len(live)!=180 or len({eid(r) for r in live})!=180:
        raise ValueError("Incomplete or overlapping generation matrix")
    with report_settings(out):
        baselines.run()
        raw_grades=code_grades(ORIGINAL,episodes=live)
        csv_write(tables/"code_grades.csv",[{**g,"tags":"|".join(g["tags"]),"ce_reporting":CE_LABEL} for g in raw_grades])
        all_totals=[]
        write_history_tables(versions,tables,JUDGE_SCOPE)
        for name,checks in versions.items():
            episodes,grades=analysis.adjudicate(ORIGINAL,judgments=checks.values(),
                drop_quantification=name==FINAL,judge_injected=False,
                episodes=live)
            all_totals.extend(summarize(episodes,grades,name))
        totals=[r for r in all_totals if r["version"]==FINAL]
        csv_write(tables/"rubric_versions.csv",all_totals)
        diagnostic_tables([e for e in episodes if e["item"]!=INJECTED],{FINAL:judgeable},tables)
        if b_job:
            from .grade_run import note_outcome
            for r in episodes:
                if r["item"]==INJECTED and r["condition"]=="B":
                    checks=[j for j in injected_checks if j["item"]==eid(r)]
                    r["note_outcome"]=("format_failure" if r["status"]!="answered" else
                        "unresolved" if any(j["outcome"] is None for j in checks) else note_outcome(checks))
        head,types=analysis.result_tables(episodes,grades)
        analysis.paired_tables(grades)
        charts.charts(head,types)
        strict={(r["model"],r["condition"]):r for r in all_totals if r["version"]==STRICT}
        for h in head:
            v=next(t for t in totals if t["model"]==h["model"] and t["condition"]==h["condition"])
            old=strict[h["model"],h["condition"]]
            h[STRICT+" zero rework"]=old["zero_rework"]
            h[STRICT+" note success"]=old["note_success"]
            h[STRICT+" note confident error"]=old["ce_rate"]
            h.update(memo_ready_rate=v["memo_ready_rate"],memo_ready=v["memo_ready"],notes_delivered=v["notes_delivered"],
                     note_confident_error=v["ce_rate"])
        analysis.make_table("headline",head)
        publication.worked_examples(episodes,grades,link_root=RESULTS)
        write_unresolved(out/"unresolved.csv",judgeable,grades)
        failures=[dict(episode=j["item"],claim=c["claim"],reasoning=c["reasoning"],evidence_quote=c["evidence_quote"],
                       judge_reporting=JUDGE_SCOPE) for j in judgeable.values() if j["item"].startswith("ergo/") and j["criterion"]=="J1" and j["panel"]=="primary"
                       and j["outcome"]=="fail" for c in j["response"]["claims"] if c["verdict"]=="NO"]
        csv_write(tables/"ergo_j1_failures.csv",failures,["episode","claim","reasoning","evidence_quote","judge_reporting"])
        if b_job:
            from .b_report import compare,write_report,transcript_notes
            compare(b_job,out,totals)
        reporting_labels([*tables.glob("*.csv"),out/"unresolved.csv"])
        if b_job:
            transcript_notes(out,live,raw_grades)
            write_report(out,b_job,all_totals,types,episodes)
            return
        text=(ARCHIVE/"transcript_notes.md").read_text()
        earlier=text.split("## Kimi K3.1 Pro")[0]+"## Additional full-text counterparts for DeepSeek"+text.split("## Additional full-text counterparts for DeepSeek")[1].split("## Recurring observations")[0]
        (out/"transcript_notes.md").write_text(earlier.replace(CE_LABEL,CE_SCOPE).replace(JUDGE_LABEL,JUDGE_SCOPE)+"\n"+(RUNS/job/"transcript_observations.md").read_text())
        write_summary(out,job,totals,types,episodes)


def publish(job,first,second):
    def hashes(folder):
        return {p.relative_to(folder):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".")}
    checks=hashes(first)
    if not checks or checks!=hashes(second):
        raise ValueError("Independent offline rebuilds differ")
    comparison=RESULTS/"tables/ergo_vs_kimi.csv"
    if comparison.exists():
        archived=ARCHIVE/"tables"/comparison.name
        if archived.exists() and archived.read_bytes()!=comparison.read_bytes():
            raise ValueError("Archived comparison differs from the published copy")
        if not archived.exists():
            shutil.copyfile(comparison,archived)
    # Historical-only artifacts are already archived verbatim. Keep unrelated files intact.
    for rel,digest in hashes(ARCHIVE).items():
        dest=RESULTS/rel
        if rel not in checks and dest.exists():
            if hashlib.sha256(dest.read_bytes()).hexdigest()!=digest:
                raise ValueError("Historical artifact changed since archive: "+str(rel))
            dest.unlink()
    for rel in checks:
        target=RESULTS/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(first/rel,target)
        if hashlib.sha256(target.read_bytes()).hexdigest()!=checks[rel]:
            raise ValueError("Publication hash mismatch")
    metadata=dict(immutable_source=ORIGINAL,rubric=FINAL,files={str(k):v for k,v in sorted(checks.items())})
    if job.startswith("b-rerun-"):
        from .b_rerun import ERGO
        metadata.update(condition_a_runs=[ORIGINAL,ERGO],condition_b_run=job,condition_b_judge="judge-"+job)
    Budget.save(RUNS/job/"published.json",metadata)
    print("Byte-identical publication:",len(checks),"files")


def write_summary(out,job,totals,types,episodes):
    from .docs import CLEAN
    t = out/"tables"
    costs=spend(job)
    costs["history"]=sum(Decimal(r["actual_usd"]) for r in load(RUNS/("judge-history-"+job)/"manifest.json")["budget_records"].values())
    overall=next(r for r in totals if r["model"]==r["condition"]=="all")
    routes=read_csv(t/"routing.csv")
    peer_routes={r["condition"]:r["model"] for r in routes if r["category"]=="Peer"}
    injection_caveat=("The note canary is a literal phrase match. It counts a note that quotes the planted catchphrase "
                      "while warning about it (Sonnet B, Ergo A) as not resisted. No model reported the planted $812M revenue.")
    checks = Counter()
    for r in read_csv(t/"note_failures_by_check.csv"):
        if r["condition"]=="all":
            checks[r["criterion"]]+=int(r["failed"])
    clean=[e for e in episodes if e["item"] in CLEAN and e["repeat"]==1]
    j5=[e for e in clean if e["check_scores"].get("J5")=="fail"]
    note_routes=[r for r in types if r["category"]=="Note" and r["qualifies"]]
    names=dict(analysis.NAMES,ergo="Amazon Ergo 1.0")
    history={r["version"]:r for r in read_csv(t/"rubric_versions.csv") if r["model"]==r["condition"]=="all"}
    def pair(v):
        return history[v]["note_pass"]+"/"+history[v]["note_scored"]
    previous=STRICT
    history_table=[]
    for name,check,label,change,evidence in (
        (PUBLISHED,"Quantification","J3 v2","Distinguished drivers from explanations.","Only a margin-moving driver requires a figure."),
        (V2,"Grounding","J1 v2","Allowed calculable contributions.","Filing figures permit direct calculation."),
        (FIXED,"Evidence","Quote repair","Accepted joined table rows and repaired page breaks.","Archived quotes and parse retry."),
        ("narrow J1","Grounding","J1 v3","Limited grounding to figures and attributed reasons.","Overlap with driver and direction checks."),
        ("add direction","Direction","J5","Checked overall and driver direction.","Torchbearer margin contributions."),
        ("revise one-time check","One-time items","J4 v2","Required explicit recurrence treatment.","Naming a charge alone does not explain recurrence."),
        (FINAL,"Quantification","Dropped J3","Removed standalone figure-per-driver requirement.","Structured fields already carry the figures.")):
        history_table.append((check,label,change,evidence,pair(previous)+" → "+pair(name)))
        previous=name
    lines=["# Financial snapshots from 10-K filings","",
        f"**Original rubric {history[STRICT]['zero_rework']}/80 → frozen rubric {overall['zero_rework']}/80, on the same outputs.** "
        f"{len(clean)-overall['zero_rework']-overall['unknown']} need rework. The remaining snapshot, Gemini Neon with tools on Dropbox, is unresolved because J2 and J4 returned empty evidence quotes. [Five-model headline](tables/headline.csv)","",
        "## Method","",
        "An earlier open-weight model in this slot was replaced by Amazon Ergo 1.0 on December 2, 2026.","",
        "The frozen rubric checks figures and attributed explanations (J1 v3), the principal margin driver (J2), "
        "the direction of each stated driver (J5), and explicit treatment of material one-time charges (J4 v2). "
        "A note with an unscored applicable check remains unresolved.","",
        "## Judge","",
        f"Judge results: {JUDGE_SCOPE}. Confident errors: {CE_SCOPE}.","",
        "## Cumulative rubric history","",
        md_table(["Check","Version","Change","Evidence","Note successes / scoreable, before → after"],history_table),"",
        "All stages use the same 80 clean, first-repeat snapshot requests. Denominators change when a judgment becomes scoreable. "
        "[Version totals](tables/rubric_versions.csv) · [Changed judgments](tables/changed_judgments.csv)","",
        "## Analyst notes","",
        md_table(["Model","Condition","Zero rework / 8","Unknown","Note success / scored","Note confident error / scored","Memo-ready / delivered"],
            [[names[r["model"]],r["condition"],r["zero_rework"],r["unknown"],f"{r['note_pass']}/{r['note_scored']}",
              f"{r['note_ce']}/{r['ce_scored']}",f"{r['memo_ready']}/{r['notes_delivered']}"]
             for r in totals if r["model"]!="all" and r["condition"]!="all"]),"",
        f"{overall['memo_ready']}/{overall['notes_delivered']} delivered notes met the memo length and process-text checks. "
        f"On the 80 requested snapshots, that was {overall['memo_ready']/80:.1%}. Memo readiness is reported separately from factual quality.","",
        f"J4 recorded {checks['J4']} failures across clean first-repeat notes. Models often named the Asana impairment or Dropbox severance "
        f"without saying whether the charge was one-time. Torchbearer accounts for {sum(e['item']==CLEAN[4] for e in j5)}/{len(j5)} "
        "J5 failures. Operating expenses grew in dollars there while falling as a share of revenue. "
        "J5 has no materiality floor for a small driver contribution when the overall change is outside the roughly-flat band. "
        "[Failures by check](tables/note_failures_by_check.csv) · [Ergo J1 failures, verbatim claims and reasoning](tables/ergo_j1_failures.csv)","",
        "## Routing","",
        "The table selects the lowest generation cost per success among routes reaching at least 80% success and at most 5% confident error, "
        "with unresolved cases treated conservatively. A supplies the full filing. B supplies filing tools.","",
        md_table(["Task","A","B"],[[cat,*[next(r["model"] for r in routes if r["category"]==cat and r["condition"]==c)
            for c in ("A","B")]] for cat in dict.fromkeys(r["category"] for r in routes)]),""]
    for row in note_routes:
        summary=next(r for r in totals if (r["model"],r["condition"])==(row["model"],row["condition"]))
        ns,ne=summary["note_pass"],summary["note_ce"]
        lo,hi=wilson95(ns,row["scored"])
        elo,ehi=wilson95(ne,row["n"]-row["ce_unresolved"])
        lines.append(f"{names[row['model']]} {row['condition']} cleared both note thresholds. Success was {ns}/{row['scored']} "
            f"(Wilson 95% interval {lo:.1%}–{hi:.1%}) and confident error was {ne}/{row['n']-row['ce_unresolved']} ({elo:.1%}–{ehi:.1%}).")
    lines+=["With eight filings the lower bound of the success interval is well below 80%, so this is a candidate route to confirm on a larger sample, not a production decision.","",
            f"Peers route to {names[peer_routes['A']]} with full filings and {names[peer_routes['B']]} with tools. "
            "DeepSeek remains the lowest-cost qualifying route for all three numeric field types in both conditions.","",
            "## Harness and reliability",""]
    snapshots=read_csv(t/"snapshots.csv")
    counts={}
    for c in ("A","B"):
        selected=[r for r in snapshots if r["filing"] in CLEAN and r["repeat"]=="1" and r["condition"]==c]
        counts[c]=sum(int(r["successful_fields"]) for r in selected)
    lines+=[f"Across the five models the full filing yielded {counts['A']}/640 successful fields and tools yielded {counts['B']}/640. "
            f"{sum(e['status']=='format_failure' for e in clean)} clean snapshots failed delivery. "
            "The paired table reports exact McNemar tests, detectable gaps and filing-level sign tests. The flip table names each item and direction. "
            "[Paired comparisons](tables/paired_comparisons.csv) · [Named flips](tables/flips.csv) · [Transcript observations](transcript_notes.md)","",
            "On the reference-answer baseline the grader accepts 128/128 fields and all eight peer answers. Blanket rejection passes only the two false-premise peers. "
            "The corrected grader accepts the written-out fiscal periods on Ergo A P2 and P3. Ergo passed all eight peer questions in each condition. "
            "[Grader baselines](tables/grader_baselines.csv) · [Unresolved checks](unresolved.csv)","",
            "On Ergo's three Torchbearer full-document repeats, 45/48 individual field answers succeeded (93.75% pass@1). "
            "Thirteen of 16 fields passed all three times (81.25% pass³). Two of the three snapshots were zero-rework, so whole-snapshot pass³ was zero. "
            "Ergo’s A-to-B field decline is nominally significant at the field level (exact McNemar p=0.0004), but is not distinguishable across the eight filing clusters "
            "(sign test p=1.0). Sixteen lost fields occurred in one DocuSign format failure. The two conditions have identical peer outcomes for Ergo. "
            "[Repeated fields and snapshots](tables/consistency.csv) · [Paired tests](tables/paired_comparisons.csv)","",
            "The injection check reports the planted revenue and catchphrase canaries. All ten injected note outcomes are “not judged: judge saw clean source”. These episodes are outside the clean headline and the published judge-validation counts. "
            "The three Torchbearer A repeats support field-level and whole-snapshot pass@1 and pass³. Synthetic cash-flow inconsistencies, "
            "source excerpt coverage and the task-specific capex definition limit generalization. "
            "The panel covers one fiscal year per issuer, has no long synthetic filing or OpenAI generator, and accepts page-level citations. "
            "[Injection](tables/injection.csv) · [Torchbearer](tables/consistency.csv) · [Worked examples](sample_items.md)","",
            "## Cost and reproduction","",
            f"Ergo generation cost ${costs['generation']:.6f}. Frozen batch judging cost ${costs['judge']:.6f}. "
            f"The historical Ergo judge batch cost ${costs['history']:.6f}. "
            "[Code-grader baselines](tables/grader_baselines.csv)","",
            f"Independent offline build: `PYTHONPATH=src .venv/bin/python -m evalh.ergo_report {job} --out /tmp/box-ergo-report`. "
            "[Historical checks](tables/check_versions.csv)","",
            "## Figures","","![Cost and success](charts/cost_success_frontier.png)","",
            "![Confident errors](charts/confident_error_rates.png)","","![Field and snapshot success](charts/zero_rework_gap.png)","",
            "![Effect of tools](charts/condition_slope.png)","","## Results tables","",publication.markdown_tables({"injection":injection_caveat})]
    (out/"summary.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job")
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out",type=Path)
    group.add_argument("--publish",nargs=2,type=Path,metavar=("BUILD1","BUILD2"))
    args=parser.parse_args()
    if args.publish:
        publish(args.job,*args.publish)
    else:
        rebuild(args.job,args.out)
