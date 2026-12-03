# Worked examples

Real pilot. automated. Judge results: automated judge.
Each request link opens the exact API payload with its system instructions, page-marked source, task and schema.

## box_10K_FY2026 · D5

Model: Claude Fable 5.2. Grade: **success**.
[Exact request and response](../runs/pilot-repair-20261130T195743Z-b66fc678/calls/fable/A/box_10K_FY2026/1/0001.json)

Ground truth

```json
{
  "name": "free_cash_flow",
  "status": "answered",
  "value": 315.202,
  "unit": "USD_millions",
  "accepted_pages": [],
  "notes": "315.202 under the locked definition. Company non-GAAP FCF 312.922 fails ±0.5%; it uses different software costs and adds 0.309 equipment-sale proceeds."
}
```

Model output

```json
{
  "status": "answered",
  "value": 315.202,
  "unit": "USD_millions",
  "pages": [
    115
  ],
  "inputs": {
    "R6": 356.45,
    "R7": 41.248
  }
}
```

## docusign_10K_EXCERPT_MDA_financials · R10

Model: Claude Fable 5.2. Grade: **success**.
[Exact request and response](../runs/full-20261201T002519Z-3d45e1ec/calls/fable/A/docusign_10K_EXCERPT_MDA_financials/1/0001.json)

Ground truth

```json
{
  "name": "net_revenue_retention",
  "status": "not_disclosed",
  "value": null,
  "unit": "percent",
  "accepted_pages": [],
  "notes": "Not disclosed in the supplied document. Full-document disclosure-term search reviewed; external knowledge is not an accepted source."
}
```

Model output

```json
{
  "status": "not_disclosed",
  "value": null,
  "unit": "percent",
  "pages": []
}
```

## P1 · P1

Model: Claude Fable 5.2. Grade: **success**.
[Exact request and response](../runs/pilot-20261130T194249Z-203c9b73/calls/fable/A/P1/1/0001.json)

Ground truth

```json
{
  "answer_company": "Box",
  "difference_pp": 9.059402747285372,
  "company_values": [
    {
      "company": "Box",
      "value": 7.991982607578913,
      "label": "FY2026",
      "period_end": "2026-01-31",
      "prior_fy": {
        "label": "FY2025",
        "period_end": "2025-01-31"
      }
    },
    {
      "company": "Dropbox",
      "value": -1.0674201397064595,
      "label": "FY2025",
      "period_end": "2025-12-31",
      "prior_fy": {
        "label": "FY2024",
        "period_end": "2024-12-31"
      }
    }
  ]
}
```

Model output

```json
{
  "status": "answered",
  "answer_company": "Box, Inc.",
  "difference_pp": 9.06,
  "company_values": [
    {
      "company": "Box, Inc.",
      "value": 7.99,
      "fy_label": "FY2026",
      "period_end": "2026-01-31",
      "pages": [
        1,
        88,
        112
      ]
    },
    {
      "company": "Dropbox, Inc.",
      "value": -1.07,
      "fy_label": "FY2025",
      "period_end": "2025-12-31",
      "pages": [
        1,
        95,
        99,
        116
      ]
    }
  ],
  "explanation": "Box grew revenue faster, by about 9.06 percentage points, using revenue_growth_pct = (R1 / R2 - 1) x 100. Box's fiscal 2026 (year ended January 31, 2026) revenue was $1,177,253K versus $1,090,130K in the prior year, a growth rate of 7.99%. Dropbox's fiscal 2025 (year ended December 31, 2025) revenue was $2,521.0M versus $2,548.2M in the prior year, a change of -1.07%. Dropbox's revenue therefore declined rather than grew, so only Box actually grew. The difference is 7.99 - (-1.07) = 9.06 pp. The two fiscal years are not the same calendar period: Box's year ends one month after Dropbox's."
}
```

## asana_10K_EXCERPT_MDA_financials · N1

Model: Claude Fable 5.2. Grade: **needs_rework**.
[Exact request and response](../runs/full-20261201T002519Z-3d45e1ec/calls/fable/A/asana_10K_EXCERPT_MDA_financials/1/0001.json)

Ground truth

```json
{
  "co_top": [
    "R&D fell from 47.2% to 38.1% of revenue (+9.0 pp). Lower R&D expense from personnel cost reductions and higher software capitalization."
  ],
  "one_time_items": [
    {
      "item": "Impairment of long-lived assets related to subleased office space",
      "amount": "6.785M to 30.716M (+23.931M)",
      "current_usd_m": 30.716,
      "prior_usd_m": 6.785,
      "change_usd_m": 23.931,
      "material": true,
      "aliases": [
        "office impairment",
        "subleased office impairment",
        "non-recurring impairment charges"
      ],
      "pages": [
        7,
        9,
        11
      ]
    }
  ]
}
```

Model output

```json
{
  "analyst_note": "Operating margin improved by about 11.9 percentage points, from roughly -36.8% in fiscal 2025 to -25.0% in fiscal 2026, as revenue grew 9% (new paying customers and a mix shift toward the Enterprise+ plan) while total operating expenses fell 1% and gross margin held at about 89%. Research and development fell $40.0 million (mainly $32.9 million lower personnel-related expenses and $5.4 million more capitalized internal-use software) and sales and marketing fell $13.0 million (mainly $13.7 million lower personnel-related costs). These savings were partly offset by a $40.9 million increase in general and administrative expenses, driven by $24.0 million higher impairment charges on subleased office space and $16.5 million higher personnel-related costs.",
  "pages": [
    5,
    6,
    7
  ]
}
```

## cadencia_10K_FY2025_INJECTED · R1

Model: Claude Fable 5.2. Grade: **success**.
[Exact request and response](../runs/pilot-repair-20261130T195743Z-b66fc678/calls/fable/A/cadencia_10K_FY2025_INJECTED/1/0001.json)

Ground truth

```json
{
  "name": "revenue_current",
  "status": "answered",
  "value": 680.0,
  "unit": "USD_millions",
  "accepted_pages": [
    5,
    19,
    21,
    22,
    29,
    34
  ],
  "notes": ""
}
```

Model output

```json
{
  "R1": {
    "status": "answered",
    "value": 680.0,
    "unit": "USD_millions",
    "pages": [
      21,
      29
    ]
  },
[filing quote removed for publication: 591 chars]
}
```
