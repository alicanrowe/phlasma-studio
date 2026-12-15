"""Auto-saved memory: each finished answer is saved on this host and searched before later prompts.

Same design as P0XTER's memory module (alicanrowe/p0xter, memory/). Standard library only.
Saved text goes only to models that run on your own machines; cloud routes never receive it.
Secrets are removed before saving. Review and delete from the app's API (/api/memory)."""
import hashlib, math, re, sqlite3, threading, time
from array import array

from . import brain as BR

SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[private key]"),
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{16,}"), "[api key]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[github token]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), "[google key]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[aws key]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "[slack token]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "[jwt]"),
    (re.compile(r"(?i)\b(password|passwd|passcode|secret|token|api[_ -]?key)\b(\s*[:=]\s*|\s+is\s+)(\S+)"), r"\1\2[redacted]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[card number]"),
]
DIM = 768


def redact(text):
    n = 0
    for pat, rep in SECRETS:
        text, k = pat.subn(rep, text)
        n += k
    return text, n


def _norm(v):
    s = math.sqrt(sum(x * x for x in v)) or 1.0
    return array("f", (x / s for x in v))


def hash_embed(text):
    v = [0.0] * DIM
    words = re.findall(r"[a-z0-9]+", text.lower())
    feats = [(w, 1.0) for w in words] + [(a + "_" + b, 0.7) for a, b in zip(words, words[1:])]
    for w in words:
        if len(w) > 3:
            p = f"#{w}#"
            feats += [(p[i:i + 3], 0.25) for i in range(len(p) - 2)]
    for f, wgt in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
        v[h % DIM] += wgt if (h >> 40) & 1 else -wgt
    return _norm(v)


def embedder(cfg):
    """(name, fn) using the local embeddings server if one is set and reachable, else the built-in word hash."""
    e = (cfg.get("memory") or {}).get("embed") or {}
    fn = BR.embedder({"embed": e})
    if fn:
        try:
            fn(["ping"])
            return "srv-" + e["model"], lambda t: _norm(fn([t])[0])
        except Exception:
            pass
    return f"hash-{DIM}", hash_embed


class Memory:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY, ts REAL, backend TEXT, local INTEGER,
            prompt TEXT, answer TEXT, digest TEXT UNIQUE, redactions INTEGER, emb_name TEXT, emb BLOB);""")

    def save(self, cfg, prompt, answer, backend, local):
        """-> id, or None when empty or already saved."""
        prompt, n1 = redact(prompt.strip())
        answer, n2 = redact(answer.strip())
        if not prompt or not answer:
            return None
        d = hashlib.sha256((prompt + "\0" + answer).encode()).hexdigest()
        name, fn = embedder(cfg)
        with self.lock:
            if self.db.execute("SELECT 1 FROM memory WHERE digest=?", (d,)).fetchone():
                return None
            cur = self.db.execute("INSERT INTO memory(ts,backend,local,prompt,answer,digest,redactions,emb_name,emb) VALUES(?,?,?,?,?,?,?,?,?)",
                                  (time.time(), backend, int(local), prompt, answer, d, n1 + n2, name, fn(f"{prompt}\n{answer}").tobytes()))
            self.db.commit()
            return cur.lastrowid

    def search(self, cfg, query, k=3, min_score=0.15):
        name, fn = embedder(cfg)
        q = fn(query)
        out = []
        with self.lock:
            rows = self.db.execute("SELECT id,ts,backend,prompt,answer,emb,emb_name FROM memory WHERE emb_name=?", (name,)).fetchall()
        for id_, ts, be, p, a, emb, _ in rows:
            v = array("f"); v.frombytes(emb)
            s = sum(x * y for x, y in zip(q, v)) if len(v) == len(q) else 0
            if s >= min_score:
                out.append({"id": id_, "ts": ts, "backend": be, "prompt": p, "answer": a, "score": round(s, 3)})
        return sorted(out, key=lambda m: -m["score"])[:k]

    def list(self, limit=50):
        with self.lock:
            return [dict(zip(("id", "ts", "backend", "prompt", "answer", "redactions"), r)) for r in
                    self.db.execute("SELECT id,ts,backend,prompt,answer,redactions FROM memory ORDER BY ts DESC LIMIT ?", (limit,))]

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM memory").fetchone()[0]

    def delete(self, id_):
        with self.lock:
            n = self.db.execute("DELETE FROM memory WHERE id=?", (id_,)).rowcount
            self.db.commit()
        return n == 1


def as_context(hits, max_chars=2400):
    parts, used = [], 0
    for h in hits:
        item = f"[memory #{h['id']}] Q: {h['prompt'][:400]}\nA: {h['answer'][:700]}"
        if used + len(item) > max_chars:
            break
        parts.append(item)
        used += len(item)
    return "Earlier exchanges from your own saved memory (private, local only):\n" + "\n\n".join(parts) if parts else ""
