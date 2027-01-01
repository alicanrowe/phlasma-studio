"""Read a part request with a language model instead of the built-in parser. This is the only place where phlasma/request meets a model; the library never calls one.

    python tools/request_llm.py "an L bracket that ..." --backend claude --out spec.json
    python tools/request_llm.py "..." --prompt               print the message, call nothing (paste it anywhere)
    python tools/request_llm.py "..." --answer answer.json   check an answer you already have
    phlasma cad make spec.json                               build it

Backends, addresses and keys are the router's (phlasma/router/config.py). The request text goes to the backend you name. There is no default backend, and the answer is checked by llm_spec.accept()."""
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


def read(text, bid, tries=2, call=ask):
    """one more try when the answer is not a valid spec, with the reason; a refusal because of the request itself is final"""
    msgs = [{"role": "user", "content": llm_spec.prompt(text)}]
    for _ in range(tries):
        answer = call(bid, msgs)
        res = llm_spec.accept(answer, text)
        if res["job"]:
            break
        msgs += [{"role": "assistant", "content": answer}, {"role": "user", "content": f"{res['refused']}. Send the corrected JSON object only. Do not hide a problem: what cannot be expressed goes in `unsupported`."}]
    return res


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("text")
    a.add_argument("--backend", help="a backend id of the router")
    a.add_argument("--prompt", action="store_true", help="print the message and stop")
    a.add_argument("--answer", help="file with a model's answer to check")
    a.add_argument("--out", help="write the job for `phlasma cad make` here")
    o = a.parse_args(argv)
    if o.prompt:
        print(llm_spec.prompt(o.text))
        return 0
    if o.answer:
        with open(o.answer, encoding="utf-8") as f:
            res = llm_spec.accept(f.read(), o.text)
    elif o.backend:
        res = read(o.text, o.backend)
    else:
        a.error("name a --backend, or use --prompt or --answer")
    if res["refused"]:
        print(f"refused: {res['refused']}", file=sys.stderr)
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
