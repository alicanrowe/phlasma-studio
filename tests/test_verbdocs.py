"""every cad verb has a description, and docs/VERBS.md is the current generated list."""
import os
from phlasma.cad import verbdocs

HERE = os.path.dirname(os.path.abspath(__file__))


def test_every_verb_has_a_description():
    missing = [n for n, m, d in verbdocs.rows() if not d]
    assert not missing, f"verbs with no docstring (function or module): {missing}"


def test_verbs_md_is_current():
    cur = open(os.path.join(HERE, "..", "docs", "VERBS.md")).read()
    assert cur == verbdocs.markdown(), "docs/VERBS.md is stale: run `PYTHONPATH=. python -m phlasma.cad.verbdocs > docs/VERBS.md`"
