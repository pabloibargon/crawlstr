# Browser agent

A synchronous Python browser agent that discovers collections of records using a
local decision model and Playwright accessibility snapshots. The package also
provides collection locator compilation and pagination discovery and replay.

## Setup

Use Python 3.11 or later, [uv](https://docs.astral.sh/uv/) and a running local
llama.cpp server configured with the `d1-3b` model and its SystemOne decision
endpoint (`POST /v1/systemone`). The Playwright version must support
`Locator.normalize()`; use the checked-in lockfile.

```sh
uv sync
uv run playwright install chromium
PYTHONPATH=src uv run python -m crawlstr
```

On Linux, use `uv run playwright install --with-deps chromium` if system browser
libraries are missing. The program opens headless Chromium, handles cookie
consent and writes the extracted records to `results.json` in the current
directory when the crawl completes. Use `--output PATH` to write to another file.

## Architecture

```text
src/crawlstr/
    __main__.py                  cookie consent and record discovery
    agents/navigation.py         action selection, history and step budget
    agents/cookies.py            cookie consent
    agents/records.py            record group selection and validation
    agents/pagination.py         next-page discovery and replay
    browser/session.py           Playwright lifetime, throttling and DOM settling
    browser/aria.py              snapshot parsing and locator resolution
    browser/render.py            scoped ARIA views
    browser/collection.py        compilation of ARIA groups into reusable locators
    decision.py                  decision HTTP client and token counts
```

`NavigationAgent.loop()` checks for a result before selecting an action and
records each attempted action and its outcome. Record discovery groups sibling
ARIA items and uses the decision model to validate a sample from the group.

Collection compilation takes the original ARIA snapshot and the selected items.
It accepts a locator only when it matches the original members in order.
`PaginationAgent` takes the compiled collection locator and can return a
workflow that replays the learned next-page action in the same browser session.

## Configuration

Edit `src/crawlstr/config.yml`. Defaults live in `src/crawlstr/config.py`.

| Setting | Purpose |
| --- | --- |
| `llm.base_url`, `llm.model` | Decision server URL and model name |
| `llm.timeout` | HTTP request timeout in seconds |
| `agent.start_url` | Starting website |
| `agent.description` | Target information type |
| `agent.record_definition`, `agent.record_exclusions` | Semantic acceptance criteria |
| `agent.search_queries` | Queries the navigation agent may submit |
| `agent.max_steps` | Step budget for a cookie or next-page discovery |
| `agent.max_navigation_steps` | Navigation step budget before finding a listing |
| `browser.action_interval_seconds` | Minimum interval between browser interactions |
| `browser.global_timeout` | Browser timeout in milliseconds |
| `logging.level` | Application logging level |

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
