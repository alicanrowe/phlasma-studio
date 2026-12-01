"""Config, keys and the access code. Everything a person can tune lives in <data>/config.json; keys live in
<data>/keys.json (mode 600) or the environment, never in the repo and never in an API response."""
import copy, json, os, secrets, threading
from pathlib import Path

_lock = threading.Lock()

# Prices are US dollars per 1M tokens (input, output). A metered backend with no price cannot run: every paid call
# has to be attributable. billing: free (your own hardware or a free tier), plan (a subscription's command-line tool,
# draws that plan's limits, no per-call charge), metered (separately billed API).
DEFAULTS = {
    "version": 1,
    "system": "",
    "backends": {
        # Answers plain arithmetic on the host with no model at all.
        "calc": {"kind": "tool", "tool": "calc", "label": "Calculator", "local": True, "billing": "free", "price": [0, 0]},
        "tower": {"kind": "openai", "label": "Tower 4090", "base_url": "", "model": "", "key": None,
                  "local": True, "billing": "free", "price": [0, 0], "max_input_tokens": 6000},
        "spark": {"kind": "openai", "label": "DGX Spark", "base_url": "", "model": "", "key": None,
                  "local": True, "billing": "free", "price": [0, 0], "max_input_tokens": 24000},
        "gemini": {"kind": "openai", "label": "Gemini Flash Lite",
                   "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                   "model": "gemini-flash-lite-latest", "key": "GEMINI_API_KEY", "billing": "free", "price": [0, 0],
                   "note": "free tier key. If billing is ever enabled on the key, set billing to metered and a price"},
        "haiku": {"kind": "anthropic", "label": "Claude Haiku 5.5", "model": "claude-haiku-5-5",
                  "key": "ANTHROPIC_API_KEY", "effort": "low", "billing": "metered", "price": [0.10, 0.50], "max_tokens": 4000},
        "sonnet": {"kind": "anthropic", "label": "Claude Sonnet 5.5", "model": "claude-sonnet-5-5",
                   "key": "ANTHROPIC_API_KEY", "effort": "medium", "billing": "metered", "price": [2.00, 10.00], "max_tokens": 8000},
        "opus": {"kind": "anthropic", "label": "Claude Opus 5.5", "model": "claude-opus-5-5",
                 "key": "ANTHROPIC_API_KEY", "effort": "high", "billing": "metered", "price": [4.00, 20.00], "max_tokens": 16000},
        "openai": {"kind": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "",
                   "key": "OPENAI_API_KEY", "billing": "metered", "price": None, "max_tokens": 8000},
        # Subscription command-line tools, run on the router's host with the login already on that machine.
        "claude_code": {"kind": "command", "label": "Claude (plan)", "argv": ["claude", "-p", "--output-format", "json"],
                        "parse": "claude-json", "stdin": True, "auth_check": ["claude", "auth", "status"], "enabled": False, "billing": "plan", "price": [0, 0], "timeout_s": 900,
                        "note": "Claude Code print mode with the Claude plan signed in on the host; draws the plan's limits"},
        "codex": {"kind": "command", "label": "Codex (ChatGPT plan)", "argv": ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "-"], "stdin": True, "auth_check": ["codex", "login", "status"],
                  "enabled": False, "billing": "plan", "price": [0, 0], "timeout_s": 900,
                  "note": "Codex CLI with the ChatGPT login on the host; read-only sandbox by default"},
        "gemini_cli": {"kind": "command", "label": "Gemini CLI", "argv": ["gemini", "-p"],
                       "enabled": False, "billing": "plan", "price": [0, 0], "timeout_s": 600,
                       "note": "Gemini CLI with the Google login on the host"},
    },
    # Each tier is tried left to right; the first backend that is set up and reachable takes the prompt.
    "tiers": {
        # Plan-covered sign-ins come before anything separately billed.
        "easy": ["tower", "spark", "gemini", "claude_code", "haiku"],
        "medium": ["claude_code", "codex", "sonnet", "openai", "haiku"],
        "hard": ["claude_code", "opus", "sonnet"],
    },
    # Nothing separately billed runs until paid_enabled is switched on. Limits are checked on the host before each call.
    # included_credit_usd: monthly API credit that comes with a plan, per key name, as shown in that provider's console.
    # It is only a yardstick on the Usage screen; the limits above still apply to every paid call.
    "spend": {"paid_enabled": False, "daily_usd": 3.0, "monthly_usd": 30.0, "confirm_over_usd": 0.10,
              "included_credit_usd": {"ANTHROPIC_API_KEY": 0},
              # plan_first: while this plan sign-in is ready, a paid call on that key always asks first and says so.
              "plan_first": {"ANTHROPIC_API_KEY": "claude_code", "OPENAI_API_KEY": "codex"}},
    # The shared project record and structured jobs (hub.py). Runners are allow-listed commands; none ships enabled.
    # roots: extra folders whose files may be registered as artifacts and viewed through the hub (e.g. render and CAD output).
    # runner = {"enabled": bool, "argv": ["prog", "--x", "{param}"], "cwd": dir, "out_dir": dir, "timeout_s": n,
    #           "gpu": bool, "params": {"param": "<regex the value must fully match>"}}
    "hub": {"stale_s": 600, "runners": {}, "roots": [],
            "gpu": {"util_max": 40, "vram_free_min_mib": 0, "block_processes": ["blender.exe"], "wait_max_s": 900},
            "lanes": {"tower": 1}},
    # Auto is the normal way in: the host picks the route for every prompt nobody pinned to a model by hand.
    # allow: the only routes Auto may use. A separately billed route is never used by Auto, listed here or not.
    # local_only: every prompt stays on your own machines, hand-picked ones too.
    # plan_caps: answers per day and per rolling 7 days Auto may send to a subscription route. Past that, or after
    # the provider reports a limit (then for limit_cooldown_min), Auto stops using it. Nothing spills into paid use.
    # private_patterns: a prompt matching one is treated as private and stays local.
    "auto": {
        "allow": ["calc", "tower", "spark", "claude_code"],
        "local_only": False,
        "plan_caps": {"claude_code": {"day": 15, "week": 50}},
        "limit_cooldown_min": 60,
        "private_patterns": [
            r"\b(password|passcode|api key|secret key|access code|ssn|social security|bank account|routing number|"
            r"credit card|card number|medical record|confidential|private|do not share)\b"],
    },
    # Notes ("second brain"): read-only search over folders of your own notes on this host, handed to local routes only.
    # paths and embed can be changed on the host only (`python -m phlasma.router notes set FOLDER ...`), never from the
    # app. exclude: extra patterns inside a folder; secret stores, login notes and money paperwork are always left out.
    # embed: an OpenAI-compatible embeddings server on this machine or a private network; blank means word ranking only.
    "brain": {"enabled": False, "paths": [], "exclude": ["raw/*", "templates/*", "inbox/*"], "top_k": 4, "max_chars": 6000,
              "rescan_min": 10, "embed": {"base_url": "", "model": ""}},
    "policy": {
        "auto": True,                # kept for old saved settings; Auto is always on and this is no longer read
        "default": "tower",         # no longer read; a hand-picked model is remembered per device
        "baseline": "opus",          # savings are measured against sending everything here
        "thresholds": {"medium": 2, "hard": 5},   # score >= value moves the prompt up a tier
        "sticky": True,              # a follow-up stays on the backend that answered the turn before
        "short_tokens": 25, "short_weight": -1,
        "length": [{"over_tokens": 1500, "weight": 1}, {"over_tokens": 8000, "weight": 1}],
        "rules": [
            {"name": "proof or derivation", "weight": 3,
             "pattern": r"\b(prove|proof|derive|derivation|theorem|formally verify)\b"},
            {"name": "design or strategy", "weight": 2,
             "pattern": r"\b(architect(ure)?|system design|trade-?offs?|strateg(y|ic)|root cause|threat model|security review|audit)\b"},
            {"name": "hard engineering", "weight": 2,
             "pattern": r"\b(debug|race condition|deadlock|memory leak|refactor|optimi[sz]e|concurrency|migrat(e|ion))\b"},
            {"name": "asked for depth", "weight": 2,
             "pattern": r"\b(think (hard|carefully|deeply)|step by step|rigorous(ly)?|in depth|thorough(ly)?)\b"},
            {"name": "high stakes", "weight": 2,
             "pattern": r"\b(legal|contract|lawsuit|tax(es)?|medical|diagnos\w+|financial model)\b"},
            {"name": "contains code", "weight": 1, "pattern": r"```|\bdef \w+\(|\bfunction \w+\(|#include|\bclass \w+[:{(]"},
            {"name": "build something", "weight": 2,
             "pattern": r"\b(write|implement|build|create)\b.{0,60}\b(function|class|script|app|program|api|module|tests?|query)\b"},
            {"name": "analysis", "weight": 2,
             "pattern": r"\b(compare|analy[sz]e|evaluate|critique|explain why|pros and cons)\b"},
            {"name": "plan or review", "weight": 1, "pattern": r"\b(plan|review|outline|brainstorm)\b"},
            {"name": "several questions", "weight": 1, "pattern": r"(\?.*){3,}|(^|\n)\s*3[.)]\s"},
            {"name": "bulk or mechanical", "weight": -2,
             "pattern": r"^\s*(please\s+)?(summari[sz]e|tl;?dr|rewrite|rephrase|paraphrase|translate|proofread|fix (the |my )?(grammar|spelling|typos)|shorten|caption|title|rename|reformat|format|convert|extract|list|classify|tag)\b"},
            {"name": "quick lookup", "weight": -1,
             "pattern": r"\b(what is|what's|who is|who was|define|meaning of|synonyms? for|how do you spell)\b"},
        ],
    },
}


def data_dir(path=None):
    d = Path(path or os.environ.get("PHLASMA_ROUTER_DATA") or Path.home() / ".phlasma" / "router")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _write_private(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


class Config:
    def __init__(self, path=None):
        self.dir = data_dir(path)
        self.cfg_path, self.keys_path, self.code_path = (self.dir / n for n in ("config.json", "keys.json", "access_code"))

    def load(self):
        """Saved config over the defaults, so new default backends and rules appear after an update."""
        with _lock:
            saved = json.loads(self.cfg_path.read_text()) if self.cfg_path.exists() else {}
        cfg = _merge(DEFAULTS, saved)
        for k in ("tiers",):          # lists the person edited win whole
            if k in saved:
                cfg[k] = saved[k]
        for k in ("allow", "private_patterns"):
            if k in saved.get("auto", {}):
                cfg["auto"][k] = saved["auto"][k]
        for k in ("paths", "exclude"):
            if k in saved.get("brain", {}):
                cfg["brain"][k] = saved["brain"][k]
        if "rules" in saved.get("policy", {}):
            cfg["policy"]["rules"] = saved["policy"]["rules"]
        return cfg

    def save(self, cfg):
        problems = validate(cfg)
        if problems:
            raise ValueError("; ".join(problems))
        with _lock:
            _write_private(self.cfg_path, cfg)

    def keys(self):
        with _lock:
            return json.loads(self.keys_path.read_text()) if self.keys_path.exists() else {}

    def set_keys(self, new):
        keys = self.keys()
        for name, value in new.items():
            if not isinstance(name, str) or not name.replace("_", "").isalnum():
                raise ValueError(f"bad key name {name!r}")
            if value:
                keys[name] = str(value).strip()
            else:
                keys.pop(name, None)
        with _lock:
            _write_private(self.keys_path, keys)

    def key(self, name):
        """Environment first, then the pasted keys file."""
        if not name:
            return None
        return os.environ.get(name) or self.keys().get(name)

    def access_code(self):
        if not self.code_path.exists():
            _write_private(self.code_path, secrets.token_hex(4))
        return json.loads(self.code_path.read_text())


def validate(cfg):
    import re
    bad = []
    B = cfg.get("backends", {})
    for bid, b in B.items():
        if b.get("kind") not in ("openai", "anthropic", "command", "mock", "tool"):
            bad.append(f"backend {bid}: unknown kind {b.get('kind')!r}")
        p = b.get("price")
        if b.get("billing", "metered") not in ("free", "plan", "metered"):
            bad.append(f"backend {bid}: billing must be free, plan or metered")
        if p is not None and not (isinstance(p, list) and len(p) == 2 and all(isinstance(x, (int, float)) and x >= 0 for x in p)):
            bad.append(f"backend {bid}: price must be [input, output] dollars per 1M tokens, or null")
    for tier in ("easy", "medium", "hard"):
        chain = cfg.get("tiers", {}).get(tier)
        if not isinstance(chain, list) or not chain:
            bad.append(f"tier {tier} needs at least one backend")
            continue
        bad += [f"tier {tier}: unknown backend {x!r}" for x in chain if x not in B]
    sp = cfg.get("spend", {})
    for k in ("daily_usd", "monthly_usd", "confirm_over_usd"):
        if not (isinstance(sp.get(k), (int, float)) and sp[k] >= 0):
            bad.append(f"spend.{k} must be a number")
    cred = sp.get("included_credit_usd", {})
    if not (isinstance(cred, dict) and all(isinstance(v, (int, float)) and v >= 0 for v in cred.values())):
        bad.append("spend.included_credit_usd must map key names to dollar amounts")
    for rid, r in cfg.get("hub", {}).get("runners", {}).items():
        if not (isinstance(r.get("argv"), list) and r["argv"] and all(isinstance(a, str) for a in r["argv"])):
            bad.append(f"hub runner {rid}: argv must be a list of strings")
        for pn, rx in r.get("params", {}).items():
            try:
                re.compile(rx)
            except re.error as e:
                bad.append(f"hub runner {rid}: param {pn}: {e}")
    A = cfg.get("auto", {})
    if not isinstance(A.get("allow"), list):
        bad.append("auto.allow must be a list of backends")
    else:
        bad += [f"auto.allow: unknown backend {x!r}" for x in A["allow"] if x not in B]
    for bid, cap in (A.get("plan_caps") or {}).items():
        if not (isinstance(cap, dict) and all(isinstance(cap.get(k), (int, float)) and cap[k] >= 0 for k in ("day", "week"))):
            bad.append(f"auto.plan_caps.{bid} needs day and week numbers")
    for pat in A.get("private_patterns", []):
        try:
            re.compile(pat)
        except Exception as e:
            bad.append(f"auto.private_patterns: {e}")
    br = cfg.get("brain", {})
    if not (isinstance(br.get("paths", []), list) and all(isinstance(x, str) for x in br.get("paths", []))):
        bad.append("brain.paths must be a list of folders")
    pol = cfg.get("policy", {})
    if pol.get("default") not in B:
        bad.append("policy.default must name a backend")
    if pol.get("baseline") not in B:
        bad.append("policy.baseline must name a backend")
    th = pol.get("thresholds", {})
    if not (isinstance(th.get("medium"), (int, float)) and isinstance(th.get("hard"), (int, float)) and th["medium"] <= th["hard"]):
        bad.append("policy.thresholds needs medium <= hard")
    for r in pol.get("rules", []):
        try:
            re.compile(r["pattern"])
            float(r["weight"])
        except Exception as e:
            bad.append(f"rule {r.get('name')!r}: {e}")
    return bad
