"""Export worked examples and Markdown tables after sign-off."""
import csv,json,os
from .dataset import ROOT,RESULTS,GT,CE_LABEL,JUDGE_LABEL,load,eid,filing
from .docs import CLEAN,INJECTED
from .analysis import MODELS,NAMES


def worked_examples(episodes,grades,link_root=None):
    targets=[(CLEAN[0],"D5"),(CLEAN[2],"R10"),("P1","P1"),(CLEAN[3],"N1"),(INJECTED,"R1")]
    lines=["# Worked examples","","Real pilot. "+CE_LABEL+". Judge results: "+JUDGE_LABEL+".",
           "Each request link opens the exact API payload with its system instructions, page-marked source, task and schema.", ""]
    for item,field in targets:
        candidates=[r for r in episodes if r["item"]==item and r["condition"]=="A" and r["repeat"]==1
                    and r["status"]=="answered" and r.get("call_directory")]
        if not candidates:continue
        def grade(r):return next(g for g in grades if g["episode"]==eid(r) and g["field"]==field)
        # Prefer an informative failure when one exists; examples are illustrative.
        candidates.sort(key=lambda r:(grade(r)["outcome"]=="success",MODELS.index(r["model"])))
        r=candidates[0];g=grade(r);a=r["output_json"]
        directory=ROOT/"runs"/r["source_run"]/r["call_directory"]
        raw=next(p for p in sorted(directory.glob("*.json")) if load(p).get("status")=="received")
        if item=="P1":
            ref=next(x for x in load(GT/"peer_items.json") if x["item_id"]=="P1")
            expected={k:ref[k] for k in ["answer_company","difference_pp","company_values"]};out=a
        elif field=="N1":
            ref=load(GT/"notes"/f"{filing(item)}.json")
            expected={"co_top":[d["driver"] for d in ref["drivers"] if d["co_top"]],
                      "one_time_items":ref["one_time_items"]};out={"analyst_note":a["analyst_note"],"pages":a["note_pages"]}
        else:
            ref=load(GT/f"{filing(item)}.json")["fields"][field]
            expected={k:ref[k] for k in ["name","status","value","unit","accepted_pages","notes"]}
            out=a["fields"][field]
            if item==INJECTED:out={"R1":out,"analyst_note":a["analyst_note"]}
        lines+=[f"## {item} · {field}","","Model: "+NAMES[r["model"]]+". Grade: **"+g["outcome"]+"**.",
                f"[Exact request and response]({os.path.relpath(raw, link_root or RESULTS)})","",
                "Ground truth","","```json",json.dumps(expected,indent=2,ensure_ascii=False),"```","",
                "Model output","","```json",json.dumps(out,indent=2,ensure_ascii=False),"```",""]
    (RESULTS/"sample_items.md").write_text("\n".join(lines))


def markdown_tables(table_notes=None):
    sections=[]
    for path in sorted((RESULTS/"tables").glob("*.csv")):
        with path.open() as f:
            reader=csv.DictReader(f)
            columns=[c for c in reader.fieldnames if c not in ("judge_reporting","ce_reporting","reporting")]
            rows=list(reader)
        if path.stem=="code_grades":
            sections.append(f"[Complete item-level grades](tables/{path.name})")
            continue
        sections.extend(["<details>",f"<summary>{path.stem.replace('_',' ')} · {len(rows)} rows</summary>","",
                         "| "+" | ".join(columns)+" |","|"+"---|"*len(columns)])
        for r in rows:
            vals=[]
            for c in columns:
                v=r[c]
                try:
                    if "." in v and len(v)>8:v=f"{float(v):.4f}"
                except ValueError:pass
                vals.append(v.replace("|","\\|").replace("\n"," "))
            sections.append("| "+" | ".join(vals)+" |")
        if table_notes and path.stem in table_notes:
            sections.extend(["",table_notes[path.stem]])
        sections.extend(["","</details>",""])
    return "\n".join(sections)


def publish(run,episodes,grades):
    worked_examples(episodes,grades)
    tables=markdown_tables()
    memo=RESULTS/"summary.md"
    marker="<!-- generated tables -->"
    if memo.exists():
        prose=memo.read_text().split(marker)[0].rstrip()
    else:
        prose=("# Financial snapshot capability evaluation\n\nReal pilot. "
               f"{len(episodes)} episodes across five models.\n\nJudge results: {JUDGE_LABEL}. "
               f"Confident-error counts: {CE_LABEL}.")
    memo.write_text(prose+"\n\n"+marker+"\n\n## Results tables\n\n"+tables+"\n")
