<div align="center">

<h1>
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="assets/gravityroute-wordmark-light.svg">
    <img src="assets/gravityroute-wordmark-dark.svg" alt="GravityRoute" width="610">
  </picture>
</h1>

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-2e7d32.svg?style=for-the-badge)](https://github.com/junaidrajpoot/gravityroute/blob/main/LICENSE)
[![Python 3.14](https://img.shields.io/badge/python-3.14-3776ab.svg?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Package Manager: uv](assets/package-manager-uv.svg)](https://github.com/astral-sh/uv)
[![Testing: Pytest](https://img.shields.io/badge/Testing-Pytest-ad1457.svg?style=for-the-badge)](https://github.com/pytest-dev/pytest)
[![Type Checker: Pyrefly](https://img.shields.io/badge/Type%20Checker-pyrefly-fdd835.svg?style=for-the-badge)](https://github.com/pyrefly-org/pyrefly)
[![Formatter: Ruff](https://img.shields.io/badge/Formatter-ruff-bf4b00.svg?style=for-the-badge)](https://github.com/astral-sh/ruff)
[![Logging: Loguru](https://img.shields.io/badge/logging-loguru-00695c.svg?style=for-the-badge)](https://github.com/Delgan/loguru)

[Quick Start](#quick-start) · [Providers](#choose-a-provider) · [Integrations](#integrations) · [API](#use-the-api-directly) · [Manage](#manage-your-installation)

</div>

<p align="center">
  <em>Independent open-source project. Not affiliated with or endorsed by Anthropic. Claude and Claude Code are trademarks of Anthropic.</em>
</p>

<!-- rebrand:attribution:start -->
> **GravityRoute** is an independently maintained fork of [free-claude-code](https://github.com/Alishahryar1/free-claude-code) by Ali Khokhar and contributors, licensed under the GNU AGPL v3. It focuses on Claude Code: per-model fallback chains for long jobs, a 1M context window, GPT model slots and a redesigned Admin UI. See [LICENSE](LICENSE); the source of every release is available in this repository.
<!-- rebrand:attribution:end -->

**GravityRoute** lets you use **Claude Code free** of API charges with free-tier
models from OpenRouter, NVIDIA NIM, Gemini and 60+ other providers. Run it from
the terminal, the Claude Desktop app, VS Code or JetBrains. Claude Code's
**Fable 5.2**, **Opus 5.6**, **Sonnet 5.6** and **Haiku 5.5** model choices,
plus the **GPT 6 Astra**, **GPT 6.2 Astra**, **GPT 6.3 Astra** and **GPT 6 Luna** slots, each map
to any model you pick, with automatic fallback for long jobs and a 1M context
window. It is a Claude Code-focused fork of **Free Claude Code**.

You don't need an Anthropic subscription or API key. Requests go to the provider models you configure,
not to Anthropic's models, and each provider's own free-tier limits apply.

## Features

- Run [Claude Code](https://code.claude.com/docs/en/overview) on models from any supported provider.
  - Route Claude Code's [Fable 5.2](https://www.anthropic.com/claude/fable), [Opus 5.6](https://www.anthropic.com/claude/opus), [Sonnet 5.6](https://www.anthropic.com/claude/sonnet), and [Haiku 5.5](https://www.anthropic.com/claude/haiku) choices to the models you choose, or send everything to one model.
  - Add **GPT 6 Astra**, **GPT 6.2 Astra**, **GPT 6.3 Astra** and **GPT 6 Luna** to Claude Code's `/model` picker and map each to any provider model, such as a free OpenRouter, NVIDIA NIM or Gemini model.
  - Native streaming, tool use, and interleaved thinking are preserved.
  - Pick GravityRoute models from Claude Code's native `/model` picker.
- Use Claude Code wherever you work:
  - The terminal, with `gr-claude`.
  - The [Claude Desktop](https://claude.ai/download) app.
  - The Claude Code extensions for [VS Code](https://marketplace.visualstudio.com/items?itemName=anthropic.claude-code) and [JetBrains](https://www.jetbrains.com/) (Claude Agent over ACP).
- 61 supported providers, including free, paid, subscription, and local providers.
  - 1.3B+ free tokens per month.
  - GravityRoute follows provider TOS and removes integrations if they stop being allowed.
- Up to 90% lower token usage using [RTK](https://github.com/rtk-ai/rtk) and [Headroom](https://github.com/headroomlabs-ai/headroom).
- State-of-the-art reliability features so you can keep coding through provider outages:
  - Automatic retries.
  - Configurable rate limits.
  - Configurable concurrency control.
  - Automatic model/provider fallback.
  - Automatic multi-API key fallback.
- Other tools and SDKs can also call GravityRoute through [Anthropic Messages](https://platform.claude.com/docs/en/api/messages) (`/v1/messages`), [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) (`/v1/chat/completions`), [OpenAI Responses](https://platform.openai.com/docs/api-reference/responses/create) (`/v1/responses`), or [Gemini](https://ai.google.dev/api/generate-content) (`generateContent`). See [Use The API Directly](#use-the-api-directly).
- Runs on Windows, macOS, and Linux, with a tray / menu-bar app on Windows and macOS.

Free-tier availability and limits are controlled by each provider and may change.

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/admin-page-dark.png">
    <img src="assets/admin-page.png" alt="GravityRoute Admin UI" width="760">
  </picture>
  <p><em>The GravityRoute Admin UI. It follows your system's light or dark mode.</em></p>
</div>

## What GravityRoute Adds

### GPT model slots

Besides Fable, Opus, Sonnet and Haiku, Claude Code can pick four more names in
`/model`: **GPT 6 Astra** (`gpt-6-astra`), **GPT 6.2 Astra** (`gpt-6.2-astra`),
**GPT 6.3 Astra** (`gpt-6.3-astra`) and **GPT 6 Luna** (`gpt-6-luna`). Map each one to any model you have
configured, such as a free OpenRouter, NVIDIA NIM or Gemini model, in
**Model Config**. A slot shows up in `/model` (in the CLI and in Claude Desktop)
once it is mapped. Each slot has its own effort setting.

| Setting | What it does |
| --- | --- |
| `MODEL_GPT_6_ASTRA`, `MODEL_GPT_6_2_ASTRA`, `MODEL_GPT_6_3_ASTRA`, `MODEL_GPT_6_LUNA` | The provider model each slot uses. Unset slots use `MODEL`. |
| `REASONING_GPT_6_ASTRA`, ... | Effort for that slot. |

### Fallback chains that keep long jobs running

- **Per-model chains.** Every slot (Fable, Opus, Sonnet, Haiku and the GPT slots)
  can have its own ordered fallback list (`MODEL_FALLBACKS_<SLOT>`, under
  *Show advanced* in Model Config). A slot without one uses `MODEL_FALLBACKS`.
- **Failed models step aside.** A model that just hit a rate limit, overload,
  timeout or outage is tried last for `MODEL_FALLBACK_COOLDOWN_SECONDS`
  (default 60). Later requests in the same job go straight to a working
  fallback, without waiting through the broken model's retries each time.
- **Stalled models hand over.** Free endpoints often hang before answering. If a
  model sends nothing for `MODEL_STALL_TIMEOUT_SECONDS` (default 20, plus 15 per
  100K prompt tokens so huge prompts get time to load), the next model takes
  over and the stalled one cools down. The last model in a chain is never cut
  off.
- **No endless "Thinking".** A model still only thinking
  `MODEL_THINKING_TIMEOUT_SECONDS` after it started (default 90, no answer or
  tool call yet) hands the reply to the next model, which continues from the
  thinking already shown instead of starting over. A model that has started its
  answer is never interrupted.
- **Whole-chain retries.** If every model fails with a temporary error before
  any output reaches Claude Code, GravityRoute waits 5s, then 15s, then 30s, and
  runs the chain again, up to `MODEL_FALLBACK_RETRY_ROUNDS` times (default 2).
  Errors a retry cannot fix, such as a bad request or a long provider cooldown,
  reach Claude Code at once.

### One-click setup: Auto-set best models

Add your provider keys, open **Model Config** and click **Auto-set best models**.
GravityRoute looks only at the providers you added and the models they offer you
(respecting each provider's *Models to show* choice), sends every candidate one
tiny test request, and proposes a model, effort and fallback chain for every
slot: planning models for Opus, Fable and GPT 6.3 Astra, coding models for
Sonnet and the other Astra slots, fast models for Haiku, 1M-context models for
GPT 6 Luna and image models for Vision. Chains alternate providers so one outage
cannot stop a job, and providers with small context windows, such as
Cloudflare, come last. Models that fail the test are skipped and listed;
models that were slow or busy move further back. You see the full plan with a
status for each model before anything is saved, and **Apply these settings**
saves it in one click. Run it again whenever free tiers change.

### Free models only, by default

OpenRouter lists hundreds of models, and most are paid. In each provider's
**Configure** dialog, **Models to show** picks **Free models only**, **Paid
models only** or **All models** for the Model Config dropdowns and for Claude
Code's `/model` list. OpenRouter and CLOD start on *Free models only*; Kilo, ZenMux,
TokenRouter, NaraRoute, OrcaRouter and xKiro start on *All models*. Models you
have already mapped always stay available. A model counts as free when the
provider reports a zero price or names it `:free` / `-free`. CLOD
reports neither, so *Free models only* shows just the models known to work there
without credit.

### Per-model fallback chains

Every row in Model Config's routing table (Default, Fable, Opus, Sonnet, Haiku,
the GPT slots and Vision) has its own **fallback models** list right under it.
A row with an empty list uses the Default row's chain.

### Vision model for screenshots and rendered frames

Set **Vision Model** (`MODEL_VISION`) to a model that accepts images. When the
newest message carries an image, such as a screenshot Claude Code just read,
that request goes to the vision model, then to its own fallbacks
(`MODEL_FALLBACKS_VISION`), then to the model you asked for. Everything else
stays on your normal models. Without it, text-only models get a note that an
image was left out.

### 1M context window

Claude Code cannot see a gateway model's real context size. It compacts at a
400K auto window on 1M models and can assume less for unknown model IDs.
GravityRoute sets the window from `CLAUDE_CONTEXT_WINDOW` (default **1M**; 400K and
200K are also offered) for `gr-claude`, the VS Code and JetBrains extensions and
the Claude Desktop app, and makes Claude Code compact at 90% of it (900K on 1M)
so it never runs into the model's own limit. For Desktop, it writes `autoCompactWindow` to
`~/.claude/settings.json` without overriding a value you set yourself. Pick a
smaller window only if your models reject long prompts. Run `/context` in
Claude Code to check.

<div align="center">
  <img src="assets/admin-model-routing.png" alt="GPT model slots in Model Config" width="760">
</div>

**Recipe:** [Astra-style setup with free models](docs/astra-setup.md) maps every
slot by role (planning, coding, vision), ends each chain with Cloudflare, and sets
up long autonomous runs.

**Try it:** [turn an idea into a playable game](examples/html-game/README.md),
[make an animated video with a voice](examples/animated-video/README.md),
turn [your own script and images into a narrated video](examples/narrated-video/README.md),
or [make a short video from one idea](examples/video-maker/README.md). All of them work
with a free model.

**Claude Desktop still shows 200K?** Connect it from Admin, then start a *new*
session; older sessions keep their old window. The label is what Claude plans
for, so a model with a smaller real limit can still refuse a very long job.

On some Macs, Claude Code also takes 20 seconds or more to start because it
reads every certificate in the system keychain, and Desktop gives up on the
window meanwhile. Using Claude Code's built-in certificates fixes that until you
next log in (skip this if your network needs a company certificate):

```bash
launchctl setenv CLAUDE_CODE_CERT_STORE bundled
```

Then fully quit and reopen Claude Desktop.

## Quick Start

<a id="install"></a>

### 1. Install

macOS/Linux:

```bash
curl -fsSL "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/scripts/install.sh" | sh
```

Windows: press the **Windows key**, type **PowerShell**, press **Enter**, and paste this.
It does not work in Command Prompt (CMD).

```powershell
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/scripts/install.ps1")))
```

The installer sets up GravityRoute and Claude Code. When prompted, you can optionally enable [RTK](https://github.com/rtk-ai/rtk) + [Headroom](https://github.com/headroomlabs-ai/headroom) token optimization for Claude Code.

### 2. Start GravityRoute

#### Windows

1. Press the **Windows key**, type **GravityRoute**, and press **Enter**. You can
   also double-click the **GravityRoute** shortcut on your desktop.
2. The Admin page opens in your browser. GravityRoute itself has no window.
3. Its icon sits next to the clock on the taskbar. If you don't see it, click the
   small **^** arrow there. Click the icon to open Admin, restart, or quit.

#### macOS

1. Press **Cmd+Space**, type **GravityRoute**, and press **Return**. It is also in
   your **Applications** folder, with a shortcut on your desktop.
2. The Admin page opens in your browser. GravityRoute has no window and no Dock icon.
3. Its icon sits in the **menu bar** at the top right of the screen. Click it to
   open Admin, restart, or quit.

If you can't write to the main Applications folder, for example on a managed work
Mac, the app goes to the **Applications** folder inside your home folder instead.

#### Linux

Run:

```bash
gr-server
```

GravityRoute listens on `http://127.0.0.1:8463`, a port chosen so it can run next to
upstream free-claude-code (8082) and other local gateways. Installs from before
v1.2 keep 8082. To change it, set **Port** under **Runtime** in Admin.

If the Admin page doesn't open by itself, go to
[http://127.0.0.1:8463/admin](http://127.0.0.1:8463/admin). When using
`gr-server`, keep its terminal open.

<a id="nvidia-nim-provider"></a>

### 3. Configure NVIDIA NIM

1. Create an API key at [build.nvidia.com/settings/api-keys](https://build.nvidia.com/settings/api-keys).
2. Open the Admin page.
3. Open NVIDIA NIM in **Providers**, click **Add key**, paste the key, and click **Save**.
4. Click **Auto-set best models**. It tests the models your keys can use and suggests ones that answer right now.
5. Check the suggestion and click **Apply**.

To protect the local proxy with a bearer token, enable **Proxy Authentication**
in Admin.

**The key box is locked, or says "set on this computer"?** Your computer already
has that key saved as an environment variable, often from another tool. GravityRoute
uses it, so you can go straight to Auto-set. To use a different key, remove the
old one first. For OpenRouter it is called `OPENROUTER_API_KEY`:

- **Windows:** open Start, search for **environment variables**, choose **Edit
  environment variables for your account**, and delete it. If it isn't there,
  look under **System variables**.
- **macOS and Linux:** remove its line from your shell file, usually `.zshrc` or
  `.bashrc` in your home folder.

Then quit GravityRoute, restart your computer, and open GravityRoute again.

### 4. Run Claude Code

```bash
gr-claude
```

`gr-claude` starts GravityRoute if needed and launches Claude Code pointed at it. It also opens the Admin page. If your Claude Code settings files point at another gateway (for example Claude Code Router), `gr-claude` overrides those keys for its own session only; the files are not changed. To use
the Claude Desktop app or the VS Code / JetBrains extensions instead, see
[Integrations](#integrations). Other tools and SDKs can call GravityRoute directly. See [Use The API Directly](#use-the-api-directly).

<a id="model-picker"></a>

Run `/model` in Claude Code to pick any GravityRoute model or slot.

## Choose A Provider

1. Open a provider link below for its key, models, or setup instructions.
2. In the Admin UI, configure the listed setting. For OpenAI / ChatGPT
   subscription access, use **Providers → OAuth providers** instead.
3. Search the `MODEL` dropdown and select a model. If the provider cannot list
   models, enter `<provider-id>/<exact-provider-model-id>` manually.
4. Click **Apply**.

Optional: add an ordered **Fallback Models** list under **Model Config**. It
applies to every Claude Code surface and API client. A failed request may reach and consume usage
from more than one provider before succeeding.

Provider modals support numbered API keys. Use **Add key**, remove rows, or drag their handles to reorder them. GravityRoute uses key 1.

For another API endpoint, open **Providers → Custom providers → Add provider**. Enter its API base URL, optional keys, and API format. Leave **Model IDs** empty to discover models automatically, or enter one upstream model ID per line. Save, then select a model in **Model Config**.

<details>
<summary><strong>Provider catalog</strong></summary>

| Provider | Admin UI setting | Example `MODEL` |
| --- | --- | --- |
| [NVIDIA NIM](https://build.nvidia.com/settings/api-keys) | `NVIDIA_NIM_API_KEY` | `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b` |
| [OpenRouter](https://openrouter.ai/keys) | `OPENROUTER_API_KEY` | `open_router/openrouter/free` |
| [Groq](https://console.groq.com/keys) | `GROQ_API_KEY` | `groq/llama-3.3-70b-versatile` |
| [ClinePass](https://docs.cline.bot/getting-started/clinepass) | `CLINE_API_KEY` | `cline_pass/cline-pass/kimi-k3` |
| [OpenAI / ChatGPT](https://learn.chatgpt.com/docs/auth) | Connect ChatGPT in the Admin UI | `openai/<model-id>` |
| [OpenAI API](https://platform.openai.com/api-keys) | `OPENAI_API_KEY` | `openai_api/gpt-5.6-sol` |
| [GitHub Copilot](https://docs.github.com/en/copilot/how-tos/copilot-sdk/auth/authenticate) | Connect GitHub Copilot in the Admin UI | `github_copilot/<model-id>` |
| [xAI (Grok)](https://console.x.ai/team/default/api-keys) | `XAI_API_KEY` | `xai/grok-4.5` |
| [Alibaba Cloud](https://www.alibabacloud.com/help/en/model-studio/get-api-key) | `ALIBABA_CLOUD_API_KEY` | `alibaba_cloud/<model-id>` |
| [QwenCloud Token Plan](https://home.qwencloud.com/api-keys) | `QWENCLOUD_API_KEY` | `qwencloud/qwen3.7-plus` |
| [QwenCloud Coding Plan](https://home.qwencloud.com/api-keys) | `QWENCLOUD_CODING_API_KEY` | `qwencloud_coding/qwen3.7-plus` |
| [Together AI](https://api.together.ai/settings/api-keys) | `TOGETHER_API_KEY` | `together/zai-org/GLM-5.2` |
| [DeepInfra](https://deepinfra.com/dash/api_keys) | `DEEPINFRA_API_KEY` | `deepinfra/deepseek-ai/DeepSeek-V4-Flash` |
| [SiliconFlow](https://cloud.siliconflow.com/account/ak) | `SILICONFLOW_API_KEY` | `siliconflow/Qwen/Qwen3-32B` |
| [Nebius Token Factory](https://tokenfactory.nebius.com/project/api-keys) | `NEBIUS_API_KEY` | `nebius/Qwen/Qwen3-30B-A3B` |
| [Chutes](https://chutes.ai/docs/getting-started/authentication) | `CHUTES_API_KEY` | `chutes/Qwen/Qwen3-32B-TEE` |
| [Featherless AI](https://featherless.ai/account/api-keys) | `FEATHERLESS_API_KEY` | `featherless/Qwen/Qwen3-32B` |
| [Agnes AI](https://agnes-ai.com/) | `AGNES_API_KEY` | `agnes/agnes-2.0-flash` |
| [ZenMux](https://zenmux.ai/platform/pay-as-you-go) | `ZENMUX_API_KEY` | `zenmux/deepseek/deepseek-v4-flash-free` |
| [W&B Inference](https://wandb.ai/settings) | `WANDB_API_KEY` | `wandb/openai/gpt-oss-20b` |
| [Anthropic](https://platform.claude.com/settings/keys) | `ANTHROPIC_API_KEY` | `anthropic/<model-id>` |
| [Azure OpenAI](https://learn.microsoft.com/azure/foundry/openai/how-to/chatgpt) | `AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_BASE_URL` | `azure_openai/<deployment-name>` |
| [Google AI Studio (Gemini)](https://aistudio.google.com/apikey) | `GEMINI_API_KEY` | `gemini/models/gemini-3.1-flash-lite` |
| [Google Vertex AI](https://cloud.google.com/vertex-ai/generative-ai/docs/start/openai) | `VERTEX_PROJECT_ID` + ADC | `vertex/google/gemini-3.5-flash` |
| [DeepSeek](https://platform.deepseek.com/api_keys) | `DEEPSEEK_API_KEY` | `deepseek/deepseek-chat` |
| [Mistral La Plateforme](https://console.mistral.ai/) | `MISTRAL_API_KEY` | `mistral/devstral-small-latest` |
| [Mistral Codestral](https://console.mistral.ai/) | `CODESTRAL_API_KEY` | `mistral_codestral/codestral-latest` |
| [OpenCode Zen](https://opencode.ai/auth) | `OPENCODE_API_KEY` | `opencode_zen/gpt-5.3-codex` |
| [OpenCode Go](https://opencode.ai/auth) | `OPENCODE_API_KEY` | `opencode_go/minimax-m2.7` |
| [Vercel AI Gateway](https://vercel.com/docs/ai-gateway/models-and-providers) | `AI_GATEWAY_API_KEY` | `vercel/openai/gpt-5.5` |
| [Amazon Bedrock](https://console.aws.amazon.com/bedrock/) | `AWS_BEARER_TOKEN_BEDROCK` | `bedrock/openai.gpt-oss-120b` |
| [Hugging Face Inference Providers](https://huggingface.co/settings/tokens) | `HUGGINGFACE_API_KEY` | `huggingface/Qwen/Qwen3-Coder-480B-A35B-Instruct:fastest` |
| [Cohere](https://dashboard.cohere.com/api-keys) | `COHERE_API_KEY` | `cohere/command-a-plus-05-2026` |
| [Wafer](https://wafer.ai/) | `WAFER_API_KEY` | `wafer/DeepSeek-V4-Pro` |
| [Kimi API](https://platform.moonshot.ai/console/api-keys) | `KIMI_API_KEY` | `kimi/kimi-k2.5` |
| [Kimi Code](https://www.kimi.com/code/console) | `KIMI_CODE_API_KEY` | `kimi_code/k3` |
| [MiniMax](https://platform.minimax.io/user-center/basic-information/interface-key) | `MINIMAX_API_KEY` | `minimax/MiniMax-M3` |
| [Cerebras Inference](https://cloud.cerebras.ai/) | `CEREBRAS_API_KEY` | `cerebras/gpt-oss-120b` |
| [SambaNova](https://cloud.sambanova.ai/apis) | `SAMBANOVA_API_KEY` | `sambanova/Meta-Llama-3.3-70B-Instruct` |
| [Kilo.ai](https://kilo.ai) | `KILO_API_KEY` | `kilo/kilo-auto/free` |
| [Fireworks AI](https://fireworks.ai/account/api-keys) | `FIREWORKS_API_KEY` | `fireworks/accounts/fireworks/models/llama-v3p3-70b-instruct` |
| [Novita AI](https://novita.ai/settings/key-management) | `NOVITA_API_KEY` | `novita/deepseek/deepseek-v4-flash-0731` |
| [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/) | `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` | `cloudflare/@cf/moonshotai/kimi-k2.6` |
| [Z.ai Coding Plan](https://z.ai/manage-apikey/apikey-list) | `ZAI_API_KEY` | `zai/glm-5.2` |
| [Z.ai API (pay as you go)](https://z.ai/manage-apikey/apikey-list) | `ZAI_API_KEY` | `zai_api/glm-4.7-flash` |
| [TokenRouter](https://www.tokenrouter.com/) | `TOKENROUTER_API_KEY` | `tokenrouter/moonshotai/kimi-k3-free` |
| [CLOD](https://clod.io/) | `CLOD_API_KEY` | `clod/clod/qwen3p5-9b` |
| [NaraRoute](https://router.bynara.id/) | `NARAROUTE_API_KEY` | `nararoute/kimi-k3-free` |
| [Poolside AI](https://platform.poolside.ai/) | `POOLSIDE_API_KEY` | `poolside/poolside/laguna-s-2.1` |
| [LLM7.io](https://dash.llm7.io/) | `LLM7_API_KEY` | `llm7/default` |
| [Scaleway](https://console.scaleway.com/iam/api-keys) | `SCW_SECRET_KEY` | `scaleway/deepseek/deepseek-v4-flash` |
| [Lightning AI](https://lightning.ai/) | `LIGHTNING_API_KEY` | `lightning/lightning-ai/Qwen3.8-27B` |
| [Experiential Labs](https://platform.experientiallabs.ai/) | `EXPLABS_API_KEY` | `experiential/union-alpha` |
| [Cheaper Inference](https://cheaperinference.com/signup) | `CHEAPER_INFERENCE_API_KEY` | `cheaperinference/gpt-5.4-mini` |
| [OrcaRouter](https://www.orcarouter.ai/) | `ORCAROUTER_API_KEY` | `orcarouter/deepseek/deepseek-v4-flash-free` |
| [Atlas Cloud](https://console.atlascloud.ai/api-keys) | `ATLASCLOUD_API_KEY` | `atlascloud/deepseek-ai/deepseek-v4-flash` |
| [xKiro](https://xkiro.com/) | `XKIRO_API_KEY` | `xkiro/qwen/qwen3.7-flash:free` |
| [Opper](https://platform.opper.ai/) | `OPPER_API_KEY` | `opper/claude-sonnet-4-6` |
| [Ollama Cloud](https://ollama.com/settings/keys) | `OLLAMA_API_KEY` | `ollama_cloud/qwen3-coder:480b` |
| [OVHcloud AI Endpoints](https://www.ovhcloud.com/en/public-cloud/ai-endpoints/) | `OVHCLOUD_API_KEY` | `ovhcloud/gpt-oss-120b` |
| [LM Studio](https://lmstudio.ai/) | `LM_STUDIO_BASE_URL` | `lmstudio/<model-id>` |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | `LLAMACPP_BASE_URL` | `llamacpp/<model-id>` |
| [Ollama](https://ollama.com/) | `OLLAMA_BASE_URL` | `ollama/<model-tag>` |

</details>

<details>
<summary><strong>Provider-specific setup</strong></summary>

- OpenAI / ChatGPT uses your ChatGPT subscription rather than an API key. Connect from
  **Providers → OAuth providers → OpenAI / ChatGPT → Connect** in the Admin UI
  and finish signing in through your browser. Restart an already-running Claude Code session after connecting.
- Anthropic uses a separately billed API key. Add it under
  **Providers → Cloud providers → Anthropic → Configure**, then choose a discovered
  model. Multi-workspace keys also require `ANTHROPIC_WORKSPACE_ID`.
- OpenAI API uses a separate Platform API key. Enter it under
  **Providers → Cloud providers → OpenAI API → Configure**. The model list may
  include IDs that cannot handle coding requests. Choose a text-generation model.
- GitHub Copilot uses your signed-in GitHub account and subscription. Install
  [Copilot CLI 1.0.83](https://github.com/github/copilot-cli/releases/tag/v1.0.83)
  on PATH, then choose **Providers → OAuth providers → GitHub Copilot → Connect**.
  Finish signing in, then select a `github_copilot/<model-id>` from the model picker.
  Available models and quotas depend on your subscription and organization policies.
  Restart an already-running Claude Code session after connecting.
- Azure OpenAI uses the deployment names from your resource. Set
  `AZURE_OPENAI_BASE_URL` to its complete v1 endpoint, such as
  `https://YOUR-RESOURCE-NAME.openai.azure.com/openai/v1/`, and select a
  deployment that supports Chat Completions. Enter the deployment name as a
  custom model slug if it does not appear in the model dropdown.
- Mistral Codestral uses a separate key from Mistral La Plateforme.
- Kimi Code subscription keys use `kimi_code/`. Kimi API credit keys use
  `kimi/`. Kimi Code plans are for personal interactive coding-agent use under
  [Kimi's community guidelines](https://www.kimi.com/code/docs/en/kimi-code/community-guidelines.html).
- Alibaba Cloud uses a Model Studio pay-as-you-go key and defaults to Singapore.
  For another region or workspace, set `ALIBABA_CLOUD_BASE_URL` to its
  [OpenAI-compatible endpoint](https://www.alibabacloud.com/help/en/model-studio/base-url)
  ending in `/compatible-mode/v1`. The key and endpoint must use the same region.
- QwenCloud Coding Plan keys use `qwencloud_coding/`. QwenCloud Token Plan keys
  use `qwencloud/`. The keys and endpoints are not interchangeable. Coding Plan
  is for local, personal, interactive coding-agent use under the
  [Coding Plan terms](https://www.alibabacloud.com/help/en/model-studio/coding-plan).
- OpenCode Zen and OpenCode Go share `OPENCODE_API_KEY` but use the explicit
  `opencode_zen/` and `opencode_go/` model prefixes.
- For Amazon Bedrock, set `BEDROCK_BASE_URL` to the URL for the same region as
  the API key and select one of the listed models.
- Vertex AI uses Google Application Default Credentials instead of an API key.
  Locally, run `gcloud auth application-default login` once. Service-account
  files and attached service accounts also work. Set `VERTEX_PROJECT_ID`, and
  optionally change `VERTEX_LOCATION` from its `global` default.
- Cloudflare requires both its API token and account ID.
- For Ollama Cloud, use the exact model IDs shown in the model picker. Local
  Ollama uses the separate `ollama/` prefix.
- Prefer tool-capable models for coding agents. Local models also need enough context for the agent's system prompt and tool definitions.

</details>

<details>
<summary><strong>Local provider setup</strong></summary>

GravityRoute automatically discovers models from running local servers at startup. If you start a server later, click **Refresh models** in Admin to add its models to the picker.

### LM Studio

Start LM Studio's local server, load a tool-capable model, and use the model identifier shown by LM Studio with the `lmstudio/` prefix. The default URL is `http://localhost:1234/v1`.

### llama.cpp

Start `llama-server` with its OpenAI-compatible Chat Completions API and enough context for the model. Use the local model ID with the `llamacpp/` prefix. `LLAMACPP_BASE_URL` defaults to `http://localhost:8080/v1`.

### Ollama

```bash
ollama pull llama3.1
ollama serve
```

Use the tag shown by `ollama list` with the `ollama/` prefix. `OLLAMA_BASE_URL` defaults to `http://localhost:11434`.

Provider cards show the checked endpoint and response time, with a useful message when a local server is unavailable. After starting the server or correcting its settings, click **Test** to refresh its models.

</details>

<details>
<summary><strong>Optional model-tier routing</strong></summary>

`MODEL` is the fallback for every request. Select a model for `MODEL_FABLE`, `MODEL_OPUS`, `MODEL_SONNET`, or `MODEL_HAIKU` to override an individual Claude Code tier. Select **None** to use `MODEL`.

In **Admin UI → Model Config**, add **Fallback Models** in the order GravityRoute should try them if the selected model fails. Each fallback has its own reasoning effort: **Inherit**, **Off**, **From client**, **Low**, **Medium**, **High**, **X-High**, or **Max**.

Choose a model, effort, and API key number in the bottom row, then click **+**. **Key 1**, **Key 2**, and so on refer to the current numbered keys in that provider's settings. Edit the selections in place, drag the handle to change the order, or click the red trash button to remove a fallback.

**Inherit** keeps the original request's resolved reasoning setting. **From client** uses the effort or token budget sent by your coding agent, bypassing the global or tier setting. You can select the same model with another key number.

</details>

<details>
<summary><strong>Reasoning control</strong></summary>

Open **Admin UI → Model Config → Model Routing** and choose an effort beside each model. **Default Effort** starts at **From client**. Fable, Opus, Sonnet, and Haiku start at **Inherit**.

| Selection | Behavior |
| --- | --- |
| **From client** | Use the effort sent by your coding agent. If none is sent, keep the provider default. |
| **Off** | Request reasoning to be disabled. |
| **Low**, **Medium**, **High**, **X-High**, or **Max** | Override the client with the selected reasoning level. |
| **Inherit** | Tier overrides use Default Effort. Fallbacks keep the original request's resolved effort. |

</details>

<a id="integrations"></a>
<a id="connect-your-client"></a>

## Integrations

`gr-claude` automatically starts the server.

For the Claude Desktop app and editor extensions, install the client, start GravityRoute,
then open **Admin UI → Integrations** and click **Connect** on its card.

- **Claude Code in VS Code**: Install the [Claude Code extension](https://marketplace.visualstudio.com/items?itemName=anthropic.claude-code).
- **Claude Desktop**: Install [Claude Desktop](https://claude.ai/download). Fully quit it before connecting or disconnecting, then reopen it. Disconnect returns to normal Claude sign-in.
- **Claude Code in JetBrains ACP**: Install Claude Agent in JetBrains AI Assistant and start it once, then click **Connect** in GravityRoute. Reopen the IDE, select **Claude Code (GravityRoute)**, and start a new chat. After JetBrains updates the agent, restart GravityRoute before starting a new chat. Requires a local IDE in its standard installation locations.

Reload VS Code or restart the app/IDE after connecting. In Claude Desktop, select an GravityRoute
model from the model picker. Reload or restart the client when GravityRoute reports updated settings. Use
**Disconnect** on the same card to remove the integration.

To complete Claude Code onboarding separately, open **Admin UI → Integrations →
Claude Code onboarding** and click **Complete onboarding**. Connecting Claude Code
in VS Code also completes onboarding.

Run GravityRoute on the same computer and in the same user environment as the client you
are configuring.

<a id="use-the-api-directly"></a>

## Use The API Directly

Claude Code is the supported client, but any client or SDK for these APIs can
call GravityRoute. Set the base URL to
`http://127.0.0.1:8463/v1` for OpenAI clients and `http://127.0.0.1:8463` for
Anthropic and Gemini clients.
Every GravityRoute model works on every endpoint. If Proxy
Authentication is enabled, use its token as the client's API key, or add
`-H "Authorization: Bearer <token>"` to each `curl` request.
List the available models with `curl "http://127.0.0.1:8463/v1/models?view=messages"`.

[`POST /v1/messages`](https://platform.claude.com/docs/en/api/messages):

```bash
curl http://127.0.0.1:8463/v1/messages \
  -H "Content-Type: application/json" \
  -d '{
    "model": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
    "max_tokens": 1024,
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

[`POST /v1/chat/completions`](https://platform.openai.com/docs/api-reference/chat/create):

```bash
curl http://127.0.0.1:8463/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

[`POST /v1/responses`](https://platform.openai.com/docs/api-reference/responses/create):

```bash
curl http://127.0.0.1:8463/v1/responses \
  -H "Content-Type: application/json" \
  -d '{
    "model": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
    "input": "Hello!"
  }'
```

[`POST /v1/models/{model}:generateContent`](https://ai.google.dev/api/generate-content):

```bash
curl http://127.0.0.1:8463/v1/models/nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b:generateContent \
  -H "Content-Type: application/json" \
  -d '{"contents": [{"role": "user", "parts": [{"text": "Hello!"}]}]}'
```

Responses replies always stream. To stream Messages or Chat Completions replies, add
`"stream": true`. For Gemini, call `:streamGenerateContent?alt=sse` instead of
`:generateContent`.

## Manage Your Installation

Run `gr-server --version` to check the installed version without starting GravityRoute.

### Update

Stop all running GravityRoute commands, then run:

```sh
gr-update
```

`gr-update` installs the latest GravityRoute release unless you already have it.

If `gr-update` is unavailable or fails, try running the [install command](#install) again.

To reinstall GravityRoute or change optional components while already up to date, run the [installer](#install) directly.

### Uninstall

Stop every running GravityRoute command and quit connected desktop/editor apps before uninstalling.

**Removes**

- GravityRoute, including its desktop launcher and commands
- `~/.gravityroute/`

**Keeps**

- uv and Python
- Claude Code, RTK, and Headroom

macOS/Linux:

```bash
curl -fsSL "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/scripts/uninstall.sh" | sh
```

Windows PowerShell:

```powershell
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/scripts/uninstall.ps1")))
```

## Project Links

For a problem after installation, run the command below and paste its output into your bug report.

```bash
gr-doctor
```

- [Report bugs or request features](https://github.com/junaidrajpoot/gravityroute/issues)
- [Contributing guide](CONTRIBUTING.md)

## Maintainers

See [MAINTAINERS.md](MAINTAINERS.md) for the project's maintainers and their areas of responsibility.

## License

GNU Affero General Public License version 3 only (`AGPL-3.0-only`). See [LICENSE](LICENSE) for details.
