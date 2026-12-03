"""Submit the two Torchbearer repeats together, with independent billing receipts."""
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
import json
import time

from jsonschema import ValidationError

from .cost import Budget, cost_usd
from .dispatch import max_charge
from .docs import Document
from .episode import validate_answer
from .prompts import prompt


def google_request(body, key, prompt_schema=False):
    config = body["generation_config"]
    request = {
        "metadata": {"episode": key},
        "contents": [{"role": "user", "parts": [{"text": part["text"]} for part in step["content"]]} for step in body["input"]],
        "config": {"system_instruction": body["system_instruction"],
                   "max_output_tokens": config["max_output_tokens"],
                   "thinking_config": {"thinking_level": config["thinking_level"].upper()},
                   "response_mime_type": "application/json",
                   "response_json_schema": body["response_format"]["schema"]},
    }
    if prompt_schema:
        schema = request["config"].pop("response_json_schema")
        request["contents"][-1]["parts"].append({"text":"Return JSON matching this schema:\n" + json.dumps(schema)})
    return request


def submit(provider, client, requests, folder, prompt_schema=False):
    if provider == "anthropic":
        return client.messages.batches.create(requests=[
            {"custom_id": key, "params": body} for key,body in requests.items()]).id
    if provider == "google":
        items = [google_request(body,key,prompt_schema) for key,body in requests.items()]
        Budget.save(folder / "inline_requests.json", items)
        return client.batches.create(model=next(iter(requests.values()))["model"],
                                     src=items).name
    path = folder / "input.jsonl"
    with path.open("w") as out:
        for key, body in requests.items():
            print(json.dumps({"custom_id": key, "method": "POST", "url": "/v1/chat/completions",
                              "body": body}), file=out)
    with path.open("rb") as source:
        upload = client.files.create(file=source, purpose="batch")
    Budget.save(folder / "input_file.json", {"file_id":upload.id})
    return client.batches.create(input_file_id=upload.id, endpoint="/v1/chat/completions",
                                 completion_window="24h").id


def collect(provider, client, job):
    if provider == "anthropic":
        if client.messages.batches.retrieve(job).processing_status != "ended":
            return None
        return {row.custom_id: row.result.message.model_dump(mode="json",exclude_none=True)
                for row in client.messages.batches.results(job) if row.result.type == "succeeded"}
    if provider == "google":
        batch = client.batches.get(name=job)
        if batch.state.value in ("JOB_STATE_FAILED","JOB_STATE_CANCELLED","JOB_STATE_EXPIRED"):
            return {}
        if batch.state.value not in ("JOB_STATE_SUCCEEDED","JOB_STATE_PARTIALLY_SUCCEEDED"):
            return None
        return {item.metadata["episode"]:item.response.model_dump(mode="json",exclude_none=True)
                for item in batch.dest.inlined_responses if item.response}
    batch = client.batches.retrieve(job)
    if batch.status in ("failed","expired","cancelled") and not batch.output_file_id:
        return {}
    if batch.status not in ("completed","expired","cancelled","failed"):
        return None
    result = {}
    for line in client.files.content(batch.output_file_id).text.splitlines():
        row = json.loads(line)
        if (row.get("response") or {}).get("status_code") == 200:
            result[row["custom_id"]] = row["response"]["body"]
    return result


def decode(adapter, provider, raw):
    if provider != "google":
        return adapter.decode(raw)[0], adapter.usage(raw)
    u = raw["usage_metadata"]
    cached = u.get("cached_content_token_count",0)
    parts = raw["candidates"][0].get("content",{}).get("parts",[])
    return ("".join(p.get("text","") for p in parts if not p.get("thought")),
            {"input":u["prompt_token_count"]-cached, "cached_input":cached,
             "output":u.get("candidates_token_count",0)+u.get("thoughts_token_count",0)})


def run_repeats(specs, cfg, adapter, budget, run_id, directory, limit):
    provider = cfg["provider"]
    factor = Decimal(str(cfg["batch"]["price_factor"]))
    pending = {}
    records = {}
    paths = {}
    system, context, task, schema = prompt([Document.load(specs[0].item)],"A")
    for spec in specs:
        key = f"{spec.model}-{spec.repeat}"
        paths[key] = directory / "raw" / spec.model / "A" / spec.item / f"{spec.repeat}.json"
        paths[key].parent.mkdir(parents=True,exist_ok=True)
        records[key] = {**asdict(spec),"status":"batch_pending","batched":True,
                        "latency_eligible":False,"latency_ms":None,"tool_log":[],
                        "receipts":[],"batch_jobs":[],"usage":{},"cost_usd":"0"}
        pending[key] = adapter.prepare(cfg,system,context,task,schema,{},limit)
        Budget.save(paths[key],records[key])
    for attempt in (1,2):
        if not pending:
            break
        folder = directory / "batches" / specs[0].model / str(attempt)
        folder.mkdir(parents=True)
        Budget.save(folder / "requests.json",pending)
        receipts = {}
        try:
            for key, body in pending.items():
                receipts[key] = budget.reserve(run_id,provider,max_charge(body,cfg,limit)*factor)
        except Exception:
            for receipt in receipts.values():
                budget.settle(run_id,receipt,0)
            raise
        for key,receipt in receipts.items():
            records[key]["receipts"].append(receipt)
            Budget.save(paths[key], records[key])
        try:
            job = submit(provider,adapter.client,pending,folder,cfg.get("batch_prompt_schema", False))
        except Exception as error:
            code = getattr(error,"status_code",None) or getattr(error,"code",None)
            Budget.save(folder/"submission_error.json",{"type":type(error).__name__,"http":code})
            for key,receipt in receipts.items():
                if code in (400,401,403,404,422,429):
                    budget.settle(run_id,receipt,0)
                records[key]["status"]="batch_submission_failed"
                Budget.save(paths[key],records[key])
            if code == 403 and attempt == 1 and provider == "moonshot":
                fallback_denied_batch(directory,specs,cfg,adapter,budget,limit)
            return
        Budget.save(folder/"job.json",{"id":job,"provider":provider})
        for key in pending:
            records[key]["batch_jobs"].append(job)
            Budget.save(paths[key],records[key])
        while True:
            try:
                responses = collect(provider,adapter.client,job)
            except Exception as error:
                Budget.save(folder/"poll_error.json",{"type":type(error).__name__})
                responses = None
            if responses is not None:
                break
            time.sleep(30)
        Budget.save(folder/"responses.json",responses)
        retry = {}
        for key,body in pending.items():
            row = records[key]
            if key not in responses:
                row["status"]="batch_result_missing"
                Budget.save(paths[key],row)
                continue
            text, counts = decode(adapter,provider,responses[key])
            charge = cost_usd(counts,cfg["pricing"])*factor
            budget.settle(run_id,receipts[key],charge)
            row["cost_usd"]=str(Decimal(row["cost_usd"])+charge)
            for bucket,value in counts.items():
                row["usage"][bucket]=row["usage"].get(bucket,0)+value
            try:
                output=json.loads(text)
                validate_answer(output,schema)
                row.update(status="answered",output_json=output)
            except (ValueError,TypeError,ValidationError) as error:
                row.update(status="format_failure",output_json=None)
                if attempt==1:
                    row["invalid_output_before_retry"]=responses[key]
                    correction="\nReturn the corrected final JSON. Validation error: "+str(error)[:1600]
                    retry[key]=adapter.prepare(cfg,system,context,task+correction,schema,{},limit)
            row["attempts"]=attempt
            Budget.save(paths[key],row)
        pending=retry


def fallback_denied_batch(directory, specs, cfg, adapter, budget, limit):
    """A definitively denied batch can use the same model's synchronous endpoint."""
    from .dispatch import Dispatch, TransportError
    from .episode import run_episode
    for spec in specs:
        path = directory / "raw" / spec.model / "A" / spec.item / f"{spec.repeat}.json"
        row = json.loads(path.read_text())
        if row["status"] != "batch_submission_failed":
            continue
        evidence = directory / "batches" / spec.model / "1" / "submission_error.json"
        if json.loads(evidence.read_text()).get("http") != 403:
            raise ValueError("Only a definitively denied batch qualifies")
        folder = directory / "calls" / spec.model / "A" / spec.item / str(spec.repeat)
        dispatch = Dispatch(budget,directory.name,folder,cfg,limit)
        row.update(status="in_progress", batched=False, batch_fallback="submission HTTP 403",
                   call_directory=str(folder.relative_to(directory)))
        Budget.save(path,row)
        docs=[Document.load(spec.item)]
        try:
            row.update(run_episode(adapter,cfg,docs,"A",dispatch,limit))
        except TransportError as error:
            row.update(status="transport_failure",error=str(error))
        finally:
            row.update(usage=dispatch.usage,cost_usd=str(dispatch.cost),
                       retry_count=dispatch.retry_count,latency_eligible=False,latency_ms=None)
            row["receipts"].extend(dispatch.receipts)
            Budget.save(path,row)


if __name__=="__main__":
    import argparse
    from dotenv import dotenv_values
    from .docs import ROOT
    from .matrix import matrix
    from .providers.moonshot import Adapter
    from .run_matrix import OUTPUT_LIMIT, checkpoints
    cli=argparse.ArgumentParser(description="Complete definitively denied Kimi batch repeats")
    cli.add_argument("run")
    run=cli.parse_args().run
    if Path(run).name != run:
        raise ValueError("Expected run ID")
    directory=ROOT / "runs" / run
    manifest=json.loads((directory/"manifest.json").read_text())
    if manifest["kind"]!="full":
        raise ValueError("Expected full run")
    checkpoints("full",(ROOT/"WORKLOG.md").read_text())
    env=dotenv_values(ROOT/".env",interpolate=False)
    cfg=manifest["models"]["kimi"]
    budget=Budget(ROOT/"runs",env)
    specs=[s for s in matrix("full") if s.model=="kimi" and s.repeat>1]
    fallback_denied_batch(directory,specs,cfg,Adapter(env["MOONSHOT_API_KEY"]),budget,OUTPUT_LIMIT)
