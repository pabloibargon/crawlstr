# LLM browser template

A minimal synchronous Python project with Playwright, LiteLLM, Instructor and
Pydantic. The default model is `lfm3` running locally in Ollama.

## Setup

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/getting-started/installation/)
and an up-to-date [Ollama](https://ollama.com/download) installation.

Start Ollama if it is not already running (leave this terminal open):

```sh
ollama serve
```

From this project directory, in another terminal:

```sh
ollama pull lfm3
uv sync
uv run playwright install chromium
uv run python main.py
```

On Linux, if Playwright reports missing system libraries, run
`uv run playwright install --with-deps chromium` instead.

## What it does

1. Loads model settings from `config.yml` relative to `main.py`.
2. Opens `https://example.com` in headless Chromium and prints its body ARIA
   snapshot (a compact, YAML-like accessibility tree, not raw HTML).
3. Calls Ollama through LiteLLM's `ollama_chat` provider, wrapped by Instructor in
   `Mode.JSON_SCHEMA` mode, and prints the validated response:

```json
{
  "answer": 42
}
```

The browser snapshot and model request are deliberately independent smoke-test
examples. The schema uses `Literal[42]` to require that exact value and forbids
extra fields. Change it to `int` for a general integer-answer schema.

## Configuration

Edit `config.yml` to change models or endpoints. The `llm` mapping is passed
as keyword arguments to Instructor's `create()` method; `max_retries` is
handled by Instructor and model parameters are forwarded to LiteLLM.

`ollama_chat/lfm3` routes to Ollama's native `/api/chat` endpoint. The `api_base`
should be the server root (no `/v1` suffix). No API key or LiteLLM proxy is
required for local Ollama. If switching to a hosted provider, use its LiteLLM
model prefix and set the provider API key as an environment variable, not in
YAML. The replacement provider must support JSON Schema mode.

## References

- [Instructor and LiteLLM](https://python.useinstructor.com/integrations/litellm/)
- [LiteLLM Ollama provider](https://docs.litellm.ai/docs/providers/ollama)
- [Playwright ARIA snapshots](https://playwright.dev/python/docs/aria-snapshots)
- [Ollama LFM3 model](https://ollama.com/library/lfm3)
