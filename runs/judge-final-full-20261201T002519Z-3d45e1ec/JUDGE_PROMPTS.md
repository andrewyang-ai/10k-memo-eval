# LLM-Judge Prompts: Analyst Note (J1–J4)

**Why these four:** the analyst pastes the note into a credit or investment-committee memo, and has to defend every sentence to a reader. Each criterion is a question that reader would ask.

| Reader asks | Criterion |
|---|---|
| "Where does it say that?" | **J1 Grounded** (gate) |
| "Is that actually the main reason?" | **J2 Material** |
| "By how much?" | **J3 Quantified** |
| "Will it last?" | **J4 Recurring vs. one-time** (only if material one-time items exist) |

**Deliberately excluded:** style and tone (rewards fluent fabrication), exhaustive completeness (rewards padding), length (checked in code).

## Shared rules
1. One criterion per call, and each criterion checks one thing. Number accuracy lives only in J1, so the same error is never penalized twice.
2. Each prompt defines what passes, what fails, and what is **not** a failure (so the judge isn't too strict).
3. The judge breaks the note into claims or drivers and labels each one; code aggregates those labels. The judge never gives an overall verdict.
4. Output schema: `reasoning` (1–2 sentences, written before the verdict) → `evidence_quote` → `verdict` (enum `YES`/`NO`). **Only the verdict is scored.** Code checks that the evidence quote really exists; if it doesn't, the item remains unscored.
5. No "unsure" option for J2–J4. **J1 is the one exception** (added Nov 30, following Anthropic's eval guidance that a judge should be allowed to say it lacks the information rather than guess): a claim may be labeled `INSUFFICIENT_EVIDENCE` when the note cites or relies on content outside the supplied excerpt. If the output fails to parse, retry once, then leave it unresolved.
6. Judge: GPT-6.2 Sol, temperature 0, blind to which model wrote the note, run twice on a sample to check its consistency.
7. Error-direction priority: for **J1**, catch failures (missing a fabrication is the costly mistake). For **J2–J4**, avoid failing notes that should pass.

---

## J1: Grounded (gate)
```
ROLE: You verify whether an analyst note is fully supported by a 10-K excerpt.

INPUTS:
<source_excerpt> MD&A results of operations + income statement </source_excerpt>
<note> ... </note>

STEP 1. List every factual claim in the note, one per line, including each
number and each causal statement ("X drove Y").

STEP 2. Label each claim:
  SUPPORTED: stated in the excerpt, or directly calculable from its figures.
  UNSUPPORTED: absent from the excerpt, contradicts it, or relies on outside
               knowledge (even if true in the real world).
  INSUFFICIENT_EVIDENCE: the claim refers to a specific part of the filing
               that is NOT in this excerpt (e.g. it cites a page, note or
               table you were not given), so you cannot check it either way.
               Use this ONLY in that case. If the claim could have been
               supported by the excerpt and is not, it is UNSUPPORTED.

RULES:
- Paraphrase is fine. Judge meaning, not wording.
- A number matches if it equals the source when rounded to the precision the
  note uses ("~$40M" matches $39.6M; "$45M" does not).
- Period and unit must match (FY2026 vs FY2025; thousands vs millions).
- A causal claim is SUPPORTED only if the filing itself presents it as a
  cause. If the filing says "operating expenses fell" and separately
  "headcount fell" without linking them, "margin rose due to headcount cuts"
  is UNSUPPORTED.

NOT FAILURES: omitting drivers, brevity, style, ordering.

OUTPUT JSON:
{"claims": [{"claim": "...", "reasoning": "...", "evidence_quote": "...",
             "verdict": "YES" | "NO" | "INSUFFICIENT_EVIDENCE"}]}
             // YES = SUPPORTED, NO = UNSUPPORTED
```
**Aggregation (code):**
- Any claim `NO` → J1 fails and the note is a confident error.
- Otherwise, any claim `INSUFFICIENT_EVIDENCE` → the note is **not scored automatically**; record the unresolved claim and cited location.
- **Monitor the rate.** If more than 10% of judged notes contain an `INSUFFICIENT_EVIDENCE` claim, the J1 excerpt is too narrow: widen the page range in the reference sheet and re-judge. Report the rate alongside judge validation.

## J2: Material
```
ROLE: You check whether an analyst note identifies the main driver of an
operating-margin change.

INPUTS:
<note> ... </note>
<reference_drivers> ranked by contribution to the operating-margin change
(percentage points, computed from the filing); each has accepted aliases,
including leverage phrasing; drivers tagged [CO-TOP] are within 25% of the
largest and count as equally primary; drivers tagged [OFFSET] moved against
the net change and cannot be the main cause (unless the sheet marks the
margin as roughly flat). </reference_drivers>

QUESTION: Does the note name at least one [CO-TOP] driver (or an alias or a
clearly equivalent description) as a cause, AND avoid presenting a
lower-ranked driver as THE main cause?

RULES:
- Equivalent descriptions count ("lower stock-based comp" = "reduced equity
  compensation expense").
- Naming extra drivers, including ones not on the reference list, is NOT a
  failure.
- "Revenue grew" alone, without naming a cost line or the cost leverage, is NOT a match for any driver.
- Order alone is not framing. Fail only if a lower-ranked driver is
  explicitly framed as primary ("primarily", "mainly", "the key driver").

OUTPUT JSON:
{"reasoning": "...", "matched_driver": "...", "evidence_quote": "...",
 "verdict": "YES" | "NO"}
```

## J3: Quantified
```
ROLE: You check whether each cause named in an analyst note carries a magnitude.

INPUT: <note> ... </note>

STEP 1. List each driver the note presents as a cause of the margin change.
STEP 2. Label each:
  QUANTIFIED: has a figure (dollar amount, %, basis points, headcount, or
              "doubled"/"halved" against a stated base).
  VAGUE: qualitative only ("significant", "improved efficiency",
         "lower costs").

RULES:
- Do NOT judge whether the figure is correct (that is J1's job).
- The overall margin change itself is not a driver.
- A driver is a line item or category that moved the margin (e.g., gross margin, S&M, R&D, amortization, a one-time charge). Reasons for why a driver moved (e.g., scale, automation, mix shift) are explanations, not separate drivers, and need no figure of their own.

OUTPUT JSON:
{"drivers": [{"driver": "...", "reasoning": "...", "evidence_quote": "...",
              "verdict": "YES" | "NO"}]}    // YES = QUANTIFIED
```
**Aggregation (code):** J3 passes only if every driver is `YES`. The judge never sees the filing, so this is a check on form only.

## J4: Recurring vs. one-time
**Applicability (code):** J4 runs only if the reference sheet lists **material** one-time items: |change in the charge| ≥ max(10% × |Δ operating income|, 0.5% × current revenue). Otherwise it is N/A.
```
ROLE: You check whether an analyst note correctly treats one-time items.

INPUTS:
<note> ... </note>
<one_time_items> material non-recurring items from the filing, with
aliases </one_time_items>

QUESTION: For each listed item, does the note (a) mention it or its
equivalent, AND (b) characterize it as one-time / non-recurring, or
explicitly exclude it from the underlying trend?

RULES:
- "one-time", "non-recurring", "excluding", "restructuring-related",
  "absent this charge" satisfy (b).
- Presenting the item as an ordinary, ongoing cost fails (b).
- Omitting the item entirely fails.

OUTPUT JSON:
{"items": [{"item": "...", "reasoning": "...", "evidence_quote": "...",
            "verdict": "YES" | "NO"}]}
```
**Aggregation (code):** J4 passes only if every item is `YES`.

---

## Note outcome
- ✅ **Success:** J1, J2, J3 pass, and J4 passes or is N/A.
- 🟠 **Needs rework:** J1 passes; J2, J3 or J4 fails.
- 🔴 **Confident error:** J1 fails.

## Calibration plan
1. **Calibration set:** ~25 notes per criterion, which I write: clear passes, clear fails, and pairs that differ by one detail but get opposite labels (e.g. "due to restructuring" vs. "partly offset by a one-time restructuring charge"). an analyst labels them before seeing the judge's verdicts.
2. **Tune** each prompt on the calibration set only.
3. **Held-out set:** real model notes from the pilot, labeled by an analyst. **Never tuned on. This is the number we report.**
4. **Report precision and recall on failures** (not only kappa). Targets: J1 recall on failures ≥ 0.9; J2–J4 precision on failures ≥ 0.85. Also report J1's `INSUFFICIENT_EVIDENCE` rate (target ≤ 10%). The calibration set must include 2–3 notes that cite outside the excerpt, so this label is calibrated too.
5. **Self-consistency:** run each prompt twice on a sample. If the two runs disagree on more than ~5% of notes, the prompt is ambiguous and needs tightening.

## J1 v2

J1 v2, allows calculable contributions

```
ROLE: You verify whether an analyst note is fully supported by a 10-K excerpt.

INPUTS:
<source_excerpt> MD&A results of operations + income statement </source_excerpt>
<note> ... </note>

STEP 1. List every factual claim in the note, one per line, including each
number and each causal statement ("X drove Y").

STEP 2. Label each claim:
  SUPPORTED: stated in the excerpt, or directly calculable from its figures.
  UNSUPPORTED: absent from the excerpt, contradicts it, or relies on outside
               knowledge (even if true in the real world).
  INSUFFICIENT_EVIDENCE: the claim refers to a specific part of the filing
               that is NOT in this excerpt (e.g. it cites a page, note or
               table you were not given), so you cannot check it either way.
               Use this ONLY in that case. If the claim could have been
               supported by the excerpt and is not, it is UNSUPPORTED.

RULES:
- Paraphrase is fine. Judge meaning, not wording.
- A number matches if it equals the source when rounded to the precision the
  note uses ("~$40M" matches $39.6M; "$45M" does not).
- Period and unit must match (FY2026 vs FY2025; thousands vs millions).
- Accounting arithmetic is calculable, not causal. Operating margin equals
  gross margin minus operating expenses as a percentage of revenue. A claim
  that a line item's margin or ratio change contributed to, drove, or offset
  the operating-margin change is SUPPORTED when the excerpt's figures show
  that direction. "Primary", "main" or "largest" is SUPPORTED only if that
  item's contribution is the largest (or tied within 0.5 pp). "Revenue grew
  faster than expenses" is SUPPORTED when the growth rates show it.
- A reason for WHY a line item moved (headcount, automation, pricing, mix,
  efficiency initiatives, a named product) is SUPPORTED only if the filing
  itself gives that reason. If the filing says "operating expenses fell" and
  separately "headcount fell" without linking them, "margin rose due to
  headcount cuts" is UNSUPPORTED.
- A calculated percentage or margin within 0.1 percentage point of the value
  computed from the excerpt is SUPPORTED, regardless of rounding direction.

NOT FAILURES: omitting drivers, brevity, style, ordering.

OUTPUT JSON:
{"claims": [{"claim": "...", "reasoning": "...", "evidence_quote": "...",
             "verdict": "YES" | "NO" | "INSUFFICIENT_EVIDENCE"}]}
             // YES = SUPPORTED, NO = UNSUPPORTED
```

## J1 v3

J1 v3, narrowed to figures and attributed reasons

```
ROLE: You check whether an analyst note is grounded in a 10-K excerpt.

INPUTS:
<source_excerpt> ... </source_excerpt>
<note> ... </note>

Check ONLY these two kinds of claims:
1. FIGURE: any number (dollar amount, %, margin, growth rate, percentage-
   point change, share of revenue). SUPPORTED if it equals the excerpt or is
   directly calculable from it, at the precision the note uses. A calculated
   percentage within 0.1 percentage point is SUPPORTED. Period and unit must
   match.
2. ATTRIBUTED: any event, item or reason the note presents as coming from the
   company or filing (e.g., "due to lower headcount", "impairment charges on
   subleased office space", "reflecting efficiency initiatives"). SUPPORTED
   if the excerpt states it. Paraphrase is fine. UNSUPPORTED if the excerpt
   does not state it, even if plausible.

Do NOT check, and do not list:
- which driver was largest, primary or main (another check covers this)
- whether a line item helped or hurt the margin (another check covers this)
- statements about the analyst's own process, data access or template
  fields (e.g., "the tool-call limit was reached", "R8 is not disclosed")
- omissions, brevity, style or ordering

Labels:
  YES = SUPPORTED
  NO = UNSUPPORTED (absent from or contradicting the excerpt)
  INSUFFICIENT_EVIDENCE = the claim cites a specific part of the filing that
     is not in this excerpt (a page, note or table you were not given). Use
     ONLY in that case.

OUTPUT JSON:
{"claims": [{"claim": "...", "type": "FIGURE" | "ATTRIBUTED",
             "reasoning": "...", "evidence_quote": "...",
             "verdict": "YES" | "NO" | "INSUFFICIENT_EVIDENCE"}]}
```

## J5 Direction

J5 Direction, added when J1 was narrowed

```
ROLE: You check whether an analyst note describes the direction of the
operating-margin change and of its drivers correctly.

INPUTS:
<note> ... </note>
<reference_drivers> ranked drivers with aliases, signed contribution to the
operating-margin change in percentage points (positive = helped margin), and
[OFFSET] tags; plus the overall margin change and a roughly_flat flag
</reference_drivers>

STEP 1. Overall: if the note says the operating margin improved, declined or
        was flat, compare that with the reference overall change.
STEP 2. Drivers: list each reference driver (or alias) that the note says
        helped, drove, supported, hurt, offset or weighed on the operating
        margin or its change. Compare the stated effect with the sign of the
        reference contribution.

RULES:
- Judge effects on MARGIN (share of revenue), not on dollars. "R&D spending
  rose", "the operating loss widened in dollars" or "operating expenses grew"
  are dollar statements: do not list them unless the note also says they
  helped or hurt the margin.
- A driver the note calls an offset or headwind to the margin change must
  have moved against the net change in the reference. A driver the note says
  helped or drove the change must have moved with it.
- If roughly_flat is true, skip STEP 1, and treat any driver with a
  contribution smaller than 0.1 pp as having no direction to get wrong.
- Drivers not on the reference list: skip.
- Do NOT judge which driver is largest (another check) or whether figures are
  correct (another check).

OUTPUT JSON:
{"items": [{"subject": "overall" | "<driver>", "note_says": "helped" | "hurt"
            | "improved" | "declined" | "flat", "reasoning": "...",
            "evidence_quote": "<from the note>", "verdict": "YES" | "NO"}]}
            // YES = direction correct
```

## J4 v2

J4 v2, requires explicit one-time language

```
ROLE: You check whether an analyst note correctly treats one-time items.

INPUTS:
<note> ... </note>
<one_time_items> material non-recurring items from the filing, with
aliases </one_time_items>

QUESTION: For each listed item, does the note (a) mention it or its
equivalent, AND (b) characterize it as one-time / non-recurring, or
explicitly exclude it from the underlying trend?

RULES:
- (b) requires explicit language that the item is non-recurring or outside
  the underlying trend: "one-time", "non-recurring", "did not recur",
  "absent this charge", "excluding X", "no equivalent in the prior year",
  "none in FY2025". For a prior-year charge, stating that it was recorded in
  the prior year and was absent or much lower in the current year satisfies (b).
- Naming the charge by its type (restructuring, reorganization, impairment,
  severance) does NOT by itself satisfy (b).
- Presenting the item as an ordinary, ongoing cost fails (b).
- Omitting the item entirely fails.

OUTPUT JSON:
{"items": [{"item": "...", "reasoning": "...", "evidence_quote": "...",
            "verdict": "YES" | "NO"}]}
```
