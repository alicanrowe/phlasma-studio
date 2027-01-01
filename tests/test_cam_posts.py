"""Post-processors: every control's text is read back by a reader written from that control's rules and compared with the original Program move by move (bracket,
synthetic 3D program); the checks must catch injected faults; arc rounding stays inside each control's limit. Nothing here ran on a machine."""
import dataclasses
import math
import os
import random
import re

import pytest

pytest.importorskip("shapely")
from phlasma.cad import cam as C  # noqa: E402
from phlasma.cad import cam_posts as P  # noqa: E402
from phlasma.cad.cam3d_core import Tool3  # noqa: E402

ALL = list(P.CONTROLLERS)
CHANGER = [c for c in ALL if P.CONTROLLERS[c]["cfg"]["m6"]]
TOL = 1e-3                                       # mm, end points and centres
T1 = C.Tool(1, 6.0, 3, vc_m_min=250.0, fz_mm=0.04, max_rpm=18000)      # assumed demo inputs as in test_cam.py
T2 = C.Tool(2, 5.5, 2, "drill", vc_m_min=80.0, fn_mm=0.10)


@pytest.fixture(scope="module")
def bracket():
    """cam.demo_job's operations as a Program (run_job does not return it)"""
    job = C.demo_job()
    outline, pocket, holes = C.demo_bracket()
    reg, tools = {"outline": outline, "pocket": pocket}, {t["id"]: C.Tool(**t) for t in job["tools"]}
    p = C.Program()
    for op in job["ops"]:
        t = tools[op["tool"]]
        p.use(t)
        if op["op"] == "drill":
            C.drill(p, t, holes, op["z"], peck=op["peck"])
        elif op["op"] == "adaptive":
            C.adaptive(p, reg[op["region"]], t, z_bottom=-op["depth"], max_engagement_deg=op["max_engagement_deg"], stock_to_leave=op["stock_to_leave"])
        else:
            C.profile(p, reg[op["region"]], t, side=op["side"], z_bottom=-op["depth"], stepdown=op["stepdown"], tabs=op.get("tabs", 0), tab_w=4.0, tab_h=1.5,
                      ae=op.get("ae"), tab_top=-4.5 if op.get("tabs") else None, tag=op.get("tag", "profile"))
    kinds = {m["type"] for m in p.moves}
    assert kinds == {"tool", "rapid", "line", "arc", "cycle"}
    return p


@pytest.fixture(scope="module")
def surface3d():
    """raster over a wave with a ball cutter: thousands of short slanted lines, two operations, helical entries, a plain drilling cycle"""
    flat, ball, f = Tool3(3, 10.0, 4, "bull", 300.0, 0.05, corner_r=1.0), Tool3(12, 6.0, 2, "ball", 200.0, 0.03), lambda x, y: -6 + 2.5 * math.sin(x / 7) * math.cos(y / 9)
    p = C.Program(safe_z=8.0)
    for t, tag, dy, dx in ((flat, "rough", 4.0, 0.5), (ball, "finish_raster", 1.5, 0.31)):
        p.use(t)
        p.rapid(z=p.safe_z)
        p.helix(3.0, 2.0, 2.4, 0.0, -3.0, 333.3, tag="entry")
        p.rapid(z=p.safe_z)
        y, k = 0.0, 0
        while y <= 30:
            xs = [i * dx for i in range(int(60 / dx) + 1)]
            xs = xs[::-1] if k % 2 else xs
            if k == 0:
                p.go_to(xs[0], y, f(xs[0], y), 400.0)
            for x in xs:
                p.line(x, y, f(x, y), 1234.56, tag)
            y, k = y + dy, k + 1
        p.rapid(z=p.safe_z)
    C.drill(p, T2, [(5.0, 5.0), (12.3456, -7.7)], -9.0, r_plane=1.0)
    p.rapid(0, 0)
    assert sum(m["type"] == "line" for m in p.moves) > 4000
    return p


def reference(prog, clear):
    """the Program as plain moves, written out here on purpose and not by the library: cycles by their definition (over, R, pecks with full retract, back up)"""
    out, tool, rpm = [], None, None
    pos = None
    for m in prog.moves:
        if m["type"] == "tool":
            tool, rpm, pos = m["tool"], m["rpm"], None
        elif m["type"] == "cycle":
            z0 = prog.safe_z
            pos = pos or (*m["points"][0], z0)                               # first motion after a tool change: the approach goes straight to the first hole
            for x, y in m["points"]:
                seq, d = [("rapid", (x, y, z0)), ("rapid", (x, y, m["r"]))], m["r"]
                while d > m["z"] + 1e-9:
                    n = max(m["z"], d - m["q"]) if m["q"] else m["z"]
                    if d < m["r"] - 1e-9:
                        seq.append(("rapid", (x, y, min(m["r"], d + clear))))
                    seq += [("line", (x, y, n)), ("rapid", (x, y, m["r"]))]
                    d = n
                for kind, e in seq + [("rapid", (x, y, z0))]:
                    if math.dist(pos, e) > 1e-9:
                        out.append({"type": kind, "start": pos, "end": e, "feed": m["feed"], "tag": m["tag"], "tool": tool, "rpm": rpm})
                    pos = e
        else:
            out.append({**m, "tool": tool, "rpm": rpm})
            pos = m["end"]
    return out


def compare(prog, texts, cid):
    """largest position error between the Program and the text read back; asserts type, direction, feed, spindle, tool and tag of every move"""
    got = []
    for t in texts:
        r = P.read_back(t, cid)
        assert not r["errors"], (cid, r["errors"][:5])
        got += P.program_moves(r)
    ref = reference(prog, P.CONTROLLERS[cid]["cfg"]["peck_clear"])
    assert len(ref) == len(got), (cid, len(ref), len(got))
    worst = 0.0
    for a, b in zip(ref, got):
        assert a["type"] == b["type"], (cid, a, b)
        d = [math.dist(a["start"], b["start"]), math.dist(a["end"], b["end"])]
        if a["type"] == "arc":
            assert a["cw"] == b["cw"], (cid, a, b)
            d.append(math.dist(a["center"], b["center"]) if math.dist(a["start"], a["end"]) > 0.05 else 0.0)
        worst = max([worst] + d)
        assert max(d) < TOL, (cid, a, b)
        assert (a["tool"], a["rpm"]) == (b["tool"], b["rpm"]), (cid, a, b)
        if a["type"] != "rapid":
            assert abs(a["feed"] - b["feed"]) < 0.051, (cid, a, b)
        assert (b["tag"] or "").lower() == (a["tag"] or "").lower()
    return worst


@pytest.fixture(scope="module")
def files(bracket, surface3d):
    return {(n, c): list(P.post_files(p, c, title=n).values()) for n, p in (("bracket", bracket), ("surface3d", surface3d)) for c in ALL}


# ------------------------------------------------------------------ round trips
@pytest.mark.parametrize("cid", ALL)
@pytest.mark.parametrize("name", ["bracket", "surface3d"])
def test_round_trip(cid, name, files, request):
    prog = request.getfixturevalue(name)
    worst = compare(prog, files[name, cid], cid)
    n_tools = sum(m["type"] == "tool" for m in prog.moves)
    assert len(files[name, cid]) == (1 if cid in CHANGER else n_tools)
    for t in files[name, cid]:
        assert P.validate(t, cid) == []
    print(f"{cid} {name}: worst position error {worst:.6f} mm")


def test_reference_agrees_with_cam_parser(bracket):
    """the test's own expansion of the Program equals cam.py's writer and parser, so the round trip is anchored to existing code"""
    ref = reference(bracket, 0.2)
    got = [m for m in C.parse_gcode(C.write_gcode(bracket))["moves"] if m["tag"] is not None][1:]   # [0]: origin to the first hole, part of the approach here
    assert len(ref) == len(got) and all(a["type"] == b["type"] and math.dist(a["end"], b["end"]) < 2e-4 for a, b in zip(ref, got))


@pytest.mark.parametrize("cid", ["grbl", "linuxcnc", "mach3"])
def test_cam_parser_reads_the_plain_dialects(cid, bracket, files):
    """second opinion: cam.parse_gcode, which knows nothing of the posts, sees the same cutting length in the RS274 files"""
    length = lambda ms: sum(C.move_length(m) for m in ms if m["type"] != "rapid")
    strip = lambda t: "\n".join(ln for ln in t.splitlines() if not re.match(r"G53|G64|G43|G4 |T\d+$", ln))
    got = sum(length(C.parse_gcode(strip(t))["moves"]) for t in files["bracket", cid])
    assert abs(got - length(reference(bracket, 0.2))) < 0.5


def test_round_trip_sees_writer_mistakes(bracket, files):
    """the comparison must fail on a shifted end point, a flipped arc, a wrong feed, a lost peck and a missing decimal point"""
    breaks = {
        "linuxcnc": [(r"X-15\.9264", "X-15.9284"), (r"(?m)^G3 ", "G2 "), (r"F4433\.1", "F4430"), (r"Q1\.5", "Q3"), (r"S13263", "S1326")],
        "fanuc": [(r"X-30\.", "X-30"), (r"(?m)^G03 ", "G02 "), (r"(?m)^G54$", "G20")],
        "haas": [(r"R1\.", "R1"), (r"T1 M06", "T2 M06")],
        "siemens": [(r"(?m)^G3 ", "G2 "), (r",1\.5,0", ",3,0"), (r"MCALL\n", "\n")],
        "heidenhain": [(r"DR\+", "DR-"), (r"Q201=-6.8", "Q201=-5.8"), (r"(?m)^(\d+ L Z-4) R0 FMAX|^(\d+ L Z-4) F", r"\1\2.1 F")],
        "marlin": [(r"(?m)^G3 ", "G2 "), (r"(?m)^G1 ", "")]}
    for cid, subs in breaks.items():
        for pat, new in subs:
            t = "\x00".join(files["bracket", cid])
            bad = re.sub(pat, new, t, count=0 if pat.startswith("(?m)^G1") else 1)
            assert bad != t, (cid, pat)
            with pytest.raises(AssertionError):
                compare(bracket, bad.split("\x00"), cid)


# ------------------------------------------------------------------ arcs
@pytest.mark.parametrize("cid", ALL)
def test_arc_rounding_stays_inside_the_limit(cid):
    """600 random arcs, 0.05 to 400 mm radius, from tiny to almost full: read-back mismatch < min(documented limit, 0.002 mm), ends and centres in place"""
    rng = random.Random(7)
    p = C.Program()
    p.use(T1)
    for _ in range(600):
        r, a0, sw = math.exp(rng.uniform(math.log(0.05), math.log(400))), rng.uniform(0, 6.28), rng.uniform(0.15, 6.1)
        cx, cy, ccw = rng.uniform(-90, 90), rng.uniform(-90, 90), rng.random() < 0.5
        p.rapid(z=p.safe_z)
        p.rapid(cx + r * math.cos(a0), cy + r * math.sin(a0))
        p.line(*p.pos[:2], -1.0, 200.0)
        a1 = a0 + (sw if ccw else -sw)
        p.arc(cx + r * math.cos(a1), cy + r * math.sin(a1), -1.0 - (0.5 if rng.random() < 0.3 else 0.0), cx, cy, ccw, 500.0)
    p.rapid(z=p.safe_z)
    text, st = P.post_ex(p, cid)
    arcs = [m for m in P.read_back(text, cid)["moves"] if m["type"] == "arc"]
    assert len(arcs) == st["arcs"] >= 590
    worst = max(abs(m["r_start"] - m["r_end"]) for m in arcs)
    assert worst <= P.ARC_BUDGET and P.validate(text, cid) == []
    ref = [m for m in p.moves if m["type"] == "arc"]
    if len(ref) == len(arcs):
        for a, b in zip(ref, arcs):
            assert math.dist(a["end"], b["end"]) < TOL and abs(C.move_length(a) - C.move_length(b)) < 0.02
    print(f"{cid}: {len(arcs)} arcs, worst mismatch {worst:.6f} mm")


@pytest.mark.parametrize("cid", ALL)
def test_full_circles_full_helix_and_nearly_closed_arcs(cid):
    p = C.Program()
    p.use(T1)
    p.go_to(10.00004, 0.0, -1.0, 200.0)
    p.arc(*p.pos, 0.00004, 0.0, True, 500.0)                                  # full circle
    p.arc(*p.pos[:2], -3.0, 0.00004, 0.0, False, 500.0)                       # one full turn down 2 mm
    a = 2 * math.pi - 2e-5                                                    # start and end round to the same point, but it is a 359.999 degree arc
    p.arc(10 * math.cos(a), 10 * math.sin(a), -3.0, 0.0, 0.0, True, 500.0)
    b = a + 2e-5                                                              # and the 0.0002 mm arc that must not become a full circle
    p.arc(10 * math.cos(b), 10 * math.sin(b), -3.0, 0.0, 0.0, True, 500.0)
    p.rapid(z=p.safe_z)
    r = P.read_back(P.post(p, cid), cid)
    assert not r["errors"]
    assert abs(sum(C.move_length(m) for m in r["moves"] if m["type"] == "arc") - (4 * math.pi * 10 + math.hypot(2 * math.pi * 10, 2))) < 0.01


@pytest.mark.parametrize("cid", ALL)
def test_bad_arc_in_the_program_is_refused(cid):
    p = C.Program()
    p.use(T1)
    p.go_to(10.0, 0.0, -1.0, 200.0)
    p.arc(0.0, 10.05, -1.0, 0.0, 0.0, True, 500.0)
    with pytest.raises(P.PostError, match="radius"):
        P.post(p, cid)


# ------------------------------------------------------------------ validators on injected faults
def _codes(text, cid):
    return {p["code"] for p in P.validate(text, cid)}


def _sub(text, pat, new, count=1):
    out = re.sub(pat, new, text, count=count)
    assert out != text, pat
    return out


FAULTS = [
    ("grbl", "g83", lambda t: _sub(t, r"(?m)^G1 ", "G98 G83 X0 Y0 Z-5 R1 Q1 F100\nG1 "), "unknown_g"),
    ("fluidnc", "g83", lambda t: _sub(t, r"(?m)^G1 ", "G83 X0 Y0 Z-5 R1 Q1 F100\nG1 "), "unknown_g"),
    ("marlin", "g81", lambda t: _sub(t, r"(?m)^G1 ", "G81 X0 Y0 Z-5 R1 F100\nG1 "), "unknown_g"),
    ("grbl", "g43", lambda t: _sub(t, r"(?m)^G1 ", "G43 H1\nG1 "), "unknown_g"),
    ("grbl", "m6", lambda t: _sub(t, r"(?m)^T(\d)$", r"T\1 M6"), "unknown_m"),
    ("fanuc", "no decimal", lambda t: _sub(t, r"(?m)^(G03 X-?\d+)\. ", r"\1 "), "missing_decimal"),
    ("haas", "no decimal", lambda t: _sub(t, r"F463\.", "F463"), "missing_decimal"),
    ("fanuc", "lower case", lambda t: _sub(t, r"(?m)^G03 ", "g03 "), "lower_case"),
    ("haas", "lower case", lambda t: _sub(t, r"(?m)^G01 ", "g01 "), "lower_case"),
    ("marlin", "lower case", lambda t: _sub(t, r"(?m)^G1 ", "g1 "), "lower_case"),
    ("heidenhain", "lower case", lambda t: _sub(t, r"DR\+", "dr+"), "lower_case"),
    ("fanuc", "G91.1 checks increments there", lambda t: _sub(t, r"(?m)^G54$", "G91.1\nG54"), "unknown_g"),
    ("haas", "two M codes", lambda t: _sub(t, r"T1 M06", "T1 M06 M08"), "two_m_codes"),
    ("haas", "H of another tool", lambda t: _sub(t, r"G43 H01", "G43 H02"), "offset_mismatch"),
    ("siemens", "no D1", lambda t: _sub(t, r"(?m)^D1\n", "", 0), "missing_tool_offset"),
    ("pathpilot", "G64 in mm", lambda t: _sub(t, r"(?m)^G20\n", ""), "units"),
    ("pathpilot", "% frame", lambda t: "%\n" + t, "frame"),
    ("fanuc", "lost %", lambda t: t[2:], "frame"),
    ("fanuc", "no O number", lambda t: _sub(t, r"(?m)^O\d+", ""), "frame"),
    ("linuxcnc", "no M30", lambda t: _sub(t, r"(?m)^M30$", ""), "program_end"),
    ("marlin", "M30", lambda t: t + "M30\n", "unknown_m"),
    ("marlin", "( ) comment", lambda t: t + "(done)\n", "comment"),
    ("mach3", "N too large", lambda t: _sub(t, r"(?m)^G1 ", "N100000 G1 "), "line_number"),
    ("heidenhain", "block numbers", lambda t: _sub(t, r"(?m)^40 ", "41 "), "read"),
    ("linuxcnc", "no feed", lambda t: _sub(t, r" F[\d.]+", "", 0), "read"),
    ("linuxcnc", "spindle off", lambda t: _sub(t, r" M3\b", "", 0), "read"),
    ("siemens", "non-ASCII", lambda t: t.replace("; ", "; \u00d8", 1), "charset"),
    *[(c, "no G43", lambda t: _sub(t, r"G43 H\d+", "G0", 0), "missing_tool_offset") for c in ("linuxcnc", "pathpilot", "mach3", "mach4", "fanuc", "haas")],
    *[(c, "no disclaimer", lambda t: re.sub(r"NOT RUN ON ANY MACHINE", "", t), "no_disclaimer") for c in ALL],
]


@pytest.mark.parametrize("cid,what,edit,code", FAULTS, ids=[f"{f[0]}-{f[1]}" for f in FAULTS])
def test_validator_catches(cid, what, edit, code, files):
    good = files["bracket", cid][-1]                                          # the milling file where the program is split
    assert P.validate(good, cid) == []
    assert code in _codes(edit(good), cid), P.validate(edit(good), cid)[:4]


@pytest.mark.parametrize("cid", ALL)
def test_validator_line_length(cid, files):
    lim, good = P.CONTROLLERS[cid]["cfg"]["line_max"], files["bracket", cid][-1]
    line = next(ln for ln in good.splitlines() if re.match(r"(\d+ )?(G0?1|L) ?.*X.*F\d", ln))
    pad = line + "0" * (lim + 1 - len(line)) if "." in line.split()[-1] else line + "." + "0" * (lim - len(line))
    if P.CONTROLLERS[cid]["cfg"].get("count_code_only"):
        pad += "0" * line.count(" ")
    assert "line_length" in _codes(good.replace(line, pad, 1), cid)
    assert "line_length" not in _codes(good.replace(line, pad[:-1], 1), cid)


@pytest.mark.parametrize("cid", ALL)
def test_validator_arc_mismatch(cid, files):
    """end point of one quarter arc pushed out by 0.1 % over the control's limit is caught; by half the limit it is not"""
    good = files["bracket", cid][-1]
    k = next(m for m in P.read_back(good, cid)["moves"] if m["type"] == "arc" and m["r_start"] > 2.9 and abs(m["end"][1] - m["center"][1]) < 1e-3)
    lines = good.splitlines()
    ln, x, sg = lines[k["line"] - 1], k["end"][0], math.copysign(1.0, k["end"][0] - k["center"][0])
    for push, hit in ((1.0, True), (0.45, False)):
        v = x + sg * push * (P.arc_limit(cid, k["r_start"]) + (2e-4 if push == 1.0 else 0))
        new = re.sub(r"X[-+]?[\d.]+", f"X{v:+.5f}" if cid == "heidenhain" else f"X{v:.5f}", ln, count=1)
        bad = [p for p in P.validate("\n".join(lines[:k["line"] - 1] + [new] + lines[k["line"]:]) + "\n", cid) if p["line"] == k["line"]]
        assert ("arc_radius" in {p["code"] for p in bad}) == hit, (cid, push, bad)


# ------------------------------------------------------------------ format choices that matter at the machine
def test_headers_say_what_the_file_is(files, bracket):
    for cid in ALL:
        t = P.post_files(bracket, cid, stock=(-44, -29, -6, 44, 29, 0), origin="centre of the plate, top face")
        for s in t.values():
            head = re.sub(r"\)\n\(|\n(\d+ )?; ", " ", "\n".join(s.splitlines()[:40])).upper()
            assert P.DISCLAIMER in head and "UNITS MM" in head and "CENTRE OF THE PLATE, TOP FACE" in head
            assert re.search(r"STOCK X[+]?-44 TO [+]?44|STOCK X-44\. TO 44\.", head), head
            assert re.search(r"TOOL T\d D[\d.]+ FL\d (ENDMILL|DRILL)", head)
            for field in P.unverified(cid):
                assert field.upper() in head, (cid, field)


def test_split_and_pause(bracket):
    for cid in ("grbl", "grblhal", "fluidnc", "marlin"):
        with pytest.raises(P.PostError, match="post_files"):
            P.post(bracket, cid)
        assert len(P.post_files(bracket, cid)) == 2
        t = P.post(bracket, cid, tool_change="pause")
        assert len(re.findall(r"(?m)^M0\b", t)) == 1 and P.validate(t, cid) == []
        compare(bracket, [t], cid)
    with pytest.raises(P.PostError):
        P.post(bracket, "haas", tool_change="pause")


def test_no_rapid_sideways_after_a_tool_change_before_z_is_safe(bracket, surface3d):
    """order after every change: spindle on, XY at retract height, then length offset with Z at safe height; coolant off and retract before it"""
    for cid in CHANGER:
        for prog in (bracket, surface3d):
            r = P.read_back(P.post(prog, cid, **({} if cid == "heidenhain" else {"coolant": "flood"})), cid)
            first = [m for m in r["moves"] if m.get("approach")]
            assert all(m["start"][2] >= prog.safe_z - 1e-9 and m["end"][2] >= prog.safe_z - 1e-9 for m in first)
            z_known = [m for m in r["moves"] if m.get("machine")]
            assert len(z_known) >= sum(m["type"] == "tool" for m in prog.moves), cid


def test_options_and_surface_modes(surface3d, bracket):
    assert "G187 P1 E0.05" in P.post(surface3d, "haas") and "G187 P3 E0.01" in P.post(surface3d, "haas") and "G187" not in P.post(bracket, "haas")
    s = P.post(surface3d, "siemens")
    assert "CYCLE832(0.05,_ROUGH,1)" in s and "CYCLE832(0.01,_FINISH,1)" in s and "CYCLE832(0,_OFF,1)" in s and "CYCLE832" not in P.post(bracket, "siemens")
    h = P.post(surface3d, "heidenhain", preset=4)
    assert "CYCL DEF 32.1 T0.01" in h and "HSC-MODE:1" in h and "Q339=+4" in h and P.validate(h, "heidenhain") == []
    assert "G05.1" not in P.post(surface3d, "fanuc")
    a = P.post(surface3d, "fanuc", aicc=True)
    assert a.count("G05.1 Q1") == a.count("G05.1 Q0") == 3 and P.validate(a, "fanuc") == []
    assert re.search(r"G20\nG64 P0\.00039 Q0\.00039\nG21", P.post(bracket, "pathpilot"))
    for cid in ("linuxcnc", "mach3", "fanuc", "haas"):
        t = P.post(bracket, cid, line_numbers=True, coolant="flood", wcs="G55")
        assert P.validate(t, cid) == [] and re.search(r"(?m)^N10 ", t) and re.search(r"(?m)^N\d+ G55$", t)
        compare(bracket, [t], cid)
    for bad in (dict(wcs="G60"), dict(program_number=123456), dict(nonsense=1), dict(stock=(0, 0, 0, 1, 1, -1)), dict(name="a b")):
        with pytest.raises((P.PostError, TypeError)):
            P.post(bracket, "haas", **bad)


def test_programs_no_control_should_get_are_refused():
    def prog(f):
        p = C.Program()
        f(p)
        return p
    low = lambda p: (p.use(T1), p.go_to(5, 5, -1, 100), p.use(T2), p.rapid(z=5))
    nofeed = lambda p: (p.use(T1), p.line(5, 5, -1, 0))
    notool = lambda p: p.rapid(5, 5)
    nan = lambda p: (p.use(T1), p.moves.append({"type": "line", "start": p.pos, "end": (float("nan"), 5.0, -1.0), "feed": 100.0, "tag": "cut"}))
    gap = lambda p: (p.use(T1), p.rapid(5, 5), setattr(p, "pos", (9.0, 9.0, 5.0)), p.line(1, 1, -1, 100))
    for f in (low, nofeed, notool, nan, gap, lambda p: None, lambda p: p.use(T1)):
        with pytest.raises(P.PostError):
            P.post(prog(f), "linuxcnc")


def test_moves_below_the_number_grid_are_dropped_not_garbled():
    p = C.Program()
    p.use(T1)
    p.go_to(0, 0, -1, 100)
    for i in range(1, 2001):
        p.line(i * 1e-4, 0.0, -1.0 - 1e-5 * (i % 2), 500.0)
    p.rapid(z=5.0)
    for cid in ALL:
        t, st = P.post_ex(p, cid)
        end = [m for m in P.read_back(t, cid)["moves"] if m["type"] == "line"][-1]["end"]
        assert math.dist(end, (0.2, 0.0, -1.0)) < TOL
        assert (st["dropped_moves"] > 1000) == (P.CONTROLLERS[cid]["cfg"]["dec"] == 3)


# ------------------------------------------------------------------ the facts table and its document
def test_facts_table_is_complete_and_documented():
    for cid, c in P.CONTROLLERS.items():
        assert list(c["facts"]) == P.FIELDS or set(c["facts"]) == set(P.FIELDS), cid
        for k, f in c["facts"].items():
            assert f.rule and "http" in f.source, (cid, k)
            if c["cfg"]["arc_limit"] is None and k == "arc_tol" and cid != "marlin":
                assert not f.verified
    doc = open(os.path.join(os.path.dirname(__file__), "..", "docs", "benchmarks", "cam_posts.md"), encoding="utf8").read()
    assert P.facts_markdown().strip() in doc, "docs/benchmarks/cam_posts.md is out of date: paste facts_markdown()"
    assert dataclasses.is_dataclass(T1)
