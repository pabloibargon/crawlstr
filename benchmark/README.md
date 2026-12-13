# Crawlstr NLP benchmark

[Baseline report](results/REPORT.md) · [Per-case predictions](results/predictions.jsonl)

Five hand-written JSONL datasets cover English and Spanish funding opportunities.
All examples are fictional. No database rows, scraped text, live browser, hosted
decision API or database credentials are needed. The benchmark reads the record
definition and exclusions from the package YAML and uses explicit local model
settings.

## Run

From `crawlstr/`, install the project with `uv sync`. For a full run, start
Ollama with SystemOne support and make the models below available locally.
The benchmark expects the GLiNER checkpoint in the Hugging Face cache. If
needed, download it once with `uv run hf download fastino/gliner2.5-multi-v1`.

```sh
ollama pull d1:2b
ollama pull embeddinggemma
ollama pull lfm3
uv run python -m benchmark.run
```

The runner writes `benchmark/latest/REPORT.md` and `predictions.jsonl` after
all selected tasks succeed. It leaves the checked-in baseline untouched.
Use `--output PATH` for another directory or `--ollama http://127.0.0.1:11434`
to select a local Ollama root. The decision client appends `/v1`.

```sh
# Only D1 classification and evidence (also needs EmbeddingGemma)
uv run python -m benchmark.run --tasks records evidence

# CPU extraction with cached GLiNER and deterministic sentence splitting
uv run python -m benchmark.run --tasks fixed boundaries

# Recompute the score tables without loading models
uv run python -m benchmark.report benchmark/results/predictions.jsonl
```

## Datasets and calls

| Task selector | Inputs under `data/` | What runs |
|---|---|---|
| `records` | `records.jsonl`, 32 examples evenly split by language and class | `RecordDiscoveryAgent._accepts` and `DecisionClient` with `d1:2b`. The browser is stubbed for the single-item check. |
| `boundaries` | `evidence.jsonl`, 24 cases | `sentence_boundaries` on each source, excluding start and end offsets. |
| `retrieval` | `retrieval.jsonl`, 16 passages, 32 queries | `EmbeddingModel.embed` with `embeddinggemma` at 768 dimensions and cosine ranking over all passages. Both sides use Crawlstr's document prefix. |
| `evidence` | `evidence.jsonl`, 24 cases including six with no answer | `extract_statements` and `extract_entity` with `d1:2b` and `embeddinggemma`. Both calls share the decision client's extraction cache. |
| `fixed` | `metadata.jsonl`, 24 held-out summaries | `MetadataExtractor.extract` and `metadata` with `fastino/gliner2.5-multi-v1` on CPU, using five fixed English labels. |
| `discovered` | `discovery.jsonl`, 10 development summaries per language, then the same held-out set | `FieldDiscovery` with `lfm3`, `discover_schema` with GLiNER, then GLiNER extraction with the retained labels. Each language acts as a separate source. |

## Annotation and scoring

* **Record acceptance** treats individual calls and fellowships as positive.
  Results, funded projects, directories, organisations, guidance and news are
  negatives. Accuracy counts both classes. Precision, recall and F1 use
  acceptance as positive.
* **Metadata** requires an exact field and half-open Unicode character span
  within the original summary. Gold strings must occur exactly once. Titles
  omit generic labels, applicants are separate values, budgets refer to the
  whole call and deadlines use the current closing date including any time.
  An omitted field has no gold value. The `FIELDS` aliases in `tasks.py`
  map English and Spanish schema labels for scoring. Unknown labels count as
  extras. The discovered-label run uses the actual retained labels without
  replacing them with gold names. Discovery uses package defaults including
  seed 42 and extraction threshold 0.5.
* **Evidence** uses English entity prompts in both languages. Each source
  contains hand-segmented sentences joined with one space for inference.
  Sources follow summary, HTML and optional document order. Each list inside
  `facts` contains zero-based indices into the flattened sentences. Its
  members are interchangeable statements of the same fact. For example,
  `[[0,2],[3]]` requires either 0 or 2 plus 3. Only sentences that supply the
  requested value or rule qualify. Raw statement scoring expects every
  annotated sentence. Fact scoring before and after compression and filtering
  gives credit once per fact and penalises redundant outputs. The final score
  uses the visible representative of each group. Predictions retain both
  representative text and the canonical text used in scoring.
* **Retrieval** pairs each passage with one English and one Spanish query.
  The row ID identifies the sole relevant passage. Recall@k is the fraction
  with rank at most k. Mean reciprocal rank averages 1/rank. Ties follow file
  order. The language on a prediction is the query language.
* **Aggregation** matches predictions one-to-one within a case and pools
  true positives, false positives and false negatives before computing
  precision, recall and F1. Zero denominators score zero. Empty gold and empty
  prediction count as an exact match. An incorrect span costs one extra and
  one miss.

These tasks adapt the extraction metrics from `docs/propuesta.typ`. Retrieval
measures passage ranking. Company matching, generated-answer faithfulness and
answer relevance require other components and labels. The small synthetic
samples and templated development sets support regression checks. They cannot
establish performance on live portals or a statistically reliable language gap.

## Baseline runtime

The checked-in predictions used Crawlstr at `c5b8ebc` with local CPU inference.
The sandbox prevented connecting to the Ollama daemon. A temporary offline
transport passed requests to Ollama's bundled `llama-server` (llama.cpp
`6c01da627`, six threads, one slot) over process-local file descriptors.
SystemOne used its original request format. The embedding and chat calls were
translated to the engine's embeddings and structured chat endpoints. The
runner in this directory uses the regular Ollama APIs. Sampling and backend
differences can change the scores.

| Model | Local identifier |
|---|---|
| D1 2B Q8_0 | Ollama `d1:2b` model digest prefix `073313d92b53`, projector `62cc6d74fd1e` |
| EmbeddingGemma 300M BF16 | `0800cbac9c20` |
| LFM3 1.7B Q4_K_M | `3793e1e6e226` |
| GLiNER2.5 multi | Hugging Face revision `7b005274e82da37dcf1f5fd9d6a2ef413c6a004c` |

D1 rejected native span requests, activating Crawlstr's built-in sentence
decisions. The discovery run reused the 20 local LFM3 responses computed
for the development set with the same seed and prompts. Only model outputs
are scored. No gold fields are supplied to schema discovery.
