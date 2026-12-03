"""Frozen and historical batch tasks for delivered notes in the replacement B panel."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256

from .b_rerun import ERGO, ORIGINAL, baseline
from .dataset import GT, ROOT, csv_write, eid, filing, load
from .docs import INJECTED
from .ergo_history import SOURCES
from .final_rubric import prompts
from .judge import FINAL_SCHEMAS, SCHEMAS, frozen_rubrics

RUNS = ROOT/"runs"


def generation(job):
    folder = RUNS/job
    manifest = load(folder/"manifest.json")
    if manifest["kind"] != "b_rerun" or len(manifest["matrix"]) != 85:
        raise ValueError("Expected the approved B matrix")
    rows = []
    for spec in manifest["matrix"]:
        path = folder/"raw"/spec["model"]/"B"/spec["item"]/"1.json"
        row = load(path)
        if row["status"] not in ("answered","format_failure") or any(row[k]!=v for k,v in spec.items()):
            raise ValueError("Incomplete B episode: "+eid(spec))
        if len(row["tool_log"]) != row["tool_calls_used"] or row["ceiling_reached"] != (row["tool_calls_used"]==200):
            raise ValueError("Inconsistent B telemetry")
        rows.append(dict(row,source_run=job))
    total = sum(Decimal(v["actual_usd"]) for v in manifest["budget_records"].values())
    if total != sum(Decimal(r["cost_usd"]) for r in rows):
        raise ValueError("B generation ledger does not reconcile")
    return rows


def code_grade(job):
    from .grade_run import code_grades
    from .cost import Budget
    rows=generation(job)
    old={eid(r):r for r in baseline()}
    def initial(r):
        paths=[RUNS/p for p in r.get("replayed_calls",())]
        paths.extend(sorted((RUNS/r["source_run"]/r["call_directory"]).glob("*.json")))
        return load(paths[0])["request"]
    if any(initial(r)!=initial(old[eid(r)]) for r in rows):
        raise ValueError("Initial request differs from the original B input")
    grades=code_grades(ORIGINAL,episodes=rows)
    csv_write(RUNS/job/"code_grades.csv", [dict(g,tags="|".join(g["tags"])) for g in grades])
    summary=dict(episodes=len(rows),identical_initial_requests=len(rows),
                 by_outcome=dict(Counter(g["outcome"] for g in grades)))
    Budget.save(RUNS/job/"generation_audit.json",summary)
    return summary


def revisions():
    cfg = load(RUNS/("judge-"+ORIGINAL)/"manifest.json")["model"]
    rubrics, hashes = {}, {}
    for prefix,filename,criteria,version in SOURCES + (("judge-final-","JUDGE_PROMPTS.md",(),"final"),):
        folder = RUNS/(prefix+ORIGINAL)
        meta = load(folder/"manifest.json")
        raw = (folder/filename).read_bytes()
        signature = sha256(raw).hexdigest()
        if meta["model"] != cfg or signature != meta["prompt_sha256"]:
            raise ValueError("Archived judge config or prompt differs: "+prefix)
        hashes[folder.name+"/"+filename] = signature
        document = raw.decode()
        original = frozen_rubrics(document)
        if version == "final":
            rubrics.update({key:text for key,text in prompts(document).items() if key!="J1v2_retry"})
            if rubrics["J2"] != original["J2"]:
                raise ValueError("J2 prompt mismatch")
        else:
            if version == "v1":
                rubrics["J2"] = original["J2"]
            for c in criteria:
                rubrics[c+version] = (document.split("\n## J1 v2\n",1)[1].split("```",2)[1].strip() if c+version=="J1v2"
                                      else original[c])
    return cfg,rubrics,hashes


def repeat_keys():
    keys = set()
    for prefix,run in (("judge-",ORIGINAL),("judge-j1-v2-",ORIGINAL),("judge-j3-v2-",ORIGINAL),
                       ("judge-final-",ORIGINAL),("judge-",ERGO),("judge-history-",ERGO)):
        for path in (RUNS/(prefix+run)/"judgments").glob("*.json"):
            r = load(path)
            if r["panel"] != "repeat" or "/B/" not in r["item"] or r["item"].startswith("kimi/"):
                continue
            c = r.get("revision",r["criterion"])
            if c in ("J1","J3","J4"):
                c += "v2" if prefix in ("judge-j1-v2-","judge-j3-v2-") else "v1"
            keys.add((r["item"],c))
    return keys


def plan(job, include_injected_history=False):
    cfg,rubrics,hashes = revisions()
    repeat = repeat_keys()
    tasks = []
    for row in generation(job):
        if row["question"] or row["status"] != "answered":
            continue
        doc = row["item"]
        versions = ["J1v3","J2","J5"]
        if doc != INJECTED or include_injected_history:
            versions.extend(("J1v1","J3v1","J4v1","J1v2","J3v2"))
        versions.append("J4v2")
        applicable = load(GT/"notes"/(filing(doc)+".json"))["j4_applicable"]
        for rev in versions:
            if rev.startswith("J4") and not applicable:
                continue
            c = rev if rev in FINAL_SCHEMAS else rev[:2]
            t = dict(panel="primary", item=eid(row), criterion=c, revision=rev, doc=doc,
                     note=row["output_json"]["analyst_note"], pages=row["output_json"]["note_pages"])
            tasks.append(t)
            if (t["item"],rev) in repeat:
                tasks.append(dict(t,panel="repeat"))
    return tasks,rubrics,cfg,hashes
