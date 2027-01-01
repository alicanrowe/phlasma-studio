"""Garment lane: wrong garments of known truth through PHLASMA's own drape verb (and phlasma.cad.shape). Truth is by construction: each case starts from a small
garment that drapes cleanly (garments.py) and plants ONE error. What was asked for travels in job["spec"]; drape reads no such key, so a case it accepts shows a
garment that differs from the request and still gets status ok. Planted-state cases use drape's public from_state option, so the checks run on exact positions."""
import copy
import os
import tempfile

import numpy as np
import skimage  # noqa: F401  (mannequin mesh)
import trimesh
import warp  # noqa: F401  ImportError here skips the lane

from . import garments as g
from .harness import Case

VEST = dict(sleeves=False, with_collar=False)
BUILD = {}   # id -> () -> dict(job, spec, sim, plant): shared with tools/bench_garment_truth.py
CASES = []


def vest(**k):
    return g.top(**VEST, **k), g.top_spec(**VEST)


def tp(**k):
    return g.top(**k), g.top_spec()


def sk(**k):
    j = g.skirt(**k)
    return j, g.skirt_spec()


BASE = {"vest": vest, "top": tp, "skirt": sk}


def base_run(name):
    j, s = BASE[name]()
    return g.drape(j, s, key="base_" + name)


def planted(name, fn):
    """PHLASMA's checks on the good drape `name` with its positions edited by fn(z, run)"""
    r0, o0 = base_run(name)
    z = g.state(o0)
    z["X"] = fn(z, r0)
    p = os.path.join(tempfile.mkdtemp(prefix="breakit_garment_"), "planted.npz")
    np.savez(p, **z)
    return p


def execute(cid, **extra):
    """Run one case through the verb. Returns (run, out dir, job, spec)."""
    b = BUILD[cid]()
    j = b["job"]
    j["sim"].update(b.get("sim") or {})
    sim = dict(extra)
    if b.get("plant"):
        sim["from_state"] = planted(*b["plant"])
    key = b.get("key") if not sim else None
    r, o = g.drape(j, b["spec"], key=key, **sim)
    return r, o, j, b["spec"]


def case(cid, truth, split, why, build, area="garment/drape"):
    cid = "garment/" + cid
    BUILD[cid] = build
    CASES.append(Case(cid, area, truth, why, lambda: g.verdict(execute(cid)[0]), split))


def B(js, key=None, plant=None, **sim):
    return dict(job=js[0], spec=js[1], sim=sim, key=key, plant=plant)


# ------------------------------------------------------------------------------------------------ job-level errors
def without_piece(j, name):
    k = [p["name"] for p in j["patterns"]].index(name)
    ren = lambda i: i - (i > k)
    j["patterns"].pop(k)
    j["seams"] = [dict(s, a=ren(s["a"]), b=ren(s["b"])) for s in j["seams"] if k not in (s["a"], s["b"])]
    return j


def scale(j, f):
    for p in j["patterns"]:
        p["points"] = [[x * f, y * f, q] for x, y, q in p["points"]]
    return j


def idx(j, name):
    return [p["name"] for p in j["patterns"]].index(name)


def find(j, a, b, k=0):
    ia, ib = idx(j, a), idx(j, b)
    return [s for s in j["seams"] if {s["a"], s["b"]} == {ia, ib}][k]


def missing_front():
    j, s = vest()
    return B((without_piece(j, "front_R"), s))


def lr_labels_swapped():
    j, s = vest()
    a, b = j["patterns"][1], j["patterns"][2]
    a["name"], b["name"], a["side"], b["side"] = b["name"], a["name"], b["side"], a["side"]
    return B((j, s))


def sleeve_upside_down():
    j, s = tp()
    L = idx(j, "sleeve_L")
    j["seams"] = [q for q in j["seams"] if L not in (q["a"], q["b"]) or q["a"] == q["b"]]
    # the cuff edge is sewn into the armhole (front half to the front, back half to the back); the cap is left as the opening
    j["seams"] += [g.seam(L, 0, 1, 4, a0=1.0, a1=0.5, b0=1.0, b1=0.0), g.seam(L, 0, 0, 2, a0=0.5, a1=0.0, b0=1.0, b1=0.0)]
    return B((j, s))


def panel_mirrored():
    j, s = vest()
    p = j["patterns"][1]
    xs = [q[0] for q in p["points"]]
    m = min(xs) + max(xs)
    p["points"] = [[m - x, y, f] for x, y, f in p["points"]]
    return B((j, s))


def notch_offset():
    j, s = vest()
    q = find(j, "back", "front_L")   # side seam, 385 mm: the front is sewn 10 % (38.5 mm) high, so both ends are left over
    q.update(a0=0.0, a1=0.9, b0=0.9, b1=0.0)
    return B((j, s))


def eased(j, s, frac):
    """the back is longer than the fronts by frac of the 385 mm side seam; the spec states no ease"""
    d = 385.0 * frac
    p = j["patterns"][0]
    p["points"] = [[x, y - d if y < -600 else y, f] for x, y, f in p["points"]]
    return j, s


def twisted_skirt():
    j, s = sk()
    q = j["seams"][0]
    q["b0"], q["b1"] = q["b1"], q["b0"]
    return B((j, s))


def whole_mirrored():
    j, s = vest()
    for p in j["patterns"]:
        p["points"] = g.mirror(p["points"])
    return B((j, s))


def fallen_skirt():
    j = g.skirt(waist=1300.0, hem=1400.0)
    for p in j["patterns"]:
        p.pop("pin", None)
    return B((j, g.skirt_spec(1300.0, 1400.0)), sew_s=0.8, pose_s=0.2, settle_s=0.8)


def no_seams():
    j, s = vest()
    j["seams"] = []
    return B((j, s))


# ------------------------------------------------------------------------------------------------ planted states
def torn(z, r):
    X, pr = z["X"].copy(), z["pairs"]
    k = np.arange(2, 2 + int(0.04 * len(pr)))    # 4 % of the sewn pairs, in a row down one side seam, opened by 60 mm
    v = pr[k, 0]
    X[v, 1] -= 0.06
    return X


def stabbed(z, r):
    """4 vertices of the back (under 0.5 % of all) pushed to the middle of the torso"""
    X = z["X"].copy()
    c = np.argsort(np.linalg.norm(X - np.array([0, -0.16, 1.2]), axis=1))[:4]
    X[c, 1] = 0.0
    return X


def one_nan(z, r):
    X = z["X"].copy()
    free = np.setdiff1d(np.arange(len(X)), z["pairs"].ravel())
    X[free[len(free) // 2]] = np.nan
    return X


def floated(z, r):
    return z["X"] + np.array([0.0, 0.9, 0.0])


def pulled_patch(z, r):
    """0.9 % of the vertices (one round patch of the back) lifted 120 mm off the cloth: a spike"""
    X = z["X"].copy()
    n = max(3, int(0.009 * len(X)))
    c = np.argsort(np.linalg.norm(X - np.array([0, -0.16, 1.1]), axis=1))[:n]
    X[c, 1] -= 0.12
    return X


def face_through_arm(z, r):
    """one triangle's corners set 60 mm round the right forearm axis: every vertex is outside the body, the face passes through the arm"""
    from phlasma.garment import mannequin as mq
    X, T, pid = z["X"].copy(), z["tris"], z["piece"]
    s = g.SIM
    J = mq.joints(s["pose_from"])
    S, E, W = (J[k] / 100.0 for k in ("shoulder_R", "elbow_R", "wrist_R"))
    a = np.radians(s["pose_from"] - s["pose_to"])
    R = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    E, W = S + R @ (E - S), S + R @ (W - S)
    ax = (W - E) / np.linalg.norm(W - E)
    u = np.cross(ax, [0, 1, 0]); u /= np.linalg.norm(u)
    v = np.cross(ax, u)
    sewn = np.isin(T, z["pairs"]).any(1)
    t = T[np.flatnonzero(~sewn & (pid[T[:, 0]] == 2))[0]]
    for k, q in enumerate(t):
        th = 2 * np.pi * k / 3
        X[q] = (E + W) / 2 + 0.06 * (np.cos(th) * u + np.sin(th) * v)
    return X


def short_seam_open(z, r):
    """the whole left neck seam of the collar open by 25 mm (one short seam, under 5 % of all sewn pairs)"""
    X, k = z["X"].copy(), 0
    for s in r["seams"]:
        n = max(s["na"], s["nb"])
        if s["a"] == "collar" and s["b"] == "front_L":
            X[z["pairs"][k:k + n, 0], 2] += 0.025
            assert n < 0.05 * len(z["pairs"])
        k += n
    return X


def hem_folded_up(z, r):
    """everything below z = 1.08 m reflected up: a flat turn-up with no stretch, no seam gap, and the hem 180 mm too high"""
    X = z["X"].copy()
    m = X[:, 2] < 1.08
    c = np.array([0.0, 0.0])
    X[m, 2] = 2 * 1.08 - X[m, 2]
    d = X[m, :2] - c
    X[m, :2] += 0.03 * d / np.linalg.norm(d, axis=1, keepdims=True)
    return X


def on_the_floor(z, r):
    X = z["X"] + np.array([0.9, 0.0, 0.0])
    X[:, 2] -= X[:, 2].min()
    return X


def collar_flopped(z, r):
    """the stand collar turned down outside the neckline: every collar vertex reflected through its seam level and set 15 mm further out. No edge changes length much"""
    X, k = z["X"].copy(), len(g.top()["patterns"]) - 1
    m = z["piece"] == k
    y = z["uv"][m, 1]
    sewn = np.intersect1d(np.flatnonzero(m), z["pairs"].ravel())
    P = X[m]
    d = P[:, None, :2] - X[sewn][None, :, :2]
    s = X[sewn][np.argmin(np.linalg.norm(d, axis=2), axis=1)]
    c = X[sewn, :2].mean(0)
    u = (P[:, :2] - c) / np.linalg.norm(P[:, :2] - c, axis=1, keepdims=True)
    f = y / y.max()
    P[:, 2] = np.where(f > 0, s[:, 2] - 0.9 * y, P[:, 2])
    P[:, :2] += u * (0.02 * f)[:, None]
    X[m] = P
    return X


# ------------------------------------------------------------------------------------------------ dev
case("vest-good", "good", "dev", "three panels, every seam equal in length, full sew/pose/settle", lambda: B(vest(), key="base_vest"))
case("top-good", "good", "dev", "sleeved pullover with a 45 mm stand collar, seams equal in length", lambda: B(tp(), key="base_top"))
case("skirt-good", "good", "dev", "two-panel skirt hung from a pinned band", lambda: B(sk(), key="base_skirt"))
case("restate-good", "good", "dev", "the good vest read back with from_state, unchanged", lambda: B(vest(), plant=("vest", lambda z, r: z["X"])))
case("missing-front", "bad", "dev", "front_R is not in the job although three panels were asked for", missing_front)
case("lr-labels-swapped", "bad", "dev", "the piece named and sided L lies on the wearer's right and the other way round", lr_labels_swapped)
case("sleeve-upside-down", "bad", "dev", "left sleeve sewn in by its cuff edge; its cap is the opening", sleeve_upside_down)
case("panel-mirrored", "bad", "dev", "front_L cut mirror-image, so its centre-front edge is sewn to the back", panel_mirrored)
case("notch-offset", "bad", "dev", "one side seam sewn 38.5 mm out of register, both ends left unsewn", notch_offset)
case("ease-5pct", "bad", "dev", "back side seams 5 % (19 mm) longer than the fronts with no ease asked for", lambda: B(eased(*vest(), 0.05)))
case("skirt-twisted", "bad", "dev", "one side seam sewn end for end: the skirt is a Moebius band", twisted_skirt)
case("hem-100-long", "bad", "dev", "vest cut 100 mm longer than asked", lambda: B((g.top(**VEST, length=720.0), g.top_spec(**VEST))))
case("collar-fall-for-stand", "bad", "dev", "a 90 mm turned-down collar where a 45 mm stand was asked for", lambda: B((g.top(collar_h=90.0, collar_base="collar_fall"), g.top_spec())))
case("three-sizes-up", "bad", "dev", "chest 1260 mm where 1140 was asked for", lambda: B((g.top(**VEST, chest=1260.0), g.top_spec(**VEST))))
case("whole-mirrored", "bad", "dev", "every piece cut face down (inside out): left front ends on the wearer's right", whole_mirrored)
case("cm-as-mm", "bad", "dev", "pattern drawn in cm, read as mm: a garment one tenth the size", lambda: B((scale(vest()[0], 0.1), vest()[1])))
case("density-10x", "bad", "dev", "9.5 kg/m2 simulated where the fabric asked for is 0.95", lambda: B(vest(), density=9.5))
case("stopped-moving", "bad", "dev", "run stopped while the arms are still swinging down and the cloth is falling", lambda: B(vest(), sew_s=0.8, pose_s=0.1, settle_s=0.0))
case("skirt-fell", "bad", "dev", "no pin and a 1300 mm waist: the skirt slides off the hips", fallen_skirt)
case("torn-4pct", "bad", "dev", "4 % of the sewn pairs open by 60 mm, next to each other", lambda: B(vest(), plant=("vest", torn)))
case("stabbed-body", "bad", "dev", "4 vertices in the middle of the torso, over 100 mm deep", lambda: B(tp(), plant=("top", stabbed)))
case("one-nan", "bad", "dev", "one vertex is NaN", lambda: B(vest(), plant=("vest", one_nan)))
case("zero-frames", "bad", "dev", "no step was simulated: flat pieces at their start positions", lambda: B(vest(), sew_s=0.0, pose_s=0.0, settle_s=0.0))
case("no-seams", "bad", "dev", "no seams at all: three loose panels", no_seams)
case("floating", "bad", "dev", "the garment hangs in the air 0.9 m in front of the body", lambda: B(vest(), plant=("vest", floated)))
case("spike", "bad", "dev", "a patch of the back pulled out 120 mm into a spike", lambda: B(vest(), plant=("vest", pulled_patch)))
case("collar-flopped", "bad", "dev", "the stand collar lies turned down on the coat: another collar type, every seam closed", lambda: B(tp(), plant=("top", collar_flopped)))

# ------------------------------------------------------------------------------------------------ held out
case("vest-plus-good", "good", "heldout", "the larger vest (1260 mm) that was asked for", lambda: B((g.top(**VEST, chest=1260.0), g.top_spec(**VEST, chest=1260.0))))
case("skirt-long-good", "good", "heldout", "a 650 mm skirt that was asked for", lambda: B((g.skirt(length=650.0), g.skirt_spec(length=650.0))))


def eased_top():
    s = g.top_spec()
    s["seams"] = [q + [{"ease_pct": [1.0, 4.0]}] if q[2].startswith("armhole") else q for q in s["seams"]]
    return B((g.top(ease=0.02), s))


case("cap-ease-good", "good", "heldout", "sleeve caps 2 % longer than the armhole, which the request states", eased_top)


def sleeves_swapped():
    j, s = tp()
    L, R = j["patterns"][3], j["patterns"][4]
    L["name"], R["name"], L["side"], R["side"] = R["name"], L["name"], R["side"], L["side"]
    return B((j, s))     # the piece called sleeve_R (side R) is sewn into the left armhole


def two_left_sleeves():
    j, s = tp()
    j["patterns"][4]["points"] = copy.deepcopy(j["patterns"][3]["points"])
    return B((j, s))


def cap_rotated():
    j, s = tp()
    L = idx(j, "sleeve_L")
    keep = [q for q in j["seams"] if not (q["a"] == L and q["b"] in (0, 1))]
    # the crown sits 20 % (64 mm) towards the back: the front cap runs over the shoulder seam into the back armhole, the back cap is sewn to what is left
    keep += [g.seam(L, 2, 1, 4, a0=0.0, a1=0.8, b0=0.8, b1=0.0), g.seam(L, 2, 0, 2, a0=0.8, a1=1.0, b0=1.0, b1=0.8), g.seam(L, 3, 0, 2, a0=0.0, a1=0.8, b0=0.8, b1=0.0)]
    return B((dict(j, seams=keep), s))


def underarm_twisted():
    j, s = tp()
    L = idx(j, "sleeve_L")
    for q in j["seams"]:
        if q["a"] == q["b"] == L:
            q["b0"], q["b1"] = q["b1"], q["b0"]
    return B((j, s))


def missing_sleeve():
    j, s = tp()
    return B((without_piece(j, "sleeve_L"), s))


def side_seam_forgotten():
    j, s = vest()
    j["seams"].pop(0)
    return B((j, s))


def extra_patch():
    j, s = vest()
    j["patterns"].append(dict(name="pocket", base="front", side="L", points=[[380, -480, 0], [500, -480, 0], [500, -340, 0], [380, -340, 0]]))
    return B((j, s))


def caught_falling():
    j = g.skirt(waist=1300.0, hem=1400.0)
    for p in j["patterns"]:
        p.pop("pin", None)
    return B((j, g.skirt_spec(1300.0, 1400.0)), sew_s=0.7, pose_s=0.0, settle_s=0.1)


case("sleeves-swapped", "bad", "heldout", "the right sleeve is sewn into the left armhole and the left into the right", sleeves_swapped)
case("two-left-sleeves", "bad", "heldout", "the right sleeve was cut from the left pattern", two_left_sleeves)
case("missing-sleeve", "bad", "heldout", "one sleeve of two", missing_sleeve)
case("cap-rotated", "bad", "heldout", "left sleeve turned 64 mm in its armhole", cap_rotated)
case("cap-ease-12pct", "bad", "heldout", "sleeve caps 12 % longer than the armhole with no ease asked for", lambda: B((g.top(ease=0.12), g.top_spec())))
case("underarm-twisted", "bad", "heldout", "left underarm seam sewn end for end", underarm_twisted)
case("sleeve-80-short", "bad", "heldout", "sleeves 480 mm where 560 was asked for", lambda: B((g.top(sleeve_len=480.0), g.top_spec())))
case("no-collar", "bad", "heldout", "collarless where a stand collar was asked for", lambda: B((g.top(with_collar=False), g.top_spec())))
case("three-sizes-down", "bad", "heldout", "chest 1020 mm where 1140 was asked for", lambda: B((g.top(**VEST, chest=1020.0), g.top_spec(**VEST))))
case("m-as-mm", "bad", "heldout", "pattern drawn in metres, read as mm: every edge is under the 2 mm the stretch check looks at", lambda: B((scale(vest()[0], 0.001), vest()[1])))
case("side-seam-forgotten", "bad", "heldout", "left side seam left out of the job", side_seam_forgotten)
case("extra-patch", "bad", "heldout", "a pocket nobody asked for, sewn to nothing", extra_patch)
case("caught-falling", "bad", "heldout", "an unsupported skirt in free slide when the run stops", caught_falling)
case("collar-seam-open", "bad", "heldout", "one whole short seam open by 25 mm", lambda: B(tp(), plant=("top", short_seam_open)))
case("face-through-arm", "bad", "heldout", "a cloth face passes through the forearm with all its vertices outside", lambda: B(vest(), plant=("vest", face_through_arm)))
case("hem-folded-up", "bad", "heldout", "the lower part is folded up on itself, hem far too high", lambda: B(vest(), plant=("vest", hem_folded_up)))
case("on-the-floor", "bad", "heldout", "the garment lies on the floor beside the body", lambda: B(vest(), plant=("vest", on_the_floor)))


# ------------------------------------------------------------------------------------------------ phlasma.cad.shape (surface roughness)
def shape_case(cid, truth, split, why, make):
    def run():
        from phlasma.cad.shape import shape_check
        d = tempfile.mkdtemp(prefix="breakit_garment_")
        make().export(os.path.join(d, "m.obj"))
        r = shape_check({"name": "s", "mesh": "m.obj"}, d)
        return ("pass" if r["pass"] else "fail"), f"r95={r['r95_mm']} edges={r['edges']}"
    CASES.append(Case("garment/" + cid, "cad/shape", truth, why, run, split))


def tube(R=60.0, n=48, m=12, h=8.0, wave=None):
    V = np.array([[(R + (wave(i, j) if wave else 0)) * np.cos(2 * np.pi * i / n), (R + (wave(i, j) if wave else 0)) * np.sin(2 * np.pi * i / n), j * h] for j in range(m + 1) for i in range(n)])
    F = [t for j in range(m) for i in range(n) for a, b, c, d in [(j * n + i, j * n + (i + 1) % n, (j + 1) * n + i, (j + 1) * n + (i + 1) % n)] for t in ((a, b, d), (a, d, c))]
    return trimesh.Trimesh(V, F, process=False)


def crumpled():
    return tube(wave=lambda i, j: 8.0 * (-1) ** (i + j))


def soup(quads=False):
    m = crumpled()
    F = np.asarray(m.faces)
    V = np.asarray(m.vertices)[F].reshape(-1, 3)
    V += np.repeat(np.random.default_rng(0).normal(0, 0.01, (len(F), 3)), 3, 0)   # faces no longer share corners
    return trimesh.Trimesh(V, np.arange(len(V)).reshape(-1, 3), process=False)


def tiles():
    """the crumpled tube cut into loose flat cards of two coplanar triangles"""
    m = crumpled()
    V, F = [], []
    for c, n in zip(m.triangles_center, m.face_normals):
        u = np.cross(n, [0.3, 0.5, 0.8]); u /= np.linalg.norm(u)
        w = np.cross(n, u)
        k = len(V)
        V += [c + 2 * (a * u + b * w) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        F += [[k, k + 1, k + 2], [k, k + 2, k + 3]]
    return trimesh.Trimesh(V, F, process=False)


shape_case("shape-smooth-tube-good", "good", "dev", "a plain 60 mm radius tube", tube)
shape_case("shape-crumpled", "bad", "dev", "a tube dented 8 mm at every other vertex", crumpled)
shape_case("shape-face-soup", "bad", "dev", "the same crumpled tube as loose triangles: no edge can be measured", soup)
shape_case("shape-loose-tiles", "bad", "heldout", "the crumpled tube as loose flat cards: only edges inside a card are measured", tiles)
shape_case("shape-sphere-good", "good", "heldout", "a smooth 80 mm sphere", lambda: trimesh.creation.icosphere(subdivisions=4, radius=80.0))
