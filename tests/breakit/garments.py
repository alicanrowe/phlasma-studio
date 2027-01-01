"""Small synthetic garments for the garment lane (own patterns, no third-party data): a pullover with sleeves and a stand collar, a vest and a two-panel skirt.
Pattern units are mm in PHLASMA's own block: x from centre back (0) to centre front (570 = half girth), wearer's left positive, y up from the nape.
Each maker returns (job, spec). The spec is what was ASKED FOR; it travels in the job under "spec", which drape ignores today."""
import copy
import math
import os
import tempfile

import numpy as np

SIM = dict(h=0.035, render=False, mannequin_res=1.5, dt=1 / 480, sew_s=0.8, pose_s=0.2, settle_s=0.35, device="cpu", pose_from=60.0, pose_to=45.0)
COLLAR_H = 45.0
AH = -235.0           # armpit level, mm below the nape


def plen(P):
    P = np.array([p[:2] for p in P], float)
    return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())


def seam(a, la, b, lb, rev=True, a0=0.0, a1=1.0, b0=None, b1=None):
    if b0 is None:
        b0, b1 = (1.0, 0.0) if rev else (0.0, 1.0)
    return dict(a=a, la=la, a0=a0, a1=a1, b=b, lb=lb, b0=b0, b1=b1, kind="plain")


def mirror(pts):
    return [[-x, y, f] for x, y, f in pts]


def block(chest=1140.0, length=620.0):
    """back, front_L, front_R and the armhole length. Lines: back 0 hem, 1 side L, 2 armhole L, 3 shoulder L, 4 neck, 5 shoulder R, 6 armhole R, 7 side R;
    front 0 hem, 1 centre front, 2 neck, 3 shoulder, 4 armhole, 5 side."""
    C = chest / 2
    A, hem = C / 2, 0.0 - length
    # armhole: a smooth cubic (no turn over 25 deg, which PHLASMA treats as a corner), shoulder (185, 25) -> armpit (A, -200)
    t = np.linspace(0, 1, 13)[1:-1]
    q = [(185, 25), (165, -95), (175, AH), (A, AH)]
    B = np.c_[(1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3] @ np.array(q, float)
    arm = [[float(x), float(y), 1] for x, y in B]
    back = [[-A, hem, 0], [A, hem, 0], [A, AH, 0]] + arm[::-1] + [[185, 25, 0], [90, 60, 0], [40, 46, 1], [0, 42, 1], [-40, 46, 1], [-90, 60, 0], [-185, 25, 0]] + mirror(arm) + [[-A, AH, 0]]
    fl = [[A, hem, 0], [C, hem, 0], [C, -25, 0], [C - 35, -15, 1], [C - 62, 15, 1], [C - 90, 60, 0], [C - 185, 25, 0]] + [[C - x, y, 1] for x, y, _ in arm] + [[A, AH, 0]]
    ah = plen([[A, AH]] + arm[::-1] + [[185, 25]])
    return back, fl, ah


def sleeve(ah, length=560.0, bicep=480.0, cuff=300.0, ease=0.0):
    """One sleeve, x > 0 to the front. Lines: 0 cuff, 1 front underarm, 2 cap front half (armpit to crown), 3 cap back half, 4 back underarm. Cap halves = armhole * (1 + ease)."""
    b, want = bicep / 2, ah * (1 + ease)

    def cap(ch):
        t = np.linspace(0, 1, 7)
        return [[b * (1 - u), -ch * (1 - u) ** 1.0 + 18 * math.sin(2 * math.pi * (u - 0.5)), 1] for u in t]
    lo, hi = 20.0, 400.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if plen(cap(mid)) < want else (lo, mid)
    f = cap(lo)
    f[0][2] = f[-1][2] = 0
    bk = [[-x, y, q] for x, y, q in f[::-1]][1:]
    c = cuff / 2
    return [[-c, -length, 0], [c, -length, 0]] + f + bk


def collar(back, fl, height=COLLAR_H):
    """Stand collar strip: line 0 neck edge (x from -n to n), 1 end, 2 top, 3 end. Returns points and the fractions of the neck edge that meet front_R | back | front_L."""
    nb, nf = plen([[90, 60], [40, 46], [0, 42], [-40, 46], [-90, 60]]), plen(fl[2:6])
    n = nb / 2 + nf
    return [[-n, 0, 0], [n, 0, 0], [n, height, 0], [-n, height, 0]], nf / (2 * n), 1 - nf / (2 * n)


def top(chest=1140.0, length=620.0, sleeves=True, with_collar=True, sleeve_len=560.0, ease=0.0, collar_h=COLLAR_H, collar_base="collar_stand"):
    back, fl, ah = block(chest, length)
    P = [dict(name="back", base="back", points=back), dict(name="front_L", base="front", side="L", points=fl), dict(name="front_R", base="front", side="R", points=mirror(fl))]
    S = [seam(0, 1, 1, 5), seam(0, 7, 2, 5, False), seam(0, 3, 1, 3), seam(0, 5, 2, 3, False), seam(1, 1, 2, 1, False)]
    if sleeves:
        sl = sleeve(ah, sleeve_len, ease=ease)
        P += [dict(name="sleeve_L", base="sleeve", side="L", points=sl), dict(name="sleeve_R", base="sleeve", side="R", points=mirror(sl))]
        # sleeve lines 2 (front cap, armpit -> crown) and 3 (back cap, crown -> armpit); back armhole line 2 runs armpit -> shoulder, 6 shoulder -> armpit; front line 4 shoulder -> armpit
        S += [seam(3, 2, 1, 4), seam(3, 3, 0, 2), seam(3, 1, 3, 4), seam(4, 2, 2, 4), seam(4, 3, 0, 6, False), seam(4, 1, 4, 4)]
    if with_collar:
        cp, f1, f2 = collar(back, fl, collar_h)
        k = len(P)
        P.append(dict(name="collar", base=collar_base, points=cp))
        S += [seam(k, 0, 2, 2, a0=0.0, a1=f1, b0=0.0, b1=1.0), seam(k, 0, 0, 4, a0=f1, a1=f2, b0=1.0, b1=0.0), seam(k, 0, 1, 2, a0=f2, a1=1.0, b0=1.0, b1=0.0)]
    job = dict(patterns=P, seams=S, sim=dict(SIM))
    return job


def top_spec(chest=1140.0, length=620.0, sleeves=True, with_collar=True, sleeve_len=560.0, collar_h=COLLAR_H):
    back, fl, ah = block(chest, length)
    pcs = {"back": {}, "front_L": {"side": "L"}, "front_R": {"side": "R"}}
    sm = [["back", "front_L", "side L"], ["back", "front_R", "side R"], ["back", "front_L", "shoulder L"], ["back", "front_R", "shoulder R"], ["front_L", "front_R", "centre front"]]
    meas = {"back length": {"kind": "length", "piece": "back", "mm": length + 42, "tol_mm": 20}, "chest": {"kind": "girth", "pieces": ["back", "front_L", "front_R"], "at": 0.40, "mm": chest, "tol_mm": 30}}
    op = {"hem": {"pieces": ["back", "front_L", "front_R"], "at": "bottom", "mm": chest, "tol_mm": 30}}
    if sleeves:
        pcs.update(sleeve_L={"side": "L"}, sleeve_R={"side": "R"})
        for s in "LR":
            sm += [[f"sleeve_{s}", f"front_{s}", f"armhole front {s}"], [f"sleeve_{s}", "back", f"armhole back {s}"], [f"sleeve_{s}", f"sleeve_{s}", f"underarm {s}"]]
            meas[f"sleeve {s}"] = {"kind": "length", "piece": f"sleeve_{s}", "mm": sleeve_len, "tol_mm": 20}
            op[f"cuff {s}"] = {"pieces": [f"sleeve_{s}"], "mm": 300, "tol_mm": 15}
    if with_collar:
        pcs["collar"] = {}
        sm += [["collar", "front_R", "neck R"], ["collar", "back", "neck back"], ["collar", "front_L", "neck L"]]
        meas["collar height"] = {"kind": "length", "piece": "collar", "mm": collar_h, "tol_mm": 5}
    return dict(pieces=pcs, seams=sm, openings=op, measurements=meas, fabric={"density": 0.95}, zone_mm={"top": [1480, 1640], "bottom": [1535 - length - 60, 1535 - length + 60]},
                **({"collar": {"piece": "collar", "type": "stand"}} if with_collar else {"collar": None}))


def skirt(waist=960.0, hem=1240.0, length=500.0, pin=True):
    """Two panels hung from a pinned waistband at z about 1.10 m. Lines: 0 hem, 1 side L, 2 waist, 3 side R."""
    w, h, t = waist / 4, hem / 4, -435.0
    half = [[-h, t - length, 0], [h, t - length, 0], [w, t, 0], [-w, t, 0]]
    fr = [[570 - x, y, f] for x, y, f in half]
    P = [dict(name="back", base="back", points=half), dict(name="front", base="front", points=fr)]
    # the front panel straddles centre front (x 570): its left side seam is at the smaller x
    S = [seam(0, 1, 1, 1, False), seam(0, 3, 1, 3, False)]
    if pin:
        w0, band = waist / 4, 40.0
        bb = [[-w0, t, 0], [w0, t, 0], [w0, t + band, 0], [-w0, t + band, 0]]
        bf = [[570 - x, y, f] for x, y, f in bb]
        P += [dict(name="band_back", base="back", points=bb, pin=True), dict(name="band_front", base="front", points=bf, pin=True)]
        S += [seam(0, 2, 2, 0), seam(1, 2, 3, 0), seam(2, 1, 3, 1, False), seam(2, 3, 3, 3, False)]
    return dict(patterns=P, seams=S, sim=dict(SIM))


def skirt_spec(waist=960.0, hem=1240.0, length=500.0):
    pcs = {"back": {}, "front": {}, "band_back": {}, "band_front": {}}
    sm = [["back", "front", "side L"], ["back", "front", "side R"], ["back", "band_back", "waist back"], ["front", "band_front", "waist front"], ["band_back", "band_front", "band L"], ["band_back", "band_front", "band R"]]
    return dict(pieces=pcs, seams=sm, openings={"hem": {"pieces": ["back", "front"], "at": "bottom", "mm": hem, "tol_mm": 30}, "waist": {"pieces": ["band_back", "band_front"], "at": "top", "mm": waist, "tol_mm": 30}},
                measurements={"back length": {"kind": "length", "piece": "back", "mm": length, "tol_mm": 20}}, fabric={"density": 0.95}, collar=None,
                zone_mm={"top": [1100, 1180], "bottom": [1100 - length - 60, 1100 - length + 60]})


_RUNS = {}


def drape(job, spec=None, key=None, **sim):
    """Run the real verb through run_verb. Returns (run, out dir). `key` caches a run within one process."""
    if key in _RUNS and key is not None:
        return _RUNS[key]
    from phlasma.core.jobs import run_verb
    from phlasma.garment import VERBS
    j = copy.deepcopy(job)
    j["sim"].update(sim)
    if spec is not None:
        j["spec"] = spec
    out = tempfile.mkdtemp(prefix="breakit_garment_")
    r = run_verb("garment", "drape", VERBS["drape"], j, out, echo=False)
    if key is not None:
        _RUNS[key] = (r, out)
    return r, out


def state(out):
    z = np.load(os.path.join(out, "garment_state.npz"))
    return {k: z[k] for k in z.files}


def verdict(r):
    """PHLASMA's own word. An error whose message names the problem (ValueError, RuntimeError) counts as a refusal; any other error is a crash."""
    c = r.get("checks") or {}
    d = " ".join(f"{k}={v.get('p95_mm', v.get('p95_pct', v.get('pct')))}/{v.get('max_mm', v.get('max_pct'))}" for k, v in c.items())
    if r["status"] == "ok":
        return "pass", d
    if r["status"] == "check_failed":
        return "fail", ",".join(r["failed_checks"]) + " " + d
    if r["status"] == "not_fully_checked":
        return "fail", "not fully checked: " + ",".join(r["must_state"]) + " " + d
    if r["status"] == "bad_job" or r["error"].startswith(("ValueError", "RuntimeError")):
        return "refused", r["error"]
    raise RuntimeError(r["error"])
