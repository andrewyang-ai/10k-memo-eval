"""Shared model-facing prompts. Build questions without reading reference answers."""
import re
from .docs import ROOT

SPEC = (ROOT / "IMPLEMENTATION_SPEC.md").read_text()
SNAPSHOT_SYSTEM = SPEC.split("### 5.2 Snapshot system prompt", 1)[1].split("```", 2)[1].strip()
FIELDS = re.findall(r"^\| (R\d+|D\d+|N1) \| ([^|]+) \| [^|]+ \| (.+?) \|$", SPEC, re.M)
assert len(FIELDS) == 17
TOOL_INSTRUCTION = "Use the tools to find values; you do not have the full document in context."


def obj(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def enum(*values):
    return {"type": "string", "enum": list(values)}


def array(items):
    return {"type": "array", "items": items}


STRING = {"type": "string"}
NUMBER = {"type": "number"}
NULLABLE = {"type": ["number", "null"]}
PAGES = array({"type": "integer"})
FY = obj({"label": STRING, "period_end": STRING})
UNITS = enum("USD_millions", "percent", "pp", "count")
INPUTS = {"D1": ["R1","R2"], "D2": ["R3","R1"], "D3": ["R4","R1"],
          "D4": ["R4","R1","R5","R2"], "D5": ["R6","R7"], "D6": ["R6","R7","R1"]}


def field_schema(field):
    props = {"status": enum("answered", "not_disclosed"), "value": NULLABLE,
             "unit": UNITS, "pages": PAGES}
    if field in INPUTS:
        props["inputs"] = obj({key: NULLABLE for key in INPUTS[field]})
    return obj(props)


SNAPSHOT_SCHEMA = obj({
    "company": STRING, "current_fy": FY, "prior_fy": FY,
    "fields": obj({f: field_schema(f) for f, _, _ in FIELDS if f != "N1"}),
    "analyst_note": STRING, "note_pages": PAGES,
})
PEER_SCHEMA = obj({
    "status": enum("answered", "premise_rejected", "not_disclosed"),
    "answer_company": {"type": ["string", "null"]}, "difference_pp": NULLABLE,
    "company_values": array(obj({"company": STRING, "value": NULLABLE, "fy_label": STRING,
                                 "period_end": STRING, "pages": PAGES})), "explanation": STRING,
})
TOOL_SCHEMAS = {
    "search_document": obj({"doc": STRING, "query": STRING, "k": {"type": "integer"}}),
    "read_page": obj({"doc": STRING, "page": {"type": "integer"}}),
    "calculator": obj({"expression": STRING}),
}
TOOL_SCHEMAS["search_document"]["required"] = ["doc", "query"]


def prompt(documents, condition, peer_question=None):
    if condition not in ("A", "B"):
        raise ValueError("Unknown condition")
    if peer_question:
        system = ("Answer the peer comparison using only the provided filings. State both fiscal "
                  "periods and cite the 1-based PDF page indices. Reject a false premise. Return JSON.")
        task = peer_question + "\n" + "\n".join(
            f"{name}: {definition}" for _, name, definition in FIELDS if name in
            {"capex_current", "free_cash_flow", "fcf_margin_pct", "operating_margin_pct",
             "operating_margin_change_pp", "revenue_growth_pct"})
        schema = PEER_SCHEMA
    else:
        system = SNAPSHOT_SYSTEM
        task = "\n".join(f"{field} {name}: {definition}" for field, name, definition in FIELDS)
        schema = SNAPSHOT_SCHEMA
    if condition == "B":
        system += "\n" + TOOL_INSTRUCTION
        context = "Available filings: " + ", ".join(doc.name for doc in documents)
    else:
        context = "\n".join(f'<document name="{doc.name}">[filing text removed for publication: 14 chars]</document>'
                            for doc in documents)
    return system, context, task, schema
