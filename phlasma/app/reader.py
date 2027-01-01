"""An optional outside reader for requests the built-in one can't read: a local command that takes a prompt on its standard input and prints the answer, named in
$PHLASMA_READER (for example `claude -p`). Off unless that is set. Nothing else here calls a language model, and what it answers is only ever a reading of the words:
phlasma/request/llm_spec.accept checks it against them, and the part is designed and checked by the same code as any other.

Two calls that know nothing of each other: one writes the spec, the other lists what must be true of the finished part. An answer with a slip gets the reasons and up to two more tries."""
import os
import shlex
import subprocess
import tempfile

ENV = "PHLASMA_READER"
TIMEOUT_S = 240          # one answer. MY CHOICE
TRIES = 3                # phlasma/request/CONTRACT.md section 6: a first answer and at most two retries
SAYS = "A language model read your words, because the built-in reader couldn\u2019t. A second reading, which never saw the first, is checked against the finished part."


class ReaderError(Exception):
    pass


def command():
    """the reader's command as a list, or [] when there is none"""
    try:
        return shlex.split(os.environ.get(ENV) or "", posix=os.name == "posix")
    except ValueError:
        return []


def ask(prompt):
    """one question, one answer, in a process of its own with an empty folder to stand in, so that it sees neither this run nor the other reading. No shell"""
    with tempfile.TemporaryDirectory(prefix="phlasma-reader-") as d:
        try:
            p = subprocess.run(command(), input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S, cwd=d)
        except subprocess.TimeoutExpired:
            raise ReaderError(f"The language model didn\u2019t answer within {TIMEOUT_S // 60} minutes.") from None
        except (OSError, ValueError):
            raise ReaderError(f"The program set in {ENV} couldn\u2019t be started.") from None
    if p.returncode or not p.stdout.strip():
        raise ReaderError("The language model gave no answer." if not p.returncode else "The language model\u2019s program stopped with an error.")
    return p.stdout


def read(text, call=ask):
    """a request -> parse's answer with `reader` (who read it, as a sentence), or a refusal that says what was wrong"""
    from ..request import llm_spec as L
    from . import make_spec, parse
    try:
        spec, facts = call(L.prompt_spec(text)), call(L.prompt_facts(text))
        for n in range(1, TRIES + 1):
            r = L.accept(spec, text, facts)
            if n == TRIES or not r["feedback"] and not r["feedback_facts"]:
                break
            if r["feedback"]:
                spec = call(L.prompt_retry(text, spec, r["feedback"] + r["doubts"]))
            if r["feedback_facts"]:
                facts = call(L.prompt_retry(text, facts, r["feedback_facts"], kind="facts"))
    except ReaderError as e:
        return {**parse._refuse(str(e), "make"), "reader": True}
    if r.get("refused") or not r.get("job") or r["feedback"] or r["feedback_facts"]:
        why = str(r.get("refused") or "")
        say = make_spec.plain(why.split("needs an answer: ")[-1] if "needs an answer: " in why else why.removeprefix("not supported: "))
        say = ("A language model read this too, and couldn\u2019t turn it into a part that can be made" + (f": {say}" if say else ". Its answer didn\u2019t match your words")).rstrip(".")
        return {**parse._refuse(say + ("" if say.endswith("?") else "."), "make"), "reader": True}
    return {**make_spec.reading(r, text), "reader": SAYS}
