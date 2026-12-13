# Synthetic grant benchmark

Baseline from 11 December 2026 on Crawlstr `c5b8ebc`. CPU inference used locally cached
`d1:2b`, `embeddinggemma`, `lfm3` and `fastino/gliner2.5-multi-v1`. The sandbox
blocked the Ollama daemon connection. The three Ollama models ran offline
through its bundled llama.cpp engine with a temporary local transport. Crawlstr
used its sentence fallback for D1. See [runtime details](../README.md#baseline-runtime).

## Findings

- **Record acceptance** was correct for 25 of 32 items. D1 missed six opportunities and accepted one award notice (`es01`). It rejected both calls aimed at teams that missed out on earlier funding (`en14`, `es14`).
- **Schema discovery** retained all five expected fields in each language on templated development inputs. Using the retained labels on held-out summaries yielded 86.3% span F1 compared with 87.4% for the fixed English prompts. Both runs extracted every field correctly on 12 of 24 summaries.
- **Metadata** had 11 extra deadline spans out of 16 extra spans overall with fixed labels. Both `en16` and `es16` included the opening date alongside the closing date. In `en20` and `es20` the model treated a portal update as a deadline.
- **Evidence** improved from 66.7% to 75.4% fact F1 after compression and filtering. Extras fell from 20 to 10, with one additional miss. Funding rates accounted for four of the five final misses. In `en05`, D1 missed both rates at extraction. In `es05`, one of two rates survived extraction and the filter removed it.
- **Retrieval** found the target in the top two for every query. Both second-place results were Spanish queries targeting English passages (`en01` and `en05`).
- **Sentence splitting** inserted two extra boundaries, after the Spanish abbreviations “pág.” and “art.” in evidence cases `es02` and `es10`.

These small synthetic sets give useful cases to investigate. The measurements do not establish live-portal performance. The [saved predictions](predictions.jsonl) use IDs scoped to each dataset.

## Overall and language scores

All inputs are fictional. Scores pool predictions within each row. Exact is the share of cases with no misses or extras, including correct empty results. For record acceptance it equals accuracy. Each schema case covers one language.

| Task | Group | Cases | TP | FP | FN | Precision | Recall | F1 | Exact |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Record acceptance | All | 32 | 10 | 1 | 6 | 90.9% | 62.5% | 74.1% | 78.1% |
| Record acceptance | EN | 16 | 6 | 0 | 2 | 100.0% | 75.0% | 85.7% | 87.5% |
| Record acceptance | ES | 16 | 4 | 1 | 4 | 80.0% | 50.0% | 61.5% | 68.8% |
| Sentence boundaries | All | 24 | 34 | 2 | 0 | 94.4% | 100.0% | 97.1% | 91.7% |
| Sentence boundaries | EN | 12 | 17 | 0 | 0 | 100.0% | 100.0% | 100.0% | 100.0% |
| Sentence boundaries | ES | 12 | 17 | 2 | 0 | 89.5% | 100.0% | 94.4% | 83.3% |
| Raw statements | All | 24 | 34 | 10 | 4 | 77.3% | 89.5% | 82.9% | 50.0% |
| Raw statements | EN | 12 | 17 | 3 | 2 | 85.0% | 89.5% | 87.2% | 66.7% |
| Raw statements | ES | 12 | 17 | 7 | 2 | 70.8% | 89.5% | 79.1% | 33.3% |
| Facts before filtering | All | 24 | 24 | 20 | 4 | 54.5% | 85.7% | 66.7% | 25.0% |
| Facts before filtering | EN | 12 | 12 | 8 | 2 | 60.0% | 85.7% | 70.6% | 33.3% |
| Facts before filtering | ES | 12 | 12 | 12 | 2 | 50.0% | 85.7% | 63.2% | 16.7% |
| Final evidence | All | 24 | 23 | 10 | 5 | 69.7% | 82.1% | 75.4% | 50.0% |
| Final evidence | EN | 12 | 12 | 3 | 2 | 80.0% | 85.7% | 82.8% | 75.0% |
| Final evidence | ES | 12 | 11 | 7 | 3 | 61.1% | 78.6% | 68.8% | 25.0% |
| Discovered fields | All | 2 | 10 | 0 | 0 | 100.0% | 100.0% | 100.0% | 100.0% |
| Discovered fields | EN | 1 | 5 | 0 | 0 | 100.0% | 100.0% | 100.0% | 100.0% |
| Discovered fields | ES | 1 | 5 | 0 | 0 | 100.0% | 100.0% | 100.0% | 100.0% |
| Fixed-label spans | All | 24 | 87 | 16 | 9 | 84.5% | 90.6% | 87.4% | 50.0% |
| Fixed-label spans | EN | 12 | 44 | 8 | 4 | 84.6% | 91.7% | 88.0% | 50.0% |
| Fixed-label spans | ES | 12 | 43 | 8 | 5 | 84.3% | 89.6% | 86.9% | 50.0% |
| Discovered-label spans | All | 24 | 85 | 16 | 11 | 84.2% | 88.5% | 86.3% | 50.0% |
| Discovered-label spans | EN | 12 | 42 | 10 | 6 | 80.8% | 87.5% | 84.0% | 50.0% |
| Discovered-label spans | ES | 12 | 43 | 6 | 5 | 87.8% | 89.6% | 88.7% | 50.0% |

## Passage retrieval

Each query has one target. Direction runs from query to passage.

| Direction | Queries | Recall@1 | Recall@3 | MRR |
|---|---:|---:|---:|---:|
| All | 32 | 93.8% | 100.0% | 0.969 |
| EN → EN | 8 | 100.0% | 100.0% | 1.000 |
| EN → ES | 8 | 100.0% | 100.0% | 1.000 |
| ES → EN | 8 | 75.0% | 100.0% | 0.875 |
| ES → ES | 8 | 100.0% | 100.0% | 1.000 |

## Labels retained by schema discovery

- **EN** budget, call title, deadline, eligible applicants, funding rate
- **ES** beneficiarios, intensidad de ayuda, plazo, presupuesto, título de la convocatoria

## Exact character spans by field

| Task | Group | Cases | TP | FP | FN | Precision | Recall | F1 | Exact |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Fixed-label spans | applicants | 24 | 19 | 0 | 3 | 100.0% | 86.4% | 92.7% | 87.5% |
| Fixed-label spans | budget | 24 | 18 | 2 | 0 | 90.0% | 100.0% | 94.7% | 91.7% |
| Fixed-label spans | deadline | 24 | 16 | 11 | 2 | 59.3% | 88.9% | 71.1% | 54.2% |
| Fixed-label spans | rate | 24 | 16 | 0 | 0 | 100.0% | 100.0% | 100.0% | 100.0% |
| Fixed-label spans | title | 24 | 18 | 3 | 4 | 85.7% | 81.8% | 83.7% | 83.3% |
| Discovered-label spans | applicants | 24 | 21 | 1 | 1 | 95.5% | 95.5% | 95.5% | 91.7% |
| Discovered-label spans | budget | 24 | 15 | 1 | 3 | 93.8% | 83.3% | 88.2% | 83.3% |
| Discovered-label spans | deadline | 24 | 16 | 11 | 2 | 59.3% | 88.9% | 71.1% | 54.2% |
| Discovered-label spans | rate | 24 | 16 | 1 | 0 | 94.1% | 100.0% | 97.0% | 95.8% |
| Discovered-label spans | title | 24 | 17 | 2 | 5 | 89.5% | 77.3% | 82.9% | 79.2% |

## Evidence by requested field

| Task | Group | Cases | TP | FP | FN | Precision | Recall | F1 | Exact |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Facts before filtering | Application deadline | 6 | 5 | 4 | 1 | 55.6% | 83.3% | 66.7% | 33.3% |
| Final evidence | Application deadline | 6 | 5 | 2 | 1 | 71.4% | 83.3% | 76.9% | 50.0% |
| Facts before filtering | Eligibility criteria | 8 | 12 | 9 | 0 | 57.1% | 100.0% | 72.7% | 25.0% |
| Final evidence | Eligibility criteria | 8 | 12 | 4 | 0 | 75.0% | 100.0% | 85.7% | 62.5% |
| Facts before filtering | Funding rate | 4 | 3 | 3 | 3 | 50.0% | 50.0% | 50.0% | 0.0% |
| Final evidence | Funding rate | 4 | 2 | 1 | 4 | 66.7% | 33.3% | 44.4% | 25.0% |
| Facts before filtering | Total call budget | 6 | 4 | 4 | 0 | 50.0% | 100.0% | 66.7% | 33.3% |
| Final evidence | Total call budget | 6 | 4 | 3 | 0 | 57.1% | 100.0% | 72.7% | 50.0% |

See [the benchmark guide](../README.md) for annotation rules and limitations.
