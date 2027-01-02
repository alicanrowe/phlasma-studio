"""The whole Stinger order package, made from the CAD folder with one command:

  python3 make_package.py --cad <CAD folder>            about ten minutes: exporters, cut files, drill table, jigs, drawings, prints, BOM, documents, all checks
  python3 make_package.py --cad <CAD folder> --check    is the package in this folder still the package of that CAD? exit 1 when not
  python3 make_package.py <cut dir> <out dir>           only the cut files, drill table and jigs (what regen_band_parts.py and apply_chisels.py ask for)

The CAD is copied first and never written to. Files the CAD no longer makes are moved to superseded/, never deleted. At the end the package gets a
package_lock.json with the hash of every CAD source and every package file; phlasma.cad.package_lock refuses it when either has changed since.
Exit 1 when any check fails; the package is then written, marked as failed in the lock, and must not be ordered from.

A hole stays in the DXF when it is at least SendCutSend's recommended minimum for that sheet (its plain minimum where no recommended one is listed), its edge
keeps their hole-to-edge distance. The rest goes to drill_table.csv and the acrylic jigs."""
import csv, glob, hashlib, json, math, os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ezdxf
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

HERE = Path(__file__).resolve().parent
PKG, STUDIO = HERE.parent, HERE.parents[3]
sys.path[:0] = [str(STUDIO), str(HERE)]
ezdxf.options.write_fixed_meta_data_for_testing = True          # no time stamp and no random id in the file: the same part gives the same bytes
IN = 25.4
# laser cutting specs per sku from https://app.sendcutsend.com/materials?sku=<sku>&include_datasheet=true (the data behind their material pages), read 1 Jan 2027.
# {(material, sheet in): smallest hole, hole to edge, bridge, smallest part (in)}. 4130 and the .080 to .500 rows of 6061, not 5052: the CAD says 6061-T6
SCS = {("6061", .080): (.032, .024, .028, (.25, .375)), ("6061", .250): (.088, .075, .095, (.5, .75)), ("6061", .313): (.090, .094, .125, (.75, 1.0)), ("6061", .500): (.170, .150, .190, (1.0, 1.0)),
       ("4130", .250): (.100, .075, .125, (.5, .75)), ("304", .060): (.024, .020, .024, (.25, .375)), ("304", .048): (.019, .020, .019, (.25, .375)), ("5052", .063): (.022, .020, .024, (.375, 1.5))}
FLANGE = {("304", .048): .255, ("5052", .063): .255}            # shortest flange of a 90 degree bend, outside, inches
MAXPART = (44.0, 56.0)                                           # in, largest part with an instant price
# what the CAD folder runs to make files, and which of its files those scripts write back (outputs are not sources)
ENTRIES = ["make_cutfiles.py", "drill_table.py", "flat_patterns.py", "export_parts.py", "oplist.py", "drawings.py", "build_ready_manifest.py"]
OUTPUTS = {"bom_v4.csv", "parts_list.json", "drill_table.csv", "BRIDGE_PRINTS.csv"}
WATCH = ["scs", "cnc", "print", "stock", "laser", "jigs", "drawings", "drill_table.csv", "parts_list.json", "DRILL_AND_TAP.md", "bom_v6.csv", "bom_v6_total.json", "BUILD.md", "ORDER.md", "MEASURE_ME.md", "CNC_RFQ.md", "OPEN_ITEMS.md", "PACKAGE_INDEX.md"]
MADE = ["scs", "cnc", "print", "stock", "laser", "jigs", "drawings"]   # folders this script owns: anything else in them is stale


def save(doc, path):
    """write a DXF without the time at which the CAD made it"""
    doc.ezdxf_metadata()['CREATED_BY_EZDXF'] = 'stinger'
    doc.saveas(path)


def material(name):
    return "4130" if name.startswith(("geneva", "back_tongue")) else "304" if name.startswith(("guide_face", "stone_pan")) else "5052" if name.startswith("drawer_rail") else "6061"


def limits(name, inch):
    return SCS[(material(name), inch)]


def outline(m):
    # 3 decimals: at 2 the ends of a short line and its neighbouring arc can round apart, the outline does not close and the largest inner loop is taken for it
    segs = []
    for e in m:
        k = e.dxftype()
        if k == 'LINE': segs.append(LineString([(round(e.dxf.start.x, 3), round(e.dxf.start.y, 3)), (round(e.dxf.end.x, 3), round(e.dxf.end.y, 3))]))
        elif k == 'ARC':
            c = e.dxf.center; r = e.dxf.radius; a0 = math.radians(e.dxf.start_angle); a1 = math.radians(e.dxf.end_angle)
            if a1 < a0: a1 += 2 * math.pi
            n = max(8, int((a1 - a0) * r / 0.4)); pts = [(round(c.x + r * math.cos(a0 + (a1 - a0) * i / n), 3), round(c.y + r * math.sin(a0 + (a1 - a0) * i / n), 3)) for i in range(n + 1)]
            segs.append(LineString(pts))
    ps = list(polygonize(unary_union(segs)))
    if ps:
        return max(ps, key=lambda p: p.area)
    cs = [e for e in m if e.dxftype() == 'CIRCLE']                # a round part: its largest circle
    if cs:
        e = max(cs, key=lambda e: e.dxf.radius)
        return Point(e.dxf.center.x, e.dxf.center.y).buffer(e.dxf.radius, 64)


def cuts(m):
    """every cut edge as a line, circles included"""
    out = []
    for e in m:
        k = e.dxftype()
        if k == 'LINE': out.append((e, LineString([(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)])))
        elif k in ('ARC', 'CIRCLE'):
            c, r = e.dxf.center, e.dxf.radius; a0, a1 = (0, 2 * math.pi) if k == 'CIRCLE' else (math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle))
            if a1 <= a0: a1 += 2 * math.pi
            out.append((e, LineString([(c.x + r * math.cos(a0 + (a1 - a0) * i / 96), c.y + r * math.sin(a0 + (a1 - a0) * i / 96)) for i in range(97)])))
        else: raise SystemExit(f'unhandled {k}')
    return out


def to_drill(name, inch, m):
    """circles the laser should not cut: under the smallest hole, too near an edge, or in the .500 sheet too near another hole (the smaller of the two goes)"""
    dmin, emin, bmin, _ = limits(name, inch)
    dmin, emin, bmin = dmin * IN, emin * IN, bmin * IN
    if inch == .5: emin = bmin                                    # build_ready rule 12 holds the .500 sheet to the bridge at every edge
    cs = [e for e in m if e.dxftype() == 'CIRCLE']
    big = max(cs, key=lambda e: e.dxf.radius) if cs and all(e.dxftype() == 'CIRCLE' for e in m) else None      # the outline of a round part
    cs = [e for e in cs if e is not big]
    edge = [(e, l) for e, l in cuts(m) if e.dxftype() != 'CIRCLE' or e is big]
    C = {id(e): Point(e.dxf.center.x, e.dxf.center.y) for e in cs}
    out = [e for e in cs if 2 * e.dxf.radius < dmin - 0.01 or min(l.distance(C[id(e)]) for _, l in edge) - e.dxf.radius < emin - 0.01]
    for a in sorted(cs, key=lambda e: e.dxf.radius) if inch == .5 else []:      # thinner sheets: scs_check refuses the file, because 40 hand-drilled discs are not an answer
        if a not in out and any(b is not a and b not in out and C[id(a)].distance(C[id(b)]) - a.dxf.radius - b.dxf.radius < bmin - 0.01 for b in cs):
            out.append(a)
    return out


def jig(out, name, ol, small):
    W, H = ol.bounds[2] - ol.bounds[0], ol.bounds[3] - ol.bounds[1]
    pieces = [ol]
    if not (min(W, H) <= 440 and max(W, H) <= 895):               # split across the short side so each half fits 915 x 458
        mid = (ol.bounds[1] + ol.bounds[3]) / 2 if W < H else (ol.bounds[0] + ol.bounds[2]) / 2
        halves = (box(-1e4, -1e4, 1e4, mid), box(-1e4, mid, 1e4, 1e4)) if W < H else (box(-1e4, -1e4, mid, 1e4), box(mid, -1e4, 1e4, 1e4))
        pieces = [ol.intersection(h) for h in halves]
    made = []
    for pi, pc in enumerate(pieces):
        here = [e for e in small if pc.contains(Point(e.dxf.center.x, e.dxf.center.y))]
        if pc.is_empty or not here: continue
        x0, y0, x1, y1 = pc.bounds; w, h = x1 - x0, y1 - y0
        path = ''.join(('M' if i == 0 else 'L') + f'{x - x0:.2f},{y1 - y:.2f} ' for i, (x, y) in enumerate(pc.exterior.coords)) + 'Z'
        circles = ''.join(f'<circle cx="{e.dxf.center.x - x0:.2f}" cy="{y1 - e.dxf.center.y:.2f}" r="{max(e.dxf.radius, 0.75):.2f}" fill="none" stroke="#f00" stroke-width="0.1"/>' for e in here)
        sfx = f'_half{pi + 1}' if len(pieces) > 1 else ''
        (Path(out) / 'jigs' / f'{name[:-4]}{sfx}_jig.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}mm" height="{h:.2f}mm" viewBox="0 0 {w:.2f} {h:.2f}"><path d="{path}" fill="none" stroke="#f00" stroke-width="0.1"/>{circles}</svg>')
        made.append(len(here))
    return sum(made) == len(small)


def scs_check(name, inch, m):
    """[reason] why SendCutSend's own numbers refuse this cut file. Holes that the laser should not cut must be gone already"""
    dmin, emin, bmin, size = limits(name, inch)
    ol, bad = outline(m), []
    if ol is None: return [f'{name}: outline does not close']
    a, b = sorted((ol.bounds[2] - ol.bounds[0], ol.bounds[3] - ol.bounds[1]))
    if a < size[0] * IN - 0.01 or b < size[1] * IN - 0.01: bad.append(f'{name}: {a:.1f} x {b:.1f} mm is under the smallest part {size[0]} x {size[1]} in')
    if a > MAXPART[0] * IN or b > MAXPART[1] * IN: bad.append(f'{name}: {a:.0f} x {b:.0f} mm is over the largest part')
    for e in to_drill(name, inch, m): bad.append(f'{name}: {2 * e.dxf.radius:.2f} hole at {e.dxf.center.x:.1f}, {e.dxf.center.y:.1f} is too small or too close')
    rings = [r for r in polygonize(unary_union([l for _, l in cuts(m)]))]
    solid = max(rings, key=lambda p: p.area) if rings else None
    if solid is not None:                                         # slots and windows against each other and the rim
        R = [solid.exterior, *solid.interiors]
        for i in range(len(R)):
            for j in range(i + 1, len(R)):
                d, lim = R[i].distance(R[j]), (emin if i == 0 and inch != .5 else bmin) * IN
                if d < lim - 0.03: bad.append(f'{name}: {d:.2f} mm of metal between two cuts, SendCutSend wants {lim:.2f}')
    return bad


def split(src, out, more=()):
    """cut files for the shop, drill table and jigs. more: rows of the CAD's own drill_table.csv (reamed holes, holes drilled with another part as the jig). Returns (rows, summary, problems)"""
    src, out = Path(src), Path(out)
    for d in ('scs', 'jigs'): (out / d).mkdir(parents=True, exist_ok=True)
    rows, summary, bad = [], [], []
    for f in sorted(src.glob('*.dxf')):
        name = f.name; inch = float(re.search(r'_(\d\.\d+)in', name).group(1)); t = inch * IN
        doc = ezdxf.readfile(f); m = doc.modelspace()
        small = to_drill(name, inch, m)
        ol = outline(m)
        minx, miny = (ol.bounds[0], ol.bounds[1]) if ol else (0, 0)
        keep = sum(1 for e in m if e.dxftype() == 'CIRCLE') - len(small)
        for e in sorted(small, key=lambda e: (round(e.dxf.center.x, 2), round(e.dxf.center.y, 2))):
            rows.append([name[:-4], round(e.dxf.center.x - minx, 2), round(e.dxf.center.y - miny, 2), round(2 * e.dxf.radius, 2), round(t, 2), 'drill', '', '', 'jigs/'])
        for r in more:
            if r['part'] == name[:-4] and not any(q[0] == r['part'] and math.hypot(q[1] - float(r['x_mm_from_plate_lower_left']), q[2] - float(r['y_mm_from_plate_lower_left'])) < 0.05 for q in rows):
                rows.append([r['part'], float(r['x_mm_from_plate_lower_left']), float(r['y_mm_from_plate_lower_left']), float(r['drill_dia_mm']), float(r['plate_t_mm']), r['op'], r['cut_dia_mm'], r['fit'], r.get('note', '')])
        if not more and name.startswith('geneva_crank'):                       # laser cut 7.8, then reamed for the dowel
            for e in m:
                if e.dxftype() == 'CIRCLE' and abs(2 * e.dxf.radius - 7.8) < 0.02: rows.append([name[:-4], round(e.dxf.center.x - minx, 2), round(e.dxf.center.y - miny, 2), 8.0, round(t, 2), 'ream', 7.8, '8 H7', 'press the 8 x 12 m6 dowel with Loctite 638'])
        if small and ol is not None and not jig(out, name, ol, small): bad.append(f'{name}: a drilled hole is on no jig')
        for e in small: m.delete_entity(e)
        doc.header['$INSUNITS'] = 4
        save(doc, out / 'scs' / name)
        bad += scs_check(name, inch, m)
        summary.append((name, round(t, 2), len(small), keep))
    with open(out / 'drill_table.csv', 'w', newline='') as fh:
        csv.writer(fh, lineterminator='\n').writerows([['part', 'x_mm_from_plate_lower_left', 'y_mm_from_plate_lower_left', 'drill_dia_mm', 'plate_t_mm', 'op', 'cut_dia_mm', 'fit', 'note']] + rows)
    return rows, summary, bad


# ------------------------------------------------------------------------------------------------------------------ the whole package
T0 = time.time()
say = lambda *a: print(f'{time.time() - T0:5.0f} s', *a, flush=True)


def cad_sources(cad):
    from phlasma.cad import package_lock
    return {k: v for k, v in package_lock.sources(cad, entries(cad)).items() if Path(k).name not in OUTPUTS}


def entries(cad):
    return [e for e in ENTRIES if e != "drill_table.py" or (cad / e).exists()]


def snapshot(cad, to):
    """only what the exporters read: scripts, data, kit. No old exports come along"""
    for f in cad.iterdir():
        if f.is_file() and f.suffix in ('.py', '.json', '.csv', '.brep') and f.name != 'drill_table.csv': shutil.copy2(f, to / f.name)
    shutil.copytree(cad / 'kit', to / 'kit', ignore=shutil.ignore_patterns('__pycache__'))
    for d in ('cut/bent', 'cut/laser', 'cnc/check', 'stock', 'print', 'drawings', 'out/chamfer_cache'): (to / d).mkdir(parents=True)
    for f in (cad / 'out' / 'chamfer_cache').glob('[!t]*'): shutil.copy2(f, to / 'out' / 'chamfer_cache')      # named by the hash of the shape that was chamfered: saves minutes, cannot be stale


def run_in(cad, log, script, *args, **env):
    e = {**os.environ, 'PHLASMA_STUDIO': str(STUDIO), 'PYTHONPATH': str(STUDIO), 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONHASHSEED': '0', **env}
    r = subprocess.run([sys.executable, script, *map(str, args)], cwd=cad, env=e, capture_output=True, text=True)
    (log / (Path(script).stem + '.log')).write_text(r.stdout + r.stderr)
    return r


def clean_step(f):
    """time stamps out, so the same part gives the same file"""
    t = f.read_text(errors='replace')
    f.write_text(re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2000-01-01T00:00:00'", t))


def straight(f):
    """a rod or screw drawn tilted in the machine goes to the shop along Z. Returns its length"""
    from build123d import GeomType, Plane, export_step, import_step
    s = import_step(str(f))
    c = max(s.faces().filter_by(GeomType.CYLINDER), key=lambda a: a.area, default=None)
    if c is None: return None
    a = c.axis_of_rotation.direction
    if max(abs(a.X), abs(a.Y), abs(a.Z)) < 0.99999:
        p = Plane(c.axis_of_rotation.position, z_dir=a)
        s = p.to_local_coords(s)
        export_step(s, str(f)); clean_step(f)
        return max(s.bounding_box().size), True
    return max(s.bounding_box().size), False


def paper(svg, pdf, title):
    """the CAD's drawings are white on dark: black on white, one A3 page, for the shop"""
    t = svg.read_text()
    chrome = next((c for c in ('google-chrome', 'chromium', 'chromium-browser') if shutil.which(c)), None)
    if not chrome: return f'{svg.name}: no Chrome or Chromium to print the PDF with'
    with tempfile.TemporaryDirectory() as d:
        h = Path(d) / 'a.html'
        h.write_text(f'<title>{title}</title><style>@page{{size:420mm 297mm;margin:8mm}}body{{margin:0}}svg{{width:404mm;height:278mm}}</style>' + t)
        r = subprocess.run([chrome, '--headless', '--no-sandbox', '--disable-gpu', f'--user-data-dir={d}/p', '--no-pdf-header-footer', f'--print-to-pdf={pdf}', f'file://{h}'], capture_output=True, text=True, timeout=90)
    return None if pdf.exists() and pdf.stat().st_size > 2000 else f'{svg.name}: no PDF came out ({r.stderr[-200:]})'


LIGHT = {}


def lighten(t):
    """dark theme to black on white: every colour keeps its hue and gets the opposite lightness"""
    import colorsys
    def one(m):
        h = m[0].lstrip('#'); h = ''.join(c * 2 for c in h) if len(h) == 3 else h
        hue, l, s = colorsys.rgb_to_hls(*(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)))
        l = 1.0 if l < 0.16 else max(0.0, min(0.42, 1 - l))      # background to white, lines dark enough to print
        return '#' + ''.join(f'{round(v * 255):02x}' for v in colorsys.hls_to_rgb(hue, l, s))
    t = re.sub(r'#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b', one, t)
    return re.sub(r'(fill|stroke)="(white)"', r'\1="black"', t)


def prints_table(cad, out):
    """print/PRINTS.csv: every STL with its count, settings, orientation and mass"""
    import numpy as np
    from phlasma.cad.build_ready import read_shape
    bridge = {r['file']: r for r in csv.DictReader(open(cad / 'print' / 'BRIDGE_PRINTS.csv'))}
    qty = {Path(r['file']).name: int(re.search(r'qty (\d+)', r['note'])[1]) for r in json.load(open(cad / 'parts_list.json')) if r['kind'] == 'print'}
    how = json.load(open(HERE / 'print_settings.json'))
    rows, bad = [], []
    for f in sorted((out / 'print').glob('*.stl')):
        b = f.read_bytes(); n = int.from_bytes(b[80:84], 'little')
        V = np.frombuffer(b[84:84 + 50 * n], dtype=np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]))['v'].astype(float)
        vol = abs(np.einsum('ij,ij->i', V[:, 0], np.cross(V[:, 1], V[:, 2])).sum()) / 6000            # cm3
        area = np.linalg.norm(np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0]), axis=1).sum() / 200     # cm2
        size = np.ptp(V.reshape(-1, 3), axis=0)
        h = next((h for h in how['parts'] if re.fullmatch(h['file'], f.stem)), None)
        q = int(bridge[f.name]['qty']) if f.name in bridge else qty.get(f.name)
        if q is None: bad.append(f'print/{f.name}: no list says how many'); q = 0
        if h is None and f.name not in bridge: bad.append(f'print/{f.name}: no orientation in tools/print_settings.json'); h = {}
        h = h or {}
        w = h.get('walls', how['walls']) * how['line_mm'] / 10
        shell = min(vol, area * w); g = (shell + (vol - shell) * how['infill'] / 100) * 1.27
        rows.append([f.name, q, h.get('material') or (bridge[f.name]['material'] if f.name in bridge else 'PETG or ASA'), ' x '.join(f'{x:.1f}' for x in size), h.get('bed') or bridge.get(f.name, {}).get('note', ''), h.get('supports', 'none'),
                     h.get('walls', how['walls']), how['infill'], how['layer_mm'], round(g, 1), h.get('after', '')])
    with open(out / 'print' / 'PRINTS.csv', 'w', newline='') as fh:
        csv.writer(fh, lineterminator='\n').writerows([['file', 'qty', 'material', 'size_mm', 'face_on_the_bed', 'supports', 'walls', 'infill_pct_gyroid', 'layer_mm', 'grams_each', 'after_printing']] + rows)
    shutil.copy2(cad / 'print' / 'BRIDGE_PRINTS.csv', out / 'print' / 'BRIDGE_PRINTS.csv')
    return rows, bad


def same_file(a, b):
    return a.read_bytes() == b.read_bytes()


def install(stage, pkg):
    """new files in, files nobody makes any more to superseded/ with git mv"""
    git = lambda *a: subprocess.run(['git', *map(str, a)], cwd=pkg, capture_output=True, text=True)
    moved, new, changed = [], [], []
    for d in MADE:
        for f in sorted((pkg / d).rglob('*')) if (pkg / d).is_dir() else []:
            rel = f.relative_to(pkg)
            if f.is_file() and not (stage / rel).exists():
                sub = Path(*[p for p in rel.parts if p != 'superseded'])
                to = pkg / 'superseded' / sub
                k = 2
                while to.exists(): to = pkg / 'superseded' / sub.with_name(f'{sub.stem}_{k}{sub.suffix}'); k += 1
                to.parent.mkdir(parents=True, exist_ok=True)
                if git('mv', rel, to.relative_to(pkg)).returncode: shutil.move(f, to)
                moved.append(f'{rel} -> {to.relative_to(pkg)}')
    for f in sorted(stage.rglob('*')):
        rel = f.relative_to(stage)
        if f.is_file():
            to = pkg / rel
            if not to.exists(): new.append(str(rel))
            elif same_file(f, to): continue
            else: changed.append(str(rel))
            to.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(f, to)
    return moved, new, changed


def drawers_ok(stage, parts):
    """the two acrylic drawers of the SVG sheets against the model's"""
    bad = []
    t = (stage / 'laser' / 'drawers_sheet1_305x610.svg').read_text()
    W, L = map(float, re.search(r'width="([\d.]+)" height="([\d.]+)" fill', t).groups())
    H = float(re.findall(r'width="([\d.]+)" height="300.00" fill', t)[-1]) + 3.175
    for p in parts:
        if p.name in ('water drawer', 'sump drawer'):
            s = sorted(p.bb[1] - p.bb[0])
            if max(abs(a - b) for a, b in zip(s, sorted((W, L, H)))) > 0.2: bad.append(f'laser: {p.name} is {s} in the model, {W} x {L} x {H} on the sheet')
    return bad


def poses_old(cad, fw):
    """the positions and safe moves that the firmware carries have to come from this stinger.py"""
    h = hashlib.sha256((cad / 'stinger.py').read_bytes()).hexdigest()[:16]
    return [f'firmware/{n} was made from another stinger.py ({h} now): run tools/{t} again' for n, t in (('poses.json', 'make_poses.py'), ('safe_envelopes.json', 'firmware_sweep.py')) if h not in (fw / n).read_text()[:3000]]


def whole(cad, keep=None, quick=False, dry=False):
    import package_bom, package_docs
    from phlasma.cad import package_lock
    fails, notes = [], []
    before = cad_sources(cad)
    tmp = Path(keep or tempfile.mkdtemp(prefix='stinger_pkg_'))
    snap, stage, log = tmp / 'cad', tmp / 'stage', tmp / 'log'
    if not (quick and snap.exists() and (tmp / 'src.json').exists() and json.loads((tmp / 'src.json').read_text()) == before):
        for d in (snap, log): shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
        snapshot(cad, snap)
        if cad_sources(snap) != before: raise SystemExit('the CAD changed while it was being copied: run again')
        say('CAD copied, exporters start')
        with ThreadPoolExecutor(4) as ex:
            a = [ex.submit(run_in, snap, log, s, **k) for s, k in (('make_cutfiles.py', dict(STINGER_BLANKS='1')), ('export_parts.py', {}), ('oplist.py', {}))]
            for s, r in zip(('make_cutfiles', 'export_parts', 'oplist'), [x.result() for x in a]):
                if r.returncode: raise SystemExit(f'{s}.py failed:\n{r.stdout[-1500:]}{r.stderr[-1500:]}')
            say('cut files, STEP, STL and hole list made')
            late = ['flat_patterns.py', 'drawings.py'] + ['drill_table.py'] * (snap / 'drill_table.py').exists()
            a = [ex.submit(run_in, snap, log, s) for s in late]
            for s, r in zip(late, [x.result() for x in a]):
                if r.returncode: raise SystemExit(f'{s} failed:\n{r.stdout[-1500:]}{r.stderr[-1500:]}')
        (tmp / 'src.json').write_text(json.dumps(before)); (log / 'file_match.log').unlink(missing_ok=True)
    pool = ThreadPoolExecutor(1)                                  # minutes long and on its own: runs beside the rest
    matched = None if (log / 'file_match.log').exists() else pool.submit(run_in, snap, log, 'file_match.py')
    shutil.rmtree(stage, ignore_errors=True); stage.mkdir()

    # cut files
    more = list(csv.DictReader(open(snap / 'drill_table.csv'))) if (snap / 'drill_table.py').exists() else []
    rows, summary, bad = split(snap / 'cut', stage, more); fails += bad
    fails += [f"drill_table: the CAD's row for {r['part']} found no cut file" for r in more if not any(q[0] == r['part'] for q in rows)]
    say(f'{len(summary)} cut files, {sum(r[5] == "drill" for r in rows)} holes left to the drill')
    for f in sorted((snap / 'cut' / 'bent').glob('*.dxf')):
        save(ezdxf.readfile(f), stage / 'scs' / f.name)
        fails += bent_check(f)
    (stage / 'laser').mkdir()
    subprocess.run([sys.executable, HERE / 'drawers.py', stage / 'laser'], check=True, capture_output=True)
    for f in sorted((snap / 'cut' / 'laser').glob('*')):
        if f.suffix == '.dxf': save(ezdxf.readfile(f), stage / 'laser' / f.name)
        else: shutil.copy2(f, stage / 'laser' / f.name)
    # turned, milled, stock
    (stage / 'cnc' / 'check').mkdir(parents=True); (stage / 'stock').mkdir(); (stage / 'print').mkdir(); (stage / 'drawings').mkdir()
    for d in ('cnc', 'cnc/check', 'stock'):
        for f in sorted((snap / d).glob('*.step')): shutil.copy2(f, stage / d / f.name); clean_step(stage / d / f.name)
    parts = json.load(open(snap / 'parts_list.json')); stock = []
    for f in sorted((stage / 'stock').glob('*.step')):
        L = straight(f); p = next((r for r in parts if r['file'] == f'stock/{f.name}'), None)
        if p is None: fails.append(f'stock/{f.name}: not in parts_list.json'); continue
        q = int((re.search(r'qty (\d+)', p['note']) or [0, 1])[1]); note = re.sub(r'^qty \d+; (length [\d.]+; )?', '', p['note'])
        stock.append([p['part'], q, p['material'], round(L[0], 1) if L else '', note, f'stock/{f.name}'])
        if L and L[1]:
            notes.append(f'stock/{f.name} came out of the CAD tilted; turned upright here, {L[0]:.1f} long'); p['note'] = re.sub(r'length [\d.]+', f'length {L[0]:.1f}', p['note'])
    (stage / 'parts_list.json').write_text(json.dumps(parts, indent=1) + '\n')
    with open(stage / 'stock' / 'STOCK.csv', 'w', newline='') as fh: csv.writer(fh, lineterminator='\n').writerows([['part', 'qty', 'material', 'longest_side_mm', 'what_to_do', 'file']] + stock)
    for f in sorted((snap / 'print').glob('*.stl')): shutil.copy2(f, stage / 'print' / f.name)
    prints, bad = prints_table(snap, stage); fails += bad
    # drawings: the SVG on white, and a PDF. A PDF carries its date, so it is only made again when its drawing changed
    jobs = []
    for f in sorted((snap / 'drawings').glob('*.svg')):
        s = stage / 'drawings' / f.name; s.write_text(lighten(f.read_text()))
        old = PKG / 'drawings' / f.name
        if old.exists() and same_file(old, s) and old.with_suffix('.pdf').exists(): shutil.copy2(old.with_suffix('.pdf'), s.with_suffix('.pdf'))
        else: jobs.append(s)
    with ThreadPoolExecutor(4) as ex: fails += [x for x in ex.map(lambda s: paper(s, s.with_suffix('.pdf'), 'Stinger r15 ' + s.stem), jobs) if x]
    for f in sorted((stage / 'cnc').glob('*.step')):
        if not (stage / 'drawings' / (f.stem + '.pdf')).exists(): fails.append(f'cnc/{f.name}: no drawing')
    say(f'{len(list((stage / "drawings").glob("*.pdf")))} drawings, {len(jobs)} new')
    (stage / 'DRILL_AND_TAP.md').write_text((snap / 'DRILL_AND_TAP.md').read_text().rstrip() + '\n\n' + (HERE / 'docs' / 'drill_extra.md').read_text())

    # the model, as build_ready sees it
    os.environ['STINGER_CAD'] = str(snap); os.environ['PHLASMA_STUDIO'] = str(STUDIO)
    sys.path.insert(0, str(snap)); cwd = os.getcwd(); os.chdir(snap)
    import build_ready_manifest as M
    from phlasma.cad import build_ready as B
    cache = str(tmp / 'model.pkl')
    (stage / 'BUILD_R15.md').write_text('x')                      # the manifest wants a build guide; the real one is written below
    asm = M.assembly(stage, cache, PKG / 'firmware', snap / 'bom_v4.csv')
    fails += drawers_ok(stage, asm.parts)
    bom = package_bom.make(snap, stage, asm, M, prints); fails += bom['fails']; notes += bom['notes']
    say(f"BOM: {len(bom['rows'])} rows, ${bom['total']['total_usd']:.0f}")
    docs = package_docs.make(stage, asm, bom, rows, summary, prints, stock, PKG, notes); fails += docs['fails']
    shutil.copy2(stage / 'BUILD.md', stage / 'BUILD_R15.md')
    asm = package_bom.tie(M.assembly(stage, cache, PKG / 'firmware', stage / 'bom_v6.csv'))
    say('build_ready, all rules')
    rep = B.run(asm)
    os.chdir(cwd)
    (log / 'build_ready.txt').write_text(B.text(rep) + '\n')
    ready = {int(i): dict(title=B.TITLES[int(i)], ok=r['status'] in ('PASS', 'NOT_APPLICABLE'), n=len(r.get('findings', []))) for i, r in rep['rules'].items()}
    (stage / 'BUILD_R15.md').unlink()
    bad = [f"build_ready rule {i} ({r['title']}): {r['n']} findings" for i, r in ready.items() if not r['ok']]
    if matched: matched.result()
    fm = (log / 'file_match.log').read_text()
    if re.search(r'\bFAIL\b', fm) or 'Traceback' in fm or not re.search(r'bad: 0\b', fm): fails += [f'file_match: {x.strip()[:200]}' for x in fm.splitlines() if 'FAIL' in x] or ['file_match.py did not finish clean']
    say('every file compared with its model part:', (re.findall(r'.*bad: .*', fm) or ['no result'])[-1][:120])
    if cad_sources(cad) != before: fails.append('the CAD changed while the package was being made: run again')
    fails += poses_old(cad, PKG / 'firmware')
    package_docs.finish(stage, ready, fails, notes, rep, time.strftime('%-d %b %Y'))
    fails += bad
    if dry: print(*[f'FAIL: {x}' for x in fails], *[f'note: {x}' for x in notes], f'dry run, the package is in {stage}', sep='\n'); return 1 if fails else 0
    moved, new, changed = install(stage, PKG)
    package_lock.write(PKG, cad, entries(cad), WATCH, cad_sources=before, failed=fails, leave_out=sorted(OUTPUTS))
    for x in moved: say('moved', x)
    say(f'{len(new)} new, {len(changed)} changed, {len(moved)} moved to superseded/')
    for x in notes: print('note:', x)
    for x in fails: print('FAIL:', x)
    print(f"{'NOT READY' if fails else 'READY'}: {len(fails)} failing checks. Logs in {log}")
    return 1 if fails else 0


def bent_check(f):
    """a folded part's flat file: holes, flange length and holes clear of the bend (two thicknesses and the bend radius, the usual sheet metal rule: SendCutSend states none)"""
    inch = float(re.search(r'_(\d\.\d+)in', f.name).group(1)); k = (material(f.name), inch)
    m = ezdxf.readfile(f).modelspace(); bad = []
    cut = [e for e in m if 'bend' not in e.dxf.layer.lower()]; bend = [e for e in m if 'bend' in e.dxf.layer.lower()]
    if not bend: return [f'{f.name}: no bend line in the file']
    ol = outline(cut); dmin, emin, _, size = SCS[k]
    if ol is None: return [f'{f.name}: outline does not close']
    L = [LineString([(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]) for e in bend]
    for l in L:                                                   # metal beyond the bend, across it, at its middle
        (x0, y0), (x1, y1) = l.coords; n = l.length; ux, uy = (y0 - y1) / n, (x1 - x0) / n; mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        side = [LineString([(mx, my), (mx + s * ux * 2000, my + s * uy * 2000)]).intersection(ol).length for s in (1, -1)]
        if min(side) < FLANGE[k] * IN - 0.05: bad.append(f'{f.name}: flange of {min(side):.1f} mm, SendCutSend wants {FLANGE[k] * IN:.1f}')
    for e in cut:
        if e.dxftype() == 'CIRCLE':
            p = Point(e.dxf.center.x, e.dxf.center.y); r = e.dxf.radius
            if 2 * r < dmin * IN: bad.append(f'{f.name}: {2 * r:.2f} hole too small')
            if p.distance(ol.exterior) - r < emin * IN: bad.append(f'{f.name}: {2 * r:.2f} hole too near the edge')
            if min(p.distance(l) for l in L) - r < 2 * inch * IN + 0.89: bad.append(f'{f.name}: {2 * r:.2f} hole {min(p.distance(l) for l in L) - r:.1f} mm from a bend: it would stretch')
    return bad


def check(cad):
    from phlasma.cad import package_lock
    why = package_lock.check(PKG, cad)
    for x in why: print('REFUSED:', x)
    if not why: print('this is the package of that CAD')
    return 1 if why else 0


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dirs', nargs='*', help='old use: <cut dir> <out dir>')
    ap.add_argument('--cad', type=Path); ap.add_argument('--check', action='store_true')
    ap.add_argument('--work', help='keep the working copies here; with --quick exports of an unchanged CAD are used again'); ap.add_argument('--quick', action='store_true')
    ap.add_argument('--dry', action='store_true', help='make everything in the work folder, leave the package alone')
    a = ap.parse_args()
    if a.cad:
        sys.exit(check(a.cad.resolve()) if a.check else whole(a.cad.resolve(), a.work, a.quick, a.dry))
    if len(a.dirs) != 2: ap.error('give --cad <CAD folder>, or <cut dir> <out dir>')
    rows, summary, bad = split(*a.dirs)
    for s in summary: print(*s)
    print(sum(r[5] == 'drill' for r in rows), 'holes moved to drilling')
    for b in bad: print('FAIL:', b)
    sys.exit(1 if bad else 0)
