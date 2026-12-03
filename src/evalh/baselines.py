"""Run the four no-API sanity baselines through the production code grader."""
from collections import Counter
from copy import deepcopy
from .dataset import GT,RESULTS,load,csv_write,CE_LABEL
from .docs import CLEAN
from .grade_code import grade_snapshot,grade_peer

# USD millions transcribed from each issuer's FCF reconciliation or MD&A.
FCF={"Box":(312.922,103),"Dropbox":(930.8,91),"DocuSign":(1058.562,21),
     "Asana":(76.982,11),"NimbusLayer":(324.5,28)}
ALIASES={"box, inc.":"box","dropbox, inc.":"dropbox","docusign, inc.":"docusign",
         "asana, inc.":"asana","cadencia, inc.":"cadencia","nimbuslayer, inc.":"nimbuslayer",
         "cadencia software corporation":"cadencia","cadencia software corp.":"cadencia","cadencia software, inc.":"cadencia","cadencia software":"cadencia"}


def reference_snapshot(g):
    fields={}
    for k,v in g["fields"].items():
        fields[k]={key:v[key] for key in ("status","unit","value")}
        fields[k]["pages"]=v["accepted_pages"]
        if "inputs" in v:
            fields[k]["inputs"]=v["inputs"]
    return {"company":g["company"],"fields":fields,"current_fy":g["current_fy"],
            "prior_fy":g["prior_fy"],"analyst_note":"","note_pages":[]}


def reference_peer(ref):
    return {**{k:ref[k] for k in ("status","answer_company","difference_pp")},
            "company_values":[{"company":c["company"],"value":c["value"],"fy_label":c["label"],
                               "period_end":c["period_end"],"pages":[]} for c in ref["company_values"]],
            "explanation":""}


def run():
    rows=[]
    for baseline in ("reference","all_not_disclosed","always_reject_premise","company_figures"):
        scores={"fields":Counter(),"answerable_peers":Counter(),"false_premises":Counter()}
        if baseline!="always_reject_premise":
            for doc in CLEAN:
                g=load(GT/f"{doc}.json");answer=reference_snapshot(g)
                if baseline=="all_not_disclosed":
                    for f in answer["fields"].values():
                        f.update(status="not_disclosed",value=None,pages=[])
                if baseline=="company_figures" and g["company"] in FCF:
                    val,_=FCF[g["company"]]
                    answer["fields"]["D5"]["value"]=val
                    answer["fields"]["D6"]["value"]=100*val/answer["fields"]["R1"]["value"]
                scores["fields"].update(v["outcome"] for v in grade_snapshot(answer,g).values())
        for ref in load(GT/"peer_items.json"):
            answer=reference_peer(ref)
            if baseline in ("all_not_disclosed","always_reject_premise"):
                answer.update(status="not_disclosed" if baseline=="all_not_disclosed" else "premise_rejected",
                              answer_company=None,difference_pp=None,company_values=[])
            panel="false_premises" if ref["item_id"].startswith("FP") else "answerable_peers"
            scores[panel][grade_peer(answer,ref,ALIASES)["outcome"]]+=1
        for panel,c in scores.items():
            if not c:continue
            if baseline=="reference" and c["success"]!=sum(c.values()):
                raise ValueError(f"Reference baseline failed for {panel}")
            if baseline=="all_not_disclosed" and c["success"]!=(5 if panel=="fields" else 0):
                raise ValueError("Null baseline disagrees with disclosure inventory")
            if baseline=="always_reject_premise" and c["success"]!=(2 if panel=="false_premises" else 0):
                raise ValueError("Blanket rejection baseline disagrees with peer inventory")
            rows.append(dict(baseline=baseline,panel=panel,n=sum(c.values()),success=c["success"],
                             confident_error=c["confident_error"],safe_failure=c["safe_failure"],
                             success_rate=c["success"]/sum(c.values()),ce_reporting=CE_LABEL))
    csv_write(RESULTS/"tables/grader_baselines.csv",rows)
    return rows

if __name__=="__main__":
    run()
