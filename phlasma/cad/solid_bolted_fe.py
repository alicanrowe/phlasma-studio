"""Bolted joints with preload between elastic 3D solids, on top of solid_contact.py: simulation only, nothing built.

What is solved. The parts are P2-tet bodies with mortar contact (friction, curved faces) from solid_contact. Every bolt is added as
  "beam"  (default) an elastic bar with axial, bending, shear and torsion stiffness, tied to the metal under the head and under the nut, or to the wall
          of a threaded hole. A tie spreads the bolt's force and moment over its area as a (linearly varying) pressure and follows the mean motion of
          that area, so it adds no stiffness of its own. The bar's length is the grip plus parts of head, nut and engaged thread (VDI 2230, below).
  "solid" a real solid bolt and nut (one body: head, shank, thread as a smooth core, nut) in contact with the parts, with a pretension cut through the
          shank. Through-bolts only. The cut is exact, not a soft element: the two halves slide together by s along the axis and the stress of that jump is taken out.
Load sequence. Step 1: every bolt is tightened to its preload F, service loads off. Step 2: the bolt length is locked (the bar's or the cut's
shortening is frozen), the service loads are applied, and the bolt force is a RESULT. Embedding f_Z shortens the locked length in the minimum case.
Both run twice on each of two meshes: at the smallest preload (separation, slip) and at the largest (bolt stress, bearing pressure, yield).

Preload: "preload_n" (nominal) or "torque_nm" (F = T / (K d), nut factor K = 0.2 by default), with "tightening_scatter" alpha_A = F_max / F_min (1.6, torque wrench), the nominal F in the middle: F_min = 2 F / (1 + alpha_A),
F_max = alpha_A F_min (VDI 2230 R1, as printed in CERN-THESIS-2018-006 eq. 15; lifecycle.bolted_joint takes F_max = alpha_A F, which is more). Or "preload_range_n": [min, max].

Judged. At F_min: closed share of the clamped face in the pressure cone around each bolt, clamp force left, slip, and friction demand against capacity. At F_max:
axial stress against proof / 1.1, axial + bending + half the tightening torsion against yield, pressure under head and nut (mean plus the bending part)
against the bearing limit, thread stripping of a tapped part. In both cases: von Mises of every part against its yield outside the metal right under heads, nuts and round threads; through that metal
the section stress on flat cuts (`Sections`), so a standoff or strap no wider than the bolt's own zone is judged too; the mean pressure beside edges that press into a face, where a sharp edge has no finite
stress (ductile parts only); the mean pressure of contacts that no bolt crosses. Every judged number is the finer mesh's, moved to the unsafe side by the change between the meshes.

Refused outright (BadJob): a bolt with no metal to hold it. The metal is probed in the real mesh: no hole, a hole too tight for the bolt, no flat face
under the head or nut, a bearing ring that runs over an edge or into a slot, no room for the head or nut, a thread without full metal round it, too little thread in the
part, nothing clamped between head and nut, and two bolts in the same place.

NOT covered: fatigue, loosening by vibration, thermal preload change, creep, plastic bolts or parts, washers as separate bodies (a washer only widens the
bearing area), slip of a beam bolt's head on the part (it is tied; its shear counts as demand on the friction), shank bearing on the hole wall,
access for the wrench. Loads: one set, all at once; run opposite loads as a second spec. All bolts are at F_min together, then at F_max together.

Spec = a solid_contact spec ("bodies", "contacts" with "friction", loads on the bodies, ...) plus
 "bolts": [{"name", "size": "M12" (coarse, ISO 4014 / 4762) or "d_mm" + "pitch_mm" + "bearing_d_mm", "class": "8.8" or "proof_mpa" + "yield_mpa",
    "head": {"body", "at": [x,y,z]}        centre of the bearing face under the head
    "nut": {"body", "at"}  or  "thread": {"body", "at": where the engaged thread starts, on the axis, "length_mm": engaged length}
    "head_type": "hex" | "socket", "washer": {"d_mm", "t_mm"} (both sides of a through-bolt), "shank_mm": plain shank inside the grip (0: threaded all along),
    preload keys as above, "embedding_um" (default 3 thread + 3 per bearing face + 2 per clamped interface), "E_mpa" (205000), "model": "beam" | "solid",
    "head_friction" (solid only, 0.1)}]
 "bearing_limit_mpa": {"<body>": p_G}      default: see _bearing_limit
 "min_closed_fraction" (0.6), "min_clamp_left" (0.1 of F_min), "max_slip_mm" (0.01), "min_slip_factor" (1.3), "min_proof_factor" (1.1), "min_bolt_yield_factor" (1.0), "min_factor_of_safety" (1.0, parts),
 "min_bearing_ring" (0.95), "bolt_mesh_mm" (element size round the bolts, 0.4 d), "tightening_only": true (no service load on purpose),
 "refine_factor", "max_mesh_change", "load_steps" (service steps with friction, 4).
Every part needs a yield strength. A part with a pressed edge needs "ductile": true, unless a known metal is named as material; "ductile": false is refused. mm, N, MPa."""
import json
import math
import os

import numpy as np

from . import fits
from . import solid_common as CM
from . import solid_contact as SC
from . import solid_fea as SF

LABEL = SF.LABEL
# d: (pitch, dw min, e min, k max) of hexagon head bolts, ISO 4014, read 1 Jan 2027 in Westfield Fasteners' specification sheet "ISO 4014 - Hex Head Bolts", tables 1 and 2,
# product grade B rows, www.westfieldfasteners.co.uk/Standards/ScrewBolt-HexHd4014-M-THRpart.pdf
HEX = {3: (0.5, 4.45, 5.88, 2.2), 4: (0.7, 5.74, 7.5, 3.0), 5: (0.8, 6.74, 8.63, 3.74), 6: (1.0, 8.74, 10.89, 4.24), 8: (1.25, 11.47, 14.2, 5.54), 10: (1.5, 14.47, 17.59, 6.69),
       12: (1.75, 16.47, 19.85, 7.79), 14: (2.0, 19.15, 22.78, 9.09), 16: (2.0, 22.0, 26.17, 10.29), 20: (2.5, 27.7, 32.95, 12.85), 24: (3.0, 33.25, 39.55, 15.35),
       30: (3.5, 42.75, 50.85, 19.12), 36: (4.0, 51.11, 60.79, 22.92)}
# d: (dw min, dk max plain head) of socket head cap screws, ISO 4762 / DIN 912, read 1 Jan 2027 at torqbolt.com/din-912-socket-cap-screws-with-serration-dimensions-standards-specifications
# (M10 to M24 dw checked against the ISO 4762:1989 sample at cdn.standards.iteh.ai). Head height = d.
SOCKET = {3: (5.07, 5.5), 4: (6.53, 7.0), 5: (8.03, 8.5), 6: (9.38, 10.0), 8: (12.33, 13.0), 10: (15.33, 16.0), 12: (17.23, 18.0), 14: (20.17, 21.0), 16: (23.17, 24.0), 20: (28.87, 30.0),
          24: (34.81, 36.0), 30: (43.61, 45.0), 36: (52.54, 54.0)}
# proof stress and lower yield / Rp0.2 (MPa), ISO 898-1, read 1 Jan 2027 at trfastenings.com/knowledge-base/metric-screws/screws-and-bolts-mechanical-properties (8.8: d <= 16, d > 16)
CLASS = {"4.6": (225, 240), "4.8": (310, 340), "5.6": (280, 300), "5.8": (380, 420), "6.8": (440, 480), "8.8": (580, 640), "8.8+": (600, 660), "10.9": (830, 940), "12.9": (970, 1100)}
EMBED_UM = (3.0, 3.0, 2.0)   # thread, each bearing face, each clamped interface. VDI 2230-1 table 5 for Rz 16 um as used by J. Apeland, CERN-THESIS-2018-006, appendix C-2b, R4
NUT_ROOM = 1.0               # MY CHOICE: free height a nut needs, in d (ISO nuts are 0.8 to 0.9 d high)
CONE = math.tan(math.radians(30))   # pressure cone half-angle (Shigley ch. 8; lifecycle.bolted_joint)
MIN_WALL = 0.7               # full metal round a tapped hole out to this radius, in d: an outside diameter of 1.4 d, where VDI 2230's widening factor C1 for stripping starts (1.4 <= s / d < 1.9, printed in
#                              CERN-THESIS-2018-006 appendices D and F). It is about the thread only; whether the thin wall carries the service load is judged by `sections`
THREAD_ZONE = 0.75           # MY CHOICE, in d: metal closer than this to the axis of an engaged thread carries the thread's own stress, judged by the stripping row
SECTION_STEP = 0.25          # MY CHOICE, in d: distance between the cuts through a bolt zone; they also run at 45 and 90 degrees to the bolt, every 15 degrees round it
SECTION_MIN = 6              # MY CHOICE: a cut through fewer elements than this, or less than SECTION_AREA d^2 of metal, is a sliver whose section stress means nothing
SECTION_AREA = 0.05
SWALLOWED = 0.10             # MY CHOICE: with less than this share of a section outside the bolt zones, no stress peak of that section is seen: it is judged by its section stress alone
MIN_ENGAGE = 0.5             # MY CHOICE: engaged thread under half a diameter is refused; above that the stripping row decides
SEARCH_TOL = 0.02            # mm: how exactly "at" must lie on the bearing face
DEFAULTS = {"min_closed_fraction": 0.6, "min_clamp_left": 0.1, "max_slip_mm": 0.01, "min_slip_factor": 1.3, "min_proof_factor": 1.1, "min_bolt_yield_factor": 1.0,
            "min_factor_of_safety": 1.0, "min_bearing_ring": 0.95}   # MY CHOICE, all but 1.3 (the slip factor lifecycle.bolted_joint asks for)
BOLT_KEYS = {"name", "size", "d_mm", "pitch_mm", "bearing_d_mm", "class", "proof_mpa", "yield_mpa", "head", "nut", "thread", "head_type", "washer", "shank_mm", "preload_n", "torque_nm",
             "nut_factor", "tightening_scatter", "preload_range_n", "embedding_um", "E_mpa", "model", "head_friction"}
OWN_KEYS = set(DEFAULTS) | {"bolts", "bearing_limit_mpa", "bolt_mesh_mm", "tightening_only"}
USUAL_FRICTION = 0.2         # MY CHOICE: a friction above this is pointed out in the row (CERN-THESIS-2018-006 appendix C-1a table 6 takes 0.2 for steel on steel)
CURVE_RELIEF = 1.7           # MY CHOICE: Netgen's curvature rule relaxed by this, about 7 curved elements round a hole on the first mesh, 11 on the second
EXACT_TRIES = 8              # MY CHOICE: iterations given to each try without the proximal term, and between two tries
HOLE_TRIES = 3               # MY CHOICE: so often the elements round the bolts are made 0.6 x as large when they show less than 95 % of a threaded hole's wall
LITTLE_LOAD = 0.01           # MY CHOICE: a service load under this share of the smallest preload is pointed out in a row
EDGE_DENT = 0.1              # MY CHOICE, in d: a CAD-sharp edge pressing on a clamped face has endless elastic stress; what happens closer than this to it is a local dent, not judged
OPEN_GAP = 3e-4              # mm, MY CHOICE: faces further apart than this count as open. Small against the 2 um of roughness that one interface flattens. Nine meshes of one joint read 0.76 to 0.81;
#                              "pressure > 1 % of the mean" read 0.73 to 0.83 there. The reading depends on this number (0.1 um: 0.59 to 0.68, 1 um: 0.94 to 0.98), so it belongs with the limit of 0.6
EDGE_MATCH = 0.05            # MY CHOICE, in d: a part that goes on by less than this beyond another's edge ends with it (two equal holes meshed differently differ by a few hundredths of a mm)
EDGE_DROP = 0.45             # MY CHOICE: "edge" = near the peak the contact pressure falls by this much from one node to the next. Clamped holes 0.10 to 0.37, a part hanging over an edge 0.52 to 0.56,
#                              the punch edges of docs/benchmarks/solid_contact.md 0.59 to 1
EDGE_NEED = 1.1              # so its error band is this x sqrt(element size / EDGE_DENT d), at most solid_contact's x 8: in the 27 punch runs of docs/benchmarks/solid_contact.md the
#                              true / judged peak was at most 1.04 x sqrt(facet / width of the edge zone)
SMALL_OVERLAP = 1e-3 * EMBED_UM[2]   # mm, MY CHOICE: an overlap below what the roughness of one clamped interface flattens by anyway is allowed whatever solid_contact's default says
MIN_THROUGH = 0.05           # MY CHOICE: less than this share of the service load passing the joint means the joint was not tested
MAX_BOLT_SY = 1600.0         # MPa, MY CHOICE: aerospace bolts end about here; above it the number is a slip
BOLT_E = (4e4, 2.3e5)        # MPa, magnesium to steel: outside it the unit is wrong, and a soft bolt hides its share of the load


# ---------------------------------------------------------------- reading a bolt
class Bolt:
    """one bolt of the spec: sizes, strengths, preload range, axis."""

    def __init__(self, d, i, bodies):
        num, w = SC._num, f"bolt {d.get('name', i + 1)!r}" if isinstance(d, dict) else f"bolt {i + 1}"
        CM.known_keys(d, BOLT_KEYS, w)
        self.name, self.where, self.spec = str(d.get("name", f"bolt{i + 1}")), w, d
        for k in ("d_mm", "pitch_mm", "bearing_d_mm", "proof_mpa", "yield_mpa", "preload_n", "torque_nm", "nut_factor", "E_mpa"):
            num(d, k, w, above=0)
        num(d, "tightening_scatter", w, lo=1, hi=5)
        num(d, "shank_mm", w, lo=0)
        num(d, "embedding_um", w, lo=0, hi=200)
        num(d, "head_friction", w, lo=0, hi=SC.MAX_FRICTION)
        self.socket = d.get("head_type", "hex")
        if self.socket not in ("hex", "socket"):
            raise ValueError(f"{w}: head_type must be \"hex\" or \"socket\"")
        self.socket = self.socket == "socket"
        self.solid = d.get("model", "beam")
        if self.solid not in ("beam", "solid"):
            raise ValueError(f"{w}: model must be \"beam\" or \"solid\"")
        self.solid = self.solid == "solid"
        if "head_friction" in d and not self.solid:
            raise ValueError(f"{w}: head_friction goes with model \"solid\"; a beam bolt's head is tied")
        if ("size" in d) == ("d_mm" in d):
            raise ValueError(f"{w}: give size (\"M12\") or d_mm with pitch_mm and bearing_d_mm")
        if "size" in d:
            s = str(d["size"])
            try:
                self.d = int(s[1:]) if s[:1] == "M" else 0
            except ValueError:
                self.d = 0
            if self.d not in HEX:
                raise ValueError(f"{w}: size {s!r} is not tabulated ({', '.join(f'M{k}' for k in HEX)}); give d_mm, pitch_mm and bearing_d_mm")
            pitch, dw, e, k = HEX[self.d]
            if self.socket:
                (dw, e), k = SOCKET[self.d], float(self.d)
            self.pitch, self.dw = float(d.get("pitch_mm", pitch)), float(d.get("bearing_d_mm", dw))
            if self.pitch > pitch * 1.001:
                raise ValueError(f"{w}: pitch {self.pitch:g} mm is coarser than the ISO coarse thread ({pitch:g} mm)")
        else:
            if "pitch_mm" not in d or "bearing_d_mm" not in d:
                raise ValueError(f"{w}: d_mm needs pitch_mm and bearing_d_mm")
            self.d, self.pitch, self.dw = float(d["d_mm"]), float(d["pitch_mm"]), float(d["bearing_d_mm"])
            if self.pitch > 0.3 * self.d:
                raise ValueError(f"{w}: pitch {self.pitch:g} mm does not go with d = {self.d:g} mm")
            e, k = self.dw * (1.0 if self.socket else 1.2), (1.0 if self.socket else 0.7) * self.d
        if not self.d < self.dw <= 2.2 * self.d:
            raise ValueError(f"{w}: bearing diameter {self.dw:g} mm must be above d and at most 2.2 d; use washer for more")
        t = fits.thread(self.d, self.pitch)
        self.As, self.d2, self.D1, self.A3 = t["A_t_mm2"], t["d2"], t["D1"], math.pi / 4 * t["d3"] ** 2
        self.dhead, self.khead = max(e, self.dw), k
        self.t_washer = 0.0
        if d.get("washer") is not None:
            ws = d["washer"]
            CM.known_keys(ws, {"d_mm", "t_mm"}, w + " washer")
            for k2 in ("d_mm", "t_mm"):
                if k2 not in ws:
                    raise ValueError(f"{w} washer: needs {k2}")
                num(ws, k2, w + " washer", above=0)
            if ws["d_mm"] <= self.dw:
                raise ValueError(f"{w} washer: d_mm must be wider than the head's bearing face ({self.dw:g} mm)")
            if self.solid:
                raise ValueError(f"{w}: washer goes with model \"beam\"; for a solid bolt make the washer a body")
            self.t_washer = float(ws["t_mm"])
            self.dhead = max(self.dhead, float(ws["d_mm"]))
            self.dw = min(float(ws["d_mm"]), self.dw + 2 * CONE * self.t_washer)  # the head's pressure spreads through the washer in the 30 degree cone
        if "class" in d:
            c = str(d["class"])
            if c not in CLASS or c.endswith("+"):
                raise ValueError(f"{w}: class {c!r} is not tabulated ({', '.join(k for k in CLASS if not k.endswith('+'))}); give proof_mpa and yield_mpa")
            if "proof_mpa" in d or "yield_mpa" in d:
                raise ValueError(f"{w}: give class, or proof_mpa and yield_mpa, not both")
            self.sp, self.sy = CLASS[c + "+" if c == "8.8" and self.d > 16 else c]
        elif "proof_mpa" in d and "yield_mpa" in d:
            self.sp, self.sy = float(d["proof_mpa"]), float(d["yield_mpa"])
            if self.sp > self.sy:
                raise ValueError(f"{w}: proof stress {self.sp:g} above yield {self.sy:g}")
            if self.sy > MAX_BOLT_SY:
                raise ValueError(f"{w}: yield {self.sy:g} MPa is beyond any bolt (class 12.9 has 1100); at most {MAX_BOLT_SY:g} is accepted")
        else:
            raise ValueError(f"{w}: needs class (\"8.8\") or proof_mpa and yield_mpa: without a strength nothing can be judged")
        self.E = float(d.get("E_mpa", 205000.0))
        CM.check_material(self.E, self.sy, w)
        if not BOLT_E[0] <= self.E <= BOLT_E[1]:
            raise ValueError(f"{w}: E = {self.E:g} MPa is not a bolt material (40000 to 230000)")
        # preload
        ways = [k2 for k2 in ("preload_n", "torque_nm", "preload_range_n") if k2 in d]
        if len(ways) != 1:
            raise ValueError(f"{w}: give exactly one of preload_n, torque_nm, preload_range_n; got {ways or 'none'}")
        if "nut_factor" in d and "torque_nm" not in d:
            raise ValueError(f"{w}: nut_factor goes with torque_nm")
        if "nut_factor" in d and not 0.05 <= d["nut_factor"] <= 0.5:
            raise ValueError(f"{w}: nut_factor {d['nut_factor']:g} is outside 0.05 to 0.5")
        if ways[0] == "preload_range_n":
            SC._vec(d[ways[0]], w + " preload_range_n", (2,))
            self.Fmin, self.Fmax = map(float, d[ways[0]])
            if "tightening_scatter" in d:
                raise ValueError(f"{w}: preload_range_n already is the scatter band")
            if not 0 < self.Fmin <= self.Fmax:
                raise ValueError(f"{w}: preload_range_n must be [min, max] with 0 < min <= max")
            al = self.Fmax / self.Fmin
            self.how = f"preload {self.Fmin:g} to {self.Fmax:g} N as given"
        else:
            K, al = float(d.get("nut_factor", 0.2)), float(d.get("tightening_scatter", 1.6))
            F = float(d["preload_n"]) if ways[0] == "preload_n" else float(d["torque_nm"]) * 1000 / (K * self.d)
            self.Fmin, self.Fmax = 2 * F / (1 + al), 2 * al * F / (1 + al)   # mean F, max / min = alpha_A: CERN-THESIS-2018-006 eq. 15, VDI 2230 R1
            self.how = (f"preload {F:.4g} N" + (f" from {d['torque_nm']:g} Nm at nut factor {K:g}" if ways[0] == "torque_nm" else "")
                        + f", scatter {al:g}{'' if 'tightening_scatter' in d else ' (default, torque wrench)'}: {self.Fmin:.4g} to {self.Fmax:.4g} N")
        if al < 1.35:
            self.how += f"; a scatter of {al:.3g} is the spec's claim, tighter than a torque wrench gives (1.6)"
        if "nut_factor" in d and not 0.12 <= d["nut_factor"] <= 0.3:
            self.how += f"; a nut factor of {d['nut_factor']:g} is the spec's claim, outside the 0.12 to 0.3 of ordinary bolts"
        # axis
        if ("nut" in d) == ("thread" in d) or "head" not in d:
            raise ValueError(f"{w}: needs head and either nut or thread")
        self.tapped = "thread" in d
        ends = [d["head"], d["thread"] if self.tapped else d["nut"]]
        for nm, e2, extra in (("head", ends[0], set()), ("thread" if self.tapped else "nut", ends[1], {"length_mm"} if self.tapped else set())):
            CM.known_keys(e2, {"body", "at"} | extra, f"{w} {nm}")
            if e2.get("body") not in bodies:
                raise ValueError(f"{w} {nm}: body {e2.get('body')!r} is not in bodies")
            if "at" not in e2:
                raise ValueError(f"{w} {nm}: needs at")
            SC._vec(e2["at"], f"{w} {nm} at")
        self.bodies = [e2["body"] for e2 in ends]
        self.ph, self.pn = (np.asarray(e2["at"], float) for e2 in ends)
        self.grip = float(np.linalg.norm(self.ph - self.pn))
        if self.grip < 0.2 * self.d:
            raise ValueError(f"{w}: the grip between head and {'thread' if self.tapped else 'nut'} is only {self.grip:g} mm")
        self.a = (self.ph - self.pn) / self.grip  # from the nut towards the head
        e1 = np.cross(self.a, np.eye(3)[np.argmin(np.abs(self.a))])
        e1 /= np.linalg.norm(e1)
        self.Q = np.stack([self.a, e1, np.cross(self.a, e1)])  # rows: axis, two transverse
        self.c = 0.5 * (self.ph + self.pn)
        self.Le = 0.0
        if self.tapped:
            num(ends[1], "length_mm", w + " thread", above=0)
            if "length_mm" not in ends[1]:
                raise ValueError(f"{w} thread: needs length_mm, the engaged length")
            self.Le = float(ends[1]["length_mm"])
            if self.Le < MIN_ENGAGE * self.d:
                raise ValueError(f"{w}: only {self.Le:g} mm of engaged thread; at least {MIN_ENGAGE:g} d = {MIN_ENGAGE * self.d:g} mm is needed to hold at all")
            if self.solid:
                raise ValueError(f"{w}: model \"solid\" is for through-bolts with a nut; use \"beam\" for a tapped hole")
        self.shank = float(d.get("shank_mm", 0.0))
        if self.shank > self.grip + 2 * self.t_washer + 1e-9:
            raise ValueError(f"{w}: shank_mm {self.shank:g} is longer than the grip {self.grip:g} mm: the nut would sit on plain shank")
        self.fz = 1e-3 * (float(d["embedding_um"]) if "embedding_um" in d else 0.0)   # the default needs the number of clamped interfaces: see build

    def flexibility(self, Ep):
        """6 x 6: relative motion of nut end against head end, at mid-grip, per unit force and moment (frame Q). Length beyond the grip from VDI 2230-1 section 5.1.1 as used in
        CERN-THESIS-2018-006 appendix C-2b R3: head 0.4 d (socket; 0.5 d for a hexagon, the same source gives only the socket value: MY CHOICE), engaged thread
        0.5 d on the root area, nut 0.4 d or tapped part 0.33 d on the nominal area."""
        d, E, An = self.d, self.E, math.pi / 4 * self.d ** 2
        zh, zn = self.grip / 2, -self.grip / 2
        L = self.grip + (1 if self.tapped else 2) * self.t_washer
        plain = self.shank * self.grip / L if L else 0.0
        f = L / self.grip
        seg = [(zh, zh, 0.4 * d if self.socket else 0.5 * d, An, E), (zh, zh - plain, self.shank, An, E), (zh - plain, zn, (self.grip - plain) * f, self.A3, E),
               (zn, zn, 0.5 * d, self.A3, E), (zn, zn, 0.33 * d if self.tapped else 0.4 * d, An, Ep if self.tapped else E)]
        F = np.zeros((6, 6))
        for z0, z1, ln, A, e in seg:
            if ln <= 0:
                continue
            I = A * A / (4 * math.pi)  # noqa: E741
            G = e / 2.6
            S = np.diag([1 / (e * A), 1 / (0.9 * G * A), 1 / (0.9 * G * A), 1 / (2 * G * I), 1 / (e * I), 1 / (e * I)])
            for t, w in ((0.5 - math.sqrt(0.15), 5 / 18), (0.5, 8 / 18), (0.5 + math.sqrt(0.15), 5 / 18)):  # 3-point Gauss, exact for z^2
                T = self.carry(z0 + t * (z1 - z0))
                F += w * ln * T.T @ S @ T
        return F

    @staticmethod
    def carry(z):
        """section force and moment at height z above mid-grip from those at mid-grip (frame Q): m_z = m - z a x f."""
        T = np.eye(6)
        T[4, 2], T[5, 1] = z, -z   # a x e1 = e2, a x e2 = -e1
        return T


def bolt_strength(b, q):
    """stresses in the worst grip section from the force and moment at mid-grip."""
    M = max(float(np.hypot(*(b.carry(z) @ q)[4:])) for z in (b.grip / 2, -b.grip / 2))
    ds = math.sqrt(4 * b.As / math.pi)
    ax, bend = q[0] / b.As, M / (math.pi * ds ** 3 / 32)
    # thread friction torque left in the shank: half the tightening value in service (VDI 2230-1 R8, k_tau = 0.5), M_G = F d2/2 (P / (pi d2) + 1.155 mu_G), as in CERN-THESIS-2018-006 C-1b S9; mu_G 0.12
    tau = b.Fmax * b.d2 / 2 * (b.pitch / (math.pi * b.d2) + 1.155 * 0.12) / (math.pi * ds ** 3 / 16)
    return {"axial_mpa": float(ax), "bending_mpa": float(bend), "bending_moment_nmm": M, "torsion_mpa": float(tau), "combined_mpa": float(math.sqrt((ax + bend) ** 2 + 3 * (0.5 * tau) ** 2))}


def strip_force(b, tau_part, tau_bolt, wall):
    """(force that strips the engaged thread, shear area of the tapped part, C1, C3), VDI 2230-1 R11 as worked through in CERN-THESIS-2018-006 appendices D-2 and F:
    A = pi d_min (Le / P) (P / 2 + (d_min - D2_max) tan 30), F = C1 C3 tau A; wall = diameter of full metal round the hole. d_min and D2_max by the ISO 965-1 tolerance formulas for 6g / 6H
    (written from memory; they give the thesis's M8 and M6 sizes within 0.01 mm). Basic sizes would make the area 30 % too large."""
    d, P, t30 = b.d, b.pitch, math.tan(math.radians(30))
    dmin = d - 1e-3 * (15 + 11 * P + 180 * P ** (2 / 3) - 3.15 / math.sqrt(P))
    D2 = b.d2 + 1e-3 * 1.32 * 90 * P ** 0.4 * d ** 0.1
    A = math.pi * dmin * b.Le / P * (P / 2 + (dmin - D2) * t30)
    x = min(wall / d, 1.9)
    c1 = 1.0 if x >= 1.9 else 3.8 * x - x * x - 2.61
    rs = (P / 2 + (d - b.d2) * t30) / (P / 2 + (b.d2 - (d - 5 * math.sqrt(3) / 8 * P)) * t30) * tau_part / tau_bolt
    c3 = 1.0 if rs <= 0.43 else 0.897 if rs >= 1 else 0.728 + 1.769 * rs - 2.896 * rs ** 2 + 1.296 * rs ** 3
    return c1 * c3 * tau_part * A * min(1.0, 1 / rs), A, c1, c3   # rs > 1: the bolt's own thread goes first


def _bearing_limit(E, sy):
    """default limit of the pressure under a bolt head, MPa. MY CHOICE, kept below the table value that could be read: VDI 2230-1 table A9 gives 760 for S355 JO (yield 325), quoted in
    CERN-THESIS-2018-006 appendix C-2a table 3. Steel: 2 x yield up to 720 MPa, above that 1.4 x yield if that is more; other metals 1.25 x yield."""
    return max(min(2 * sy, 720.0), 1.4 * sy) if E > 1.8e5 else 1.25 * sy


# ---------------------------------------------------------------- is there metal where the bolt needs it
class Probe:
    """is a point inside a body? Exact on the curved elements."""

    def __init__(self, body):
        from scipy.spatial import cKDTree
        m = body.mesh
        V = m.p[:, m.t].transpose(2, 1, 0)  # (ne, 4, 3)
        self.c = V.mean(axis=1)
        self.r = np.linalg.norm(V - self.c[:, None], axis=2).max(axis=1)
        self.V, self.tree = V, cKDTree(self.c)
        X = body.basis.doflocs[:, ::3].T
        self.X10 = X[body.basis.element_dofs[::3].T // 3]
        self.inv = np.linalg.inv((V[:, 1:] - V[:, :1]).transpose(0, 2, 1))
        self.lo, self.hi = X.min(axis=0), X.max(axis=0)
        self.scale = body.scale
        self.skin = m.p[:, np.unique(m.facets[:, body.bfacets])].T

    def inside(self, x):
        x = np.atleast_2d(x)
        out = np.zeros(len(x), dtype=bool)
        k = np.nonzero(np.all((x > self.lo - 1e-9) & (x < self.hi + 1e-9), axis=1))[0]
        near = self.tree.query_ball_point(x[k], 1.15 * self.r.max())
        i, c = np.repeat(k, [len(v) for v in near]), np.concatenate([np.asarray(v, dtype=np.int64) for v in near]) if len(k) else np.zeros(0, dtype=np.int64)
        near = np.linalg.norm(self.c[c] - x[i], axis=1) <= 1.15 * self.r[c]
        i, c = i[near], c[near]
        if not len(c):
            return out
        y = np.einsum("eij,ej->ei", self.inv[c], x[i] - self.V[c, 0])
        good = np.ones(len(c), dtype=bool)
        for _ in range(6):  # Newton on the curved map
            N, dN = _tet10(np.clip(y, -0.5, 1.5))
            r = np.einsum("en,end->ed", N, self.X10[c]) - x[i]
            J = np.einsum("end,enk->edk", self.X10[c], dN)
            good &= np.abs(np.linalg.det(J)) > 1e-18 * self.scale ** 3
            J[~good] = np.eye(3)
            y = y - np.linalg.solve(J, r[..., None])[..., 0]
        hit = good & (np.minimum(y.min(axis=1), 1 - y.sum(axis=1)) > -1e-6) & (np.linalg.norm(r, axis=1) < 1e-4 * self.scale)
        out[i[hit]] = True
        return out


def _tet10(y):
    """P2 shape functions and gradients in skfem's order: corners, then edges 01, 12, 02, 03, 13, 23."""
    L = np.concatenate([1 - y.sum(axis=1, keepdims=True), y], axis=1)
    dL = np.vstack([-np.ones(3), np.eye(3)])
    N = [L[:, k] * (2 * L[:, k] - 1) for k in range(4)] + [4 * L[:, a] * L[:, b] for a, b in CM._EDGES]
    dN = [(4 * L[:, k] - 1)[:, None] * dL[k] for k in range(4)] + [4 * (L[:, a][:, None] * dL[b] + L[:, b][:, None] * dL[a]) for a, b in CM._EDGES]
    return np.stack(N, 1), np.stack(dN, 1)


def _ring(b, p, r, z, n=36):
    """points on circles of radii r, at heights z along the bolt axis from p."""
    t = np.arange(n) * 2 * math.pi / n
    circ = np.cos(t)[:, None] * b.Q[1] + np.sin(t)[:, None] * b.Q[2]
    r, z = np.atleast_1d(r), np.atleast_1d(z)
    return (p + r[:, None, None, None] * circ[None, None] + z[None, :, None, None] * b.a).reshape(-1, 3), (len(r), len(z), n)


def probe_bolt(b, probes, ring_needed):
    """refuse a bolt with no metal to hold it, or metal where the bolt itself has to be. Everything is read from the real mesh."""
    w, d = b.where, b.d
    end = "threaded hole" if b.tapped else "nut"
    zs = np.linspace(0.02, 0.98, 25) * b.grip
    for bn, pr in probes.items():
        for r, what in ((np.array([0.0, 0.2, 0.35]) * d, "no hole"), (np.array([0.485]) * d, "hole too tight")):
            pts, shape = _ring(b, b.pn, r, zs)
            hit = pr.inside(pts).reshape(shape)
            if hit.mean(axis=2).max() > 0.1:  # a tenth of a circle in metal
                k = int(hit.mean(axis=2).max(axis=0).argmax())
                raise ValueError(f"{w}: {what} for it in body {bn!r}: metal of that part is where the d {d:g} mm bolt runs, {b.grip - zs[k]:.3g} mm below the head's bearing face")
        v = pr.skin - b.pn   # corners of the surface mesh lie on the true surface; curved elements between them can be 1 % off on a coarse mesh
        z = v @ b.a
        r = np.linalg.norm(v - z[:, None] * b.a, axis=1)[(z > 0.01 * b.grip) & (z < 0.99 * b.grip)]
        if r.min(initial=math.inf) < 0.499 * d:
            raise ValueError(f"{w}: hole too tight for it in body {bn!r}: the surface comes within {r.min():.4g} mm of the axis of a d {d:g} mm bolt")
    for nm, p, s, bn in (("head", b.ph, 1, b.bodies[0]),) + ((("nut", b.pn, -1, b.bodies[1]),) if not b.tapped else ()):
        t = 0.05 * d
        pts, _ = _ring(b, p, 0.5 * b.dw * np.array([0.995]), [-s * t], 72)
        got = float(probes[bn].inside(pts).mean())
        mid, _ = _ring(b, p, [0.5 * (0.5 * d + 0.5 * b.dw)], [-s * t], 72)
        if probes[bn].inside(mid).mean() == 0 and got == 0:
            raise ValueError(f"{w}: no metal under the {nm}: body {bn!r} has nothing at ({', '.join(f'{v:.4g}' for v in p)}) to hold it")
        if got < ring_needed:
            raise ValueError(f"{w}: only {100 * got:.0f} % of the {nm}'s bearing ring (diameter {b.dw:g} mm) lies on metal of {bn!r}; {100 * ring_needed:g} % is needed. "
                             f"The {nm} hangs over an edge, a slot or too large a hole: move the bolt, or add a washer")
        h = b.t_washer + (b.khead if nm == "head" else NUT_ROOM * d)
        pts, shape = _ring(b, p, 0.5 * b.dhead * np.array([0.2, 0.6, 0.98]), s * np.linspace(0.04 * d, h, 12))
        for other, pr in probes.items():
            if pr.inside(pts).any():
                raise ValueError(f"{w}: no room for the {nm}: body {other!r} fills part of the space it needs (diameter {b.dhead:.4g} mm, height {h:.3g} mm)")
    if b.tapped:
        pr = probes[b.bodies[1]]
        zt = -np.linspace(0.02, 0.98, 15) * b.Le
        if pr.inside(_ring(b, b.pn, np.array([0.0, 0.2, 0.35]) * d, zt)[0]).mean() > 0.02:
            raise ValueError(f"{w}: no hole for its thread in body {b.bodies[1]!r}: the {b.Le:g} mm of engaged thread run through solid metal")
        pts, shape = _ring(b, b.pn, [0.56 * d, MIN_WALL * d], zt)
        full = pr.inside(pts).reshape(shape).mean(axis=(1, 2))
        if full[0] < 0.97:
            raise ValueError(f"{w}: no metal to hold the thread: {100 * (1 - full[0]):.0f} % of the wall round the {end} in {b.bodies[1]!r} is missing (a hole too large, too shallow, or open at the side)")
        if full[1] < 0.97:
            raise ValueError(f"{w}: the threaded hole in {b.bodies[1]!r} breaks out: metal is missing within {MIN_WALL:g} d = {MIN_WALL * d:.3g} mm of its axis")
        out = np.array([MIN_WALL, 0.8, 0.9, 0.95]) * d
        pts, shape = _ring(b, b.pn, out, zt)
        ok = np.cumprod(pr.inside(pts).reshape(shape).mean(axis=(1, 2)) >= 0.97)
        b.wall = 2 * float(out[max(int(ok.sum()) - 1, 0)])   # diameter of full metal round the thread


# ---------------------------------------------------------------- ties of a beam bolt
def _subdivide(k):
    """centroids of the 4^k equal sub-triangles of a triangle, barycentric."""
    T = np.eye(3)[None]
    for _ in range(k):
        m01, m12, m20 = 0.5 * (T[:, 0] + T[:, 1]), 0.5 * (T[:, 1] + T[:, 2]), 0.5 * (T[:, 2] + T[:, 0])
        T = np.concatenate([np.stack(t, 1) for t in ((T[:, 0], m01, m20), (m01, T[:, 1], m12), (m20, m12, T[:, 2]), (m01, m12, m20))])
    return T.mean(axis=1)


class CoarseHole(ValueError):
    """the mesh shows too little of a threaded hole's wall; a finer one may show all of it."""


class Tie:
    """an area of a body that a bolt end holds: mean motion of the area (6 rows) and, transposed, a linearly varying traction with a given force and moment."""

    def __init__(self, b, body, which):
        self.body, flat = body.name, which != "thread"
        P, n, A = body.facet_geometry(body.bfacets)
        p, s = (b.ph, 1) if which == "head" else (b.pn, -1)
        rel = P - p
        z = rel @ b.a
        rad = np.linalg.norm(rel - z[..., None] * b.a, axis=2)
        if flat:
            pick = (np.abs(z).max(axis=1) < SEARCH_TOL) & (s * (n @ b.a) > 0.999)
            pick &= _reach(rel, z, b.a) <= 0.5 * b.dw
        else:
            pick = (rad.max(axis=1) < 0.56 * b.d) & (rad.min(axis=1) > 0.35 * b.d) & (np.abs(n @ b.a) < 0.2) & (z.min(axis=1) < 0) & (z.max(axis=1) > -b.Le)
        fac = body.bfacets[pick]
        if not len(fac):
            raise ValueError(f"{b.where}: " + (f"no flat face of {body.name!r} at the {which}'s 'at' point, square to the bolt (within {SEARCH_TOL:g} mm)" if flat else
                                              f"no hole wall for the thread in {body.name!r} at a radius between 0.35 d and 0.56 d"))
        h = math.sqrt(A[pick].max())
        L = _subdivide(min(max(int(math.ceil(math.log2(h / (0.04 * b.d)))), 2), 6))
        i, L = np.repeat(np.arange(len(fac)), len(L)), np.tile(L, (len(fac), 1))
        x, _, J = body.on_facets(fac, i, L)
        w = A[pick][i] / (len(L) // len(fac)) * J
        zz = (x - p) @ b.a
        rr = np.linalg.norm(x - p - zz[:, None] * b.a, axis=1)
        keep = rr <= 0.5 * b.dw if flat else (zz <= 0) & (zz >= -b.Le)
        i, L, x, w, rr = i[keep], L[keep], x[keep], w[keep], rr[keep]
        self.area = W = float(w.sum())
        self.hole_d = 2 * math.sqrt(max(0.25 * b.dw ** 2 - W / math.pi, 0.0)) if flat else 2 * float(w @ rr / W)
        if not flat and W < 0.95 * math.pi * self.hole_d * b.Le:
            raise CoarseHole(f"{b.where}: the thread finds only {100 * W / (math.pi * self.hole_d * b.Le):.0f} % of its hole wall in {body.name!r}: the engaged length {b.Le:g} mm may be longer than the hole, or the mesh round the hole stays too coarse (give a smaller bolt_mesh_mm)")
        xm = w @ x / W
        r = x - xm
        Ji = np.linalg.inv(np.sum(w * np.sum(r * r, axis=1)) * np.eye(3) - (r * w[:, None]).T @ r)
        six, N = body.facet_nodes(fac)[i], SC._p2(L)
        nn = body.basis.N // 3
        mom = np.zeros((4, nn))  # integral of w N and of w r N
        for k, v in enumerate((w, *(w[:, None] * r).T)):
            mom[k] = np.bincount(six.ravel(), (v[:, None] * N).ravel(), minlength=nn)
        t, th = np.zeros((3, 3 * nn)), np.zeros((3, 3 * nn))
        for g in range(3):
            t[g, g::3] = mom[0] / W
        for g, (u, v) in enumerate(((1, 2), (2, 0), (0, 1))):  # (r x u)_g = r_u u_v - r_v u_u
            th[g, v::3] += mom[1 + u]
            th[g, u::3] -= mom[1 + v]
        th = Ji @ th
        o = b.c - xm
        t = t + np.array([[0, o[2], -o[1]], [-o[2], 0, o[0]], [o[1], -o[0], 0]]) @ th  # theta x o
        self.rows = np.vstack([b.Q @ t, b.Q @ th])


def _reach(rel, z, a):
    """smallest distance from the axis to each triangle (in the plane across the axis)."""
    q = rel - z[..., None] * a
    best = np.full(len(q), np.inf)
    sgn = []
    for i in range(3):
        u, e = q[:, i], q[:, (i + 1) % 3] - q[:, i]
        t = np.clip(-np.sum(u * e, axis=1) / np.maximum(np.sum(e * e, axis=1), 1e-300), 0, 1)
        best = np.minimum(best, np.linalg.norm(u + t[:, None] * e, axis=1))
        sgn.append(np.cross(u, e) @ a)
    sgn = np.array(sgn)
    return np.where(np.all(sgn >= 0, axis=0) | np.all(sgn <= 0, axis=0), 0.0, best)


# ---------------------------------------------------------------- solid bolts
class BoltBody(SC.Body):
    """a solid bolt. w moves everything on the nut side of the cut by 1 mm towards the head; u contains s w, whose strain is not elastic."""

    def cut(self, b):
        X = self.basis.doflocs[:, ::3].T
        z = (X - b.pn) @ b.a / b.grip
        psi = np.clip((0.75 - z) / 0.5, 0, 1)   # ramp inside the middle half of the grip
        self.w = (psi[:, None] * b.a).ravel()
        self.s = 0.0

    def prepare(self):
        super().prepare()
        self.Kw = self.K @ self.w
        v = self.w - self.kplus(self.Kw)
        self.cw = np.linalg.lstsq(self.R, v, rcond=None)[0]  # w = K+ K w + R cw
        if np.abs(self.R @ self.cw - v).max() > 1e-7:
            raise ValueError(f"bolt body {self.name!r}: the pretension cut does not separate head and nut")

    def corner_stress(self):
        keep, self.u = self.u, self.u - self.s * self.w
        try:
            return super().corner_stress()
        finally:
            self.u = keep


def solid_bolt_spec(b, h, name):
    """(body spec, [contact specs]) of a solid bolt with its nut: head, plain shank d, threaded part as its root cylinder, nut."""
    cyl = lambda z, r, h: {"cylinder": {"base": (b.pn + z * b.a).tolist(), "axis": b.a.tolist(), "radius": float(r), "height": float(h)}}  # noqa: E731
    ov, g = 0.3 * b.d, b.grip
    sh = [cyl(-ov, math.sqrt(b.A3 / math.pi), g - b.shank + 2 * ov)]
    if b.shank > 0:
        sh.append(cyl(g - b.shank, b.d / 2, b.shank + ov))
    sh = {"fuse": [*sh, cyl(g, b.dw / 2, b.khead), cyl(-0.8 * b.d, b.dw / 2, 0.8 * b.d)]}
    body = {"mesh": lambda scale: SC.mesh_body(sh, h * scale, scale=scale), "E_mpa": b.E, "nu": 0.3, "yield_mpa": b.sy}
    con = []
    for nm, p, bn in (("head", b.ph, b.bodies[0]), ("nut", b.pn, b.bodies[1])):
        sel = {"plane": {"point": p.tolist(), "normal": b.a.tolist()}, "tol": 1e-4}
        con.append({"name": f"{name}/{nm}", "a": name, "select_a": sel, "b": bn, "select_b": sel, "slave": "a", "friction": float(b.spec.get("head_friction", 0.1)), "search_mm": 0.1 * b.d})
    return body, con


# ---------------------------------------------------------------- the solver
class BoltedModel(SC.ContactModel):
    """solid_contact's system with more unknowns next to the rigid modes al: the shortening s of every solid bolt's cut and the six forces q of every beam bolt.

        gap   = C p + G al + (B w) s + X q + g                    X = B K+ E^T
        al:     G^T p + (E R)^T q + R^T f = 0                     force and moment balance of each body
        s:      (B w)^T p + F = 0      (tightening: cut force F)  or s held
        q:      X^T p + E R al + (E K+ E^T + D) q + E u0 = e0     D flexibility of the bar, e0 its locked shortening; or the axial force held
    With y = (al, s, q) this is the contact lane's saddle system with a block M, solved by the same active set / semismooth Newton."""

    def __init__(self, bodies, pairs, bolts):
        for b in bolts:
            if b.solid:
                bodies[b.body].__class__ = BoltBody
                bodies[b.body].cut(b)
        super().__init__(bodies, pairs)
        self.bolts = bolts
        self.solids, self.beams = [b for b in bolts if b.solid], [b for b in bolts if not b.solid]
        na, ns, nq = self.G.shape[1], len(self.solids), 6 * len(self.beams)
        self.na, self.ns, self.nq = na, ns, nq
        self.f0 = {bn: b.f.copy() for bn, b in bodies.items()}
        self.ud0, self.gm0, self.gq0 = {bn: b.ud.copy() for bn, b in bodies.items()}, self.gmove.copy(), self.gq.copy()
        self.E = {}
        for bn, b in bodies.items():
            E = np.zeros((nq, b.basis.N))
            for k, bo in enumerate(self.beams):
                for tie, sg in ((bo.ties[0], -1), (bo.ties[1], 1)):
                    if tie.body == bn:
                        E[6 * k: 6 * k + 6] += sg * tie.rows
            self.E[bn] = E
        X = np.zeros((self.G.shape[0], nq))
        M = np.zeros((na + ns + nq,) * 2)
        self.Eu0 = np.zeros(nq)
        for i, (bn, b) in enumerate(bodies.items()):
            E = self.E[bn]
            if E.any():
                KE = b.kplus(E.T)
                X += self.B[bn] @ KE
                M[na + ns:, na + ns:] += E @ KE
                m = slice(self.mode_off[i], self.mode_off[i + 1])
                M[na + ns:, m] = E @ b.R
                M[m, na + ns:] = M[na + ns:, m].T
                self.Eu0 += E @ self.u0[bn]
        self.D = np.zeros((nq, nq))
        for k, bo in enumerate(self.beams):
            self.D[6 * k: 6 * k + 6, 6 * k: 6 * k + 6] = bo.flexibility(bodies[bo.bodies[1]].E)
        M[na + ns:, na + ns:] += self.D
        self.M = 0.5 * (M + M.T)
        self.Gs = np.stack([self.B[b.body] @ bodies[b.body].w for b in self.solids], -1) if ns else np.zeros((self.G.shape[0], 0))
        self.Y = np.hstack([self.G, self.Gs, X])
        self.axial = na + ns + 6 * np.arange(len(self.beams))

    def _modes(self, A, free):
        """directions of the free unknowns y that the active rows A, or the bolts, resist (orthonormal), and the rigid ones nothing resists."""
        ny = len(free)
        mot = np.nonzero(free[: self.na + self.ns])[0]
        qf = self.na + self.ns + np.nonzero(free[self.na + self.ns:])[0]
        rows = np.vstack([self.Y[np.ix_(A, mot)] / self.w[A % self.n][:, None], self.M[np.ix_(qf, mot)]])
        H = np.zeros((ny, 0))
        Z = np.zeros((ny, 0))
        if len(mot):
            if len(rows):
                _, s, Vt = np.linalg.svd(rows, full_matrices=True)
                r = int(np.sum(s > 1e-8 * max(s[0], 1e-300) * max(rows.shape)))
            else:
                Vt, r = np.eye(len(mot)), 0
            H, Z = np.zeros((ny, r)), np.zeros((ny, len(mot) - r))
            H[mot], Z[mot] = Vt[:r].T, Vt[r:].T
        I = np.zeros((ny, len(qf)))  # noqa: E741
        I[qf, np.arange(len(qf))] = 1.0
        return np.hstack([H, I]), Z

    def _held_y(self, nodes, drive, free):
        """do these nodes and the bolts resist every rigid direction that `drive` pushes in, out of those that the whole contact could resist?"""
        rows = lambda a: np.concatenate([a] + [k * self.n + a[self.mu[a] > 0] for k in range(1, len(self.blocks))])  # noqa: E731
        Z, Za = self._modes(rows(nodes), free)[1], self._modes(rows(np.arange(self.n)), free)[1]
        d = np.where(np.arange(len(drive)) < self.na + self.ns, drive, 0.0)
        d = d - Za @ (Za.T @ d)
        return float(np.abs(Z.T @ d).max(initial=0.0)) <= SC.KKT_TOL * max(np.abs(drive).max(initial=0.0), 1e-300)

    def check_held(self):
        """with every facing node closed and every bolt tight, can a load still push a body away?"""
        idx = np.concatenate([np.arange(self.n)] + [k * self.n + np.nonzero(self.mu > 0)[0] for k in range(1, len(self.blocks))])
        Z = self._modes(idx, np.ones(self.na + self.ns + self.nq, dtype=bool))[1][: self.na]
        if not Z.size:
            return
        drive = Z @ (Z.T @ self.r0)
        scale = max(max(np.abs(f).sum() for f in self.f0.values()), 1e-300)
        for i, bn in enumerate(self.bodies):
            d = drive[self.mode_off[i]: self.mode_off[i + 1]]
            if len(d) and np.abs(d).max() > 1e-6 * scale:
                raise ValueError(f"body {bn!r} is held neither by a fix nor by the bolts and contacts against its load; add a fix")

    def run(self, F, embed, steps):
        """tighten to the forces F (one per bolt, order of self.bolts), lock, take off the embedding, apply the loads. Returns (after tightening, in service): dicts of `snapshot`."""
        fr = len(self.blocks) > 1
        F, embed = (np.array([v[self.bolts.index(b)] for b in self.solids + self.beams], float) for v in (F, embed))
        ns, n2 = self.ns, self.na + self.ns
        ny = n2 + self.nq
        p, y, h_prev = np.zeros(len(self.blocks) * self.n), np.zeros(ny), np.zeros(len(self.blocks) * self.n)
        act = np.zeros(self.n, dtype=bool)
        act[self._start()] = True
        self.iterations, self.converged, self.why, self.stuck, self.start_springs = 0, True, "", act, 0
        e0, out = np.zeros(self.nq), []
        for stage in (1, 2):
            free = np.ones(ny, dtype=bool)
            if stage == 1:
                free[self.axial] = False
            else:
                free[self.na: n2] = False
            n_steps = ((2, steps) if fr else (1, 1))[stage - 1]
            y_from = y.copy()
            for st in range(1, n_steps + 1):
                t = st / n_steps
                lf, hold, ry = (0.0 if stage == 1 else t), np.zeros(ny), np.zeros(ny)
                ry[: self.na] = lf * self.r0
                if stage == 1:
                    hold[self.axial] = t * F[ns:]
                    ry[self.na: n2] = t * F[:ns]
                else:
                    hold[self.na: n2] = y_from[self.na: n2] - t * embed[:ns]
                    ry[n2:] = lf * self.Eu0 - e0
                    ry[self.axial] += t * embed[ns:]
                def go(k, p, y, act):
                    for c in (1.0, 0.1, 0.01) if fr else (1.0,):
                        res = self._newton_y(lf, k, p, np.where(free, y, hold), act, h_prev, self.cs * c, free, ry)
                        if res[-1]:
                            break
                    return res
                res = (p, y, act, None, True)
                if stage == 1 and st == 1 and self.na:   # parts that start apart have to travel first, and the start-up spring may stop them short: soften it until the closed
                    for j in range(SC.START_SPRINGS):   # contacts hold the bolts' pull by themselves, as solid_contact does; then solve without it
                        res = go(self.k0 * SC.START_SOFTER ** j, *res[:3])
                        self.start_springs = j + 1
                        if self._held_y(np.nonzero(res[2])[0], ry + self.M @ np.where(free, 0.0, hold), free) or not res[-1]:
                            break
                res = go(0.0, *res[:3])
                p, y, act, h, ok = res
                if not ok:
                    self.converged = False
                    drive = ry + self.M @ np.where(free, 0.0, y)
                    self.why = ("a part slides or opens without limit" if not self._held_y(np.nonzero(self.stuck)[0], drive, free)
                                else f"the contact state was still changing after {SC.MAX_ITER} iterations; the joint may be close to sliding or opening, or a finer mesh or more load_steps may settle it")
                    break
                h_prev = h
            if stage == 1:  # lock: the axial row holds in this state with e0
                r = self.Y[:, n2:].T @ p + self.M[n2:] @ y
                e0[self.axial - n2] = r[self.axial - n2]
                self.stiff = {b.name: (1 / self.D[6 * i, 6 * i], float(F[ns + i] / (e0[6 * i] - self.D[6 * i, 6 * i] * F[ns + i]))) for i, b in enumerate(self.beams)}  # bolt, clamped parts
            self.p, self.y, self.active, self.load_steps = p, y, act, steps if fr else 1
            self._finish(0.0 if stage == 1 else 1.0)
            if stage == 1:
                for i, b in enumerate(self.solids):  # parts: mean motion of the two bearing areas; bolt: the rest of the cut's shortening
                    part = b.ties[1].rows[0] @ self.bodies[b.bodies[1]].u - b.ties[0].rows[0] @ self.bodies[b.bodies[0]].u
                    self.stiff[b.name] = (float(F[i] / (y[self.na + i] - part)), float(F[i] / part))
            out.append(self.snapshot())
            if not self.converged:
                if stage == 1:
                    out.append(out[0])
                break
        return out

    def _finish(self, lf):
        """displacements and every balance figure by solid_contact's own recovery, with the bolt forces as loads on the bodies."""
        n2 = self.na + self.ns
        q, s = self.y[n2:], self.y[self.na: n2]
        self.alpha = self.y[: self.na].copy()
        for i, (bn, b) in enumerate(self.bodies.items()):
            b.ud = lf * self.ud0[bn]
            b.fd = -(b.K @ b.ud)
            b.f = lf * self.f0[bn] + self.E[bn].T @ q
            if isinstance(b, BoltBody):
                b.s = float(s[[x.body for x in self.solids].index(bn)])
                b.f = b.f + b.s * b.Kw
                self.alpha[self.mode_off[i]: self.mode_off[i + 1]] += b.s * b.cw
        self.gmove = lf * self.gm0
        keep, self.r0 = self.r0, np.zeros(0)  # the free-sliding search in _recover knows nothing of bolts; motion nothing resists stays as solved
        try:
            self._recover()
        finally:
            self.r0 = keep
        if self.nq:  # the bar law, from the recovered displacements
            rel = sum(self.E[bn] @ b.u for bn, b in self.bodies.items())
            self.bar = (rel + self.D @ q)[:: 6]

    def snapshot(self):
        """what the checks need of one state."""
        sn = {"kkt": dict(self.kkt), "iterations": self.iterations, "pairs": {}, "bolts": {}, "bodies": {}}
        t = {}
        for p, o in zip(self.pairs, self.off):
            tr = -(p.q_p)[:, None] * p.qn
            if p.mu > 0:
                for k in (1, 2):
                    tr = tr - p.Phi @ (self.p[k * self.n + o: k * self.n + o + len(p.nodes)][:, None] * p.T[k - 1])
            t[p.name] = p.qw[:, None] * tr   # force on the slave at each point
            sn["pairs"][p.name] = {"force": t[p.name], "p": p.q_p.copy(), "slip": p.q_slip.copy(), "slide": self.slide(p), **self.pair_result(p),
                                   "gap_change_mm": float(np.abs(p.q_gap - p.qg).max()), "overlap_limit": max(SC._overlap_limit(p, float(p.nodal_p.max())), SMALL_OVERLAP), "gap": p.q_gap.copy(), "nodal": p.nodal_p.copy()}
        for i, b in enumerate(self.beams):
            sn["bolts"][b.name] = self.y[self.na + self.ns + 6 * i:][:6].copy()
        for b in self.solids:
            pr = next(p for p in self.pairs if p.name == f"{b.body}/nut")
            f = -t[pr.name]                  # bolt on part: pr's slave is the bolt
            sn["bolts"][b.name] = np.concatenate([b.Q @ f.sum(axis=0), b.Q @ np.cross(pr.qx - b.c, f).sum(axis=0)])
        for bn, b in self.bodies.items():
            vm = b.von_mises(b.nodal_stress())
            U = np.linalg.norm(b.u.reshape(-1, 3), axis=1)
            e, r = self.strain(b) if not isinstance(b, BoltBody) else (float(vm.max() / b.E), 0.0)
            sn["bodies"][bn] = {"vm": vm, "vc": b.von_mises(b._corner), "u": b.u.copy(), "max_displacement_mm": float(U.max()), "max_strain": e, "max_rotation_rad": r}
        return sn

    def _newton_y(self, lf, k, p, y, act, h_prev, c, free, ry):
        """solid_contact's _newton for the unknowns (p, y): held entries of y keep their value, M couples y, the rest is the same method."""
        n, na = self.n, self.na
        fr = len(self.blocks) > 1
        seen, single, exact, kept, tried = {}, False, False, None, -99   # exact: no proximal term in this iteration; kept: the state before the first such try
        gconst = self.gq0 + lf * self.h0
        q = p.copy()
        known = np.nonzero(self.col >= 0)[0]
        h = gconst + (self.C[:, self.col[known]] @ q[known] if len(known) else 0.0) + self.Y @ y
        status = np.zeros(n, dtype=np.int8)  # 0 open, 1 stick, 2 slip
        status[act] = 1 if not fr else 2
        status[act & (self.mu > 0)] = 1
        rigid = np.zeros(len(y))
        rigid[: na + self.ns] = free[: na + self.ns]
        size = max(np.abs(ry).max(initial=0.0), np.abs(y[self.axial]).max(initial=0.0), 1e-300)
        for it in range(SC.MAX_ITER):
            self.iterations += 1
            a = np.nonzero(status > 0)[0]
            f = np.nonzero((status > 0) & (self.mu > 0))[0] if fr else np.zeros(0, dtype=np.int64)
            cols = np.concatenate([a, n + f, 2 * n + f])
            self._columns(cols)
            m, n1, nf = len(cols), len(a), len(f)
            prox = k0 = k
            if k == 0 and fr and na and not exact:
                prox, k0 = 1e-2 * self.k0, 0.0
            if prox > 0:
                H = np.eye(len(y))[:, free]
            else:
                H = self._modes(cols if fr else a, free)[0]
            hold = np.where(free, 0.0, y)
            nh = H.shape[1]
            Ya = self.Y[cols]
            S, r = np.zeros((m + nh, m + nh)), np.zeros(m + nh)
            S[:m, :m] = self._Csub(cols, cols)
            S[:m, m:] = Ya @ H
            r[:m] = -gconst[cols] - Ya @ hold
            r[n1: m] += h_prev[cols[n1:]]
            S[m:, :m] = S[:m, m:].T
            S[m:, m:] = H.T @ self.M @ H - prox * (H.T * rigid) @ H
            r[m:] = -H.T @ (ry + self.M @ hold) - (prox - k0) * (H.T @ (rigid * y))
            slip = np.nonzero(status[f] == 2)[0] if nf else ()
            if len(slip):
                fi = f[slip]
                i1, i2, jn = n1 + slip, n1 + nf + slip, np.searchsorted(a, fi)
                w, mu = self.w[fi], self.mu[fi]
                s = np.stack([h[n + fi] - h_prev[n + fi], h[2 * n + fi] - h_prev[2 * n + fi]]) / w
                th = np.stack([q[n + fi], q[2 * n + fi]]) - c * s
                nrm = np.maximum(np.linalg.norm(th, axis=0), 1e-300)
                e = th / nrm
                bb = np.minimum(mu * np.maximum(q[fi], 0.0) / nrm, 1.0)
                R, g = (S[i1].copy(), S[i2].copy()), (r[i1].copy(), r[i2].copy())
                z = np.arange(len(slip))
                for x, (row, ia, ib) in enumerate(((i1, i1, i2), (i2, i2, i1))):
                    v = 1 - x
                    pxx, pxy = bb * (1 - e[x] ** 2), -bb * e[x] * e[v]
                    new = (c * pxx / w)[:, None] * R[x] + (c * pxy / w)[:, None] * R[v]
                    new[z, ia] += 1 - pxx
                    new[z, ib] -= pxy
                    new[z, jn] -= mu * e[x]
                    S[row], r[row] = new, c * (pxx * g[x] + pxy * g[v]) / w
            d = np.ones(m + nh)
            d[:m] = self.cs ** 0.5  # balance flexibility rows against force rows: bars and contact differ by many powers of ten
            try:
                sol = np.linalg.solve(S * d[:, None] * d, r * d) * d if len(r) else r
            except np.linalg.LinAlgError:
                sol = np.linalg.lstsq(S, r, rcond=None)[0]
            if exact and not np.all(np.isfinite(sol)):
                exact, (q, y, h, status), tried = False, kept, it
                continue
            if not np.all(np.isfinite(sol)):
                return p, y, act, h, False
            qn = np.zeros_like(q)
            qn[cols] = sol[:m]
            yn = hold + H @ sol[m:]
            creep = prox * np.abs(rigid * (yn - y)).sum() if k0 < prox else 0.0
            y = yn
            hn = gconst + self._Csub(np.arange(len(q)), cols) @ sol[:m] + self.Y @ y
            dq = np.abs(qn - q).max()
            q, h = qn, hn
            pn, gn = q[:n], h[:n] / self.w
            pref = max(np.abs(pn).max(), 1e-300)
            new = np.where(status > 0, pn > 0, gn < -1e-12 * self.pairs[0].S.scale)
            bad = np.nonzero(new != (status > 0))[0]
            nst = np.where(new, np.where(status > 0, status, 1), 0).astype(np.int8)
            if fr:
                fa = np.nonzero(new & (self.mu > 0))[0]
                s = np.stack([h[n + fa] - h_prev[n + fa], h[2 * n + fa] - h_prev[2 * n + fa]]) / self.w[fa]
                th = np.linalg.norm(np.stack([q[n + fa], q[2 * n + fa]]) - c * s, axis=0)
                nst[fa] = np.where(th <= self.mu[fa] * np.maximum(pn[fa], 0) * (1 + 1e-10), 1, 2)
            same = np.array_equal(nst, status)
            # 1e-8: with solid bolts the pressures jitter at 1e-9 from round-off; KKT_TOL judges the answer either way
            # a node exactly on the border of stick and slip can flip for ever without moving the answer: then the answer decides, provided that nothing opens or closes
            edge = not same and not len(bad) and dq <= 1e-8 * pref
            if (edge or same and (not fr or not np.any(nst == 2) or dq <= 1e-8 * pref)) and creep <= 1e-9 * size:
                return q, y, nst > 0, h, True
            if exact and it > tried + EXACT_TRIES:   # no luck from there: go back and let the proximal term find a later state
                exact, (q, y, h, status), tried = False, kept, it
                continue
            if same and prox > k0 and it > tried + EXACT_TRIES:
                # The state has settled and only the proximal term still creeps towards the answer (7 % per iteration for a long arm). Solve this state without it
                kept, exact, tried = (q, y, h, status), True, it
                continue
            if not same:
                key = nst.tobytes()
                seen[key] = seen.get(key, 0) + 1
                single = single or seen[key] > 2
            if single and len(bad):  # cycling: change only the worst offender
                v = np.where(status[bad] > 0, -pn[bad] / pref, -gn[bad] * c / pref)
                j = bad[int(np.argmax(v))]
                was = status[j]
                nst = status.copy()
                nst[j] = 0 if was else 1
            status = nst
        self.stuck = status == 1
        return q, y, status > 0, h, False


# ---------------------------------------------------------------- spec -> model
def _normalise(spec):
    """split the spec into solid_contact's part (checked by solid_contact) and the bolts; refuse what nothing reads."""
    if not isinstance(spec, dict):
        raise ValueError("the spec must be an object")
    spec = CM.without_private(spec)
    own = {k: spec.pop(k) for k in list(spec) if k in OWN_KEYS}
    if "min_factor_of_safety" in own:
        SC._num(own, "min_factor_of_safety", "spec", lo=1)
    for k, hi in (("min_closed_fraction", 1), ("min_clamp_left", 1), ("max_slip_mm", None), ("min_bearing_ring", 1)):
        SC._num(own, k, "spec", above=0, hi=hi)
    for k in ("min_slip_factor", "min_proof_factor", "min_bolt_yield_factor"):
        SC._num(own, k, "spec", lo=1)
    SC._num(own, "bolt_mesh_mm", "spec", above=0)
    only = CM.flag(own, "tightening_only", where="spec")
    con = SC._normalise(spec)
    if con["contacts"] == "auto":
        raise ValueError("list the contacts by name: a bolted joint needs the friction and the faces of each clamped pair stated")
    for i, c in enumerate(con["contacts"]):
        for k in ("max_pressure_mpa", "must_stay_closed"):
            if k in c:
                raise ValueError(f"contact {c.get('name', i + 1)!r}: {k} is not judged here; the clamped faces are judged round each bolt (min_closed_fraction)")
        for k in ("edge_radius_mm", "edge_indentation", "may_stay_open"):
            if k in c:
                raise ValueError(f"contact {c.get('name', i + 1)!r}: {k} is not read by this check. " + ("Every clamped pair must touch" if k == "may_stay_open" else
                                 f"Pressed edges are always judged by their mean pressure over {EDGE_DENT:g} d, in ductile parts only: say \"ductile\": true on the bodies"))
    for k in ("pressure_error_band", "max_penetration_mm"):
        if k in con:
            raise ValueError(f"{k} is not read by this check: the clamped faces are judged round each bolt, overlap by solid_contact's default limit")
    bl = own.get("bolts")
    if not isinstance(bl, (list, tuple)) or not bl:
        raise ValueError("spec needs bolts: [{name, size, class, head, nut or thread, preload_n or torque_nm}]")
    bolts = [Bolt(d, i, con["bodies"]) for i, d in enumerate(bl)]
    if len({b.name for b in bolts}) < len(bolts):
        raise ValueError("two bolts have the same name")
    for i, b in enumerate(bolts):
        for o in bolts[:i]:
            for p in (b.ph, b.c, b.pn):  # the axes cross or coincide
                v = p - o.c
                z = float(v @ o.a)
                if abs(z) < 0.5 * o.grip + o.Le and np.linalg.norm(v - z * o.a) < 0.5 * (b.dhead + o.dhead):
                    raise ValueError(f"{b.where} and {o.where} sit in the same place: their heads overlap")
    limits = own.get("bearing_limit_mpa") or {}
    CM.known_keys(limits, set(con["bodies"]), "bearing_limit_mpa")
    for k in limits:
        SC._num(limits, k, "bearing_limit_mpa", above=0, hi=3000)
    for bn, b in con["bodies"].items():
        if b.get("ductile") is False:
            raise ValueError(f"body {bn!r}: a brittle part is not covered: this check goes by yielding, and leaves the stress under heads, round threads and at pressed edges to limits that need a ductile metal")
        if isinstance(b.get("geometry"), dict) and "slab" in b["geometry"]:
            raise ValueError(f"body {bn!r}: a slab is one element thick and cannot hold a bolt")
        if b.get("yield_mpa") is None:
            try:
                sy = SF.material_props(b.get("material"), b.get("E_mpa"), b.get("nu"), None)[2]
            except KeyError as e:
                raise ValueError(f"body {bn!r}: unknown material {e}")
            if not sy:
                raise ValueError(f"body {bn!r}: needs a yield strength (yield_mpa or a material that has one)")
        if b.get("loads") and only:
            raise ValueError("tightening_only is true, but the bodies carry loads")
    moved = any(np.any(np.asarray(f.get("value_mm", 0.0), float) != 0) for b in con["bodies"].values() for f in b.get("fixes") or ()) or any("move_mm" in (c.get("rigid") or {}) for c in con["contacts"])
    if not only and not moved and not any(b.get("loads") for b in con["bodies"].values()):
        raise ValueError("no service load on any body: the joint would only be tightened. Give loads, or \"tightening_only\": true if that is meant")
    if not any(b.get("fixes") for b in con["bodies"].values()):
        raise ValueError("nothing is fixed: give at least one body a fix")
    return con, own, bolts, moved, only


def _local_sizes(bolts, con, own):
    """element sizes round every bolt, added to the bodies that a bolt touches; bodies given as a mesh function keep their own."""
    out = {**con, "bodies": {bn: dict(b) for bn, b in con["bodies"].items()}}
    for bn, b in out["bodies"].items():
        if "mesh" in b:
            continue
        extra = []
        for bo in bolts:
            h = float(own.get("bolt_mesh_mm", 0.4 * bo.d))
            z = np.linspace(-0.5, 0.5, max(3, int(math.ceil(bo.grip / (1.5 * bo.d))) + 1)) * bo.grip
            z = np.concatenate([z, -0.5 * bo.grip - np.array([0.5, 1.0]) * bo.Le]) if bo.tapped else z
            for r, n in ((0.55 * bo.d, 8), (0.5 * bo.dw, 12)):
                for t in np.arange(n) * 2 * math.pi / n:
                    for v in z:
                        extra.append({"near": (bo.c + v * bo.a + r * (math.cos(t) * bo.Q[1] + math.sin(t) * bo.Q[2])).tolist(), "maxh_mm": h})
        b["refine_at"] = [*(b.get("refine_at") or ()), *extra]
    return out


def _mesher(bn, d, base, hot, faces):
    """a mesh function for solid_contact in place of a body's geometry. The same rules (file checks, welded solids, second mesh finer at hot spots and at least MIN_DOF_RATIO
    times as large), but fewer elements round curved faces: a hole for every bolt at solid_contact's setting made 75000 unknowns of a 60 mm block. Curved P2
    elements keep the hole round."""
    geo = d["geometry"]
    if isinstance(geo, str):
        geo = geo if os.path.isabs(geo) else os.path.join(base or ".", geo)
        if not os.path.exists(geo):
            raise ValueError(f"body {bn!r}: no such file {geo}")
        solids = CM.count_solids(geo)
    else:
        shape = getattr(geo, "shape", geo)
        solids = 1 if isinstance(geo, dict) else len(shape.solids() if callable(getattr(shape, "solids", None)) else getattr(shape, "solids", [0]))
    CM.require_bonded(solids, d.get("bonded", False), f"body {bn!r}")
    loc = list(d.get("refine_at") or ())
    points, sizes, b1 = hot[bn] if hot else ((), (), None)
    E, nu, sy, _ = SF.material_props(d.get("material"), d.get("E_mpa"), d.get("nu"), d.get("yield_mpa"), d.get("values_from"))

    def mesh(scale):
        for k in range(7):
            c = scale * 0.85 ** k
            for relief in (CURVE_RELIEF, 1.0):   # thin curved walls and shallow steps need the finer rule to mesh at all
                try:
                    m = SC.mesh_body(geo, float(d["maxh_mm"]) * c, [{**r, "maxh_mm": r["maxh_mm"] * c} for r in loc], float(d.get("grading", 0.3)), c * relief, [(q, 1.2 * h * c) for q, h in zip(points, sizes)])
                    break
                except Exception:  # noqa: BLE001 - Netgen's own exception type; the last try speaks for itself
                    if relief == 1.0:
                        raise
            if b1 is None:
                break
            b = SC.Body(bn, m, E, nu, sy)
            if b.basis.N >= SC.MIN_DOF_RATIO * b1.basis.N and all(len(b.facets(q)) >= 1.2 * len(b1.facets(q)) for q in faces):
                break
        return m
    return mesh, solids


def _crossings(b, pairs, skip, probes):
    """the clamped pairs the bolt goes through: [(pair, +1 if its slave is on the head side, points inside the pressure cone, area there)]. The area is that of the metal facing
    metal in the cone, probed in the parts, so a contact declared on only a scrap of the joint counts as open everywhere else."""
    out = []
    for p in pairs:
        if p.M is None or p.name in skip:
            continue
        rel = p.qx - b.c
        z = rel @ b.a
        r = np.linalg.norm(rel - z[:, None] * b.a, axis=1)
        reach = 0.5 * b.grip - z if b.tapped else np.minimum(0.5 * b.grip - z, 0.5 * b.grip + z)
        cone = (np.abs(z) < 0.5 * b.grip - 1e-6 * b.grip if not b.tapped else (z < 0.5 * b.grip * (1 - 1e-6)) & (z > -0.5 * b.grip - 0.5 * b.d)) & (np.abs(p.qn @ b.a) > 0.5) \
            & (r <= 0.5 * b.dw + CONE * np.maximum(reach, 0))
        if cone.any() and p.qw[cone].sum() > 0:
            side = 1 if p.qw[cone] @ (p.qn[cone] @ b.a) < 0 else -1  # a slave whose outward normal looks at the nut lies on the head side
            z0, gap = np.average(z[cone], weights=p.qw[cone]), np.average(p.qg[cone], weights=p.qw[cone])
            R = 0.5 * b.dw + CONE * max(float(reach[cone].mean()), 0.0)
            g = (np.arange(40) + 0.5) / 20 - 1
            u, v = (q.ravel() * R for q in np.meshgrid(g, g))
            x = (b.c + z0 * b.a + u[:, None] * b.Q[1] + v[:, None] * b.Q[2])[np.hypot(u, v) <= R]
            d = 0.02 * b.d
            both = probes[p.S.name].inside(x + side * d * b.a) & probes[p.M.name].inside(x - side * (d + max(gap, 0.0)) * b.a)
            out.append((p, side, cone, max(float(p.qw[cone].sum()), float(both.sum()) * (R / 20) ** 2)))
    return out


def build(con, own, bolts, base, scale=1.0, hot=None, most=math.inf):
    """mesh the parts and the solid bolts, probe the metal at every bolt, tie the beam bolts."""
    con = _local_sizes(bolts, con, own)
    con["contacts"] = list(con["contacts"])
    skip = set()
    for b in bolts:
        if b.solid:
            b.body = f"bolt {b.name}"
            if b.body in con["bodies"]:
                raise ValueError(f"{b.where}: a body is already called {b.body!r}")
            con["bodies"][b.body], cs = solid_bolt_spec(b, float(own.get("bolt_mesh_mm", 0.4 * b.d)), b.body)
            con["contacts"] += cs
            skip |= {c["name"] for c in cs}
    notes = []
    for bn, d in con["bodies"].items():
        if "mesh" not in d:
            if "maxh_mm" not in d or "geometry" not in d:
                raise ValueError(f"body {bn!r} needs geometry and maxh_mm")
            d["mesh"], solids = _mesher(bn, d, base, hot, [c[f"select_{x}"] for c in con["contacts"] for x in "ab" if c.get(x) == bn and f"select_{x}" in c])
            if solids > 1:
                notes.append(f"{bn}: the spec states that its {solids} solids are one part, welded where they touch")
    bodies, pairs, src = SC._build(con, base, scale, most=most)
    src += notes
    own_bodies = {b.body for b in bolts if b.solid}
    probes = {bn: Probe(b) for bn, b in bodies.items() if bn not in own_bodies}
    for bn, q in probes.items():
        bodies[bn].probe = q
    owner = {}
    for b in bolts:
        probe_bolt(b, probes, float(own.get("min_bearing_ring", DEFAULTS["min_bearing_ring"])))
        kinds = ("head", "thread" if b.tapped else "nut")
        b.ties = [Tie(b, bodies[bn], k) for bn, k in zip(b.bodies, kinds)]
        b.cross = _crossings(b, pairs, skip, probes)
        if not b.cross:
            raise ValueError(f"{b.where} clamps nothing: no contact is declared across its axis between the head and the {'thread' if b.tapped else 'nut'}")
        b.fz0 = 1e-3 * (EMBED_UM[0] + EMBED_UM[1] * (1 if b.tapped else 2) + EMBED_UM[2] * len(b.cross))
        if "embedding_um" not in b.spec:
            b.fz = b.fz0
    for p in pairs:  # share the points of each clamped pair among its bolts
        mine = [b for b in bolts if any(c[0] is p for c in b.cross)]
        if mine:
            d = np.stack([np.linalg.norm(np.cross(p.qx - b.c, b.a), axis=1) for b in mine])
            owner[p.name] = ([b.name for b in mine], d.argmin(axis=0))
    return bodies, pairs, src, owner


def _net(p, st, bolts):
    """force and moment (about the middle of the pressed area) that a clamped pair and the bolts through it put on the slave's side, and that middle, the mean normal, the arms."""
    s = st["pairs"][p.name]
    N = float(np.sum(p.qw * s["p"]))
    w = p.qw * s["p"] / N if N > 0 else p.qw / p.qw.sum()
    n = -(w @ p.qn)
    n /= np.linalg.norm(n)
    x0 = w @ p.qx
    f, m = s["force"].sum(axis=0), np.cross(p.qx - x0, s["force"]).sum(axis=0)
    for b in bolts:
        for q, side, *_ in b.cross:
            if q is p:
                g = -side * (b.Q.T @ st["bolts"][b.name][:3])   # bolt on the slave: the head presses it, the nut pulls it
                f = f + g
                m = m - side * (b.Q.T @ st["bolts"][b.name][3:]) + np.cross(b.c - x0, g)
    r = p.qx - x0
    return f, m, x0, n, N, float(w @ np.linalg.norm(r - (r @ n)[:, None] * n, axis=1))


def _interface(p, st, bolts):
    """friction demand of a clamped pair by statics: what the parts pass across it sideways, bolts included, against mu N; force and twist added as a straight line."""
    f, m, _, n, N, arm = _net(p, st, bolts)
    if N <= 0:
        return 0.0, 0.0, 0.0, math.inf
    Q, T = float(np.linalg.norm(f - (f @ n) * n)), float(abs(m @ n))
    use = (Q / (p.mu * N) + T / (p.mu * N * arm)) if p.mu > 0 else (0.0 if Q < 1e-6 * N and T < 1e-6 * N * arm else math.inf)
    return Q, T, N, use


def _bolt_zone(b, k, X):
    """points X of the part at end k of bolt b (0 head, 1 nut or thread) whose stress is the bolt's own: under the head or nut, or round the engaged thread."""
    p, s = (b.ph, -1) if k == 0 else (b.pn, 1)
    z = (X - p) @ b.a * s   # depth into the part under the head, or above the nut
    r = np.linalg.norm((X - p) - ((X - p) @ b.a)[:, None] * b.a, axis=1)
    if k == 1 and b.tapped:
        return (z < 0.1 * b.d) & (z > -b.Le - 0.1 * b.d) & (r < THREAD_ZONE * b.d)
    return (z > -1e-6) & (z <= min(0.5 * b.dw, 0.25 * b.grip)) & (r <= 0.5 * b.dw + 0.25 * b.d)


def _outer(body, ends):
    """corner nodes on the outside of a tapped part beside its thread: surface outside the widest the drawn hole can be, not square to the bolt (the mouth's face carries the clamping pressure)."""
    fac = body.bfacets
    P, n, _ = body.facet_geometry(fac)
    pick = np.zeros(len(fac), dtype=bool)
    for b, k in ends:
        if k == 1 and b.tapped:
            v = P - b.pn
            z = v @ b.a
            r = np.linalg.norm(v - z[..., None] * b.a, axis=2)
            pick |= (r.min(axis=1) > 0.6 * b.d) & (r.min(axis=1) < THREAD_ZONE * b.d) & (np.abs(n @ b.a) < 0.7)
    return np.unique(body.mesh.facets[:, fac[pick]])


class Sections:
    """section stress of a part on plane cuts through its bolt zones, where a stress peak is left to the bolt's own limits. The force and moment that pass a cut are summed from the element
    nodal forces along it, so they hold whatever the mesh makes of the peaks; the section is the metal the cut meets (the hole open), one piece at a time."""

    EIGHT = np.array([[0, 4, 6, 7], [4, 1, 5, 8], [6, 5, 2, 9], [7, 8, 9, 3], [4, 5, 6, 8], [4, 6, 7, 8], [6, 5, 9, 8], [6, 7, 8, 9]])  # a 10-node tetrahedron as 8 flat ones (nodes as in _tet10)

    def __init__(self, body, bolts):
        B, self.body = body.basis, body
        self.nodes = B.element_dofs[::3] // 3                       # (10, elements)
        self.X = B.doflocs[:, ::3].T
        self.dphi = np.stack([B.basis[3 * k][0].grad[0] for k in range(10)])   # (10, 3, elements, points)
        self.cen = self.X[self.nodes].mean(axis=0)
        self.sub = self.nodes[self.EIGHT.T].reshape(4, -1)          # (4, 8 x elements)
        self.parent = np.tile(np.arange(self.nodes.shape[1]), (8, 1)).ravel()
        self.ends = [(b, k) for b in bolts for k in (0, 1) if b.bodies[k] == body.name]
        self.cuts = [c for b, k in self.ends for c in self._planes(b, k)]

    def _zone(self, x):
        out = np.zeros(len(x), dtype=bool)
        for b, k in self.ends:
            out |= _bolt_zone(b, k, x)
        return out

    def _planes(self, b, k):
        """[(bolt, normal, point, does it cut the thread squarely)]"""
        z0, z1 = (b.grip / 2 - min(0.5 * b.dw, 0.25 * b.grip), b.grip / 2) if k == 0 else (-b.grip / 2 - b.Le, -b.grip / 2) if b.tapped else (-b.grip / 2, -b.grip / 2 + min(0.5 * b.dw, 0.25 * b.grip))
        n = max(int(math.ceil((z1 - z0) / (SECTION_STEP * b.d))), 2)
        zs = z0 + (z1 - z0) * np.clip(np.linspace(0, 1, n + 1), 0.02, 0.98)
        t = np.radians(np.arange(0, 180, 15))
        side = np.cos(t)[:, None] * b.Q[1] + np.sin(t)[:, None] * b.Q[2]
        out = [(b, b.a, b.c + z * b.a, k == 1 and b.tapped) for z in zs]
        out += [(b, v, b.c + 0.5 * (z0 + z1) * b.a + o * b.d * v, False) for v in side for o in (-0.5, 0.0, 0.5)]
        return out + [(b, (b.a + s * v) / math.sqrt(2), b.c + z * b.a, False) for v in side[::2] for s in (1, -1) for z in zs[:: 2]]

    def forces(self, u):
        """(10, elements, 3): nodal forces of every element."""
        G, b = self.body.basis.interpolate(u).grad, self.body
        e = 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))
        s = 2 * b.mu * e
        for i in range(3):
            s[i, i] += b.lam * (e[0, 0] + e[1, 1] + e[2, 2])
        return np.einsum("ijeq,kjeq,eq->kei", s, self.dphi, b.basis.dx, optimize=True)

    def worst(self, us):
        """{"all" and "swallowed": the largest section stress, and the one of sections that lie in the bolt zones altogether, or None}: over the displacement fields us."""
        F, out = [self.forces(u) for u in us], {"all": None, "swallowed": None}
        for cut in self.cuts:
            for d in self._cut(F, *cut):
                for key in ("all", "swallowed") if d["outside"] < SWALLOWED else ("all",):
                    if out[key] is None or d["mpa"] > out[key]["mpa"]:
                        out[key] = d
        return out

    def _cut(self, F, bolt, n, x0, square):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        h = (self.X - x0) @ n
        h = np.where(np.abs(h) < 1e-9 * self.body.scale, 1e-9 * self.body.scale, h)
        H = h[self.sub]
        k = np.nonzero((H.min(axis=0) < 0) & (H.max(axis=0) > 0))[0]
        if not len(k):
            return
        t, H = self.sub[:, k], H[:, k]
        e1 = np.cross(n, np.eye(3)[np.argmin(np.abs(n))])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(n, e1)
        pairs = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
        P, on, key = np.zeros((6, len(k), 2)), np.zeros((6, len(k)), dtype=bool), np.zeros((6, len(k)), dtype=np.int64)
        for i, (a, c) in enumerate(pairs):
            on[i] = H[a] * H[c] < 0
            w = np.where(on[i], H[a] / np.where(on[i], H[a] - H[c], 1.0), 0.0)
            x = self.X[t[a]] * (1 - w)[:, None] + self.X[t[c]] * w[:, None] - x0
            P[i] = np.stack([x @ e1, x @ e2], -1)
            key[i] = np.minimum(t[a], t[c]) * len(self.X) + np.maximum(t[a], t[c])
        # pieces of metal: small tetrahedra that share a cut edge
        i, j = np.nonzero(on)
        ids = np.unique(key[i, j], return_inverse=True)[1].ravel()
        lab = connected_components(coo_matrix((np.ones(len(ids)), (j, len(k) + ids)), shape=(len(k) + ids.max() + 1,) * 2), directed=False)[1][: len(k)]
        # each cut is a triangle or a quadrilateral: fan round its middle, corners in order of angle
        m = on.sum(axis=0)
        mid = (P * on[..., None]).sum(axis=0) / m[:, None]
        ang = np.where(on, np.arctan2(P[..., 1] - mid[:, 1], P[..., 0] - mid[:, 0]), np.inf)
        o = np.argsort(ang, axis=0)
        C = np.take_along_axis(P, o[..., None], axis=0)
        plus = self.cen @ n > x0 @ n
        both = np.zeros((2, len(self.X)), dtype=bool)
        for g in (0, 1):
            both[g, self.nodes[:, plus == bool(g)].ravel()] = True
        edge = both[0] & both[1]
        for q in np.unique(lab):
            mine = lab == q
            tri = [np.stack([mid[v], C[c, v], C[np.where(c + 1 < m[v], c + 1, 0), v]], 1) for c in range(4) for v in [np.nonzero(mine & (c < m))[0]]]
            tri = np.concatenate(tri)
            A = 0.5 * np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - (tri[:, 1, 1] - tri[:, 0, 1]) * (tri[:, 2, 0] - tri[:, 0, 0]))
            W, par = float(A.sum()), np.unique(self.parent[k[mine]])
            if W < SECTION_AREA * bolt.d ** 2 or len(par) < SECTION_MIN:
                continue
            g = tri.mean(axis=1)
            inz = self._zone(x0 + g[:, :1] * e1 + g[:, 1:] * e2)
            if not inz.any():
                continue
            c = A @ g / W
            second = lambda T, A, c: np.einsum("t,tia,tib->ab", A / 12, T - c, T - c) + np.einsum("t,ta,tb->ab", 9 * A / 12, T.mean(axis=1) - c, T.mean(axis=1) - c)  # noqa: E731
            J = second(tri, A, c)
            if square:   # the thread's grooves reach out to d: take the ring between the drawn hole and d out of the section
                r = np.linalg.norm(g - (bolt.c - x0) @ np.stack([e1, e2], 1), axis=1)
                h0, full = bolt.ties[1].hole_d, math.pi / 4 * (bolt.d ** 2 - bolt.ties[1].hole_d ** 2)
                if A[r < 0.5 * bolt.d].sum() > 0.5 * full:   # not where the cut passes below the hole
                    o2 = (bolt.c - x0) @ np.stack([e1, e2], 1)
                    c1 = (W * c - full * o2) / (W - full)
                    J = J + W * np.outer(c - c1, c - c1) - math.pi / 64 * (bolt.d ** 4 - h0 ** 4) * np.eye(2) - full * np.outer(o2 - c1, o2 - c1)
                    W, c = W - full, c1
            near = np.zeros(len(self.X), dtype=bool)
            near[self.nodes[:, par].ravel()] = True
            nd = near & edge
            if nd.sum() < SECTION_MIN:
                continue    # the cut runs along the end of the part: nothing of it lies beyond
            out = None
            x = self.X - (x0 + c[0] * e1 + c[1] * e2)
            V, rr = tri.reshape(-1, 2) - c, np.linalg.norm(tri.reshape(-1, 2) - c, axis=1)
            el = np.nonzero(plus & nd[self.nodes].any(axis=0))[0]
            i, use = self.nodes[:, el], nd[self.nodes[:, el]]
            for f in F:
                ff = f[:, el][use]
                N, M = ff.sum(axis=0), np.cross(x[i[use]], ff).sum(axis=0)
                mv, mu = M @ e2, M @ e1     # moment about e1 bends along e2
                grad = np.linalg.solve(J, np.array([-mv, mu]))
                sig = N @ n / W + V @ grad
                tau = np.linalg.norm(N - (N @ n) * n) / W + abs(M @ n) * rr / np.trace(J)
                vm = np.sqrt(sig ** 2 + 3 * tau ** 2)
                j = int(np.argmax(vm))
                if out is None or vm[j] > out["mpa"]:
                    w = x0 + (V[j] + c)[0] * e1 + (V[j] + c)[1] * e2
                    out = {"mpa": float(vm[j]), "area_mm2": W, "force_n": float(np.linalg.norm(N)), "moment_nmm": float(np.linalg.norm(M)), "outside": float(1 - A[inz].sum() / A.sum()),
                           "normal": n.tolist(), "at": w.tolist(), "bolt": bolt.name}
            yield out


def measure(bm, bolts, own, owner, lo, hi, limits):
    """the numbers judged, from the two preload cases: each a pair of snapshots (tightened, in service)."""
    out = {"bolts": {}, "pairs": {}, "bodies": {}, "edges": {}, "loose_pairs": {}}
    for b in bolts:
        d = {"F_min_n": b.Fmin, "F_max_n": b.Fmax, "embedding_mm": b.fz, "crossed": [c[0].name for c in b.cross]}
        q1, q2 = hi[0]["bolts"][b.name], hi[1]["bolts"][b.name]
        d.update(bolt_strength(b, q2))
        k = bm.stiff[b.name]
        d.update(k_bolt_n_per_mm=k[0], k_members_n_per_mm=k[1])
        d["bolt_force_tight_n"], d["bolt_force_service_n"], d["bolt_shear_n"] = float(q1[0]), float(q2[0]), float(np.hypot(*q2[1:3]))
        d["bolt_force_service_at_min_n"] = float(lo[1]["bolts"][b.name][0])
        for tag, (a, c) in (("max", hi), ("min", lo)):
            rel, tot = [], []
            for p, *_ in b.cross:
                names, near = owner[p.name]
                mine = near == names.index(b.name)
                k0, k1 = (float(np.sum((p.qw * s["pairs"][p.name]["p"])[mine])) for s in (a, c))
                rel.append(k0 - k1)
                tot.append(k1)
            d[f"clamp_left_n_{tag}"] = min(tot)
            if tag == "max":   # load factor: the bolt's share of what its surroundings pass on. Not asked of the min case, where embedding also lets the bolt go
                more = float(q2[0] - q1[0])
                ext = more + rel[int(np.argmin(tot))]
                d["axial_load_n"], d["load_factor"] = ext, more / ext if abs(ext) > 0.05 * b.Fmin else None
        fr, sl, tight = [], [], []
        for p, _, cone, zone in b.cross:
            A, B = lo[0]["pairs"][p.name], lo[1]["pairs"][p.name]
            lim = 0.01 * float((p.qw * A["p"])[cone].sum()) / zone   # slip is asked for where the pressure is at least 1 % of the mean when tightened
            tight.append(float(p.qw[cone & (A["gap"] < OPEN_GAP)].sum()) / zone)
            on = cone & (B["p"] > lim)
            fr.append(float(p.qw[cone & (B["gap"] < OPEN_GAP)].sum()) / zone)
            sl.append(float(np.linalg.norm(B["slip"] - A["slip"], axis=1)[on & (p.qw > 0)].max(initial=0.0)))
        d["closed_fraction_tight"], d["closed_fraction"], d["slip_mm"] = min(tight), min(fr), max(sl)
        d["clamp_left"] = d["clamp_left_n_min"] / b.Fmin
        press = []
        for nm, tie, z in (("head", b.ties[0], b.grip / 2), ("nut", b.ties[1], -b.grip / 2)):
            if nm == "nut" and b.tapped:
                continue
            q = b.carry(z) @ q2
            I = math.pi / 64 * (b.dw ** 4 - tie.hole_d ** 4)  # noqa: E741
            side = float(np.hypot(*q[4:])) * 0.5 * b.dw / I
            mean = float(q[0]) / tie.area
            press.append((mean + side, mean, mean - side, nm, tie.body, tie.area))
        w = max(press, key=lambda v: v[0] / limits[v[4]])
        d.update(bearing_mpa=w[0], bearing_mean_mpa=w[1], bearing_lightest_mpa=min(v[2] for v in press), bearing_at=w[3], bearing_body=w[4], bearing_area_mm2=w[5])
        if b.tapped:
            part = bm.bodies[b.bodies[1]]
            d["strip_n"], d["strip_area_mm2"], d["strip_c1"], d["strip_c3"] = strip_force(b, 0.577 * part.sy, 0.577 * b.sy, b.wall)
        out["bolts"][b.name] = d
    for p in bm.pairs:
        if p.name in owner:
            Q, T, N, use = _interface(p, lo[1], bolts)
            out["pairs"][p.name] = {"shear_n": Q, "twist_nmm": T, "normal_n": N, "friction_use": use, "friction": p.mu}
    judged = (*hi, lo[1])   # a joint that opens at the smallest preload can bend its parts more than the largest one does
    dent, own_pairs = EDGE_DENT * min(b.d for b in bolts), {f"{b.body}/{k}" for b in bolts if b.solid for k in ("head", "nut")}
    for p in bm.pairs:   # edges that press into a face which goes on: pressure K / sqrt(s) at the distance s, K from a strip that the mesh does resolve
        if p.name in own_pairs:
            continue     # a solid bolt's own head and nut: bearing limit
        for q in judged:
            qp = q["pairs"][p.name]["p"]
            for v in _pressed_edges(p, qp, min(b.d for b in bolts), dent):
                if v["body"] not in out["edges"].setdefault(p.name, {}) or v["mean_pressure_mpa"] > out["edges"][p.name][v["body"]]["mean_pressure_mpa"]:
                    out["edges"][p.name][v["body"]] = v
            if p.name not in owner and (p.qw * qp > 0).any():
                v = float((p.qw * qp).sum() / p.qw[p.qw * qp > 0].sum())
                out["loose_pairs"][p.name] = max(v, out["loose_pairs"].get(p.name, 0.0))
        if p.name not in owner:
            out["loose_pairs"].setdefault(p.name, 0.0)
    out["edges"] = {f"{k}/{bn}": v for k, q in out["edges"].items() for bn, v in q.items()}
    bm.seen = {}
    for bn, body in bm.bodies.items():
        X = body.mesh.p[:, : body.mesh.nvertices].T if hasattr(body.mesh, "nvertices") else body.mesh.p.T
        zone = np.zeros(len(hi[1]["bodies"][bn]["vm"]), dtype=bool)
        X = X[: len(zone)]
        ends = [(b, k) for b in bolts for k in (0, 1) if b.bodies[k] == bn]
        for b, k in ends:
            zone |= _bolt_zone(b, k, X)
        if any(k == 1 and b.tapped for b, k in ends):   # the outside of a thin standoff is not the thread's own metal
            zone[_outer(body, ends)] = False
        vm, vc = (np.max([q["bodies"][bn][k] for q in judged], axis=0) for k in ("vm", "vc"))
        rough, beside, size = _rough(bm, body, zone, vm, vc, judged)
        bm.seen[bn] = (zone, vm, vc)
        cut = Sections(body, bolts).worst([q["bodies"][bn]["u"] for q in judged]) if ends else {"all": None, "swallowed": None}
        if zone.all():   # no metal outside the bolt zones: the section stress is all there is
            if cut["all"] is None:
                raise ValueError(f"body {bn!r} lies entirely in the metal round its bolts and no cut through it could be judged: give it a smaller maxh_mm")
            peak, where = cut["all"]["mpa"], cut["all"]["at"]
        else:
            k = int(np.argmax(np.where(zone, -1, vm)))
            peak, where = float(vm[k]), X[k].tolist()
        out["bodies"][bn] = {"element_at_peak_mm": size, "stress_roughness": rough, "peak_beside_contact": beside, "von_mises_mpa": peak, "von_mises_at": where, "only_by_section": bool(zone.all()),
                             "section": cut["all"], "section_in_bolt_zone": cut["swallowed"], "von_mises_bolt_zone_mpa": float(vm[zone].max()) if zone.any() else 0.0,
                             "max_von_mises_anywhere_mpa": float(vm.max()), "yield_mpa": body.sy, "dofs": int(body.basis.N),
                             "service_displacement_mm": float(np.linalg.norm((hi[1]["bodies"][bn]["u"] - hi[0]["bodies"][bn]["u"]).reshape(-1, 3), axis=1).max()),
                             **{q: max(float(s["bodies"][bn][q]) for s in (*lo, *hi)) for q in ("max_displacement_mm", "max_strain", "max_rotation_rad")}}
    return out


def _pressed_edges(p, qp, d, dent):
    """the sharp edges of contact pair p that, under the pressures qp at its points, press into a face which goes on beyond them, with their mean pressure over `dent`: pressure is K / sqrt(s) at the distance s from such an edge, K from a
    strip one bolt diameter wide, or half the contact's width if that is less (more would count the far edge too): the same strip on every mesh. Three facets, as solid_contact takes, reached into the
    bolt's pressure cone on a coarse mesh and not on a finer one, so the two meshes measured different things. Found by asking for the other part's metal just beyond the edge: solid_contact's contact_edges takes the
    far side of a small ring for a flush end on a coarse mesh."""
    load, sides = p.qw * qp, [b for b in (p.S, p.M) if b is not None]
    sy, soft = min((b.sy, b.name) for b in sides)
    if p.M is None and "plane" in p.rigid and p.mu == 0:
        return   # a square edge on a smooth rigid plane has no peak
    for b, other in zip(sides, sides[::-1] if p.M is not None else [None]):
        for e in SC._convex_edges(b, np.unique(p.qf[b.name])):
            at, along, inward, n = (np.asarray(e[k], float) for k in ("at", "along", "inward", "normal"))
            v = p.qx - at
            s = v @ inward
            on = (np.abs(v @ along) <= max(0.5 * e["length"], e["facet"])) & (np.abs(v @ n) < p.search + e["facet"]) & (s >= -2 * e["radius"] - 1e-9)
            x = np.sort(s[on & (load > 0)])
            if not len(x) or x[0] > 0.5 * e["facet"] or other is not None and not other.probe.inside(at - EDGE_MATCH * d * inward + np.outer((-1, 1), 0.02 * d * n)).any():
                continue
            gap = np.nonzero(np.diff(x) > 1.5 * e["facet"])[0]   # the contact's width ends at the first opening
            t = np.arange(1, 1 + math.ceil(2 * d / (0.05 * d))) * 0.05 * d   # or where the metal of either part ends, which coarse facets may step over
            ray = at + t[:, None] * inward
            metal = np.all([q.probe.inside(ray + 0.02 * d * n) | q.probe.inside(ray - 0.02 * d * n) for q in sides], axis=0)
            far = float(t[int(np.argmin(metal))]) if not metal.all() else math.inf
            w = min(0.5 * float(x[gap[0]] if len(gap) else x[-1]), 0.5 * far, d)
            on &= s <= w
            if w <= 0 or not p.qw[on].sum() > 0:
                continue
            K = 0.5 * float(load[on].sum() / p.qw[on].sum()) * math.sqrt(w)
            yield {"pair": p.name, "body": b.name, "at": at.tolist(), "bodies": [q.name for q in sides], "left_out_mm": dent, "mean_pressure_mpa": 2 * K / math.sqrt(dent), "yield_mpa": sy, "softer": soft,
                   "reach_mm": SC._dent_zone(K, sy), "strip_mm": w}


def _rough(bm, b, zone, vm, vc, hi):
    """solid_contact's `rough`, for the metal outside the bolt zones and for the larger of the two states: (how far the largest stress in a single element lies above the averaged
    peak, is that peak beside the edge of a loaded contact, the element size there). A bolt hole that runs through both parts is beside a contact as well, but no
    edge presses there: the pressure is smooth, and the stress in its wall was settled within 5 % on every mesh tried."""
    t = b.mesh.t
    vm, vc = np.where(zone, 0.0, vm), np.where(zone[t].T, 0.0, vc)
    peak = float(vm.max())
    if not peak > 0:
        return 0.0, False, 0.0
    vol, near, size = b.basis.dx.sum(axis=1), False, 0.0
    e, c = np.unravel_index(int(vc.argmax()), vc.shape)
    for v in (int(vm.argmax()), int(t[c, e])):
        h = (6 * math.sqrt(2) * vol[(t == v).any(axis=0)].max()) ** (1 / 3)
        size = max(size, h)
        for p in bm.pairs:
            for s in hi:
                on = s["pairs"][p.name]["p"] > 0
                if b in (p.S, p.M) and on.any() and np.linalg.norm(p.qx[on] - b.mesh.p[:, v], axis=1).min() <= SC.NEAR_CONTACT * h:
                    near |= _drop(p, s["pairs"][p.name]["nodal"], b.mesh.p[:, v], SC.NEAR_CONTACT * h) > EDGE_DROP
    return float(vc.max() / peak - 1), near, size


def _drop(p, nodal, x, reach):
    """how far the contact pressure falls from its largest value within `reach` of x to the nodes beside that one (solid_contact's measure of an edge, taken locally)."""
    k = np.nonzero(np.linalg.norm(p.S.mesh.p[:, p.nodes].T - x, axis=1) <= reach)[0]
    if not len(k) or not nodal[k].max() > 0:
        return 0.0
    i = k[int(np.argmax(nodal[k]))]
    fac, field = p.S.mesh.facets[:, p.sel[p.S.name]], np.zeros(p.S.mesh.p.shape[1])
    field[p.nodes] = nodal
    beside = np.setdiff1d(fac[:, (fac == p.nodes[i]).any(axis=0)], [p.nodes[i]])
    return float(1 - field[beside].mean() / nodal[i])


def _peaks(bm, bn):
    """(centroids, sizes) of the elements that carry the peak stress of a body outside the bolt zones, as solid_contact's `peaks`."""
    b, (zone, vm, vc) = bm.bodies[bn], bm.seen[bn]
    t = b.mesh.t
    vm, vc = np.where(zone, 0.0, vm), np.where(zone[t].T, 0.0, vc)
    pick = (vm[t].max(axis=0) >= SC.LOCAL_SHARE * vm.max()) | (vc.max(axis=1) >= SC.LOCAL_SHARE * vc.max())
    vol = b.basis.dx.sum(axis=1)
    k = np.nonzero(pick)[0] if 0 < vol[pick].sum() < 0.5 * vol.sum() else np.zeros(0, dtype=int)
    return b.mesh.p[:, t[:, k]].mean(axis=1).T, (6 * math.sqrt(2) * vol[k]) ** (1 / 3)


def _share_through(bm, st, owner):
    """net force or moment that crosses a clamped pair, bolts included, over the largest net load or load moment on any part (moments over the part's size)."""
    L = max(b.scale for b in bm.bodies.values())
    load = 0.0
    for bn, b in bm.bodies.items():
        f = bm.f0[bn].reshape(-1, 3)
        load = max(load, float(np.linalg.norm(f.sum(axis=0))), float(np.linalg.norm(np.cross(b.basis.doflocs[:, ::3].T - b.center, f).sum(axis=0))) / L, 0.01 * float(np.abs(f).sum()))
    best = 0.0
    for p in bm.pairs:
        if p.name in owner:
            f, m = _net(p, st, bm.bolts)[:2]
            best = max(best, float(np.linalg.norm(f)), float(np.linalg.norm(m)) / L)
    return best / load if load > 0 else math.nan


def solve(con, own, bolts, base, scale=1.0, hot=None, most=math.inf):
    """one mesh: (BoltedModel, numbers)."""
    bodies, pairs, src, owner = build(con, own, bolts, base, scale, hot, most)
    bm = BoltedModel(bodies, pairs, bolts)
    bm.check_held()
    bm.states = []
    steps = int(con.get("load_steps") or 4)
    limits = {bn: float((own.get("bearing_limit_mpa") or {}).get(bn, _bearing_limit(b.E, b.sy))) for bn, b in bodies.items()}
    lo = bm.run([b.Fmin for b in bolts], [b.fz for b in bolts], steps)
    conv = bm.converged
    hi = bm.run([b.Fmax for b in bolts], [0.0] * len(bolts), steps) if conv else lo
    conv = conv and bm.converged
    bm.states = [*lo, *hi]
    res = measure(bm, bolts, own, owner, lo, hi, limits)
    res.update(converged=bool(conv), why=bm.why, artificial_hold_rel=max(s["kkt"]["artificial_hold_rel"] for s in (*lo, *hi)), kkt_max=max(s["kkt"]["max"] for s in (*lo, *hi)), size_scale=scale, bearing_limit_mpa=limits, material_source=src, through=_share_through(bm, hi[1], owner), load_n=max((float(np.linalg.norm(f.reshape(-1, 3).sum(axis=0))) for f in bm.f0.values()), default=0.0),
               iterations=max(lo[-1]["iterations"], hi[-1]["iterations"]),
               contacts=[{k: v for k, v in hi[1]["pairs"][p.name].items() if k not in ("force", "p", "slip", "gap", "nodal")} for p in pairs],
               worst_overlap=max(((s["pairs"][p.name]["max_penetration_mm"] / s["pairs"][p.name]["overlap_limit"], s["pairs"][p.name]["max_penetration_mm"], s["pairs"][p.name]["overlap_limit"], p.name)
                                  for s in (*lo, *hi) for p in pairs)),
               worst_slide=max(((v[0] / v[1] if v[1] != math.inf else 0.0, v[0], v[1], p.name) for s in (*lo, *hi) for p in pairs for v in [s["pairs"][p.name]["slide"]])),
               wide=max(((s["pairs"][p.name]["gap_change_mm"] / p.search, s["pairs"][p.name]["gap_change_mm"], p.search, p.name) for s in (*lo, *hi) for p in pairs)))
    return bm, res


# ---------------------------------------------------------------- the check
def bolted_fe_check(spec, base="."):
    """run one bolted-joint spec on two meshes, at the smallest and the largest preload, and judge it. Returns {"name", "pass", "rows", "result"}."""
    return _judge(spec, base)[0]


def _judge(spec, base):
    from phlasma.core.jobs import BadJob
    try:
        con, own, bolts, moved, only = _normalise(spec)
        for bn, b in con["bodies"].items():
            if "mesh" in b and not callable(b["mesh"]):
                raise ValueError(f"body {bn!r}: a fixed mesh cannot be refined, so it cannot be checked; give geometry or a function of the size scale")
        fac = float(con.get("refine_factor", SC.REFINE_FACTOR))
        early = _strips_anyway(con, own, bolts)
        if early:
            return early, None
        for k in range(HOLE_TRIES + 1):
            try:
                bm, r1 = solve(con, own, bolts, base, 1.0)
                break
            except CoarseHole:   # probe_bolt has already found metal round the whole thread, so it is the mesh: make it finer there
                if k == HOLE_TRIES:
                    raise
                own = {**own, "bolt_mesh_mm": 0.6 * float(own.get("bolt_mesh_mm", 0.4 * min(b.d for b in bolts if b.tapped)))}
        for b in bm.solids:  # nothing below may see the cut's jump as strain
            bm.bodies[b.body].u = bm.bodies[b.body].u - bm.bodies[b.body].s * bm.bodies[b.body].w
            bm.bodies[b.body].s = 0.0
        hot = {bn: (*_hot(bm, bn), b) for bn, b in bm.bodies.items()}
        facets1 = {c["name"]: c["facet_mm"] for c in r1["contacts"]}
        bm, r2 = solve(con, own, bolts, base, 1.0 / fac, hot)
    except (ValueError, KeyError, TypeError) as e:
        raise BadJob(f"solid_bolted: {e}")
    except CM.SolidError as e:
        raise BadJob(f"solid_bolted: {e}")
    def overlaps(pn):   # where that pair's faces overlap most, as points to refine at
        p = next(q for q in bm.pairs if q.name == pn)
        g = np.min([s["pairs"][pn]["gap"] for s in bm.states], axis=0)
        k = np.nonzero(g <= 0.5 * g.min())[0]
        k = k[np.linspace(0, len(k) - 1, min(len(k), 100)).astype(int)]
        return (p.S.name, p.M.name) if p.M is not None else (p.S.name,), p.qx[k], p.qh[k]
    judge = lambda cut=None: _rows(con, own, bolts, bm, r1, r2, facets1, fac, moved, only, cut)  # noqa: E731
    res, retry = judge()
    first, why, meshes = r1, "", 2
    while retry and all(r["pass"] or i in retry for i, r in enumerate(res["rows"])) and meshes < 2 + SC.LOCAL_MESHES:
        try:   # solid_contact's step: only a part's stress inside its error band, or one that has not settled, stands in the way: finer elements at the peaks alone
            stress, over = {v for k, v in retry.values() if k == "stress"}, {v for k, v in retry.values() if k == "overlap"}
            at = {bn: _peaks(bm, bn) for bn in stress}
            for pn in over:
                names, x, h = overlaps(pn)
                for bn in names:
                    v = at.get(bn, (np.zeros((0, 3)), np.zeros(0)))
                    at[bn] = (np.vstack([v[0], x]), np.concatenate([v[1], h]))
            if not any(len(h) for _, h in at.values()):
                raise ValueError("the stress is even, so there is no peak to refine")
            bm3, r3 = solve(con, own, bolts, base, 1.0 / fac, {**hot, **{bn: (c, h / SC.LOCAL_CUT * fac, None) for bn, (c, h) in at.items()}}, SC.LOCAL_MAX_DOFS)
            cut = min(SC._shrunk(bm3.bodies[bn], *at[bn]) for bn in at if len(at[bn][1]))
            if cut < SC.LOCAL_MIN:
                raise ValueError(f"its elements at the peaks are only {cut:.2f}x smaller")
        except (ValueError, CM.SolidError) as e:
            why += f" A further mesh, finer at the peaks, was tried and given up: {e}."
            break
        meshes += 1
        bm, r1, r2 = bm3, r2, r3
        hot.update({bn: (c, h / SC.LOCAL_CUT * fac, None) for bn, (c, h) in at.items()})
        res, retry = judge(cut)
        why = f" Judged on mesh {meshes}, made {cut:.2g}x finer at the peaks because mesh {meshes - 1} left a peak inside its error band or unsettled."
    for r in res["rows"]:
        if "error band" in r["text"]:
            r["text"] += why
    res["result"].update(coarse=first, meshes=meshes)
    if con.get("note"):
        res["result"]["note"] = con["note"]   # recorded, never judged
    return res, bm


def _strips_anyway(con, own, bolts):
    """a thread that strips at the largest preload even with the thickest wall round it (C1 = 1) needs no mesh: the failed result, or None."""
    rows, out = [], {}
    for b in bolts:
        if not b.tapped:
            continue
        d = con["bodies"][b.bodies[1]]
        sy = d.get("yield_mpa") or SF.material_props(d.get("material"), d.get("E_mpa"), d.get("nu"), None)[2]
        lim, area, _, c3 = strip_force(b, 0.577 * sy, 0.577 * b.sy, 2 * b.d)
        if b.Fmax <= lim:
            continue
        out[b.name] = {"F_max_n": b.Fmax, "strip_n": lim, "strip_area_mm2": area, "strip_c3": c3}
        rows.append(SC._row(f"{con.get('name', 'bolted joint')}/{b.name}: the thread in {b.bodies[1]!r} STRIPS when the bolt is tightened: {b.Le:g} mm of engagement hold at most {lim:.4g} N (VDI 2230 R11: {area:.4g} mm2 x C3 {c3:.3g}, "
                            f"shear yield 0.577 x {sy:g} MPa, thick wall), the largest preload is {b.Fmax:.4g} N. That is clear from the numbers alone, so nothing was meshed and no other row was judged. "
                            f"More engaged thread, a stronger part, a threaded insert or less preload would help.",
                            "Will the thread in the part hold without stripping?", False, b.Fmax, lim, "<=", "N", "thread geometry from the size; " + LABEL, "hand formula before meshing"))
    return {"name": con.get("name", "bolted joint"), "pass": False, "rows": rows, "result": {"label": LABEL, "meshes": 0, "bolts": out}} if rows else None


def _edge_grows(a, d, m):
    """a peak beside a clamped face that either mesh left unresolved: at a CAD-sharp edge the elastic stress grows as 1 / sqrt(element size), so a change of up to sqrt(the cut in size) is what a right
    answer looks like, not a sign that it is unsettled. Excused when twice that change still clears, as for other peaks; a larger change is not."""
    edge = all(q["peak_beside_contact"] for q in (a, d)) and max(a["stress_roughness"], d["stress_roughness"]) > SC.ROUGH_STRESS
    f, g = a["von_mises_mpa"], d["von_mises_mpa"]
    grow = math.sqrt(max(a["element_at_peak_mm"] / d["element_at_peak_mm"], 1.0)) if d["element_at_peak_mm"] > 0 else 1.0
    return bool(edge and 0 < f and g / f <= 1.1 * grow and (g + SC.PEAK_MARGIN * abs(g - f)) * m <= d["yield_mpa"])


def _hot(bm, bn):
    """solid_contact's choice of where the next mesh must be finer, without the metal right under heads and nuts, which has its own size and its own limit."""
    x, h = bm.hot(bm.bodies[bn])
    keep = np.ones(len(x), dtype=bool)
    for b in bm.bolts:
        h = np.maximum(h, 0.0)
        r = np.linalg.norm(np.cross(x - b.c, b.a), axis=1)
        keep &= ~(r < 0.5 * b.dw + 0.2 * b.d)
    return x[keep], h[keep]


def _rows(con, own, bolts, bm, r1, r2, facets1, fac, moved, only, cut=None):
    """judge the mesh of r2 against the one of r1; cut = how much finer it is at the peaks, when only there. Returns (result, rows that fail only for the error band or an unsettled stress)."""
    name = con.get("name", "bolted joint")
    L = {k: float(own.get(k, v)) for k, v in DEFAULTS.items()}
    how = "P2 tets, mortar contact (solid_contact), bolts as " + ("solid bodies with a pretension cut" if all(b.solid for b in bolts) else "elastic bars tied to head and nut areas" if not any(b.solid for b in bolts)
                                                                  else "elastic bars or solid bodies") + "; tighten, lock, load"
    asm = ("linear elastic bolts and parts, small displacement and sliding, all bolts at the smallest preload together and then at the largest together, one load set; no fatigue, loosening, heat or creep; " + LABEL
           + ("; " + "; ".join(r2["material_source"]) if r2["material_source"] else ""))
    rows, track, inside = [], [], {}   # inside: {row number: ("stress", body) or ("overlap", contact)} of rows that a finer mesh at one place may clear
    band, edge_band = (SC.STRESS_BAND, SC.EDGE_STRESS_BAND) if cut is None else (SC.STRESS_BAND_LOCAL, SC.EDGE_STRESS_BAND_LOCAL)
    solved = bool(r1["converged"] and r2["converged"])
    fin, U = SC._fin, SC._unsafe
    far = lambda a, b, clears: bool(fin(a, b) and clears(b + (SC.PEAK_MARGIN if abs(b - a) <= CM.MAX_MESH_CHANGE * abs(a) else SC.FAR_MARGIN) * abs(b - a)))  # noqa: E731

    def row(text, plain, ok, value, limit, op, unit):
        rows.append(SC._row(text, plain, ok, value, limit, op, unit, asm, how))
    kmax = max(r1["kkt_max"], r2["kkt_max"])
    row(f"{name}: tightening and loading must settle and balance to {SC.KKT_TOL:g} on both meshes and at both preloads (got {kmax:.1e}{'' if solved else ', NOT CONVERGED: ' + (r1['why'] or r2['why'])}).",
        "Do the forces balance at every stage?", solved and fin(kmax) and kmax <= SC.KKT_TOL, kmax, SC.KKT_TOL, "<=", "relative")
    sep = lambda key, default: f" The {key} limit was loosened by the spec: {L[key]:g} instead of {default:g}." if L[key] < default else ""  # noqa: E731  a "larger is stricter" limit
    for b in bolts:
        a, d, nm = r1["bolts"][b.name], r2["bolts"][b.name], f"{name}/{b.name}"
        pick = lambda k, sg: U(a[k], d[k], sg)  # noqa: E731
        phi = d["load_factor"]
        v, lim = pick("closed_fraction", -1), L["min_closed_fraction"]
        row(f"{nm}: at the smallest preload ({b.Fmin:.4g} N, less {1000 * b.fz:g} um of embedding) {100 * v:.0f} % of the clamped face in the pressure cone round the bolt stays together under load (gap under {1000 * OPEN_GAP:g} um) "
            f"({100 * d['closed_fraction']:.0f} % on the finer mesh, {100 * d['closed_fraction_tight']:.0f} % after tightening); at least {100 * lim:g} % is required. That limit is this tool's own judgement: VDI 2230's method expects NO opening in this zone, and a joint that must seal or carry changing loads needs 100 %.{sep('min_closed_fraction', DEFAULTS['min_closed_fraction'])}"
            + (f" The spec sets the embedding below the {1000 * b.fz0:g} um this tool assumes." if b.fz < b.fz0 - 1e-9 else ""),
            "Do the parts stay clamped together round this bolt when it was tightened too little?", solved and fin(v) and v >= lim, v, lim, ">=", "fraction")
        track.append((f"{b.name} closed fraction", a["closed_fraction"], d["closed_fraction"], far(a["closed_fraction"], d["closed_fraction"], lambda q: 2 * d["closed_fraction"] - q >= lim)))
        v, lim = pick("clamp_left", -1), L["min_clamp_left"]
        loose = min(a["bolt_force_service_at_min_n"], d["bolt_force_service_at_min_n"]) <= 0   # a tied bar could push; a bolt cannot
        row(f"{nm}: {'the bolt goes SLACK; ' if loose else ''}{100 * v:.0f} % of the smallest preload is left clamping the parts under load ({d['clamp_left_n_min']:.4g} N on the finer mesh); at least {100 * lim:g} % is required.{sep('min_clamp_left', DEFAULTS['min_clamp_left'])}",
            "Is there clamping force left over when the load pulls?", solved and fin(v) and v >= lim and not loose, v, lim, ">=", "fraction")
        track.append((f"{b.name} clamp force", a["clamp_left"], d["clamp_left"], far(a["clamp_left"], d["clamp_left"], lambda q: 2 * d["clamp_left"] - q >= lim)))
        v, lim = pick("slip_mm", 1), L["max_slip_mm"]
        row(f"{nm}: the clamped faces round the bolt slip {1000 * v:.3g} um under load at the smallest preload; at most {1000 * lim:g} um is allowed.{CM.loosened(lim, DEFAULTS['max_slip_mm'], 'slip')}",
            "Do the parts stay put instead of shifting against each other?", solved and fin(v) and v <= lim, v, lim, "<=", "mm")
        track.append((f"{b.name} slip", a["slip_mm"], d["slip_mm"], far(a["slip_mm"], d["slip_mm"], lambda q: q <= lim)))
        sp, lim = b.sp, L["min_proof_factor"]
        s = pick("axial_mpa", 1)
        v = sp / s if s > 0 else math.nan
        row(f"{nm}: at the largest preload ({b.how}) the bolt carries {d['bolt_force_service_n']:.4g} N under load"
            + (f" (load factor {phi:.3g}: that share of the {d['axial_load_n']:.4g} N pulling here goes into the bolt)" if phi is not None and d["axial_load_n"] > 0 else "")
            + f", {s:.4g} MPa on its stress area; proof stress {sp:g} MPa over that is {v:.3g}, at least {lim:g} is required.{sep('min_proof_factor', DEFAULTS['min_proof_factor'])}"
            + ("" if b.tapped else f" The NUT is not judged: use one of the bolt's class ({b.spec.get('class', 'proof stress at least that of the bolt')}) and full height."),
            "Is the bolt itself strong enough when it was tightened the most?", solved and fin(v) and v >= lim, v, lim, ">=", "")
        track.append((f"{b.name} bolt force", a["bolt_force_service_n"], d["bolt_force_service_n"], False))
        s, lim = pick("combined_mpa", 1), L["min_bolt_yield_factor"]
        v = b.sy / s if s > 0 else math.nan
        row(f"{nm}: with bending ({d['bending_mpa']:.3g} MPa, {d['bending_moment_nmm'] / 1000:.3g} Nm) and half the tightening torsion ({0.5 * d['torsion_mpa']:.3g} MPa) the bolt's worst stress is {s:.4g} MPa; yield {b.sy:g} MPa over that is "
            f"{v:.3g}, at least {lim:g} is required.", "Is the bolt still below yield when it also bends?", solved and fin(v) and v >= lim, v, lim, ">=", "")
        v, lim, bn = pick("bearing_mpa", 1), r2["bearing_limit_mpa"][d["bearing_body"]], d["bearing_body"]
        given = bn in (own.get("bearing_limit_mpa") or {})
        usual = _bearing_limit(bm.bodies[bn].E, bm.bodies[bn].sy)
        lift = d["bearing_lightest_mpa"] < 0
        row(f"{nm}: pressure under the {d['bearing_at']} on {bn!r} is {v:.4g} MPa at its heavier side ({d['bearing_mean_mpa']:.4g} MPa mean over {d['bearing_area_mm2']:.4g} mm2); limit {lim:.4g} MPa ({'given' if given else 'default from its yield strength'}).{CM.loosened(lim, usual, 'pressure')}"
            + (" The bolt bends so much that one side of the head or nut would LIFT, which the tie does not model." if lift else ""),
            "Does the bolt head sit on the part without sinking into it?", solved and fin(v) and v <= lim and not lift, v, lim, "<=", "MPa")
        track.append((f"{b.name} bearing pressure", a["bearing_mpa"], d["bearing_mpa"], far(a["bearing_mpa"], d["bearing_mpa"], lambda q: q <= lim)))
        if b.tapped:
            sy = r2["bodies"][b.bodies[1]]["yield_mpa"]
            v, lim = pick("bolt_force_service_n", 1), min(a["strip_n"], d["strip_n"])
            row(f"{nm}: the thread in {b.bodies[1]!r} passes {v:.4g} N over {b.Le:g} mm of engagement; it strips at {lim:.4g} N (VDI 2230 R11: {d['strip_area_mm2']:.4g} mm2 x C1 {d['strip_c1']:.3g} x C3 {d['strip_c3']:.3g}, "
                f"with the shear yield 0.577 x {sy:g} MPa in place of the shear strength).", "Will the thread in the part hold without stripping?", solved and fin(v) and v <= lim, v, lim, "<=", "N")
    for pn, d in r2["pairs"].items():
        a = r1["pairs"][pn]
        use = U(a["friction_use"], d["friction_use"], 1) if fin(a["friction_use"], d["friction_use"]) else math.inf
        v, lim = (1 / use if use > 0 else math.inf), L["min_slip_factor"]
        track.append((f"{pn} friction demand", a["friction_use"], d["friction_use"], far(a["friction_use"], d["friction_use"], lambda q: q * lim <= 1)))
        can = "friction can hold far more than that" if v > 1e6 else f"friction can hold {v:.3g} times that (bolt shanks are not counted as help)"
        row(f"{name}/{pn}: at the smallest preload the joint passes {d['shear_n']:.4g} N sideways and {d['twist_nmm'] / 1000:.4g} Nm of twist over faces pressed with {d['normal_n']:.4g} N at friction {d['friction']:g}; "
            f"{can}, at least {lim:g} times is required." + sep("min_slip_factor", DEFAULTS["min_slip_factor"])
            + (f" Friction {d['friction']:g} is the spec's claim; {USUAL_FRICTION:g} is the most usually counted on for plain steel." if d["friction"] > USUAL_FRICTION else ""),
            "Is friction alone enough to stop the joint sliding?", solved and not math.isnan(v) and v >= lim, min(v, 1e9), lim, ">=", "")
    if not only and not math.isnan(r2["through"]):
        F, v = min(b.Fmin for b in bolts), r2["load_n"]
        row(f"{name}: the largest service load on a part is {v:.4g} N, {100 * v / F:.2g} % of the smallest preload ({F:.4g} N)."
            + (f" That is next to nothing for these bolts (under {100 * LITTLE_LOAD:g} %): forces are in N, so check that it was not typed in kN." if v < LITTLE_LOAD * F else ""),
            "Is the working load typed in the right unit?", v > 0, v, 0.0, ">=", "N")
    if not only:
        v = r2["through"]
        what = "a part is moved by a given amount, so no share of a load can be stated" if math.isnan(v) else f"{100 * v:.3g} % of the service load passes through the clamped faces and bolts"
        row(f"{name}: {what}; under {100 * MIN_THROUGH:g} % the joint was not tested (a fix holds the load before it gets there).",
            "Does the load really go through this joint?", solved and (moved or v >= MIN_THROUGH), 1.0 if math.isnan(v) else v, MIN_THROUGH, ">=", "fraction")
    # parts
    lim = L["min_factor_of_safety"]
    cut_fos, fos, plain, mul, edge, dent = {}, {}, {}, {}, {}, EDGE_DENT * min(b.d for b in bolts)
    for bn, d in r2["bodies"].items():
        a = r1["bodies"][bn]
        if bn in {b.body for b in bm.solids}:
            continue   # a solid bolt is judged by its section forces
        s = U(a["von_mises_mpa"], d["von_mises_mpa"], 1)
        edge[bn] = d["peak_beside_contact"] and d["stress_roughness"] > SC.ROUGH_STRESS
        b = band if not edge[bn] else min(edge_band, max(band, EDGE_NEED * math.sqrt(d["element_at_peak_mm"] / dent) - 1))
        mul[bn] = 1 + max(b, float(con.get("stress_error_band", 0)))
        plain[bn] = d["yield_mpa"] / s if s > 0 else math.inf
        fos[bn] = plain[bn] / mul[bn]
        track.append((f"{bn} max von Mises", a["von_mises_mpa"], d["von_mises_mpa"], far(a["von_mises_mpa"], d["von_mises_mpa"], lambda q, y=d["yield_mpa"], m=mul[bn]: q * m * lim <= y)
                      or _edge_grows(a, d, mul[bn] * lim)))
        c, e = a["section"], d["section"]
        if c and e:   # no error band: the force through a cut is a balance of forces, and flat-sided slices of a round section make it a little small
            cut_fos[bn] = d["yield_mpa"] / max(U(c["mpa"], e["mpa"], 1), 1e-300)
            track.append((f"{bn} section stress", c["mpa"], e["mpa"], far(c["mpa"], e["mpa"], lambda q, y=d["yield_mpa"]: q * lim <= y)))
        elif bn in {k for b in bolts for k in b.bodies}:
            cut_fos[bn] = math.nan   # no cut that could be judged
    low = lambda q: -1.0 if math.isnan(q) else q  # noqa: E731  a number that is none must come first, not get lost in min()
    bn = min(fos, key=lambda k: low(fos[k]))
    d = r2["bodies"][bn]
    zone = max((r2["bodies"][k]["von_mises_bolt_zone_mpa"], k) for k in fos)
    if solved and fos[bn] < lim <= min(plain.values()):
        inside[len(rows)] = ("stress", bn)
    held = len(rows) in inside
    beside = (f", for a peak beside a clamped face that the mesh does not resolve: {d['element_at_peak_mm']:.2g} mm elements, stress wanted {dent:.2g} mm from a sharp edge"
              if edge[bn] else "")
    row(f"{name}: factor of safety against yield {fos[bn]:.3g} in {bn!r} ({plain[bn]:.3g} before the known error band / {mul[bn]:.3g}{beside}; von Mises {d['von_mises_mpa']:.4g} MPa on the finer mesh at ({', '.join(f'{v:.4g}' for v in d['von_mises_at'])}), raised by the mesh change) must be at least {lim:g}. "
        + (f"INSIDE the known error band: {plain[bn]:.3g} clears the limit, but it is not proven. What would clear it: smaller elements (refine_at) there, or a factor of at least {lim * mul[bn]:.3g} before the band. " if held else "") +
        f"Every part: {', '.join(f'{k!r} {v:.3g}' + (' (all of it is metal round a bolt: section stress only, next row)' if r2['bodies'][k]['only_by_section'] else '') for k, v in fos.items())}. "
        f"Metal right under heads and nuts and round threads (up to {zone[0]:.4g} MPa in {zone[1]!r}) is left to the pressure and stripping limits and to the section stress in the next row.",
        "Are the clamped parts far enough from permanent denting or bending?", solved and not math.isnan(fos[bn]) and fos[bn] >= lim, fos[bn], lim, ">=", "")
    bn = min(cut_fos, key=lambda k: low(cut_fos[k]))
    v, d = cut_fos[bn], r2["bodies"][bn]
    gone = {k: r2["bodies"][k]["section_in_bolt_zone"] for k in cut_fos if r2["bodies"][k]["section_in_bolt_zone"]}
    c = d["section"]
    row(f"{name}: on flat cuts through the metal round the bolts the section stress (force, bending, shear and twist over the metal that the cut meets, hole left open) leaves a factor against yield of {v:.3g} in {bn!r}"
        + (f" ({c['mpa']:.4g} MPa at ({', '.join(f'{q:.4g}' for q in c['at'])}), {c['force_n']:.4g} N and {c['moment_nmm'] / 1000:.4g} Nm over {c['area_mm2']:.4g} mm2)" if c else " (no cut could be judged)")
        + f"; at least {lim:g} is required. Every part with a bolt: {', '.join(f'{k!r} {q:.3g}' for k, q in cut_fos.items())}. "
        + ("Whole sections lie in metal round a bolt, where no peak stress is judged, in " + ", ".join(f"{k!r} (up to {q['mpa']:.4g} MPa)" for k, q in gone.items()) + ": notches there are not seen." if gone else
           "No whole section lies in the metal round a bolt."),
        "Is enough metal left round the bolts to carry the load?", solved and not math.isnan(v) and v >= lim, v, lim, ">=", "")
    for pn, v in r2["loose_pairs"].items():
        p = next(q for q in bm.pairs if q.name == pn)
        soft = min((b for b in (p.S, p.M) if b is not None), key=lambda b: b.sy)
        v, top = U(r1["loose_pairs"].get(pn, v), v, 1) * (1 + SC.PRESSURE_BAND), soft.sy / lim
        track.append((f"{pn} mean pressure", r1["loose_pairs"].get(pn, v), r2["loose_pairs"][pn], v <= 0.5 * top))
        row(f"{name}/{pn}: no bolt crosses this contact, so its slip and opening are NOT judged here (solid_contact does that); the mean pressure over its loaded area is {v:.4g} MPa, at most {top:.4g} MPa, the yield strength of {soft.name!r} / {lim:g}.",
            "Is the pressure low where parts touch away from the bolts?", solved and fin(v) and v <= top, v, top, "<=", "MPa")
    left = r2["edges"]
    if left:
        p1 = {k: r1["edges"].get(k, {}).get("mean_pressure_mpa", q["mean_pressure_mpa"]) for k, q in left.items()}
        up = {k: U(p1[k], q["mean_pressure_mpa"], 1) * (1 + SC.PRESSURE_BAND) for k, q in left.items()}
        k = max(left, key=lambda q: up[q] / left[q]["yield_mpa"])
        q, v, top = left[k], up[k], left[k]["yield_mpa"] / lim
        for k2, q2 in left.items():
            track.append((f"{k2} edge pressure", p1[k2], q2["mean_pressure_mpa"], far(p1[k2], q2["mean_pressure_mpa"], lambda x, y=q2["yield_mpa"]: x * (1 + SC.PRESSURE_BAND) * lim <= y)))
        row(f"{name}: LEFT OUT of the stress above: metal within {q['left_out_mm']:.3g} mm ({EDGE_DENT:g} d, our own choice) of the edges that press into a clamped face ({', '.join(left)}), where a sharp edge has no finite elastic stress. "
            f"Worst at the edge of {q['body']!r} at ({', '.join(f'{x:.4g}' for x in q['at'])}) in {k}: mean pressure over those {q['left_out_mm']:.3g} mm {v:.4g} MPa, yielding reaches about {q['reach_mm']:.2g} mm; "
            f"the pressure must be at most {top:.4g} MPa, the yield strength of {q['softer']!r} / {lim:g}. Not for fatigue, fretting or sealing faces.",
            "Does only the very edge of a clamped part dent, and not the metal behind it?", solved and fin(v) and v <= top, v, top, "<=", "MPa")
    need = list(dict.fromkeys([bn for q in left.values() for bn in q["bodies"]]))
    bad = []
    for bn in need:
        try:
            SC._may_dent(con["bodies"][bn], f"body {bn!r} has")
        except ValueError as e:
            bad.append(str(e))
    if need:
        row(f"{name}: a dent at a pressed edge is acceptable in a ductile metal only: {'; '.join(bad) if bad else ', '.join(repr(k) for k in need) + ' taken as ductile'}.",
            "Will the metal at the pressed edge give a little instead of cracking?", not bad, len(bad), 0, "<=", "parts")
    # is the method allowed to answer
    for key, word, text, plain in (("worst_overlap", "overlap", "faces overlap by {1:.2e} mm in {3}; at most {2:.2e} mm", "Do the parts stay out of each other?"),
                                   ("wide", "gap change", "a gap changes by {1:.3g} mm in {3}; the contact search reaches {2:.3g} mm", "Was the contact search wide enough?")):
        t = r2[key]
        if solved and key == "worst_overlap" and 1 < t[0] <= 3:
            inside[len(rows)] = ("overlap", t[3])
        row(f"{name}: {text.format(*t)}.", plain, solved and t[0] <= 1, t[1], t[2], "<=", "mm")
    t = r2["worst_slide"]
    if t[1] > 0 and t[2] != math.inf:
        row(f"{name}: loaded faces slide {t[1]:.3g} mm in {t[3]}; this method keeps each point facing its first partner, so at most {100 * SC.MAX_SLIDE:g} % of the patch ({SC.MAX_SLIDE * t[2]:.3g} mm) is allowed.",
            "Do the parts stay where they were put?", solved and t[0] <= SC.MAX_SLIDE, t[1], SC.MAX_SLIDE * t[2], "<=", "mm")
    deep, dl, what = bm.collisions()
    row(f"{name}: {what + '; declare that contact' if what else 'no part ends up inside another away from the declared contacts'}.", "Do the parts run into each other anywhere else?", deep <= dl, deep, dl, "<=", "mm")
    for key, lm, unit in (("max_strain", SC.MAX_STRAIN, "strain"), ("max_rotation_rad", SC.MAX_ROTATION, "rad")):
        w = max(r2["bodies"], key=lambda q: math.inf if math.isnan(r2["bodies"][q][key]) else r2["bodies"][q][key])
        v = r2["bodies"][w][key]
        row(f"{name}: largest {unit if unit == 'strain' else 'rotation'} {v:.3g} in {w!r} must stay under {lm:g}, or this small-deformation answer does not hold.", "Are the deformations small enough for this kind of calculation?",
            fin(v) and v <= lm, v, lm, "<=", unit)
    change = [(t, 0.0 if b == a else abs(b / a - 1) if a and fin(a, b) else math.inf, x) for t, a, b, x in track]   # equal covers inf = inf: an open joint carries no friction on either mesh
    pc = lambda v: f"{100 * v:.2g} %" if fin(v) else "without limit (one of the meshes gives no number)"  # noqa: E731
    big = max(r2["bodies"], key=lambda q: r2["bodies"][q]["service_displacement_mm"])
    u1, u2 = (r["bodies"][big]["service_displacement_mm"] for r in (r1, r2))
    moves = abs(u2 / u1 - 1) if u1 else 0.0
    w = max((t for t in change if not t[2]), key=lambda t: t[1] if not math.isnan(t[1]) else math.inf)
    lim = float(con.get("max_mesh_change", SC.MAX_MESH_CHANGE))
    spared = [f"{t} ({pc(v)})" for t, v, x in change if x and v > lim]
    if solved and w[1] > lim and w[0].endswith("max von Mises"):
        inside[len(rows)] = ("stress", w[0].removesuffix(" max von Mises"))
    row(f"{name}: refining the mesh {f'{fac:g}x' if cut is None else f'{cut:.2g}x at the peaks'} changes the judged numbers by at most {pc(w[1])} ({w[0]}); limit {100 * lim:g} %."
        + (f" Not counted: {', '.join(spared)}: moved by {SC.PEAK_MARGIN:g}x that change ({SC.FAR_MARGIN:g}x if it is above {100 * CM.MAX_MESH_CHANGE:g} %) it still clears its limit." if spared else "")
        + ("" if only else f" Not judged: displacement under the service load of {big!r}, {r2['bodies'][big]['service_displacement_mm']:.3g} mm, changes by {100 * moves:.2g} %.")
        + CM.loosened(lim, SC.MAX_MESH_CHANGE, "mesh-change"), "Is the mesh fine enough to trust these numbers?", solved and fin(w[1]) and w[1] <= lim, w[1], lim, "<=", "relative")
    if cut is not None:
        row(f"{name}: the last mesh has elements {cut:.2g}x smaller at the peaks (at least {SC.LOCAL_MIN:g}x), or comparing the two proves nothing.", "Was the last mesh really finer?", cut >= SC.LOCAL_MIN, cut, SC.LOCAL_MIN, ">=", "ratio")
        return _result(name, rows, r1, r2, change), inside
    dof = {q: d["dofs"] / r1["bodies"][q]["dofs"] for q, d in r2["bodies"].items()}
    q = min(dof, key=dof.get)
    facet, fb = min((facets1[c["name"]][k] / h, f"{c['name']}, {k}") for c in r2["contacts"] for k, h in c["facet_mm"].items())
    row(f"{name}: the second mesh has {dof[q]:.2f}x the unknowns (least in {q!r}; at least {SC.MIN_DOF_RATIO:g}x) and contact facets {facet:.2f}x smaller (least in {fb}; at least {SC.MIN_FACET_RATIO:g}x).",
        "Was the second mesh really finer?", dof[q] >= SC.MIN_DOF_RATIO and facet >= SC.MIN_FACET_RATIO, dof[q], SC.MIN_DOF_RATIO, ">=", "ratio")
    return _result(name, rows, r1, r2, change), inside


def _result(name, rows, r1, r2, change):
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows, "result": {"label": LABEL, "coarse": r1, "fine": r2, "mesh_change": {t: v for t, v, _ in change}}}


def solid_bolted(job, out, log, **opts):
    """Bolted joints with preload between solid parts (mortar contact, P2 tets, two meshes): bolt force and load factor, bending, separation, slip, bearing pressure, yield, at the
    smallest and the largest preload; refuses a bolt with no metal to hold it. Simulation only, nothing built.

    job: see the module docstring. Writes solid_bolted.json and .npz / .vtu per body (finer mesh, largest preload, in service)."""
    res, bm = _judge(job, job.get("_dir") or ".")
    os.makedirs(out, exist_ok=True)
    files = bm.write(out) if bm is not None else {}   # None: refused from the numbers, nothing was meshed
    path = os.path.join(out, "solid_bolted.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, default=float)
    fine = res["result"].get("fine")
    log("solid_bolted_solved", ok=res["pass"], iterations=fine["iterations"] if fine else 0)
    checks = {f"row{i + 1}": {"pass": r["pass"], "value": r["value"], "limit": r["limit"], "text": r["text"]} for i, r in enumerate(res["rows"])}
    if not fine:
        return {"outputs": {"summary": path}, "checks": checks, "metrics": {"requirement_given": True, "label": LABEL}}
    bl = fine["bolts"].values()
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"max_bolt_force_n": max(b["bolt_force_service_n"] for b in bl), "min_closed_fraction": min(b["closed_fraction"] for b in bl), "max_bearing_mpa": max(b["bearing_mpa"] for b in bl),
                        "max_slip_mm": max(b["slip_mm"] for b in bl), "max_von_mises_mpa": max(b["von_mises_mpa"] for b in fine["bodies"].values()), "requirement_given": True, "label": LABEL}}
