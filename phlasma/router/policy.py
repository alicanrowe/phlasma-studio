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


def route_class(b):
    """tool, local, free (a free cloud tier), plan (a subscription sign-in) or metered (separately billed)."""
    if b["kind"] == "tool":
        return "tool"
    if b.get("local"):
        return "local"
    return b.get("billing", "metered")


def auto_route(prompt, cfg, ready, *, context_tokens=0, private=False, tool=None, plan_left=None, avg_ms=None):
    """Auto: choose among the routes that are allowed, set up and within policy.

    Order of preference: a deterministic tool when the prompt is one it can answer exactly; your own machines for
    routine and private work; a subscription route only for harder work, when the prompt is not private and the
    allowance has room. A separately billed route is never chosen. `chain` holds every route that satisfies the same
    data and spend policy, in order, so a failure can only move to another eligible one.

    ready(id, need) -> (ok, why); tool(id, prompt) -> answer or None; plan_left(id) -> (ok, why); avg_ms(id) -> ms or None.
    Returns the classify() fields plus {"mode": "auto", "private", "backend", "chain", "skipped", "whys": {id: reason}, "fail"}.
    """
    A, B = cfg.get("auto", {}), cfg["backends"]
    c = classify(prompt, cfg["policy"], context_tokens)
    need = c["tokens"] + context_tokens
    hit = any(re.search(p, prompt, re.I) for p in A.get("private_patterns", []))
    is_private = bool(private or A.get("local_only") or hit)
    out = {**c, "mode": "auto", "private": is_private, "skipped": [], "backend": None, "chain": [], "whys": {}, "fail": None}
    allow = [b for b in A.get("allow", []) if b in B]
    by = {k: [b for b in allow if route_class(B[b]) == k] for k in ("tool", "local", "free", "plan", "metered")}
    for b in by["metered"]:
        out["skipped"].append([b, "separately billed, never used by Auto"])
    if avg_ms:      # between your own machines, the one that has been answering faster goes first
        by["local"].sort(key=lambda b: avg_ms(b) or 0)
    keep = "Private, kept on your own machine." if is_private else "Routine task, kept on your own machine."
    cands = []
    if tool:
        cands += [(b, "Plain arithmetic, worked out on your own machine with no model.") for b in by["tool"] if tool(b, prompt) is not None]
    local = [(b, keep) for b in by["local"]]
    cloud = [(b, f"Routine task, sent to {B[b].get('label', b)} (free tier).") for b in by["free"]]
    if c["tier"] == "hard":
        cands += [(b, f"Harder task, sent to {B[b].get('label', b)} on your subscription.") for b in by["plan"]]
        cands += [(b, keep if is_private else "Harder task, but no subscription route was available, so it stayed on your own machine.") for b in by["local"]]
        cands += cloud
    elif c["tier"] == "medium":
        cands += local + cloud
        cands += [(b, f"No local model was available, sent to {B[b].get('label', b)} on your subscription.") for b in by["plan"]]
    else:
        cands += local + cloud
    for b, why in cands:
        cls = route_class(B[b])
        if is_private and cls in ("free", "plan"):
            out["skipped"].append([b, "private prompt stays on your own machines"])
            continue
        ok, no = ready(b, need)
        if ok and cls == "plan" and plan_left:
            ok, no = plan_left(b)
        if ok:
            out["chain"].append(b)
            out["whys"][b] = why
        else:
            out["skipped"].append([b, no])
    if out["chain"]:
        out["backend"] = out["chain"][0]
    else:
        tried = "; ".join(f"{B[b].get('label', b)}: {w}" for b, w in out["skipped"] if route_class(B[b]) != "metered") or "no route is allowed for Auto"
        if is_private:
            out["fail"] = f"This prompt is private and no local model can take it ({tried}). Check that the local model is running on the tower, then send again. Nothing left your machines and nothing was charged."
        else:
            out["fail"] = f"No allowed route can take this ({tried}). Check that the local model is running on the tower, or choose a model under Advanced. Nothing was charged."
    return out


def cost(price, tokens_in, tokens_out):
    """Dollars for one call, or None when the backend has no price set."""
    if price is None:
        return None
    return (tokens_in * price[0] + tokens_out * price[1]) / 1e6
