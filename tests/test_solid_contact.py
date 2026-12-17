"""Judge for phlasma.cad.solid_contact (simulation only, nothing built). Deterministic, CPU only.

1. Hertz line contact (plane strain), the frictionless NAFEMS cylinder-roller case: steel roller R 50 mm on an aluminium block,
   35 kN/mm. Targets: contact half-width 6.21 mm and peak pressure 3585 MPa, read 17 Dec 2026 in the COMSOL Application Gallery
   tutorial "Cylinder Roller Contact" (doc.comsol.com/6.4/doc/com.comsol.help.models.sme.cylinder_roller_contact/
   cylinder_roller_contact.html, PDF of 6.3), which cites A.W.A. Konter, "Advanced Finite Element Contact Benchmarks", NAFEMS 2006.
   That page does not print R, E or nu; R = 50 mm, E 210 / 70 GPa, nu 0.3 are MY INFERENCE: they reproduce both printed targets
   through the closed form b = sqrt(4 F R / (pi E*)), p0 = 2 F / (pi b), 1/E* = (1 - nu1^2)/E1 + (1 - nu2^2)/E2 (Johnson,
   Contact Mechanics 1985, as given at en.wikipedia.org/wiki/Contact_mechanics, read 17 Dec 2026). The test checks against the
   closed form computed from those inputs (6.2146 mm, 3585.4 MPa).
2. Two-block patch test: non-matching meshes, different materials, uniform pressure is transmitted exactly (< 1 %; measured 1e-9).
3. Max penetration below a stated tolerance; reactions balance the applied load to 1e-6 relative.
4. Blocks pulled apart: the gap opens and no tensile contact pressure appears."""
import math

import numpy as np
import pytest

pytest.importorskip("build123d")  # loads OCP before netgen (see solid_fea.mesh_geometry)
pytest.importorskip("netgen")
pytest.importorskip("skfem")

from phlasma.cad import solid_contact as SC  # noqa: E402

# ---------------------------------------------------------------- 1. Hertz cylinder
R, E1, E2, NU, FL, T = 50.0, 210e3, 70e3, 0.3, 35e3, 1.0   # see the module docstring for where each comes from
H_CONTACT = 0.25          # MY CHOICE: local mesh size along the contact zone (b / 25)
PEN_TOL = 0.02 * H_CONTACT  # MY CHOICE: pointwise penetration below 2 % of the contact mesh size (mortar enforces the weighted gap)


def hertz_ref():
    Es = 1 / ((1 - NU ** 2) / E1 + (1 - NU ** 2) / E2)
    b = math.sqrt(4 * FL * R / (math.pi * Es))
    return b, 2 * FL / (math.pi * b)


def roller_job(h=H_CONTACT, maxh=5.0):
    zf = [{"select": {"plane": "z", "at": 0.0}, "dofs": "z"}, {"select": {"plane": "z", "at": T}, "dofs": "z"},
          {"select": {"plane": "x", "at": 0.0}, "dofs": "x"}]  # plane strain (z fixed both faces) + symmetry at x = 0
    roller = {"name": "roller", "geometry": {"slab": {"circle": [0, R, R], "clip": [[0, 0], [R, R]], "thickness": T}}, "maxh_mm": maxh,
              "refine": [{"line": [[0, 0, 0], [12, 1.5, 0]], "h": h}], "E_mpa": E1, "nu": NU, "fixes": zf,
              "loads": [{"select": {"plane": "y", "at": R}, "force": [0, -FL / 2 * T, 0]}]}  # half the line load (symmetry)
    block = {"name": "block", "geometry": {"slab": {"rect": [[0, -100], [100, 0]], "thickness": T}}, "maxh_mm": 2 * maxh,
             "refine": [{"line": [[0, 0, 0], [12, 0, 0]], "h": h}], "E_mpa": E2, "nu": NU,
             "fixes": zf + [{"select": {"plane": "y", "at": -100.0}, "dofs": "y"}]}
    contacts = [{"slave": {"part": "roller", "select": {"box": [[0, -1, -1], [20, 5, 2]]}},
                 "master": {"part": "block", "select": {"plane": "y", "at": 0.0}}}]
    return [roller, block], contacts


@pytest.fixture(scope="module")
def roller():
    parts, con = roller_job()
    C, s = SC.run(parts, con)
    x, p = C.pressure()
    m = x[:, 2] < 1e-9
    o = np.argsort(x[m, 0])
    return C, s, x[m, 0][o], p[m][o]


def test_hertz_cylinder_peak_pressure_and_half_width(roller):
    C, s, xs, ps = roller
    b_ref, p0_ref = hertz_ref()
    assert abs(b_ref - 6.21) < 0.01 and abs(p0_ref - 3585) < 1  # the published targets
    assert abs(ps.max() / p0_ref - 1) < 0.01, (ps.max(), p0_ref)
    p0_fit, b_fit = SC.hertz_fit(xs, ps)
    assert abs(p0_fit / p0_ref - 1) < 0.01
    assert abs(b_fit / b_ref - 1) < 0.02, (b_fit, b_ref)
    last = np.nonzero(ps > 0)[0].max()
    assert xs[last] <= b_ref <= xs[last + 1], (xs[last], xs[last + 1], b_ref)  # the active-set edge brackets the Hertz edge
    assert s["label"] == "simulation only, nothing built"


def test_hertz_penetration_and_equilibrium(roller):
    C, s, xs, ps = roller
    assert s["max_penetration_mm"] < PEN_TOL, s["max_penetration_mm"]
    assert s["equilibrium_rel_error"] < 1e-6
    for p in s["parts"]:
        assert p["equilibrium_rel_error"] < 1e-6, p
        assert max(abs(f) for f in p["spring_force_n"]) == 0.0  # weak springs removed
    # the roller is held only by contact: the contact force carries the whole load
    assert abs(s["contacts"][0]["force_on_slave_n"][1] - FL / 2 * T) < 1e-6 * FL
    assert s["solver"]["springs_removed"]
    assert ps.min() >= 0.0


# ---------------------------------------------------------------- 2./3. patch test
P = 10.0  # MPa, MY CHOICE


def blocks(upper_loads, upper_fixes=None, gap=0.0):
    lower = {"name": "lower", "geometry": {"box": [[0, 0, 0], [10, 10, 5]]}, "maxh_mm": 2.5, "E_mpa": 200e3, "nu": 0.3,
             "fixes": [{"select": {"plane": "z", "at": 0.0}, "dofs": "z"}, {"select": {"plane": "x", "at": 0.0}, "dofs": "x"},
                       {"select": {"plane": "y", "at": 0.0}, "dofs": "y"}]}
    z0 = 5.0 + gap
    upper = {"name": "upper", "geometry": {"box": [[0, 0, z0], [10, 10, z0 + 5]]}, "maxh_mm": 1.7, "E_mpa": 70e3, "nu": 0.33,
             "fixes": upper_fixes or [{"select": {"plane": "x", "at": 0.0}, "dofs": "x"}, {"select": {"plane": "y", "at": 0.0}, "dofs": "y"}],
             "loads": upper_loads}
    return [lower, upper]


def test_patch_test_uniform_pressure_nonmatching():
    parts = blocks([{"select": {"plane": "z", "at": 10.0}, "pressure": P}])
    C, s = SC.run(parts, "auto")  # automatic pair detection; upper (finer) becomes the slave
    x, p = C.pressure()
    c = s["contacts"][0]
    assert c["slave"] == "upper" and c["master"] == "lower"
    assert np.abs(p / P - 1).max() < 0.01, (p.min(), p.max())
    assert abs(c["normal_force_n"] - P * 100.0) < 1e-6 * P * 100.0
    assert s["max_penetration_mm"] < 1e-9
    assert s["equilibrium_rel_error"] < 1e-6
    assert all(q["equilibrium_rel_error"] < 1e-6 for q in s["parts"])
    assert np.allclose(s["reaction_force_n"], [0, 0, P * 100.0], atol=1e-6 * P * 100.0)


# ---------------------------------------------------------------- 4. pulled apart
def test_gap_opens_without_tension():
    top_fix = [{"select": {"plane": "z", "at": 10.0}}]
    pull = blocks([{"select": {"plane": "z", "at": 5.0}, "force": [0, 0, 500.0]}], top_fix)    # pulls the upper face away
    C, s = SC.run(pull, [{"slave": {"part": "upper", "select": {"plane": "z", "at": 5.0}},
                          "master": {"part": "lower", "select": {"plane": "z", "at": 5.0}}}])
    x, p = C.pressure()
    assert np.all(p == 0.0)
    assert s["contacts"][0]["active_vertices"] == 0
    assert s["contacts"][0]["min_weighted_gap_ratio"] > 0
    assert s["equilibrium_rel_error"] < 1e-6
    push = blocks([{"select": {"plane": "z", "at": 5.0}, "force": [0, 0, -500.0]}], top_fix)  # same load reversed closes it
    C2, s2 = SC.run(push, [{"slave": {"part": "upper", "select": {"plane": "z", "at": 5.0}},
                            "master": {"part": "lower", "select": {"plane": "z", "at": 5.0}}}])
    x2, p2 = C2.pressure()
    assert p2.min() >= 0.0 and p2.max() > 0.0
    assert s2["max_penetration_mm"] < 1e-6
    assert s2["equilibrium_rel_error"] < 1e-6


def test_verb_writes_outputs(tmp_path):
    from phlasma.cad.solid_contact import solid_contact
    parts = blocks([{"select": {"plane": "z", "at": 10.0}, "pressure": P}])
    res = solid_contact({"parts": parts, "contacts": "auto"}, str(tmp_path), lambda *a, **k: None)
    assert all(c["pass"] for c in res["checks"].values()), res["checks"]
    assert abs(res["metrics"]["max_contact_pressure_mpa"] - P) < 1e-6 * P
