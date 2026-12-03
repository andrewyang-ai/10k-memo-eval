"""Ungraded transport probes with invented text. No eval filings or judge labels."""
from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module
import json
from uuid import uuid4

from .cost import Budget, BudgetError
from .dispatch import Dispatch, TransportError, max_charge
from .docs import Document
from .prompts import TOOL_SCHEMAS, obj, STRING
from .run_matrix import digest
from .tools import Toolbox

SCHEMA = obj({"echo": STRING})
DOC = Document("demo", "The verification word is plum.", ("The verification word is plum.",))
SYSTEM = "Perform this ungraded tool transport check and return JSON."
TASK = "Call read_page with doc demo and page 1. Copy its verification word to echo."
CACHE_DOC = '<document name="demo">[filing text removed for publication: 104 chars]</document>'
LIMIT = 1024


def verify(budget, configs, env, keys, slots=None, cache=True):
    cases = []
    projection = {}
    skipped = []
    for slot in slots or ("fable","sonnet","neon","kimi","deepseek"):
        cfg = configs[slot]
        provider = cfg["provider"]
        if not env.get(keys[provider]):
            skipped.append(slot)
            continue
        adapter = import_module(f".providers.{provider}", __package__).Adapter(env[keys[provider]])
        body = adapter.prepare(cfg,SYSTEM,"Available filing: demo",TASK,SCHEMA,
                               {"read_page":TOOL_SCHEMAS["read_page"]},LIMIT)
        cases.append((slot,"tool",adapter,body))
        # Single response plus its bounded history in the second request.
        estimate = 2 * max_charge(body,cfg,LIMIT) + Decimal("0.06")
        if cache and slot == "sonnet":
            for repeat in (1, 2):
                cached = adapter.prepare(cfg,SYSTEM,CACHE_DOC,"Return the word plum in echo.",SCHEMA,{},LIMIT)
                cases.append((slot,f"cache{repeat}",adapter,cached))
                estimate += max_charge(cached,cfg,LIMIT)
        projection[provider] = projection.get(provider,Decimal(0)) + estimate
    now = datetime.now(timezone.utc)
    run_id = now.strftime("tools-smoke-%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    print("Ungraded smoke estimate USD:", str(sum(projection.values())), flush=True)
    budget.start_run(run_id, {"kind":"ungraded_tool_cache_smoke","run_id":run_id,"git_sha":None,
                              "created_utc":now.isoformat(),"concurrency_per_provider":1,
                              "models":configs,"skipped":skipped, "prompt_hashes":{
                                 f"{s}/{k}":digest(b) for s,k,_,b in cases}},projection)
    print("Run:",run_id,flush=True)
    results = {}
    for slot,kind,adapter,body in cases:
        base = budget.runs / run_id
        dispatch = Dispatch(budget,run_id,base / "calls" / slot / kind, configs[slot],LIMIT)
        tools = Toolbox([DOC])
        record = {}
        try:
            raw = dispatch(adapter,body)
            text,calls = adapter.decode(raw)
            if kind == "tool":
                if len(calls) != 1 or calls[0][1] != "read_page":
                    raise ValueError("Expected one read_page call")
                cid,name,args = calls[0]
                adapter.advance(body,raw,[(cid,name,json.dumps(tools.call(name,args)))])
                text,more = adapter.decode(dispatch(adapter,body))
                if more:
                    raise ValueError("Additional tool call")
            ok = json.loads(text) == {"echo":"plum"}
            if kind == "cache2":
                ok = ok and dispatch.usage.get("cached_input",0) > 0
            record["status"] = "pass" if ok else "unexpected output or cache miss"
        except (TransportError, ValueError, KeyError, TypeError) as exc:
            record["status"] = str(exc) if isinstance(exc,TransportError) else type(exc).__name__
        record.update(usage=dispatch.usage,cost_usd=str(dispatch.cost),tool_log=tools.log,
                      receipts=dispatch.receipts,latency_ms=dispatch.latency_ms)
        path = base / "raw" / slot / kind / "echo" / "1.json"
        path.parent.mkdir(parents=True)
        Budget.save(path,record)
        results[slot,kind] = record["status"]
        print(slot,kind,record["status"],dispatch.usage,flush=True)
    return all(v == "pass" for v in results.values()) and not skipped
