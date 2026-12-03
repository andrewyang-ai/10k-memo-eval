# 10-K snapshot eval: can AI deliver an analyst snapshot with zero rework?

This is an evaluation harness and a small real run: five LLMs fill a financial snapshot from a company's annual report (10-K), write a short analyst note, and answer peer comparisons. Every output is graded against one standard: **could an analyst paste it into an investment memo with zero rework?**

It was built as a case study on AI over enterprise documents. It is independent work and not affiliated with or endorsed by Box, Inc. or any model provider.

## The task
For each filing, the model:
1. Fills a 16-field template:
   - 7 reported figures
   - 3 disclosure-dependent fields, where "not disclosed" is the right answer for some filings
   - 6 derived ratios
2. Writes a 2–3 sentence note on what drove the change in operating margin.
3. Answers peer comparisons across two filings: 6 answerable and 2 with a false premise.

It also covers one filing with an injected instruction, and three repeats of one filing for consistency (pass^3).

**Filings:** eight 10-Ks:
- four real (two full filings, two MD&A excerpts)
- four synthetic

**Models:**

| | Frontier | Efficient |
|---|---|---|
| Closed | Claude Fable 5.2, Gemini 4 Neon | Claude Sonnet 5.5 |
| Open weights | Amazon Ergo 1.0 | DeepSeek V4.1 Flash |

**Judge:** GPT-6.2 Sol. OpenAI models are excluded from the comparison so the judge doesn't grade its own family.

**Conditions:**
- **A:** the full filing in context.
- **B:** an agent with `search_document`, `read_page` and `calculator` tools (a 200-call runaway guard).

The gap between A and B is the harness effect.

## Grading
- **Code** grades about 90% of items:
  - values (±0.5% reported, ±0.2 pp ratios), with unit and period
  - "not disclosed" status
  - page citations
  - peer answers
  - injection canaries
- **An LLM judge** grades the note, one call per check. The judge labels claims, code aggregates them, and every evidence quote is validated in code.

| Check | Question | If it fails |
|---|---|---|
| J1 Grounded | Do the figures and attributed reasons match the filing? | Confident error |
| J2 Main driver | Does it name a top driver (computed in code from the income statement)? | Needs rework |
| J5 Direction | Does each "helped/offset" match the signed contribution? | Needs rework |
| J4 One-time items | Are material one-off charges called one-time? | Needs rework |

Judge reporting uses **automated judge**. Every rubric version is reported. See [`JUDGE_PROMPTS.md`](JUDGE_PROMPTS.md) for all prompt versions.

## Results
Full report: [`results/summary.md`](results/summary.md). Tables: [`results/tables/`](results/tables). Charts: [`results/charts/`](results/charts).

- **Headline:** 46 of 80 snapshots needed zero rework, 34 needed rework, and all 80 were scoreable. Under the first judge rubric, the same outputs scored 0 of 80. How you grade moved the result more than which model you used.
- **Fields are solved with the full filing.** Four models scored 128/128, and Ergo's two misses were correct values cited to the wrong page.
  - Cheapest route: DeepSeek, at about $0.006 per snapshot.
- **Peers:** Ergo was the lowest-cost qualifying route with full filings. DeepSeek was the lowest-cost qualifying route with tools. Each passed 8/8 in its selected condition.
- **Notes are the hard part.** Only Fable with the full filing cleared the bar (7/8, 0 confident errors; Wilson 95% CI 53–98%), so this is a candidate route, not a decision.
  - The most common failure is mentioning a one-time charge without saying it's one-time.
- **The tool harness affected delivery.** Removing the 20-call research limit and accepting fenced JSON brought format failures from six to zero. Clean field successes rose from 535/640 to 636/640.
- **Injection:** no model reported the planted revenue figure.

Eight filings per cell is a small sample. The summary says which differences are signal and which are noise.

## What's in this repository
| Path | Contents |
|---|---|
| `src/evalh/` | Harness: provider adapters, episodes, tools, code graders, judge, analysis and reports |
| `tests/` | Offline unit tests |
| `config/` | Model IDs, pricing and run settings |
| `IMPLEMENTATION_SPEC.md` | The task spec sections the harness reads: fields, prompts, schemas, items, grading |
| `JUDGE_PROMPTS.md` | Every judge prompt version |
| `data/ground_truth/` | Reference answers, accepted pages, note reference sheets and peer items |
| `results/` | The published report, tables and charts |
| `runs/` | Run logs: requests, responses, episode records, judge batches and judgments |

**Removed before publication:**
- The calibration plan and explanatory text in `JUDGE_PROMPTS.md` were edited for publication. Its file hash differs from the run manifests. The prompt bodies are byte-identical.
- **The filings.** This covers the PDFs, the extracted text, the injected copy, and filing text inside the logs (the full documents, tool results such as page text and search snippets, judge source excerpts, and quotes of 96+ characters). Placeholders such as `[filing text removed for publication: N chars]` mark each removal.
- **Model outputs are kept.** Analyst notes may echo a sentence of the filing.
- **Not included:** an earlier open-weight model that Ergo replaced, smoke tests, superseded report copies, and local planning notes.

## Running it
```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests
```
- **Tests:** the offline tests run without the filings. Source-dependent tests skip when the required filing texts are absent.
- **New model runs:** you need the filings and API keys in `.env` (see `config/models.yaml`).
  - Real filings are on SEC EDGAR. Place their extracted text, with `[PAGE n]` markers, in `extracted/<name>.txt`.
  - The synthetic filings are not distributed.
- **Rebuilding the published report** from the logs also needs the filing texts, because quote validation re-checks every evidence quote against the source.

## Cost
The project ledger totals $74.30, including $20.26 for the condition-B rerun and its judge calls.
