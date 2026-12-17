"""Fabric bending calibration CLI (simulation only, nothing built).

  python tools/fabric_calib.py rigidity --c 0.05 --mass 0.9          # bending length [m] + areal mass -> G
  python tools/fabric_calib.py astm --overhang 0.10 --mass 0.9       # ASTM D1388 option A reading -> c, G
  python tools/fabric_calib.py fit --c 0.05 --mass 0.9 --h 0.012 --dt 0.0020833 --iters 4
  python tools/fabric_calib.py table --out docs/benchmarks/fabric_calib_table.json

`fit` prints the factor s: pass G_in = s * G to fabric_calib.QuadraticBending at those (h, dt, iters).
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from phlasma.garment import fabric_calib as fc  # noqa: E402


def cmd_rigidity(a):
    G = fc.flexural_rigidity(a.c, a.mass)
    print(json.dumps(dict(c_m=a.c, areal_mass_kg_m2=a.mass, G_Nm=G, G_mNcm=G * 1e5,
                          tip_drop_at_L_2c_m=fc.tip_drop(G, a.mass, 2 * a.c)), indent=1))


def cmd_astm(a):
    c = a.overhang * fc.bending_length_ratio(41.5)
    cmd_rigidity(argparse.Namespace(c=c, mass=a.mass))


def cmd_fit(a):
    G = fc.flexural_rigidity(a.c, a.mass)
    f = fc.fit_bending_scale(G, a.mass, L=2 * a.c, h=a.h, dt=a.dt, iters=a.iters)
    print(json.dumps(f, indent=1))


def cmd_table(a):
    rows = []
    t0 = time.time()
    settings = [(0.012, 1 / 480, 4), (0.006, 1 / 480, 4), (0.010, 1 / 1440, 4)]
    for c in (0.03, 0.05, 0.07):
        G = fc.flexural_rigidity(c, a.mass)
        L = 2 * c
        st = fc.static_cantilever(G, L=L, h=0.005, areal_mass=a.mass)["tip_drop"]
        for h, dt, it in settings:
            f = fc.fit_bending_scale(G, a.mass, L=L, h=h, dt=dt, iters=it)
            rows.append(dict(c_m=c, G_Nm=G, L_m=L, elastica_drop_m=f["target"], static_model_drop_m=st, h_m=h, unreachable=f["unreachable"],
                             dt_s=dt, iters=it, uncalibrated_drop_m=f["history"][0]["tip_drop"], scale=f["scale"],
                             calibrated_drop_m=f["drop"], rel_err=f["rel_err"], runs=len(f["history"])))
            print(json.dumps(rows[-1]), flush=True)
    cross = [dict(bend_alpha=al, tip_drop_m=fc.virtual_cantilever(al, L=0.05)["tip_drop"], L_m=0.05)
             for al in (1e-9, 1e-6, 1e-3, 1e-1)]
    out = dict(areal_mass_kg_m2=a.mass, rows=rows, cross_spring=cross, seconds=time.time() - t0)
    if a.out:
        with open(a.out, "w") as fh:
            json.dump(out, fh, indent=1)
    print(json.dumps(cross))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    r = s.add_parser("rigidity")
    r.add_argument("--c", type=float, required=True, help="bending length [m]")
    r.add_argument("--mass", type=float, required=True, help="areal mass [kg/m^2]")
    r = s.add_parser("astm")
    r.add_argument("--overhang", type=float, required=True, help="overhang at the 41.5 deg plane [m]")
    r.add_argument("--mass", type=float, required=True)
    r = s.add_parser("fit")
    r.add_argument("--c", type=float, required=True)
    r.add_argument("--mass", type=float, required=True)
    r.add_argument("--h", type=float, default=0.012)
    r.add_argument("--dt", type=float, default=1 / 480)
    r.add_argument("--iters", type=int, default=4)
    r = s.add_parser("table")
    r.add_argument("--mass", type=float, default=0.9)
    r.add_argument("--out", default="")
    a = p.parse_args(argv)
    dict(rigidity=cmd_rigidity, astm=cmd_astm, fit=cmd_fit, table=cmd_table)[a.cmd](a)


if __name__ == "__main__":
    main()
