# Browser agent

A synchronous Python browser agent that discovers collections of records using a
local decision model and Playwright accessibility snapshots. The package also
provides collection locator compilation and pagination discovery and replay.

## Setup

Use Python 3.11 or later, [uv](https://docs.astral.sh/uv/), a local decision
server configured for the `d1:2b` model and SystemOne endpoint, and an Ollama
server with `embeddinggemma`. The default database is `grants` in a local
PostgreSQL 17 server with pgvector available at `127.0.0.1:5432`.

```sh
uv sync
uv run playwright install chromium
ollama pull embeddinggemma
PYTHONPATH=src uv run python -m crawlstr path/to/config.yml
```

On Linux, use `uv run playwright install --with-deps chromium` if system browser
libraries are missing. The program creates the tables and writes each emitted
record to PostgreSQL. Set `CRAWLSTR_POSTGRES_DSN` to override the DSN in the
configuration file. The database role needs permission to create the tables
and enable the vector extension if it is absent.

## Architecture

```text
src/crawlstr/
    __main__.py                  crawl and database entry point
    agents/navigation.py         action selection, history and step budget
    agents/cookies.py            cookie consent
    agents/records.py            record group selection and validation
    agents/pagination.py         next-page discovery and replay
    browser/session.py           Playwright lifetime, throttling and DOM settling
    browser/aria.py              snapshot parsing and locator resolution
    browser/render.py            scoped ARIA views
    browser/collection.py        compilation of ARIA groups into reusable locators
    ai/decision.py               decision HTTP client and token counts
    ai/generation.py             structured JSON generation via Ollama
    records/schema_discovery.py  field prompts, schema discovery and extraction
    records/                     record ingestion, storage, and enrichment
    records/documents.py         PDF page and DOCX text extraction
    records/ingestion.py         summary, detail, and document ingestion
    records/postgres.py          record writes and hierarchical reads
    records/pages.py             HTML detail sections and document references
    records/metadata.py          metadata discovery and persistence
    records/evidence.py          evidence extraction, compression, and filtering
```

`NavigationAgent.loop()` checks for a result before selecting an action and
records each attempted action and its outcome. Record discovery groups sibling
ARIA items and uses the decision model to validate a sample from the group.

Collection compilation takes the original ARIA snapshot and the selected items.
It accepts a locator only when it matches the original members in order.
`PaginationAgent` takes the compiled collection locator and can return a
workflow that replays the learned next-page action in the same browser session.

## Configuration

Provide a YAML configuration file as the command's path argument. Defaults live
in `src/crawlstr/config.py`. For example:

```yaml
llm:
  base_url: http://localhost:11434/v1
  model: d1:2b
agent:
  start_url: https://example.com/opportunities
  description: funding opportunities
  record_definition: An individual opportunity to apply for funding.
  record_exclusions: []
browser:
  action_interval_seconds: 3.0
  max_retry_after_seconds: 60.0
  global_timeout: 30000
```

| Setting | Purpose |
| --- | --- |
| `llm.base_url`, `llm.model` | Decision server URL and model name |
| `llm.api_key_env` | Optional environment variable containing the decision API bearer key |
| `llm.timeout` | HTTP request timeout in seconds |
| `agent.start_url` | Starting website |
| `agent.description` | Target information type |
| `agent.extraction` | Metadata properties to extract from record content |
| `agent.record_definition`, `agent.record_exclusions` | Semantic acceptance criteria |
| `agent.search_queries` | Queries the navigation agent may submit |
| `agent.max_steps` | Step budget for a cookie or next-page discovery |
| `agent.max_navigation_steps` | Navigation step budget before finding a listing |
| `browser.action_interval_seconds` | Minimum interval between browser interactions |
| `browser.global_timeout` | Browser timeout in milliseconds |
| `postgres.dsn` | PostgreSQL connection string |
| `embedding.base_url`, `embedding.model` | Embedding endpoint and model (Ollama by default) |
| `generation.model`, `generation.timeout`, `generation.context` | Ollama generation model, timeout in seconds and context length in tokens |
| `generation.base_url` | Defaults to `embedding.base_url` for Ollama embeddings, otherwise `http://localhost:11434`. For discovery, `OLLAMA_HOST` takes precedence. |
| `discovery.model` | GLiNER checkpoint for metadata extraction |
| `discovery.discovery_records`, `discovery.development_records`, `discovery.seed` | Schema sampling sizes and random seed |
| `discovery.min_discovery`, `discovery.min_support`, `discovery.max_constancy`, `discovery.max_redundancy`, `discovery.span_iou` | Field selection thresholds |
| `discovery.threshold`, `discovery.label_batch_size` | GLiNER confidence threshold and label batch size (0 uses all labels) |
| `embedding.dimensions` | Embedding width used by pgvector |
| `chunking.size`, `chunking.overlap` | Chunk length and overlap in characters |
| `logging.level` | Application logging level |

For Liquid's hosted SystemOne API, set `llm.base_url` to
`https://api.liquid.ai/decisions/v1`, `llm.model` to `d1.2`, and
`llm.api_key_env` to `LIQUID_API_KEY`. Export the key in that environment
variable before starting the application. Hosted requests use the existing
conservative byte estimate for history limits. Embeddings and ontology discovery
are configured separately.

For Cloudflare Workers AI, replace the embedding settings below with your account
ID in the URL and export your token as `CLOUDFLARE_API_TOKEN`. Setting
`embedding.api_key_env` selects the OpenAI-compatible embeddings API.

```yaml
embedding:
  base_url: https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1
  model: "@cf/baai/bge-base-en-v1.5"
  dimensions: 768
  api_key_env: CLOUDFLARE_API_TOKEN
```

Each listing summary gets one embedding. Detail sections and document text are
split into overlapping chunks, with PDF page numbers retained. Documents are
deduplicated by SHA-256 digest. If you change the embedding model, rebuild the
embeddings together so stored vectors share the same model and dimensions.

## Maintenance boundaries

- Keep model instructions in the agent that uses them. Avoid site names and
  domain-specific rules in the browser implementation; configure the record
  definition and search queries instead.
- Preserve locator membership, stable identity and transition checks when
  refactoring. A successful click alone is not evidence of successful pagination.
- Keep the compiled locator as a Playwright locator rather than converting it
  into a guessed CSS representation. The browser may resolve it on a new document.
- Keep DOM scripts under `browser/js/` and run reads through its shared evaluator.
- Prefer small, focused changes. Use debug logs and realistic listings to
  distinguish discovery failures from browser interaction and compilation failures.

After crawling, the ontology pipeline discovers source-specific fields from
summaries and populates `records.metadata` using Ollama and GLiNER on CPU. The
nullable JSON object maps field names to lists of values and their summary
offsets, or null where a field was not found. Updating a record clears its metadata until extraction runs again. The pipeline checks that summaries have
not changed during extraction before updating the source in a transaction.

Configure `agent.extraction` in `config.yml` with entity names such as `Eligibility conditions` to extract evidence into metadata under those names. Extraction uses the configured decision and embedding models, including summary, page, and linked document evidence.

