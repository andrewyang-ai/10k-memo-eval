"""Read original and recovery artifacts without copying or modifying model outputs."""
import csv
import json
from pathlib import Path
from .docs import CLEAN, INJECTED, ROOT
from .matrix import matrix
from .run_matrix import read_pilot, episode_key

GT = ROOT / "data/ground_truth"
RESULTS = ROOT / "results"
JUDGE_LABEL = "automated judge"
CE_LABEL = "automated"


def load(path):
    return json.loads(path.read_text())


def csv_write(path, rows, columns=None):
    rows=list(rows)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=columns or list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def filing(item):
    return CLEAN[6] if item == INJECTED else item


def eid(row):
    return "/".join(map(str,episode_key(row)))


def successful_latency_ms(row):
    """Keep all successful model and tool time; exclude HTTP rejection attempts."""
    if row.get("latency_eligible") is False:
        return None
    elapsed=row.get("latency_ms")
    if elapsed is None or not row.get("retry_count"):
        return elapsed
    folder=ROOT/"runs"/row["source_run"]/row["call_directory"]
    failures=sum(call["latency_ms"] for path in folder.glob("*.json")
                 if (call:=load(path)).get("status")=="transport_error")
    return elapsed-failures


def records(run, complete=True):
    base=ROOT/"runs"/run
    manifest=load(base/"manifest.json")
    assert manifest["kind"] == "full"
    rows={episode_key(r):r for r in read_pilot(manifest["pilot_id"])}
    folders=[base]+[p.parent for p in sorted((ROOT/"runs").glob("full-repair-*/manifest.json"))
                    if load(p).get("parent_full")==run]
    for folder in folders:
        for p in folder.glob("raw/*/*/*/*.json"):
            r=load(p)
            if r["status"] not in {"answered","format_failure"}:
                continue
            key=episode_key(r)
            if key in rows:
                raise ValueError(f"Duplicate completed episode {key}")
            rows[key]=dict(r,source_run=folder.name)
    wanted={episode_key(s) for s in manifest["reused"]+manifest["matrix"]}
    if complete and set(rows)!=wanted:
        raise ValueError(f"{len(wanted-set(rows))} episodes outstanding")
    return [rows[k] for k in sorted(rows)]
