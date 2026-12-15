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

Auto by default: one prompt box and Send. The host picks the route for every prompt nobody pinned to a model, and
shows the route and a one-line reason under the answer. Auto chooses only among `auto.allow` (default: calculator,
tower, Spark, the Claude subscription sign-in), in this order of preference:

1. a deterministic tool when the prompt is one it can answer exactly (plain arithmetic today, no model involved);
2. your own machines for routine work and for anything private;
3. a subscription route only for harder work, when the prompt is not private and the allowance has room
   (`auto.plan_caps`: answers per day and per rolling 7 days; and a cooldown after the provider itself reports a limit).

Auto never uses a separately billed route, even if one is listed in `auto.allow` and paid calls are switched on. A
prompt is private when the device's "keep on my own machines" box is ticked, when `auto.local_only` is on, or when
its wording matches `auto.private_patterns`; a private prompt never leaves the local routes. If the chosen route
fails, the job may move only to another route that passed the same checks; otherwise it stops with a message that
says what to fix and that nothing was charged.

A model can still be picked by hand under **Advanced** next to the prompt box; that choice is remembered on that
device until Auto is tapped again, and `/opus ...` (any backend id) forces one from the keyboard. Local-only also
blocks a hand-picked cloud model. **Redo on...** reruns a prompt on another model and marks the first answer as
redone. **Good / Bad** rates an answer. The Usage sheet shows, per model, answers, OK, redone, bad, spend and
**cost per OK answer**.

The same sheet is the usage and spend dashboard: today and this month against the limits, this month's Claude API
spend against the credit your plan includes (enter the amount from the Claude Console under Settings, Spending),
and answers per day and paid spend per day over 7, 30 or 90 days, split into free, paid API and on-plan. Tap a
day for its breakdown. It counts only what went through the router; usage in the Claude apps and Claude Code is
not visible to it.

The task reading behind Auto is `policy.py`: weighted rules score a prompt into easy / medium / hard. Every answer
picked by hand still records what Auto would have picked, so its choices can be judged on cost per OK answer.

## Notes (the second brain)

`brain.py` gives local models read-only search over folders of your own notes on the host. Switch it on from the
host, never from the app: `python -m phlasma.router notes set FOLDER [FOLDER ...]` (then `notes status`, `notes off`,
`notes embed URL MODEL`). The index is `brain.db` in the data folder; changed notes are picked up every ten minutes
and on **Read the notes again** in Settings. Ranking is BM25 over words with no dependency; with a local
OpenAI-compatible embeddings server set, the two rankings are fused. An embeddings address that is not this machine
or a private network is refused.

For each prompt the best passages (up to 4, 6,000 characters) go into the system text of a **local** route only. A
subscription or cloud route never receives notes, whether Auto or a person picked it. The answer lists the notes it
was given under **Notes used**. When the notes do not cover the prompt (fewer than two shared words), none are sent.

Always left out: `.git`, `.obsidian`, `.secrets`, `.notes`, login notes, key and environment files, LLC, fax, payment,
bank and tax paperwork (by path), links that lead outside the folder, files over 1 MB, and any passage that looks
like a card number, an API key, a password or a PIN. Moving to another host is copying the folders and running
`notes set` there; the index rebuilds in under a second for a few hundred notes.

## Tasks

A prompt becomes a job in its own thread on the host. The client only watches. If the phone locks or the laptop
closes, the job finishes, its text is saved as it arrives (every 2 s and at the end), and the app re-attaches when it
comes back. After a host restart, an unfinished answer keeps its partial text and is marked interrupted.

## Checked and not checked (29 Nov 2026)

Checked: 26 tests (notes index leaves secrets out, local models get notes and show sources while other routes never do, local embeddings; Auto with no model named: local for routine, subscription for harder, private stays local, calculator; hand-picked override; local model down; subscription allowance used up, by the router's cap and by the provider; no paid fallback; ledger; paid Claude always asks while the plan sign-in is ready, usage dashboard, paid gate, limits, approval, fallback without unapproved spend, redo, rating,
cost per OK, disconnect and re-attach, restart, auth, keys never returned); a live answer from the Gemini API free
tier; the phone layout at iPhone 14 size in headless Chromium including a reload in the middle of an answer; the
Claude API path up to Anthropic rejecting a bad key.

Not checked: a real Claude or OpenAI answer, the three command-line backends (Claude Code, Codex, Gemini CLI), the
tower and Spark endpoints, `tailscale serve`, and a real iPhone or Mac browser.

## Auto-saved memory
Every finished answer is saved to `memory.db` in the data folder (secrets removed; private prompts never saved) and the best matches are added to later prompts that go to a local model. Cloud routes never receive it. Review and delete: `GET /api/memory[?q=]`, `DELETE /api/memory?id=`. Host settings: `python -m phlasma.router memory embed URL MODEL | on | off | list`. Without an embeddings server it uses a built-in word matcher.
