"""The routing policy: score a prompt with plain rules, map the score to a tier, pick the first backend in that tier
that is ready. No model call is spent on routing, and every decision carries its reasons."""
import re

TIERS = ("easy", "medium", "hard")


def est_tokens(text):
    """Rough token count for routing and for backends that report no usage (about 4 characters per token)."""
    return max(1, (len(text or "") + 3) // 4)


def classify(prompt, policy, context_tokens=0):
    """-> {"tier", "score", "reasons": [[name, weight], ...], "tokens"}"""
    tokens = est_tokens(prompt)
    reasons = []
    for r in policy.get("rules", []):
        if re.search(r["pattern"], prompt, re.I | re.S):
            reasons.append([r["name"], r["weight"]])
    # "Short" only counts when nothing in the prompt asked for real work.
    if tokens < policy.get("short_tokens", 25) and not any(w > 0 for _, w in reasons):
        reasons.append(["short prompt", policy.get("short_weight", -1)])
    for step in policy.get("length", []):
        if tokens + context_tokens > step["over_tokens"]:
            reasons.append([f"over {step['over_tokens']} tokens", step["weight"]])
    score = sum(w for _, w in reasons)
    th = policy["thresholds"]
    tier = "hard" if score >= th["hard"] else "medium" if score >= th["medium"] else "easy"
    return {"tier": tier, "score": score, "reasons": reasons, "tokens": tokens}


def split_override(prompt, backends):
    """'/opus why is ...' forces a backend from the keyboard. -> (backend_id or None, prompt without the prefix)"""
    m = re.match(r"\s*/([\w-]+)\s+(.*)", prompt, re.S)
    if m and m.group(1).lower() in backends:
        return m.group(1).lower(), m.group(2)
    return None, prompt


def candidates(tier, cfg):
    """Backends to try, in order: the tier's own chain, then the tiers above it, then the tiers below."""
    i = TIERS.index(tier)
    order = [tier] + list(TIERS[i + 1:]) + list(reversed(TIERS[:i]))
    seen, out = set(), []
    for t in order:
        for b in cfg["tiers"].get(t, []):
            if b not in seen:
                seen.add(b)
                out.append((b, t))
    return out


def route(prompt, cfg, ready, *, forced=None, sticky_backend=None, context_tokens=0):
    """Decide where a prompt goes.

    ready(backend_id, need_tokens) -> (ok, why_not). Returns
    {"backend", "mode": manual|sticky|auto, "tier", "score", "reasons", "skipped": [[id, why]], "chain": [ids]}
    with backend None when nothing is ready. `chain` is the fallback order if the chosen backend fails.
    """
    c = classify(prompt, cfg["policy"], context_tokens)
    need = c["tokens"] + context_tokens
    out = {**c, "skipped": [], "backend": None, "chain": []}
    if forced:
        ok, why = ready(forced, need)
        out["mode"] = "manual"
        if ok:
            out["backend"] = forced
        else:
            out["skipped"].append([forced, why])
        return out
    cands = candidates(c["tier"], cfg)
    out["mode"] = "auto"
    if sticky_backend and cfg["policy"].get("sticky", True):
        prev_tier = next((t for b, t in candidates("easy", cfg) if b == sticky_backend), None)
        # Stay on the same backend unless this turn scores into a higher tier than the one it sits in.
        if prev_tier and TIERS.index(prev_tier) >= TIERS.index(c["tier"]):
            cands = [(sticky_backend, prev_tier)] + [x for x in cands if x[0] != sticky_backend]
            out["mode"] = "sticky"
    for b, t in cands:
        ok, why = ready(b, need)
        if ok:
            out["chain"].append(b)
        else:
            out["skipped"].append([b, why])
    if out["chain"]:
        out["backend"] = out["chain"][0]
    else:
        out["mode"] = "auto"
    return out


def cost(price, tokens_in, tokens_out):
    """Dollars for one call, or None when the backend has no price set."""
    if price is None:
        return None
    return (tokens_in * price[0] + tokens_out * price[1]) / 1e6
