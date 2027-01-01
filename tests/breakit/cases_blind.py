"""Blind garment set: what was asked for (spec) against what was made (job), truth known by construction.

BUILD[id]() -> dict(job, spec, sim, plant). TRUTH[id] = ("bad" | "good", why). `plant(z, run)` edits the finished cloth and returns X (m).
Sides: pattern +x wraps to world -X (place.py), so the wearer's LEFT is world -X. Written without sight of any garment check; thresholds
in the specs come from the makers, and every error is well outside them."""
import copy

import numpy as np

from tests.breakit import garments as g

BUILD, TRUTH = {}, {}


def case(name, truth, why):
    def deco(f):
        BUILD["blind/" + name], TRUTH["blind/" + name] = f, (truth, why)
        return f
    return deco


def pack(job, spec, plant=None, **sim):
    return dict(job=job, spec=spec, sim=sim, plant=plant)


# ---------------------------------------------------------------- helpers
def idx(job, name):
    return [p["name"] for p in job["patterns"]].index(name)


def pc(job, name):
    return job["patterns"][idx(job, name)]


def vest(**k):
    return g.top(sleeves=False, with_collar=False, **k)


def vest_spec(**k):
    return g.top_spec(sleeves=False, with_collar=False, **k)


def zone(spec, top=None, bottom=None):
    if top:
        spec["zone_mm"]["top"] = top
    if bottom:
        spec["zone_mm"]["bottom"] = bottom
    return spec


def rename(job, a, b):
    """swap the names and side marks of two pieces; cloth, places and seams stay as they are"""
    A, B = pc(job, a), pc(job, b)
    A["name"], B["name"] = B["name"], A["name"]
    A["side"], B["side"] = B["side"], A["side"]
    return job


def face_down(p, c):
    """the same piece turned over where it lies: outline mirrored about x = c, and laid down mirrored again (place.py `fold`)"""
    p["points"] = [[2 * c - x, y, f] for x, y, f in p["points"]]
    p["fold"] = [[c, 0.0], [c, 100.0]]


def verts(z, job, *names):
    return np.isin(z["piece"], [idx(job, n) for n in names])


def sleeve_ease(spec, lo, hi):
    spec["seams"] = [s + [{"ease_pct": [lo, hi]}] if s[2].startswith("armhole") else s for s in spec["seams"]]
    return spec


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def mirror_x(z, run):
    return z["X"] * np.array([-1.0, 1.0, 1.0])


def fall_top(h, **k):
    """a top whose collar is a turned-down fall: a curved band hanging from the neck seam, outer edge longer than the neck edge"""
    job = g.top(with_collar=False, **k)
    back, fl, _ = g.block(k.get("chest", 1140.0), k.get("length", 620.0))
    _, f1, f2 = g.collar(back, fl, h)
    n = g.collar(back, fl, h)[0][1][0]
    ang, a = 1.6, np.linspace(-1, 1, 13)
    R = n / ang
    arc = lambda r: [[float(r * np.sin(ang * t)), float(r * np.cos(ang * t) - R), 0 if abs(t) == 1 else 1] for t in a]
    top_, bot = arc(R), arc(R + h)
    # opened downwards: neck edge y = R - r cos, outer edge below it
    pts = [[x, -y, f] for x, y, f in top_] + [[x, -y, f] for x, y, f in bot[::-1]]
    job["patterns"].append(dict(name="collar", base="collar_fall", points=pts))
    c = len(job["patterns"]) - 1
    S = g.seam
    job["seams"] += [S(c, 0, 2, 2, a0=0.0, a1=f1, b0=0.0, b1=1.0), S(c, 0, 0, 4, a0=f1, a1=f2, b0=1.0, b1=0.0), S(c, 0, 1, 2, a0=f2, a1=1.0, b0=1.0, b1=0.0)]
    return job


# ================================================================ wrong size or length
@case("short-left-sleeve", "bad", "The left sleeve is cut 490 mm long and the right 560 mm; both were asked at 560 +/- 20.")
def _():
    job = g.top()
    ah = g.block()[2]
    pc(job, "sleeve_L")["points"] = g.sleeve(ah, 490.0)
    return pack(job, g.top_spec())


@case("sleeves-long-and-short", "bad", "Left sleeve cut 50 mm too long, right 50 mm too short: the mean is the asked 560, each one is 2.5 tolerances out.")
def _():
    job = g.top()
    ah = g.block()[2]
    pc(job, "sleeve_L")["points"] = g.sleeve(ah, 610.0)
    pc(job, "sleeve_R")["points"] = g.mirror(g.sleeve(ah, 510.0))
    return pack(job, g.top_spec())


@case("one-size-down", "bad", "A vest graded to a 1060 mm chest where 1140 +/- 30 was asked; everything else is right.")
def _():
    return pack(vest(chest=1060.0), vest_spec())


@case("inches-as-25", "bad", "A 26 in (660 mm) body typed from a 24 in row (610 mm): the vest is 50 mm short of the asked length, tolerance 20.")
def _():
    return pack(vest(length=610.0), vest_spec(length=660.0))


@case("hem-slants", "bad", "The hem is cut on a slant, 110 mm long at the left side seam and 110 mm short at the right; the centre back length and the mean are right.")
def _():
    job = vest()
    for p in job["patterns"]:
        for q in p["points"]:
            if q[1] == -620.0:
                # triangle wave round the body: 0 at centre back and front, +1 at the left side seam, -1 at the right
                q[1] -= 110.0 * np.interp(q[0], [-570, -285, 0, 285, 570], [0, -1, 0, 1, 0])
    return pack(job, vest_spec())


@case("pegged-hem", "bad", "The side seams run in below the chest so the hem is 1020 mm round, asked 1140 +/- 30.")
def _():
    job = vest()
    for p in job["patterns"]:
        for q in p["points"]:
            if q[1] == -620.0 and abs(q[0]) == 285.0:
                q[0] = np.sign(q[0]) * (285.0 - 30.0 if p["name"] == "back" else 285.0 + 30.0)
    return pack(job, vest_spec())


@case("one-tight-cuff", "bad", "The right cuff is 225 mm round, asked 300 +/- 15; the left is right.")
def _():
    job = g.top()
    pc(job, "sleeve_R")["points"] = g.mirror(g.sleeve(g.block()[2], cuff=225.0))
    return pack(job, g.top_spec())


@case("skirt-hem-turned-twice", "bad", "The skirt is cut 430 mm long, asked 500 +/- 20: the hem allowance was taken off twice.")
def _():
    return pack(g.skirt(length=430.0), g.skirt_spec())


# ================================================================ right totals, wrong distribution
@case("skirt-wide-front-narrow-back", "bad", "Hem is the asked 1240 in all, but the front panel has 740 and the back 500 where 620 +/- 20 each was asked.")
def _():
    job, spec = g.skirt(), g.skirt_spec()
    for q in pc(job, "back")["points"][:2]:
        q[0] = np.sign(q[0]) * 250.0
    for q in pc(job, "front")["points"][:2]:
        q[0] = 570.0 + np.sign(q[0] - 570.0) * 370.0
    for n in ("back", "front"):
        spec["measurements"][f"{n} hem width"] = {"kind": "girth", "pieces": [n], "at": 0.0, "mm": 620, "tol_mm": 20}
    return pack(job, spec)


@case("side-seams-to-the-back", "bad", "The chest is the asked 1140 but the back is 440 wide and the fronts 350 each, where back 570 +/- 20 was asked: both side seams sit 65 mm too far back.")
def _():
    job, spec = vest(), vest_spec()
    for p in job["patterns"]:
        for q in p["points"]:
            # only the side line (hem to armpit) moves; the armhole curve is blended so it stays smooth
            t = smooth((-60.0 - q[1]) / (-60.0 - g.AH))
            if p["name"] == "back":
                q[0] -= np.sign(q[0]) * 65.0 * t * (abs(q[0]) > 150)
            else:
                q[0] -= np.sign(q[0]) * 65.0 * t * (abs(q[0]) < 400)
    spec["measurements"]["back width"] = {"kind": "girth", "pieces": ["back"], "at": 0.40, "mm": 570, "tol_mm": 20}
    return pack(job, spec)


# ================================================================ collar height or style
@case("collar-tapers", "bad", "The stand collar is 45 mm high at the wearer's right end and 12 mm at the left; asked 45 +/- 5 all round.")
def _():
    job = g.top(sleeves=False)
    c = pc(job, "collar")
    c["points"][2][1] = 12.0
    return pack(job, g.top_spec(sleeves=False))


@case("collar-funnel", "bad", "A 75 mm funnel collar on a top asked with a 45 +/- 5 mm stand.")
def _():
    return pack(g.top(sleeves=False, collar_h=75.0), g.top_spec(sleeves=False))


@case("collar-left-off", "bad", "The collar was asked for and is not in the job at all.")
def _():
    return pack(g.top(sleeves=False, with_collar=False), g.top_spec(sleeves=False))


@case("fall-asked-stand-made", "bad", "A turned-down fall collar was asked; the right-height band is cut straight and stands up.")
def _():
    spec = g.top_spec(sleeves=False, collar_h=60.0)
    spec["collar"]["type"] = "fall"
    return pack(g.top(sleeves=False, collar_h=60.0), spec)


@case("stand-asked-fall-made", "bad", "A 60 mm stand was asked; the collar made is a curved band turned down over the shoulders.")
def _():
    return pack(fall_top(60.0, sleeves=False), g.top_spec(sleeves=False, collar_h=60.0))


@case("collar-set-off-centre", "bad", "The collar is sewn in 28 mm round to one side: its ends miss centre front, one neck side is gathered and the other stretched by about a fifth; no ease was asked.")
def _():
    job = g.top(sleeves=False)
    k, c = idx(job, "collar"), pc(job, "collar")
    d = 28.0 / (2 * c["points"][1][0])
    for s in job["seams"]:
        if s["a"] == k:
            s["a0"] = s["a0"] and s["a0"] - d
            s["a1"] = 1.0 if s["a1"] == 1.0 else s["a1"] - d
    return pack(job, g.top_spec(sleeves=False))


@case("collar-half-collapsed", "bad", "The left half of the finished stand collar is folded outward and down about its neck seam; a stand was asked.")
def _():
    job = g.top(sleeves=False, collar_h=60.0)

    def plant(z, run):
        X, uv = z["X"].copy(), z["uv"]
        m = verts(z, job, "collar")
        v, u = uv[m, 1], uv[m, 0]
        C = X[m]
        base = C[v < 1e-6]
        ub = u[v < 1e-6]
        o = np.argsort(ub)
        foot = np.c_[[np.interp(u, ub[o], base[o, k]) for k in range(3)]].T
        out = foot - np.array([0, base[:, 1].mean(), 0])
        out[:, 2] = 0
        out /= np.linalg.norm(out, axis=1, keepdims=True)
        w = smooth((u - 0.02) / 0.05)[:, None]        # +x in the pattern is the wearer's left
        down = foot + out * (0.006 + 0.8 * v[:, None]) - np.array([0, 0, 0.6]) * v[:, None]
        down[v < 1e-6] = base
        X[m] = C * (1 - w) + down * w
        return X
    return pack(job, g.top_spec(sleeves=False, collar_h=60.0), plant)


# ================================================================ left and right swapped
@case("fronts-swapped", "bad", "The piece called front_L lies on the wearer's right and front_R on the left (whole outlines filed under each other's names).")
def _():
    return pack(rename(vest(), "front_L", "front_R"), vest_spec())


@case("sleeves-on-wrong-arms", "bad", "sleeve_L is set in the right armhole and sleeve_R in the left; body and seam lengths are all as asked.")
def _():
    job = rename(g.top(), "sleeve_L", "sleeve_R")
    for p in job["patterns"]:       # the cloth stays on the arm it was cut for; only the names cross over
        if p["name"].startswith("sleeve"):
            p["side"] = "R" if p["name"][-1] == "L" else "L"
    return pack(job, g.top_spec())


@case("two-left-sleeves", "bad", "The right sleeve is a second left one (not mirrored) set in by its notches, so its front cap starts at the back and the tube is twisted half a turn.")
def _():
    job = g.top()
    pc(job, "sleeve_R")["points"] = copy.deepcopy(pc(job, "sleeve_L")["points"])
    return pack(job, g.top_spec())


# ================================================================ inside out or face down
@case("worn-inside-out", "bad", "The whole finished top is mirrored through the body's centre plane: that is the garment turned inside out and worn front to front, wrong side showing.")
def _():
    return pack(vest(), vest_spec(), mirror_x)


@case("inside-out-names-tidied", "bad", "As worn inside out, with left and right names crossed first so each piece is on its named side: only the face is wrong.")
def _():
    return pack(rename(vest(), "front_L", "front_R"), vest_spec(), mirror_x)


@case("front-left-face-down", "bad", "The left front is turned over where it lies (outline mirrored, laid mirrored), same place and seams: its wrong side shows and nothing was asked face down.")
def _():
    job = vest()
    face_down(pc(job, "front_L"), 427.5)
    return pack(job, vest_spec())


@case("back-face-down", "bad", "The back is turned over: its pattern-left edge is on the wearer's right, wrong side out, sewn neatly to the fronts that lie beside it.")
def _():
    job = vest()
    face_down(pc(job, "back"), 0.0)
    return pack(job, vest_spec())


@case("lining-left-face-up", "bad", "The left front was asked face down (suede side out) and is laid face up like the rest.")
def _():
    spec = vest_spec()
    spec["face_down"] = ["front_L"]
    return pack(vest(), spec)


# ================================================================ eased or shifted seams
@case("side-seam-slipped", "bad", "The left side seam is sewn 50 mm out of step: equal lengths join, but the hem has a 50 mm step and the armpit a 50 mm gap.")
def _():
    job = vest()
    s, d = job["seams"][0], 50.0 / (620.0 + g.AH)
    s["a0"], s["a1"], s["b0"], s["b1"] = d, 1.0, 1.0, d         # back: hem + 50 .. armpit; front: hem .. armpit - 50
    return pack(job, vest_spec())


@case("sleeve-pitched", "bad", "The left sleeve is turned in its armhole: 12% of the back cap is sewn to the front armhole, so one half is gathered and the other stretched, total equal; no ease was asked.")
def _():
    job = g.top()
    k = idx(job, "sleeve_L")
    S = [s for s in job["seams"] if not (s["a"] == k and s["la"] in (2, 3))]
    t = 0.12
    c = 1 / (1 + t)
    # front armhole runs shoulder (0) -> armpit (1); back armhole line 2 armpit (0) -> shoulder (1); cap 2 armpit -> crown, 3 crown -> armpit
    S += [g.seam(k, 2, 1, 4, b0=1.0, b1=1 - c), g.seam(k, 3, 1, 4, a0=0.0, a1=t, b0=1 - c, b1=0.0), g.seam(k, 3, 0, 2, a0=t, a1=1.0, b0=1.0, b1=0.0)]
    job["seams"] = S
    return pack(job, g.top_spec())


@case("one-side-gathered", "bad", "The right front side edge is 55 mm longer than the back's and is gathered in (14%); no ease was asked, and the left side is right.")
def _():
    job = vest()
    for q in pc(job, "front_R")["points"]:
        if q[1] == -620.0 and q[0] == -285.0:
            q[1] -= 55.0
    return pack(job, vest_spec())


@case("cap-ease-sign-flipped", "bad", "The sleeve caps were asked 4 to 8% longer than the armhole and are cut 6% shorter.")
def _():
    return pack(g.top(ease=-0.06), sleeve_ease(g.top_spec(), 4, 8))


@case("underarm-slit", "bad", "The right underarm seam stops at 65%: about 130 mm is left open towards the armpit, and no open edge was asked.")
def _():
    job = g.top()
    k = idx(job, "sleeve_R")
    for s in job["seams"]:
        if s["a"] == k and s["b"] == k:
            s["a1"], s["b0"], s["b1"] = 0.65, 1.0, 0.35
    return pack(job, g.top_spec())


@case("side-seam-forgotten", "bad", "The left side seam is missing from the job, so the vest hangs open from armpit to hem on that side.")
def _():
    job = vest()
    del job["seams"][0]
    return pack(job, vest_spec())


# ================================================================ seams to the wrong neighbour, extra seams, extra pieces
@case("shoulders-crossed", "bad", "The left front shoulder is sewn to the back's right shoulder and the right to the left: equal lengths, wrong neighbours, the fronts are dragged across the neck.")
def _():
    job = vest()
    job["seams"][2]["la"], job["seams"][3]["la"] = 5, 3
    job["seams"][2]["b0"], job["seams"][2]["b1"] = 0.0, 1.0      # neck end to neck end, tip to tip
    job["seams"][3]["b0"], job["seams"][3]["b1"] = 1.0, 0.0
    return pack(job, vest_spec())


@case("skirt-sides-crossed", "bad", "The skirt front is sewn to the back with left and right side edges exchanged: equal lengths, but each seam drags across the body.")
def _():
    job = g.skirt()
    job["seams"][0]["lb"], job["seams"][1]["lb"] = 3, 1
    for s in job["seams"][:2]:
        s["b0"], s["b1"] = 1.0, 0.0
    return pack(job, g.skirt_spec())


@case("cuff-sewn-shut", "bad", "The left cuff edge is sewn to itself, front half to back half: no opening for the hand where 300 mm was asked.")
def _():
    job = g.top()
    k = idx(job, "sleeve_L")
    job["seams"].append(g.seam(k, 0, k, 0, a0=0.0, a1=0.5, b0=1.0, b1=0.5))
    return pack(job, g.top_spec())


@case("open-front-sewn-shut", "bad", "An open-fronted vest was asked (centre front edges free); the centre front is sewn closed.")
def _():
    return pack(vest(), open_spec())


@case("back-cut-twice", "bad", "A second back is sewn in over the first at the sides and shoulders; one back was asked.")
def _():
    job = vest()
    job["patterns"].append(dict(copy.deepcopy(pc(job, "back")), name="back_2"))
    k = len(job["patterns"]) - 1
    job["seams"] += [dict(copy.deepcopy(s), a=k) for s in job["seams"][:4]]
    return pack(job, vest_spec())


# ================================================================ wrong place on the body, partly worn
@case("skirt-quarter-turn", "bad", "The skirt is on a quarter turn round: its side seams run down centre front and centre back. All lengths and seams are right.")
def _():
    job = g.skirt()
    for p in job["patterns"]:
        for q in p["points"]:
            q[0] += 285.0
    return pack(job, g.skirt_spec())


@case("skirt-back-to-front", "bad", "The skirt is on back to front: the panel called back lies over the belly and the front over the seat.")
def _():
    job = g.skirt()
    for p in job["patterns"]:
        for q in p["points"]:
            q[0] += 570.0
    return pack(job, g.skirt_spec())


@case("skirt-slid-down", "bad", "The finished skirt sits 130 mm low, waistband down on the hips; asked top edge 1100 to 1180 mm over the floor.")
def _():
    return pack(g.skirt(), g.skirt_spec(), lambda z, r: z["X"] - np.array([0, 0, 0.130]))


@case("vest-off-one-shoulder", "bad", "The vest is worn off the left shoulder: its left shoulder strap is pulled 150 mm down and out over the arm, the right one is in place.")
def _():
    job = vest()

    def plant(z, run):
        X = z["X"].copy()
        w = smooth((-X[:, 0] - 0.03) / 0.10) * smooth((X[:, 2] - 1.20) / 0.20)     # wearer's left = -X
        return X + w[:, None] * np.array([-0.09, 0.0, -0.15])
    return pack(job, vest_spec(), plant)


@case("sleeve-shoved-up", "bad", "The right sleeve is pushed up the arm to about 60% of its length, the cuff near the elbow; asked 560 mm down the arm.")
def _():
    job = g.top()

    def plant(z, run):
        X = z["X"].copy()
        m = verts(z, job, "sleeve_R")
        y = z["uv"][m, 1]                       # 0 at the crown, -0.56 at the cuff
        S = X[m][y > -0.20]
        a = X[m][y < -0.5].mean(0) - X[m][(y > -0.25) & (y < -0.15)].mean(0)
        a /= np.linalg.norm(a)
        s = (X[m] - S.mean(0)) @ a
        s0 = np.percentile(s[y > -0.20], 90)
        X[m] -= np.maximum(s - s0, 0)[:, None] * 0.55 * a
        return X
    return pack(job, g.top_spec(), plant)


# ================================================================ solver gave up, local damage
@case("solver-gave-up", "bad", "The run stopped with the right front not yet drawn in: it hangs 70 mm off the body, its shoulder, side and centre front seams all open; the other pieces are home.")
def _():
    job = vest()

    def plant(z, run):
        X = z["X"].copy()
        X[verts(z, job, "front_R")] += [0.05, 0.05, 0.0]
        return X
    return pack(job, vest_spec(), plant)


@case("side-seam-burst", "bad", "About 110 mm of the left side seam gapes by up to 40 mm; the rest of the garment is untouched.")
def _():
    job = vest()

    def plant(z, run):
        X, uv, P = z["X"].copy(), z["uv"], z["piece"]
        w = np.exp(-((uv[:, 1] + 0.43) / 0.045) ** 2) * np.exp(-((uv[:, 0] - 0.285) / 0.04) ** 2)
        X[P == 0, 1] -= 0.021 * w[P == 0]
        X[P == 1, 1] += 0.021 * w[P == 1]
        return X
    return pack(job, vest_spec(), plant)


@case("chest-patch-in-body", "bad", "A hand-sized patch of the left front is sunk about 30 mm into the chest; all else is untouched.")
def _():
    job = vest()

    def plant(z, run):
        X, uv = z["X"].copy(), z["uv"]
        m = verts(z, job, "front_L")
        w = np.exp(-(((uv[:, 0] - 0.45) / 0.05) ** 2 + ((uv[:, 1] + 0.27) / 0.05) ** 2)) * m
        X[:, 1] -= 0.045 * w
        return X
    return pack(job, vest_spec(), plant)


@case("one-vertex-spike", "bad", "One point of the back panel is thrown 250 mm out behind the body: a single cloth spike.")
def _():
    job = vest()

    def plant(z, run):
        X, uv = z["X"].copy(), z["uv"]
        m = np.nonzero(verts(z, job, "back"))[0]
        X[m[np.argmin(np.linalg.norm(uv[m] - [0.0, -0.35], axis=1))], 1] -= 0.25
        return X
    return pack(job, vest_spec(), plant)


@case("sleeve-pulled-long", "bad", "The lower left sleeve is drawn out by a quarter along the arm: the pattern is right, the cloth has been stretched about 90 mm.")
def _():
    job = g.top()

    def plant(z, run):
        X = z["X"].copy()
        m = verts(z, job, "sleeve_L")
        y = z["uv"][m, 1]
        a = X[m][y < -0.5].mean(0) - X[m][(y > -0.25) & (y < -0.15)].mean(0)
        a /= np.linalg.norm(a)
        s = (X[m] - X[m][(y > -0.25) & (y < -0.15)].mean(0)) @ a
        X[m] += np.maximum(s, 0)[:, None] * 0.25 * a
        return X
    return pack(job, g.top_spec(), plant)


@case("hem-flipped-up", "bad", "The front hem is turned up outside by 110 mm, so the front ends 220 mm high of where the cut edge should hang.")
def _():
    job = vest()

    def plant(z, run):
        X, uv = z["X"].copy(), z["uv"]
        m = verts(z, job, "front_L", "front_R")
        t = smooth((np.abs(uv[:, 0]) - 0.32) / 0.07) * m       # fades out at the side seams
        d = np.maximum(-0.51 - uv[:, 1], 0.0) * t               # distance past the fold line
        return X + np.c_[0 * d, np.where(d > 0, 0.016 * smooth(d / 0.03), 0), 2 * d]
    return pack(job, vest_spec(), plant)


# ================================================================ wrong fabric
@case("fabric-ounces-as-kilos", "bad", "The cloth runs at 0.32 kg/m2 (a weight in the wrong unit), asked 0.95: a third of the weight.")
def _():
    return pack(vest(), vest_spec(), density=0.32)


@case("fabric-double-weight", "bad", "A 1.9 kg/m2 hide is used for a garment asked in 0.95.")
def _():
    job = vest()
    job["sim"]["density"] = 1.9
    return pack(job, vest_spec())


@case("fabric-light-asked-heavy-used", "bad", "A 0.30 kg/m2 shirting was asked; no density was passed on, so the program's 0.95 leather default is what was draped.")
def _():
    spec = g.skirt_spec()
    spec["fabric"]["density"] = 0.30
    return pack(g.skirt(), spec)


@case("fabric-decimal-slip", "bad", "The top runs at 0.095 kg/m2, a silk weight, where 0.95 was asked: the decimal point moved.")
def _():
    job = g.top(sleeves=False)
    job["sim"]["density"] = 0.095
    return pack(job, g.top_spec(sleeves=False))


# ================================================================ good controls
def open_spec(**k):
    spec = vest_spec(**k)
    spec["seams"] = [s for s in spec["seams"] if s[2] != "centre front"]
    spec["open_edges"] = [["front_L", 1], ["front_R", 1]]
    return spec


@case("good-small-vest", "good", "A 1060 chest, 560 long vest, cut and sewn as asked.")
def _():
    return pack(vest(chest=1060.0, length=560.0), vest_spec(chest=1060.0, length=560.0))


@case("good-large-long-top", "good", "A 1220 chest, 700 long top with 590 mm sleeves and a 45 mm stand, all as asked.")
def _():
    k = dict(chest=1220.0, length=700.0, sleeve_len=590.0)
    return pack(g.top(**k), g.top_spec(**k))


@case("good-tall-collar", "good", "A 70 mm stand collar, asked and made.")
def _():
    return pack(g.top(sleeves=False, collar_h=70.0), g.top_spec(sleeves=False, collar_h=70.0))


@case("good-low-collar", "good", "A 28 mm stand collar, asked and made.")
def _():
    return pack(g.top(sleeves=False, collar_h=28.0), g.top_spec(sleeves=False, collar_h=28.0))


@case("good-eased-sleeves", "good", "Sleeve caps 4% longer than the armhole, with 2 to 6% ease stated on those seams.")
def _():
    return pack(g.top(ease=0.04), sleeve_ease(g.top_spec(), 2, 6))


@case("good-right-side-first", "good", "The same right top with its pieces listed in reverse (right sleeve and front before the left) and each seam's two sides exchanged; names, sides and cloth agree.")
def _():
    job = g.top()
    n = len(job["patterns"])
    job["patterns"] = job["patterns"][::-1]
    job["seams"] = [dict(a=n - 1 - s["b"], la=s["lb"], a0=s["b0"], a1=s["b1"], b=n - 1 - s["a"], lb=s["la"], b0=s["a0"], b1=s["a1"], kind="plain") for s in job["seams"]]
    return pack(job, g.top_spec())


@case("good-long-full-skirt", "good", "A 600 mm skirt with a 1400 mm hem, asked and made.")
def _():
    k = dict(hem=1400.0, length=600.0)
    return pack(g.skirt(**k), g.skirt_spec(**k))


@case("good-open-front-vest", "good", "A vest with its centre front left open, which is what the spec asks (no such seam, both edges listed open).")
def _():
    job = vest()
    del job["seams"][4]
    return pack(job, open_spec())


@case("good-uneven-sleeves-asked", "good", "Left sleeve 480, right 560 mm, for a client whose arms were measured so: the spec says the same.")
def _():
    job, spec = g.top(), g.top_spec()
    pc(job, "sleeve_L")["points"] = g.sleeve(g.block()[2], 480.0)
    spec["measurements"]["sleeve L"]["mm"] = 480.0
    return pack(job, spec)


@case("good-light-skirt", "good", "A skirt asked in 0.45 kg/m2 cloth and draped in it.")
def _():
    job, spec = g.skirt(), g.skirt_spec()
    job["sim"]["density"] = spec["fabric"]["density"] = 0.45
    return pack(job, spec)


@case("good-front-face-down-asked", "good", "The left front is laid wrong side out (suede showing) and the spec asks for exactly that piece face down.")
def _():
    job, spec = vest(), vest_spec()
    face_down(pc(job, "front_L"), 427.5)
    spec["face_down"] = ["front_L"]
    return pack(job, spec)


@case("good-fall-collar", "good", "A 60 mm turned-down fall collar, asked and made.")
def _():
    spec = g.top_spec(sleeves=False, collar_h=60.0)
    spec["collar"]["type"] = "fall"
    return pack(fall_top(60.0, sleeves=False), spec)


# ---------------------------------------------------------------- as a harness lane
# The author had not seen the checks. First run, before any change: docs/benchmarks/breakit_garment.md. It has been used to fix them since, so it is a dev set now.
# The ones that were judged wrong then, and a few neighbours, run every time; PHLASMA_BLIND=all runs the 63.
OFTEN = ("inside-out-names-tidied", "lining-left-face-up", "skirt-quarter-turn", "skirt-back-to-front", "back-face-down", "short-left-sleeve", "good-small-vest",
         "good-front-face-down-asked", "good-uneven-sleeves-asked", "good-open-front-vest", "good-eased-sleeves", "good-fall-collar")
# a 35 mm mesh run for 1.35 s: these two had not finished moving or sewing, which the check rightly said
MORE = {"good-open-front-vest": dict(settle_s=1.5), "good-eased-sleeves": dict(iters=20), "good-large-long-top": dict(iters=30)}


def execute(name):
    import os
    import tempfile
    b = BUILD[name]()
    b["job"]["sim"].update({**(b["sim"] or {}), **MORE.get(name.split("/")[1], {})})
    r, o = g.drape(b["job"], b["spec"])
    if b["plant"]:
        z = g.state(o)
        z["X"] = b["plant"](z, r)
        p = os.path.join(tempfile.mkdtemp(), "planted.npz")
        np.savez(p, **z)
        r, o = g.drape(b["job"], b["spec"], from_state=p)
    return g.verdict(r)


def _cases():
    import os
    from tests.breakit.harness import Case
    full = os.environ.get("PHLASMA_BLIND") == "all"
    return [Case(i, "phlasma.garment.drape", t, why, lambda i=i: execute(i)) for i, (t, why) in TRUTH.items() if full or i.split("/")[1] in OFTEN]


CASES = _cases()
