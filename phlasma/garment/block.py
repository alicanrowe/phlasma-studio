"""Garments from measurements: verbs `vest` (sleeveless, zip front) and `skirt` (A-line, zip back).

  phlasma garment vest '{"chest_mm": 1000, "length_mm": 620}'      phlasma garment skirt '{"waist_mm": 760, "length_mm": 550}'

requirements -> body made to measure (form.py) -> drafted pieces (draft.py) -> sewn and draped (drape.py, the same solver and the same three
thresholds as every other garment job) -> checks measured on the draped cloth -> cut files. Simulation only, nothing built.

Outputs: <verb>.json (everything the window shows), pattern.dxf (1:1 mm; layers CUT, STITCH, FOLD, GRAIN, NOTCH, TEXT), pattern.svg (1:1 mm), garment.glb,
pattern.pdf (1:1 on A4 or letter sheets, and pattern-letter.pdf or pattern-a4.pdf on the other), pattern-large.pdf (1:1 on A0 or 36 x 48 in), todo.json (sewing order), buy.json, strain.f32, draped pieces, out/live/ (frames of the drape), state.npz (a changed measurement with the same cut starts from it, `_parent` in the job).

Numbers: garment leather 0.8 mm (sheep garment leathers are 0.64 to 0.96 mm: Memon 2021, Materials 14:4553, Table 3), 0.53 kg/m2 (the middle of 600 to 720
kg/m3, Compte 2022, JALCA 117:480, Table IV), bending measured on goat nappa (Phebe 2012; Memon's sheep reads 94 to 125, the same). It is not tooling hide:
that is about ten times stiffer and stands like a cone. Twill: 8 oz per square yard by definition = 271 g/m2, bending length 2.2 cm, which is ours."""
import json
import os
import time

import numpy as np

from ..core.jobs import BadJob
from . import draft
from . import form as F
from . import block_finish as Z
from . import block_pattern as BP
from . import block_print as PR
from . import block_skin as K
from .fabric_calib import PHEBE_2012

OZ_YD2 = 0.028349523125 / 0.9144 ** 2  # kg/m2 in one ounce per square yard, by definition
NAPPA_G = float(np.mean([g for _, _, g, _ in PHEBE_2012])) * 1e-6  # N m: 0.6 mm goat nappa, Phebe 2012, JALCA 107:78, Table I, six means of 96 to 124 mN mm
TWILL_C = 0.022  # bending length of a cotton twill, metres. Ours: no measured cloth behind it
TWILL_W = 8 * OZ_YD2
MATERIAL = {"leather": {"label": "leather, 0.8 mm", "t_mm": 0.8, "density": 0.53, "G": NAPPA_G, "rough": 0.5, "grain": "leather", "tile_mm": 84.0},
            "twill": {"label": "cotton twill, 8 oz", "t_mm": 0.6, "density": TWILL_W, "G": TWILL_W * 9.81 * TWILL_C ** 3, "rough": 0.9, "grain": "twill", "tile_mm": 30.0}}
COLOUR = {"black": [0.014, 0.013, 0.013], "oxblood": [0.085, 0.011, 0.013], "natural": [0.40, 0.21, 0.10], "brown": [0.085, 0.036, 0.018], "navy": [0.012, 0.018, 0.045], "stone": [0.42, 0.38, 0.31]}  # linear; the first three are drape.LEATHER_RGB
# usable rectangle of a hide: whole 58 x 72 in, half 33 x 72 in. Garrett Leather, "Average Dimensions of a Typical Cowhide",
# https://garrettleather.com/media/wysiwyg/cmspage/Hide-Sizes-Pdf-1.pdf (printed there as 150 x 180 cm and 80 x 180 cm)
HIDE_LENGTH = 1800.0
FIT_TOL = 20.0  # mm of girth: half the 4 cm step between sizes in EN 13402-3 (https://en.wikipedia.org/wiki/EN_13402)
LENGTH_TOL = 10.0  # ours
FLARE = 180.0  # mm added round the hem when nobody asked for a width. Ours
SIM = dict(h=0.012, dt=1 / 1440, iters=2, thick=0.002, sew_s=0.5, settle_s=0.5, settle_iters=3, settle_iters_end=6, settle_more_s=2.2, settle_damp=0.98 ** (1 / 3), seam_last=True, bend_release="settle", pose_s=0.0, pose_from=50.0, pose_to=50.0, render=False)  # short steps with few sweeps: the same work as 480 a second with three times the sweeps, and far less false stretch
SKIRT_SIM = dict(bend_release=None, h=0.014, dt=1 / 720, iters=4, sew_s=0.8, settle_s=1.2, settle_iters=6, settle_iters_end=6, settle_more_s=4.0, settle_damp=0.98)  # held by a whole waistband, not by two shoulder points: it has no such stretch to work out, and folds need time rather than sweeps
LIMITS = {"chest_mm": (760, 1400), "waist_mm": (560, 1360), "hip_mm": (760, 1520), "length_mm": (300, 1100), "ease_mm": (0, 300), "waist_ease_mm": (10, 80), "shoulder_mm": (340, 580), "neck_drop_mm": (70, 330), "flare_mm": (0, 1200), "allowance_mm": (0, 25), "width_mm": (500, 2000), "band_mm": (20, 70)}


def _read(job, key, default):
    v = job.get(key)
    v = default if v is None else v
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v):
        raise BadJob(f"{key} must be a number, got {v!r}")
    lo, hi = LIMITS[key]
    if not lo <= v <= hi:
        raise BadJob(f"{NAME[key]} of {v:g} mm is outside what this block drafts ({lo} to {hi} mm)")
    return float(v)


NAME = {"chest_mm": "A chest", "waist_mm": "A waist", "hip_mm": "A hip", "length_mm": "A length", "ease_mm": "An ease", "waist_ease_mm": "A waist ease", "shoulder_mm": "A shoulder width", "neck_drop_mm": "A neckline depth", "flare_mm": "An extra flare", "allowance_mm": "A seam allowance",
        "width_mm": "A hide or fabric width", "band_mm": "A waistband height"}


def _pick(job, key, table, default):
    v = job.get(key) or default
    if v not in table:
        raise BadJob(f"{key} must be one of {', '.join(table)}, got {v!r}")
    return v


FORMS = {"straight": "man", "curved": "woman"}  # job["form"]: the shape of the tailor's form. A chest measurement does not say which, so it is assumed and can be changed


def measure_vest(job):
    """job -> every measurement the vest needs, and where each one that was not given came from"""
    m, why = {}, {}
    m["chest"] = _read(job, "chest_mm", 1000)
    who = FORMS[_pick(job, "form", FORMS, "straight")]
    k = m["chest"] / F.TABLE["chest"][0][who == "man"]
    waist = _read(job, "waist_mm", float(np.clip(m["chest"] - 160.0, *LIMITS["waist_mm"])))
    drop = ("waist", m["chest"] - 120.0, "chest less 12 cm, the regular drop of EN 13402-3"), ("hip", m["chest"], "same as the chest, as an average man's is within 2 cm (FreeSewing size table)")
    if who == "woman":
        drop = ("waist", m["chest"] - 160.0, "chest less 16 cm, as EN 13402-3 pairs them"), ("hip", F.hip_for(waist, who), "the hip EN 13402-3 pairs with this waist")
    for key, val, src in (*drop,
                          ("shoulder", round(F.proportion("shoulderToShoulder", k, who)), f"scaled from an average {who}'s {F.TABLE['shoulderToShoulder'][0][who == 'man'] / 10:g} cm (FreeSewing size table)")):
        lo, hi = LIMITS[key + "_mm"]
        m[key] = _read(job, key + "_mm", float(np.clip(val, lo, hi)))
        if job.get(key + "_mm") is None:
            why[key + "_mm"] = src
    m["neck"], m["who"] = F.proportion("neck", k, who), who
    m["ease"] = _read(job, "ease_mm", 80)
    m["length"] = _read(job, "length_mm", 620)
    m["neckline"] = _pick(job, "neckline", ("v", "round"), "v")
    m["neck_drop"] = _read(job, "neck_drop_mm", 200 if m["neckline"] == "v" else 105)
    if m["waist"] > m["chest"] + m["ease"] - 20:
        raise BadJob("a vest this size would not close at the waist: the waist is larger than the chest and ease together. Give it more ease, or a larger chest")
    if m["hip"] > m["chest"] + 200:
        raise BadJob("the hips are more than 20 cm larger than the chest: this block has no hip panel for that")
    if m["shoulder"] > (m["chest"] + m["ease"]) / 2 - 40 or m["shoulder"] < 1.6 * m["neck"] / 4.8 * 2:
        raise BadJob(f"a {m['shoulder'] / 10:.0f} cm shoulder does not go with a {m['chest'] / 10:.0f} cm chest in this block")
    under = F.proportion("hpsToWaistBack", k, who) - 0.905 * F.proportion("waistToArmpit", k, who)
    if m["length"] < under + 70:
        raise BadJob(f"too short: the armhole alone runs {under / 10:.0f} cm down, so this vest needs at least {np.ceil((under + 70) / 10):.0f} cm of length")
    if m["neck_drop"] > m["length"] - 120:
        raise BadJob("the neckline would run almost to the hem")
    return m, why, {"chest": m["chest"], "waist": m["waist"], "hip": m["hip"], "who": who, "shoulder": m["shoulder"], "neck": m["neck"]}


def measure_skirt(job):
    m, why = {}, {}
    who = FORMS[_pick(job, "form", FORMS, "curved")]
    m["waist"] = _read(job, "waist_mm", 760)
    m["hip"] = _read(job, "hip_mm", F.hip_for(m["waist"], who))
    if job.get("hip_mm") is None:
        why["hip_mm"] = "the hip EN 13402-3 pairs with this waist" if who == "woman" else "waist and 12 cm: the chest EN 13402-3 pairs with this waist, and a straight figure's hips are about its chest"
    m["length"] = _read(job, "length_mm", 550)
    m["ease"], m["waist_ease"] = _read(job, "ease_mm", 40), _read(job, "waist_ease_mm", 20)
    m["flare"], m["band"] = _read(job, "flare_mm", FLARE), _read(job, "band_mm", 35)
    if job.get("flare_mm") is None:
        why["flare_mm"] = "ours: enough width for the hem to fall in soft folds. 0 cuts a plain cone"
    if m["hip"] < m["waist"] + 40:
        raise BadJob("the hips are barely larger than the waist, so nothing would hold this skirt up: it has no belt or elastic")
    if m["hip"] - m["waist"] > 380:
        raise BadJob("the hips are more than 38 cm larger than the waist: a skirt without darts cannot follow that")
    chest = float(np.clip(m["waist"] + (160 if who == "woman" else 120), 760, 1400))  # EN 13402-3: waist = bust - 16 cm, or chest - 12 cm. Only the form's upper half uses it
    return m, why, {"chest": chest, "waist": m["waist"], "hip": m["hip"], "who": who}


# ---- warm start ------------------------------------------------------------------------------------------------------------------------------
def _save_state(path, G, X, h, what):
    """what: text naming the body and cloth, so a run that changes neither (a colour, a seam allowance) knows it is already hanging"""
    np.savez_compressed(path, X=X, h=h, what=what, pairs=G["pairs"], names=[M["name"] for M in G["meshes"]], edges=["|".join(M["piece"].spec["edges"]) for M in G["meshes"]], n=[len(M["uv"]) for M in G["meshes"]], nb=[M["nb"] for M in G["meshes"]],
                        uv=np.vstack([M["uv"] for M in G["meshes"]]), tris=np.vstack([M["tris"] for M in G["meshes"]]), nt=[len(M["tris"]) for M in G["meshes"]], seq=np.vstack([np.array(M["seq"], float) for M in G["meshes"]]))


def morph(path, job, h):
    """the mesh of an earlier run moved onto new outlines: every outline point keeps its place along its edge, the inside follows by solving Laplace's
    equation for the displacement. -> (pattern.build-like dict, earlier end positions,
    what it was draped on, furthest any pattern point moved in metres), or None when the cut is not the same one or a triangle suffers"""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    from . import pattern
    try:
        d = np.load(path)
    except (OSError, ValueError):
        return None
    P = [pattern.Piece(i, s) for i, s in enumerate(job["patterns"])]
    if [p.name for p in P] != d["names"].tolist() or ["|".join(p.spec["edges"]) for p in P] != d["edges"].tolist() or abs(float(d["h"]) - h) > 1e-9:
        return None
    for s in job["seams"]:  # the same breaks build() registers, for drawing
        for p, k, f0, f1 in ((s["a"], s["la"], s["a0"], s["a1"]), (s["b"], s["lb"], s["b0"], s["b1"])):
            P[p].breaks[k].update([round(f0, 6), round(f1, 6)])
    meshes, o, ot, ob = [], 0, 0, 0
    for p, n, nt, nb in zip(P, d["n"], d["nt"], d["nb"]):
        uv, tr, seq = d["uv"][o:o + n], d["tris"][ot:ot + nt], [(int(k), float(t)) for k, t in d["seq"][ob:ob + nb]]
        B = np.array([pattern._interp(p.lines[k], pattern._arclen(p.lines[k]), np.array([t * p.line_len(k)]))[0] for k, t in seq])
        E = np.unique(np.sort(np.vstack([tr[:, [0, 1]], tr[:, [1, 2]], tr[:, [2, 0]]]), axis=1), axis=0)
        A = sparse.coo_matrix((np.ones(2 * len(E)), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), shape=(n, n)).tocsr()
        L = (sparse.diags(np.asarray(A.sum(1)).ravel()) - A).tocsc()
        move = np.zeros((n, 2))
        move[:nb] = B - uv[:nb]
        move[nb:] = spsolve(L[nb:, nb:], -(L[nb:, :nb] @ move[:nb])) if n > nb else move[nb:]
        new = uv + move

        def area(q):
            a, b, c = q[tr[:, 0]], q[tr[:, 1]], q[tr[:, 2]]
            return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        r = area(new) / area(uv)
        if r.min() < 0.45 or r.max() > 2.2:
            return None
        meshes.append(dict(name=p.name, piece=p, uv=new, tris=tr, nb=int(nb), seq=seq, offset=int(o)))
        o, ot, ob = o + n, ot + nt, ob + nb
    rep = [dict(a=P[s["a"]].name, b=P[s["b"]].name, La_mm=round(abs(s["a1"] - s["a0"]) * P[s["a"]].line_len(s["la"]) * 1000, 1), Lb_mm=round(abs(s["b1"] - s["b0"]) * P[s["b"]].line_len(s["lb"]) * 1000, 1), kind=s["kind"]) for s in job["seams"]]
    return dict(meshes=meshes, pairs=d["pairs"], seam_report=rep), d["X"], str(d["what"]), max(float(np.abs(M["uv"] - d["uv"][M["offset"]:M["offset"] + len(M["uv"])]).max()) for M in meshes)


def _clear(X, body, gap):
    """push points that start inside the new body out to `gap` metres, along the body's own field"""
    for _ in range(8):
        f = body.field(X * 100.0) / 100.0
        m = f < gap
        if not m.any():
            break
        X = X.copy()
        X[m] += body.normals(X[m]) * np.minimum(gap - f[m], 0.03)[:, None]
    return X


# ---- the run ---------------------------------------------------------------------------------------------------------------------------------
def _inset(P, d):
    """a pattern edge moved d to its inside (left of travel)"""
    Q = draft.resample(np.asarray(P, float), 3.0)
    t = np.gradient(Q, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    return (Q + np.c_[-t[:, 1], t[:, 0]] * d) / 1000.0


def _row_offset(edge):
    return {"front": 7.0, "back": 7.0}.get(edge, 3.0 if edge.startswith(("side", "shoulder", "dart", "waist", "low", "top")) else 0.0 if edge.startswith("end") else 6.0)


def _run(verb, job, out, log, m, why, body_spec, **opts):
    from . import drape as D
    from . import mannequin as mq
    import warp as wp
    t0 = time.time()
    mat = _pick(job, "material", MATERIAL, "leather")
    col = _pick(job, "colour", COLOUR, "black" if mat == "leather" else "navy")
    sa, width = _read(job, "allowance_mm", 10), _read(job, "width_mm", 1500)
    M = MATERIAL[mat]
    o = {**SIM, **(SKIRT_SIM if verb == "skirt" else {}), **(job.get("sim") or {}), **opts}  # a skirt has more cloth and broader folds
    dev = o.get("device") or ("cuda" if wp.is_cuda_available() else "cpu")
    if "h" not in opts and "h" not in (job.get("sim") or {}) and str(dev).startswith("cuda"):
        o["h"] = 0.008  # a graphics card has room for the finer cloth
    log("progress", stage="Measuring the body", pct=0, detail="")
    body = F.Form(**body_spec)
    if verb == "vest":
        m["ridge"] = [(x * 10.0, body.shoulder_ridge(x)[1] * 10.0) for x in np.arange(5.0, m["shoulder"] / 20.0 + 0.1, 0.5)]
        pieces, seams, facts = draft.vest(m)
        z0 = body.shoulder_ridge(facts["hps"][0] / 10)[1] / 100.0 + 0.04
        for p in pieces:
            p.spec["wrap"].update(z0=z0, axis_top=1.30 * body.s)
    else:
        m["profile"] = body.profile("waist", "hip")
        pieces, seams, facts = draft.skirt(m)
        for p in pieces:
            p.spec["wrap"].update(z0=body.level("waist") - m["band"] / 2000.0)
    log("progress", stage="Drafting the pattern", pct=1, detail="")
    for p in pieces:
        p.spec["edges"] = p.edges
    sew = {"patterns": [p.job() for p in pieces], "seams": seams}
    top = body.shoulder_ridge(facts["hps"][0] / 10)[1] * 10 if verb == "vest" else body.level("waist") * 1000 + m["band"] / 2
    sew["spec"] = {"zone_mm": {"top": [top - (60 if verb == "vest" else 25), top + (60 if verb == "vest" else 25)], "bottom": [top - m["length"] - 40, top - 0.6 * m["length"]]}}  # where it must hang to be worn (ours): a hem that flares or runs over the belly ends higher than its length
    with open(os.path.join(out, "pattern.json"), "w") as fh:
        json.dump(sew, fh)
    placed, used = BP.layout(pieces, sa, width)
    unit = "in" if job.get("_unit") == "in" else "cm"          # what the person measures in: for the words on the pattern and the lists, never for a size
    sizes = " / ".join(f"{k} {BP._bare(m[k], unit) if unit == 'in' else f'{m[k] / 10:g}'}" for k in (("chest", "waist", "length") if verb == "vest" else ("waist", "hip", "length")))
    title = f"{verb.capitalize()}, {sizes} {unit}, seam allowance {BP.small(sa, unit) if sa else 0}"
    sheet = "leather" if mat == "leather" else "cloth"
    zip_edge, zip_mm = ("front", draft.length(pieces[1].line("front"))) if verb == "vest" else ("back", facts["hip_drop"] + m["band"])
    folds = [(zip_edge, 1000.0 * Z.SETBACK, None if verb == "vest" else facts["hip_drop"])]
    edges, key = BP.marks(pieces, seams, unit)
    plain = edges if unit == "cm" else BP.marks(pieces, seams)[0]          # the window turns these into its own unit
    drawn = [(*BP.lines(p, sa, sheet, folds, edges[p.name], unit), np.array([dx, dy])) for p, dx, dy in placed]
    area = sum(p.cut * 0.5 * abs(np.sum(C[:, 0] * np.roll(C[:, 1], -1) - np.roll(C[:, 0], -1) * C[:, 1])) for p in pieces for C in [p.cut_line(sa)]) / 1e6
    todo = BP.order(verb, pieces, sa, mat == "leather", zip_mm, 1000.0 * Z.SETBACK, unit)
    sewn_mm = 2.0 * sum(draft.length(L) for p in pieces for e, L in zip(p.edges, p.lines) if _row_offset(e))  # each edge: once in its seam or hem, once as topstitching
    buy = BP.shopping(verb, pieces, sa, width, used, mat == "leather", M["label"], col, area, zip_mm, sewn_mm, M["t_mm"], unit)
    for name, rows in (("todo.json", todo), ("buy.json", buy)):
        with open(os.path.join(out, name), "w") as fh:
            json.dump(rows, fh, indent=1)
    BP.write_dxf(os.path.join(out, "pattern.dxf"), drawn, title)
    BP.write_svg(os.path.join(out, "pattern.svg"), drawn, title, width, used)
    sheets = PR.write_pdf(os.path.join(out, "pattern.pdf"), drawn, title, todo, key, unit)
    spare = "cm" if unit == "in" else "in"          # the home paper of the other half of the world
    other = {"name": f"pattern-{PR.PAPER[spare]['name'].lower()}.pdf", "paper": PR.PAPER[spare]["name"]}
    other["sheets"] = PR.write_pdf(os.path.join(out, other["name"]), drawn, title, todo, key, unit, spare)
    big = PR.write_large(os.path.join(out, "pattern-large.pdf"), drawn, title, unit)

    # the body, drawn and collided with: one mesh
    bV, bF = body.mesh()
    live = os.path.join(out, "live")
    os.makedirs(live, exist_ok=True)
    K.write_glb(os.path.join(live, "body.glb"), bV * 1000.0, bF, body.normals(bV))
    warm = morph(os.path.join(job["_parent"], "state.npz"), sew, o["h"]) if job.get("_parent") else None
    from . import pattern
    G = warm[0] if warm else pattern.build(sew, h=o["h"], log=log)
    skin = K.Skin(G["meshes"], G["pairs"], seams, M["t_mm"] / 1000.0, o["h"])
    w = K.Live(live, log, skin, "out/live/body.glb", every=max(1, round(K.FRAME_S / o["dt"])))
    kw = dict(o)
    what = json.dumps([body_spec, mat], sort_keys=True)
    kw = {"bend_G": M["G"], "bend_seam_flat": M["G"], **kw}
    if warm:
        same = warm[2] == what and warm[3] < 1e-7
        kw.update(start_X=warm[1] if same else _clear(warm[1], body, o["thick"]), sew_s=0.0, settle_s=0.1 if same else o["settle_s"] + 0.2)
        log("warm_start", particles=len(warm[1]), same=same)
    try:
        r = D.drape(sew, os.path.join(out, "drape"), log, **{**kw, "density": M["density"], "body": body_spec, "built": G, "watch": w})
    finally:
        mq.use_body(None)
    X = np.load(os.path.join(out, "drape", "garment_state.npz"))["X"]
    log("progress", stage="Measuring the drape", pct=97, detail="")
    _save_state(os.path.join(out, "state.npz"), G, X, o["h"], what)
    P, N = skin.surface(X)
    Pp, Np = skin.drawn(X)  # for the picture only
    f = body.field(Pp * 100.0) / 100.0
    low = f < skin.t
    Pp[low] += body.normals(Pp[low]) * (skin.t - f[low])[:, None]
    K.write_glb(os.path.join(live, "cloth.glb"), (Pp + Np * skin.t / 2) * 1000.0, skin.faces(), Np, skin.uv * 1000.0, skin.near_seam())

    # ---- measured on the draped cloth
    num = {p.name: i for i, p in enumerate(pieces)}

    def row(name, x0, x1, y, n=60):
        return num[name], np.c_[np.linspace(x0, x1, n), np.full(n, y)] / 1000.0

    def tape(lines):
        return K.girth(skin, P, lines)

    def path(lines, step=2):
        """the same line on the outer face of the drawn cloth, for its dimension"""
        Q = np.vstack([skin.put(Pp + Np * skin.t / 2, skin.at(i, q)) for i, q in lines])
        return (Q * 1000.0)[::step]
    if verb == "vest":
        fr = pieces[num["front right"]]

        def xat(y):
            s = fr.line("side")
            return float(np.interp(y, s[:, 1], s[:, 0]))

        def level(y):
            x = xat(y) - 0.3
            dart = [e for e in ("dart_f", "dart_s") if e in fr.edges]
            cut = []
            if dart:
                a = fr.line("dart_f")
                if y < a[:, 1].max():
                    xa = float(np.interp(y, a[:, 1], a[:, 0]))
                    cut = [xa, 2 * facts["dart_x"] - xa]
            spans = [(0.0, cut[0]), (cut[1], x)] if cut else [(0.0, x)]
            return [row("back", -x, x, y)] + [row("front left", -b, -a, y) for a, b in spans[::-1]] + [row("front right", a, b, y) for a, b in spans]
        chest_lines = level(facts["underarm_y"] - 8.0)
        girth = {"chest": tape(chest_lines), "waist": tape(level(facts["waist_y"])) if facts["hem_y"] < facts["waist_y"] - 10 else None}
        fit = [("chest_ease", "Room round the chest", girth["chest"] - body.girths["chest"], m["ease"], "chest_mm", "Is the chest as loose as asked?")]
        mid = [(num["front right"], np.c_[np.full(80, facts["hps"][0]), np.linspace(facts["hps"][1], facts["front_hem_y"], 80)] / 1000.0)]
        length = tape(mid)
        tapes = {"chest": (path(chest_lines), "chest_mm", m["chest"], "Chest")}
    else:
        q, r0 = np.radians(facts["angle_deg"]) / 4.0, facts["r0"]

        def arc(name, a0, a1, r):
            t = np.linspace(a0, a1, 60)
            return num[name], np.c_[r * np.sin(t), r0 - r * np.cos(t)] / 1000.0
        W = facts["waist_girth"]
        waist_lines = [row("waistband", 0.2, W - 0.2, m["band"] / 2.0, 160)]
        hip_lines = [arc("back left", 0, q, r0 + facts["hip_drop"]), arc("front", -q, q, r0 + facts["hip_drop"]), arc("back right", -q, 0, r0 + facts["hip_drop"])]
        girth = {"waist": tape(waist_lines), "hip": tape(hip_lines)}
        fit = [("waist_ease", "Room round the waist", girth["waist"] - body.girths["waist"], m["waist_ease"], "waist_mm", "Is the waist as loose as asked?")]
        mid = [(num["front"], np.c_[np.zeros(60), np.linspace(0, -facts["panel_length"], 60)] / 1000.0)]
        length = tape(mid) + tape([(num["waistband"], np.c_[np.full(8, W / 2), np.linspace(0.1, m["band"] - 0.1, 8)] / 1000.0)])
        tapes = {"waist": (path(waist_lines), "waist_mm", m["waist"], "Waist"), "hip": (path(hip_lines), "hip_mm", m["hip"], "Hip")}
    hem = np.vstack([P[skin.pid == i][_on_edge(skin, i, p, "hem")] for i, p in enumerate(pieces) if any(e.startswith("hem") for e in p.edges)]) * 1000.0
    gaps = [abs(draft.edge_length(pieces, s, "a") - draft.edge_length(pieces, s, "b")) for s in seams]
    need = [(p.name, *_smallest(p.cut_line(sa), mat == "leather")) for p in pieces]
    wide = max(need, key=lambda n: n[1])
    c = r["checks"]

    def chk(name, question, value, limit, op, unit, ok, method, source="", inputs=(), **kw):
        return {"name": name, "question": question, "value": round(float(value), 3), "limit": limit, "op": op, "unit": unit, "pass": bool(ok), "method": method, "source": source, "inputs": list(inputs), **kw}
    checks = {
        "seams_closed": chk("Seams closed", "Did every seam come together?", c["seams_closed"]["p95_mm"], 3.0, "<", "mm", c["seams_closed"]["pass"], "gap between sewn points after the drape, 95th percentile", "", ["length_mm"], max_mm=c["seams_closed"]["max_mm"]),
        "no_penetration": chk("Nothing through the body", "Does the cloth stay outside the body?", c["no_penetration"]["pct"], 0.5, "<", "%", c["no_penetration"]["pass"], "share of cloth points more than 0.5 mm inside the body", "", ["ease_mm"], max_mm=c["no_penetration"]["max_mm"]),
        "stretch": chk("Cloth not overstretched", "Is the cloth lying, not straining?", c["stretch"]["p95_pct"], 3.0, "<", "%", c["stretch"]["pass"], "stretch of the cloth against its flat pattern, 95th percentile of mesh edges", "", ["ease_mm", "waist_ease_mm"] if verb == "skirt" else ["ease_mm", "chest_mm"], max_pct=c["stretch"]["max_pct"]),
        "seam_lengths": chk("Sewn edges match", "Are the two edges of every seam the same length?", max(gaps), 3.0, "<=", "mm", max(gaps) <= 3.0, "largest difference between the two stitch lines of a seam, measured on the pattern", "the drape engine's own warning limit"),
    }
    for key, name, got, want, inp, question in fit:
        checks[key] = chk(name, question, abs(got - want), FIT_TOL, "<=", "mm", abs(got - want) <= FIT_TOL, f"length of the cloth round the body on the drape, less the body's own girth: {got:.0f} mm of room, {want:.0f} mm asked", "half of the 4 cm step between sizes in EN 13402-3", ["ease_mm" if verb == "vest" else "waist_ease_mm", inp], measured=round(got, 1), asked=want)
    if verb == "skirt":
        got = girth["hip"] - body.girths["hip"]
        checks["hip_ease"] = chk("Room round the hips", "Is there at least the room asked for at the hips?", got, m["ease"] - FIT_TOL, ">=", "mm", got >= m["ease"] - FIT_TOL, f"length of the cloth round the hips on the drape, less the body's girth: {got:.0f} mm of room, {m['ease']:.0f} mm asked for", "half of the 4 cm step between sizes in EN 13402-3", ["hip_mm", "ease_mm"], measured=round(got, 1), asked=m["ease"])
    checks["length"] = chk("Length as asked", "Is it as long as asked once it hangs?", abs(length - m["length"]), LENGTH_TOL, "<=", "mm", abs(length - m["length"]) <= LENGTH_TOL, f"along the cloth {'from the neck point straight down the front' if verb == 'vest' else 'at centre front, from the top of the waistband'} to the hem: {length:.0f} mm", "", ["length_mm"], measured=round(length, 1))
    checks["at_rest"] = chk("Hanging still", "Has the cloth stopped moving?", w.speed(), K.STILL, "<", "mm/s", w.still(), f"speed of the fastest point of the cloth over the last fortieth of a second; 95 % of its points have to be under {K.STILL / 2:g} mm/s, and here they are under {(w.most[-1] if w.most else 0.0) / K.FRAME_S:.1f}")
    still = c["settled"]
    checks["at_rest"]["pass"] = bool(checks["at_rest"]["pass"] and still["pass"])
    checks["at_rest"]["method"] += f"; and its mean place over the last quarter second drifts by less than 25 mm a second (95 % of points; {still.get('p95_mm_s', 0):.0f} here)"
    checks["pieces_crossing"] = chk("No piece through another", "Do the pieces stay clear of each other?", c["pieces_crossing"]["edges"], 0, "<=", "", c["pieces_crossing"]["pass"], "mesh edges of one piece that pass through a face of another; fails above 0.05 % of a piece's edges", "", ["flare_mm"] if verb == "skirt" else ["ease_mm"])
    worn = c["worn"]
    checks["worn"] = chk("Worn where it belongs", "Is it on the body at the right height?", abs(worn.get("top_mm", 0) - top), 60 if verb == "vest" else 25, "<=", "mm", worn["pass"], f"how far its top edge hangs from the {'shoulder' if verb == 'vest' else 'waist'} it was cut for; its hem is {worn.get('bottom_mm', 0)} mm over the floor. " + "; ".join(worn.get("problems", [])), "", ["length_mm"])
    for k, v in c.items():  # anything else the drape engine found wrong is a failure here too
        if k not in checks and k not in ("settled",) and isinstance(v, dict) and v.get("pass") is False:
            checks[k] = chk(k.replace("_", " ").capitalize(), "Did the drape engine find a fault?", 1, 0, "<=", "", False, str(v.get("problems") or {a: b for a, b in v.items() if a != "pass"})[:300])
    checks["fits_width"] = chk("Pieces fit the " + ("hide" if mat == "leather" else "cloth"), f"Can every piece be cut from the {'hide' if mat == 'leather' else 'cloth'}?", wide[1], width, "<=", "mm", wide[1] <= width and (mat != "leather" or max(n[2] for n in need) <= HIDE_LENGTH),
                               f"narrowest width the {wide[0]} needs with its seam allowance" + (", turned freely" if mat == "leather" else ", on the grain"), "usable hide 1500 x 1800 mm, half hide 800 x 1800 mm: Garrett Leather, Average Dimensions of a Typical Cowhide" if mat == "leather" else "", ["width_mm", "length_mm"])
    log("checks", **{k: {"pass": v["pass"], "value": v["value"], "limit": v["limit"]} for k, v in checks.items()})

    # ---- drawn
    gl = _draw(verb, out, skin, Pp, Np, pieces, num, facts, sa)
    raw, tri, A = Z.strain(skin, G["meshes"], X)
    pct = Z.even_out(skin, G["meshes"], tri, A)
    pct.astype("<f4").tofile(os.path.join(out, "strain.f32"))
    o95 = np.argsort(tri)
    strain = {"url": "out/strain.f32", "of": "out/live/cloth.glb", "unit": "%", "min": round(float(pct.min()), 2), "max": round(float(pct.max()), 2), "p95": round(float(tri[o95][np.searchsorted(np.cumsum(A[o95]), 0.95 * A.sum())]), 2),
              "typical": c["stretch"]["p95_pct"], "limit": 3.0, "max_one": round(float(raw.max()), 2), "smoothed_mm": 1000.0 * Z.SPREAD,
              "what": f"stretch of the cloth against its flat pattern, larger principal direction, averaged over about {200 * Z.SPREAD:.0f} cm round each point (max_one is the highest before averaging), one little-endian float per point of cloth.glb"}

    def v3(a):
        return [round(float(x), 2) for x in a]
    dims = []
    for k, (Q, inp, val, label) in tapes.items():
        dims.append({"id": k, "label": f"{label} (body)", "value": val, "unit": "mm", "kind": "girth", "a": v3(Q[int(np.argmin(Q[:, 0]))]), "b": v3(Q[int(np.argmax(Q[:, 0]))]), "off": [0, 0, 0], "input": inp, "path": [v3(x) for x in Q]})
    L = path(mid, 1)
    if verb == "skirt":
        L = np.vstack([L[0] + [0, 0, m["band"]], L])
    dims.append({"id": "length", "label": "Length", "value": m["length"], "unit": "mm", "kind": "linear", "a": v3(L[0]), "b": v3(L[-1]), "off": [0, 70, 0], "input": "length_mm", "path": [v3(x) for x in np.vstack([L[:-1:4], L[-1:]])]})
    if verb == "vest":
        y, z = body.shoulder_ridge(m["shoulder"] / 20.0 - 2.5)
        dims.append({"id": "shoulder", "label": "Shoulders (body)", "value": m["shoulder"], "unit": "mm", "kind": "linear", "a": v3([-m["shoulder"] / 2, y * 10, z * 10]), "b": v3([m["shoulder"] / 2, y * 10, z * 10]), "off": [0, 0, 60], "input": "shoulder_mm"})
        cf = skin.put(P, skin.at(num["front right"], np.array([[0.1, -m["neck_drop"] - 0.5]]) / 1000.0))[0] * 1000.0
        sh = skin.put(P, skin.at(num["front right"], np.array([[facts["hps"][0] + 0.5, facts["hps"][1] - 1.0]]) / 1000.0))[0] * 1000.0
        dims.append({"id": "neck_drop", "label": "Neckline depth", "value": m["neck_drop"], "unit": "mm", "kind": "linear", "a": v3([0, cf[1], sh[2]]), "b": v3(cf), "off": [0, 25, 0], "input": "neck_drop_mm"})
    res = [{"label": "Garment chest" if verb == "vest" else "Garment waist", "value": round(girth["chest" if verb == "vest" else "waist"]), "unit": "mm"}]
    if verb == "vest" and girth["waist"]:
        res.append({"label": "Garment waist", "value": round(girth["waist"]), "unit": "mm"})
    if verb == "skirt":
        res += [{"label": "Garment hip", "value": round(girth["hip"]), "unit": "mm"}, {"label": "Hem, all round", "value": round(facts["hem_girth"]), "unit": "mm"}]
    res += [{"label": "Hem height varies by", "value": round(float(np.ptp(hem[:, 2])), 1), "unit": "mm"}, {"label": f"{'Hide' if mat == 'leather' else 'Cloth'} in the pieces", "value": round(area, 3), "unit": "m²"}, {"label": "Weight", "value": round(area * M["density"], 2), "unit": "kg"},
            {"label": "Length of " + ("hide" if mat == "leather" else "cloth") + " in the layout", "value": round(used), "unit": "mm"}]
    sm = {"verb": verb, "measurements": {k: v for k, v in m.items() if k not in ("profile", "ridge")}, "why": why, "body": body_spec, "body_girths_mm": {k: round(v, 1) for k, v in body.girths.items()}, "facts": facts, "material": {"id": mat, **M, "colour": col, "rgb": COLOUR[col]},
          "pieces": [{"name": p.name, "outline": np.round(p.outline(), 2).tolist(), "cut": np.round(p.cut_line(sa), 2).tolist(), "grain": np.round(p.grain, 2).tolist(), "count": p.cut, "notches": [np.round(BP.notch(p, e, f, max(sa, 4.0)), 2).tolist() for e, f in p.notches], "marks": BP.sewn(p, plain[p.name], folds), "width_mm": round(n[1], 1), "length_mm": round(n[2], 1)} for p, n in zip(pieces, need)],
          "checks": checks, "dims": dims, "results": res, "parts": gl, "strain": strain, "print_sheets": sheets, "print_paper": PR.PAPER[unit]["name"], "print_other": other, "large": big, "frames": w.frames, "frame_dt": w.every * o["dt"], "warm_start": bool(warm), "mesh_mm": o["h"] * 1000, "particles": int(len(X)), "device": str(dev),
          "assumptions": [*(["garment leather 0.8 mm thick, 0.53 kg/m2, bending as measured on 0.6 mm goat nappa (Phebe 2012, JALCA 107:78, Table I)"] if mat == "leather" else ["the cloth's bending (a bending length of 2.2 cm) is ours, not measured"]), "seams bend like the sheet beside them, at rest flat"],
          "limits": ["simulation only, nothing built", "the body is a tailor's form that matches the girths asked for, not a scan", "one layer of cloth: no lining, interfacing or facings"]}
    with open(os.path.join(out, f"{verb}.json"), "w") as fh:
        json.dump(sm, fh, indent=1, default=float)
    return {"outputs": {"pattern_pdf": os.path.join(out, "pattern.pdf"), "pattern_dxf": os.path.join(out, "pattern.dxf"), "pattern_svg": os.path.join(out, "pattern.svg"), "garment_glb": os.path.join(out, "garment.glb"), "summary": os.path.join(out, f"{verb}.json")}, "checks": checks,
            "metrics": {**r["metrics"], "warm_start": bool(warm), "total_s": round(time.time() - t0, 2)}}


def _on_edge(skin, i, piece, prefix):
    """mask over a piece's drawn points: those on its edges whose name starts with prefix"""
    from scipy.spatial import cKDTree
    uv = skin.uv[skin.pid == i] * 1000.0
    L = np.vstack([draft.resample(P, 1.0) for e, P in zip(piece.edges, piece.lines) if e.startswith(prefix)])
    return cKDTree(L).query(uv)[0] < 0.8


def _smallest(C, turn):
    """(width, length) of the smallest rectangle round a piece; with `turn` at any angle, else as drawn (grain along the length)"""
    best = None
    for a in np.radians(np.arange(0, 180, 2.0) if turn else [0.0]):
        R = C @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        w, h = np.ptp(R, axis=0)
        if best is None or w < best[0]:
            best = (float(w), float(h))
    return best


def _draw(verb, out, skin, P, N, pieces, num, facts, sa):
    """the result as parts: each piece with its thickness and its turned edges, the stitching, the zip and its tapes -> [{id, name, glb, kind}]"""
    from scipy.spatial import cKDTree
    d = os.path.join(out, "parts")
    os.makedirs(d, exist_ok=True)
    parts, allV, allF, allN, n = [], [], [], [], 0

    def add(pid, name, kind, V, VN, FF, uv=None, seam=None):
        nonlocal n
        K.write_glb(os.path.join(d, pid + ".glb"), V * 1000.0, FF, VN, uv, seam)
        parts.append({"id": pid, "name": name, "glb": f"parts/{pid}.glb", "kind": kind, "bbox": np.round([V.min(0) * 1000.0, V.max(0) * 1000.0], 2).tolist()})
        allV.append(V), allF.append(FF + n), allN.append(VN)
        n += len(V)

    def zip_line(p):
        """the part of a piece's edge that carries the zip, top first; metres"""
        e = "front" if verb == "vest" else "back"
        if p.name == "waistband" or e not in p.edges:
            return None
        L = draft.resample(p.line(e), 1.0) / 1000.0
        L = L if L[0, 1] > L[-1, 1] else L[::-1]
        return L if verb == "vest" else L[: int(facts["hip_drop"]) + 1]
    # the picture folds the zip edges back to show the teeth; the surface that was simulated and measured is left alone
    Pd, uvd, flat = P.copy(), skin.uv.copy(), np.zeros(len(P), bool)
    for p in pieces:
        i = num[p.name]
        own = np.flatnonzero(skin.pid == i)
        ends = [(p.line(e) / 1000.0, 0.0) for e in ("end_a", "end_b") if e in p.edges]
        L = zip_line(p)
        if L is not None:
            k = np.flatnonzero(p.line("front" if verb == "vest" else "back")[:, 1] == p.line("front" if verb == "vest" else "back")[:, 1].max())[0]
            ends.append((L if k == 0 else L[::-1], 0.0))
        for E, _ in ends:
            E = draft.resample(E, 0.001)
            nn = Z.inward(E)
            dist, near = cKDTree(E).query(skin.uv[own])
            hit = dist < 0.0005
            back = np.full(hit.sum(), Z.SETBACK)
            if verb == "skirt" and not p.name == "waistband":  # the two edges run together again under the zip's end
                back *= np.clip((skin.uv[own[hit], 1] - E[:, 1].min()) / 0.02, 0.0, 1.0)
            q = E[near[hit]] + nn[near[hit]] * back[:, None]
            w = skin.at(i, q)
            ok = w[0] >= 0
            Pd[own[hit][ok]] = skin.put(P, (w[0][ok], w[1][ok]))
            uvd[own[hit][ok]], flat[own[hit][ok]] = q[ok], True
    lift = {"waistband": skin.t}  # the waistband lies over the skirt's top edge
    for p in pieces:
        i, up = num[p.name], lift.get(p.name, 0.0)
        bits = [skin.solid(Pd, N, i, flat, up, uvd)]
        for e, L in zip(p.edges, p.lines):
            base = Z.SETBACK if e == "front" else 0.0
            if sa > 3 and (e == "front" or e.startswith(("hem", "neck", "armhole"))):
                b = Z.turned(skin, P, N, i, L / 1000.0, (sa - 1000.0 * skin.t) / 1000.0 - base * 0.3, base)
                if b:
                    bits.append(b)
        if sa > 3 and verb == "skirt" and zip_line(p) is not None:
            L = zip_line(p)
            b = Z.turned(skin, P, N, i, L if p.line("back")[0, 1] > p.line("back")[-1, 1] else L[::-1], (sa - 1000.0 * skin.t) / 1000.0, Z.SETBACK)
            bits += [b] if b else []
        o = np.cumsum([0] + [len(b[0]) for b in bits])
        add(p.name.replace(" ", "_"), p.name[:1].upper() + p.name[1:], "cloth", np.vstack([b[0] for b in bits]), np.vstack([b[1] for b in bits]), np.vstack([b[2] + k for b, k in zip(bits, o)]), np.vstack([b[3] for b in bits]) * 1000.0, skin.near_seam(i, np.vstack([b[3] for b in bits])))
    rows = [(num[p.name], _inset(L, _row_offset(e))) for p in pieces for e, L in zip(p.edges, p.lines) if _row_offset(e)]
    on = P + N * np.array([lift.get(p.name, 0.0) for p in pieces])[skin.pid][:, None]
    s = K.stitches(skin, on, N, rows)
    if s:
        add("stitching", "Stitching", "thread", *s[:3])
        own, other = skin.rides(s[3], s[4])
        np.stack([own, other], 1).astype("<u4").tofile(os.path.join(d, "stitching.rides.u32"))          # so that a stitch falls with its own piece, and shows once its seam has closed
        parts[-1]["rides"] = "parts/stitching.rides.u32"
    who = "front right" if verb == "vest" else "back left"
    L = zip_line(pieces[num[who]])[::3]
    w = skin.at(num[who], L)
    ok = w[0] >= 0
    C, Mn = skin.put(P, (w[0][ok], w[1][ok])), skin.put(N, (w[0][ok], w[1][ok]))
    if verb == "skirt":
        b = draft.resample(pieces[num["waistband"]].line("end_a"), 3.0)[:-1] / 1000.0
        w = skin.at(num["waistband"], b if b[0, 1] > b[-1, 1] else b[::-1])
        C, Mn = np.vstack([skin.put(P, w), C]), np.vstack([skin.put(N, w), Mn])
    z = Z.zip_parts(C, Mn, skin.t, verb == "vest")
    for pid, name, kind, k in (("zip_tape", "Zip tape", "tape", "tape"), ("zip", "Zip", "metal", "metal")):
        V, FF, VN = z[k]
        add(pid, name, kind, V, VN, FF)
    K.write_glb(os.path.join(out, "garment.glb"), np.vstack(allV) * 1000.0, np.vstack(allF), np.vstack(allN))
    return parts


def vest(job, out, log, **opts):
    """A sleeveless vest drafted from chest, waist, hip and length, sewn and draped on a body of that size."""
    m, why, body = measure_vest(job)
    return _run("vest", job, out, log, m, why, body, **opts)


def skirt(job, out, log, **opts):
    """An A-line skirt drafted from waist, hip and length, sewn and draped on a body of that size."""
    m, why, body = measure_skirt(job)
    return _run("skirt", job, out, log, m, why, body, **opts)
