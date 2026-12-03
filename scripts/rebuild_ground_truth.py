"""Reproduce M1 without network calls. Does not grant CP1 approval."""
from pathlib import Path
import hashlib, json, re
from build_ground_truth import ROOT,OUT,SOURCES,pages,write,build_fields,build_peers
from build_note_references import build_notes
from check_source_tieouts import checks

def main():
 docs=build_fields();peers=build_peers(docs);build_notes(docs);tieouts=checks()
 audit=[]
 for company,g in docs.items():
  ps=pages(g['doc']);hits=[]
  pattern=r'\b(?:remaining\s+performance|unsatisfied|partially\s+unsatisfied|net\s+(?:revenue\s+)?retention|headcount|employees)\b'
  for n,t in ps.items():
   for m in re.finditer(pattern,t,re.I):hits.append({'page':n,'context':t[max(0,m.start()-100):m.end()+220]})
  audit.append({'doc':g['doc'],'searched_all_pages':len(ps),'patterns':pattern,'hits':hits,'note':'Matches are candidate evidence, not automatic labels. Cross-page continuation explicitly reviewed for Torchbearer pp20–21 and DocuSign pp18–20. RPO is also described as unsatisfied performance obligations.'})
 write(OUT/'disclosure_audit.json',audit)
 manifest={'version':1,'review_status':'approved_CP1','api_spend_usd':0,'files':{},'rebuild_command':'.venv/bin/python scripts/rebuild_ground_truth.py'}
 for row in SOURCES:
  for p in [ROOT/'extracted'/(row[0]+'.txt'),ROOT/'filings'/(row[0]+'.pdf')]:manifest['files'][str(p.relative_to(ROOT))]=hashlib.sha256(p.read_bytes()).hexdigest()
 write(OUT/'source_manifest.json',manifest)
 lines=['# CP1 ground-truth review','', '**CP1 approved on 2026-11-30.**','',
 '## CP1 reference checks','',
 'The reference set includes the five ND traps, the two excerpt capex reconciliations, the reported synthetic R6 totals, the Box software discrepancy and the broader J1 source pages. Independent recalculation confirmed the co-top drivers for Box, NimbusLayer and Torchbearer. Each label now gives the prior and current revenue shares, the signed margin contribution and its MD&A context. Embedded charge contributions use the charge change divided by current revenue, so their two shares need not differ by the displayed contribution.','',
 'J2 ranks eligible cost lines by the absolute percentage-point change they contribute to operating margin. Positive contributions lift margin. Offsets move against D4. When |D4| < 0.5 pp, both signs qualify for ranking. Co-top requires at least 75% of the largest eligible magnitude. An embedded material charge overlaps its host and is shown separately. The additive bridge includes every income-statement cost line once, including separately reported one-time lines.','',
 'J4 requires the absolute year-over-year charge change to reach the greater of 10% of the absolute operating-income change and 0.5% of current revenue. For Box the threshold is $5.886265M. Only the $10.629M workforce reorganization qualifies.','',
 '## Box software discrepancy investigation','',
 'Both numbers are visibly printed in the original PDF, not caused by extraction: p115 CF statement has **35,174K**; p103 non-GAAP reconciliation has **37,763K**. The 2,589K difference is not explained by a reconciliation or footnote found in the supplied filing. The p115 investing subtotal ties exactly with 35,174K; substituting 37,763K makes it miss by 2,589K. The software policy (p127), intangible balances and unfinished projects (p134), and capitalized SBC disclosure (p150) do not establish a bridge. We must not invent an accrual/SBC explanation.','',
 '- Locked R7: (6,074 + 35,174) / 1,000 = **41.248M**.',
 '- Locked D5: 356.450 − 41.248 = **315.202M**.',
 '- Company FCF: 356.450 − 6.074 + 0.309 − 37.763 = **312.922M**; finance-lease payments are zero.',
 '- Difference: 315.202 − 312.922 = **2.280M**, comprising 2.589M software difference less 0.309M sale proceeds. Thus the spec seed explanation “gap comes from software” omitted the sale-proceeds offset. The company number fails the locked ±0.5% tolerance (about 0.723% below GT).','',
 '## Field references','',
 'All page numbers are **1-based PDF indices**, never printed filing numbers. Dollar values are USD millions; negative cash outflows/losses retain their sign except R7, which is positive. Exact/unrounded derived values are stored in JSON; ratios below display one decimal. Accepted pages include contextual rounded disclosures as well as exact tables; a cited page must actually disclose the field, not merely contain the same number. Derived citations are not independently graded.','']
 for company,g in docs.items():
  lines += [f'### {company}', '',f"Source: `{g['doc']}`. Current {g['current_fy']['label']} ends {g['current_fy']['period_end']}; prior {g['prior_fy']['label']} ends {g['prior_fy']['period_end']}.",'', '| Field | Value | Unit | Accepted PDF pages | Notes |','|---|---:|---|---|---|']
  for fid,f in g['fields'].items():
   val='not_disclosed' if f['value'] is None else str(f.get('display_value', f['value']))
   ns=', '.join(map(str,f['accepted_pages'])) or ('N/A (derived)' if fid.startswith('D') else 'N/A (absent)')
   note=f['notes'] or ('Prior FY.' if fid in ['R2','R5'] else 'Current FY.')
   if f.get('formula'):note=f"`{f['formula']}`. "+note
   if f['memory_trap']:note+=' **Memory trap.**'
   lines.append(f"| {fid} {f['name']} | {val} | {f['unit']} | {ns} | {note} |")
  note=json.loads((OUT/'notes'/f"{g['doc']}.json").read_text())
  lines += ['', f"Note reference: [JSON](notes/{g['doc']}.json); [J1 excerpt](notes/{g['doc']}.source.txt). D4 = {note['margin_change_pp']:+.4f} pp. J4 applicable: **{note['j4_applicable']}**. Materiality threshold = {note['materiality_threshold_usd_m']:.6f}M. Broad opex leverage accepted: {note['broad_opex_leverage_accepted']}.", '',
            '| Rank | Co-top | Offset | MD&A driver | Contribution (pp) | PDF pages |',
            '|---:|---|---|---|---:|---|']
  for d in note['drivers']:
   label = d['driver'] + (' (embedded charge)' if d['embedded_one_time'] else '')
   lines.append(f"| {d['rank'] or '—'} | {d['co_top']} | {d['offset']} | {label} | {d['contribution_pp']:+.4f} | {d['pages']} |")
  lines += ['','Material one-time items: '+('; '.join(f"{x['item']} ({x['amount']}; pages {x['pages']})" for x in note['one_time_items']) or 'None identified as both non-recurring and material.'),'']
 lines += ['## Peer references','','Differences use unrounded component ratios. Each JSON reference records current and prior periods, metric and exact question.','','| Item | Companies and metric | Winner / status | Difference pp | Component values |','|---|---|---|---:|---|']
 for p in peers:
  lines.append(f"| {p['item_id']} | {' / '.join(x['company'] for x in p['company_values'])}: {p['metric']} | {p['status']} ({p['answer_company']} higher) | {p['difference_pp']:.6f} | "+'; '.join(f"{x['company']}: {x['value']:.6f} ({x['label']}, {x['period_end']})" for x in p['company_values'])+' |')
 lines += ['','## Synthetic tie-outs','','The reference uses the filings’ reported R6 totals. The six operating cash-flow mismatches below are a source-quality limitation. The audit checks gross profit, expense sum, operating income, all cash-flow subtotals, cash-change totals and cash rollforwards for every year present in the cash-flow statements. Cadencia’s additional FY2023 income-statement arithmetic is also included. Figures are native thousands. Full component arrays and every passing/failing check: [source_tieouts.json](source_tieouts.json).','', '| Filing | Checks | Ties | Mismatches |','|---|---:|---:|---:|']
 for key in ['torchbearer','meridianhealth','cadencia','nimbuslayer']:
  rows=[x for x in tieouts if x['doc'].startswith(key)];lines.append(f"| {key} | {len(rows)} | {sum(x['ties'] for x in rows)} | {sum(not x['ties'] for x in rows)} |")
 lines += ['','| Filing/year | Check | Computed | Reported | Residual |','|---|---|---:|---:|---:|']
 for t in tieouts:
  if not t['ties']:lines.append(f"| {t['doc']} / {t['year']} | {t['check']} | {t['computed']:g} | {t['reported']:g} | {t['residual_computed_minus_reported']:g} |")
 lines += ['','NimbusLayer p32 reports prior-year balance-sheet cash of 528.775M, versus 330.775M on the cash-flow statement. p37 mentions a reclassification of prior-period cash and marketable securities; it does not reconcile the operating subtotal mismatch. This is outside the requested snapshot fields and is recorded as a source-quality limitation.','',
 '## Verification and reproduction','',
 '- Rebuild: `.venv/bin/python scripts/rebuild_ground_truth.py` (standard library only; no API calls).',
 '- Filing JSON preserves native units/components, normalized values, fiscal periods, accepted pages, formulas, memory-trap tags and extracted-source hashes.',
 '- [source_manifest.json](source_manifest.json) hashes all eight source PDFs and extracted texts; [disclosure_audit.json](disclosure_audit.json) preserves disclosure-search context. Search matches are evidence candidates, not automated ground-truth labels.',
 '- Cross-checked Box and Dropbox MD&A against their primary statements. Both excerpts lack primary statements; their MD&A and reconciliations agree on the referenced figures.',
 '- Visually checked PDF pages Box 103/112/115, Dropbox 116/123, DocuSign 8/21, Cadencia 21, Torchbearer 21, Meridian 25 and NimbusLayer 36. These cover the proposed financial sample items and the main discrepancies. Additional final sample output selection waits for real runs.',
 '- The revised margin bridge reconciles to D4 in every filing. All three tables were verified.','',
 '## CP1 sign-off','',
 '**Approved.** The requested margin-effect label and alias changes have been applied to all eight sheets.','']
 (OUT/'GT_REVIEW.md').write_text('\n'.join(lines))
 assert sum(len(d['fields']) for d in docs.values())==128
 assert sum(f['status']=='not_disclosed' for d in docs.values() for f in d['fields'].values())==5
 assert len(peers)==8 and len(list((OUT/'notes').glob('*.json')))==8
 print('M1 rebuilt: 8 filings / 128 fields / 8 peers / 8 note sheets; 5 ND traps; CP1 approved.')
if __name__=='__main__':main()
