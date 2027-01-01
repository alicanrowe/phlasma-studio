#!/usr/bin/env python3
"""Clash test of every move the firmware makes, against the CAD solids. The CAD is private and is given by path; only the list of moves that came out clear is
written, to firmware/safe_envelopes.json, and tests/test_stinger_firmware.py checks that the firmware still makes no other move.

  python3 tools/firmware_sweep.py --cad <folder with stinger.py> --cache <file.pkl> [--wear 0 8.7] [--out firmware/safe_envelopes.json]

Moves come from stinger_run.py run against sim_machine.py: all six chambers, calibration, flattening, oil, camera, for new stones and for stones worn 8.7 mm (with the 0.3 mm dish that is the runner's limit of 9),
plus the safe start (Y to the front, Z up, X) from every one of those places, which is where an e-stop can leave the machine.
Each move is followed by conservative advancement: the distance between the two sides is measured and the move goes on by no more than that distance
(0.5 mm at least), so nothing thicker than 0.5 mm can be jumped. The bed gives way under the press as the springs do: contact partners touch, nothing else may.
It cannot see: cables, tubes, the cable chain and the gas strut (left out), parts the CAD doesn't have."""
import argparse, hashlib, json, math, os, pickle, re, sys, time
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
FW = HERE.parent / "firmware"
MECH = re.compile(r"rail|lead screw|T8 nut|nut block|belt|idler|strut|chain|tubing|coupler|collar|stepper\|stepper shaft|suction|motor spacer|LMK?8UU|bed rod|bed spring|608|shim|load cell|tongue.*Z|Z tongue|label|stamp", re.I)
TRIM = 0.4                                        # deg: the largest seat error calibration accepts
LOOSE = re.compile(r"tubing|chain|strut|label|stamp|FPC ribbon", re.I)


def build_cache(cad, path):
    sys.path[:0] = [str(cad), str(cad / "kit")]; here = os.getcwd(); os.chdir(cad)
    import stinger as S, trimesh
    def mesh(s):
        for tol in ((0.05, 0.15), (0.03, 0.12), (0.02, 0.1), (0.1, 0.3), (0.01, 0.05)):
            v, f = s.tessellate(*tol); o = trimesh.Trimesh(np.array([[q.X, q.Y, q.Z] for q in v]), np.array(f), process=True)
            if o.is_volume:
                return o
        trimesh.repair.fill_holes(o); trimesh.repair.fix_normals(o)
        return o
    def closed(n, o):
        if o.is_volume:
            return o
        print("no watertight mesh, its convex hull is used (larger, so on the safe side):", n); return o.convex_hull
    def conv(items):
        return [(n, [(np.array(q.vertices), np.array(q.faces)) for q in (closed(n, mesh(t)) for t in s.solids())]) for n, s, m in items if not str(m).startswith("ext|")]
    def one(items):                                  # one entry per solid: a screw set is one part in the CAD but its screws move with different plates
        return [(n, q, m) for n, s, m in items if not str(m).startswith("ext|") for q in s.solids()]
    def box(items):
        return np.array([[getattr(getattr(s.bounding_box(), a), c) for a in ("min", "max") for c in "XYZ"] for n, s, m in items])
    D = {"drum": conv(S.drum(0)) + conv(S.chambers(0)), "cradle": conv(S.cradle(0, 90.0))}
    t0 = one(S.stone_table(0, 0, 0, 0, 0)); b0 = box(t0); D["table"] = conv(t0)
    D["moves"] = [(abs(a).max() > 1, abs(b).max() > 1, abs(c).max() > 1, abs(d).max() > 1) for a, b, c, d in zip(*(box(one(S.stone_table(*q))) - b0 for q in ((5, 0), (0, 7), (0, 0, 3), (0, 0, 0, 3))))]
    y0 = one(S.y_drive(0)); D["ydrive"] = conv(y0); D["ymoves"] = [abs(v).max() > 1 for v in box(one(S.y_drive(7))) - box(y0)]
    f0 = one(S.frame(25.0, S.Z_SWING)); D["frame"] = conv(f0); D["fmoves"] = [abs(v[2]) > 1 and abs(v[5]) > 1 for v in box(one(S.frame(25.0, S.Z_SWING + 4))) - box(f0)]
    D["const"] = {k: getattr(S, k) for k in "T_Y U_T V_T PROJ RC Z_SWING".split()}; D["cad"] = hashlib.sha256((cad / "stinger.py").read_bytes()).hexdigest()[:16]
    os.chdir(here); pickle.dump(D, open(path, "wb")); return D


class World:
    def __init__(self, D, wear):
        import manifold3d as M
        self.M, self.K, self.D, self.wear = M, D["const"], D, wear
        P = json.load(open(FW / "poses.json")); self.P = P; self.top = P["geometry"]["stone_top"] - wear
        man = lambda vf: M.Manifold(M.Mesh(vf[0].astype(np.float32), vf[1].astype(np.uint32)))
        self.parts = {g: [(n, [man(x) for x in s]) for n, s in D[g]] for g in ("drum", "cradle", "table", "ydrive", "frame")}
        g = {k: [] for k in ("y", "xy", "bed", "stones", "tongue", "plate", "felt", "static", "z", "s_y", "s_xy", "s_bed", "s_static", "s_z")}
        def add(k, n, s, drive=True):
            if not LOOSE.search(n):
                g[k] += s
            if drive and not MECH.search(n):
                g["s_" + k] += s
        for (n, s), (mx, my, dr, ri) in zip(self.parts["table"], D["moves"]):
            if "Ohishi" in n:
                if "stamp" not in n:
                    g["stones"] += [q.trim_by_plane((0, 0, -1), -self.top) for q in s]
            elif "Dia-Sharp" in n: g["plate"] += s
            elif "felt" in n: g["felt"] += s
            elif ri: g["tongue"] += s
            elif not mx: add("y" if my else "static", n, s)
            # everything that stands on the bed plate goes down with it, also where the CAD draws the bridge top at a fixed height
            elif dr or re.match(r"bridge|holder|camera|rinse|air jet|mist|joint|tube", n): add("bed", n, s)
            else: add("xy", n, s)
        for (n, s), m in zip(self.parts["ydrive"], D["ymoves"]): add("y" if m else "static", n, s)
        for (n, s), m in zip(self.parts["frame"], D["fmoves"]): add("z" if m else "static", n, s)
        self.g = {k: self.pack(v) for k, v in g.items() if v}
        self.cache = {}; self.R = 0.0; self.head(0.0, 0.0)

    @staticmethod
    def pack(v, T=None):
        """solids and their bounding boxes, moved by T"""
        v = [q.transform(T) for q in v] if T is not None else [q.simplify(0.02) for q in v]
        return v, np.array([q.bounding_box() for q in v])

    def L(self, p):
        a = math.radians(-p); c, s = math.cos(a), math.sin(a); K = self.K; y0, z0 = -(K["U_T"] - K["PROJ"]), -K["V_T"]
        return np.array([[1, 0, 0, 0], [0, c, -s, K["T_Y"] + c * y0 - s * z0], [0, s, c, s * y0 + c * z0]], float)

    def head(self, p, drum):
        """(drum with its chisels but the firing blade, firing blade, big diamond plate, cradle) at pitch p and trunnion height 0, drum turned by `drum` deg"""
        key = (round(p, 4), round(drum, 3))
        if key not in self.cache:
            M = self.M; a = math.radians(drum); c, s = math.cos(a), math.sin(a); RC = self.K["RC"]
            rot = np.array([[c, 0, s, -s * RC], [0, 1, 0, 0], [-s, 0, c, RC - c * RC]], float); k = round(-drum / 60.0) % 6
            rest, blade, plate, cradle = [], [], [], []
            for n, sol in self.parts["drum"]:
                (blade if n == f"chisel blade {k}" else rest).extend(q.transform(rot) for q in sol)
            for n, sol in self.parts["cradle"]:
                (plate if "Dia-Flat" in n else cradle).extend(sol)
            T = self.L(p); u = lambda v: self.pack(v, T)
            self.cache = dict(list(self.cache.items())[-40:])
            self.cache[key] = (u(rest), u(blade), u(plate), u(cradle))
            if not self.R:
                self.R = max(np.hypot(*(np.asarray(q.to_mesh().vert_properties)[:, 1:3] - [self.K["T_Y"], 0]).T).max() for g in self.cache[key] for q in g[0])
        return self.cache[key]

    def give(self, p, k, X, Y, Z, touch):
        """(bed drop, holder rise, contact?) when the tool is at or past first contact `touch` = {mode: z} and really over the work"""
        g = self.P["geometry"]; sx, sy = g["stone_half"]
        if p < -80:
            d = touch["flatten"] - Z; over = abs(Y - self.P["flatten"][4]) < sy + 51.0
            return (max(0.0, d), 0.0, True) if over and d > -0.3 else (0.0, 0.0, False)
        if abs(p) < 5 and Y < -60:
            import stinger_run as R
            back = R.expected("back", {}, pitch=p)                  # this CAD blade has no seat error, so it meets the plate where an untilted one does at this pitch
            for n, sh in (("back", 75.5 + 13), ("oil", 17.0 + 13)):
                if abs(X - (self.P[n][5])) < sh and Z > touch[n] - touch["back"] + back - 2.2:
                    return 0.0, max(0.0, Z - back) if n == "back" else 0.0, True
        if p > 15:
            d = self.top - self.head(p, -60.0 * k)[1][1][:, 2].min() - Z; over = any(abs(X - s) < sx + 13 for s in self.P["stone_x"]) and abs(Y - self.P["hone"][4]) < sy + 2
            return (max(0.0, d), 0.0, True) if over and d > -0.3 else (0.0, 0.0, False)
        return 0.0, 0.0, False

    PAIRS = [(a, b) for a in ("drum", "blade", "flat plate", "cradle") for b in ("y", "xy", "bed", "stones", "tongue", "plate", "felt", "static")] + \
            [("z", b) for b in ("y", "xy", "bed", "stones", "tongue", "plate", "felt", "static")] + [(b, "static") for b in ("y", "xy", "bed")]
    WORK = {("blade", "stones"), ("flat plate", "stones"), ("blade", "plate"), ("blade", "felt")}
    NEAR = 4.0                                          # mm: solids whose boxes are further apart are not measured, their box distance is used (never more than the true one)

    def near(self, A, a, B, b):
        """(least distance or a lower bound of it, overlap volume) between two lists of solids moved by a and b"""
        (sa, ba), (sb, bb) = A, B; d = np.subtract(b, a)
        lo, hi = bb[:, :3] + d, bb[:, 3:] + d
        q = np.maximum(np.maximum(ba[:, None, :3] - hi[None], lo[None] - ba[:, None, 3:]), 0.0); q = np.sqrt((q * q).sum(2))
        best, vol = self.NEAR, 0.0
        for i, j in np.argwhere(q < self.NEAR)[np.argsort(q[q < self.NEAR])]:
            if q[i, j] >= best:
                break
            t = sb[j].translate(d); g = sa[i].min_gap(t, best + 0.01)
            if g <= 0:
                vol += (sa[i] ^ t).volume()
            best = min(best, g)
        return (best if q.min() < self.NEAR else float(q.min())), vol

    def gaps(self, p, k, X, Y, Z, touch, drum, pairs):
        """{pair: (gap, clash volume)}; partners in contact on purpose are left out"""
        drop, rise, hit = self.give(p, k, X, Y, Z, touch); g = self.g; out = {}
        dz = Z - self.K["Z_SWING"]
        off = {"y": (0, Y, 0), "xy": (X, Y, 0), "bed": (X, Y, -drop), "stones": (X, Y, -drop), "tongue": (X, Y, rise - drop), "plate": (X, Y, rise - drop), "felt": (X, Y, rise - drop), "static": (0, 0, 0), "z": (0, 0, dz)}
        head = dict(zip(("drum", "blade", "flat plate", "cradle"), self.head(p, -60.0 * k if drum is None else drum)))
        for a, b in pairs:
            if hit and (a, b) in self.WORK:
                continue
            drive = b == "static" and a not in head                     # rails, screws and belts touch their own carriages
            A, ta = (head[a], (0, 0, Z)) if a in head else (g["s_" + a if drive else a], off[a])
            B, tb = g["s_static" if drive else b], off[b]
            q, v = self.near(A, ta, B, tb)
            out[a, b] = (q, v)
        return out

    def follow(self, m, touch):
        """conservative advancement along one move -> (least gap, clash or None)"""
        a, b = np.array(m["a"], float), np.array(m["b"], float); k = m["chamber"]
        if m["kind"] == "turn":
            length, at = abs(m["pitch_to"] - m["pitch"]), lambda s: (m["pitch"] + s * (m["pitch_to"] - m["pitch"]), None, a)
        elif m["kind"] == "index":
            length, at = 60.0 * m["n"], lambda s: (m["pitch"], -60.0 * k - s * 60.0 * m["n"], a)
        else:
            length, at = float(np.linalg.norm(b - a)), lambda s: (m["pitch"], None, a + s * (b - a))
        moved = {"turn": {"drum", "blade", "flat plate", "cradle"}, "index": {"drum", "blade"}}.get(m["kind"])
        due = {q: 0.0 for q in self.PAIRS if (moved is None or moved & set(q)) and (k == 0 or set(q) & {"drum", "blade"})}       # the rest does not change with the chamber
        scale = 1.0 if m["kind"] in ("move", "home") else math.radians(self.R if m["kind"] == "turn" else 110.0)       # mm of travel per mm or deg of s
        s, least = 0.0, 99.0
        while True:                                     # each pair is looked at again only when the move has used up the gap it had
            p, drum, xyz = at(s / length if length else 0.0)
            now = [q for q, t in due.items() if t <= s + 1e-9]
            r = self.gaps(p, k, *xyz, touch, drum, now)
            bad = [(round(v, 1), *q) for q, (g, v) in r.items() if v > 1.0]
            if bad:
                return 0.0, dict(at=[round(float(v), 2) for v in xyz], pitch=round(p, 2), pairs=sorted(bad, reverse=True)[:4])
            for q in now:
                g = r[q][0] if q in r else 0.0          # a working contact is looked at again at once: it may end
                least = min([least] + [g] * (q in r)); due[q] = s + max(0.5, 0.95 * g) / scale
            if s >= length:
                return round(least, 2), None
            s = min(length, min(due.values()))


def firmware_moves(wear):
    """unique moves of every job the runner can do, and the safe start from every place along them"""
    sys.path.insert(0, str(FW))
    import stinger_run as R, sim_machine as SM
    moves = []
    for args, trim in ((["--chambers", "0-5"], 0.0), (["--chambers", "0-5"], TRIM), (["--chambers", "0-5"], -TRIM), (["--flatten"], 0.0), (["--calibrate"], 0.0)):
        m = SM.SimMachine(wear=(wear,) * 3, tilt=(trim,) * 6, dish=(0.3,) * 3 if "--flatten" in args else (0.0,) * 3)
        cal = json.loads(json.dumps(SM.SIM_CAL)); cal["stone_wear_mm"] = [wear] * 3; cal["chamber_trim_deg"] = [trim] * 6
        R.job(m, R.build_args(args), cal); moves += m.moves
    for m in moves:                                                   # the encoder trim leaves thousandths of a degree
        m["pitch"] = round(m["pitch"], 1) + 0.0; m["pitch_to"] = round(m["pitch_to"], 1) + 0.0 if "pitch_to" in m else None; m.setdefault("n", None)
    touch = {k: v - (wear if k in ("hone", "micro", "flatten") else 0.0) for k, v in R.POSES["contact_z"].items()}
    lines, other = {}, {}
    def add(p, k, a, b):
        d = [i for i in range(3) if abs(a[i] - b[i]) > 1e-6]
        if len(d) == 1:                                             # along one axis: overlapping stretches of the same line become one
            i = d[0]; lines.setdefault((p, k, i, *(round(a[j], 2) for j in range(3) if j != i)), []).append(sorted((round(a[i], 2), round(b[i], 2))))
        elif d:
            a, b = sorted(([round(v, 2) for v in a], [round(v, 2) for v in b])); other[("move", p, None, None, k, *a, *b)] = dict(kind="move", pitch=p, pitch_to=None, n=None, chamber=k, a=a, b=b)
    rear = {}
    def park(p, k, x, y, z):                                        # an e-stop can leave the machine here; only the rearmost table position matters, Y+ sweeps the rest
        q = (p, k, round(x, 2), round(z, 2)); rear[q] = min(rear.get(q, 1e9), y)
    for m in moves:
        a, b, p, k = m["a"], m["b"], m["pitch"], m["chamber"]
        if m["kind"] in ("turn", "index"):
            if m["pitch_to"] != p:
                x = [round(v, 2) for v in a]; lo, hi = (p, m["pitch_to"]) if m["kind"] == "index" else sorted((p, m["pitch_to"]))
                other[(m["kind"], lo, hi, m.get("n"), k, *x)] = dict(kind=m["kind"], pitch=lo, pitch_to=hi, n=m.get("n"), chamber=k, a=x, b=x)
            continue
        add(p, k, a, b)
        if abs(p) <= 0.5 and p not in (0.0, 0.4, -0.4, 0.5, -0.5):
            continue                                                # the calibration sweep's steps in between: same place, 0.05 deg apart
        for q in (a, b):
            park(p, k, *q)
        for i in range(1, int(abs(b[2] - a[2]) // 30) + 1):
            f = i / (int(abs(b[2] - a[2]) // 30) + 1); park(p, k, *(u + (v - u) * f for u, v in zip(a, b)))
    for (p, k, x, z), y in rear.items():
        add(p, k, (x, y, z), (x, 122.0, z)); add(p, k, (x, 122.0, z), (x, 122.0, 436.0)); add(p, k, (x, 122.0, 436.0), (-111.0, 122.0, 436.0))
    out = list(other.values())
    for (p, k, i, *fix), spans in lines.items():
        spans.sort(); merged = [spans[0][:]]
        for u, v in spans[1:]:
            if u <= merged[-1][1] + 0.011:
                merged[-1][1] = max(v, merged[-1][1])
            else:
                merged.append([u, v])
        for u, v in merged:
            a, b = list(fix), list(fix); a.insert(i, u); b.insert(i, v); out.append(dict(kind="move", pitch=p, pitch_to=None, n=None, chamber=k, a=a, b=b))
    return out, touch


def covered(m, seg):
    """is move m inside one of the cleared segments [kind, pitch, pitch_to, n, a, b, chambers, gap]?"""
    for kind, p, pt, n, a, b, ch, _ in seg:
        if kind != m["kind"] or abs(p - m["pitch"]) > 0.051 or m["chamber"] not in ch or n != m["n"]:
            continue
        if kind != "move":
            if abs((pt or 0) - (m["pitch_to"] or 0)) < 0.051 and max(abs(u - v) for u, v in zip(a, m["a"])) < 0.05:
                return True
            continue
        d = [v - u for u, v in zip(a, b)]; L2 = sum(v * v for v in d)
        ok = True
        for q in (m["a"], m["b"]):
            f = min(1.0, max(0.0, sum((w - u) * v for u, v, w in zip(a, d, q)) / L2))
            ok &= max(abs(u + f * v - w) for u, v, w in zip(a, d, q)) < 0.05
        if ok:
            return True
    return False


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--cad", required=True); ap.add_argument("--cache", required=True); ap.add_argument("--wear", type=float, nargs="*", default=[0.0, 8.7])
    ap.add_argument("--out"); ap.add_argument("--chambers", default="012345"); ap.add_argument("--list", action="store_true")
    ap.add_argument("--part", help="keep this run's results here, to be joined by --merge"); ap.add_argument("--merge", nargs="*", help="results of --part runs: join them into --out")
    a = ap.parse_args()
    cache = Path(a.cache)
    D = pickle.load(open(cache, "rb")) if cache.exists() else build_cache(Path(a.cad).resolve(), cache)
    res, bad = [], 0
    if a.merge:
        for q in map(json.load, map(open, a.merge)):
            bad += q["bad"]; res += q["res"]
        a.wear = sorted({r["wear"] for r in res})
    for w in [] if a.merge else a.wear:
        W = World(D, w); mv, touch = firmware_moves(w); mv = [m for m in mv if str(m["chamber"]) in a.chambers and (w == a.wear[0] or m["chamber"] == 0)]      # the worn case once, with the 1 in chisel
        t = time.time()
        mv.sort(key=lambda m: (m["chamber"], m["pitch"]))
        print(f"wear {w}: {len(mv)} moves", flush=True)
        if a.list:
            continue
        for i, m in enumerate(mv):
            g, c = W.follow(m, touch)
            if c:
                bad += 1; print("CLASH", m, c, flush=True)
            else:
                res.append({**m, "wear": w, "gap": g})
            if i % 50 == 49:
                print(f"  {i + 1}/{len(mv)} {time.time() - t:.0f} s", flush=True)
        print(f"wear {w}: least gap {min(r['gap'] for r in res if r['wear'] == w)} mm, {time.time() - t:.0f} s", flush=True)
    print("clashes:", bad)
    if a.part:
        json.dump({"bad": bad, "res": res}, open(a.part, "w"))
    if a.out and not bad:
        seg = {}
        for r in res:
            key = json.dumps([r["kind"], r["pitch"], r["pitch_to"], r["n"], r["a"], r["b"]]); s = seg.setdefault(key, [[], 99.0]); s[0] = sorted({*s[0], r["chamber"]}); s[1] = min(s[1], r["gap"])
        doc = {"_about": "moves that tools/firmware_sweep.py followed through the private CAD without a clash: [kind, pitch, pitch_to, index n, from XYZ, to XYZ, chambers, least gap mm (a lower bound from 4 up)]. Simulation only.",
               "cad_sha256": D["cad"], "poses_sha256": hashlib.sha256((FW / "poses.json").read_bytes()).hexdigest()[:16], "wear_mm": a.wear}
        Path(a.out).write_text(json.dumps(doc)[:-1] + ', "moves": [\n' + ",\n".join(json.dumps(json.loads(k) + v) for k, v in seg.items()) + "\n]}\n")
        print("wrote", a.out, len(seg))
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
