"""Read a part request with a language model, for `phlasma cad make`. phlasma/request never calls a model; this does, through the router's backends.

    r = read(text, "spark")                          both readings, each its own conversation -> {"job", "refused", "feedback", "feedback_facts", "doubts", "answers", "tries", ...}
    make.json = `phlasma cad make` on r["job"]       code builds and judges the part
    r = again(text, "spark", r, made)                made = make.json of a part that failed; None when there is nothing to read again

One reader writes the spec; the other lists the facts the finished part must meet and never sees the spec. At most TRIES readings of a request in all, over read() and again() together.
step(kind, n) is called before each question to the model, with kind "spec" or "facts" and the number of the try, so that a screen can show what is going on.

Set up once on the router's host: backend "spark" with base_url (.../v1) and model. A local model that thinks before it answers gets "extra": {"max_tokens": 12000, "temperature": 0}."""
from ..core.jobs import BadJob
from ..request import llm_spec
from . import backends as B
from .config import Config

TRIES = 3          # phlasma/request/CONTRACT.md section 6: a first answer and at most two retries


class NotReady(Exception):
    """no answer came from the backend; says nothing about the request"""


def ask(bid, messages):
    conf = Config()
    known = conf.load()["backends"]
    if bid not in known:
        raise NotReady(f"no backend {bid!r}; the router knows {', '.join(sorted(known))}")
    b = known[bid]
    key = conf.key(b.get("key"))
    ok, why = B.ready(bid, b, key)
    if not ok:
        raise NotReady(f"backend {bid} is not ready: {why}")
    try:
        text = "".join(v for k, v in B.STREAMS[b["kind"]](b, key, None, messages) if k == "d")
    except B.BackendError as e:
        raise NotReady(f"backend {bid}: {e}") from None
    if not text.strip():
        raise NotReady(f"backend {bid} sent an empty answer; if its model thinks first, raise max_tokens in the backend's extra")
    return text


def _first(text, kind):
    return (llm_spec.prompt_spec if kind == "spec" else llm_spec.prompt_facts)(text)


def _settle(text, bid, answers, n, tries, call, step):
    """check the answers; ask again only the reader with a slip, until they are accepted, refused for good or the tries are used up"""
    while True:
        res = llm_spec.accept(answers["spec"], text, answers["facts"])
        res.update(answers=dict(answers), tries=n)
        if res["job"]:
            res["job"]["try"] = n
        if n >= tries or not (res["feedback"] or res["feedback_facts"]):
            return res
        n += 1
        for kind, notes in (("spec", res["feedback"] and res["feedback"] + res["doubts"]), ("facts", res["feedback_facts"])):
            if notes:
                step(kind, n)
                answers[kind] = call(bid, [{"role": "user", "content": llm_spec.prompt_retry(text, answers[kind], notes, kind=kind)}])


def read(text, bid, tries=TRIES, call=None, step=lambda kind, n: None):
    call = call or ask
    answers = {}
    for kind in ("spec", "facts"):
        step(kind, 1)
        answers[kind] = call(bid, [{"role": "user", "content": _first(text, kind)}])
    return _settle(text, bid, answers, 1, tries, call, step)


def again(text, bid, last, made, tries=TRIES, call=None, step=lambda kind, n: None):
    """the part was built from `last` and did not pass: put what `made` (its make.json) says to the reader it concerns. None: verified, no feedback, or no tries left"""
    notes = {"spec": made.get("feedback") or [], "facts": made.get("feedback_facts") or []}
    n = last["tries"] + 1
    if made.get("status") == "verified" or n > tries or not any(notes.values()):
        return None
    if set(last.get("answers") or {}) != {"spec", "facts"}:
        raise BadJob("last must be what read() or again() returned")
    answers = dict(last["answers"])
    for kind, said in notes.items():
        if said:
            step(kind, n)
            answers[kind] = (call or ask)(bid, [{"role": "user", "content": llm_spec.prompt_retry(text, answers[kind], said, kind=kind)}])
    return _settle(text, bid, answers, n, tries, call or ask, step)
