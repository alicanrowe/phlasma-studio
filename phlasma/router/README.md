# PHLASMA Router

One prompt box for every model alican has: local machines, free tiers, subscription command-line tools and paid APIs.
You pick the model; the host runs the prompt as a task, keeps the conversation, and records what each answer cost
and whether it was any good. Installs on a phone as an app (PWA). Prototype, 29 Nov 2026.

- [PROVIDERS.md](PROVIDERS.md): what each subscription, CLI and API officially allows, and the order to use them in.
- [ARCHITECTURE.md](ARCHITECTURE.md): how it is built, what was rejected, and the first-milestone checklist.

It imports nothing from the rest of `phlasma`; the folder can move to its own repository unchanged.

## Run

```
python -m phlasma.router                     # http://127.0.0.1:8787, prints an 8-character access code
python -m phlasma.router keys set NAME       # store a key from a hidden prompt on the host
pip install anthropic                        # only for the Claude API backends
```

Config, keys and history live in `~/.phlasma/router/` on the host (`--data DIR` to move it). Nothing secret is in the
repository. To reach it from a phone, publish it inside the tailnet from the host (`tailscale serve --bg 8787`), open
the `https://<machine>.<tailnet>.ts.net` address and add it to the home screen.

## Money rules (enforced on the host)

- Every backend has a `billing`: **free** (own hardware, free tier), **plan** (a subscription's own command-line tool;
  draws that plan's limits, no per-call charge) or **metered** (separately billed API).
- Metered backends cannot run until `spend.paid_enabled` is switched on in Settings, and never without a price.
- Before each metered call the worst case (input tokens plus the backend's `max_tokens` output cap, at its price) is
  checked against the daily and monthly limits. Over `confirm_over_usd` the app asks first and shows the figure.
- A fallback never moves into spend nobody approved.
- Every answer stores backend, billing, tokens, cost, time, and what the baseline model would have cost.

Defaults: paid off, $3 a day, $30 a month, ask over $0.10.

## Model choice

Manual by default: a chip row, and the last choice is remembered. `/opus ...` (any backend id) forces one from the
keyboard. **Redo on...** reruns a prompt on another model and marks the first answer as redone. **Good / Bad** rates
an answer. The Usage sheet shows, per model, answers, OK, redone, bad, spend and **cost per OK answer**.

The same sheet is the usage and spend dashboard: today and this month against the limits, this month's Claude API
spend against the credit your plan includes (enter the amount from the Claude Console under Settings, Spending),
and answers per day and paid spend per day over 7, 30 or 90 days, split into free, paid API and on-plan. Tap a
day for its breakdown. It counts only what went through the router; usage in the Claude apps and Claude Code is
not visible to it.

Auto-routing exists (`policy.py`: weighted rules score a prompt into easy / medium / hard, each tier an ordered list
of backends) but is **off**. While it is off every answer still records what Auto would have picked, so its picks can
be compared with real outcomes before anyone trusts it. It should be turned on only when cost per OK answer says it
would have done better than the manual choices.

## Tasks

A prompt becomes a job in its own thread on the host. The client only watches. If the phone locks or the laptop
closes, the job finishes, its text is saved as it arrives (every 2 s and at the end), and the app re-attaches when it
comes back. After a host restart, an unfinished answer keeps its partial text and is marked interrupted.

## Checked and not checked (29 Nov 2026)

Checked: 19 tests (paid Claude always asks while the plan sign-in is ready, usage dashboard, manual default, paid gate, limits, approval, fallback without unapproved spend, redo, rating,
cost per OK, disconnect and re-attach, restart, auth, keys never returned); a live answer from the Gemini API free
tier; the phone layout at iPhone 14 size in headless Chromium including a reload in the middle of an answer; the
Claude API path up to Anthropic rejecting a bad key.

Not checked: a real Claude or OpenAI answer, the three command-line backends (Claude Code, Codex, Gemini CLI), the
tower and Spark endpoints, `tailscale serve`, and a real iPhone or Mac browser.
