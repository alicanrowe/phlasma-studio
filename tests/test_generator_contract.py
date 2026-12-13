"""The generator contract (phlasma/cad/generator_contract.py): refuse loudly or return a part that passes its own record; every generator registered."""
import inspect
import os

import pytest

from phlasma.cad import generator_contract as GC, verbs as VB

# verbs whose summary has a "verified" key but that are not requirements-to-part generators (they take a finished design as input)
NOT_GENERATORS = {"flat_guide": "builds a wedge from a chisel size, no pick among alternatives", "what_if": "re-runs verify on changed manifests", "verify": "is the judge itself",
                  "optimize": "patches an existing manifest", "optimize_free": "searches an existing design", "cut_nest": "nests given outlines"}


def test_every_generator_is_registered_in_the_contract():
    missing = []
    for verb, fn in VB.VERBS.items():
        try:
            src = inspect.getsource(inspect.getmodule(fn))
        except (TypeError, OSError):
            continue
        writes_summary = '"verified":' in src and f'"{verb}.json"' in src
        if writes_summary and verb not in GC.GRIDS and verb not in NOT_GENERATORS:
            missing.append(verb)
    assert not missing, f"generators not in generator_contract.GRIDS (add a base requirement and a grid): {missing}"


@pytest.mark.parametrize("verb", [v for v in GC.GRIDS if v not in GC.SLOW])
def test_generator_never_returns_a_part_that_fails_its_own_record(verb):
    cases = GC.corners(verb)[:2] if not os.environ.get("PHLASMA_SLOW_TESTS") else GC.corners(verb)
    bad = []
    for req in cases:
        kind, detail = GC.run_case(verb, req)
        if kind not in ("verified", "refused"):
            bad.append((req, kind, detail))
    assert not bad, bad
