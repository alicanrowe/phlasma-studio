"""Read a part request with language models instead of the built-in parser, from the command line. phlasma/router/part_reader.py does the asking; phlasma/request never calls a model.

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
from phlasma.request import llm_spec
from phlasma.router.part_reader import NotReady, read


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
        try:
            res = read(o.text, o.backend)
        except NotReady as e:
            raise SystemExit(str(e)) from None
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
