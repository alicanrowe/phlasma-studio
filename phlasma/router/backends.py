"""Backends. Each one is a generator: yields ("d", text) pieces, then one ("done", {"in", "out", "model"}).
Raise BackendError(msg, retryable) and the server moves to the next backend in the chain if nothing was sent yet."""
import ast, json, math, operator, os, re, shutil, subprocess, tempfile, time, urllib.error, urllib.request

from .policy import est_tokens

# Models where a safety decline can be rescued by another Claude model inside the same call.
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2")
_health = {}   # base_url -> (time, ok, why)


class BackendError(Exception):
    def __init__(self, msg, retryable=True, limit=False):
        super().__init__(msg)
        self.retryable = retryable
        self.limit = limit      # the provider says the plan's allowance or a rate limit is used up


_LIMIT = re.compile(r"usage limit|limit reached|rate limit|quota|out of (extra )?usage|credit balance", re.I)


def _http(url, key=None, body=None, timeout=600):
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "phlasma-router"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = e.read(600).decode("utf-8", "replace")
        raise BackendError(f"HTTP {e.code}: {detail}", retryable=e.code in (408, 409, 429) or e.code >= 500 or e.code in (401, 403, 404))
    except (urllib.error.URLError, OSError) as e:
        raise BackendError(f"cannot reach {url.split('/')[2]}: {getattr(e, 'reason', e)}")


def reachable(base_url, key=None, ttl=20):
    """Is a local endpoint up right now? One short GET /models, cached for ttl seconds."""
    hit = _health.get(base_url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1], hit[2]
    try:
        _http(base_url.rstrip("/") + "/models", key, timeout=1.5).read(1)
        res = (True, "")
    except BackendError as e:
        res = (False, "not reachable" if "cannot reach" in str(e) else str(e)[:80])
    _health[base_url] = (time.time(), *res)
    return res


def list_models(b, key):
    if b["kind"] == "anthropic":
        import anthropic
        return [m.id for m in anthropic.Anthropic(api_key=key).models.list(limit=100)]
    if b["kind"] == "openai":
        data = json.load(_http(b["base_url"].rstrip("/") + "/models", key, timeout=10))
        return sorted(m["id"].removeprefix("models/") for m in data.get("data", []))
    return []


def stream_openai(b, key, system, messages):
    """Any OpenAI-compatible chat endpoint: Ollama or vLLM on the tower and the Spark, OpenAI, Gemini."""
    msgs = ([{"role": "system", "content": system}] if system else []) + messages
    body = {"model": b["model"], "messages": msgs, "stream": True, "stream_options": {"include_usage": True}}
    if b.get("billing") == "metered":
        body["max_completion_tokens"] = b.get("max_tokens", 8000)   # bounds the worst-case cost of one call
    body.update(b.get("extra", {}))
    resp = _http(b["base_url"].rstrip("/") + "/chat/completions", key, body, timeout=b.get("timeout_s", 600))
    usage, model, text = {}, b["model"], []
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            ev = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if ev.get("error"):
            raise BackendError(str(ev["error"])[:400])
        usage = ev.get("usage") or usage
        model = ev.get("model") or model
        for ch in ev.get("choices") or []:
            piece = (ch.get("delta") or {}).get("content")
            if piece:
                text.append(piece)
                yield "d", piece
    yield "done", {
        "in": usage.get("prompt_tokens") or sum(est_tokens(m["content"]) for m in msgs),
        "out": usage.get("completion_tokens") or est_tokens("".join(text)),
        "model": model, "estimated": not usage,
    }


def stream_anthropic(b, key, system, messages):
    import anthropic
    client = anthropic.Anthropic(api_key=key)
    kw = {"model": b["model"], "max_tokens": b.get("max_tokens", 8000), "messages": messages}
    if system:
        kw["system"] = system
    if b.get("effort"):
        kw["output_config"] = {"effort": b["effort"]}
    try:
        if b["model"] in _FALLBACK_MODELS:
            mgr = client.beta.messages.stream(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            mgr = client.messages.stream(**kw)
        with mgr as stream:
            for piece in stream.text_stream:
                yield "d", piece
            final = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise BackendError("Anthropic rejected the API key")
    except anthropic.RateLimitError:
        raise BackendError("Anthropic rate limit")
    except anthropic.APIStatusError as e:
        raise BackendError(f"Anthropic {e.status_code}: {e.message}", retryable=e.status_code >= 500)
    except anthropic.APIConnectionError:
        raise BackendError("cannot reach api.anthropic.com")
    if final.stop_reason == "refusal":
        yield "d", "\n\n[The model declined this request.]"
    elif final.stop_reason == "max_tokens":
        yield "d", "\n\n[Cut off at the output limit.]"
    u = final.usage
    tokens_in = u.input_tokens + (getattr(u, "cache_read_input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    yield "done", {"in": tokens_in, "out": u.output_tokens, "model": final.model}


_PLAN_ENV_STRIP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")


def command_env(b):
    """Environment for a subscription CLI. A plan-billed tool must use the login stored inside that official client, so
    API-key variables are removed: it cannot quietly fall back to separately billed API use."""
    import os
    env = dict(os.environ)
    if b.get("billing") == "plan":
        for k in _PLAN_ENV_STRIP:
            env.pop(k, None)
    return env


def command_prompt(system, messages):
    parts = ([system] if system else []) + [m["content"] if len(messages) == 1 else f"{m['role'].upper()}: {m['content']}" for m in messages]
    return "\n\n".join(parts)


def command_call(b, prompt):
    """-> (argv, stdin_text). With b['stdin'] the prompt goes in on standard input, so it never touches a command line
    (Windows .cmd shims would pass it through cmd.exe); otherwise it is the last argument. No shell either way."""
    argv = list(b["argv"])
    exe = shutil.which(argv[0])
    if not exe:
        raise BackendError(f"{argv[0]} is not installed on the router's machine")
    argv[0] = exe
    return (argv, prompt) if b.get("stdin") else (argv + [prompt], None)


def command_result(b, argv0, prompt, out, err=""):
    """Turn a CLI's stdout into (text, usage)."""
    out = out.strip()
    m = re.search(r"^model:\s*(\S+)", err or "", re.M)          # Codex prints its model in a header on stderr
    done = {"in": est_tokens(prompt), "out": est_tokens(out), "model": m.group(1) if m else argv0, "estimated": True}
    if b.get("parse") == "claude-json":
        try:
            j = json.loads(out)
            out = j.get("result") or ""
            if j.get("is_error"):
                raise BackendError(f"{argv0}: {out[:300] or 'reported an error'}", limit=bool(_LIMIT.search(out)))
            u = j.get("usage") or {}
            if u:
                done = {"in": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
                        "out": u.get("output_tokens") or 0, "list_cost": j.get("total_cost_usd"),
                        "model": ", ".join(j["modelUsage"]) if isinstance(j.get("modelUsage"), dict) and j["modelUsage"] else argv0}
        except json.JSONDecodeError:
            pass
    return out, done


def stream_command(b, key, system, messages):
    """A subscription's command-line tool on the host (Claude Code, Codex, Gemini CLI), using the login already on that
    machine. Runs in an empty scratch folder so the tool has no project files to read or change."""
    prompt = command_prompt(system, messages)
    argv, stdin = command_call(b, prompt)
    try:
        with tempfile.TemporaryDirectory(prefix="router-cli-") as cwd:
            p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=b.get("timeout_s", 600), input=stdin,
                               stdin=None if stdin is not None else subprocess.DEVNULL, cwd=cwd, env=command_env(b))
    except subprocess.TimeoutExpired:
        raise BackendError(f"{b['argv'][0]} timed out")
    if p.returncode != 0:
        said = (p.stderr.strip() or p.stdout.strip())[-300:]
        raise BackendError(f"{b['argv'][0]} exit {p.returncode}: {said}", limit=bool(_LIMIT.search(p.stderr + p.stdout)))
    out, done = command_result(b, b["argv"][0], prompt, p.stdout, p.stderr)
    yield "d", out
    yield "done", done


def stream_mock(b, key, system, messages):
    """Offline stand-in for tests and for looking at the app before any key is set."""
    if b.get("fail"):
        raise BackendError(b["fail"], limit=bool(b.get("fail_limit")))
    text = f"[{b.get('label', 'mock')}] " + messages[-1]["content"][:200]
    for i in range(0, len(text), 16):
        time.sleep(b.get("delay", 0))
        yield "d", text[i:i + 16]
    yield "done", {"in": sum(est_tokens(m["content"]) for m in messages), "out": est_tokens(text), "model": b.get("model", "mock"), "estimated": True}


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _ev(n):
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        return n.value
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_ev(n.operand))
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        a, b = _ev(n.left), _ev(n.right)
        if isinstance(n.op, ast.Pow) and (abs(b) > 64 or abs(a) > 1e6):
            raise ValueError("too large")
        return _OPS[type(n.op)](a, b)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "sqrt" and len(n.args) == 1 and not n.keywords:
        return math.sqrt(_ev(n.args[0]))
    raise ValueError("not arithmetic")


def calc(prompt):
    """Exact answer for a prompt that is nothing but arithmetic ('what is 18% of 2450', '12*7+3'), else None."""
    s = prompt.strip().lower().rstrip("?=. ")
    s = re.sub(r"^(what is|what's|whats|calculate|compute|how much is)\s+", "", s)
    for word, op in ((" times ", "*"), (" plus ", "+"), (" minus ", "-"), (" divided by ", "/"), ("×", "*"), ("÷", "/")):
        s = s.replace(word, op)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    shown = s
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", s).replace("^", "**")
    if len(s) > 120 or not re.fullmatch(r"(?:[\d\s.+\-*/()]|sqrt)+", s) or not re.search(r"[\d)]\s*(\*\*|[+\-*/])\s*[\d(s]|sqrt\(", s):
        return None
    if re.fullmatch(r"[\d\s\-()]+", s) and sum(ch.isdigit() for ch in s) >= 6:
        return None      # a date or a phone number, not a sum
    try:
        val = _ev(ast.parse(s.strip(), mode="eval").body)
    except Exception:
        return None
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    return f"{shown.strip()} = {val:,.10g}"


TOOLS = {"calc": calc}


def tool_answer(b, prompt):
    f = TOOLS.get(b.get("tool"))
    return f(prompt) if f else None


def stream_tool(b, key, system, messages):
    """A deterministic tool on the host: no model, no network."""
    out = tool_answer(b, messages[-1]["content"])
    if out is None:
        raise BackendError(f"{b.get('label', 'tool')} cannot answer this")
    yield "d", out
    yield "done", {"in": 0, "out": 0, "model": b.get("tool", "tool")}


STREAMS = {"openai": stream_openai, "anthropic": stream_anthropic, "command": stream_command, "mock": stream_mock, "tool": stream_tool}


_auth = {}   # tuple(argv) -> (time, ok, why)


def signed_in(b, ttl=60):
    """For a subscription CLI with an auth_check command (e.g. ["codex","login","status"]): is the login on this host valid?
    Reads only the exit code, never the output, so no token or account detail passes through here. Cached for ttl seconds."""
    chk = b.get("auth_check")
    if not chk:
        return True, ""
    hit = _auth.get(tuple(chk))
    if hit and time.time() - hit[0] < ttl:
        return hit[1], hit[2]
    try:
        exe = shutil.which(chk[0])
        if not exe:
            res = (False, f"{chk[0]} not installed")
        else:
            p = subprocess.run([exe] + list(chk[1:]), capture_output=True, timeout=15, stdin=subprocess.DEVNULL, env=command_env(b))
            res = (True, "") if p.returncode == 0 else (False, "not signed in")
    except Exception as e:
        res = (False, f"sign-in check failed: {type(e).__name__}")
    _auth[tuple(chk)] = (time.time(), *res)
    return res


def ready(bid, b, key, need_tokens=0):
    """(ok, why_not) for one backend: set up, within its input limit, and reachable if it is a local machine."""
    if b.get("enabled") is False:
        return False, "switched off"
    kind = b["kind"]
    if kind == "command":
        if not shutil.which(b["argv"][0]):
            return False, f"{b['argv'][0]} not installed on the host"
        return signed_in(b)
    if b.get("billing", "metered") == "metered" and b.get("price") is None:
        return False, "no price set"
    if kind in ("mock", "tool"):
        return True, ""
    if kind == "openai" and not b.get("base_url"):
        return False, "no address set"
    if not b.get("model"):
        return False, "no model set"
    if b.get("key") and not key:
        return False, "no key"
    if b.get("max_input_tokens") and need_tokens > b["max_input_tokens"]:
        return False, f"prompt over {b['max_input_tokens']} tokens"
    if kind == "openai" and b.get("local"):
        return reachable(b["base_url"], key)
    return True, ""
