# Astra-style setup with free models

GPT 6.x Astra models plan with a large model, edit with a fast coder, look at
screenshots natively and keep going for hours. You can get close to that with
Claude Code and free models by giving each GravityRoute slot a **role**, ending
every chain with a provider that rarely runs out, and setting Claude Code up
for long unattended runs.

The model IDs below are examples. Free tiers change often: in **Model Config**,
open a slot's dropdown and search for the model to see what each provider
offers today. A model that is gone gets skipped like any failed model.

## 1. Map slots by role

Claude Code uses **Opus 5.6 / Fable 5.2** for planning (Plan Mode) and hard
reasoning, **Sonnet 5.6** for edits and terminal commands, and **Haiku 5.5**
for small background tasks. The GPT slots are extra choices in `/model`.

| Slot | Role | Primary (example) | Fallbacks, in order (example) |
| --- | --- | --- | --- |
| Opus 5.6, Fable 5.2 | Planning, multi-file reasoning | `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b` | `open_router/qwen/qwen3-coder:free`, then Cloudflare |
| Sonnet 5.6 | File edits, bash, tool calls | `open_router/qwen/qwen3-coder:free` | `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b`, then Cloudflare |
| Haiku 5.5 | Quick lookups and summaries | a small, fast free model | Cloudflare |
| GPT 6.3 Astra | Coding and code migrations | `open_router/qwen/qwen3-coder:free` | Nemotron 3 Ultra, a GitHub Copilot model, then Cloudflare |
| GPT 6.2 Astra | General coding | Nemotron 3 Ultra | Qwen3 Coder, then Cloudflare |
| GPT 6 Astra | Everyday work | Qwen3 Coder | Nemotron 3 Ultra, then Cloudflare |
| GPT 6 Luna | Huge repositories (1M context) | `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b` | a Gemini free-tier model, then Cloudflare |
| Vision | Screenshots, rendered frames | `open_router/google/gemma-4-31b-it:free` | `nvidia_nim/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`, then the model you asked for |

Set a slot's model and effort in the routing table, and its own chain under
**Show advanced** (for example *GPT 6.3 Astra Fallback Models*). A slot without
its own chain uses **Fallback Models**.

## 2. End every chain with Cloudflare

Cloudflare Workers AI is a good last resort: it is a separate network from
NVIDIA NIM and OpenRouter, so it is rarely down at the same time.

1. Create an API token with *Workers AI* access at
   [dash.cloudflare.com/profile/api-tokens](https://dash.cloudflare.com/profile/api-tokens),
   and copy your **Account ID** from the Cloudflare dashboard.
2. In GravityRoute, open **Providers → Cloudflare**, add the token and the Account ID,
   and click **Save**.
3. Add a Cloudflare model, for example
   `cloudflare/@cf/meta/llama-3.3-70b-instruct-fp8-fast`, as the **last** entry of
   **Fallback Models** and of each slot's own chain.

Cloudflare models usually have smaller context windows than 1M. When a long
session's prompt is too big for one, Claude Code gets a "prompt too long" error
and compacts, which is the right outcome for a last resort.

**More keys, fewer limits.** A provider can hold several API keys (**Add key**).
Put the same model in a chain twice with *Key 1* and *Key 2* to rotate keys
before moving to another provider.

## 3. Failover settings for long jobs

These are in **Model Config**. The defaults already follow the rules below.

| Setting | Default | Why |
| --- | --- | --- |
| Stalled Model Timeout (`MODEL_STALL_TIMEOUT_SECONDS`) | 20 s, plus 15 s per 100K prompt tokens | Free endpoints on NIM and OpenRouter often hang under load. A model that sends nothing in time hands over to the next one. Lower it to 10 for snappier failover on short prompts. |
| Thinking Time Limit (`MODEL_THINKING_TIMEOUT_SECONDS`) | 90 s | Small free models can answer a quick test fast and then think for minutes on real work. A model still only thinking after this long hands the reply to the next one, which continues from where it got to. 0 turns it off. |
| Failed Model Cooldown (`MODEL_FALLBACK_COOLDOWN_SECONDS`) | 60 s | A model that hit a rate limit (429), overload (503/529), timeout or stall is tried last for a while. |
| Fallback Retry Rounds (`MODEL_FALLBACK_RETRY_ROUNDS`) | 2 | If every model fails with a temporary error, wait 5 s, then 15 s, and run the chain again instead of stopping the job. |
| Claude Code Context Window (`CLAUDE_CONTEXT_WINDOW`) | 1M | Claude Code shows 1M and compacts at 900K, before the model's own limit. |

## 4. Long autonomous runs

Free models lose track of a task after many turns, especially when a request
switches provider halfway through. Two habits keep a run on course.

### Keep progress in a file

Add this to the `CLAUDE.md` in your project:

```markdown
## Long tasks
- Keep PROGRESS.md up to date: the plan, steps done, the current step, and
  failing tests with their error. Update it after every significant edit.
- At the start of every turn, read PROGRESS.md before doing anything else.
- Never repeat a step that PROGRESS.md marks as done or as a dead end.
```

When a later request lands on a different model, that model picks up the task
from `PROGRESS.md` instead of starting over.

### Keep going until the tests pass

A Claude Code **Stop hook** can check your tests each time Claude tries to
finish and send it back to work while they fail. Save this as
`.claude/hooks/keep-going.py` in your project and change `TEST_COMMAND`:

```python
import json
import subprocess
import sys
from pathlib import Path

TEST_COMMAND = ["npm", "test"]  # for example ["pytest", "-q"]
MAX_ROUNDS = 25  # stop eventually, even if the tests never pass

event = json.load(sys.stdin)
counter = Path(".claude/hooks/.keep-going-rounds")
rounds = int(counter.read_text()) if counter.exists() else 0
if rounds >= MAX_ROUNDS:
    counter.unlink(missing_ok=True)
    sys.exit(0)

result = subprocess.run(TEST_COMMAND, capture_output=True, text=True)
if result.returncode == 0:
    counter.unlink(missing_ok=True)
    sys.exit(0)

counter.write_text(str(rounds + 1))
print(
    "Tests still fail. Read PROGRESS.md, fix the failures below, update "
    "PROGRESS.md, then run the tests again.\n"
    + (result.stdout + result.stderr)[-4000:],
    file=sys.stderr,
)
sys.exit(2)  # exit code 2 tells Claude Code to keep working
```

Then register it in `.claude/settings.json` (on Windows use `python` instead of
`python3`):

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [{ "type": "command", "command": "python3 .claude/hooks/keep-going.py" }] }
    ]
  }
}
```

To run a task unattended from a terminal, use headless mode:

```bash
gr-claude -p "Migrate the API client to the new SDK. Follow PROGRESS.md."
```

## 5. Screenshots and rendered output

Set **Vision Model** so screenshots reach a model that can see them. For video
or audio output, have Claude Code extract frames with
[ffmpeg](https://ffmpeg.org/) and read them, for example:

```bash
ffmpeg -i render.mp4 -vf fps=1 frames/frame-%03d.png
```

Each frame Claude Code reads is an image in the newest message, so it goes to
the vision model while the rest of the session stays on your coding models.
Free vision models catch layout bugs and pacing well. They are weaker than
Astra at fast motion, so sample more frames around the parts that matter.
