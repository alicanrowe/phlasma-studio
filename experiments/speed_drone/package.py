"""Package a verified SWIFT run: STEP AP242 assembly (NX hand-off), evidence record + seal, renders on black.

  PYTHONPATH=. python3 experiments/speed_drone/package.py <run_dir> <out_dir> [step|evidence|render]
"""
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import warnings
warnings.filterwarnings("ignore")
import airframe as AF
import swift

MAT = {"frame": ("printed", (0.07, 0.075, 0.09)), "clear": ("", (0.12, 0.16, 0.2)), "bought": ("composite", (0.06, 0.06, 0.07))}


def parts_for(d):
    d, parts = AF.build(d)
    out = []
    for n, (shape, role, mat) in parts.items():
        m = {"printed" if mat == "pa-cf" else mat: 0}
        material = {"pa-cf": "printed", "aluminium": "aluminium", "polycarbonate": "", "carbon": "composite", "alu": "aluminium"}[mat]
        col = {"fuselage": (0.055, 0.06, 0.075), "canopy": (0.10, 0.14, 0.18), "gimbal": (0.62, 0.64, 0.68)}.get(n)
        if col is None:
            col = (0.14, 0.14, 0.15) if n.startswith("prop") else ((0.62, 0.64, 0.68) if n.startswith("nac") else (0.055, 0.06, 0.075))
        out.append({"name": n, "shape": shape, "M": np.eye(4), "material": material, "meta": {"role": role, "process": "printed" if mat == "pa-cf" else "bought"}, "color": col})
    return d, parts, out


def step(run_dir, out_dir):
    from phlasma.cad import nx
    fin = json.load(open(os.path.join(run_dir, "final.json")))
    d, parts, plist = parts_for(fin["design"])
    p = os.path.join(out_dir, "swift.step")
    m = mech_for(fin["design"])
    rep = nx.export_mech(m, p)
    chk = nx.check_step(p, nx.from_mech(m)[0])
    chk["mates"] = m.check_mates()
    chk["interference"] = m.interference()
    chk["joints"] = [(j.name, j.kind) for j in m.joints.values()]
    json.dump({"write": rep if isinstance(rep, dict) else str(rep), "check": chk}, open(os.path.join(out_dir, "step_check.json"), "w"), indent=1, default=str)
    return chk


def mech_for(d, fine=False):
    """the assembly with real joints: every prop spins on a continuous joint about its thrust axis, the gimbal pans, everything else is
    a fixed joint, with declared mates (must touch) and declared interference allowances (bonded joints)."""
    import math
    from build123d import Pos
    from phlasma.cad.mech import Mech, T
    d, parts = AF.build(d, hollow=True)
    m = Mech("swift")
    look = lambda n: (("wood", (0.16, 0.18, 0.22)) if n in ("fuselage",) or n.startswith("strut") else
                      ("metal", (0.10, 0.16, 0.22)) if n == "canopy" else ("metal", (0.62, 0.64, 0.68)) if n.startswith("nac") or n == "gimbal" else
                      ("metal", (0.14, 0.14, 0.15)))
    kw = dict(tol=0.04, ang=0.12) if fine else dict(tol=0.3, ang=0.35)
    m.add("fuselage", shape=parts["fuselage"][0], material="printed", look=look("fuselage"), **kw)
    for n in ("canopy",) + tuple(k for k in parts if k.startswith("strut") or k.startswith("nac")):
        m.add(n, shape=parts[n][0], material="" if n == "canopy" else ("printed" if n.startswith("strut") else "aluminium"), look=look(n), **kw)
        m.fixed(n + "_mount", "nac" + n[3:] if False else ("strut" + n[3:] if n.startswith("nac") else "fuselage"), n)
    # gimbal sphere in its own frame, panning about the vertical through its centre
    xs = d["L"] / 2 - 0.26 * d["L"]
    gc = (xs + d["gimbal_r"] * 1.15, 0.0, -2.0)
    from build123d import Sphere
    m.add("gimbal", shape=Sphere(d["gimbal_r"]), material="aluminium", role="bought", look=look("gimbal"), **kw)
    m.revolute("gimbal_pan", "fuselage", "gimbal", origin=T(*gc), axis=(0, 0, 1), limits=(-60.0, 60.0))
    R = AF.layout(d)
    ca = math.radians(d["cant"])
    ax = (math.sin(ca), 0.0, math.cos(ca))
    for k, (x, y, z) in R.items():
        hub = (x + ax[0] * 37.0, y + ax[1] * 37.0, z + ax[2] * 37.0)
        m.add("prop" + k, shape=AF.prop_solid(d["D_in"], d["pitch_in"]), material="composite", role="bought", look=look("prop"), **kw)
        m.revolute("spin" + k, "nac" + k, "prop" + k, origin=T(*hub, 0.0, d["cant"], 0.0), axis=(0, 0, 1))
    for k in R:
        m.allow("strut" + k, "fuselage", max_mm3=3e4, why="strut root bonded into the fuselage skin")
        m.allow("nac" + k, "strut" + k, max_mm3=3e4, why="nacelle bonded to the strut tip")
        m.mate("strut" + k, "fuselage", 0.5, "strut root meets the fuselage skin")
        m.mate("nac" + k, "strut" + k, 0.5, "nacelle meets the strut tip")
        m.mate("prop" + k, "nac" + k, 3.0, "prop hub seats on the motor bell at the nacelle nose")
    m.allow("canopy", "fuselage", max_mm3=2e3, why="bonded split at the canopy plane")
    m.mate("canopy", "fuselage", 0.5, "canopy bonded to the body at the split plane")
    m.allow("gimbal", "canopy", max_mm3=0.0, why="gimbal sphere sits free inside the canopy")
    return m


def render(run_dir, out_dir, spp=48, device=None, views=("a", "b")):
    from phlasma.cad import mech_render
    mech_render.TURN = np.eye(3)
    from phlasma.cad.mech_render import render as R
    fin = json.load(open(os.path.join(run_dir, "final.json")))
    m = mech_for(fin["design"], fine=True)
    frames = [({}, m.pose({}))]
    az = {"a": 38.0, "b": -130.0, "c": 90.0}
    for v in views:
        R(m, out_dir, frames=frames, n=1, size=(1600, 900), spp=spp, still=0, azimuth=az[v], orbit=0.0, elevation=14.0, height=470, accent=("gimbal",),
          device=device, name=f"swift_{v}")


def evidence(run_dir, out_dir, base):
    from phlasma.cad import evidence as Ev
    from phlasma.assure import seal as Sl
    fin = json.load(open(os.path.join(run_dir, "final.json")))
    mc, per = fin["monte_carlo"], fin["per_check"]
    reqs = []
    src = "experiments/speed_drone judge (BEMT prop + powertrain + drag + thermal + structure), Monte Carlo n=%d over %d stated assumptions, seed 7" % (mc["n"], len(__import__("judge").ASSUME))
    for k, v in per.items():
        r = dict(id=k, text=f"{k.replace('_', ' ')} {v['op']} {v['limit']:g} (P(pass) over assumptions = {v['p_pass']:.2f}); value shown is the pessimistic 10th/90th percentile, so a pass means P(pass) >= 0.9",
                 source="requirement" if k == "top_speed_kmh" else "engineering limit set before the search",
                 verify={"kind": "imported", "value": v["pessimistic"], "limit": v["limit"], "op": v["op"], "from": src})
        reqs.append(r)
    for text, why in (("Prop thrust and torque match a bench test of the real prop on the real motor", "no bench data; BEMT is uncalibrated"),
                      ("Drag area matches a wind-tunnel or coast-down measurement", "drag is flat-plate buildup + stated multiplier"),
                      ("Printed material allowables from coupons in the print orientation", "55 MPa is an assumption"),
                      ("Flight test at speed with telemetry", "nothing has flown; nothing ordered"),
                      ("Transonic prop behaviour above Mach 0.9", "wave-drag model is generic and unvalidated; throttle held under Mach 1.0 advancing")):
        reqs.append(dict(id=text[:40].lower().replace(" ", "_"), text=text, source="open item", verify={"kind": "none", "why": why}))
    job = {"design": {"name": "SWIFT speed quad (simulation)", "revision": "r1", "date": time.strftime("%Y-%m-%d")}, "data_class": "public-unclassified",
           "requirements": reqs, "inputs": [os.path.relpath(p, base) for p in (os.path.join(run_dir, "final.json"), os.path.join(HERE, "judge.py"), os.path.join(HERE, "prop.py"),
                                                                              os.path.join(HERE, "airframe.py"), os.path.join(HERE, "swift.py"), os.path.join(HERE, "final.py"))],
           "provenance": {"origin": "generated by PHLASMA from the sentence in README, public physics only, civilian platform", "code": "phlasma-studio experiments/speed_drone"}}
    rec = Ev.build(job, base=base)
    sealed = Sl.seal(rec, signer=None)
    json.dump(job, open(os.path.join(out_dir, "swift.evidence.job.json"), "w"), indent=1)
    json.dump(sealed, open(os.path.join(out_dir, "swift.sealed_record.json"), "w"), indent=1, default=float)
    return sealed["status"], sealed["counts"], sealed["seal"]["digest"]


if __name__ == "__main__":
    run_dir, out_dir = sys.argv[1], sys.argv[2]
    what = sys.argv[3] if len(sys.argv) > 3 else "step"
    os.makedirs(out_dir, exist_ok=True)
    if what == "step":
        print(step(run_dir, out_dir))
    elif what == "evidence":
        print(evidence(run_dir, out_dir, os.path.abspath(os.path.join(HERE, ".."))))
    elif what == "render":
        render(run_dir, out_dir, int(sys.argv[4]) if len(sys.argv) > 4 else 48, sys.argv[5] if len(sys.argv) > 5 else None)
