# Crawlstr benchmark

This benchmark evaluates Crawlstr against manually annotated excerpts from real
records in the `grants` database. The original frozen datasets cover BDNS, UKRI and
Wellcome equally; the EU portal had no stored records when these were sampled.
Each case records its source URL and database record ID. The excerpts and gold
labels were reviewed independently of Crawlstr's extracted metadata.

## Run

From `crawlstr/`, run `uv sync`, start Ollama with SystemOne support, and make
`d1:2b`, `embeddinggemma` and `lfm3` available. The metadata tasks also need the
`fastino/gliner2.5-multi-v1` checkpoint in the Hugging Face cache.

```sh
uv run python -m benchmark.run
uv run python -m benchmark.run --tasks records evidence
uv run python -m benchmark.run --tasks fixed boundaries
```

Results are written to `benchmark/latest/REPORT.md` and `predictions.jsonl`.
Use `--output PATH` to change the output directory and `--ollama URL` to select
another Ollama server. Rescore saved predictions with
`uv run python -m benchmark.report benchmark/latest/predictions.jsonl`.
No database access is needed to run the frozen datasets.

## Tasks and annotations

| Task | Dataset | Annotation and score |
|---|---|---|
| `records` | 18 actual summaries and page excerpts: 3 positives and 3 negatives per source | Accept individual funding opportunities; reject funded awards, organisations and other non-opportunity content. Report accuracy and positive-class precision, recall and F1. |
| `boundaries` | 12 evidence excerpts, 4 per source | Compare sentence boundaries with the manually separated segments. |
| `retrieval` | 12 real summaries, 6 BDNS and 3 each from UKRI and Wellcome, with an English and Spanish query each | Each manually written query has one target record. Report recall@1, recall@3 and mean reciprocal rank. |
| `evidence` | 12 page excerpts, 4 per source, including one negative per source | Extract eligibility evidence. Gold lists sentence indices grouped by equivalent fact; scores cover raw statements, facts and final evidence. |
| `fixed` | 9 summaries, 3 per source | Extract five fixed fields and score exact Unicode character spans. Missing fields are annotated as empty. |
| `discovered` | 9 separate development summaries, 3 per source, plus the same 9 held-out summaries | Discover a schema separately for each source and score its fields and held-out spans. Development and held-out record IDs do not overlap. |

Metadata annotations use half-open `gold_spans` offsets into the original
summary, which disambiguate repeated values. Titles, applicants, total call
budgets, deadlines and funding rates are labelled only where explicitly
present. The field aliases in `tasks.py` map English and Spanish labels for
scoring. Evidence excerpts preserve captured text and identify their original
record and chunk in the case ID. Separate segments are joined with spaces for
inference; `facts` use zero-based segment indices, with alternatives grouped
together. One-to-one matching penalises extra and missed outputs.

The report shows pooled and per-source results as well as language breakdowns;
source and language are confounded in this sample. Its size, manually selected
excerpts, and single-target retrieval judgments make it useful for regression
checks, not a population-wide estimate. It does not measure live browsing,
complete-document evidence recall, or funding eligibility decisions. Archived
synthetic baseline results were removed because they do not score this dataset.

The retrieval dataset also includes three additional Spanish BDNS summaries from
the database, with manually written queries in both languages (12 targets total).
This makes the source distribution unbalanced; retrieval scores remain
single-target diagnostics rather than complete relevance judgments.
