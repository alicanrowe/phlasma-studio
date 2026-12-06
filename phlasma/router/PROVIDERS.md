# Provider capability matrix

Read 29 Nov 2026. "Source" means the official page was read that day; "not verified" means it was not, and the row
must not be relied on until it is. The router's tool-calling column is about the provider: the router itself sends
plain text prompts in this milestone and uses no tools.

## Recommended order of use

1. **Local models** (tower, later the Spark): no charge, private.
2. **Gemini API free tier**: no charge, already working with the stored key, daily request limits.
3. **Subscription command-line tools already paid for**: Codex on the ChatGPT login, Claude Code on the Claude plan.
   No per-call charge; they draw the plan's own limits.
4. **API credits included in the Claude plan** (see row 3): check the Console before paying for anything.
5. **Metered APIs**, only with the spend limits on.

## Matrix

| # | Provider | Sign-in | Billing | Programmatic use | CLI | Limits | Tools | Background | Terms that matter here |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Claude subscription (Pro, Max, Ultra) | Claude account login, in Anthropic's own apps only | Flat fee. **No API access by itself** | Only through Claude Code or the Agent SDK signed in on your own machine | via Claude Code | Plan usage limits; "ordinary, individual usage" | n/a | n/a | Third parties may not offer Claude.ai login, route requests through plan credentials for their users, or collect or store the login tokens. Signing in to the unmodified Claude Code program with your own plan is allowed. Source: code.claude.com/docs/en/legal-and-compliance |
| 2 | Claude Code | Plan login, or an API key | With plan login: `claude -p` and the Agent SDK "still draw from your subscription limits" (help article 15036540, dated 30 Oct 2026; the separate-credit scheme announced for June was paused). With an API key: metered | `claude -p "..."`, `--output-format json` returns the result plus `total_cost_usd` | yes | Plan limits | yes | yes | The router runs the unmodified program and never touches its login. Whether fronting it with a personal app still counts as ordinary individual use is my reading, not a ruling from Anthropic; kept off by default |
| 3 | Anthropic API | API key from the Console | Metered per token: Haiku 5.5 $0.10 / $0.50, Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20 per 1M in / out (price table dated 3 Nov 2026). **Max, Ultra and Team plans now include monthly API credits** through the linked Console organisation (same help article, update of 7 Oct 2026); the amount for alican's plan is not verified | Official SDKs, streaming | `ant` | Rate limits by tier | yes | Batch API at half price | Key belongs to the account owner and is billed to them; storing it in a secrets file for your own use is expressly fine |
| 4 | ChatGPT subscription | OpenAI account | Flat fee or free. API billing is separate (not re-read today) | Through Codex only | via Codex | Plan limits | n/a | n/a | not verified beyond row 5 |
| 5 | Codex CLI | "Sign in with ChatGPT", or `CODEX_API_KEY` | Included in ChatGPT plans, Free and Go included (OpenAI help article 11369540; one rate-card line there conflicts, unresolved). With an API key: metered | `codex exec "..."`: progress on stderr, only the final message on stdout; `--ephemeral` keeps no session | yes | Vary by plan; `/status` shows what is left | yes | yes (built for scripts and CI) | Read-only sandbox by default. Source: developers.openai.com/codex/noninteractive. Project memory: it ran on alican's Mac with the free login, 22 to 26 Nov |
| 6 | OpenAI API | API key | Metered. Prices and current model names **not verified today**: the router refuses a metered backend with no price set | OpenAI-compatible HTTP | no | By tier | yes | Batch | not verified |
| 7 | Gemini subscription (Google AI Pro, Ultra) | Google account | Flat fee. Raises Gemini CLI daily requests to 1,500 (Pro) or 2,000 (Ultra). Whether it adds any API credit: a third-party report says no; not verified | Through Gemini CLI | via Gemini CLI | see row 8 | n/a | n/a | not verified |
| 8 | Gemini CLI | Google login, or a Gemini API key | Google login: free, 1,000 requests a day. API key on the free tier: 250 a day, Flash models only. Source: geminicli.com/docs/resources/quota-and-pricing. A third-party post claims the free login tier was shut down; unresolved | `gemini -p "..."` (flag not verified today) | yes | as above, plus per-minute limits | yes | yes | not verified |
| 9 | Gemini API | API key from AI Studio | Free tier with per-model daily quotas; metered if billing is enabled on the key | OpenAI-compatible endpoint, streaming with usage: **verified live today** | no | With alican's key today: `gemini-flash-lite-latest`, `gemini-3.5-flash-lite` and `gemini-3-flash-preview` answered; 3.5 to 3.8 Flash and `flash-latest` returned quota errors | yes | Batch | Free-tier terms (data use) not read today |
| 10 | OpenRouter | API key | Prepaid credits, provider prices passed through plus a 5.5% fee on pay-as-you-go (openrouter.ai/pricing). Free `:free` models: 50 requests a day, 1,000 with at least 10 credits bought | OpenAI-compatible, so it would be one more `openai` backend with no new code | no | as above | yes, on providers that support it | n/a | Not set up and not needed now: it adds a middleman and a fee on top of keys we can hold directly |
| 11 | Local models | none (localhost) | Free; electricity and the GPU's time | Ollama's OpenAI-compatible `/v1` | `ollama` | The 4090's 24 GB; the tower's model is gated off while Blender, CLO or TouchDesigner run | Depends on the model | yes | Tower: Ollama on 127.0.0.1 with qwen3.8:27b and qwen3.5:9b (project memory, 25 Nov; not re-checked today). DGX Spark: not arrived |

## What this means for the router

- Nothing metered is switched on. The paid backends are configured but blocked by `spend.paid_enabled`.
- Before any key is created: look at the Claude Console for the plan's included API credit (row 3). If it is there,
  the Claude API backends may cost nothing extra up to that credit.
- No login token is ever read or proxied. Plan-based backends are the vendors' own programs, started on the host.
- Open questions for alican are in the pull request.
