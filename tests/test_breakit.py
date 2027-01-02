"""Every adversarial case keeps its verdict: no bad part may pass. Cases still open are listed in tests/breakit/open.json with the reason and
run as xfail(strict), so a fix that closes one has to delete it from the list. Skips a lane whose optional packages are missing."""
import json
import os

import pytest

from tests.breakit import harness as H

OPEN = json.load(open(os.path.join(H.HERE, "open.json"))) if os.path.exists(os.path.join(H.HERE, "open.json")) else {}


def _params():
    out = []
    for n in H.lanes():
        try:
            cases = H.load([n])
        except ImportError as e:
            out.append(pytest.param(None, id=f"{n}-unavailable", marks=pytest.mark.skip(reason=str(e))))
            continue
        for c in cases:
            m = [pytest.mark.xfail(reason=OPEN[c.id], strict=True)] if c.id in OPEN else []
            out.append(pytest.param(c, id=c.id, marks=m))
    return out


@pytest.mark.parametrize("case", _params())
def test_case(case):
    r = H.score_one(case)
    assert r["result"] == "correct", json.dumps(r, default=str)          # as text: pytest cuts a dict short, and a failure seen once online is then lost
