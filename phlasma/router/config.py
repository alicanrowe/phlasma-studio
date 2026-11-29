"""Config, keys and the access code. Everything a person can tune lives in <data>/config.json; keys live in
<data>/keys.json (mode 600) or the environment, never in the repo and never in an API response."""
import copy, json, os, secrets, threading
from pathlib import Path

_lock = threading.Lock()

# Prices are US dollars per 1M tokens (input, output). None = unknown: shown as "unpriced", counted as 0.
DEFAULTS = {
    "version": 1,
    "system": "",
    "backends": {
        "tower": {"kind": "openai", "label": "Tower 4090", "base_url": "", "model": "", "key": None,
                  "local": True, "price": [0, 0], "max_input_tokens": 6000},
        "spark": {"kind": "openai", "label": "DGX Spark", "base_url": "", "model": "", "key": None,
                  "local": True, "price": [0, 0], "max_input_tokens": 24000},
        "gemini": {"kind": "openai", "label": "Gemini Flash Lite",
                   "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                   "model": "gemini-flash-lite-latest", "key": "GEMINI_API_KEY", "price": [0, 0],
                   "note": "price 0 assumes the free tier; set the real price if the key is on a paid plan"},
        "haiku": {"kind": "anthropic", "label": "Claude Haiku 5.5", "model": "claude-haiku-5-5",
                  "key": "ANTHROPIC_API_KEY", "effort": "low", "price": [0.10, 0.50]},
        "sonnet": {"kind": "anthropic", "label": "Claude Sonnet 5.5", "model": "claude-sonnet-5-5",
                   "key": "ANTHROPIC_API_KEY", "effort": "medium", "price": [2.00, 10.00]},
        "opus": {"kind": "anthropic", "label": "Claude Opus 5.5", "model": "claude-opus-5-5",
                 "key": "ANTHROPIC_API_KEY", "effort": "high", "price": [4.00, 20.00]},
        "openai": {"kind": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "",
                   "key": "OPENAI_API_KEY", "price": None},
        "codex": {"kind": "command", "label": "Codex CLI", "argv": ["codex", "exec", "--skip-git-repo-check"],
                  "enabled": False, "price": [0, 0], "timeout_s": 600,
                  "note": "runs the Codex CLI on the machine that hosts the router, with its ChatGPT login"},
    },
    # Each tier is tried left to right; the first backend that is set up and reachable takes the prompt.
    "tiers": {
        "easy": ["tower", "spark", "gemini", "haiku"],
        "medium": ["sonnet", "openai", "haiku"],
        "hard": ["opus", "sonnet"],
    },
    "policy": {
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
        if b.get("kind") not in ("openai", "anthropic", "command", "mock"):
            bad.append(f"backend {bid}: unknown kind {b.get('kind')!r}")
        p = b.get("price")
        if p is not None and not (isinstance(p, list) and len(p) == 2 and all(isinstance(x, (int, float)) and x >= 0 for x in p)):
            bad.append(f"backend {bid}: price must be [input, output] dollars per 1M tokens, or null")
    for tier in ("easy", "medium", "hard"):
        chain = cfg.get("tiers", {}).get(tier)
        if not isinstance(chain, list) or not chain:
            bad.append(f"tier {tier} needs at least one backend")
            continue
        bad += [f"tier {tier}: unknown backend {x!r}" for x in chain if x not in B]
    pol = cfg.get("policy", {})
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
