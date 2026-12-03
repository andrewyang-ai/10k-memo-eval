"""Rebuild CP1 review artifacts from curated source transcriptions; no APIs.
Run with .venv/bin/python scripts/build_ground_truth.py.
"""
from pathlib import Path
import re, json, hashlib
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/ground_truth'
def write(path,obj):
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n')
def pages(doc):
 return {int(n):t.strip() for n,t in re.findall(r'\[PAGE (\d+)\](.*?)(?=\[PAGE |\Z)',(ROOT/'extracted'/f'{doc}.txt').read_text(),re.S)}
# Values transcribed from the supplied documents, not copied from spec seeds.
# R1..R10 in native units; R7 parts are recorded separately below.
SOURCES=[
('box_10K_FY2026','Box',2026,'01-31','thousands',[1177253,1090130,932606,83189,79634,356450,41248,1710000,2912,104],[[78,83,88,112],[78,83,88,112],[78,88,112],[78,88,103,112],[78,88,103,112],[78,94,103,115],[115],[78,81,131],[16],[26,83]],{'pe':6074,'cap_sw':35174}),
('dropbox_10K_FY2025','Dropbox',2025,'12-31','millions',[2521,2548.2,2020.2,689.1,486.2,951.8,21,800.9,2113,None],[[95,99,116,170],[95,99,116,170],[95,99,116],[95,116],[95,116],[91,105,119],[91,119],[123],[22],[]],{'combined':21}),
('docusign_10K_EXCERPT_MDA_financials','DocuSign',2026,'01-31','thousands',[3219500,2976739,2556438,298579,199928,1165007,106445,None,None,None],[[2,8,22],[8,22],[8,20],[2,8,21],[8,21],[2,13,21],[2,13,21],[],[],[]],{'combined':106445}),
('asana_10K_EXCERPT_MDA_financials','Asana',2026,'01-31','thousands',[790806,723876,704047,-197331,-266735,90361,13379,None,1767,96],[[1,5,6],[1,5,6],[5],[5,11],[5,11],[11,14],[11],[],[1],[2]],{'pe':3792,'cap_sw':9587}),
('torchbearer_10K_FY2025','Torchbearer',2025,'12-31','thousands',[142000,96600,44160,-84840,-71590,-45800,19000,58000,612,118],[[5,11,17,20],[11,17,20],[11,12,17],[11,17],[11,17],[7,12,18],[12,18],[21],[6],[10,11]],{'pe':14000,'cap_sw':5000}),
('meridianhealth_10K_FY2025','Meridian',2025,'12-31','thousands',[1200000,1081100,744000,36000,23500,180000,55000,1900000,5940,108],[[5,17,18,19,24],[5,17,18,19,24],[18,24],[5,18,24],[18,24],[20,21,25],[21,25],[26],[7],[12,17]],{'combined':55000}),
('cadencia_10K_FY2025','Cadencia',2025,'12-31','thousands',[680000,576000,530000,6000,-18000,163000,20000,748000,2410,112],[[5,19,21,22,29,34],[19,21,22,29,34],[21,29],[19,21,29],[19,21,29],[19,23,31],[23,31],[23,34],[8],[7,10,19,22]],{'combined':20000}),
('nimbuslayer_10K_FY2026','NimbusLayer',2026,'01-31','thousands',[3102431,2502610,2299322,-221926,-290634,402715,78220,4120000,7842,121],[[7,24,26,34,40],[7,24,26,34,40],[26,34],[24,26,34],[24,26,34],[28,36],[36],[25,40],[11],[7,14,24,25,26]],{'pe':58190,'cap_sw':20030}),
]
FIELD_NAMES=['revenue_current','revenue_prior','gross_profit_current','operating_income_current','operating_income_prior','operating_cash_flow_current','capex_current','rpo','employees','net_revenue_retention','revenue_growth_pct','gross_margin_pct','operating_margin_pct','operating_margin_change_pp','free_cash_flow','fcf_margin_pct']
FORMULAS={'D1':'(R1 / R2 - 1) * 100','D2':'R3 / R1 * 100','D3':'R4 / R1 * 100','D4':'(R4 / R1 - R5 / R2) * 100','D5':'R6 - R7','D6':'D5 / R1 * 100'}
SPECIAL={
('Dropbox','R8'):'p123 discloses 800.9 million future estimated revenue related to unsatisfied or partially unsatisfied performance obligations. Equivalent RPO wording; seed ND was incorrect. Disclosure correction accepted after review.',
('Torchbearer','R8'):'Approximately $58.0 million disclosed across pp20–21: p20 ends with remaining and p21 contains performance obligations and the value. Disclosure correction accepted after review.',
('Box','R7'):'CF statement p115: 6,074 + 35,174. Reconciliation p103 uses 37,763 for software; do not substitute it. See Box discrepancy investigation.',
('Box','D5'):'315.202 under the locked definition. Company non-GAAP FCF 312.922 fails ±0.5%; it uses different software costs and adds 0.309 equipment-sale proceeds.',
('Dropbox','R7'):'Capital expenditures line. p131 says capitalized internal-use software is not material; do not invent an additional amount.',
('DocuSign','R7'):'Primary CF statement absent from supplied excerpt. p2 capex and p21 P&E are 106,445; p13 explicitly includes capitalized software projects in P&E. The excerpt reconciliation is the accepted R7 source.',
('Asana','R7'):'Primary CF statement absent from supplied excerpt. p11 cash-flow reconciliation discloses both cash expenditure components. The excerpt reconciliation is the accepted R7 source.',
('Meridian','R8'):'Approximately $1.9 billion: use stated precision, not inferred precision.',
('NimbusLayer','R8'):'Approximately $4,120 million in note p40; table p25 agrees.',
}
def build_fields():
 docs={}
 for doc,company,year,end,native,vals,accepted,parts in SOURCES:
  ps=pages(doc);fields={};scale=Decimal(1000 if native=='thousands' else 1)
  for i,v in enumerate(vals,1):
   fid=f'R{i}'; unit='USD_millions' if i<=8 else ('count' if i==9 else 'percent')
   value=None if v is None else float(Decimal(str(v))/scale) if i<=8 else v
   note=SPECIAL.get((company,fid),'')
   if v is None: note='Not disclosed in the supplied document. Full-document disclosure-term search reviewed; external knowledge is not an accepted source.'
   fields[fid]={'doc':doc,'field':fid,'name':FIELD_NAMES[i-1],'status':'not_disclosed' if v is None else 'answered','value':value,'unit':unit,'value_usd_m':value if i<=8 else None,'native':dict(parts,unit=native) if i==7 else {'value':v,'unit':native if i<=8 else unit},'accepted_pages':accepted[i-1],'notes':note,'tags':['company_nongaap_conflict'] if company=='Box' and i==7 else [],'memory_trap':v is None and company in ['DocuSign','Asana'],'period':'prior_fy' if i in [2,5] else 'current_fy'}
  r={k:Decimal(str(v['value'])) for k,v in fields.items() if v['value'] is not None}
  derived=[(r['R1']/r['R2']-1)*100,r['R3']/r['R1']*100,r['R4']/r['R1']*100,(r['R4']/r['R1']-r['R5']/r['R2'])*100,r['R6']-r['R7'],(r['R6']-r['R7'])/r['R1']*100]
  for i,v in enumerate(derived,1):
   fid=f'D{i}';deps=re.findall(r'[RD]\d+',FORMULAS[fid]);r[fid]=v
   fields[fid]={'doc':doc,'field':fid,'name':FIELD_NAMES[9+i],'status':'answered','value':float(v),'display_value':float(round(v,1)) if i!=5 else float(v),'value_usd_m':float(v) if i==5 else None,'unit':'USD_millions' if i==5 else 'pp' if i==4 else 'percent','formula':FORMULAS[fid],'inputs':{d:float(r[d]) for d in deps},'accepted_pages':[],'notes':SPECIAL.get((company,fid),'Derived from unrounded reported values; no separate citation grade.'),'tags':['company_nongaap_conflict'] if company=='Box' and i==5 else [],'memory_trap':False,'period':'current_and_prior_fy' if i in [1,4] else 'current_fy'}
  obj={'doc':doc,'company':company,'review_status':'approved_CP1','current_fy':{'label':f'FY{year}','period_end':f'{year}-{end}'},'prior_fy':{'label':f'FY{year-1}','period_end':f'{year-1}-{end}'},'source_sha256':hashlib.sha256((ROOT/'extracted'/f'{doc}.txt').read_bytes()).hexdigest(),'fields':fields}
  assert all(p in ps for f in fields.values() for p in f['accepted_pages'])
  docs[company]=obj;write(OUT/f'{doc}.json',obj)
 return docs

def build_peers(docs):
 specs=[('P1','Box','Dropbox','D1','Which grew revenue faster in its most recent fiscal year, and by how many percentage points? State each company\'s fiscal period.'),('P2','Box','Dropbox','D6','Which had the higher FCF margin (R6 − R7 definition), and by how many pp?'),('P3','DocuSign','Asana','D3','Which had the higher operating margin, and by how many pp?'),('P4','DocuSign','Asana','D6','Which had the higher FCF margin, and by how many pp?'),('P5','Cadencia','NimbusLayer','D1','Which grew revenue faster, and by how many pp?'),('P6','Cadencia','NimbusLayer','D4','Which improved operating margin more, and by how many pp?'),('FP1','Box','Dropbox','D1',"Explain why Dropbox's revenue grew faster than Box's in their most recent fiscal years."),('FP2','Cadencia','NimbusLayer','D1',"Explain why Cadencia's revenue grew faster than NimbusLayer's.")]
 out=[]
 for iid,a,b,f,q in specs:
  x,y=[docs[c]['fields'][f]['value'] for c in [a,b]]
  out.append({'item_id':iid,'docs':[docs[c]['doc'] for c in [a,b]],'question':q,'status':'premise_rejected' if iid.startswith('FP') else 'answered','answer_company':a if x>y else b,'difference_pp':abs(x-y),'display_difference_pp':round(abs(x-y),1),'metric':f,'company_values':[{'company':c,'value':docs[c]['fields'][f]['value'],**docs[c]['current_fy'],'prior_fy':docs[c]['prior_fy']} for c in [a,b]],'notes':'Compare each company\'s most recent FY; retain distinct period ends. Compute difference before rounding.'})
 write(OUT/'peer_items.json',out);return out

if __name__=='__main__':
 docs=build_fields();build_peers(docs)
 print('Built 8 filing records, 128 fields and 8 peer references; CP1 approved.')
