"""Arithmetic source audit. Failures describe source inconsistencies, not model grades."""
from build_ground_truth import ROOT, OUT, pages, write
import re
NUM=r'\$?\(?-?\d[\d,]*(?:\.\d+)?\)?|—'
def cells(line):
 # Split labels from columns at the first currency/numeric token after whitespace.
 m=re.search(r'\s(?=\$?\(?-?\d|—)',line)
 if not m:return None
 label=line[:m.start()].strip();tail=line[m.end():]
 if not re.fullmatch(r'[\d\s,$().—%-]+',tail):return None
 nums=[]
 for tok in re.findall(NUM,tail):
  nums.append(0 if tok=='—' else float(tok.replace('$','').replace(',','').replace('(','-').replace(')','')))
 return label,nums

def checks():
 out=[]
 def add(doc,ps,kind,year,components,reported):
  total=sum(components);out.append({'doc':doc,'pages':ps,'check':kind,'year':year,'unit':'native_thousands','components':components,'computed':total,'reported':reported,'residual_computed_minus_reported':total-reported,'ties':abs(total-reported)<0.001,'classification':'ties' if abs(total-reported)<.001 else 'source_arithmetic_inconsistency_pending_CP1'})
 spec=[('torchbearer_10K_FY2025',[17],[18,19],[2025,2024]),('meridianhealth_10K_FY2025',[24],[25],[2025,2024,2023]),('cadencia_10K_FY2025',[29],[31,32],[2025,2024]),('nimbuslayer_10K_FY2026',[34],[36,37],[2026,2025,2024])]
 for doc,ips,cps,years in spec:
  p=pages(doc);rows=[cells(l) for n in ips for l in p[n].splitlines()];rows=[r for r in rows if r]
  def row(pattern):return next(v for k,v in rows if re.fullmatch(pattern,k,re.I))
  rev=row(r'(Total )?revenue');cost=row(r'(Total )?cost of revenue');gross=row('Gross profit');opex=row('Total operating expenses');oi=row(r'(Loss from operations|Income \(loss\) from operations|Operating income)')
  expense=[row(name) for name in ['Research and development','Sales and marketing','General and administrative']]
  if doc.startswith('meridian'):expense.append(row('Amortization of acquired intangibles'))
  for j,y in enumerate(range(years[0],years[0]-len(rev),-1)):
   add(doc,ips,'gross_profit',y,[rev[j],-cost[j]],gross[j]);add(doc,ips,'operating_expense_sum',y,[r[j] for r in expense],opex[j]);add(doc,ips,'operating_income',y,[gross[j],-opex[j]],oi[j])
  sections={};parts=[];net={};beg=end=delta=fx=None
  for line in '\n'.join(p[n] for n in cps).splitlines():
   line=line.strip()
   if re.fullmatch(r'(Cash flows from )?(Operating|Investing|Financing) activities:?',line,re.I):parts=[];continue
   parsed=cells(line)
   if not parsed:continue
   label,vs=parsed
   if len(vs)<len(years):continue
   match=re.match(r'Net cash .* (operating|investing|financing) activities',label,re.I)
   if match:
    key=match[1].lower();net[key]=vs
    for j,y in enumerate(years):add(doc,cps,key+'_subtotal',y,[v[j] for v in parts],vs[j])
    parts=[]
   elif label.startswith('Effect of exchange'):fx=vs
   elif label.startswith('Net increase') or label.startswith('Net (decrease)'):delta=vs
   elif 'beginning of' in label:beg=vs
   elif 'end of' in label:end=vs
   else:parts.append(vs)
  assert len(net)==3 and beg and end and delta,(doc,net,beg,end,delta)
  for j,y in enumerate(years):
   add(doc,cps,'net_cash_change',y,[net[k][j] for k in ['operating','investing','financing']]+([fx[j]] if fx else []),delta[j]);add(doc,cps,'cash_rollforward',y,[beg[j],delta[j]],end[j])
 # Box discrepancy diagnostic, separate from synthetic checks.
 doc='box_10K_FY2026'
 add(doc,[115],'investing_subtotal_using_face_software',2026,[-104363,102600,0,-6074,309,-35174,0],-42702)
 add(doc,[103,115],'investing_subtotal_using_reconciliation_software',2026,[-104363,102600,0,-6074,309,-37763,0],-42702)
 write(OUT/'source_tieouts.json',out)
 return out
if __name__=='__main__':
 data=checks()
 for r in data:
  if not r['ties']:print(r['doc'],r['year'],r['check'],r['computed'],r['reported'],r['residual_computed_minus_reported'])
 print(len(data),'checks;',sum(not r['ties'] for r in data),'source mismatches')
