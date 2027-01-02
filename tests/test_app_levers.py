"""The inputs a check says will move it do move it, the way it says: each is moved by a quarter on a clamp whose frame is held, and the engine's own rows are read again."""
import os
import re
import shutil
import tempfile

import pytest

from phlasma.app import checks, fixes, words
from phlasma.cad import design, optimize

JOB = {"opening_mm": 80.0, "throat_mm": 60.0, "force_n": 2000.0, "hand_torque_nm": 5.0, "n_frame": 2.0, "a_mm": [27.5, 27.5], "t_mm": [16, 16]}


def margins(job, monkeypatch):
    def rows(man, out):
        mech = design.build_design(fixes._read(os.path.join(out, man["design"])), man.get("params"))[0] if man.get("design") else None
        return {r["name"]: r["margin"] / (r["required"] or 1) for r in optimize.evaluate(man, mech, set())}
    monkeypatch.setattr(fixes, "_rows", rows)
    d = tempfile.mkdtemp()
    try:
        with fixes.Quick("clamp") as q:
            q.fn({**job, "_dir": d}, d, lambda *a, **k: None)
    except fixes._Judged as e:
        return {next((n for rx, n, *_ in checks.ROWS["clamp"] if re.search(rx, k, re.I)), k): v for k, v in e.args[0].items()}
    finally:
        shutil.rmtree(d, ignore_errors=True)
    pytest.fail("the generator made no design")


@pytest.mark.parametrize("key", ["a_mm", "t_mm", "throat_mm", "force_n", "hand_torque_nm"])
def test_each_lever_moves_its_check_the_way_it_says(key, monkeypatch):
    base = margins(JOB, monkeypatch)
    v = JOB[key]
    moved = margins({**JOB, key: [round(v[0] * 2.5) / 2] * 2 if isinstance(v, list) else v * 1.25}, monkeypatch)
    seen = 0
    for (verb, name), levers in words.LEVERS.items():
        way = dict(levers).get(key)
        if verb == "clamp" and way and name in base and name in moved:
            seen += 1
            assert (moved[name] - base[name]) * way > 0, (name, base[name], moved[name])
    assert seen
