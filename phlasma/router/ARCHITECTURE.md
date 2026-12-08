# Router architecture (29 Nov 2026)

```
iPhone / Mac browser (PWA, static files)
        |  HTTPS inside the tailnet (tailscale serve), access code on every API call
        v
server.py   one Python process on the host, standard library HTTP
  |- jobs        one thread per prompt, events buffered for late or repeated attach
  |- policy.py   rule scoring (advice while auto is off), tier chains, cost arithmetic
  |- backends.py openai-compatible HTTP (Ollama, vLLM, OpenAI, Gemini, OpenRouter) | Anthropic SDK | command-line tools
  |- store.py    SQLite: conversations, messages, per-answer cost and outcome
  `- config.py   config.json, keys.json (mode 600), access code, all under ~/.phlasma/router/
```

Decisions:
- **One process, SQLite, threads.** One user, a handful of prompts a minute. Nothing to operate, back up or patch
  beyond one file and one folder.
- **The server holds the keys and does the calls.** The phone never has a key, the tower's model stays on localhost,
  and a task outlives the client.
- **NDJSON over a plain HTTP response**, with `GET /api/job?id=&from=` to re-attach. No socket state to keep alive
  on a phone that sleeps.
- **Subscription tools are called as their unmodified command-line programs** on the host. The router never reads,
  stores or forwards a subscription login.
- **Rules, not a model, for routing advice.** A classifier call would spend tokens to save tokens.

Rejected for this milestone (directive section 16 lists them as candidates, not requirements):

| Option | Why not now | Revisit when |
|---|---|---|
| Next.js + React front end | A build chain and a second runtime for six screens | The interface grows into the data-dense project, memory and agent views, or it becomes the portfolio piece the audit proposed |
| FastAPI | Would add a dependency set for about ten routes | Attachments, auth beyond one code, or async fan-out are needed |
| PostgreSQL + pgvector | No concurrent writers, no vector search yet | Shared memory and retrieval land (directive section 18) |
| Redis or another queue | One host, jobs measured in seconds to minutes | Jobs must survive a host restart or spread across tower and Spark |
| LiteLLM | Two wire formats cover every provider in PROVIDERS.md | More than a few native formats, or its budget features are wanted instead of ours |
| Docker | One Python file tree, no services | It runs on more than one host |
| Open WebUI or similar | The directive asks for our own application | Never as the main interface; fine as a reference |
| Browser calls providers directly | Keys on the phone, no server-side tasks, HTTPS page cannot reach an HTTP tower | Never |
| Auto-routing first | No outcome data to judge it on (Amendment 001) | Cost per OK answer favours it |
| Its own repository now | Needs alican's go-ahead; the package is self-contained either way | On his word |

## First milestone (Amendment 001) status

| Requirement | Status |
|---|---|
| Prompt from Mac and iPhone | Built. Verified only in headless Chromium at iPhone size; not on real devices |
| Private access over Tailscale | Not yet: waits on the host install |
| Persistent conversation history | Done, tested |
| Manual model selection | Done, tested; switching model inside a conversation keeps the history |
| Local inference | Code path tested against a stand-in OpenAI-compatible server; not yet against the tower |
| One officially supported frontier integration | Gemini API (official, free tier) answers live, but Flash Lite is not a frontier model. Claude API, Claude Code, Codex paths are built and not yet run |
| Persistent server-side task execution | Done, tested (within one server run; not across a host restart) |
| Recovery after client disconnect | Done, tested at the API and in the browser |
| Usage attribution and cost monitoring | Done, tested: per answer and per model, daily and monthly spend |
