"""Durable, metered Responses batch transport for frozen judge requests."""
import json
import time
from decimal import Decimal
from pathlib import Path
from .cost import Budget, BudgetError, cost_usd
from .dispatch import max_charge
from .dataset import load


def send_group(client, budget, run, directory, config, pending):
    """Reserve every output token before submitting. Recover a submitted job by ID."""
    parent=directory/"batches"
    parent.mkdir(exist_ok=True)
    previous=sorted(parent.glob("*/job.json"))
    if previous and load(previous[-1])["state"]!="settled":
        folder=previous[-1].parent
        info=load(previous[-1])
    else:
        folder=parent/f"{len(previous)+1:04d}"
        folder.mkdir()
        rows=[]
        rates={k:Decimal(str(v))/2 for k,v in config["pricing"].items()}
        for slug,body in pending.items():
            try:
                receipt=budget.reserve(run,"openai",max_charge(body,{"pricing":rates},body["max_output_tokens"]))
            except BudgetError:
                if not rows:raise
                break
            rows.append({"custom_id":slug,"receipt":receipt,"method":"POST","url":"/v1/responses","body":body})
        info={"state":"reserved","receipts":{r["custom_id"]:r["receipt"] for r in rows}}
        Budget.save(folder/"job.json",info)
        with (folder/"inputs.jsonl").open("w") as f:
            for row in rows:
                f.write(json.dumps({k:v for k,v in row.items() if k!="receipt"})+"\n")
    if info["state"]=="reserved":
        with (folder/"inputs.jsonl").open("rb") as f:
            uploaded=client.files.create(file=f,purpose="batch")
        info.update(state="submitting",input_file=uploaded.id)
        Budget.save(folder/"job.json",info)
        try:
            job=client.batches.create(input_file_id=uploaded.id,endpoint="/v1/responses",completion_window="24h")
        except Exception as err:
            if getattr(err,"status_code",None) in (400,401,403,404,422,429):
                for receipt in info["receipts"].values():budget.settle(run,receipt,0)
                info.update(state="rejected",http_status=err.status_code);Budget.save(folder/"job.json",info)
            raise RuntimeError("Judge batch submission failed; see batch journal") from None
        info.update(state="submitted",batch_id=job.id);Budget.save(folder/"job.json",info)
    if info["state"]!="submitted":raise RuntimeError("Inspect interrupted judge batch before submitting more")
    while True:
        job=client.batches.retrieve(info["batch_id"])
        if job.status in ("failed","expired","completed","cancelled"):break
        time.sleep(15)
    if not job.output_file_id:raise RuntimeError("Judge batch has no output file: "+job.status)
    rawfile=folder/"outputs.jsonl"
    if not rawfile.exists():rawfile.write_bytes(client.files.content(job.output_file_id).content)
    rates={k:Decimal(str(v))/2 for k,v in config["pricing"].items()}
    from .providers.openai import Adapter
    responses={}
    for line in rawfile.read_text().splitlines():
        row=json.loads(line);slug=row["custom_id"];response=row["response"]
        if response["status_code"]!=200:raise RuntimeError("Inspect unsuccessful judge batch item "+slug)
        raw=response["body"];usage=Adapter.usage(None,raw);actual=cost_usd(usage,rates)
        receipt=info["receipts"][slug];budget.settle(run,receipt,actual)
        responses[slug]=(raw,usage,actual,receipt)
    if responses.keys()!=info["receipts"].keys():raise RuntimeError("Incomplete judge batch output")
    return folder,info,responses
