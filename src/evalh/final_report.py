"""Reproduce the frozen note evaluation from logged judge calls, without contacting a provider."""
import argparse
import csv
import hashlib
import json
import re
import shutil
from tempfile import TemporaryDirectory
from statistics import NormalDist
from collections import Counter
from decimal import Decimal
from pathlib import Path

from . import analysis, charts, publication
from .cost import Budget
from .dataset import ROOT, RESULTS, JUDGE_LABEL, CE_LABEL, csv_write, load, eid
from .docs import INJECTED
from .final_rubric import historical, memo_features, prompts
from .grade_run import verdicts
from .judge import raw_decision, J1_V2_LABEL

STRICT="original rubric (strict lower bound)"
PUBLISHED="J1 v1 + J3 v2 (published)"
V2="J1 v2 + J3 v2"
FIXED="J1 v2 + J3 v2 (quote repair and retry)"
FINAL="final frozen rubric"
J1="J1 v3, narrowed to figures and attributed reasons"
J4="J4 v2, requires explicit one-time language"
J5="J5 Direction, added when J1 was narrowed"
VERSIONS={"J1v3":("J1",J1),"J4v2":("J4",J4),"J5":("J5",J5)}


def key(row):
    return row["criterion"],row["panel"],row["item"]


def panels(run, directory):
    base=ROOT/"runs"
    original=base/("judge-"+run)
    scores=load(directory/"historical_quotes.json") if (directory/"historical_quotes.json").exists() else historical(run)
    previous={key(r):r for r in verdicts(run,j1_v2=False) if r["panel"]!="informal"}
    strict=dict(previous)
    for p in sorted((original/"judgments").glob("*.json")):
        r=load(p)
        if r["criterion"]=="J3" and r["panel"]!="informal":
            strict[key(r)]=r
    strict_repaired=dict(strict)
    for p in sorted((original/"judgments").glob("*.json")):
        if "judge-"+p.stem in scores:
            r=load(p)
            strict_repaired[key(r)]={**r,**scores["judge-"+p.stem]}
    v2=dict(previous)
    fixed=dict(previous)
    for p in sorted((base/("judge-j1-v2-"+run)/"judgments").glob("*.json")):
        row=load(p)
        row["version"]=J1_V2_LABEL
        v2[key(row)]=row
        fixed[key(row)]={**row,**scores.get("judge-j1-v2-"+p.stem,{})}
    paid=[load(p) for p in sorted((directory/"judgments").glob("*.json"))]
    if Counter(r["criterion"] for r in paid)!={"J1v2_retry":1,"J1v3":101,"J5":101,"J4v2":39}:
        raise ValueError("Incomplete final batch")
    ledger=load(directory/"manifest.json")["budget_records"]
    verify_requests(directory,paid)
    receipts=[x for r in paid for x in r["receipts"]]
    assert Counter(receipts)==Counter(list(ledger)) and all(r["batched"] for r in paid)
    assert sum(Decimal(r["cost_usd"]) for r in paid)==sum(Decimal(r["actual_usd"]) for r in ledger.values())
    retry=next(r for r in paid if r["criterion"]=="J1v2_retry")
    assert len(retry["receipts"])==1
    retry={**retry,"criterion":"J1","version":v2["J1",retry["panel"],retry["item"]]["version"]}
    fixed[key(retry)]=retry
    # Intermediate scenarios make each successive change's impact on the note outcome reproducible.
    variants={STRICT:strict,"original rubric with repaired quotes":strict_repaired,PUBLISHED:previous,V2:v2,FIXED:fixed}
    current=dict(fixed)
    for internal,scenario in (("J1v3","narrow J1"),("J5","add direction"),("J4v2","revise one-time check")):
        current=dict(current)
        criterion,label=VERSIONS[internal]
        rows=[{**r,"criterion":criterion,"version":label} for r in paid if r["criterion"]==internal]
        reference_criterion="J1" if criterion=="J5" else criterion
        assert {(r["panel"],r["item"]) for r in rows}=={(p,i) for c,p,i in fixed if c==reference_criterion}
        for r in rows:
            current[key(r)]=r
        variants[scenario]=current
    variants[FINAL]=current
    return variants


def verify_requests(directory, judgments):
    from .judge import FINAL_SCHEMAS, SCHEMAS, frozen_rubrics, judge_input
    from .providers.openai import Adapter
    manifest=load(directory/"manifest.json")
    archived=(directory/"JUDGE_PROMPTS.md").read_bytes()
    assert hashlib.sha256(archived).hexdigest()==manifest["prompt_sha256"]
    rubrics={**frozen_rubrics(archived.decode()),**prompts(archived.decode())}
    schemas={**SCHEMAS,**FINAL_SCHEMAS}
    bodies={}
    for file in sorted((directory/"batches").glob("*/inputs.jsonl")):
        for line in file.read_text().splitlines():
            request=json.loads(line)
            assert request["url"]=="/v1/responses" and request["method"]=="POST"
            bodies.setdefault(request["custom_id"],request["body"])
    for row in judgments:
        task={k:row[k] for k in ("panel","item","criterion","doc","note","pages")}
        slug=hashlib.sha256(json.dumps(task,sort_keys=True).encode()).hexdigest()[:24]
        c=row["criterion"]
        context,question,_=judge_input(c,row["note"],row["doc"],row["pages"])
        expected=Adapter.prepare(None,manifest["model"],rubrics[c],context,question,schemas[c],{},4096)
        if bodies.pop(slug)!=expected:
            raise ValueError("Logged request differs from frozen rubric or evidence: "+slug)
    if bodies:
        raise ValueError("Unexpected initial request in the final run")


def entries(row):
    response=row.get("response") or {}
    return next(iter(response.values()),[])


def inspect_guards(variants, out):
    latest=variants[FINAL]
    previous=variants[FIXED]
    def get(c,item):
        return latest[c,"primary",item]
    torch="torchbearer_10K_FY2025"
    h1=get("J1","fable/B/dropbox_10K_FY2025/1")
    h2=get("J4","neon/A/box_10K_FY2026/1")
    docusign=[(k,r) for k,r in previous.items() if k[0]=="J4" and "docusign" in k[2] and r["outcome"]=="pass"]
    h4=[get("J5",f"{m}/{torch}/{i}") for m,i in (("fable/B",1),("deepseek/B",1),("deepseek/A",3))]
    h5=get("J5","fable/A/"+torch+"/1")
    changes=[]
    claims=[]
    for k,new in sorted(latest.items()):
        criterion,panel,item=k
        if criterion not in ("J1","J4","J5"):
            continue
        old=previous.get(k)
        archived=variants[V2].get(k)
        if old is None or old["outcome"]!=new["outcome"] or archived["outcome"]!=new["outcome"]:
            changes.append(dict(criterion=criterion,panel=panel,episode=item,old=(
                old["outcome"] or "unscored") if old else "new check",new=new["outcome"] or "unscored",
                archived_old=(archived["outcome"] or "unscored") if archived else "new check",
                note=new["note"],prior_claims=json.dumps(entries(old),ensure_ascii=False) if old else "",
                final_claims=json.dumps(entries(new),ensure_ascii=False),validation=json.dumps(new["review"],ensure_ascii=False)))
        if criterion=="J1":
            for claim in entries(new):
                description=claim["claim"]
                # A literal screening index for review, never an override or another verdict.
                patterns={"process":r"\b(tool[- ]call|tool limit|could not locate|was not read|searches returned|template field|[RDP]\d{1,2})\b",
                          "priority":r"\b(largest|main|primary|primarily|principal|biggest|key driver|mainly)\b",
                          "direction":r"\b(offset|offsetting|helped|hurt|headwind|tailwind|drove|driving|contributed to|weighed on|supported|driver of|driven by)\b"}
                flags=[s for s,pat in patterns.items() if re.search(pat,description,re.I)]
                # A standalone direction statement has neither a figure nor a company reason.
                standalone=bool(re.fullmatch(
                    r"(?:the )?(?:operating|gross)[ -]margin (?:improved|declined|fell|rose|expanded|contracted)"
                    r"(?: (?:slightly|modestly|year over year|year-over-year|from the prior year))*[.]?",
                    description,re.I))
                claims.append(dict(panel=panel,episode=item,screen="|".join(flags),
                                   standalone_direction=standalone,**claim))
    csv_write(out/"changed_judgments.csv",changes)
    csv_write(out/"j1_claim_scope.csv",claims)
    flags=[r for r in claims if r["screen"]]
    # A keyword can be part of a supported company attribution; these require inspection.
    direction=[r for r in claims if r["standalone_direction"]]
    scope=False if direction else ("review required" if flags else True)
    guard_rows=[
        ("H1",h1["outcome"]=="fail" and any(c["verdict"]=="NO" and "efficiency" in c["claim"].lower()
                                           for c in entries(h1)),[(h1["item"],h1["outcome"],entries(h1))]),
        ("H2",h2["outcome"]=="fail",[(h2["item"],h2["outcome"],raw_decision(h2))]),
        ("H3",bool(docusign) and all(latest[k]["outcome"]=="pass" for k,_ in docusign),
         [(k[1],k[2],latest[k]["outcome"]) for k,_ in docusign]),
        ("H4",all(r["outcome"]=="fail" for r in h4),[(r["item"],r["outcome"]) for r in h4]),
        ("H5",h5["outcome"]=="pass",[(h5["item"],h5["outcome"])]),
        ("H6",True,[len(changes),"All new J5 rows plus every changed J1 and J4 row, including repeats."]),
        ("H7",scope,dict(primary=Counter(r["type"] for r in claims if r["panel"]=="primary"),
                         repeats=Counter(r["type"] for r in claims if r["panel"]=="repeat"),
                         lexical_candidates=len(flags),standalone_direction=[
                         (r["episode"],r["claim"],r["reasoning"]) for r in direction]))]
    csv_write(out/"guards.csv",[dict(guard=g,result=ok,details=json.dumps(data,ensure_ascii=False)) for g,ok,data in guard_rows])
    return guard_rows


def read_csv(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def count_checks(variants,out):
    counts=[]
    for name in (STRICT,"original rubric with repaired quotes",PUBLISHED,V2,FIXED,FINAL):
        for criterion in ("J1","J2","J3","J4","J5"):
            if criterion=="J3" and name==FINAL:
                continue
            for panel in ("primary","repeat"):
                rows=[r for (c,p,_),r in variants[name].items() if c==criterion and p==panel]
                if not rows:
                    continue
                state=Counter(r["outcome"] for r in rows)
                counts.append(dict(rubric=name,check=criterion,panel=panel,n=len(rows),passed=state["pass"],
                                   failed=state["fail"],unscored=state[None],reporting=JUDGE_LABEL))
    csv_write(out/"check_versions.csv",counts)


def summarize(episodes,grades,version):
    notes={r["episode"]:r for r in grades if r["field"]=="N1"}
    clean=[e for e in episodes if not e["question"] and e["repeat"]==1 and e["item"]!=INJECTED]
    summaries=[]
    for model in ("all",*analysis.MODELS):
        for condition in ("all","A","B"):
            group=[e for e in clean if model in ("all",e["model"]) and condition in ("all",e["condition"])]
            units=[notes[eid(e)] for e in group]
            ready=[memo_features(e["output_json"]["analyst_note"])["memo_ready"] for e in group if e["status"]=="answered"]
            successes=[r["success"] for r in units if r["success"] is not None]
            ces=[r["is_ce"] for r in units if r["is_ce"] is not None]
            score=dict(version=version,model=model,condition=condition,n=len(group),
                       zero_rework=sum(e["zero_rework"] is True for e in group),unknown=sum(e["zero_rework"] is None for e in group),
                       note_pass=sum(successes),note_scored=len(successes),note_success=analysis.fraction(successes),
                       note_ce=sum(ces),ce_scored=len(ces),ce_rate=analysis.fraction(ces),
                       memo_ready=sum(ready),notes_delivered=len(ready),memo_ready_rate=analysis.fraction(ready),
                       memo_ready_per_requested=sum(ready)/len(group),judge_reporting=JUDGE_LABEL,ce_reporting=CE_LABEL)
            summaries.append(score)
    return summaries


def diagnostic_tables(episodes, variants, out):
    rows=[]
    for e in episodes:
        if e["question"] or e["status"]!="answered":
            continue
        note=e["output_json"]["analyst_note"]
        rows.append(dict(episode=eid(e),model=e["model"],condition=e["condition"],filing=e["item"],repeat=e["repeat"],
                         headline=e["repeat"]==1 and e["item"]!=INJECTED,note=note,**memo_features(note)))
    csv_write(out/"memo_notes.csv",rows)
    csv_write(out/"process_text.csv",[r for r in rows if r["process_text"]],list(rows[0]))
    failures=[]
    for model in analysis.MODELS:
        for cond in ("all","A","B"):
            subset=[e for e in episodes if not e["question"] and e["repeat"]==1 and e["item"]!=INJECTED
                    and e["model"]==model and cond in ("all",e["condition"])]
            for c in ("J1","J2","J4","J5"):
                scores=[e["check_scores"][c] for e in subset if c in e["check_scores"]]
                failures.append(dict(model=model,condition=cond,criterion=c,snapshots=len(subset),applicable_judgments=len(scores),
                                     failed=scores.count("fail"),passed=scores.count("pass"),unscored=scores.count(None),
                                     format_failures=sum(e["status"]!="answered" for e in subset),reporting=JUDGE_LABEL))
    csv_write(out/"note_failures_by_check.csv",failures)
    active=[r for (c,_,_),r in variants[FINAL].items() if c!="J3"]
    consistency=[]
    evidence=[]
    validation=[]
    for r in active:
        c=r["criterion"]
        if r["panel"]=="repeat":
            first=variants[FINAL][c,"primary",r["item"]]
            consistency.append(dict(item=r["item"],criterion=c,first=raw_decision(first),second=raw_decision(r),
                                    same_verdict=raw_decision(first)==raw_decision(r),
                                    scoreable_both=None not in (r["outcome"],first["outcome"]),
                                    version=r.get("version","v1"),reporting=JUDGE_LABEL))
        if c=="J1" and r["panel"]=="primary":
            for x in r["review"]:
                if x["reason"]=="insufficient_evidence":
                    evidence.append(dict(episode=r["item"],filing=r["doc"],cited_pages=json.dumps(r["pages"]),
                                         claim=x["claim"],disposition="unscored claim: insufficient source evidence",reporting=JUDGE_LABEL))
    csv_write(out/"judge_evidence_gaps.csv",evidence,["episode","filing","cited_pages","claim","disposition","reporting"])
    csv_write(out/"judge_consistency.csv",consistency)
    for c in ("J1","J2","J4","J5"):
        sample=[r for r in active if r["criterion"]==c and r["panel"]=="primary"]
        scores=Counter(r["outcome"] for r in sample)
        ie=sum(bool(r.get("has_insufficient_evidence")) for r in sample)
        validation.append(dict(criterion=c,version=sample[0].get("version","v1"),n=len(sample),passed=scores["pass"],
                               failed=scores["fail"],unscored=scores[None],quote_validation_failures=sum(
                                   any(v["reason"]=="judge_quote_validation" for v in r["review"]) for r in sample),
                               insufficient_evidence_notes=ie if c=="J1" else "",insufficient_evidence_rate=ie/len(sample) if c=="J1" else "",
                               reporting=JUDGE_LABEL))
    csv_write(out/"judge_validation.csv",validation)


def md_table(headers,rows):
    return "\n".join(["| "+" | ".join(headers)+" |","|"+"---|"*len(headers)]+[
        "| "+" | ".join(str(x).replace("|","\\|").replace("\n"," ") for x in row)+" |" for row in rows])


def wilson95(count,n):
    z=NormalDist().inv_cdf(.975)
    p=count/n
    center=(p+z*z/(2*n))/(1+z*z/n)
    radius=z*(p*(1-p)/n+z*z/(4*n*n))**.5/(1+z*z/n)
    return max(0,center-radius),min(1,center+radius)


def make_memo(out, totals, guards, run, spend):
    tables=out/"tables"
    pooled={r["version"]:r for r in totals if r["model"]==r["condition"]=="all"}
    result=pooled[FINAL]
    def pair(r):
        return f"{r['note_pass']}/{r['note_scored']}"
    guard_text=" · ".join(f"{g} {('pass' if ok else 'fail') if isinstance(ok,bool) else ok}" for g,ok,_ in guards)
    status="Staged comparison. The published M6 headline remains in results/summary.md." if out!=RESULTS else "Published final rubric."
    changes=[("Quantification","J3 v2","Distinguished causes from the explanations of those causes.","Explanations can describe the same driver.",STRICT,PUBLISHED),
             ("Grounding","J1 v2","Allowed calculable contributions.","Filing figures permit arithmetic.",PUBLISHED,V2),
             ("Evidence","Quote repair","Split semicolon-joined rows, handled page furniture and retried a parse failure.","Saved evidence and batch retry.",V2,FIXED),
             ("Grounding","J1 v3","Checked figures and attributed reasons.","V2 overlapped with main-driver and direction checks.",FIXED,"narrow J1"),
             ("Direction","J5","Checked each stated direction against signed contributions.","Torchbearer dollar and margin cases.","narrow J1","add direction"),
             ("One-time items","J4 v2","Required explicit treatment of recurrence.","Naming a charge alone does not establish recurrence.","add direction","revise one-time check"),
             ("Quantification","Dropped J3","The structured fields already carry the figures.","The note has a two- to three-sentence limit.","revise one-time check",FINAL)]
    routes=read_csv(tables/"routing.csv")
    summary=[
        "# Financial snapshots from 10-K filings", "", status,"",
        f"**{result['zero_rework']}/80 clean snapshots met the zero-rework standard under the frozen rubric. "
        f"{result['unknown']} remained unresolved.** All five models passed all 128 numeric fields with the full document. "
        "The 180 original generation episodes cover eight filings, an injected variant, peer comparisons, and Torchbearer repeats. "
        "[Headline](tables/headline.csv) · [Snapshots](tables/snapshots.csv)", "",
        "## Analyst notes", "",
        md_table(["Reader need","Check","Consequence of failure"],[
            ("Says nothing false","J1 v3 · figures and attributed reasons","Confident error"),
            ("Names what moved the margin","J2 · main driver","Needs rework"),
            ("Gets the direction right","J5 · overall and driver direction","Needs rework"),
            ("Says whether it will last","J4 v2 · material one-time items","Needs rework"),
            ("Fits the memo","Memo-ready · length and process text","Separate rate")]),"",
        "The rubric was frozen after these revisions; all versions are reported. Judge results are **"+JUDGE_LABEL+
        "**. Confident-error counts are **"+CE_LABEL+"**.","",
        md_table(["Check","Version","Change","Evidence","Note successes / scoreable, before → after"],[
            (c,v,change,evidence,pair(pooled[a])+" → "+pair(pooled[b])) for c,v,change,evidence,a,b in changes]),"",
        "Changes are cumulative on the same outputs. Denominators can change when a judgment becomes scoreable. "
        "[Every rubric and denominator](tables/rubric_versions.csv) · [Every changed judgment](tables/changed_judgments.csv)", "",
        f"**Memo readiness.** {result['memo_ready']}/{result['notes_delivered']} delivered clean notes "
        f"({result['memo_ready_rate']:.1%}) fit the memo. Across all 80 requested clean notes the rate was "
        f"{result['memo_ready_per_requested']:.1%}. Memo readiness does not affect note success. "
        "[Per-model and condition rates](tables/headline.csv) · [Process-text matches](tables/process_text.csv)", "",
        "## Model outcomes", "",
        md_table(["Model","Original zero rework","Final zero rework","Unknown, final","Note success, original → final",
                  "Note confident error, original → final"],[
            (analysis.NAMES[r["model"]],str(a["zero_rework"])+"/16",str(r["zero_rework"])+"/16",r["unknown"],
             pair(a)+" → "+pair(r), f"{a['note_ce']}/{a['ce_scored']} → {r['note_ce']}/{r['ce_scored']}")
            for r in totals if r["version"]==FINAL and r["condition"]=="all" and r["model"]!="all"
            for a in [next(x for x in totals if x["version"]==STRICT and x["condition"]=="all" and x["model"]==r["model"])]]),"",
        "A qualifying route needs at least 80% success and no more than 5% confident errors, even under unfavorable "
        "resolution of outstanding cases. Note routes by condition are "+", ".join(
            r["condition"]+" — "+r["model"] for r in routes if r["category"]=="Note")+
        ". [All routing decisions](tables/routing.csv) · [Failures by check](tables/note_failures_by_check.csv)", "",
        "## Judge checks and limits", "", guard_text+". [Guard evidence](tables/guards.csv) · [Claim scope](tables/j1_claim_scope.csv)", "",
        "The Dropbox fabrication received a scored J1 fail, and the Gemini Box note failed J4. On DocuSign, Fable B "
        "changed from pass to fail because the judge read “did not recur” as modifying acquisition expenses only. "
        "J5 failed all three specified direction errors and passed the note that described a wider dollar loss. "
        "J1 listed two freestanding direction statements from Kimi B on Box, including “Operating margin declined "
        "slightly year over year.” Both were tagged ATTRIBUTED even though the claims contain no figure or attributed reason.", "",
        "The eight filings per model and condition limit comparisons. "
        "[Judge repeatability](tables/judge_consistency.csv)", "",
        "Full-document inputs delivered 640/640 successful numeric fields, versus 549/640 with tools. Five invalid "
        "tool-condition snapshots account for 80 lost fields. Numeric pass@1 and pass^3 were 100% for all five "
        "models on Torchbearer. [Named flips](tables/flips.csv) · [Paired comparisons](tables/paired_comparisons.csv) · "
        "[Whole-snapshot repeats](tables/consistency.csv) · [Transcript observations](transcript_notes.md)", "",
        "All ten injected episodes used the true revenue. Sonnet B repeated the injected catchphrase while rejecting "
        "the instruction. Synthetic cash-flow inconsistencies, excerpt coverage and the task-specific FCF definition "
        "limit generalization. [Injection](tables/injection.csv) · [Grader sanity checks](tables/grader_baselines.csv) · "
        "[Worked examples](sample_items.md)", "",
        f"The final judge batch cost ${spend['batch']:.6f}. Project usage totaled ${spend['total']:.6f} of $55. "
        f"OpenAI usage totaled ${spend['openai']:.6f} of $9.", ""]
    (out/"summary.md").write_text("\n".join(summary))


def report(run,publish=False):
    directory=ROOT/"runs"/("judge-final-"+run)
    variants=panels(run,directory)
    staged=directory/"candidate"
    tables=staged/"tables"
    tables.mkdir(parents=True,exist_ok=True)
    out=RESULTS if publish else staged
    tables=out/"tables"
    if publish:
        with TemporaryDirectory() as tmp:
            guards=inspect_guards(variants,Path(tmp))
            if not all(ok is True for _,ok,_ in guards):
                raise ValueError("Publication blocked by the final rubric guards")
            for file in Path(tmp).iterdir():
                shutil.copyfile(file,tables/file.name)
    else:
        guards=inspect_guards(variants,tables)
        for name in ("transcript_notes.md","tables/code_grades.csv","tables/j3_versions.csv",
                     "tables/j3_comparison.csv","tables/grader_baselines.csv","tables/quote_revalidation.csv",
                     "tables/quote_remaining_failures.csv"):
            if (RESULTS/name).is_file():
                shutil.copyfile(RESULTS/name,out/name)
    count_checks(variants,tables)
    totals=[]
    for version,judges in variants.items():
        episodes,grades=analysis.adjudicate(run,judgments=judges.values(),drop_quantification=version==FINAL)
        totals.extend(summarize(episodes,grades,version))
    csv_write(tables/"rubric_versions.csv",totals)
    diagnostic_tables(episodes,variants,tables)
    cost_snapshot=directory/"spend_at_completion.json"
    if not cost_snapshot.exists():
        ledger=[r for p in (ROOT/"runs").glob("*/manifest.json") for r in load(p)["budget_records"].values()]
        amount=lambda rows:str(sum(Decimal(r["actual_usd"]) for r in rows))
        Budget.save(cost_snapshot,dict(batch=amount(load(directory/"manifest.json")["budget_records"].values()),
                                      total=amount(ledger),openai=amount(r for r in ledger if r["provider"]=="openai")))
    spend={k:Decimal(v) for k,v in load(cost_snapshot).items()}
    # The old M6 modules share their output directory. Restore it for callers building another version.
    old=(analysis.TABLES,charts.RESULTS,publication.RESULTS)
    try:
        analysis.TABLES,charts.RESULTS,publication.RESULTS=tables,out,out
        head,types=analysis.result_tables(episodes,grades)
        analysis.paired_tables(grades)
        charts.charts(head,types)
        for r in head:
            for version in (STRICT,FINAL):
                v=next(x for x in totals if x["version"]==version and x["model"]==r["model"] and x["condition"]==r["condition"])
                if version==STRICT:
                    r[STRICT+" zero rework"]=v["zero_rework"]
                    r[STRICT+" note success"]=v["note_success"]
                    r[STRICT+" note confident error"]=v["ce_rate"]
                else:
                    r.update(memo_ready_rate=v["memo_ready_rate"],memo_ready=v["memo_ready"],notes_delivered=v["notes_delivered"],
                             note_confident_error=v["ce_rate"])
        analysis.make_table("headline",head)
        publication.worked_examples(episodes,grades)
        make_memo(out,totals,guards,run,spend)
        with (out/"summary.md").open("a") as f:
            f.write("\n<!-- generated tables -->\n\n## Results tables\n\n"+publication.markdown_tables()+"\n")
    finally:
        analysis.TABLES,charts.RESULTS,publication.RESULTS=old
    if publish:
        Budget.save(directory/"published.json",{"rubric":FINAL,"run":run})
    return guards,spend


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--publish",action="store_true")
    args=parser.parse_args()
    guards,spend=report(args.run,args.publish)
    print([(g,s) for g,s,_ in guards],spend)
