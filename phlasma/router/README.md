# PHLASMA Router

One prompt box for every model. **Auto** sends each prompt to the cheapest model that can handle it: the free local
models first (tower, DGX Spark), then the cheap cloud ones, and a frontier model only when the prompt needs it. A chip
row forces a model for one prompt. Every answer shows which model handled it, why, the tokens, the cost and the estimated
saving. It installs on a phone as an app (PWA).

Status: prototype, 29 Nov 2026. See "Checked and not checked" at the end.

## Run

```
pip install anthropic            # only needed for the Claude backends
python -m phlasma.router         # or: phlasma router
```

It prints an address (`http://127.0.0.1:8787`) and an 8-character access code. Open the address, enter the code once.
Config, keys and history live in `~/.phlasma/router/` (`--data DIR` to move it). Nothing secret is in this repo.

### On a phone

The router listens on its own machine only. To reach it from a phone, publish it inside your Tailscale network from the
machine that runs it:

```
tailscale serve --bg 8787
```

Then open `https://<machine>.<tailnet>.ts.net` on the phone and use Share > Add to Home Screen. HTTPS is what makes it
installable. It is reachable only by devices signed in to the tailnet, and still asks for the access code.

## Keys and machines

Settings > Keys takes a pasted key per provider and stores it in `~/.phlasma/router/keys.json` (mode 600) on the host.
The API never returns a key. Environment variables with the same names win over pasted keys.

| Backend | Needs |
|---|---|
| Claude Haiku / Sonnet / Opus 5.5 | `ANTHROPIC_API_KEY` |
| Gemini | `GEMINI_API_KEY` |
| OpenAI | `OPENAI_API_KEY`, and a model name (Settings > Your machines > OpenAI > Find) |
| Tower 4090, DGX Spark | address of an OpenAI-compatible server (Ollama: `http://<host>:11434/v1`) and a model name |
| Codex CLI | the `codex` command installed and signed in on the host; off until `"enabled": true` |

Any other OpenAI-compatible service is one more entry under `backends` in Settings > All settings.

## How routing works

No model call is spent on routing. `policy.py` scores the prompt with plain rules (regular expressions with weights,
all in the config): proofs, architecture, debugging and "think carefully" add points; "summarize", "translate", quick
lookups and short prompts subtract. Score under `thresholds.medium` is **easy**, from `thresholds.hard` up is **hard**,
between is **medium**. Each tier is an ordered list of backends:

```
easy   -> tower, spark, gemini, haiku
medium -> sonnet, openai, haiku
hard   -> opus, sonnet
```

The first backend in the tier that is set up, reachable and within its input limit takes the prompt. If none is, the
tiers above are tried, then the ones below. A backend that fails before sending any text hands over to the next one.
A follow-up stays on the model that answered the turn before, unless it scores into a higher tier. Typing `/opus ...`
(any backend id) forces a model from the keyboard.

**Stronger** on an answer redoes it one tier up. The first answer stays in the ledger as spend, so a wrong cheap guess
shows up as a cost, not a saving.

**Saved** = what the baseline model (default Opus 5.5) would have cost for the same tokens, minus everything actually
spent. It is an estimate: backends that report no usage are counted at about 4 characters per token, and a backend
with `"price": null` counts as $0 and is flagged as unpriced. Gemini is priced at 0 on the assumption of the free tier.

## Files

`server.py` HTTP API and static files, `policy.py` scoring and backend choice, `backends.py` Anthropic SDK,
OpenAI-compatible streaming, command-line and mock backends, `store.py` SQLite history and ledger, `config.py`
defaults, keys, access code, `static/` the app. Tests: `tests/test_router.py`.

## Checked and not checked (29 Nov 2026)

Checked: 14 tests (rules, fallback, sticky follow-ups, redo ledger, auth, keys never returned, a stand-in
OpenAI-compatible server); a live prompt through Gemini; the phone layout at iPhone 14 size in headless Chromium (no
console errors, no sideways scroll, service worker registered); the Claude path up to Anthropic rejecting a bad key.

Not checked: a real Claude answer (no key in the build environment), the tower and Spark endpoints, OpenAI, the Codex
CLI backend, `tailscale serve`, and installing on a real phone.
