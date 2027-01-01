"""Read a part request with language models instead of the built-in parser. This is the only place where phlasma/request meets a model; the library never calls one.

    python tools/request_llm.py "an L bracket that ..." --backend claude --out job.json
    python tools/request_llm.py "..." --prompt spec          print the message for the first reader (or: facts, for the second), call nothing, paste it anywhere
    python tools/request_llm.py "..." --answer spec.json --facts facts.json --out job.json       check answers you already have; what is wrong is printed, one sentence a line
    phlasma cad make job.json                                 build it

Two separate conversations read the request: one writes the spec, the other lists the facts the finished part must meet and never sees the spec. An answer with a slip gets the reasons and at most two
more tries. Backends, addresses and keys are the router's (phlasma/router/config.py). The request text goes to the backend you name. There is no default backend; llm_spec.accept() checks every answer."""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from phlasma.request import llm_spec          # noqa: E402


def ask(bid, messages):
    from phlasma.router import backends as B
    from phlasma.router.config import Config
    conf = Config()
    all_ = conf.load()["backends"]
    if bid not in all_:
        raise SystemExit(f"no backend {bid!r}; the router knows {', '.join(sorted(all_))}")
    b, key = all_[bid], conf.key(all_[bid].get("key"))
    ok, why = B.ready(bid, b, key)
    if not ok:
        raise SystemExit(f"backend {bid} is not ready: {why}")
    try:
        return "".join(v for k, v in B.STREAMS[b["kind"]](b, key, None, messages) if k == "d")
    except B.BackendError as e:
        raise SystemExit(f"backend {bid}: {e}") from None


TRIES = 3          # CONTRACT.md section 6: a first answer and at most two retries


def read(text, bid, tries=TRIES, call=ask):
    """both readings, each its own conversation; only the one with a slip is asked again. A refusal because of the request itself is final"""
    spec = call(bid, [{"role": "user", "content": llm_spec.prompt_spec(text)}])
    facts = call(bid, [{"role": "user", "content": llm_spec.prompt_facts(text)}])
    for n in range(1, tries + 1):
        res = llm_spec.accept(spec, text, facts)
        if res["job"]:
            res["job"]["try"] = n
        if n == tries or not res["feedback"] and not res["feedback_facts"]:
            return res
        if res["feedback"]:
            spec = call(bid, [{"role": "user", "content": llm_spec.prompt_retry(text, spec, res["feedback"] + res["doubts"])}])
        if res["feedback_facts"]:
            facts = call(bid, [{"role": "user", "content": llm_spec.prompt_retry(text, facts, res["feedback_facts"], kind="facts")}])


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("text")
    a.add_argument("--backend", help="a backend id of the router")
    a.add_argument("--prompt", nargs="?", const="spec", choices=("spec", "facts"), help="print one reader's message and stop")
    a.add_argument("--answer", help="file with the first reader's answer to check")
    a.add_argument("--facts", help="file with the second reader's answer, with --answer")
    a.add_argument("--out", help="write the job for `phlasma cad make` here")
    o = a.parse_args(argv)
    if o.prompt:
        print((llm_spec.prompt_spec if o.prompt == "spec" else llm_spec.prompt_facts)(o.text))
        return 0
    if o.answer:
        got = []
        for name in (o.answer, o.facts):
            if name:
                with open(name, encoding="utf-8") as f:
                    got.append(f.read())
        res = llm_spec.accept(got[0], o.text, *got[1:])
        if res["job"]:
            res["job"]["try"] = 1
    elif o.backend:
        res = read(o.text, o.backend)
    else:
        a.error("name a --backend, or use --prompt or --answer")
    for d in res["doubts"]:
        print(f"worth a look: {d}", file=sys.stderr)
    if res["refused"]:
        print("refused: " + "\n  ".join([*res["feedback"], *(f"facts: {f}" for f in res["feedback_facts"])] or [res["refused"]]), file=sys.stderr)
        return 1
    job = json.dumps(res["job"], indent=1)
    if o.out:
        with open(o.out, "w", encoding="utf-8") as f:
            f.write(job + "\n")
    else:
        print(job)
    return 0


if __name__ == "__main__":
    sys.exit(main())
