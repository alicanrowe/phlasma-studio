"""cam_rough: Z-level roughing judged by a small replay written for this test only (own stock grid, own engagement count, own distance-to-part check).
It shares no code with the planner and takes only the move list. Simulation only, nothing cut."""
import math

import numpy as np
import pytest

nb = pytest.importorskip("numba")
pytest.importorskip("contourpy")
from phlasma.cad import cam, cam3d_core as K, cam_rough as R  # noqa: E402

PX, FINE, LEAVE, TOL = 0.25, 0.125, 0.3, 0.03        # planner pixel, replay pixel, stock to leave, stated gouge tolerance into target + leave (mm)
LIMIT, BIAS = 80.0, 4.0                              # engagement limit; error of the replay's count, shown in test_replay_engagement_count


# ---------------------------------------------------------------- the replay

@nb.njit(cache=True)
def _replay(P, kind, H, x0, y0, px, r, rc, pts, head, nxt, cell, body, out, deep):
    """P samples [x, y, z]; kind 0 rapid, 1 feed, 2 straight down. out per sample: -, axial depth, distance cutter-part,
    rapid overlap, shank/holder overlap. H is cut by feed samples; deep = largest single bite per pixel."""
    ny, nx = H.shape
    hx, hy, rf = 1.0, 0.0, r - rc
    rb = 0.0
    for b in range(body.shape[0]):
        rb = max(rb, body[b, 1])
    for n in range(P.shape[0]):
        x, y, z = P[n]
        if n:
            dx, dy = x - P[n - 1, 0], y - P[n - 1, 1]
            L = math.hypot(dx, dy)
            if L > 1e-9:
                hx, hy = dx / L, dy / L
        R = max(r, rb) if n % 5 == 0 else r                     # shank and holder: every fifth sample
        for j in range(max(0, int((y - R - y0) / px)), min(ny, int((y + R - y0) / px) + 1)):
            for i in range(max(0, int((x - R - x0) / px)), min(nx, int((x + R - x0) / px) + 1)):
                d = math.hypot(x0 + (i + 0.5) * px - x, y0 + (j + 0.5) * px - y)
                for b in range(body.shape[0] if n % 5 == 0 else 0):
                    if d <= body[b, 1] - 0.02 and H[j, i] > z + body[b, 0]:
                        out[n, 4] = max(out[n, 4], H[j, i] - z - body[b, 0])
                if d <= r:
                    q = max(0.0, d - rf)
                    h = z + rc - math.sqrt(max(0.0, rc * rc - q * q))
                    if d <= r - 0.02:
                        out[n, 1] = max(out[n, 1], H[j, i] - h)
                    if kind[n] == 0:
                        if d <= r - 0.02:
                            out[n, 3] = max(out[n, 3], H[j, i] - h)
                    elif h < H[j, i]:
                        deep[j, i] = max(deep[j, i], H[j, i] - h)
                        H[j, i] = h
        if n % 3:
            out[n, 2] = 1e9
            continue
        best = 1e9                                              # distance from the cutter body (a flat cylinder rounded by rc) to the part's points
        m = int(math.ceil((r + 0.5) / cell))
        ci, cj = int((x - x0) / cell), int((y - y0) / cell)
        for j in range(max(0, cj - m), min(head.shape[0], cj + m + 1)):
            for i in range(max(0, ci - m), min(head.shape[1], ci + m + 1)):
                k = head[j, i]
                while k >= 0:
                    a = max(0.0, math.hypot(pts[k, 0] - x, pts[k, 1] - y) - rf)
                    b = max(0.0, z + rc - pts[k, 2])
                    best = min(best, math.hypot(a, b) - rc)
                    k = nxt[k]
        out[n, 2] = best


@nb.njit(cache=True)
def _rad(r, rc, h):
    return -1.0 if h < 0 else r if h >= rc else r - rc + math.sqrt(rc * rc - (rc - h) ** 2)


@nb.njit(cache=True)
def _engagement(P, kind, H0, x0, y0, px, r, rc, hs, stride, out):
    """engaged angle (deg) on the front half, from the path alone: a point of the cutter's edge at height h above the tip is in material if it is inside
    the first stock and farther than the cutter's radius from everything cut before (segments in a 1 mm hash, last 0.05 mm of path left out)"""
    ny, nx = H0.shape
    gx, gy, m = x0 - 12.0, y0 - 12.0, int(math.ceil(r + 0.2))
    nc, nr = int(nx * px + 26), int(ny * px + 26)
    head, nxt = np.full((nr, nc), -1), np.full(P.shape[0], -1)
    for n in range(1, P.shape[0]):
        x, y, z = P[n]
        dx, dy = x - P[n - 1, 0], y - P[n - 1, 1]
        L = math.hypot(dx, dy)
        if kind[n] and L > 1e-9 and n % stride == 0:
            ch, sh, back = dx / L, dy / L, max(0.0, L - 0.05)
            for h in hs:
                R, cnt = _rad(r, rc, h), 0
                for k in range(90):
                    a = math.radians(k * 2.0 - 89.0)
                    c, s = math.cos(a), math.sin(a)
                    qx, qy = x + R * (ch * c - sh * s), y + R * (sh * c + ch * s)
                    i, j = int(math.floor((qx - x0) / px)), int(math.floor((qy - y0) / px))
                    if not (0 <= i < nx and 0 <= j < ny) or H0[j, i] <= z + h + 0.01:
                        continue
                    t = min(back, max(0.0, (qx - P[n - 1, 0]) * ch + (qy - P[n - 1, 1]) * sh))
                    mat = math.hypot(qx - P[n - 1, 0] - t * ch, qy - P[n - 1, 1] - t * sh) > R + 1e-3
                    ci, cj = int(qx - gx), int(qy - gy)
                    for b in range(max(0, cj - m), min(nr, cj + m + 1)):
                        for a_ in range(max(0, ci - m), min(nc, ci + m + 1)):
                            if math.hypot(max(0, abs(a_ - ci) - 1), max(0, abs(b - cj) - 1)) > r + 0.2:
                                continue
                            e = head[b, a_] if mat else -1
                            while e >= 0:
                                q = _rad(r, rc, z + h - max(P[e, 2], P[e - 1, 2]) + 1e-6)
                                if q > 0:
                                    ux, uy = P[e, 0] - P[e - 1, 0], P[e, 1] - P[e - 1, 1]
                                    l2 = ux * ux + uy * uy
                                    t = 0.0 if l2 < 1e-18 else min(1.0, max(0.0, ((qx - P[e - 1, 0]) * ux + (qy - P[e - 1, 1]) * uy) / l2))
                                    if math.hypot(qx - P[e - 1, 0] - t * ux, qy - P[e - 1, 1] - t * uy) <= q + 1e-3:
                                        mat = False
                                        break
                                e = nxt[e]
                    cnt += mat
                out[n] = max(out[n], cnt * 2.0)
        if kind[n]:
            i, j = int(x - gx), int(y - gy)
            if 0 <= i < nc and 0 <= j < nr:
                nxt[n], head[j, i] = head[j, i], n


def samples(moves, ds=0.2):
    P, kind, tag = [], [], []
    for m in moves:
        if m["type"] == "tool":
            continue
        a, b = np.array(m["start"], float), np.array(m["end"], float)
        if m["type"] == "arc":
            c = np.array(m["center"])
            a0, a1 = math.atan2(*(a[:2] - c)[::-1]), math.atan2(*(b[:2] - c)[::-1])
            sw = -((a0 - a1) % (2 * math.pi)) if m["cw"] else (a1 - a0) % (2 * math.pi)
            r0, r1 = math.dist(a[:2], c), math.dist(b[:2], c)
            assert abs(r0 - r1) < 2e-3
            t = np.linspace(0, 1, max(2, int(abs(sw) * r0 / ds) + 2))[1:]
            q = np.stack([c[0] + r0 * np.cos(a0 + sw * t), c[1] + r0 * np.sin(a0 + sw * t), a[2] + (b[2] - a[2]) * t], 1)
        else:
            t = np.linspace(0, 1, max(1, int(math.dist(a, b) / ds)) + 1)[1:]
            q = a + (b - a) * t[:, None]
        down = m["type"] == "line" and math.dist(a[:2], b[:2]) < 1e-9 and b[2] < a[2]
        P.append(q)
        kind += [0 if m["type"] == "rapid" else 2 if down else 1] * len(q)
        tag += [m["tag"]] * len(q)
    return np.concatenate(P), np.array(kind), np.array(tag)


def replay(moves, part, tool, top, H=None, neng=3000):
    """judge a move list against a part {"f": height function, "b": bounds, "edges": points on wall tops}"""
    x0, y0, nx, ny = K.grid_for(part["b"], FINE)
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * FINE, y0 + (np.arange(ny) + 0.5) * FINE)
    Z = part["f"](X, Y)
    H = np.full(Z.shape, float(top)) if H is None else H.copy()
    H0 = H.copy()
    pts = np.vstack([np.stack([a[::2, ::2].ravel() for a in (X, Y, Z)], 1), part["edges"]])
    cell = 0.5
    head, nxt = np.full((int((part["b"][3] - y0) / cell) + 2, int((part["b"][2] - x0) / cell) + 2), -1), np.full(len(pts), -1)
    for k, (i, j) in enumerate(zip(((pts[:, 0] - x0) / cell).astype(int), ((pts[:, 1] - y0) / cell).astype(int))):
        nxt[k], head[j, i] = head[j, i], k
    P, kind, tag = samples(moves)
    out, deep = np.zeros((len(P), 5)), np.zeros(H.shape)
    bd = np.array([[z, rr] for z, rr, _ in tool.body()], float)
    _replay(P, kind, H, x0, y0, FINE, tool.r, tool.corner_r, pts, head, nxt, cell, bd, out, deep)
    cut, dz = kind == 1, -np.diff(P[:, 2], prepend=P[0, 2])                                   # plunge: mm gone straight down with material under the cutter
    hs = np.array([0.0] if tool.corner_r == 0 else [h for h in (0.25, 0.6, 1.0, 2.0) if h <= tool.corner_r])
    _engagement(P, kind, H0, x0, y0, FINE, tool.r, tool.corner_r, hs, max(1, len(P) // neng), out[:, 0])
    eng = {t: float(out[cut & (tag == t), 0].max()) for t in np.unique(tag[cut])}
    over = float((out[cut & (tag == "rough"), 0] > LIMIT + BIAS).mean()) if (cut & (tag == "rough")).any() else 0.0
    dep = {t: float(out[cut & (tag == t), 1].max()) for t in np.unique(tag[cut])}
    return {"gap": float(out[:, 2].min()), "eng": eng, "over": over, "depth": dep, "deep": deep, "rapid_hit": float(out[kind == 0, 3].max()),
            "plunge": float(dz[(kind == 2) & (out[:, 1] > 1e-6)].sum()), "body_hit": float(out[:, 4].max()), "H": H, "Z": Z, "X": X, "Y": Y,
            "ends_safe": P[-1, 2], "zmin": float(P[:, 2].min()), "len_mm": float(np.linalg.norm(np.diff(P[cut], axis=0), axis=1).sum())}


# ---------------------------------------------------------------- parts (analytic, walls off the pixel grid on purpose)

def _rect(x, y, hx, hy, rr, n=4000):
    """points on a rounded rectangle"""
    from shapely.geometry import box
    g = box(x - hx + rr, y - hy + rr, x + hx - rr, y + hy - rr).buffer(rr, quad_segs=64).exterior
    return np.array([g.interpolate(t, normalized=True).coords[0] for t in np.linspace(0, 1, n)])


def dome():
    return {"b": (-30, -30, 30, 30), "tri": K.demo_dome(), "edges": np.zeros((0, 3)), "top": 10.5,
            "f": lambda x, y: np.maximum(np.sqrt(np.maximum(900 - x * x - y * y, 0)) - 20, 0.0)}


def pocket():
    """40 x 30 pocket with a wavy floor (-4 to -6) and a round island 1 mm below the top"""
    cx, cy, ri = 4.06, 2.03, 4.08

    def f(x, y):
        sd = np.hypot(np.maximum(abs(x) - 13.93, 0), np.maximum(abs(y) - 8.91, 0)) - 6
        z = np.where(sd < 0, -5 + np.sin(x / 6) * np.cos(y / 7), 0.0)
        return np.where(np.hypot(x - cx, y - cy) < ri, -1.0, z)
    a = np.linspace(0, 2 * math.pi, 2000)
    o = _rect(0, 0, 19.93, 14.91, 6)
    e = np.vstack([np.c_[o, 0 * o[:, 0]], np.stack([cx + ri * np.cos(a), cy + ri * np.sin(a), 0 * a - 1], 1)])
    return {"b": (-25, -20, 25, 20), "f": f, "edges": e, "top": 0.5}


def boss():
    """a block on a disc on a plate: open on all sides at every level"""
    def f(x, y):
        return np.where((abs(x) < 8.11) & (abs(y) < 6.07), 0.0, np.where(np.hypot(x, y) < 13.05, -4.0, -8.0))
    a = np.linspace(0, 2 * math.pi, 3000)
    o = _rect(0, 0, 8.11, 6.07, 1e-3)
    return {"b": (-20, -18, 20, 18), "f": f, "edges": np.vstack([np.c_[o, 0 * o[:, 0]], np.stack([13.05 * np.cos(a), 13.05 * np.sin(a), 0 * a - 4], 1)]),
            "top": 0.5}


PARTS = {"dome": dome(), "pocket": pocket(), "boss": boss()}
CAP = dict(dome(), b=(-12, -12, 12, 12))                 # the dome's middle alone: small enough for the slow ball


def field(part):
    if "tri" in part:
        return K.height_field(part["tri"], part["b"], PX, 0.0)
    x0, y0, nx, ny = K.grid_for(part["b"], PX)
    h = K.HeightField(x0, y0, PX, np.zeros((ny, nx)))
    return h.like(part["f"](*np.meshgrid(h.xc, h.yc)))


def tool(kind="flat", d=6.0, rc=0.0, tid=1, **kw):
    return K.Tool3(tid, d, 3, kind, vc_m_min=250.0, fz_mm=0.04, corner_r=rc, **kw)           # feeds: arbitrary test inputs


def plan(part, t, prog=None, **kw):
    prog = prog or cam.Program(safe_z=part["top"] + 5)
    k = dict(stepdown=3.0, max_engagement_deg=LIMIT, leave=LEAVE, stepup=1.0)
    k.update(kw)
    return prog, R.rough(prog, field(part), part["top"], t, **k)


@pytest.fixture(scope="module")
def flat_runs():
    out = {}
    for n, p in PARTS.items():
        pr, s = plan(p, tool())
        out[n] = (pr, s, replay(pr.moves, p, tool(), p["top"]))
    return out


def brief(c):
    return {k: v for k, v in c.items() if k not in ("H", "Z", "X", "Y", "deep")}


def judge(s, c, top, stepdown=3.0, extra=0.0, rounded=False):
    assert c["gap"] >= LEAVE - TOL, c["gap"]
    assert c["rapid_hit"] <= 0.0 and c["plunge"] <= 1e-6 and c["body_hit"] <= 0.0
    assert abs(c["ends_safe"] - top - 5) < 1e-9
    for tag in ("rough_wall", "rough_link") if rounded else ("rough", "rough_wall", "rough_link"):
        if tag in c["eng"]:
            assert c["eng"][tag] <= LIMIT + BIAS, (tag, c["eng"])
    for tag, d in c["depth"].items():
        assert d <= stepdown + extra + 0.05, (tag, d)


# ---------------------------------------------------------------- tests

def test_replay_engagement_count():
    """the replay's own count on straight cuts of known width: acos(1 - ae / r)"""
    part = {"b": (-20, -10, 20, 10), "f": lambda x, y: 0 * x - 9.0, "edges": np.zeros((0, 3)), "top": 0.0}
    for ae in (0.5, 1.5, 3.0, 6.0):
        pr = cam.Program(safe_z=5)
        pr.rapid(-25, 10 + 3 - ae)
        pr.rapid(z=-1)
        pr.line(5, 10 + 3 - ae, -1, 100, "rough")
        c = replay(pr.moves, part, tool(), 0.0)
        assert abs(c["eng"]["rough"] - math.degrees(math.acos(1 - ae / 3))) < BIAS, (ae, c["eng"])
        assert abs(c["depth"]["rough"] - 1.0) < 1e-9


@pytest.mark.parametrize("name", list(PARTS))
def test_flat_tool(flat_runs, name):
    pr, s, c = flat_runs[name]
    print(name, brief(c), s["engagement_max_deg"], s["excess_max_mm"])
    judge(s, c, PARTS[name]["top"])
    assert s["left_mm2"] == 0.0 and not s["unreached"]
    assert s["excess_max_mm"] <= 1.0 + 0.1                                                   # stepup
    cells = c["H"].reshape(c["H"].shape[0] // 2, 2, -1, 2)                                   # the planner's stock is the replayed stock
    even = np.ptp(cells, axis=(1, 3)) < 1e-3
    assert even.mean() > 0.6 and np.percentile(np.abs(cells.mean((1, 3)) - s["stock_after"].z)[even], 99) < 0.02


def test_leftover_on_open_floor(flat_runs):
    """independent of `machinable`: where a 3.6 mm disc around a point holds no steep step, stock above part + leave is at most one terrace"""
    from scipy.ndimage import maximum_filter, minimum_filter
    for name in ("dome", "pocket", "boss"):
        _, s, c = flat_runs[name]
        n = 2 * int(3.6 / FINE) + 1
        calm = maximum_filter(c["Z"], n) - minimum_filter(c["Z"], n) < 0.9
        assert calm.mean() > 0.01
        assert (c["H"] - c["Z"])[calm].max() <= LEAVE + 0.9 + 1.0 + 0.05, name
        assert (c["H"] - c["Z"]).min() >= LEAVE - TOL


def test_stepup_matters():
    """broken input for the terrace bound of test_flat_tool (1.1 mm): the same part without step-up levels is over it"""
    a, b = (plan(CAP, tool(), stepup=u)[1]["excess_max_mm"] for u in (1.0, None))
    assert a <= 1.1 < b and b > a + 0.5


def test_entries(flat_runs):
    for n in ("dome", "boss"):
        assert flat_runs[n][1]["helix"] == 0 and flat_runs[n][1]["ramps"] == 0 and flat_runs[n][1]["open_entries"] > 0
    assert flat_runs["pocket"][1]["helix"] > 0


def test_replay_catches_broken_programs(flat_runs):
    import copy
    p = PARTS["pocket"]
    base = flat_runs["pocket"][0].moves
    base = base[:next(i for i, m in enumerate(base) if m["type"] != "tool" and m["end"][2] < -3.2)]      # the first three levels are enough

    def moved(dx, dz):
        ms = copy.deepcopy(base)
        for m in ms:
            if m["type"] != "tool":
                m["start"], m["end"] = ((v[0] + dx, v[1], v[2] + dz) for v in (m["start"], m["end"]))
                if "center" in m:
                    m["center"] = (m["center"][0] + dx, m["center"][1])
        return replay(ms, p, tool(), p["top"])
    assert moved(0.5, 0)["gap"] < LEAVE - TOL
    assert moved(0, -0.1)["gap"] < LEAVE - TOL
    down = [m for m in base if m["type"] == "tool" or not m["tag"].endswith("_entry")]       # helix taken out: the next move drops straight in
    jump = []
    for a, b in zip(down, down[1:] + [None]):
        jump.append(a)
        if b and a["type"] != "tool" and b["type"] != "tool" and math.dist(a["end"], b["start"]) > 1e-6:
            e = (*b["start"][:2], a["end"][2])
            jump += [cam._mv("rapid", a["end"], e), cam._mv("line", e, b["start"], 100, "x")]
    assert replay(jump, p, tool(), p["top"])["plunge"] > 0.5
    low = [dict(m, start=(*m["start"][:2], min(m["start"][2], -0.5)), end=(*m["end"][:2], min(m["end"][2], -0.5))) if m["type"] == "rapid" else m for m in base]
    assert replay(low, p, tool(), p["top"])["rapid_hit"] > 0.1


def test_engagement_limit_is_measured():
    """the same part planned at 130 deg must fail the 80 deg check, and a stepover is honoured as its angle"""
    p = PARTS["boss"]
    pr, _ = plan(p, tool(), max_engagement_deg=130.0)
    assert LIMIT + BIAS < replay(pr.moves, p, tool(), p["top"])["eng"]["rough"] <= 130 + BIAS
    _, s = plan(CAP, tool(), max_engagement_deg=None, stepover=1.5)
    assert abs(s["limit_deg"] - 60.0) < 1e-6 and s["engagement_max_deg"]["rough"] <= 60.0


@pytest.mark.parametrize("name,t", [("pocket", tool("bull", rc=1.0)), ("cap", tool("ball")), ("boss", tool("bull", rc=1.0))])
def test_rounded_tools(name, t):
    p = {**PARTS, "cap": CAP}[name]
    pr, s = plan(p, t)
    c = replay(pr.moves, p, t, p["top"])
    print(name, t.kind, brief(c), s["engagement_max_deg"], s["excess_max_mm"], s["left_mm2"], s["unreached"])
    judge(s, c, p["top"], extra=0.3, rounded=True)
    assert c["over"] < 5e-3 and c["eng"]["rough"] < 130                                      # known limit: rare samples between the planner's heights
    assert s["excess_max_mm"] <= 1.0 + 0.25 + 0.1                                            # stepup + cusp


def test_rest_roughing():
    """a 10 mm tool first, then a 5 mm tool on what is left: less cutting than the 5 mm tool alone, same bounds, leftovers of the big tool gone"""
    p, big, small = PARTS["pocket"], tool(d=10.0), tool(d=5.0, tid=2)
    pr, s1 = plan(p, big)
    c1 = replay(pr.moves, p, big, p["top"])
    n = len(pr.moves)
    pr, s2 = plan(p, small, prog=pr, stock=s1["stock_after"], tag="rest")
    c2 = replay(pr.moves[n:], p, small, p["top"], H=c1["H"])
    c2["eng"] = {k.replace("rest", "rough"): v for k, v in c2["eng"].items()}
    print(brief(c2), s2["engagement_max_deg"], s2["excess_max_mm"], s2["unreached"])
    judge(s1, c1, p["top"])
    from scipy.ndimage import binary_erosion
    # the big tool leaves wall skins thinner than a planner pixel, higher than a level: nothing 3 replay pixels wide is cut deeper than stepdown
    wide = np.ones((3, 3))
    assert not binary_erosion(c2["deep"] > 3.05, wide).any()
    assert binary_erosion(c2["deep"] > 2.0, wide).any()                                      # (the same test does see a real 2.47 mm cut)
    c2["depth"] = {}
    judge(s2, c2, p["top"])
    alone = plan(p, small)
    Q, kind, _ = samples(alone[0].moves)
    ln = float(np.linalg.norm(np.diff(Q[kind == 1], axis=0), axis=1).sum())
    assert c2["len_mm"] < 0.6 * ln, (c2["len_mm"], ln)
    assert (s2["stock_after"].z - s1["stock_after"].z).max() <= 1e-9 and s2["volume_removed_mm3"] > 50
    assert s2["excess_max_mm"] <= 1.1


def test_shank_and_holder(flat_runs):
    """a holder that would hit the block beside the pocket: levels below its reach are skipped and reported, and the replay agrees both ways"""
    p = PARTS["pocket"]
    t = tool(flute_len=3.0, shank_d=6.0, holder=[[4.0, 30.0, 16.0]])
    pr, s = plan(p, t)
    c = replay(pr.moves, p, t, p["top"])
    judge(s, c, p["top"])
    assert any(u["reason"] == "shank/holder" for u in s["unreached"])
    assert (s["stock_after"].z - s["machinable"].z).max() > 1.0
    assert replay(flat_runs["pocket"][0].moves, p, t, p["top"], neng=1)["body_hit"] > 0.5                             # broken input: planned without the holder


def test_narrow_slot_is_reported():
    """a closed slot barely wider than the cutter cannot hold the limit: thin ramped layers with their own tag"""
    def f(x, y):
        return np.where((abs(x) < 12.0) & (abs(y) < 3.9), -3.0, 0.0)
    o = _rect(0, 0, 12.0, 3.9, 1e-3)
    p = {"b": (-18, -9, 18, 9), "f": f, "edges": np.c_[o, 0 * o[:, 0]], "top": 0.0}
    pr, s = plan(p, tool(), stepup=None)
    c = replay(pr.moves, p, tool(), 0.0)
    print(brief(c), s["engagement_max_deg"], s["ramps"], s["helix"])
    judge(s, c, 0.0)
    assert s["ramps"] > 0 and s["engagement_max_deg"]["rough_slot"] > LIMIT and c["eng"]["rough_slot"] > LIMIT
    assert c["depth"]["rough_slot"] <= 0.6 + 0.05 and s["left_mm2"] == 0.0


@pytest.mark.parametrize("seed,t", [(4, tool(d=8.0)), (10, tool())])
def test_wavy_ground_cut_by_the_block_edge(seed, t):
    """random waves that run out through the block's sides: these seeds once gave a gouge at the rim (4) and a rapid through a thin fin (10)"""
    g = np.random.default_rng(seed)
    a, ph, am, (x0, y0) = g.normal(0, 0.36, (5, 2)), g.uniform(0, 6, 5), g.uniform(0.5, 2, 5), g.uniform(-40, 40, 2)
    p = {"b": (x0, y0, x0 + 30, y0 + 26), "edges": np.zeros((0, 3)), "top": 0.4,
         "f": lambda x, y: np.minimum(-2.5 + sum(m * np.sin(u[0] * x + u[1] * y + q) for m, u, q in zip(am, a, ph)), 0.0)}
    pr, s = plan(p, t)
    c = replay(pr.moves, p, t, p["top"])
    print(seed, brief(c), s["excess_max_mm"], s["unreached"])
    judge(s, c, p["top"])
    assert s["left_mm2"] < 1.0 and s["excess_max_mm"] < 1.6                                  # a stepup, plus one where a dip is too small to enter


def test_z_floor():
    p = PARTS["boss"]
    pr, s = plan(p, tool(), z_floor=-4.0)
    assert min(m["end"][2] for m in pr.moves if m["type"] != "tool") == pytest.approx(-4.0) and s["stock_after"].z.min() >= -4.0 - 1e-9


def test_bad_inputs():
    p = PARTS["boss"]
    for kw in (dict(stepover=1.0), dict(stepdown=30.0), dict(leave=-1), dict(max_engagement_deg=5.0), dict(prog=cam.Program(safe_z=0.5))):
        with pytest.raises(ValueError):
            plan(p, tool(), **kw)
    with pytest.raises(ValueError):
        plan(p, K.Tool3(1, 6.0, kind="flat"))                                                # no feed


def test_gcode_round_trip(flat_runs):
    pr, _, c = flat_runs["boss"]
    q = cam.parse_gcode(cam.write_gcode(pr))
    assert not q["errors"]
    assert q["moves"][0]["type"] == "rapid"                                                  # from the parser's own origin to safe_z
    c2 = replay(q["moves"][1:], PARTS["boss"], tool(), PARTS["boss"]["top"])
    assert abs(c2["gap"] - c["gap"]) < 2e-3 and np.abs(c2["H"] - c["H"]).mean() < 1e-3


def test_a_long_slot_is_ramped_in_straight_moves():
    """a slot as wide as the cutter: every ramp along it is one move, not one per planning step; and slivers thinner than a pixel go on to the next cutter"""
    p = {"b": (-36, -9, 36, 9), "f": lambda x, y: np.where((abs(x) < 30.0) & (abs(y) < 3.9), -3.0, 0.0), "top": 0.0}
    prog, s = plan(p, tool(), stepup=None)
    slot = [m for m in prog.moves if m.get("tag") == "rough_slot"]
    assert s["ramps"] and 0 < len(slot) < 200 and max(math.dist(m["start"], m["end"]) for m in slot) > 40
    after = s["stock_after"]
    assert (after.standing >= after.z - 1e-9).all() and (after.standing > after.z + 0.01).any()
