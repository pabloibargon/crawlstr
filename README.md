# Browser agent

A synchronous Python browser agent that discovers collections of records using a
local decision model, then compiles successful cookie, collection and pagination
actions into reusable Playwright locators. It learns from the rendered DOM and
accessibility tree rather than maintaining a site-specific scraper catalog.

## Setup

Use Python 3.11 or later, [uv](https://docs.astral.sh/uv/) and a running local
llama.cpp server configured with the `d1-3b` model and its SystemOne decision
endpoint (`POST /v1/systemone`). The Playwright version must support
`Locator.normalize()`; use the checked-in lockfile.

```sh
uv sync
uv run playwright install chromium
uv run python main.py
```

On Linux, use `uv run playwright install --with-deps chromium` if system browser
libraries are missing. The program opens headless Chromium and logs the
collected ARIA snapshots. It does not require a site-specific scraper.

## Architecture

```text
main.py / config.py
    agents/workflow.py           discovery and navigation lifecycle
        agents/cookies.py        session-local consent plans
        agents/navigation.py     navigation choices and route tracking
        agents/information_blocks.py  group selection and validation
        agents/pagination.py     next-page exploration and replay
            agents/page_transition.py  transition validation and rollback
        agents/actions.py        model-facing actions and history
    browser/session.py           browser lifetime and action execution
        browser/document.py      HTTP state, DOM settling and throttling
        browser/view.py          inspection scope and actionable references
            browser/aria/        snapshots, DOM matching and rendering
        browser/collection.py    locator compilation and consistent extraction
        browser/js/              DOM-side algorithms
    decision.py                  HTTP decision protocol, token counts and trace
```

The browser layer owns deterministic browser operations and extraction; it does
not decide which collection or action is semantically appropriate. The agents
own decision prompts and policies. The decision client handles only model
transport, tokenization and tracing. The workflow ties those components together.

### Runtime lifecycle

1. Open the configured start URL and handle cookie consent. Cache a successful
   consent sequence for its origin during this browser session.
2. Discover repeated DOM structures. Compare candidate groups using examples,
   then validate representative individual members against the record definition.
   If no group matches, explore navigation or a configured search query.
3. Compile the selected group into a normalized parent locator and a relative
   selector. Accept only a selector matching the original members exactly, in
   order. Fall back to the discovered snapshots if no reusable locator is found.
4. Discover the next-page control through the ordinary scoped ARIA view. Validate
   that its action advances the listing before saving it for reuse.
5. Replay the learned control and read the same compiled collection on subsequent
   pages. Check stable identities, deduplicate records and recover or stop on
   unsuccessful transitions. Rediscover controls when a learned target fails.

Plans are intentionally session-local. Compilation does not persist selectors
across runs. Semantic validation of a sample establishes the collection type;
it does not guarantee that every extracted record meets every exclusion.

## Configuration

Edit `config.yml` next to `main.py`. Defaults and path resolution live in
`config.py`; the YAML keys are unchanged.

| Setting | Purpose |
| --- | --- |
| `llm.base_url`, `llm.model` | Decision server URL and model name |
| `llm.timeout` | HTTP request timeout in seconds |
| `llm.decision_trace` | Optional JSONL request/response trace, relative to the config directory |
| `llm.history_token_budget` | Token budget for recent browser actions (0 disables history) |
| `agent.start_url` | Starting website |
| `agent.information_description` | Target information type |
| `agent.record_definition`, `agent.record_exclusions` | Semantic acceptance criteria |
| `agent.search_queries` | Queries the navigation agent may submit |
| `agent.max_steps` | Step budget for a cookie or next-page discovery |
| `agent.max_navigation_steps` | Navigation step budget before finding a listing |
| `agent.max_pagination_pages` | Maximum pages, including the initial page |
| `agent.action_interval_seconds` | Minimum interval between browser interactions |
| `agent.max_retry_after_seconds` | Upper bound for retrying a rate-limited document |
| `logging.level` | Application logging level; DEBUG includes rendered ARIA views |

The optional decision trace contains the exact model request and successful
response. Use it to investigate regressions before changing prompts. Traces may
contain webpage text and are gitignored by default.

## Maintenance boundaries

- Keep model instructions in the agent that uses them. Avoid site names and
  domain-specific rules in the browser implementation; configure the record
  definition and search queries instead.
- Preserve locator membership, stable identity and transition checks when
  refactoring. A successful click alone is not evidence of successful pagination.
- Keep the compiled locator as a Playwright locator rather than converting it
  into a guessed CSS representation. The browser may resolve it on a new document.
- Keep DOM scripts under `browser/js/` and load them through its cached loader.
- Prefer small, focused changes. Use live traces and realistic listings to
  distinguish discovery failures from browser interaction and compilation failures.
