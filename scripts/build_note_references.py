"""Build the §7.2 margin bridge and material-charge references from the supplied filings."""
from decimal import Decimal
from build_ground_truth import OUT, build_fields, pages, write

# Costs in native filing units, current FY then prior FY.
COST_LINES = {
    'Box': [
        ('Cost of revenue', 244647, 228105, 'Higher cost of revenue from software amortization and cloud costs, partly offset by migration savings', [88, 90], ['capitalized software amortization', 'public cloud infrastructure costs', 'cost of revenue']),
        ('R&D', 294542, 264853, 'Higher R&D expense from employee costs and stock compensation as headcount grew', [88, 90], ['research and development investment', 'R&D headcount growth', 'engineering personnel costs']),
        ('Sales and marketing', 403992, 380154, 'Sales and marketing grew 6%, slower than revenue, despite higher employee costs from a 5% headcount increase and workforce reorganization charges', [88, 90, 92], ['sales and marketing leverage', 'sales productivity', 'sales and marketing costs']),
        ('G&A', 150883, 137384, 'Higher general and administrative expense from stock compensation and employee costs', [88, 92], ['G&A costs', 'general and administrative expense']),
    ],
    'Dropbox': [
        ('Cost of revenue', 500.8, 445.1, 'Higher cost of revenue from infrastructure refresh and data center costs', [95, 99], ['data center refresh', 'infrastructure costs', 'lower gross margin']),
        ('R&D', 732, 914.9, 'Lower R&D expense from reduced employee-related costs and allocated overhead', [95, 99], ['lower research and development spending', 'R&D headcount reductions', 'reduced employee-related costs']),
        ('Sales and marketing', 369.9, 460.7, 'Lower sales and marketing spending from advertising and employee cost reductions', [95, 99, 101], ['lower advertising spend', 'FormSwift marketing cuts', 'sales and marketing savings']),
        ('G&A', 230.5, 241.2, 'Lower G&A spending from outside services and allocated overhead', [95, 101], ['G&A savings', 'outside services savings']),
        ('Real estate', -1.3, 0.1, 'Net gain on real estate from subleasing activity', [95, 101], ['sublease gains', 'real-estate adjustments']),
    ],
    'DocuSign': [
        ('Cost of revenue', 663062, 621659, 'Subscription hosting, partner and personnel costs increased, partly offset by lower services costs', [8, 9], ['public cloud migration costs', 'higher hosting costs', 'subscription cost of revenue']),
        ('Sales and marketing', 1203885, 1160993, 'Higher sales and marketing expense from personnel costs, partly offset by lower stock compensation', [8, 9], ['sales and marketing personnel costs', 'commissions', 'sales and marketing leverage']),
        ('R&D', 664985, 588455, 'Higher R&D expense from workforce investment, Lexion headcount and stock compensation', [8, 9], ['R&D workforce investment', 'Lexion integration', 'higher research and development costs']),
        ('G&A', 388989, 375983, 'Higher G&A expense from headcount and annual merit increases', [8, 11], ['G&A personnel costs', 'administrative headcount']),
        ('Restructuring', 0, 29721, 'Absence of prior-year restructuring and related charges', [8, 13, 21], ['no restructuring charge', 'absence of prior restructuring costs', 'restructuring-related benefit']),
    ],
    'Asana': [
        ('Cost of revenue', 86759, 77193, 'Higher cost of revenues from software amortization, personnel and professional services', [5, 6], ['software amortization', 'higher cost of revenue']),
        ('R&D', 301496, 341467, 'Lower R&D expense from personnel cost reductions and higher software capitalization', [5, 7], ['R&D savings', 'lower engineering personnel costs', 'increased capitalized internal-use software']),
        ('Sales and marketing', 406952, 419950, 'Lower sales and marketing expense from personnel and marketing vendor costs', [5, 7], ['sales and marketing savings', 'lower sales personnel expense']),
        ('G&A', 192930, 152001, 'Higher G&A expense from office impairment and personnel costs', [5, 7], ['office impairment', 'higher G&A expense', 'subleased office charges']),
    ],
    'Torchbearer': [
        ('Cost of revenue', 97840, 68690, 'Higher-margin subscription and services mix improved gross margin', [11, 12], ['hardware-intensive costs', 'cost of revenue growth']),
        ('R&D', 52000, 41300, 'Higher R&D expense from personnel, Flare and AI/autonomy programs', [11, 12], ['Flare investment', 'research and development investment', 'AI and autonomy spending']),
        ('Sales and marketing', 45000, 34800, 'Higher sales and marketing expense from enterprise sales expansion', [11, 12], ['enterprise sales force expansion', 'sales and marketing investment']),
        ('G&A', 32000, 23400, 'Higher G&A expense from personnel, D&O insurance and public-company costs', [11, 12], ['IPO-related public-company costs', 'G&A expense growth']),
    ],
    'Meridian': [
        ('Cost of revenue', 456000, 421600, 'Higher cost of revenue from personnel, infrastructure and AI compute costs', [18, 19], ['higher hosting costs', 'AI compute costs', 'cost of revenue growth']),
        ('Sales and marketing', 310000, 278000, 'Higher sales and marketing expense from headcount, commissions and demand generation', [18, 20], ['sales headcount growth', 'commissions', 'sales and marketing investment']),
        ('R&D', 240000, 210000, 'Higher R&D expense from platform, interoperability and AI investment', [18, 20], ['platform investment', 'AI engineering investment', 'R&D investment']),
        ('G&A', 130000, 118000, 'Higher G&A expense from personnel, legal, compliance and public-company costs', [18, 20], ['G&A costs', 'legal and compliance costs']),
        ('Amortization of acquired intangibles', 28000, 30000, 'Amortization declined as intangible assets from earlier acquisitions became more fully amortized', [18, 20], ['reduced acquired-intangible amortization']),
    ],
    'Cadencia': [
        ('Cost of revenue', 150000, 132000, 'Higher cost of revenue from cloud hosting and model-provider fees, offset by efficiency', [21, 22], ['infrastructure efficiency', 'higher hosting and model costs', 'gross margin improvement']),
        ('R&D', 170000, 150000, 'Higher R&D expense from engineering headcount and AI development compute', [21, 22], ['engineering investment', 'AI development costs', 'R&D expense']),
        ('Sales and marketing', 272000, 240000, 'Higher sales and marketing expense but improving sales efficiency and leverage', [21, 22], ['sales and marketing leverage', 'improving sales efficiency', 'installed base leverage']),
        ('G&A', 82000, 72000, 'Higher G&A expense from personnel and professional fees', [21, 22], ['G&A personnel and professional fees']),
    ],
    'NimbusLayer': [
        ('Cost of revenue', 803109, 665694, 'Higher cost of revenue from infrastructure and personnel, offset by platform optimization', [26, 27], ['platform optimization', 'improved cloud utilization', 'serverless economics', 'gross margin improvement']),
        ('R&D', 884120, 712540, 'Higher R&D expense from engineering headcount, development cloud costs and stock compensation', [26, 27], ['engineering investment', 'R&D personnel costs', 'development cloud costs']),
        ('Sales and marketing', 1209948, 1062105, 'Higher sales and marketing expense but lower expense ratio from sales productivity and installed-base leverage', [26, 27], ['sales productivity', 'sales and marketing leverage', 'installed-base expansion motion']),
        ('G&A', 427180, 352905, 'Higher G&A expense from personnel, professional services and compliance', [26, 27], ['G&A costs', 'public-company compliance costs']),
    ],
}
ONE_TIME={
'Box':[
('Non-recurring workforce reorganization',10.629,0,[90,92,100,103,129],['workforce reorganization','severance','restructuring-related costs']),
('Special litigation expenses',1.483,.419,[92,100,103],['litigation expenses','special litigation costs']),
('Acquisition-related operating expenses',.592,.378,[100,103],['acquisition-related expenses','acquisition costs']),
],
'Dropbox': [('2024 reduction-in-workforce severance and related charges',3.7,47.2,[95,125],['workforce reduction charges','severance','restructuring-related charges'])],
'DocuSign':[('Prior-year restructuring and other related charges',0,29.721,[5,8,13,21],['prior-year restructuring','absence of restructuring charges','restructuring-related benefit'])],
'Asana':[('Impairment of long-lived assets related to subleased office space',30.716,6.785,[7,9,11],['office impairment','subleased office impairment','non-recurring impairment charges'])],
}
RANGES={'Box':[[88,93],[100,103],[112,112]],'Dropbox':[[95,101],[116,116],[125,125]],'DocuSign':[[5,5],[8,11],[13,13],[21,21]],'Asana':[[5,7],[9,11]],'Torchbearer':[[10,12],[17,17]],'Meridian':[[18,20],[24,24]],'Cadencia':[[19,22],[29,29]],'NimbusLayer':[[24,27],[34,34]]}

def dec(value):
    return Decimal(str(value))


def make_note(company, gt):
    fields = gt["fields"]
    cur_rev, prior_rev, cur_oi, prior_oi = [
        dec(fields[f]["value"]) for f in ("R1", "R2", "R4", "R5")]
    d4 = 100 * (cur_oi / cur_rev - prior_oi / prior_rev)
    delta = cur_oi - prior_oi
    threshold = max(abs(delta) / 10, cur_rev / 200)
    roughly_flat = abs(d4) < dec(".5")
    scale = 1 if company == "Dropbox" else 1000
    drivers = []
    items = []
    excluded = []
    totals = [Decimal(0), Decimal(0)]

    def add(line, explanation, current, prior, contribution, aliases, ns, embedded):
        offset = contribution * d4 < 0
        prior_share = 100 * prior / prior_rev
        current_share = 100 * current / cur_rev
        fell = current_share < prior_share
        direction = "fell" if fell else "rose"
        effect = "lifted" if contribution > 0 else "reduced"
        # Keep small changes visible, e.g. NimbusLayer's R&D share.
        digits = 2 if round(current_share, 1) == round(prior_share, 1) or abs(contribution) < dec(".05") else 1
        label = (f"{line} {direction} from {prior_share:.{digits}f}% to {current_share:.{digits}f}% "
                 f"of revenue ({contribution:+.{digits}f} pp). ")
        if company == "Torchbearer" and line == "R&D":
            explanation = ("Revenue grew 47% while R&D grew 26%, driven by personnel, "
                           "Flare and AI/autonomy programs.")
        margin_aliases = [f"{line} {direction} as a share of revenue",
                          f"{'Lower' if fell else 'Higher'} {line} as a share of revenue",
                          f"{line} {effect} operating margin"]
        if current > prior > 0:
            margin_aliases.append(f"{line} grew {'slower' if fell else 'faster'} than revenue")
        if contribution > 0 and line == "Cost of revenue":
            margin_aliases.append("Gross margin improved")
        if contribution > 0 and line in {"R&D", "Sales and marketing", "G&A"}:
            margin_aliases.append(f"{line} leverage")
        drivers.append({
            "line": line, "driver": label + explanation.rstrip(".") + ".",
            "prior_revenue_share_pct": float(prior_share), "current_revenue_share_pct": float(current_share),
            "dollar_context": explanation, "source_terms": aliases, "current_usd_m": float(current),
            "prior_usd_m": float(prior), "change_usd_m": float(current-prior),
            "contribution_pp": contribution, "magnitude": f"{contribution:+.4f} pp",
            "embedded_one_time": embedded, "offset": offset,
            "eligible": roughly_flat or contribution * d4 > 0,
            "aliases": margin_aliases, "pages": ns,
        })

    for line, cur, prior, explanation, ns, aliases in COST_LINES[company]:
        cur, prior = dec(cur)/scale, dec(prior)/scale
        totals[0] += cur
        totals[1] += prior
        contribution = 100 * (prior/prior_rev - cur/cur_rev)
        add(line, explanation, cur, prior, contribution, aliases, ns, False)

    if totals != [cur_rev - cur_oi, prior_rev - prior_oi]:
        raise ValueError(f"{company}: cost rows do not reconcile to operating income")
    bridge = sum(d["contribution_pp"] for d in drivers)
    if abs(bridge - d4) > dec("1e-20"):
        raise ValueError(f"{company}: cost line contributions do not sum to D4")
    candidates = list(ONE_TIME.get(company, []))
    if company == "Asana":
        candidates.append(("Restructuring", 3.567, 4.474, [11], ["restructuring charges"]))
    if company == "Dropbox":
        candidates.append(("Real estate", -1.3, .1, [95,101], ["real estate gain"]))
    for name, cur, prior, ns, aliases in candidates:
        cur, prior = dec(cur), dec(prior)
        movement = cur-prior
        if abs(movement) < threshold:
            excluded.append(f"{name}: absolute charge change {abs(movement):f}M below {threshold:f}M.")
            continue
        items.append({"item": name, "amount": f"{prior:f}M to {cur:f}M ({movement:+f}M)",
                      "current_usd_m":float(cur), "prior_usd_m":float(prior),
                      "change_usd_m":float(movement), "material":True, "aliases":aliases,"pages":ns})
        # DocuSign reports its restructuring charge as a standalone cost row.
        if company != "DocuSign":
            charge_context = {
                "Box": "The non-recurring workforce reorganization incurred severance and other personnel costs.",
                "Dropbox": "Severance and related charges from the prior workforce reduction declined.",
                "Asana": "Impairment charges increased on long-lived assets related to subleased office space.",
            }[company]
            add(name, charge_context, cur, prior, -100*movement/cur_rev, aliases, ns, True)
    drivers.sort(key=lambda d: (not d["eligible"], -abs(d["contribution_pp"])))
    top = abs(drivers[0]["contribution_pp"])
    for rank,d in enumerate(drivers,1):
        d["rank"] = rank if d["eligible"] else None
        d["co_top"] = d["eligible"] and abs(d["contribution_pp"]) >= dec(".75")*top
        d["contribution_pp"] = float(d["contribution_pp"])
    broad = all(d["line"] != "Cost of revenue" and not d["embedded_one_time"]
                and d["contribution_pp"] > 0 for d in drivers if d["co_top"])
    if broad:
        for d in drivers:
            if d["co_top"]:
                d["aliases"].append("Operating expenses grew slower than revenue")
    ranges = RANGES[company]
    return {"doc": gt["doc"], "company": company, "review_status": "approved_CP1",
            "margin_change_pp":float(d4), "cost_line_sum_pp":float(bridge),
            "roughly_flat":roughly_flat, "broad_opex_leverage_accepted":broad,
            "operating_income_change_usd_m":float(delta),
            "materiality_threshold_usd_m":float(threshold),
            "source_pages":sorted({n for a,b in ranges for n in range(a,b+1)}),
            "j1_source_page_ranges":ranges,
            "ranking_basis":"Section 7.2. Rank eligible drivers by absolute margin contribution. Embedded material charges overlap their host lines. Revenue alone cannot match a driver.",
            "drivers":drivers, "one_time_items":items,
            "excluded_one_time_candidates":excluded, "j4_applicable":bool(items)}


def build_notes(docs):
    for company, gt in docs.items():
        note = make_note(company, gt)
        doc = gt["doc"]
        write(OUT / "notes" / f"{doc}.json", note)
        text = pages(doc)
        excerpt = "\n\n".join(f"[PAGE {p}]\n{text[p]}" for p in note["source_pages"])
        (OUT / "notes" / f"{doc}.source.txt").write_text(excerpt + "\n")


if __name__ == "__main__":
    build_notes(build_fields())
