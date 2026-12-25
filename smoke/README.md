# Product E2E Smoke Tests

`smoke/` is local-only. It can launch subprocesses, call real providers, touch
and local model servers. Installer checks
also live here as an opt-in suite. Regular CI collects only `tests/` and `e2e/`.

## Taxonomy

- `smoke/installers/`: installer and uninstaller lifecycle checks with
  isolated files and simulated downloads. These do not install real tools.
- `smoke/prereq/`: liveness checks that prove the server, routes, auth, CLI
  scripts, provider pings, and local `/models` are reachable.
  These are prerequisites only.
- `smoke/product/`: end-to-end product scenarios. Feature smoke coverage comes
  from these tests, not from route/header/provider pings.
- `smoke/features.py`: source-of-truth feature map:
  feature -> subfeature -> scenario -> env -> expected behavior -> failure class.

## Required Local Commands

```powershell
uv run pytest smoke --collect-only -q
uv run pytest smoke -n 0 -s --tb=short
```

The second command skips everything unless `GR_LIVE_SMOKE=1` is set, but still
writes skip entries to `.smoke-results/`.

Run only the installer checks:

```powershell
$env:GR_LIVE_SMOKE = "1"
uv run pytest smoke/installers
```

## Product Smoke Run

```powershell
$env:GR_LIVE_SMOKE = "1"
uv run pytest smoke -n 0 -s --tb=short
```

Provider smoke scenarios can run providers in parallel while preserving
sequential execution within each provider:

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "providers"
uv run pytest smoke -n auto --dist=loadgroup -s --tb=short
```

Provider product E2E runs once per configured provider, independent of `MODEL`,
`MODEL_FABLE`, `MODEL_OPUS`, `MODEL_SONNET`, and `MODEL_HAIKU`. Defaults come from the provider
catalog/docs and can be overridden with `GR_SMOKE_MODEL_<PROVIDER>`, for example
`GR_SMOKE_MODEL_DEEPSEEK=deepseek-v4-pro` (or `deepseek-v4-flash`). If no provider smoke model is
configured, live product smoke fails as `missing_env` unless you explicitly set
`GR_ALLOW_NO_PROVIDER_SMOKE=1`.

### Focused free-provider run

Select models explicitly for a bounded provider run. Before running, refresh each
provider's model catalog and verify that each selected ID is present and eligible
under your account's free allowance. Catalog access alone does not establish free
inference. Stop if a selection is unavailable rather than substituting a model.

These selections were verified on 2026-11-13. Mistral was excluded because its
inference endpoint returned 429, even though its catalog was accessible.

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "providers,tools,rate_limit"
$env:GR_SMOKE_PROVIDER_MATRIX = "nvidia_nim,open_router,groq,gemini,cloudflare"
$env:GR_SMOKE_MODEL_NVIDIA_NIM = "nvidia/nemotron-3.5-lightning-30b-a3b"
$env:GR_SMOKE_MODEL_OPEN_ROUTER = "nvidia/nemotron-3.5-lightning:free"
$env:GR_SMOKE_MODEL_GROQ = "openai/gpt-oss-20b"
$env:GR_SMOKE_MODEL_GEMINI = "models/gemini-3.1-flash-lite"
$env:GR_SMOKE_MODEL_CLOUDFLARE = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
uv run pytest smoke/product/test_provider_product_live.py -n 3 --dist=loadgroup -v --tb=short -k "text_multiturn or adaptive_thinking_history or interleaved_thinking_tool or tool_use_then_text_history or tool_result_continuation or tool_history_resume or provider_disconnect or gemini_thought_signature"
```

These provider scenarios isolate tier routes, fallbacks, and reasoning overrides
inside each test server. They cover generated conversation history and tool-result
continuation. The tool-history resume case reuses a completed assistant turn. It
does not simulate disconnecting halfway through a tool call. Gemini uses real
signed history and skips the two synthetic Chat history-shape cases.

Provider grouping requires the compatible pytest/xdist versions in `uv.lock`.
The scheduling contract test verifies actual worker assignments. Keep the lock
and development dependency constraints together when upgrading the test runner.

## Targets

Default targets:

| Target | Product scenarios | Required environment |
| --- | --- | --- |
| `api` | messages, count_tokens full payload, errors | configured provider for streaming and non-streaming messages |
| `auth` | canonical bearer auth, conflicting legacy headers, invalid/missing auth | none; test sets an isolated token |
| `cli` | server entrypoint, Claude CLI adaptive thinking, automatic WebSearch, Auto-mode classifier | Claude CLI binary and provider only for real CLI; connected OpenAI account for Auto mode; `GR_SMOKE_RUN_WEB_TOOLS=1` for WebSearch |
| `clients` | VS Code and JetBrains Claude Code protocol payloads | configured provider |
| `config` | env precedence, removed-env migration, proxy/timeouts | none |
| `extensibility` | provider runtime construction | none |
| `providers` | multi-turn text, adaptive thinking history, tools, disconnect, errors | configured providers, optional `GR_SMOKE_MODEL_*` |
| `tools` | forced tool_use and tool_result continuation | tool-capable configured provider |
| `rate_limit` | disconnect cleanup and follow-up request | configured provider |
| `lmstudio` | local `/models` plus OpenAI-chat-backed Messages through proxy | running LM Studio server |
| `llamacpp` | local `/models` plus OpenAI-chat-backed Messages through proxy | running llama-server |
| `ollama` | local `/v1/models` plus OpenAI-chat-backed Messages through proxy | running Ollama server |

Heavy targets are opt-in:

| Target | Product scenarios | Required environment |
| --- | --- | --- |
| `nvidia_nim_cli` | Claude Code CLI feature matrix across NIM models | `NVIDIA_NIM_API_KEY`, Claude CLI |
| `nvidia_nim_vision` | Claude-style image tool result reaches a NIM vision model as pixels | `NVIDIA_NIM_API_KEY`, `GR_SMOKE_MODEL_NVIDIA_NIM_VISION` |
| `openrouter_free_cli` | Claude Code CLI feature matrix across OpenRouter free models | `OPENROUTER_API_KEY`, Claude CLI |

## Examples

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_PROVIDER_MATRIX = "open_router,nvidia_nim,deepseek,lmstudio,llamacpp,ollama"
uv run pytest smoke/product -n 0 -s --tb=short
```

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "ollama"
$env:OLLAMA_BASE_URL = "http://localhost:11434"
uv run pytest smoke/prereq smoke/product -n 0 -s --tb=short
```

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "nvidia_nim_cli"
$env:GR_SMOKE_NIM_MODELS = "nvidia/nemotron-3.5-lightning-30b-a3b,moonshotai/kimi-k3,minimaxai/minimax-m3.1-flash,nvidia/nemotron-3-ultra-550b-a55b"
uv run pytest smoke/product -n 0 -s --tb=short
```

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "openrouter_free_cli"
$env:GR_SMOKE_OPENROUTER_FREE_MODELS = "nvidia/nemotron-3-super-120b-a12b:free,poolside/laguna-s-2.1:free,poolside/laguna-xs-2.1:free"
uv run pytest smoke/product -n 0 -s --tb=short
```

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "cli"
$env:GR_SMOKE_PROVIDER_MATRIX = "openai"
$env:GR_SMOKE_MODEL_OPENAI = "gpt-5.6-luna"
uv run pytest smoke/product/test_client_product_live.py -n 0 -s --tb=short -k claude_auto_mode_openai_connected
```

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "config,extensibility"
uv run pytest smoke/product -n 0 -s --tb=short
```

NVIDIA NIM vision regression (PowerShell):

```powershell
$env:GR_LIVE_SMOKE = "1"
$env:GR_SMOKE_TARGETS = "nvidia_nim_vision"
$env:GR_SMOKE_MODEL_NVIDIA_NIM_VISION = "meta/llama-3.2-11b-vision-instruct"
uv run pytest smoke/product/test_nvidia_nim_vision_product_live.py -n 0 -s --tb=short
```

NVIDIA NIM vision regression (POSIX):

```bash
GR_LIVE_SMOKE=1 \
GR_SMOKE_TARGETS=nvidia_nim_vision \
GR_SMOKE_MODEL_NVIDIA_NIM_VISION=meta/llama-3.2-11b-vision-instruct \
uv run pytest smoke/product/test_nvidia_nim_vision_product_live.py -n 0 -s --tb=short
```

## Environment

- Runtime settings use the isolated managed `~/.gravityroute/.env`; `GR_ENV_FILE` is
  exercised only by the one-time legacy migration smoke.
- `GR_LIVE_SMOKE=1`: enables live smoke execution.
- `GR_ALLOW_NO_PROVIDER_SMOKE=1`: permits no-provider live smoke for harness work.
- `GR_SMOKE_TARGETS`: comma-separated targets, or `all`.
- `GR_SMOKE_PROVIDER_MATRIX`: comma-separated provider prefixes to require.
- `GR_SMOKE_MODEL_<PROVIDER>`: optional per-provider smoke model override.
  Use the uppercase provider ID, such as `GR_SMOKE_MODEL_KILO`. Values may
  include the provider prefix or just the model name for that provider.
- `GR_SMOKE_MODEL_NVIDIA_NIM_VISION`: required explicit NIM vision model for
  the opt-in `nvidia_nim_vision` target; it never falls back to the text model.
- `GR_SMOKE_MODEL_MISTRAL_REASONING`: optional override for the dedicated
  Mistral native reasoning smoke, default `mistral/mistral-medium-3-5`.
- `GR_SMOKE_NIM_MODELS`: optional comma-separated NVIDIA NIM CLI matrix models
  that replace the default characterization set.
- `GR_SMOKE_NIM_EXTRA_MODELS`: optional comma-separated NVIDIA NIM CLI matrix
  models appended to the default or replacement set.
- `GR_SMOKE_OPENROUTER_FREE_MODELS`: optional comma-separated OpenRouter free
  CLI matrix models that replace the default characterization set.
- `GR_SMOKE_OPENROUTER_FREE_EXTRA_MODELS`: optional comma-separated OpenRouter
  free CLI matrix models appended to the default or replacement set.
- `GR_SMOKE_TIMEOUT_S`: per-request/subprocess timeout, default `45`.
- `GR_SMOKE_CLAUDE_BIN`: Claude CLI executable name, default `claude`.
- `GR_SMOKE_RUN_WEB_TOOLS=1`: enables the combined real-provider automatic
  WebSearch and installed Claude Code WebSearch scenario, including a public
  DuckDuckGo request.

## Windows / nested `uv run`

Run smoke the same way you run tests (`uv run pytest smoke` from the repo). Child
processes use the **same Python interpreter** as the test runner, not nested
`uv run`, so Windows does not try to replace `gr-server.exe` while it is
locked.

## Failure Classes

Smoke artifacts are written to `.smoke-results/` and redact env values whose
names contain `KEY`, `TOKEN`, `SECRET`, `WEBHOOK`, or `AUTH`.

- `missing_env`: required credentials, binary, provider config, local provider
  server/model, or opt-in flag is absent.
- `upstream_unavailable`: a real provider is not reachable.
- `probe_timeout`: the smoke driver reached the target, but the CLI/probe did
  not complete within the smoke timeout.
- `product_failure`: the app accepted the scenario but returned the wrong shape,
  crashed, leaked state, or violated the product contract.
- `harness_bug`: the smoke test or driver made an invalid assumption.
- `target_disabled`: skipped because `GR_SMOKE_TARGETS` intentionally selected
  a different target.

`product_failure` and `harness_bug` are failures. `missing_env`,
`upstream_unavailable`, and `probe_timeout` are skips except when the user
explicitly selected a provider in `GR_SMOKE_PROVIDER_MATRIX`;
selected-but-missing providers fail.
