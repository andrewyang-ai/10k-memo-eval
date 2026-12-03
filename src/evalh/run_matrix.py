"""Preview and execute the milestone matrices with checkpoint and spend gates."""
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from importlib import import_module
import json
import re
import subprocess
from uuid import uuid4

from .cost import Budget, BudgetError, cost_usd
from .dispatch import Dispatch, TransportError
from .docs import Document, ROOT
from .episode import run_episode
from .matrix import matrix
from .prompts import prompt, TOOL_SCHEMAS

OUTPUT_LIMIT = 8192
load = lru_cache(maxsize=9)(Document.load)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def checkpoints(stage, worklog):
    approvals = worklog.partition("## Checkpoint sign-offs")[2]
    required = ["CP1", "CP2"] if stage == "full" else ["CP1"]
    for checkpoint in required:
        if not re.search(rf"^[-*] (?:\*\*)?{checkpoint}: APPROVED\b", approvals, re.M):
            raise ValueError(f"{stage} requires {checkpoint} sign-off in WORKLOG.md")


def estimate(specs, models, pilot_records=None, warm_repeats=False, cp2=False):
    sums = defaultdict(Decimal)
    for spec in specs:
        cfg = models[spec.model]
        documents = [load(d) for d in spec.documents]
        if pilot_records is None:
            # Planning assumption until M3: 1.35 tokens per word of input text,
            # 1,600 overhead tokens; B uses 5 turns of 3,000 input tokens.
            if spec.condition == "A":
                inputs = 1600 + sum(int(len(d.text.split()) * 1.35) for d in documents)
                outputs = 2800 if spec.question is None else 900
            else:
                inputs = 15000
                outputs = 5000 if spec.question is None else 2000
            charge = cost_usd({"input":inputs, "output":outputs}, cfg["pricing"])
        else:
            # Match condition, model, and task kind to a measured M3 episode.
            # Within that cell, take the nearest filing length. Scale A document
            # input by length; keep measured output and B episode costs intact.
            options = [r for r in pilot_records if r["model"] == spec.model
                       and r["condition"] == spec.condition and r["status"] in ("answered","format_failure")
                       and bool(r["question"]) == bool(spec.question)]
            if not options:
                raise ValueError(f"Missing pilot usage for {spec.model}/{spec.condition}")
            length = sum(len(doc.text) for doc in documents)
            ref = min(options, key=lambda r: abs(r["document_chars"] - length))
            counts = dict(ref["usage"])
            if spec.condition == "A":
                for bucket in counts:
                    if bucket != "output":
                        counts[bucket] = round(counts[bucket] * length / ref["document_chars"])
                if warm_repeats and spec.repeat > 1 and cfg["provider"] == "anthropic":
                    counts["cached_input"] = counts.get("cached_input", 0) + counts.pop("cache_write_5m", 0)
            if cp2 and cfg["provider"] == "anthropic" and spec.condition == "A" and spec.item in ("P2", "FP1"):
                bucket = "cache_write_1h" if spec.item == "P2" else "cached_input"
                counts[bucket] = counts.get(bucket, 0) + counts.pop("cache_write_5m", 0)
            charge = cost_usd(counts, cfg["pricing"])
            if cp2 and spec.repeat > 1:
                charge *= Decimal(str(cfg["batch"]["price_factor"]))
        sums[cfg["provider"]] += charge
    return dict(sums)


def pilot_attempts(run_id):
    if not run_id or '/' in run_id or run_id.startswith('.'):
        raise ValueError("Specify a completed pilot run ID")
    directory = ROOT / "runs" / run_id
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest.get("kind") != "pilot":
        raise ValueError("Expected a pilot manifest")
    records = [json.loads(f.read_text()) for f in directory.glob("raw/*/*/*/*.json")]
    attempts = [(run_id, r) for r in records]
    for path in sorted((ROOT / "runs").glob("pilot-repair-*/manifest.json")):
        child = json.loads(path.read_text())
        if child.get("parent_pilot") == run_id:
            attempts.extend((path.parent.name, json.loads(p.read_text()))
                            for p in path.parent.glob("raw/*/*/*/*.json"))
    return attempts


def episode_key(record):
    return record["model"], record["condition"], record["item"], record["repeat"]


def read_pilot(run_id):
    records = {}
    for origin, row in pilot_attempts(run_id):
        if row["status"] in ("answered", "format_failure") and row.get("usage"):
            key = episode_key(row)
            if key in records:
                raise ValueError(f"Duplicate completed pilot episode: {key}")
            records[key] = dict(row, source_run=origin)
    expected = {(s.model,s.condition,s.item,s.repeat) for s in matrix("pilot")}
    if set(records) != expected:
        raise ValueError("The pilot is incomplete. Resolve missing episodes before M4.")
    return list(records.values())


def run(stage, models, env, keys, budget, preview=False, pilot_id=None, b_repeats=3, repair_model=None):
    specs = list(matrix(stage, b_repeats))
    if not preview:
        checkpoints(stage, (ROOT / "WORKLOG.md").read_text())
    parent = None
    previous = {}
    if repair_model:
        if stage != "pilot" or not pilot_id:
            raise ValueError("Pilot recovery requires the original --pilot-id")
        parent = pilot_id
        previous = {episode_key(r): (origin, r) for origin,r in pilot_attempts(parent)}
        specs = [s for s in specs if s.model == repair_model and
                 previous.get((s.model,s.condition,s.item,s.repeat), (None, {}))[1].get("status") == "transport_failure"]
        if not specs:
            raise ValueError("No terminal transport failures for this model")
    pilot = read_pilot(pilot_id) if stage == "full" else None
    reused = []
    cuts = []
    if pilot:
        reused = [{k: r[k] for k in ("model","condition","item","repeat","source_run")} for r in pilot]
        used_keys = {episode_key(r) for r in reused}
        specs = [s for s in specs if (s.model,s.condition,s.item,s.repeat) not in used_keys]
    projection = estimate(specs, models, pilot, cp2=bool(pilot))
    if pilot:
        from collections import Counter
        from .pilot_report import judge_estimate
        notes = Counter(s.item for s in matrix("full") if not s.question)
        projection["openai"] = judge_estimate(notes, models["judge"])
        if sum(budget.totals().values()) + sum(projection.values()) > budget.total:
            cuts = ["P4", "P6"]
            specs = [s for s in specs if not (s.condition == "B" and s.item in cuts)]
            projection.update(estimate(specs, models, pilot, cp2=True))
        budget.preflight(projection)
    print("Projected USD by provider:", {k:round(float(v),4) for k,v in projection.items()}, flush=True)
    print(f"{len(specs)} episodes, projected total ${sum(projection.values()):.4f}", flush=True)
    if preview:
        budget.preflight(projection)
        return
    clients, missing = {}, []
    for cfg in models.values():
        p = cfg["provider"]
        if p == "openai" or p in clients:
            continue
        if env.get(keys[p]):
            clients[p] = import_module(f".providers.{p}", __package__).Adapter(env[keys[p]])
        elif p not in missing:
            missing.append(p)
    now = datetime.now(timezone.utc)
    kind = "pilot-repair" if parent else stage
    run_id = now.strftime(kind+"-%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    git = subprocess.run(["git","rev-parse","HEAD"], cwd=ROOT, capture_output=True, text=True)
    hashes = {}
    for spec in specs:
        k = spec.condition + "/" + spec.item
        if k not in hashes:
            hashes[k] = digest([prompt([load(n) for n in spec.documents], spec.condition, spec.question),
                                TOOL_SCHEMAS if spec.condition == "B" else {}])
    if pilot and missing:
        raise ValueError("Required M4 provider credential missing")
    metadata = {"reused": reused, "condition_b_cuts": cuts, "kind": kind, "parent_pilot": parent, "run_id":run_id, "created_utc":now.isoformat(),
                "git_sha": git.stdout.strip() if git.returncode == 0 else None,
                "models":models, "output_limit":OUTPUT_LIMIT, "prompt_hashes":hashes,
                "concurrency_per_provider":1, "skipped_providers":missing, "pilot_id":pilot_id,
                "matrix":[asdict(s) for s in specs], "b_repeats":b_repeats,
                "source_hashes":{str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in
                                  (ROOT / "src/evalh").rglob("*.py")}}
    budget.start_run(run_id, metadata, projection)
    directory = budget.runs / run_id
    print("Run:", run_id, "missing credentials:", missing, flush=True)
    batch_work = []
    if pilot:
        from concurrent.futures import ThreadPoolExecutor
        from .batch import run_repeats
        batch_pool = ThreadPoolExecutor(max_workers=4)
        for slot, cfg in models.items():
            repeats = [s for s in specs if s.model == slot and s.repeat > 1]
            if repeats and cfg["batch"]["transport"] != "synchronous":
                batch_work.append(batch_pool.submit(run_repeats, repeats, cfg, clients[cfg["provider"]],
                                                    budget, run_id, directory, OUTPUT_LIMIT))
                specs = [s for s in specs if s not in repeats]
    for spec in specs:
        cfg = models[spec.model]
        if pilot and cfg["provider"] == "anthropic" and spec.condition == "A" and spec.item in ("P1","P2","FP1"):
            cfg = dict(cfg, peer_cache_1h=True)
        if cfg["provider"] not in clients:
            continue
        parts = (spec.model,spec.condition,spec.item)
        path = directory.joinpath("raw",*parts,f"{spec.repeat}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        previous_calls = []
        if parent:
            origin, prior = previous[spec.model,spec.condition,spec.item,spec.repeat]
            previous_calls.extend(budget.runs / f for f in prior.get("replayed_calls", []))
            old_directory = budget.runs / origin / prior["call_directory"]
            previous_calls.extend(sorted(old_directory.glob("*.json")))
        dispatch = Dispatch(budget,run_id,directory.joinpath("calls",*parts,str(spec.repeat)),
                            cfg,OUTPUT_LIMIT,previous_calls=previous_calls)
        docs = [load(n) for n in spec.documents]
        record = {**asdict(spec), "document_chars":sum(len(d.text) for d in docs),
                  "started_utc":datetime.now(timezone.utc).isoformat(), "status":"in_progress"}
        Budget.save(path,record)
        try:
            record.update(run_episode(clients[cfg["provider"]], cfg, docs, spec.condition,
                                      dispatch, OUTPUT_LIMIT, spec.question))
        except BudgetError:
            record["status"] = "budget_stopped"
            raise
        except TransportError as exc:
            record.update(status="transport_failure", error=str(exc))
        finally:
            tools_ms = sum(t["latency_ms"] for t in record.get("tool_log", []))
            record.update(receipts=dispatch.receipts, replayed_calls=dispatch.replayed_calls,
                          retry_count=dispatch.retry_count,
                          usage=dispatch.usage, cost_usd=str(dispatch.cost),
                          latency_ms=dispatch.latency_ms + tools_ms,
                          call_directory=str(dispatch.folder.relative_to(directory)),
                          finished_utc=datetime.now(timezone.utc).isoformat())
            record["batched"] = False
            record["latency_eligible"] = spec.repeat == 1
            if not record["latency_eligible"]:
                record["latency_ms"] = None
            Budget.save(path,record)
    if pilot:
        batch_pool.shutdown(wait=True)
        for job in batch_work:
            job.result()
    return run_id
