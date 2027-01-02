"""Small-sliding contact between elastic 3D solids, or a solid and a rigid plane / cylinder / sphere: simulation only, nothing built.

Method. Each body is its own 10-node-tet `solid_fea.Model` (own mesh, material, fixes, loads; meshes need not match). A contact pair has
a slave and a master surface. The contact pressure is a continuous piecewise-LINEAR field on the slave surface (one unknown per facet
corner) and the gap is enforced in the mean against the same hat functions: a segment-to-segment MORTAR method, P2 displacement with P1
pressure. Corner nodes of a 6-node face carry no consistent load under uniform pressure, so node-to-surface contact oscillates on
P2 tets; here the pressure is never lumped to nodes, it is integrated, so that problem does not arise. Slave and master facets are
clipped against each other and every clipped polygon is integrated exactly, so a uniform pressure crosses a non-matching interface to
round-off (contact patch test, tests/test_solid_contact.py). There is NO penalty stiffness. Unknowns satisfy
    K u = f + B^T p ,   gap = B u + g0 >= 0 ,   p >= 0 ,   p . gap = 0
solved by a primal-dual active set (semismooth Newton). K of each body is factorised once; the active set then works on the small dense
compliance B K^-1 B^T, whose columns are computed only for nodes that ever touch.

Bodies held only by contact are handled exactly, not with leftover springs: their rigid modes are separate unknowns whose equations are
force and moment balance. A soft spring (1e-3 E L) is used only to start the active set, made softer until a body that starts clear of its support
has reached it, and is absent from the final solve: `kkt.artificial_hold_rel` is the force left over on those modes, and is judged. A mode that
contact cannot hold (sliding on a frictionless plane) is left at zero if no load drives it and is an error if a load does.

Friction (`friction`: mu) is Coulomb with the same P1 field for the two tangential tractions, solved by semismooth Newton over `load_steps`
proportional steps.

Small displacement and small sliding: the gap is measured once, on the unloaded shape, along the slave normal; facets never change
partner. Meshes made from CAD have their mid-edge nodes on the true curved faces, also where they touch; an STL or a given mesh is
straight-sided, and its facets spoil a Hertz gap by the sagitta h^2/8R. `surface_a` / `surface_b` (sphere or cylinder) measure the gap and
normal to the exact surface. Refine locally with `refine_at`.

`"contacts": "auto"` finds the facing surfaces of different bodies within `search_mm`; the finer mesh is the slave. Such pairs may stay open (at
least one must touch); `auto_contact` holds the settings every pair gets, e.g. {"friction": 0.1, "max_pressure_mpa": 200}. Name the pair yourself
for `must_stay_closed`: with "auto" the facing area is whatever lies within the search distance.

`geometry` is a file path or a primitive: {"box": [[x0,y0,z0],[x1,y1,z1]]}, {"cylinder": {"base", "axis", "radius", "height" [+ "hole_radius":
a ring or washer]}}, {"sphere": {"center", "radius"}}, {"fuse": [boxes, cylinders, spheres that touch: one part]}, {"slab": {"rect": [[x0,y0],
[x1,y1]] or "circle": [cx,cy,r] [+ "clip": [[x0,y0],[x1,y1]]], "thickness": t}} (one element layer from z = 0 to t, for plane strain with z
fixed on both faces). `refine_at` also takes {"line": [[..],[..]], "maxh_mm": h}.

The vocabulary of the 17 Dec 2026 version is accepted: `parts` (list with names) for `bodies`, a part's `refine` list ({"point"|"line", "h"}) for
`refine_at`, contacts {"slave": {"part", "select"}, "master": {...}}, `penetration_tol_mm` for `max_penetration_mm`. Mixing old and new is an error.

Every key is read strictly: an unknown or misspelt key, a selector with two shapes, or a value that is not a finite number is BadJob, and a spec that
states no requirement (`min_factor_of_safety`, `max_pressure_mpa`, `must_stay_closed`) is BadJob in `contact_check`. The stand-alone verb still
solves such a job and says that nothing was judged. A file with several solids needs "bonded": true in its body (they are welded where they touch).

Where a yield strength is known the check always asks for a factor of at least 1 against it; where none is given a row says that strength was not
judged. The second mesh is made finer everywhere, at curved faces, and where the first one holds most strain energy or stress. A local peak
(pressure, von Mises) at a sharp edge never settles; it is excused from the mesh-change limit when, moved by twice its change, it still clears
its own limit. Force and closed area are never excused; of displacement only a turn or shift of a whole body that nothing drives, and how far a ball or roller sinks in, and
the row says so. Where the mesh asked for is as fine as the memory and time limits allow, it is judged against a coarser one; a job over them is refused before it is solved. A body folding onto itself is not checked.

Even a settled peak is known to come out low (docs/benchmarks/solid_contact.md), so every peak is also raised by an error band before it meets its
limit: 20 % for von Mises and 5 % for pressure. At the edge of a contact that presses into a wider part the peak sits in microns, so an edge the mesh
does not resolve is judged by the closed form for a rounded punch edge; where both parts end together there is none. A small contact of a ball or roller (`surface_a` / `surface_b`
/ `rigid`), no friction, is judged by Hertz's closed form for the force found, plus the mesh's stress around it. At the rim of a clamped face the stress is led back from beside it, as
solid_fea does. If the edge form does not clear the limit, the edge is meshed finer, or refused with the
size it needs when no mesh can do it. An edge drawn perfectly sharp has no finite peak: give "edge_radius_mm", or it is refused. With "edge_indentation": "accept" the edge
peak is not judged; instead the mean pressure, the mean pressure over the outer tenth of the contact width, and the reach of the yielded zone at the
edge are, and the stress everywhere outside that zone as usual. Not for fatigue, fretting, brittle or hardened parts or sealing faces. When only the error
band, or an unsettled peak, stands in the way, up to two more meshes are solved, finer at the peaks alone (von Mises band 5 % once the mesh resolves the peak).

Besides the requirements the check refuses what this small-sliding, small-strain method cannot answer: surfaces that slide more than 5 % of the
contact patch, bodies that end up inside each other away from any declared contact, strain above 5 % or rotation above 0.1 rad, and a second
mesh that is not really finer. A limit is judged on the finer value moved to the unsafe side by the change between the two meshes.

Spec (mm, N, MPa), selectors / fixes / loads / materials as in solid_fea:
 {"name", "bodies": {"<id>": {"geometry", "maxh_mm", "refine_at": [{"near": [x,y,z], "radius": r, "maxh_mm": h}], "material" or "E_mpa"+"nu"
      [+"yield_mpa"], "bonded": true (several solids), "fixes": [{select, dofs, on, "value_mm": v}], "loads": [...]}},          value_mm: prescribed displacement (default 0);
                                                                          dofs "n": symmetry plane at any angle
  "contacts": [{"name", "a": "<id>", "select_a": sel, "b": "<id>", "select_b": sel   or   "rigid": {"plane": {"point","normal"}} |
      {"sphere": {"center","radius"}} | {"cylinder": {"point","axis","radius"}} [+ "inside": true for a bore] [+ "move_mm": [dx,dy,dz]],
      "slave": "a"|"b" (default: the smaller face, then the finer mesh), "surface_a"/"surface_b": {"sphere"|"cylinder": ...},
      "clearance_mm": extra gap (negative = interference), "search_mm", "friction": mu (at most 1.5), "may_stay_open": true if never touching is fine,
      "max_pressure_mpa", "must_stay_closed": minimum closed fraction of the WHOLE face select_a,
      "edge_radius_mm": radius of the edges of this contact that are drawn sharp (see below),
      "edge_indentation": "accept": a small permanent dent at the pressed edges is acceptable (see below; both bodies then need a yield strength and, unless a known metal is
      named as material, "ductile": true)}],
  "stress_error_band" (0.2), "pressure_error_band" (0.05): known error of the peaks, may only be raised,
  "min_factor_of_safety", "search_mm" (default for every pair: 5 % of the larger body), "max_penetration_mm" (default: see _overlap_limit), "refine_factor" (1.5, the least allowed), "max_mesh_change" (0.05, at most 0.3), "load_steps" (8 with friction),
  "note": any text, copied to the result}"""
import json
import math
import os

import numpy as np
import scipy.sparse as sp

from . import solid_common as CM
from . import solid_fea as SF

LABEL = SF.LABEL
REFINE_FACTOR = 1.5      # second mesh = first / this (shared lane brief)
MAX_MESH_CHANGE = 0.05   # default limit on the change between the two meshes (shared lane brief)
KKT_TOL = 1e-6           # MY CHOICE: force balance and complementarity, relative; the solve is direct so these sit near 1e-10
MIN_PATCH_NODES = 10     # MY CHOICE: with 5-8 nodes on a quarter Hertz patch the peak pressure was 25-37 % high (1 Jan 2027)
MAX_OVERLAP = 0.05       # MY CHOICE: pointwise overlap allowed between the mean-gap constraints, of the gap change; see _overlap_limit
OVERLAP_PRESSURE = 0.25  # MY CHOICE: or, if larger, the overlap worth this fraction of the peak pressure; see _overlap_limit
MAX_SLIDE = 0.05         # MY CHOICE: sliding, of the patch length along the slide. The load sits that far off, so pressure and area err by about as much
MAX_STRAIN = 0.05        # MY CHOICE: linear strain is wrong by about the strain itself (NAFEMS roller: 5 % strain, 2.6 % on the displacement)
MAX_ROTATION = 0.1       # MY CHOICE, rad: a linear rotation stretches a part by half its square, 0.5 % here
MIN_DOF_RATIO = 1.3      # second mesh: at least this many times the dofs in every body (reviewer's figure, 1 Jan 2027)
MIN_FACET_RATIO = 1.05   # MY CHOICE: and contact facets at least this much smaller (facets come in whole numbers, so 1.3x can show as 1.1x)
MIN_REFINE = 1.5         # MY CHOICE: smallest refine_factor accepted; a small step makes a small change, which says nothing about the error
HOT_SHARE = 0.5          # MY CHOICE: the densest elements that hold this share of a body's strain energy are made finer on mesh 2, whatever maxh says
HOT_PEAK = 0.9           # MY CHOICE: and so are elements whose von Mises stress reaches this fraction of the body's peak
PEAK_MARGIN = 2.0        # a local peak whose value moved by this many times its mesh change still clears its limit need not settle (coordinator's rule, round 4)
FAR_MARGIN = 10.0        # MY CHOICE: by this many times when the change is above solid_common.MAX_MESH_CHANGE, where neither mesh tells the value
# Known error of a judged peak (already moved by the mesh change), measured 1 Jan 2027 on parts with a known answer, several starting sizes each, default
# settings; table in docs/benchmarks/solid_contact.md. Limits are checked against the judged peak x (1 + band). A spec may widen a band, never narrow it.
STRESS_BAND = 0.20       # von Mises, two meshes: worst 13.9 % low (0.4 mm web, both meshes at 140 MPa, true 162.5), true / judged 1.16, + 4 points allowance
STRESS_BAND_LOCAL = 0.05  # the same after a local mesh: worst 0.8 % low (small hole); the rest is allowance, the references are good to about 2 %
PRESSURE_BAND = 0.05     # peak pressure inside a patch: never low after the mesh change (Hertz ball and roller, Lame: 0 to +45 %); all allowance
EDGE_STRESS_BAND = 7.0   # von Mises beside a contact whose elements disagree: true / judged up to 7.67 (flat punch, edge radius 0.3 on 2 mm facets; NAFEMS punch 3.8); x 8 used.
#                          It grows about as sqrt(facet size / width of the edge zone), so a still sharper edge on such facets is NOT covered
EDGE_STRESS_BAND_LOCAL = 7.0  # the same after local meshes: up to 7.63 (same punch; NAFEMS punch 2.3), so they earn nothing at an edge until the elements agree
EDGE_PRESSURE_BAND = 4.0  # pressure that falls to nothing within one facet of its peak: up to 4.50 (edge radius 1; NAFEMS punch 1.74); x 5 used
ROUGH_STRESS = 0.10      # MY CHOICE: "elements disagree" = largest single-element stress above the averaged peak by this; the bad edge runs had 0.16 or more
ROUGH_PRESSURE = 0.55    # MY CHOICE: "falls to nothing" = neighbours of the peak node carry this much less on average; bad edge runs 0.59-1, Hertz up to 0.53
NEAR_CONTACT = 3.0       # MY CHOICE: "beside a contact" = within this many element sizes of a loaded point
EDGE_LAW = 1.074         # published factor of the peak pressure at a rounded punch edge, see _edge_peak
EDGE_VON_MISES = 0.54    # largest von Mises stress / peak pressure there: 0.49-0.54 in 24 plane-strain runs, E ratio 1/3 to 13, nu 0.3 (the reviewer's 2D code, 1 Jan 2027)
EDGE_ZONES = 8.0         # MY CHOICE: and over at least this many zone widths (below)
EDGE_STRIP = 3.0         # MY CHOICE: the line force at an edge is taken over this many facets
SHARP_TURN = math.radians(20)  # MY CHOICE: a contact face that turns by more than this from one facet to the next has an edge drawn sharp
EDGE_LAW_BAND = 0.05     # on top of that law: never low in 66 runs (law / true 1.06 to 2.17 for pressure, 1.07 to 2.24 for von Mises), so this is all allowance
EDGE_RESOLVED = 1.5      # an edge is resolved by this many facets across the zone that carries its peak: from one facet up the peak came out 0-37 % high, never low,
EDGE_AGAIN = 2.0         # MY CHOICE: and the mesh it is then compared with has facets this many times smaller there
NETGEN_OVER = 1.7        # Netgen's facets come out up to this much above the size asked for where sizes change fast
EDGE_DOFS = 1000         # and costs about this many unknowns per facet along it (800 to 2200 in the edge runs of the report), which tells whether a mesh can do it
SHARPEST = 0.001         # MY CHOICE, mm: no machined edge is sharper, so an edge drawn sharp passes without a radius if this one clears the limit
FLUSH = 1e-3             # MY CHOICE: two bodies that end within this part of the strip of each other end together
DENT_ZONE = 0.415 * 4    # yielded zone at a sharp contact edge = this x (K / yield)^2, see _dent_zone
DENT_SHARE = 0.10        # MY CHOICE: an accepted dent may reach over this much of the contact width and of the thinnest section under the edge
DENT_STRIP = 0.10        # MY CHOICE: the mean pressure is also judged over this much of the contact width beside each edge
DENT_OVERLAP = 1e-4      # MY CHOICE, mm: an overlap below this is less than the roughness of a machined face, and nothing where the edge is allowed to dent
DENT_YIELD = 1000.0      # MY CHOICE, MPa: a harder metal is not taken to yield quietly at an edge
DUCTILE = {"304_annealed", "1018_cold_drawn", "8.8_steel", "6061_T6"}  # of materials.py
LOCAL_MESHES = 2         # MY CHOICE: when only a peak inside its band stands in the way, up to this many more meshes, finer at the peaks alone,
LOCAL_CUT = 3.0          # MY CHOICE: with elements this many times smaller there,
LOCAL_SHARE = 0.6        # MY CHOICE: "there" = stress or pressure above this fraction of its peak,
LOCAL_MIN = 1.5          # MY CHOICE: counted only if the elements there came out at least this many times smaller,
LOCAL_MAX_DOFS = 100000  # MY CHOICE: and given up above this many dofs in all
MAX_FRICTION = 1.5       # above it the number is a percentage or a slip of the decimal point
CURVATURE_SAFETY = 2.0   # Netgen's default; divided by the size scale, so the second mesh is finer at curved faces as well
START_SOFTER = 0.1       # MY CHOICE: the start-up spring is made this many times softer at a time,
START_SPRINGS = 12       # MY CHOICE: at most this often; it stops far earlier, when the contacts hold the load or a body has left the searched distance
FREE_TRAVEL_LOAD = 1e-3  # MY CHOICE: this fraction of the first load step closes the gaps with next to no elastic give,
FREE_TRAVEL = 0.1        # MY CHOICE: and its motion counts as free travel if it is at least this much of the motion under the full step; else there was no gap
HERTZ_SMALL = 0.1        # MY CHOICE: Hertz holds for a patch whose half-width is at most this share of the radius (half-space theory wants it small)
HERTZ_ZONE = 4.0         # MY CHOICE: it speaks for this many half-widths around the contact, or two facets if that is more; any other face of the part must lie further off
HERTZ_FACET = 0.7        # elements of this many half-widths at the contact are advised: with 1.0 a crown on a plate touched at too few nodes to stand, with 0.7 it passed (2 Jan 2027)
IDLE = 0.01              # MY CHOICE: a rigid motion is driven by nothing when every load and contact pushes along it with less than this share of its force
SLIP_TOL = 1e-8          # largest change of a traction in the last friction step, of the peak pressure (so relative to the load)
MAX_ITER = 100           # MY CHOICE: active-set iterations per stage
MAX_BODY_DOFS = 300000   # MY CHOICE: above this refuse before the matrix is made; below it the factor is counted first:
MAX_FACTOR_GB = 2.5      # MY CHOICE: refuse when the factors of all bodies together need more memory than this
FLOP_RATE = 1e10         # rough, one core
MAX_FACTOR_FLOPS = 50 * FLOP_RATE  # MY CHOICE: or one of them more time than this
DOFS_PER_CELL = 20.0     # unknowns per maxh_mm^3 of part, from below: 24.6 to 25.6 in a 60 x 60 x 15 plate at 0.9 to 2 mm (2 Jan 2027)
BIG_FIRST = 35000        # MY CHOICE: when the mesh asked for has more unknowns than this, the mesh it is compared with is a coarser one, not a finer one


# ---------------------------------------------------------------- meshing with local refinement
def extrude(p2, tri, thickness):
    """one layer of tets, z = 0 to thickness, from a 2D triangle mesh; prisms are split by node number so neighbours share diagonals."""
    n = len(p2)
    P = np.vstack([np.c_[p2, np.zeros(n)], np.c_[p2, np.full(n, float(thickness))]])
    a, b, c = np.sort(np.asarray(tri, np.int64), axis=1).T
    return {"points": P, "tets": np.vstack([np.c_[a, b, c, c + n], np.c_[a, b, b + n, c + n], np.c_[a, a + n, b + n, c + n]])}


def _refine_points(refine_at):
    for r in refine_at:
        h = float(r["maxh_mm"])
        if not h > 0:
            raise ValueError("refine_at: maxh_mm must be > 0")
        if "line" in r:
            a, b = (np.asarray(p, float) for p in r["line"])
            for t in np.linspace(0.0, 1.0, max(2, int(math.ceil(np.linalg.norm(b - a) / h)) + 1)):
                yield a + t * (b - a), h
        elif "near" in r:
            c, rad = np.asarray(r["near"], float), float(r.get("radius", 0.0))
            n = min(int(math.ceil(rad / h)), 12)
            g = np.linspace(-rad, rad, 2 * n + 1)
            P = np.stack(np.meshgrid(g, g, g, indexing="ij"), -1).reshape(-1, 3)
            for q in P[np.linalg.norm(P, axis=1) <= rad * (1 + 1e-9)]:
                yield c + q, h
        else:
            raise ValueError(f"refine_at needs near or line: {r!r}")


def mesh_body(src, maxh, refine_at=(), grading=0.3, scale=1.0, hot=()):
    """tets from a CAD file, a shape or a primitive, with local element size: refine_at = [{"near": [x,y,z], "radius": r, "maxh_mm": h} |
    {"line": [[..],[..]], "maxh_mm": h}], hot = [((x, y, z), h)]. CAD meshes carry `mid`, mid-edge nodes on the true curved faces. scale < 1
    (the second mesh) also asks Netgen for finer elements at curved faces. A curved mesh whose volume is off the CAD volume by more than
    solid_common.MAX_VOLUME_ERROR is another part: it is made again finer."""
    tried = []
    for k in range(6):
        c = 0.75 ** k
        m = _mesh_once(src, maxh * c, [{**r, "maxh_mm": r["maxh_mm"] * c} for r in refine_at], grading, scale * c, [(q, h * c) for q, h in hot])
        err = CM.volume_error(m) if m.get("mid") else 0.0
        if err <= CM.MAX_VOLUME_ERROR:
            return m
        tried.append(f"{100 * err:.2g} % at {maxh * c:.3g} mm")
    raise ValueError(f"the mesh does not fill the part to {100 * CM.MAX_VOLUME_ERROR:g} % of its volume ({', '.join(tried)}): use a smaller maxh_mm")


def _mesh_once(src, maxh, refine_at, grading, scale, hot):
    slab = src["slab"] if isinstance(src, dict) and "slab" in src else None
    if slab is not None and not float(slab.get("thickness", 0)) > 0:
        raise ValueError("a slab needs thickness > 0")
    m = SF.mesh_apart(src, maxh, grading, CURVATURE_SAFETY / scale, [(*q, h) for q, h in [*_refine_points(refine_at), *hot]], mid=True)
    if slab is not None:
        return extrude(m["plane_points"], m["plane_tris"], slab["thickness"])
    return {"mid": {}, "cad_volume": None, **m}  # an STL has neither


# ---------------------------------------------------------------- linear solver: nested dissection + multifrontal Cholesky
class TooLarge(ValueError):
    """the job is over this check's own memory or time limit"""


class _Factor:
    """K+ : solve with the pinned and fixed dofs held at zero. Contact needs the displacement of the contact nodes under a unit force on each of
    them, hundreds of solves: those skip every block that lies on no way from a contact node (near) to the last block. The size of the factor is
    counted before it is made; above MAX_FACTOR_GB or MAX_FACTOR_FLOPS the job is refused."""

    def __init__(self, K, free, doflocs, near=(), name="", spent=0.0):
        from . import solid_buckling as SB
        A = K.tocsr()
        N = A.shape[0]
        G = sp.csr_matrix((np.ones(A.nnz), A.indices // 3, A.indptr[::3].copy()), shape=(N // 3, N // 3))
        G.sum_duplicates()
        G = (G + G.T + sp.eye(N // 3)).tocsr()
        X = doflocs[:, ::3].T
        order, _, blocks = SB._nested_dissection(G, X)
        isfree = np.zeros(N, dtype=bool)
        isfree[free] = True
        count = isfree.reshape(-1, 3).sum(axis=1)
        self.entries, self.flops, self.stack, self.up = self._count(G[order][:, order].tocsr(), blocks, count[order])
        gb = spent + 8 * (self.entries + self.stack) / 1e9
        if gb > MAX_FACTOR_GB or self.flops > MAX_FACTOR_FLOPS:
            raise TooLarge(f"body {name!r} has {len(free)} unknowns: solving it would take about {gb:.1f} GB and {self.flops / FLOP_RATE:.0f} s per mesh, more than the "
                           f"{MAX_FACTOR_GB:g} GB and {MAX_FACTOR_FLOPS / FLOP_RATE:.0f} s this check allows itself. Nothing was solved. Use a larger maxh_mm, keep refine_at to the contact "
                           "itself (a smaller radius), or cut the part at a symmetry plane")
        q = (3 * order[:, None] + np.arange(3)).ravel()
        q = q[isfree[q]]
        first = np.concatenate([[0], np.cumsum([n for n, _ in blocks])])
        held = np.concatenate([[0], np.cumsum(count[order])])
        sizes = np.diff(held[first])
        self.q, self.N = q, N
        try:
            self.parts = SB._Cholesky(A[q][:, q], sizes, [c for _, c in blocks]).parts
        except SB._Cholesky.NotDefinite as e:
            raise ValueError(f"body {name!r}: the stiffness is singular ({e})") from e
        except MemoryError as e:
            raise TooLarge(f"body {name!r}: not enough memory for {len(free)} unknowns (about {gb:.1f} GB): use a larger maxh_mm") from e
        # the blocks on the way from the contact nodes to the last block
        isnear = np.zeros(N // 3, dtype=bool)
        isnear[np.asarray(near, dtype=np.int64)] = True
        block = np.repeat(np.arange(len(blocks)), [n for n, _ in blocks])
        on = np.zeros(len(blocks), dtype=bool)
        on[block[isnear[order]]] = True
        for k, u in enumerate(self.up):
            if on[k] and u >= 0:
                on[u] = True
        self.path = [p for p, o in zip(self.parts, on[sizes > 0]) if o]

    @staticmethod
    def _count(G, blocks, count):
        """(numbers in the factor, operations, largest pile of waiting updates, next block of each) from the pattern alone"""
        at = np.concatenate([[0], np.cumsum([n for n, _ in blocks])])
        wait, pile, most, entries, flops, up = {}, 0, 0, 0, 0.0, []
        for k, (n, below) in enumerate(blocks):
            s, e = at[k], at[k + 1]
            col = G.indices[G.indptr[s]:G.indptr[e]]
            kids = [wait.pop(c) for c in below]
            rest = np.unique(np.concatenate([col[col >= e]] + [i[i >= e] for i, _ in kids]))
            a, r = float(count[s:e].sum()), float(count[rest].sum())
            most = max(most, pile + (a + r) ** 2)
            pile += r * r - sum(m for _, m in kids)
            wait[k] = rest, r * r
            most = max(most, pile)
            entries += a * (a + r)
            flops += a ** 3 / 3 + a * a * r + a * r * r
            up.append(int(np.searchsorted(at, rest[0], side="right") - 1) if len(rest) else -1)
        return entries, flops, most, up

    def solve(self, F, near=False):
        """near: the forces act on the contact nodes only and the answer is wanted there only (it is zero elsewhere)"""
        from scipy.linalg.lapack import dtrtrs
        parts = self.path if near else self.parts
        b = F[self.q]
        for s, e, rest, L, L21 in parts:
            b[s:e] = dtrtrs(L, b[s:e], lower=1)[0].reshape(b[s:e].shape)
            if len(rest):
                b[rest] -= L21 @ b[s:e]
        for s, e, rest, L, L21 in reversed(parts):
            if len(rest):
                b[s:e] -= L21.T @ b[rest]
            b[s:e] = dtrtrs(L, b[s:e], lower=1, trans=1)[0].reshape(b[s:e].shape)
        x = np.zeros_like(F)
        x[self.q] = b
        return x


class Body(SF.Model):
    def __init__(self, name, mesh, E, nu, sy=None):
        super().__init__(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
        from skfem.models.elasticity import lame_parameters
        self.name, self.E, self.nu, self.sy = name, float(E), float(nu), sy
        self.normal_fixes = []
        self.curved, self.straightened = bool(mesh.get("mid")), 0
        self.arcs = {k: q for k, q in (mesh.get("mid") or {}).items()}  # true mid points of curved edges, also of elements that had to stay straight
        if self.curved:
            from skfem import Basis
            self.flat = self.mesh
            self.mesh, self.straightened = CM.curve_mesh(self.mesh, mesh["mid"])
            self.basis = Basis(self.mesh, self.elem, intorder=4)
        self.lam, self.mu = lame_parameters(self.E, self.nu)
        if self.basis.N > MAX_BODY_DOFS:
            raise TooLarge(f"body {name!r} has {self.basis.N} dofs, more than {MAX_BODY_DOFS}: use a coarser maxh with refine_at near the contact")

    def facet_area(self, fac):
        """true area of each facet; the flat triangle's where the facet is flat."""
        flat = self.facet_geometry(fac)[2]
        if not self.curved or not len(fac):
            return flat
        L, W = _tri_rule()
        i = np.repeat(np.arange(len(fac)), len(W))
        return flat * np.bincount(i, np.tile(W, len(fac)) * self.on_facets(fac, i, np.tile(L, (len(fac), 1)))[2])

    def area(self, fac):
        return float(self.facet_area(fac).sum())

    def bulge(self, fac):
        """how far the mid-side nodes of edges 01, 12, 20 sit off the chord: (n, 3, 3)."""
        six, X = self.facet_nodes(fac), self.basis.doflocs[:, ::3].T
        return X[six[:, 3:]] - 0.5 * (X[six[:, :3]] + X[six[:, [1, 2, 0]]])

    def on_facets(self, fac, i, L):
        """points at barycentric coordinates L of facets fac[i], on the curved surface: (position, outward unit normal, true area per flat area)."""
        P, n, A = self.facet_geometry(fac)
        x = np.einsum("qk,qkd->qd", L, P[i])
        if not self.curved:
            return x, n[i], np.ones(len(x))
        o = self.bulge(fac)[i]
        a, b, c = L[:, :1], L[:, 1:2], L[:, 2:]
        x = x + 4 * (a * b * o[:, 0] + b * c * o[:, 1] + c * a * o[:, 2])
        d1 = P[i, 1] - P[i, 0] + 4 * ((a - b) * o[:, 0] + c * o[:, 1] - c * o[:, 2])
        d2 = P[i, 2] - P[i, 0] + 4 * (-b * o[:, 0] + b * o[:, 1] + (a - c) * o[:, 2])
        m = np.cross(d1, d2)
        s = np.linalg.norm(m, axis=1)
        m /= np.where(np.sum(m * n[i], axis=1) < 0, -s, s)[:, None]
        bent = np.any(o != 0, axis=(1, 2))
        return x, np.where(bent[:, None], m, n[i]), np.where(bent, s / (2 * A[i]), 1.0)

    def meet(self, fac, i, L, x, n):
        """where the lines x + t n meet the curved facets fac[i], from the first guess L: (barycentric coordinates, t). They may end a little outside
        a facet: its curved edge is not the chord the facets were cut with."""
        P, nf, _ = self.facet_geometry(fac)
        o = self.bulge(fac)[i] if self.curved else np.zeros((len(L), 3, 3))
        for _ in range(8):
            a, b, c = L[:, :1], L[:, 1:2], L[:, 2:]
            y = x - 4 * (a * b * o[:, 0] + b * c * o[:, 1] + c * a * o[:, 2])
            t = np.sum((P[i, 0] - y) * nf[i], axis=1) / np.sum(n * nf[i], axis=1)
            d, e1, e2 = y + t[:, None] * n - P[i, 0], P[i, 1] - P[i, 0], P[i, 2] - P[i, 0]
            g11, g12, g22 = np.sum(e1 * e1, axis=1), np.sum(e1 * e2, axis=1), np.sum(e2 * e2, axis=1)
            r1, r2, det = np.sum(d * e1, axis=1), np.sum(d * e2, axis=1), g11 * g22 - g12 * g12
            u, v = (g22 * r1 - g12 * r2) / det, (g11 * r2 - g12 * r1) / det
            L = np.stack([1 - u - v, u, v], -1)
        return L, t

    def write(self, out, name="solid_fea"):
        """as solid_fea, on the corner nodes (the viewer files hold straight-sided tets)."""
        self.nodal_stress()
        keep = self.mesh
        self.mesh = self.flat if self.curved else keep
        try:
            return super().write(out, name=name)
        finally:
            self.mesh = keep

    def fix(self, select, dofs="xyz", on="faces", value_mm=0.0):
        """as solid_fea, plus value_mm, plus dofs="n": no motion normal to the selected flat face, at any angle (a symmetry plane)."""
        if dofs == "n":
            fac = self.facets(select)
            if len(fac) == 0:
                raise ValueError(f"body {self.name!r}: fix selector {select!r} picked no boundary faces")
            n = self.facet_geometry(fac)[1]
            if np.abs(n - n[0]).max() > 1e-6:
                raise ValueError(f"body {self.name!r}: dofs 'n' needs one flat face")
            nodes = np.unique(self.facet_nodes(fac))
            self.normal_fixes.append((nodes, n[0]))
            return len(nodes)
        keep, self.fixed = self.fixed, {}
        try:
            n = super().fix(select, dofs=dofs, on=on)
            new = self.fixed
        finally:
            self.fixed = keep
        v = np.broadcast_to(np.asarray(value_mm, float), (3,))
        for i in new:
            if i in keep and keep[i] != v[i % 3]:
                raise ValueError(f"body {self.name!r}: two fixes give one node different displacements")
            keep[i] = float(v[i % 3])
        return n

    def _frames(self):
        """node frames Q (orthogonal, 3x3 blocks) in which every fix is a plain zeroed dof, and the fixed dofs and values in those frames."""
        N = self.basis.N
        D = np.array(sorted(self.fixed), dtype=np.int64)
        v = np.array([self.fixed[int(i)] for i in D])
        if not self.normal_fixes:
            return sp.identity(N, format="csr"), D, v
        rows = {}
        for nodes, n in self.normal_fixes:
            for k in nodes:
                rows.setdefault(int(k), []).append((n, 0.0))
        plain = ~np.isin(D // 3, list(rows))
        for i, x in zip(D[~plain], v[~plain]):
            rows[int(i) // 3].append((np.eye(3)[i % 3], x))
        D, v = list(D[plain]), list(v[plain])
        I, J, X = [], [], []
        for k, rw in rows.items():
            A, b = np.array([r[0] for r in rw]), np.array([r[1] for r in rw])
            _, sv, Vt = np.linalg.svd(A)
            r = int(np.sum(sv > 1e-9))
            val = Vt[:r] @ np.linalg.lstsq(A, b, rcond=None)[0]
            if np.abs(A @ (Vt[:r].T @ val) - b).max() > 1e-9 * (1 + np.abs(b).max()):
                raise ValueError(f"body {self.name!r}: fixes at one node contradict each other")
            D += [3 * k + c for c in range(r)]
            v += list(val)
            for c in range(3):
                for g in range(3):
                    I.append(3 * k + g)
                    J.append(3 * k + c)
                    X.append(Vt[c, g])
        rest = np.setdiff1d(np.arange(N // 3), list(rows))
        d = (3 * rest[:, None] + np.arange(3)).ravel()
        Q = sp.csr_matrix((np.concatenate([X, np.ones(len(d))]), (np.concatenate([I, d]), np.concatenate([J, d]))), shape=(N, N))
        o = np.argsort(D)
        return Q, np.array(D, dtype=np.int64)[o], np.array(v)[o]

    near, spent = (), 0.0  # contact nodes, and GB already in the factors of other bodies: see _Factor

    def prepare(self):
        """stiffness, rigid modes the fixes leave free, pins that make K invertible, factorisation."""
        from skfem.models.elasticity import linear_elasticity
        K = self.K = linear_elasticity(self.lam, self.mu).assemble(self.basis).tocsr()
        N = self.basis.N
        self.Q, self.D, v = self._frames()
        X = self.basis.doflocs
        self.center = self.mesh.p.mean(axis=1)
        xr = (X - self.center[:, None]) / self.scale
        comp = np.arange(N) % 3
        R = np.zeros((N, 6))
        for c in range(3):
            R[comp == c, c] = 1.0
        for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
            R[comp == a, 3 + k] = -xr[b, comp == a]
            R[comp == b, 3 + k] = xr[a, comp == b]
        R = self.Q.T @ R
        fixed = np.zeros(N, dtype=bool)
        fixed[self.D] = True
        if len(self.D):
            w, V = np.linalg.eigh(R[self.D].T @ R[self.D])
            R = R @ V[:, w < 1e-12 * max(w.max(), 1.0)]
            R[self.D] = 0.0
        self.is_fixed = fixed.copy()
        if R.shape[1]:
            from scipy.linalg import qr
            fixed[qr(R.T, mode="economic", pivoting=True)[2][: R.shape[1]]] = True  # statically determinate pins: their reactions are zero in balance
        self.R = self.Q @ R
        self._factor = _Factor((self.Q.T @ K @ self.Q).tocsr(), np.nonzero(~fixed)[0], X, self.near, self.name, self.spent)
        ud = np.zeros(N)
        ud[self.D] = v
        self.ud = self.Q @ ud
        self.fd = -(K @ self.ud)

    def kplus(self, F, near=False):
        """displacement under load F with the fixed dofs and the pins held at zero; near: see _Factor.solve."""
        return self.Q @ self._factor.solve(self.Q.T @ F, near)

    def facet_nodes(self, fac):
        """6 scalar P2 node numbers (dof // 3) per facet: corners, then mid-sides of edges 01, 12, 20."""
        m = self.mesh
        v = m.facets[:, fac]
        nv = m.nvertices
        key = np.sort(m.edges, axis=0)
        code = key[0].astype(np.int64) * nv + key[1]
        order = np.argsort(code)
        out = [v[0], v[1], v[2]]
        for a, b in ((0, 1), (1, 2), (2, 0)):
            e = np.sort(v[[a, b]], axis=0)
            out.append(self.basis.edge_dofs[0, order[np.searchsorted(code[order], e[0].astype(np.int64) * nv + e[1])]] // 3)
        return np.array(out).T

    def facet_geometry(self, fac):
        """corner coordinates (n, 3, 3), outward unit normals (n, 3), areas."""
        m = self.mesh
        P = m.p[:, m.facets[:, fac]].transpose(2, 1, 0)
        c = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        a = np.linalg.norm(c, axis=1)
        n = c / a[:, None]
        inside = m.p[:, m.t[:, m.f2t[0, fac]]].mean(axis=1).T
        n[np.sum(n * (P.mean(axis=1) - inside), axis=1) < 0] *= -1
        return P, n, 0.5 * a


# ---------------------------------------------------------------- exact surfaces
def _round(desc):
    """(closest-axis-point function, radius) of {"sphere": {...}} or {"cylinder": {...}}."""
    if "sphere" in desc:
        c, r = np.asarray(desc["sphere"]["center"], float), float(desc["sphere"]["radius"])
        return (lambda x: np.broadcast_to(c, x.shape)), r
    if "cylinder" in desc:
        d = desc["cylinder"]
        p, a, r = np.asarray(d["point"], float), np.asarray(d["axis"], float), float(d["radius"])
        a = a / np.linalg.norm(a)
        return (lambda x: p + ((x - p) @ a)[:, None] * a), r
    raise ValueError(f"surface needs sphere or cylinder: {desc!r}")


def _exact(desc, x, nf):
    """facet points x with outward facet normals nf: (distance along the outward normal from x to the exact surface, exact outward normal)."""
    foot, r = _round(desc)
    d = x - foot(x)
    rho = np.linalg.norm(d, axis=1)
    er = d / rho[:, None]
    s = np.where(np.sum(er * nf, axis=1) >= 0, 1.0, -1.0)  # +1 ball or shaft, -1 socket or bore
    return s * (r - rho), s[:, None] * er


def _check_surface(desc, body, fac, who):
    foot, r = _round(desc)
    x = body.mesh.p[:, np.unique(body.mesh.facets[:, fac])].T
    off = np.abs(np.linalg.norm(x - foot(x), axis=1) - r).max()
    if off > 1e-3 * r:
        raise ValueError(f"{who}: mesh corners sit up to {off:.4g} mm off the stated surface (radius {r:g} mm)")


def _rigid_gap(rg, x):
    """gap from points x to a rigid counter-surface and the direction from x to it."""
    if "plane" in rg:
        p, n = np.asarray(rg["plane"]["point"], float), np.asarray(rg["plane"]["normal"], float)
        n = n / np.linalg.norm(n)
        return (x - p) @ n, np.broadcast_to(-n, x.shape)
    foot, r = _round(rg)
    d = x - foot(x)
    rho = np.maximum(np.linalg.norm(d, axis=1), 1e-300)
    if rg.get("inside"):
        return r - rho, d / rho[:, None]
    return rho - r, -d / rho[:, None]


# ---------------------------------------------------------------- mortar integration
# 6-point, degree-4 triangle rule (Dunavant 1985, as in scikit-fem's get_quadrature for RefTri, intorder 4)
def _tri_rule():
    from skfem.quadrature import get_quadrature
    from skfem.refdom import RefTri
    X, W = get_quadrature(RefTri, 4)
    return np.stack([1 - X[0] - X[1], X[0], X[1]], -1), W * 2


def _check_rule():
    """the integration rule plus the three triangle corners at zero weight: corners are where overlap is largest, so they are checked too."""
    L, W = _tri_rule()
    return np.vstack([L, np.eye(3)]), np.concatenate([W, np.zeros(3)])


def _p2(L):
    a, b, c = L[:, 0], L[:, 1], L[:, 2]
    return np.stack([a * (2 * a - 1), b * (2 * b - 1), c * (2 * c - 1), 4 * a * b, 4 * b * c, 4 * c * a], -1)


def _clip(poly, tri):
    """Sutherland-Hodgman: convex polygon `poly` cut by the counter-clockwise triangle `tri` (lists of (x, y))."""
    for k in range(3):
        ax, ay = tri[k]
        bx, by = tri[(k + 1) % 3]
        ex, ey = bx - ax, by - ay
        out = []
        d = [ex * (y - ay) - ey * (x - ax) for x, y in poly]
        for i, (x, y) in enumerate(poly):
            j = i - 1
            if (d[i] >= 0) != (d[j] >= 0):
                s = d[j] / (d[j] - d[i])
                xj, yj = poly[j]
                out.append((xj + s * (x - xj), yj + s * (y - yj)))
            if d[i] >= 0:
                out.append((x, y))
        poly = out
        if len(poly) < 3:
            return []
    return poly


def _bary(T, q):
    """barycentric coordinates of 2D points q (n, 2) in triangles T (n, 3, 2)."""
    e1, e2, d = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0], q - T[:, 0]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    b = (d[:, 0] * e2[:, 1] - d[:, 1] * e2[:, 0]) / det
    c = (e1[:, 0] * d[:, 1] - e1[:, 1] * d[:, 0]) / det
    return np.stack([1 - b - c, b, c], -1)


class Pair:
    """one contact pair: quadrature points, gap, and the sparse operators on slave and master displacement."""

    def __init__(self, spec, bodies, name):
        self.spec, self.name = spec, name
        self.mu = float(spec.get("friction", 0.0))
        if not 0 <= self.mu <= MAX_FRICTION:
            raise ValueError(f"contact {name!r}: friction must be from 0 to {MAX_FRICTION:g}; {self.mu:g} is not a friction coefficient (is it in percent?)")
        self.rigid = spec.get("rigid")
        A = self._side(spec, bodies, "a")
        if self.rigid is not None:
            S, M = A, None
        else:
            B = self._side(spec, bodies, "b")
            if A[0] is B[0]:
                raise ValueError(f"contact {name!r}: a and b are the same body (self-contact is not supported)")
            pick = spec.get("slave")
            if pick not in (None, "a", "b"):
                raise ValueError(f"contact {name!r}: slave must be 'a' or 'b'")
            if pick is None:
                aa, ab = A[0].area(A[1]), B[0].area(B[1])
                pick = ("a" if aa < ab else "b") if abs(aa - ab) > 0.02 * max(aa, ab) else ("a" if aa / len(A[1]) <= ab / len(B[1]) else "b")
            S, M = (A, B) if pick == "a" else (B, A)
            self.slave_side = pick
        self.S, self.M = S[0], (M[0] if M else None)
        self._integrate(S, M)

    def _side(self, spec, bodies, s):
        if spec.get(s) not in bodies:
            raise ValueError(f"contact {self.name!r}: {s} = {spec.get(s)!r} is not a body")
        if f"select_{s}" not in spec and "_facets" not in spec:
            raise ValueError(f"contact {self.name!r} needs select_{s}")
        b = bodies[spec[s]]
        fac = spec["_facets"][s] if "_facets" in spec else b.facets(spec[f"select_{s}"])
        if len(fac) == 0:
            raise ValueError(f"contact {self.name!r}: select_{s} picked no boundary faces on body {b.name!r}")
        surf = spec.get(f"surface_{s}")
        if surf:
            _check_surface(surf, b, fac, f"contact {self.name!r} surface_{s}")
        return b, fac, surf

    def _integrate(self, S, M):
        sb, sf, ssurf = S
        Ps, ns, As = sb.facet_geometry(sf)
        self.search = float(self.spec.get("search_mm") or 0.05 * max(sb.scale, M[0].scale if M else 0.0))
        L0, W = _check_rule()
        self.npt = len(W)
        if M is None:
            fi = np.repeat(np.arange(len(sf)), len(W))
            Ls = np.tile(L0, (len(sf), 1))
            w = (As[:, None] * W).ravel()
            x, out, J = sb.on_facets(sf, fi, Ls)
            g, n = _rigid_gap(self.rigid, x)
            ok = (np.abs(g) <= self.search) & (np.sum(n * out, axis=1) > 0.1)
            Lm = None
        else:
            fi, mi, Ls, Lm, w, g = self._segments(Ps, ns, M[0], M[1], L0, W)
            x, out, J = sb.on_facets(sf, fi, Ls)
            n = out
            if len(w) and (sb.curved or M[0].curved):  # facets were cut as flat triangles; now measure between the curved ones
                Lm, g = M[0].meet(M[1], mi, Lm, x, n)
            ok = np.abs(g) <= self.search
        flat_w, w = w, w * J
        if len(w) and ssurf:
            d, nx = _exact(ssurf, x, out)
            g = g - d
            if M is not None:
                n = nx
        if len(w) and M is not None and M[2]:
            y, nm, _ = M[0].on_facets(M[1], mi, Lm)
            d, nx = _exact(M[2], y, nm)
            g = g - d
            if not ssurf:
                n = -nx
        if not len(w) or not ok.any():
            raise ValueError(f"contact {self.name!r}: no part of the two surfaces faces the other within search_mm = {self.search:g}")
        fi, Ls, w, x, g, n = fi[ok], Ls[ok], w[ok], x[ok], g[ok], n[ok]
        self.sel = {sb.name: sf}  # everything selected, and per quadrature point the facet it lies on, on each side
        self.qf = {sb.name: sf[fi]}
        self.size = {sb.name: np.sqrt(4 / math.sqrt(3) * As[fi])}  # edge length of an equilateral triangle as large as the facet
        if M is not None:
            self.sel[M[0].name], self.qf[M[0].name] = M[1], M[1][mi[ok]]
            self.size[M[0].name] = np.sqrt(4 / math.sqrt(3) * M[0].facet_geometry(M[1])[2][mi[ok]])
        self.first = self.spec["a"]  # body whose face must stay closed
        self.area_a = (sb if sb.name == self.first else M[0]).area(self.sel[self.first])
        if M is not None:
            cover = np.bincount(fi, flat_w[ok], minlength=len(sf))
            if np.any(cover > As * (1 + 1e-6)):
                raise ValueError(f"contact {self.name!r}: the master selection covers the slave more than once; select only the facing surface")
        g = g + float(self.spec.get("clearance_mm", 0.0))
        sv = sb.mesh.facets[:, sf].T
        self.nodes, j = np.unique(sv[fi], return_inverse=True)
        j = j.reshape(-1, 3)
        nn = len(self.nodes)
        self.w = np.bincount(j.ravel(), (w[:, None] * Ls).ravel(), minlength=nn)
        keep = self.w > 1e-9 * self.w.max()
        remap = np.cumsum(keep) - 1
        self.nodes, self.w = self.nodes[keep], self.w[keep]
        nn = len(self.nodes)
        q = np.repeat(np.arange(len(w)), 3)
        k = keep[j.ravel()]
        self.Phi = sp.csr_matrix((Ls.ravel()[k], (q[k], remap[j.ravel()[k]])), shape=(len(w), nn))  # pressure at quadrature points
        self.qw, self.qx, self.qn, self.qg = w, x, n, g
        self.qh = self.size[sb.name]
        nv = np.unique(np.round(ns[np.unique(fi)], 6), axis=0)
        self.faceted = bool(len(nv) > 3 and not sb.curved and not ssurf and not (M is not None and M[2]))  # a curved face known only by its facets
        # nodal frame for friction
        nav = self.Phi.T @ (w[:, None] * n)
        nav /= np.linalg.norm(nav, axis=1)[:, None]
        e = np.eye(3)[np.argmin(np.abs(nav), axis=1)]
        t1 = np.cross(nav, e)
        t1 /= np.linalg.norm(t1, axis=1)[:, None]
        self.T = (t1, np.cross(nav, t1))
        # relative displacement (master - slave) at quadrature points: one scalar matrix per side
        six = sb.facet_nodes(sf)[fi]
        Nq = lambda six, L, body: sp.csr_matrix((_p2(L).ravel(), (np.repeat(np.arange(len(L)), 6), six.ravel())), shape=(len(L), body.basis.N // 3))  # noqa: E731
        self.Ns = Nq(six, Ls, sb)
        self.Nm = None
        if M is not None:
            self.Nm = Nq(M[0].facet_nodes(M[1])[mi[ok]], Lm[ok], M[0])
        self.move = np.asarray((self.rigid or {}).get("move_mm", (0.0, 0.0, 0.0)), float)
        self.g0 = (self.Phi.T @ (w * g)) / self.w
        self.Dn = self._rows(lambda c: n[:, c], None)
        self.Dt = [self._rows(None, t) for t in self.T] if self.mu > 0 else []
        self.rows0 = [self._offset(n, None)] + [self._offset(None, t) for t in (self.T if self.mu > 0 else ())]

    def _segments(self, Ps, ns, mb, mf, L0, W):
        Pm, nm, _ = mb.facet_geometry(mf)
        out = [[] for _ in range(5)]  # slave facet, master facet, 2D sub-triangle, 2D slave, 2D master + heights
        e1 = Ps[:, 1] - Ps[:, 0]
        e1 /= np.linalg.norm(e1, axis=1)[:, None]
        e2 = np.cross(ns, e1)
        bound_c = Pm.mean(axis=1)
        bound_r = np.linalg.norm(Pm - bound_c[:, None], axis=2).max(axis=1)
        for i in range(len(Ps)):
            c = Ps[i].mean(axis=0)
            r = np.linalg.norm(Ps[i] - c, axis=1).max()
            d = bound_c - c
            h = d @ ns[i]
            near = np.nonzero((np.abs(h) <= self.search + r + bound_r) & (np.sum(d * d, axis=1) - h * h <= (r + bound_r) ** 2) & (nm @ ns[i] < -0.1))[0]
            if len(near) == 0:
                continue
            B = np.stack([e1[i], e2[i]], -1)
            S2 = (Ps[i] - Ps[i, 0]) @ B
            M2 = (Pm[near] - Ps[i, 0]) @ B
            z = (Pm[near] - Ps[i, 0]) @ ns[i]
            s2 = [tuple(v) for v in S2.tolist()]
            if (S2[1, 0] - S2[0, 0]) * (S2[2, 1] - S2[0, 1]) - (S2[1, 1] - S2[0, 1]) * (S2[2, 0] - S2[0, 0]) < 0:
                s2 = s2[::-1]
            box = np.all((M2.min(axis=1) < S2.max(axis=0)) & (M2.max(axis=1) > S2.min(axis=0)), axis=1)
            for k in np.nonzero(box)[0]:
                poly = _clip([tuple(v) for v in M2[k].tolist()], s2)
                for a in range(1, len(poly) - 1):
                    out[0].append(i)
                    out[1].append(near[k])
                    out[2].append((poly[0], poly[a], poly[a + 1]))
                    out[3].append(S2)
                    out[4].append(np.column_stack([M2[k], z[k]]))
        if not out[0]:
            return (np.zeros(0, int),) * 2 + (np.zeros((0, 3)),) * 2 + (np.zeros(0),) * 2
        fi, mi = np.array(out[0]), np.array(out[1])
        T, S2, M3 = np.array(out[2], float), np.array(out[3]), np.array(out[4])
        a, b = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
        area = 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
        ok = area > 1e-14 * np.ptp(T.reshape(-1, 2)) ** 2
        fi, mi, T, S2, M3, area = fi[ok], mi[ok], T[ok], S2[ok], M3[ok], area[ok]
        nq = len(W)
        q = np.einsum("qk,tkd->tqd", L0, T).reshape(-1, 2)
        r = lambda v: np.repeat(v, nq, axis=0)  # noqa: E731
        Ls, Lm = _bary(r(S2), q), _bary(r(M3[:, :, :2]), q)
        return r(fi), r(mi), Ls, Lm, (area[:, None] * W).ravel(), np.sum(Lm * r(M3[:, :, 2]), axis=1)

    def _rows(self, field, nodal):
        """(slave, master) matrices of the weighted relative displacement along a direction: a field at the quadrature points or a vector per node."""
        res = []
        for N, sgn in ((self.Ns, -1.0), (self.Nm, 1.0)):
            if N is None:
                res.append(None)
                continue
            tot = None
            for c in range(3):
                if field is not None:
                    m = self.Phi.T @ sp.diags(self.qw * field(c)) @ N
                else:
                    m = sp.diags(nodal[:, c]) @ (self.Phi.T @ sp.diags(self.qw) @ N)
                m = m.tocoo()
                m = sp.csr_matrix((sgn * m.data, (m.row, 3 * m.col + c)), shape=(m.shape[0], 3 * m.shape[1]))
                tot = m if tot is None else tot + m
            res.append(tot)
        return res

    def _offset(self, field, nodal):
        """weighted relative displacement from a moving rigid counter-surface."""
        v = field @ self.move if field is not None else None
        return self.Phi.T @ (self.qw * v) if nodal is None else self.w * (nodal @ self.move)


def auto_pairs(bodies, search, settings):
    """contact specs for the facing boundary faces of every two bodies within `search`; the side with the smaller facets there is the slave."""
    from scipy.spatial import cKDTree
    out, names = [], list(bodies)
    geo = {}
    for bn, b in bodies.items():
        P, n, a = b.facet_geometry(b.bfacets)
        c = P.mean(axis=1)
        geo[bn] = (c, n, a, float(np.linalg.norm(P - c[:, None], axis=2).max()), cKDTree(c))
    for i, na in enumerate(names):
        for nb in names[i + 1:]:
            A, B = geo[na], geo[nb]
            lim = float(search or 0.05 * max(bodies[na].scale, bodies[nb].scale))
            near = A[4].query_ball_tree(B[4], lim + A[3] + B[3])
            sa, sb = np.zeros(len(A[0]), dtype=bool), np.zeros(len(B[0]), dtype=bool)
            for k, c in enumerate(near):
                hit = np.array(c, dtype=np.int64)
                hit = hit[B[1][hit] @ A[1][k] < -0.3] if len(hit) else hit
                sa[k] = len(hit) > 0
                sb[hit] = True
            if not sa.any():
                continue
            spec = {**settings, "a": na, "b": nb, "name": f"{na}-{nb}", "search_mm": lim, "slave": "a" if A[2][sa].mean() <= B[2][sb].mean() else "b",
                    "_facets": {"a": bodies[na].bfacets[sa], "b": bodies[nb].bfacets[sb]}}
            try:
                out.append(Pair(spec, bodies, spec["name"]))
            except ValueError as e:
                if "no part of the two surfaces" not in str(e):  # near each other, but never face to face: not a pair
                    raise
    if not out:
        raise ValueError("contacts \"auto\" found no facing surfaces; raise search_mm or list the contacts")
    return out


# ---------------------------------------------------------------- where did the bodies end up
def _depth(x, V, tri, body):
    """depth of points x inside the closed triangle surface (V, tri) of a body; 0 outside. Inside = winding number above 1/2."""
    out = np.zeros(len(x))
    used = np.unique(tri)
    lo, hi = V[used].min(axis=0), V[used].max(axis=0)
    near = np.nonzero(np.all((x > lo) & (x < hi), axis=1))[0]
    if not len(near):
        return out
    P = V[tri]
    X = body.basis.doflocs[:, ::3].T
    flip = np.sum(np.cross(X[tri[:, 1]] - X[tri[:, 0]], X[tri[:, 2]] - X[tri[:, 0]]) * np.repeat(body.facet_geometry(body.bfacets)[1], 4, axis=0), axis=1) < 0
    P[flip] = P[flip][:, [0, 2, 1]]
    for s in range(0, len(near), 200):
        k = near[s: s + 200]
        a, b, c = (P[None, :, i] - x[k][:, None] for i in range(3))
        la, lb, lc = (np.linalg.norm(v, axis=2) for v in (a, b, c))
        num = np.sum(a * np.cross(b, c), axis=2)
        den = la * lb * lc + np.sum(a * b, axis=2) * lc + np.sum(b * c, axis=2) * la + np.sum(c * a, axis=2) * lb
        inside = np.sum(2 * np.arctan2(num, den), axis=1) > 2 * math.pi
        for i in k[inside]:
            out[i] = _distance(x[i], P)
    return out


def _distance(x, P):
    """distance from a point to a set of triangles (n, 3, 3)."""
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None]
    h = np.sum((x - P[:, 0]) * n, axis=1)
    q = x - h[:, None] * n
    within = np.ones(len(P), dtype=bool)
    best = np.inf
    for i in range(3):
        a, e = P[:, i], P[:, (i + 1) % 3] - P[:, i]
        within &= np.sum(np.cross(e, q - a) * n, axis=1) >= 0
        t = np.clip(np.sum((x - a) * e, axis=1) / np.sum(e * e, axis=1), 0, 1)
        best = min(best, float(np.linalg.norm(x - a - t[:, None] * e, axis=1).min()))
    return min(best, float(np.abs(h[within]).min())) if within.any() else best


# ---------------------------------------------------------------- edges of a contact face
def _convex_edges(b, sel):
    """outward corners and roundings along the boundary of the facets sel of body b, one entry per mesh edge: middle, direction, direction into the face, face normal, radius."""
    F = b.mesh.facets
    near = b.bfacets[np.isin(F[:, b.bfacets], np.unique(F[:, sel])).sum(axis=0) >= 2]
    v = F[:, near].T
    ed = np.sort(v[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    o = np.lexsort((ed[:, 1], ed[:, 0]))
    two = np.nonzero(np.all(ed[o[1:]] == ed[o[:-1]], axis=1))[0]
    if not len(two):
        return []
    sides = np.stack([o[two], o[two + 1]], 1)  # numbers 3 f + k: facet, and which of its edges
    i, k = sides // 3, sides % 3
    mid, opp = np.array([[0.5, 0.5, 0], [0, 0.5, 0.5], [0.5, 0, 0.5]]), np.array([[0, 0, 1.0], [1.0, 0, 0], [0, 1.0, 0]])
    at = lambda L: [b.on_facets(near, i[:, c], L[k[:, c]])[:2] for c in (0, 1)]  # noqa: E731
    (x, n0), (_, n1) = at(mid)
    (y0, m0), (y1, m1) = at(opp)
    turn = lambda a, c: np.arccos(np.clip(np.sum(a * c, axis=1), -1, 1))  # noqa: E731
    jump, N, Y, M = turn(n0, n1), (n0, n1), (y0, y1), (m0, m1)
    bend = [turn(N[c], M[c]) / np.maximum(np.linalg.norm(Y[c] - x, axis=1), 1e-300) for c in (0, 1)]  # curvature of each facet across the edge
    P = b.mesh.p.T[ed[o[two]]]

    def arc(f):
        """smallest radius of the circles through the ends and the true middle of the edges of boundary facet f, and half the angle the facet spans"""
        best = (math.inf, 0.0)
        for a, c in ((0, 1), (1, 2), (0, 2)):
            g = tuple(sorted((int(v[f, a]), int(v[f, c]))))
            if g in b.arcs:
                A, B = b.mesh.p[:, g[0]], b.mesh.p[:, g[1]]
                l2, h = 0.25 * ((B - A) @ (B - A)), np.linalg.norm(b.arcs[g] - 0.5 * (A + B))
                best = min(best, ((l2 + h * h) / (2 * h), 2 * math.atan2(h, math.sqrt(l2))))
        return best
    length = np.linalg.norm(P[:, 1] - P[:, 0], axis=1)
    inside, out = np.isin(near, sel), []
    for c in (0, 1):  # seen from the facet c, which lies on the contact face
        d = 1 - c
        convex = np.sum((Y[d] - x) * N[c], axis=1) < 0
        for e in np.nonzero(inside[i[:, c]] & convex)[0]:
            (R, half), (own, _) = arc(i[e, d]), arc(i[e, c])
            R, own = min(R, 1 / max(bend[d][e], 1e-300)), min(own, 1 / max(bend[c][e], 1e-300))
            if not b.curved and 0.05 < jump[e] <= SHARP_TURN:  # an STL or a given mesh: a rounding is known only by the turns between its flat facets
                R = float(np.linalg.norm(Y[d][e] - x[e]) / jump[e])
            round_ = jump[e] <= SHARP_TURN or (half > 0 and abs(jump[e] - half) < 0.3 * half)  # a rounding meshed with flat facets turns by half its angle
            if round_ and not (R < b.scale and R < own / 3):
                continue  # flat, or already on the rounding
            t = (P[e, 1] - P[e, 0]) / length[e]
            m = np.cross(N[c][e], t)
            m *= np.sign(m @ (Y[c][e] - x[e])) or 1.0
            out.append({"at": x[e], "along": t, "inward": m, "normal": N[c][e], "length": float(length[e]), "facet": float(np.linalg.norm(Y[c][e] - x[e])),
                        "sharp": not round_, "radius": float(R) if round_ else 0.0, "ends": ed[o[two]][e], "beside": N[d][e], "face": int(near[i[e, c]])})
    return out


def _mirrored(b, e):
    """does the face beside edge e slide in a mirror plane (held square to itself, free along itself)? Then the part goes on beyond it, and there is no edge."""
    Q = sp.csr_matrix(b.Q)
    for i in e["ends"]:
        held = b.is_fixed[3 * i: 3 * i + 3]
        D = Q[3 * i: 3 * i + 3, 3 * i: 3 * i + 3].toarray()[:, held]
        if held.all() or np.linalg.norm(D.T @ e["beside"]) < 0.9999:
            return False
    return True


def _edge_peak(p, e, radius):
    """(peak pressure, von Mises peak, width of the zone that carries it) at the edge e of pair p, rounded by `radius`. The pressure beside a sharp edge goes as
    K / sqrt(s), so a strip w carries 2 K sqrt(w); with that K the edge of a punch on a half-plane has the peak 1.074 (K^2 E* / R)^(1/3) (Truelove, Hills and Blades
    2023, equation 8; zone from equation 5). Two elastic bodies have a weaker edge than that, so this is on the safe side (docs/benchmarks/solid_contact.md)."""
    K = 0.5 * e["pressure"] * math.sqrt(e["strip"])
    Es = 1 / sum((1 - b.nu ** 2) / b.E for b in (p.S, p.M) if b is not None)
    top = EDGE_LAW * (K * K * Es / radius) ** (1 / 3)
    return top, EDGE_VON_MISES * top, (1.5 * math.pi * K * radius / Es) ** (2 / 3)


def _off_line(X, at, along, half):
    """distance of points X from the piece of line at +- half * along."""
    v = X - at
    return np.linalg.norm(v - np.clip(v @ along, -half, half)[:, None] * along, axis=1)


def _dent_zone(K, sy):
    """how far yielding reaches from a sharp contact edge, mm. Beside a frictionless edge with pressure K / sqrt(s) the stress field is that of a crack pressed shut, stress
    intensity K sqrt(2 pi). Its plane-strain von Mises stress reaches sy up to 0.83 (K / sy)^2 away (nu 0.3, straight into the material), and the load
    that yielding sheds doubles that (Irwin's estimate): 1.66 (K / sy)^2. A rounded edge or a punch of finite stiffness yields less."""
    return DENT_ZONE * (K / sy) ** 2


def _section(b, x, n, m, tilts, deep=1):
    """least thickness of body b at the surface point x (outward normal n there), along rays into it tilted by these angles towards m; 0 if none of them is inside."""
    X, best = b.mesh.p.T[b.mesh.facets[:, b.bfacets]], math.inf  # (3, facets, 3)
    off = 1e-3 * float(np.linalg.norm(np.ptp(X.reshape(-1, 3), axis=0)))
    e1, e2 = X[1] - X[0], X[2] - X[0]
    for a in tilts:
        d = -math.cos(a) * n + math.sin(a) * m
        o = x - deep * off * n + 0.618 * deep * off * m + 0.0137 * off * np.cross(n, m)
        h = np.cross(d, e2)
        det = np.sum(e1 * h, axis=1)
        ok = np.abs(det) > 1e-12 * np.abs(det).max()
        q, det = o - X[0], np.where(ok, det, 1.0)
        u, r = np.sum(q * h, axis=1) / det, np.cross(q, e1)
        v, t = r @ d / det, np.sum(e2 * r, axis=1) / det
        t = np.sort(t[ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)])
        if len(t) % 2:  # an even count: the ray starts outside
            best = min(best, float(t[0]) + deep * off)
    if best < math.inf:
        return best
    return _section(b, x, n, m, tilts, 3 * deep) if deep < 9 else 0.0  # flat facets lie up to this far inside a curved face: start deeper


# ---------------------------------------------------------------- the contact system
class ContactModel:
    """bodies + pairs; solve() gives displacement, pressure, and the optimality (KKT) and force-balance figures."""

    def __init__(self, bodies, pairs):
        self.bodies, self.pairs = bodies, pairs
        self.names = list(bodies)
        self.off = np.cumsum([0] + [len(p.nodes) for p in pairs])
        self.n = int(self.off[-1])
        self.blocks = ["n"] + (["t1", "t2"] if any(p.mu > 0 for p in pairs) else [])
        self.w = np.concatenate([p.w for p in pairs])
        self.mu = np.concatenate([np.full(len(p.nodes), p.mu) for p in pairs])
        nb = len(self.blocks)
        self.B = {}
        for bn, b in bodies.items():
            rows = []
            for k in range(nb):
                for p in pairs:
                    D = p.Dn if k == 0 else (p.Dt[k - 1] if p.mu > 0 else (None, None))
                    m = D[0] if p.S is b else (D[1] if p.M is b else None)
                    rows.append(m if m is not None else sp.csr_matrix((len(p.nodes), b.basis.N)))
            self.B[bn] = sp.vstack(rows).tocsr()
        self.gq = np.zeros(nb * self.n)  # constant part of the weighted gap and slip: initial gap, then motion of rigid counter-surfaces (scaled by load)
        self.gmove = np.zeros(nb * self.n)
        self.gq[: self.n] = self.w * np.concatenate([p.g0 for p in pairs])
        for k in range(nb):
            self.gmove[k * self.n: (k + 1) * self.n] = np.concatenate([p.rows0[k] if k < len(p.rows0) else np.zeros(len(p.nodes)) for p in pairs])
        spent = 0.0  # GB in factors so far
        for bn, b in bodies.items():
            b.near, b.spent = np.unique(self.B[bn].indices // 3), spent
            b.prepare()
            spent += 8e-9 * b._factor.entries
        self.mode_off = np.cumsum([0] + [b.R.shape[1] for b in bodies.values()])
        self.G = np.hstack([self.B[bn] @ b.R for bn, b in bodies.items()])
        self.C = np.zeros((nb * self.n, 0))
        self.col = -np.ones(nb * self.n, dtype=np.int64)
        self.u0 = {bn: b.ud + b.kplus(b.f + b.fd) for bn, b in bodies.items()}
        self.h0 = sum(self.B[bn] @ self.u0[bn] for bn in bodies) + self.gmove
        self.r0 = np.concatenate([b.R.T @ b.f for b in bodies.values()]) if self.G.shape[1] else np.zeros(0)
        E = max(b.E for b in bodies.values())
        L = max(b.scale for b in bodies.values())
        self.k0 = 1e-3 * E * L
        self.cs = E / L  # only weighs "gap" against "pressure" in the switching test; the converged answer does not depend on it

    def _columns(self, idx):
        new = idx[self.col[idx] < 0]
        if not len(new):
            return
        add = np.zeros((self.C.shape[0], len(new)))
        for s in range(0, len(new), 64):
            j = new[s: s + 64]
            for bn, b in self.bodies.items():
                F = self.B[bn][j].T.toarray()
                if F.any():
                    add[:, s: s + len(j)] += self.B[bn] @ b.kplus(F, near=True)
        self.col[new] = self.C.shape[1] + np.arange(len(new))
        self.C = np.hstack([self.C, add])

    def _Csub(self, rows, cols):
        return self.C[np.ix_(rows, self.col[cols])]

    def _held(self, A):
        """orthonormal split of the rigid modes into those the constraints A resist and those they do not."""
        k = self.G.shape[1]
        if k == 0:
            return np.zeros((0, 0)), np.zeros((0, 0))
        g = self.G[A] / self.w[A % self.n][:, None]
        if len(A) == 0:
            return np.zeros((k, 0)), np.eye(k)
        _, s, Vt = np.linalg.svd(g, full_matrices=True)
        r = int(np.sum(s > 1e-8 * max(s[0], 1e-300) * max(g.shape)))
        return Vt[:r].T, Vt[r:].T

    def _start(self):
        """nodes that are (nearly) touching first: closed or the smallest gaps of each pair."""
        act = []
        for p, o in zip(self.pairs, self.off):
            g = (self.gq[o: o + len(p.nodes)] + self.h0[o: o + len(p.nodes)]) / p.w if not len(self.r0) else p.g0
            k = min(len(g), max(12, len(g) // 50))
            lim = max(np.partition(g, k - 1)[k - 1], g.min() + 1e-9 * self.pairs[0].S.scale)
            act.append(o + np.nonzero(g <= lim)[0])
        return np.concatenate(act)

    def solve(self, load_steps=None):
        friction = len(self.blocks) > 1
        steps = int(load_steps or (8 if friction else 1)) if friction else 1
        n, nk = self.n, self.G.shape[1]
        p = np.zeros(len(self.blocks) * n)
        al = np.zeros(nk)
        h_prev = np.zeros(len(p))
        act = np.zeros(n, dtype=bool)
        act[self._start()] = True
        self.iterations = 0
        conv = True

        def run(lf, k, p, al, act, fr=friction):
            for c in (1.0, 0.1, 0.01) if fr else (1.0,):  # the switching weight changes the path, never the converged answer
                res = self._newton(lf, k, p, al, act, h_prev, self.cs * c, fr)
                if res[-1]:
                    break
            return res
        self.start_springs = 0
        for st in range(1, steps + 1):
            lf = st / steps
            if nk and st == 1:
                for fr in (False, True) if friction else (False,):  # with friction: close the gaps without it first; if that leads nowhere, with it
                    guess = self._close_gaps(run, lf, p, al, act, fr)
                    if friction and not fr:  # free travel before the parts touch is not sliding: count slip from there. Found with next to no load
                        t = self._close_gaps(run, FREE_TRAVEL_LOAD * lf, p, al, act, False)
                        travel = [self.G @ x[1] for x in (t, guess)]
                        if t[-1] and guess[-1] and np.abs(travel[0][:n] / self.w).max() > FREE_TRAVEL * np.abs(travel[1][:n] / self.w).max():
                            h_prev[n:] = travel[0][n:]
                    res = run(lf, 0.0, *guess[:3]) if friction and not fr else guess
                    if res[-1] and self._held_by(res[2], lf, friction):
                        break
                p, al, act, h, conv = res
            else:
                p, al, act, h, conv = run(lf, 0.0, p, al, act)
            if not conv:
                break
            h_prev = h
        self.load_steps, self.converged = steps, bool(conv)
        self.p, self.alpha, self.active = p, al, act
        self._recover()
        return self

    def _close_gaps(self, run, lf, p, al, act, fr):
        """the state at load factor lf with no spring, found from one with a spring. A body that starts clear of its support has to travel first, and a spring may
        stop it short: soften the spring until the contacts that close hold the load by themselves. Given up when a body has gone further than was searched."""
        reach = max(p.search for p in self.pairs)
        for j in range(START_SPRINGS):
            self.start_springs += 1
            p, al, act, h, conv = run(lf, self.k0 * START_SOFTER ** j, p, al, act, fr)
            gone = float(np.abs(self.G @ al / np.tile(self.w, len(self.blocks)))[: len(p) if fr else self.n].max())
            last = gone > reach or j == START_SPRINGS - 1 or (fr and not conv)
            if last or self._held_by(act, lf, fr):
                res = run(lf, 0.0, p, al, act, fr)
                if last or (res[-1] and self._held_by(res[2], lf, fr)):
                    break
        return res

    def _held_by(self, act, lf, fr):
        """do the closed nodes, by themselves, resist every direction the loads push a body in? Without fr: every direction that pressure alone could resist."""
        def rows(a):
            return np.concatenate([a] + [k * self.n + a[self.mu[a] > 0] for k in range(1, len(self.blocks) if fr else 1)])
        Z, H = self._held(rows(np.nonzero(act)[0]))[1], self._held(rows(np.arange(self.n)))[0]
        drive = H @ (H.T @ (lf * self.r0))
        return float(np.abs(Z @ (Z.T @ drive)).max(initial=0.0)) <= KKT_TOL * lf * max(max(np.abs(b.f).sum() for b in self.bodies.values()), 1e-300)

    def _newton(self, lf, k, p, al, act, h_prev, c, fr):
        """primal-dual active set / semismooth Newton at load factor lf with start-up spring k on the rigid modes; fr: with friction."""
        n, nk = self.n, self.G.shape[1]
        seen = {}
        single = False
        gconst = self.gq + lf * self.h0
        q = p.copy()
        slipdir = None
        h = gconst + (self.C @ q[np.nonzero(self.col >= 0)[0][np.argsort(self.col[self.col >= 0])]] if self.C.shape[1] else 0.0) + (self.G @ al if nk else 0.0)
        status = np.zeros(n, dtype=np.int8)  # 0 open, 1 stick, 2 slip
        status[act] = 1 if not fr else 2
        status[act & (self.mu > 0)] = 1
        for it in range(MAX_ITER):
            self.iterations += 1
            a = np.nonzero(status > 0)[0]
            f = np.nonzero((status > 0) & (self.mu > 0))[0] if fr else np.zeros(0, dtype=np.int64)
            cols = np.concatenate([a, n + f, 2 * n + f])
            self._columns(cols)
            m, na, nf = len(cols), len(a), len(f)
            Ca = self._Csub(cols, cols)
            Ga = self.G[cols]
            prox = k0 = k
            if k == 0 and fr and nk:  # a slipping node cannot hold a body still: step the rigid modes with a spring to their LAST value (proximal
                prox, k0 = 1e-2 * self.k0, 0.0  # point), which carries no force once they stop moving, so the converged answer has no spring in it
            H = np.eye(nk) if prox > 0 else self._held(a)[0]
            nh = H.shape[1]
            S = np.zeros((m + nh, m + nh))
            r = np.zeros(m + nh)
            S[:m, :m] = Ca
            S[:m, m:] = Ga @ H
            r[:m] = -gconst[cols]
            r[na: m] += h_prev[cols[na:]] if nf else 0.0  # slip is counted from the previous load step
            if nh:
                S[m:, :m] = H.T @ Ga.T
                S[m:, m:] = -prox * np.eye(nh)
                r[m:] = -lf * (H.T @ self.r0) - (prox - k0) * (H.T @ al)
            if nf:
                slip = np.nonzero(status[f] == 2)[0]
                if len(slip):
                    fi = f[slip]
                    i1, i2 = na + slip, na + nf + slip
                    jn = np.searchsorted(a, fi)
                    w, mu = self.w[fi], self.mu[fi]
                    s = np.stack([h[n + fi] - h_prev[n + fi], h[2 * n + fi] - h_prev[2 * n + fi]]) / w
                    t = np.stack([q[n + fi], q[2 * n + fi]])
                    th = t - c * s
                    nrm = np.maximum(np.linalg.norm(th, axis=0), 1e-300)
                    e = th / nrm
                    lim = mu * np.maximum(q[fi], 0.0)
                    b = np.minimum(lim / nrm, 1.0)
                    # q_t = mu p e(th): Newton on q_t - mu p e - b (I - e e^T) d(q_t - c s) = 0
                    R1, R2 = S[i1].copy(), S[i2].copy()
                    g1, g2 = r[i1].copy(), r[i2].copy()
                    for row, x, (ia, ib) in ((i1, 0, (i1, i2)), (i2, 1, (i2, i1))):
                        y = 1 - x
                        pxx, pxy = b * (1 - e[x] ** 2), -b * e[x] * e[y]
                        Rx, Ry = (R1, R2) if x == 0 else (R2, R1)
                        gx, gy = (g1, g2) if x == 0 else (g2, g1)
                        new = (c * pxx / w)[:, None] * Rx + (c * pxy / w)[:, None] * Ry
                        rr = c * (pxx * gx + pxy * gy) / w
                        z = np.arange(len(slip))
                        new[z, ia] += 1 - pxx
                        new[z, ib] += -pxy
                        new[z, jn] += -mu * e[x]
                        S[row], r[row] = new, rr
            try:
                sol = np.linalg.solve(S, r) if len(r) else r
            except np.linalg.LinAlgError:
                sol = np.linalg.lstsq(S, r, rcond=None)[0]
            if not np.all(np.isfinite(sol)):
                return p, al, act, h, False
            qn = np.zeros_like(q)
            qn[cols] = sol[:m]
            al_old, al = al, (H @ sol[m:] if nk else al)
            creep = prox * np.abs(al - al_old).sum() if k0 < prox else 0.0  # force still in the proximal spring
            hn = gconst + self._Csub(np.arange(len(q)), cols) @ sol[:m] + (self.G @ al if nk else 0.0)
            dq = np.abs(qn - q).max()
            q, h = qn, hn
            pn, gn = q[:n], h[:n] / self.w
            pref = max(np.abs(pn).max(), 1e-300)
            new = np.where(status > 0, pn > 0, gn < -1e-12 * self.pairs[0].S.scale)
            bad = np.nonzero(new != (status > 0))[0]
            ns = np.where(new, np.where(status > 0, status, 1), 0).astype(np.int8)
            if fr:
                fa = np.nonzero(new & (self.mu > 0))[0]
                s = np.stack([h[n + fa] - h_prev[n + fa], h[2 * n + fa] - h_prev[2 * n + fa]]) / self.w[fa]
                th = np.linalg.norm(np.stack([q[n + fa], q[2 * n + fa]]) - c * s, axis=0)
                ns[fa] = np.where(th <= self.mu[fa] * np.maximum(pn[fa], 0) * (1 + 1e-10), 1, 2)
            same = np.array_equal(ns, status)
            if same and (not fr or not np.any(ns == 2) or dq <= SLIP_TOL * pref) and creep <= 1e-9 * max(lf * np.abs(self.r0).max(initial=0.0), 1e-300):
                return q, al, ns > 0, h, True
            key = ns.tobytes()
            if not same:
                seen[key] = seen.get(key, 0) + 1
                single = single or seen[key] > 2
            if single and len(bad):  # cycling: change only the worst offender (least-change pivoting)
                v = np.where(status[bad] > 0, -pn[bad] / pref, -gn[bad] * c / pref)
                j = bad[int(np.argmax(v))]
                keep = status[j]
                ns = status.copy()
                ns[j] = 0 if keep else 1
            status = ns
        return q, al, status > 0, h, False

    def _recover(self):
        """displacement from the final pressure in one fresh solve per body, then every check from that displacement, not from the small system."""
        self.u, self.fc = {}, {}
        if len(self.r0):  # motion that no contact row feels (sliding on a plane without friction) is arbitrary: take the one that moves the parts least
            rows = np.concatenate([np.arange(self.n)] + [k * self.n + np.nonzero(self.mu > 0)[0] for k in range(1, len(self.blocks))])
            Z = self._held(rows)[1]
            if Z.shape[1]:
                u = [b.ud + b.kplus(b.f + b.fd + self.B[bn].T @ self.p) + b.R @ self.alpha[self.mode_off[i]: self.mode_off[i + 1]] for i, (bn, b) in enumerate(self.bodies.items())]
                T = [b.R @ Z[self.mode_off[i]: self.mode_off[i + 1]] for i, b in enumerate(self.bodies.values())]
                c = np.linalg.solve(sum(t.T @ t for t in T), sum(t.T @ v for t, v in zip(T, u)))
                self.alpha = self.alpha - Z @ c
        spring, worst, react, applied = 0.0, 0.0, np.zeros(3), np.zeros(3)
        scale = 0.0
        mom = {}
        for i, (bn, b) in enumerate(self.bodies.items()):
            fc = self.B[bn].T @ self.p
            u = b.ud + b.kplus(b.f + b.fd + fc) + b.R @ self.alpha[self.mode_off[i]: self.mode_off[i + 1]]
            r = b.Q.T @ (b.K @ u - b.f - fc)
            # residual on every free dof, the pins included: pins carry force if and only if the body is out of balance
            Fr = b.Q @ np.where(b.is_fixed, r, 0.0)
            self.fc[bn], self.u[bn], b.u = fc, u, u
            b._nodal = b._rims = None
            for c in range(3):
                react[c] += Fr[c::3].sum()
                applied[c] += b.f[c::3].sum()
            X = b.basis.doflocs[:, ::3].T
            tot = (b.f + fc + Fr).reshape(-1, 3)
            mom[bn] = (float(np.linalg.norm(tot.sum(axis=0))), float(np.linalg.norm(np.cross(X - b.center, tot).sum(axis=0)) / b.scale))
            spring = max(spring, float(np.abs(b.R.T @ (b.f + fc)).max(initial=0.0)))  # what a hold that is not in the spec would have to carry
            scale = max(scale, np.abs(fc).sum(), np.abs(b.f).sum(), np.abs(Fr).sum())
            worst = max(worst, float(np.abs(r[~b.is_fixed]).sum()))
        self.force_scale = max(scale, 1e-300)
        h = self.gq + self.gmove + sum(self.B[bn] @ self.u[bn] for bn in self.bodies)
        g = h[: self.n] / self.w
        pn = self.p[: self.n]
        rigid = np.zeros(3)
        for p, o in zip(self.pairs, self.off):
            ph = p.Phi @ pn[o: o + len(p.nodes)]
            t = -(p.qw * ph)[:, None] * p.qn
            if p.mu > 0:
                for k in (1, 2):
                    t -= (p.qw[:, None] * (p.Phi @ (self.p[k * self.n + o: k * self.n + o + len(p.nodes)][:, None] * p.T[k - 1])))
            p.force = t.sum(axis=0)  # on the slave
            if p.M is None:
                rigid += p.force
            p.nodal_p, p.nodal_g = pn[o: o + len(p.nodes)], g[o: o + len(p.nodes)]
            p.act = self.active[o: o + len(p.nodes)]
            rel = -np.stack([p.Ns @ p.S.u[c::3] for c in range(3)], -1) + p.move
            if p.M is not None:
                rel += np.stack([p.Nm @ p.M.u[c::3] for c in range(3)], -1)
            p.q_gap = p.qg + np.sum(rel * p.qn, axis=1)
            p.q_p = ph
            p.q_slip = rel - np.sum(rel * p.qn, axis=1)[:, None] * p.qn
        ref = max(pn.max(), 1e-300)
        disp = max(max(np.abs(u).max() for u in self.u.values()), np.abs(self.gq[: self.n] / self.w).min(), 1e-300)
        self.kkt = {"converged": self.converged,
                    "out_of_balance_rel": worst / self.force_scale,
                    "global_force_error_rel": float(np.linalg.norm(applied + react + rigid) / self.force_scale),
                    "body_force_moment_error_rel": float(max(max(v) for v in mom.values()) / self.force_scale),
                    "artificial_hold_rel": spring / self.force_scale,
                    "max_tension_rel": float(max(-pn.min(), 0.0) / ref),
                    "max_mean_penetration_rel": float(max(-g.min(), 0.0) / disp),
                    "complementarity_rel": float(np.abs(pn * g).max() / (ref * disp))}
        if len(self.blocks) > 1:
            qt = np.hypot(self.p[self.n: 2 * self.n], self.p[2 * self.n:])
            self.kkt["friction_cone_excess_rel"] = float(max((qt - self.mu * pn).max(), 0.0) / ref)
        self.kkt = {k: v if k == "converged" else float(v) for k, v in self.kkt.items()}
        self.kkt["max"] = float(max(v for k, v in self.kkt.items() if k != "converged"))
        self.applied, self.react, self.rigid_force = applied, react, rigid

    def check_held(self):
        """a load that no contact can resist even with every facing node closed is a modelling mistake: say which body and direction."""
        if not len(self.r0):
            return
        idx = np.concatenate([np.arange(self.n)] + [k * self.n + np.nonzero(self.mu > 0)[0] for k in range(1, len(self.blocks))])
        _, Z = self._held(idx)
        drive = Z @ (Z.T @ self.r0)
        scale = max(max(np.abs(b.f).sum() for b in self.bodies.values()), 1e-300)
        for i, (bn, b) in enumerate(self.bodies.items()):
            d = drive[self.mode_off[i]: self.mode_off[i + 1]]
            if len(d) and np.abs(d).max() > 1e-6 * scale:
                raise ValueError(f"body {bn!r} is held only by contact and a load pushes it in a direction that contact cannot resist; add a fix or friction")

    def slide(self, p):
        """largest sliding of loaded points: (mm, patch length along that slide in mm), at the point where their ratio is worst."""
        on = p.qw * p.q_p > 0
        if not on.any():
            return 0.0, math.inf
        w, x, s = p.qw[on] / p.qw[on].sum(), p.qx[on], p.q_slip[on]
        d = x - w @ x
        cov = 12 * (d * w[:, None]).T @ d  # 12 x variance = length squared of a uniform strip
        m = np.linalg.norm(s, axis=1)
        e = s / np.maximum(m, 1e-300)[:, None]
        length = np.sqrt(np.maximum(np.einsum("qi,ij,qj->q", e, cov, e), 0.0))
        r = np.where(m > 1e-9 * p.S.scale, m / np.maximum(length, 1e-300), 0.0)
        k = int(np.argmax(r))
        return (float(m[k]), float(length[k])) if r[k] > 0 else (float(m.max()), math.inf)

    def idle(self, bn):
        """displacement of body bn without the turns and shifts that nothing drives: (mm, size in mm of what was left out). A free rigid motion in which neither the
        loads nor any contact does work (a hub that may spin on its shaft, a foot that may roll on its crown under a centred load) is set by the unevenness of
        the mesh. Motion that a load drives, sliding included, stays in."""
        b = self.bodies[bn]
        full = float(np.linalg.norm(b.u.reshape(-1, 3), axis=1).max())
        hz = [p.hz for p in self.pairs if getattr(p, "hz", None) and b in (p.S, p.M)]
        if hz and b.R.shape[1]:  # how far a ball or roller sinks in is not in the facets: leave out the dimple and, where contact alone stops it, the way the body goes as a whole
            far = np.all([_off_line(b.basis.doflocs[:, ::3].T, np.array(z["at"]), np.array(z["along"]), z["half"]) > z["zone"] for z in hz], axis=0)
            on = np.repeat(far, 3)
            gone = b.R @ np.linalg.lstsq(b.R[on], b.u[on], rcond=None)[0]
            return float(np.linalg.norm((b.u - gone).reshape(-1, 3)[far], axis=1).max()), float(np.linalg.norm(gone.reshape(-1, 3), axis=1).max())
        if not b.R.shape[1]:
            return full, 0.0
        R, _ = np.linalg.qr(b.R)
        R *= math.sqrt(len(R) / 3)  # a mode of size 1 moves the nodes by 1 on average
        T = CM.rigid_modes(np.arange(b.basis.N) % 3, (b.basis.doflocs - b.center[:, None]) / b.scale)
        c = np.linalg.lstsq(T, R, rcond=None)[0]
        push = [b.f] + [D[0 if p.S is b else 1].T @ self.p[k * self.n + o: k * self.n + o + len(p.nodes)] for p, o in zip(self.pairs, self.off) if b in (p.S, p.M)
                        for k, D in enumerate([p.Dn, *(p.Dt if p.mu > 0 else ())])]
        rows = []  # force and moment of each by themselves: a load that goes down and sideways drives both, and the turn as well
        for f in push:
            if f.any():
                g = T.T @ f / np.abs(f).sum()
                rows += [g[:3] @ c[:3], g[3:] @ c[3:]]
        W = np.array(rows).reshape(-1, R.shape[1])
        _, s, V = np.linalg.svd(W, full_matrices=True)
        Z = R @ V[int((s > IDLE).sum()):].T
        if not Z.shape[1]:
            return full, 0.0
        gone = (Z @ np.linalg.lstsq(Z, b.u, rcond=None)[0]).reshape(-1, 3)
        return float(np.linalg.norm(b.u.reshape(-1, 3) - gone, axis=1).max()), float(np.linalg.norm(gone, axis=1).max())

    def strain(self, b):
        """(largest principal strain from the nodal-averaged stress, largest rotation in rad from element-mean gradients)."""
        S = b.nodal_stress().transpose(2, 0, 1)
        eps = ((1 + b.nu) * S - b.nu * np.trace(S, axis1=1, axis2=2)[:, None, None] * np.eye(3)) / b.E
        from skfem import Basis
        G = Basis(b.mesh, b.elem, quadrature=(np.full((3, 1), 0.25), np.array([1 / 6]))).interpolate(b.u).grad[..., 0]
        W = 0.5 * (G - G.transpose(1, 0, 2))
        return float(np.abs(np.linalg.eigvalsh(eps)).max()), float(np.sqrt(W[0, 1] ** 2 + W[0, 2] ** 2 + W[1, 2] ** 2).max())

    def hot(self, b):
        """where this body needs smaller elements on the next mesh: (centroids, sizes) of the elements that hold half its strain energy most
        densely, and of those near its peak von Mises stress. A thin web keeps its element size when only maxh goes down."""
        S = b.nodal_stress()
        vol = b.basis.dx.sum(axis=1)
        G = np.asarray(b.basis.interpolate(b.u).grad)
        eps = 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))
        e = np.sum((b.mu * np.sum(eps ** 2, axis=(0, 1)) + 0.5 * b.lam * (eps[0, 0] + eps[1, 1] + eps[2, 2]) ** 2) * b.basis.dx, axis=1)
        if not e.sum() > 0:
            return np.zeros((0, 3)), np.zeros(0)
        o = np.argsort(-e / vol, kind="stable")
        pick = np.zeros(len(vol), dtype=bool)
        pick[o[: int(np.searchsorted(np.cumsum(e[o]), HOT_SHARE * e.sum())) + 1]] = True
        vm = b.von_mises(S)
        pick |= vm[b.mesh.t].max(axis=0) >= HOT_PEAK * vm.max()
        k = np.nonzero(pick)[0]
        return b.mesh.p[:, b.mesh.t[:, k]].mean(axis=1).T, (6 * math.sqrt(2) * vol[k]) ** (1 / 3)  # edge of a regular tet of that volume

    def peaks(self, b):
        """(centroids, sizes) of the elements that carry the peaks of stress and pressure of this body."""
        vm, vc, t = b.von_mises(b.nodal_stress()), b.von_mises(b._corner), b.mesh.t
        away = self.judged(b)
        vm, vc = np.where(away, vm, 0.0), np.where(away[t[:4]].T, vc, 0.0)
        pick = (vm[t].max(axis=0) >= LOCAL_SHARE * vm.max()) | (vc.max(axis=1) >= LOCAL_SHARE * vc.max())
        for p in self.pairs:
            n = p.nodes[p.nodal_p >= LOCAL_SHARE * p.nodal_p.max()]
            if b is p.S and p.nodal_p.max() > 0 and len(n) < 0.5 * len(p.nodes):  # an even pressure has no peak
                pick |= np.isin(t, n).any(axis=0)
        vol = b.basis.dx.sum(axis=1)
        k = np.nonzero(pick)[0] if vol[pick].sum() < 0.5 * vol.sum() else np.zeros(0, dtype=int)  # an even stress has none either
        return b.mesh.p[:, t[:, k]].mean(axis=1).T, (6 * math.sqrt(2) * vol[k]) ** (1 / 3)

    def rough(self, b):
        """(how far the largest stress in a single element lies above the averaged peak, is that peak beside a loaded contact)."""
        vm, vc = b.von_mises(b.nodal_stress()), b.von_mises(b._corner)  # (nodes), (elements, 4 corners)
        away = self.judged(b)
        vm, vc = np.where(away, vm, 0.0), np.where(away[b.mesh.t[:4]].T, vc, 0.0)
        peak = float(vm.max())
        if not peak > 0:
            return 0.0, False
        near = False
        vol = b.basis.dx.sum(axis=1)
        e, c = np.unravel_index(int(vc.argmax()), vc.shape)
        held = b.basis.doflocs[:, 3 * np.nonzero(np.bincount(b.D // 3) > 1)[0]].T
        for v in (int(vm.argmax()), int(b.mesh.t[c, e])):
            h = (6 * math.sqrt(2) * vol[(b.mesh.t == v).any(axis=0)].max()) ** (1 / 3)
            if any(_off_line(b.mesh.p[:, [v]].T, np.array(z["at"]), np.array(z["along"]), z["half"])[0] <= 1.5 * z["zone"] for z in (getattr(p, "hz", None) for p in self.pairs if b in (p.S, p.M)) if z):
                continue  # the flank of a Hertz contact, which hertz_split adds to the closed form
            for p in self.pairs:
                on = p.q_p > 0
                if b in (p.S, p.M) and on.any():
                    ends = p.ends
                    for q in p.flush:  # no edge presses where both parts end: only the mesh is uneven there
                        ends = ends[_off_line(ends, *q) > 0.1 * h]
                    d = np.linalg.norm(p.qx[on] - b.mesh.p[:, v], axis=1).min()
                    support = len(held) and np.linalg.norm(held - b.mesh.p[:, v], axis=1).min() < d  # the support is nearer: its points make the peak
                    near |= not support and len(ends) > 0 and bool(np.linalg.norm(ends - b.mesh.p[:, v], axis=1).min() <= NEAR_CONTACT * h)
        return float(vc.max() / peak - 1), near

    def _closed_twice(self):
        """a facet loaded by two contacts at the same spot shares one force between them and halves the pressure of each."""
        if len(self.pairs) < 2:
            return  # one contact alone: a small curved facet beside a hole can show over 1.05 x its area
        tot = {}
        for p in self.pairs:
            for bn, f in p.qf.items():
                tot.setdefault(bn, np.zeros(self.bodies[bn].mesh.facets.shape[1]))
                tot[bn] += np.bincount(f, p.qw * (p.q_p > 0), minlength=len(tot[bn]))
        for bn, t in tot.items():
            f = np.nonzero(t)[0]
            if len(f) and np.any(t[f] > 1.05 * self.bodies[bn].facet_area(f)):
                raise ValueError(f"two contacts carry load on the same part of body {bn!r}; list each contact once")

    def collisions(self):
        """deepest place where a body ends up inside another away from the faces their contacts watch: (depth in mm, tolerance in mm, text).
        Every boundary node (corners and mid-sides) is tested against the other body's deformed surface by its winding number."""
        names = list(self.bodies)
        geo, node = {}, {}
        for bn, b in self.bodies.items():
            six = b.facet_nodes(b.bfacets)
            X0 = b.basis.doflocs[:, ::3].T
            geo[bn] = (six, X0, X0 + b.u.reshape(-1, 3), np.unique(six))
            node[bn] = dict(zip(b.bfacets.tolist(), six))
        best = (0.0, 0.0, "")
        for a in names:
            for c in names:
                if a == c:
                    continue
                A, C = self.bodies[a], self.bodies[c]
                watched = np.zeros(A.basis.N // 3, dtype=bool)
                tol = 1e-5 * min(A.scale, C.scale)
                for p in self.pairs:
                    if {a, c} == set(p.qf):
                        f = np.unique(p.qf[a][p.qw > 0])
                        watched[np.array([node[a][k] for k in f.tolist()])] = True
                        tol = max(tol, _overlap_limit(p, float(p.nodal_p.max())))
                nodes = geo[a][3][~watched[geo[a][3]]]
                tri = geo[c][0][:, [0, 3, 5, 3, 1, 4, 5, 4, 2, 3, 4, 5]].reshape(-1, 3)  # four triangles per facet follow a curved face more closely
                d1 = _depth(geo[a][2][nodes], geo[c][2], tri, C)
                hit = d1 > tol
                if not hit.any():
                    continue
                nodes, d1 = nodes[hit], d1[hit]
                d0 = _depth(geo[a][1][nodes], geo[c][1], tri, C)
                size = math.sqrt(4 / math.sqrt(3) * C.area(C.bfacets) / len(C.bfacets))
                d = np.where(d0 > 0.05 * size, d1, d1 - d0)  # chords of curved faces dip into a neighbour by less than 5 % of a facet: not a collision
                k = int(np.argmax(d))
                if d[k] > tol and d[k] > best[0]:
                    at = ", ".join(f"{v:.4g}" for v in geo[a][1][nodes[k]])
                    best = (float(d[k]), tol, f"{a!r} goes {d[k]:.3g} mm into {c!r} at ({at}), where no contact between them is watched")
        for p in self.pairs:  # selected faces of a rigid contact that the search left out
            if p.M is not None:
                continue
            b, f = p.S, p.sel[p.S.name]
            rest = np.setdiff1d(np.unique(b.facet_nodes(f)), np.unique(b.facet_nodes(np.unique(p.qf[b.name][p.qw > 0]))))
            if not len(rest):
                continue
            g0 = _rigid_gap(p.rigid, geo[b.name][1][rest])[0]
            g1 = _rigid_gap(p.rigid, geo[b.name][2][rest] - p.move)[0]
            tol = max(1e-5 * b.scale, _overlap_limit(p, float(p.nodal_p.max())))
            d = np.where(g0 >= 0, -g1, 0.0)
            k = int(np.argmax(d))
            if d[k] > max(tol, best[0]):
                best = (float(d[k]), tol, f"{b.name!r} goes {d[k]:.3g} mm into the rigid surface of {p.name!r} outside the searched part")
        return best

    def write(self, out):
        """displacement, stress (.npz, .vtu) per body as solid_fea writes them, and solid_contact_pressure.npz with the contact fields."""
        import re
        files, arr = {}, {}
        for i, (bn, b) in enumerate(self.bodies.items()):
            tag = re.sub(r"[^A-Za-z0-9_.-]", "_", bn)
            tag = tag if tag == bn else f"{tag}_{i}"
            files.update({f"{bn}_{k}": v for k, v in b.write(out, name=f"solid_contact_{tag}").items()})
        for i, p in enumerate(self.pairs):
            arr.update({f"pair{i}_xyz": p.S.mesh.p[:, p.nodes].T, f"pair{i}_pressure": p.nodal_p, f"pair{i}_mean_gap": p.nodal_g,
                        f"pair{i}_point_xyz": p.qx, f"pair{i}_point_gap": p.q_gap})
        files["contact_npz"] = os.path.join(out, "solid_contact_pressure.npz")
        np.savez_compressed(files["contact_npz"], **arr)
        return files

    def contact_edges(self, p):
        """edges of a contact face that press into a surface which goes on beyond them: list of {"body", "at", "length", "radius" (0 = drawn sharp), "sharp", "facet",
        "overhang", "pressure" (mean over a strip `strip` wide inside the edge)}. An edge where the other body ends too is flush and raises nothing."""
        sides = [b for b in (p.S, p.M) if b is not None]
        load, x, out = p.qw * p.q_p, p.qx, []
        p.flush = []  # (point, direction, half length) of the edges where both bodies end together
        p.ends = self._ends(p)
        if not load.max(initial=0.0) > 0:
            return out
        for b, other in zip(sides, sides[::-1] if len(sides) > 1 else [None]):
            if other is None and "plane" in p.rigid and p.mu == 0:
                continue  # a frictionless square edge on a rigid plane: no stress peak, the plane symmetry of a uniform bar
            lines, face = (), np.unique(p.qf[b.name])  # only what faces the other body: a selector may take side faces along
            if other is not None:  # where the other body ends, also just outside the faces that were selected
                X, F = b.mesh.p[:, np.unique(b.mesh.facets[:, face])], other.mesh.facets[:, other.bfacets]
                Y = other.mesh.p[:, F]
                lo, hi = X.min(axis=1) - p.search, X.max(axis=1) + p.search
                lines = _convex_edges(other, other.bfacets[np.all((Y.min(axis=1) <= hi[:, None]) & (Y.max(axis=1) >= lo[:, None]), axis=0)])
            for e in _convex_edges(b, face):
                if other is None and _mirrored(b, e):
                    continue
                v = x - e["at"]
                along, inward = v @ e["along"], v @ e["inward"]
                close = np.abs(v @ e["normal"]) < p.search + e["facet"]
                near = (np.abs(along) < max(e["length"], e["facet"])) & (np.abs(inward) < 2 * e["facet"]) & close
                if not near.any():
                    continue
                h = max(e["facet"], *(float(np.mean(q[near])) for q in p.size.values()))  # of both sides: the coarser one decides how evenly pressure is spread
                strip, half = EDGE_STRIP * h, 0.5 * max(e["length"], h)
                over = math.inf
                moved = float(np.mean(p.q_slip[near], axis=0) @ e["inward"]) * (-1 if b is p.S else 1)  # parts that ended together and slid no longer do
                behind, stop = -math.inf, -math.inf  # nearest places inward of this edge where the other body begins, and where it ends
                for q in lines:  # how far the other body goes on beyond this edge, where it ends within the strip
                    if abs(q["along"] @ e["along"]) > 0.7 and abs(q["inward"] @ e["inward"]) > 0.5:
                        w = e["at"] - q["at"]
                        if abs(w @ q["along"]) <= 0.5 * q["length"] * 1.001 + 0.5 * e["length"] and abs(w @ e["normal"]) < p.search + h:
                            o = float(w @ e["inward"])
                            if q["inward"] @ e["inward"] < 0:
                                stop = max(stop, o) if o < 0 else stop
                                continue
                            if abs(o) < 0.01 * h and _mirrored(b, e) and _mirrored(other, q):
                                over = -math.inf  # both parts go on beyond a mirror plane they share
                                break
                            o += moved
                            if o >= 0:
                                over = min(over, o)
                            else:
                                behind = max(behind, o)
                # The other body begins only inward of this edge, so this edge hangs free: unless it ends first (then it was there, and begins again beyond a hole or a slot),
                # or lies under this edge's own facet. The far side of a small hole was taken for a flush end before (2 Jan 2027).
                if behind > -math.inf and behind > stop and (behind >= -e["facet"] or p.qw[p.qf[b.name] == e["face"]].sum() < 0.5 * b.facet_area(np.array([e["face"]]))[0]):
                    continue
                if over < FLUSH * strip:
                    if over >= 0 and (p.mu == 0 or abs(b.E - other.E) < 1e-3 * b.E and abs(b.nu - other.nu) < 1e-3):  # friction between unlike materials: endless stress there too
                        p.flush.append((e["at"], e["along"], 0.5 * max(e["length"], e["facet"])))
                    continue
                s = inward[close & (np.abs(along) <= half) & (inward >= -2 * e["radius"] - 1e-9) & (load > 1e-9 * load.max())]
                if not len(s) or s.min() > 0.5 * e["facet"]:
                    continue  # the contact is open at this edge: what carries lies further in
                near = np.argsort(np.linalg.norm(v, axis=1))[:30]
                wide, found = strip, None
                for _ in range(3):  # the K / sqrt(s) law holds outside the zone that carries the peak: once facets are smaller than that, they no longer set the strip
                    on = close & (np.abs(along) <= half) & (inward >= -2 * e["radius"]) & (inward <= wide)
                    if not load[on].any():
                        break
                    w = max(min(wide, float(inward[on & (load > 0)].max())), 0.5 * h)  # a contact that is narrower than the strip
                    on &= inward <= w
                    found = {**{k: e[k] for k in ("length", "radius", "sharp")}, "body": b.name, "at": e["at"].tolist(), "along": e["along"].tolist(),
                             "inward": e["inward"].tolist(), "normal": e["normal"].tolist(), "facet": max(float(np.median(q[near])) for q in p.size.values()),
                             "strip": min(w, over), "overhang": over, "pressure": float(load[on].sum() / max(p.qw[on & (inward >= 0)].sum(), 1e-300))}
                    need = EDGE_ZONES * _edge_peak(p, found, float(e["radius"] or p.spec.get("edge_radius_mm") or SHARPEST))[2]
                    if wide >= need:
                        break
                    wide = 1.001 * need
                if found:
                    out.append(found)
        return out

    @staticmethod
    def _ends(p):
        """middles of the mesh edges where a loaded contact facet borders on the end of the area that faces the other body (not where the gap opens inside that area: pressure
        falls to zero smoothly there)"""
        bn = p.S.name
        f = np.unique(p.qf[bn][p.qw > 0])
        F = p.S.mesh.facets[:, f]
        e, back, k = np.unique(np.sort(np.hstack([F[[0, 1]], F[[1, 2]], F[[2, 0]]]), axis=0), axis=1, return_inverse=True, return_counts=True)
        on = np.zeros(e.shape[1], dtype=bool)
        on[back.ravel()[np.tile(np.isin(f, p.qf[bn][p.qw * p.q_p > 0]), 3)]] = True
        return p.S.mesh.p[:, e[:, on & (k == 1)]].mean(axis=1).T

    def hertz(self, p):
        """closed form of Hertz for a ball or a roller (given by surface_a, surface_b or rigid) against a flat, a ball or a parallel roller, without friction, carried by
        the normal force found here: {"kind", "half_width", "pressure", "von_mises" {body}, "zone" (mm around the contact that it speaks for), "at", "along", "half"}, or None
        where it does not hold: a patch over HERTZ_SMALL of the radius or of the way to any other face of either body."""
        load = p.qw * p.q_p
        F = float(load.sum())
        if p.mu > 0 or not F > 0:
            return None
        x0, sides, kind, flats = load @ p.qx / F, [], None, []
        for b in (p.S, p.M):
            if b is None:
                d = p.rigid
                sign = -1.0 if d.get("inside") else 1.0
            else:
                d = p.spec.get("surface_a" if b.name == p.spec["a"] else "surface_b") or {}
                sign = 0.0
            k = next((k for k in ("sphere", "cylinder") if k in d), None)
            flats.append(None if k else np.asarray(d["plane"]["normal"], float) / np.linalg.norm(d["plane"]["normal"]) if b is None else b.facet_geometry(p.qf[b.name][:1])[1][0])
            if k is None:
                if b is not None:
                    n = b.facet_geometry(np.unique(p.qf[b.name]))[1]
                    if np.abs(n @ n[0]).min() < 1 - 1e-9 or b.curved and np.abs(b.bulge(np.unique(p.qf[b.name]))).max() > 1e-9 * b.scale:
                        return None
                continue
            centre, R = _round(d)
            if b is not None:
                f = np.unique(p.qf[b.name][load > 0])
                P, n, _ = b.facet_geometry(f)
                c = P.mean(axis=1)
                sign = float(np.sign(np.sum((c - centre(c)) * n, axis=1).sum()))
            if kind not in (None, k):
                return None
            kind = k
            sides.append((sign / R, R, d[k]))
        if not kind or sum(q[0] for q in sides) <= 0:
            return None
        R = 1 / sum(q[0] for q in sides)
        small = min(q[1] for q in sides)
        Es = 1 / sum((1 - b.nu ** 2) / b.E for b in (p.S, p.M) if b is not None)
        along, half = np.zeros(3), 0.0
        if kind == "sphere":
            a = (3 * F * R / (4 * Es)) ** (1 / 3)
            p0 = 1.5 * F / (math.pi * a * a)
        else:
            axes = [np.asarray(q[2]["axis"], float) / np.linalg.norm(q[2]["axis"]) for q in sides]
            if len(axes) > 1 and abs(axes[0] @ axes[1]) < 1 - 1e-6:
                return None
            along = axes[0]
            for b, flat in zip((p.S, p.M), flats):
                if flat is not None and abs(flat @ along) > 1e-6:  # a flat that is not parallel to the axis
                    return None
            s = (p.S.mesh.p[:, p.S.mesh.facets[:, np.unique(p.qf[p.S.name][load > 0])]].reshape(3, -1)).T @ along
            lo, hi = s.min(), s.max()
            L, t = hi - lo, p.qx @ along
            x0 = x0 + (0.5 * (lo + hi) - x0 @ along) * along
            half = 0.5 * L
            line = F / L * (1 + 6 * abs(load @ t / F - 0.5 * (lo + hi)) / L)  # a straight load line: what an offset adds at one end
            part = np.bincount(np.minimum((5 * (t - lo) / L).astype(int).clip(0), 4), load, minlength=5) / (L / 5)
            line = max(line, float(part.max()))  # N/mm
            a = math.sqrt(4 * line * R / (math.pi * Es))
            p0 = 2 * line / (math.pi * a)
        h = max(float(np.average(v, weights=load)) for v in p.size.values())
        zone = max(HERTZ_ZONE * a, 2 * h)
        room = math.inf
        for b in (p.S, p.M):
            if b is not None:
                rest = np.setdiff1d(b.bfacets, p.sel[b.name])
                P, n, _ = b.facet_geometry(rest)
                if kind == "cylinder":
                    P = P[np.abs(n @ along) < 0.9]  # the ends of a roller
                room = min(room, _off_line(P.reshape(-1, 3), x0, along, half).min(initial=math.inf))
        if a > HERTZ_SMALL * small or zone > room:
            return None
        z = np.linspace(0, 3, 601)
        vm = {}
        for b in (p.S, p.M):
            if b is not None:
                if kind == "sphere":
                    with np.errstate(divide="ignore"):
                        sz, sx = -1 / (1 + z * z), -(1 + b.nu) * (1 - z * np.arctan2(1, z)) + 0.5 / (1 + z * z)
                    sy = sx
                else:
                    q = np.sqrt(1 + z * z)
                    sz, sx = -1 / q, -((1 + 2 * z * z) / q - 2 * z)
                    sy = b.nu * (sx + sz)
                vm[b.name] = float(p0 * np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2)).max())
        return {"kind": {"sphere": "ball", "cylinder": "roller"}[kind], "half_width": a, "pressure": p0, "von_mises": vm, "sink": a * a / R, "zone": zone, "at": x0.tolist(), "along": along.tolist(), "half": half, "facet": h}

    def hertz_split(self, b):
        """(which nodes of body b lie outside the zones that Hertz speaks for, the largest stress inside one: the closed form, plus what the rest of the part adds there, taken as
        the largest stress of the mesh just outside the zone)"""
        X = b.mesh.p.T[: b.nodal_stress().shape[2]]
        out, top, where = np.ones(len(X), dtype=bool), 0.0, None
        vm = b.von_mises(b.nodal_stress())
        for p in self.pairs:
            z = getattr(p, "hz", None)
            if z and b in (p.S, p.M):
                d = _off_line(X, np.array(z["at"]), np.array(z["along"]), z["half"])
                out &= d > z["zone"]
                v = z["von_mises"][b.name] + float(vm[(d > z["zone"]) & (d <= 1.5 * z["zone"])].max(initial=0.0))
                if v > top:
                    top, where = v, z["at"]
        return out, top, where

    def dents(self, p, edges, sf):
        """what an accepted dent at the edges of pair p is judged on, at sf times the load, and its zone for stress_away: dict, or None without an edge."""
        load = p.qw * p.q_p
        if not edges or not load.max(initial=0.0) > 0:
            return None
        sides = [b for b in (p.S, p.M) if b is not None]
        sy = min(b.sy for b in sides)
        out = {"mean_pressure_mpa": float(load.sum() / p.qw[load > 0].sum()), "strip_pressure_mpa": 0.0, "zone_share": 0.0, "lines": []}
        for e in edges:
            at, along, inward, n = (np.array(e[k]) for k in ("at", "along", "inward", "normal"))
            v = p.qx - at
            on = (load > 0) & (np.abs(v @ along) <= max(0.5 * e["length"], e["facet"])) & (np.abs(v @ n) < p.search + e["facet"])
            s = np.sort((v @ inward)[on & (v @ inward > -2 * e["radius"] - 1e-9)])
            gap = np.nonzero(np.diff(s) > 1.5 * e["facet"])[0]  # the width ends where the contact is open
            width = float(s[gap[0]] if len(gap) else s[-1]) if len(s) else 0.0
            mean = lambda w: float(load[on & (v @ inward <= w)].sum() / max(p.qw[on & (v @ inward <= w) & (v @ inward >= 0)].sum(), 1e-300))  # noqa: B023, E731
            K = 0.5 * e["pressure"] * math.sqrt(e["strip"])
            if 0.5 * width < e["strip"]:  # over more than half the width the other edge is counted too; a rigid punch has K = 0.32 x mean x sqrt(width), this gives 0.35
                K = 0.5 * mean(0.5 * width) * math.sqrt(0.5 * width)
            w = DENT_STRIP * width
            strip = max(mean(w), 2 * K / math.sqrt(w)) if w > 0 else math.inf  # the law fills in what facets wider than the strip cannot show
            zone = _dent_zone(sf * K, sy)
            thin = math.inf
            for b in sides:
                own = b.name == e["body"]
                t = _section(b, at, n if own else -n, inward, np.radians([10, 20, 30, 45] if own else [-45, -30, -15, 0, 15, 30, 45]))
                thin = min(thin, t)
            room = min(width, thin)
            share = zone / room if room > 0 else math.inf
            out["lines"].append((at, along, 0.5 * e["length"], zone))
            if strip > out["strip_pressure_mpa"]:
                out.update(strip_pressure_mpa=float(strip), strip_mm=w, strip_at=e["at"])
            if share >= out["zone_share"]:
                out.update(zone_share=float(share), zone_mm=zone, width_mm=width, section_mm=thin, zone_at=e["at"], zone_body=e["body"])
        far = np.ones(len(p.nodes), dtype=bool)
        X = p.S.mesh.p[:, p.nodes].T
        for at, along, half, _ in out["lines"]:
            far &= _off_line(X, at, along, half) > out["strip_mm"]
        out["pressure_away_mpa"] = float(p.nodal_p[far].max(initial=0.0))
        return out

    def outside_dents(self, b):
        """which nodes of body b (those that carry a stress) lie outside the accepted dents."""
        X = b.mesh.p.T[: b.nodal_stress().shape[2]]
        out = np.ones(len(X), dtype=bool)
        for p in self.pairs:
            if b in (p.S, p.M):
                for at, along, half, zone in getattr(p, "dent_lines", ()):
                    out &= _off_line(X, at, along, half) > zone + 1e-6 * b.scale
        return out

    def rims(self, b):
        """(which nodes of body b, those that carry a stress, are judged by themselves; von Mises stress led back to the rims of its supports; places of
        those). Elastic stress is endless at the rim of a clamped face: read as solid_common reads it for the static check, from one wall thickness away
        (0.4 on a stub) in a straight line to the edge. A node on a hole or fillet keeps its own stress but for 0.4 of its radius beside the rim; one nearer to a loaded contact point than to the rim keeps it too."""
        if getattr(b, "_rims", None) is None:
            X = b.mesh.p.T[: b.nodal_stress().shape[2]]
            b._rims = np.ones(len(X), dtype=bool), np.zeros(0), np.zeros((0, 3))
            if np.any(np.bincount(b.D // 3) > 1):
                from scipy.spatial import cKDTree
                M = CM.CurvedModel.__new__(CM.CurvedModel)
                M.__dict__.update({k: v for k, v in b.__dict__.items() if k not in ("_nodal", "_corner", "_rims", "fixed")})
                M.__dict__.update(_mid=b.arcs, stl_corners=None, stl_arcs=None, exact_facets=True, from_cad=False, fixed=dict.fromkeys(b.D.tolist(), 0.0))
                z = M._zones()
                g = np.nonzero(z["good"] & ~z["corner"])[0] if z is not None else ()
                if len(g):
                    N, n10 = M._node_mean(b.u), M._node10()
                    a, c, d, e = (np.einsum("ijnk,nk->ijn", N[:, :, n10[z["cell"][q, g]]], z["W"][q, g]) for q in range(4))
                    led, far = a + (a - c) * z["lead"][g], 2 * d - e
                    led, far, a = b.von_mises(led), b.von_mises(far), b.von_mises(a)
                    led = np.where(z["more"][g] & (far < led), np.maximum(far, a), led)
                    use = np.zeros(len(z["t"]), dtype=bool)
                    use[g] = True
                    use = use[z["of"]]
                    at, of = z["at"][use], z["of"][use]
                    dist, i = cKDTree(at).query(X)
                    hollow, ends = M._sharp()[2], b.mesh.edges
                    R = np.where(hollow, M._hollow_r, np.inf)  # on a hole or fillet only what lies within 0.4 of its radius of the rim is left out
                    R = np.concatenate([R, np.where(hollow[ends].all(axis=0), R[ends].min(axis=0), np.inf)])[: len(X)]
                    drop = dist < np.minimum(CM.ZONE * R, z["start"][of[i]] * z["t"][of[i]])
                    for p in self.pairs:
                        on = p.q_p > 0
                        if b in (p.S, p.M) and on.any():
                            drop &= dist < cKDTree(p.qx[on]).query(X)[0]
                    b._rims = ~drop, led, z["mid"][g]
        return b._rims

    def judged(self, b):
        """which nodes of body b count with their own stress: outside accepted dents, away from the rims of supports and outside the zones of a Hertz contact"""
        return self.outside_dents(b) & self.rims(b)[0] & self.hertz_split(b)[0]

    def pair_result(self, p):
        k = int(np.argmax(p.nodal_p)) if len(p.nodal_p) else 0
        act = p.act
        fac = p.S.mesh.facets[:, p.sel[p.S.name]]
        field = np.zeros(p.S.mesh.p.shape[1])
        field[p.nodes] = p.nodal_p
        beside = np.setdiff1d(fac[:, (fac == p.nodes[k]).any(axis=0)], [p.nodes[k]])
        drop = float(1 - field[beside].mean() / field[p.nodes[k]]) if field[p.nodes[k]] > 0 else 0.0
        out = {"name": p.name, "slave_body": p.S.name, "master_body": p.M.name if p.M is not None else "rigid",
               "slave_nodes": int(len(p.nodes)), "closed_nodes": int(act.sum()), "segments": int(len(p.qw) // p.npt),
               "facing_area_mm2": float(p.w.sum()), "closed_area_mm2": float(p.w[act].sum()),
               "closed_fraction": float(min(p.w[act].sum() / p.area_a, 1.0)), "closed_fraction_of": p.first, "selected_area_mm2": p.area_a,
               "facet_mm": {b: float(np.average(h, weights=p.qw * (p.q_p > 0) if (p.q_p > 0).any() else p.qw)) for b, h in p.size.items()},
               "peak_pressure_mpa": float(p.nodal_p.max()), "peak_pressure_at": p.S.mesh.p[:, p.nodes[k]].tolist(), "pressure_drop_beside_peak": drop,
               "force_on_slave_n": p.force.tolist(), "normal_force_n": float(np.sum(p.qw * p.q_p)),
               "max_penetration_mm": float(max(-p.q_gap.min(), 0.0)), "initial_gap_min_mm": float(p.qg.min()), "friction": p.mu}
        return out


# ---------------------------------------------------------------- spec -> model
SPEC_KEYS = {"name", "bodies", "contacts", "auto_contact", "search_mm", "max_penetration_mm", "min_factor_of_safety", "refine_factor", "max_mesh_change",
             "stress_error_band", "pressure_error_band", "load_steps", "note", "_dir"}
BODY_KEYS = {"name", "geometry", "mesh", "maxh_mm", "refine_at", "grading", "material", "E_mpa", "nu", "yield_mpa", "values_from", "ductile", "bonded", "symmetry", "fixes", "loads"}
PAIR_KEYS = {"name", "a", "b", "select_a", "select_b", "slave", "rigid", "surface_a", "surface_b", "clearance_mm", "search_mm", "friction", "may_stay_open",
             "max_pressure_mpa", "must_stay_closed", "edge_radius_mm", "edge_indentation"}
AUTO_KEYS = {"edge_radius_mm", "edge_indentation", "clearance_mm", "friction", "may_stay_open", "max_pressure_mpa"}
SHAPES = {"plane": {"point", "normal"}, "sphere": {"center", "radius"}, "cylinder": {"point", "axis", "radius"}}


def _num(d, key, where, lo=None, hi=None, above=None):
    """d[key], if given, must be a finite number in range."""
    import numbers
    v = d.get(key)
    if v is None:
        if key in d:
            raise ValueError(f"{where}: {key} has no value")
        return
    if isinstance(v, bool) or not isinstance(v, numbers.Real) or not math.isfinite(v):
        raise ValueError(f"{where}: {key} must be a finite number, got {v!r}")
    if (lo is not None and v < lo) or (hi is not None and v > hi) or (above is not None and v <= above):
        lim = [f"{t} {x:g}" for t, x in ((">=", lo), (">", above), ("<=", hi)) if x is not None]
        raise ValueError(f"{where}: {key} must be {' and '.join(lim)}, got {v:g}")


def _vec(v, where, shape=(3,)):
    try:
        a = np.asarray(v, dtype=float)
    except (TypeError, ValueError):
        a = np.zeros(0)
    if a.shape != shape or not np.isfinite(a).all():
        raise ValueError(f"{where}: expected finite numbers of shape {shape}, got {v!r}")


def _one_of(d, options, where):
    got = [k for k in options if k in d]
    if len(got) != 1:
        raise ValueError(f"{where}: give exactly one of {list(options)}, got {got}")
    return got[0]


def _strict_select(d, where):
    if "select" not in d:
        raise ValueError(f"{where}: needs select")
    sel = d["select"]
    CM.check_select(sel, where)
    if callable(sel):
        return
    kind = _one_of(sel, ("plane", "box", "near", "cad_face"), where + " select")
    CM.known_keys(sel, {"plane": {"plane", "at", "tol"}, "box": {"box", "tol"}, "near": {"near", "radius", "tol"}, "cad_face": {"cad_face"}}[kind], where + " select")
    _num(sel, "tol", where + " select", lo=0)
    if kind == "plane" and isinstance(sel["plane"], dict):
        CM.known_keys(sel["plane"], SHAPES["plane"], where + " select plane")
        _strict_shape({"plane": sel["plane"]}, where + " select")
        if "at" in sel:
            raise ValueError(f"{where} select: 'at' goes with an axis name, not with point and normal")
    elif kind == "plane":
        if sel["plane"] not in ("x", "y", "z") or "at" not in sel:
            raise ValueError(f"{where} select: plane needs \"x\", \"y\" or \"z\" and at, or {{point, normal}}")
        _num(sel, "at", where + " select")
    elif kind == "box":
        _vec(sel["box"], where + " select box", (2, 3))
    elif kind == "near":
        _vec(sel["near"], where + " select near")
        if "radius" not in sel:
            raise ValueError(f"{where} select: near needs radius")
        _num(sel, "radius", where + " select", lo=0)


def _strict_shape(d, where, extra=(), shapes=("plane", "sphere", "cylinder")):
    CM.known_keys(d, set(shapes) | set(extra), where)
    k = _one_of(d, shapes, where)
    CM.known_keys(d[k], SHAPES[k], f"{where} {k}")
    for q in SHAPES[k]:
        if q not in d[k]:
            raise ValueError(f"{where} {k}: needs {q}")
        if q == "radius":
            _num(d[k], q, f"{where} {k}", above=0)
        else:
            _vec(d[k][q], f"{where} {k} {q}")
            if q in ("normal", "axis") and not np.linalg.norm(np.asarray(d[k][q], float)) > 0:
                raise ValueError(f"{where} {k}: {q} has no length")


def _strict_primitive(g, where, kinds):
    k = _one_of(g, kinds, where)
    CM.known_keys(g, {k}, where)
    if k == "box":
        _vec(g[k], where + " box", (2, 3))
    elif k == "fuse":
        if not isinstance(g[k], (list, tuple)) or not g[k]:
            raise ValueError(f"{where} fuse: expected a list of primitives")
        for i, q in enumerate(g[k]):
            _strict_primitive(q, f"{where} fuse {i + 1}", ("box", "cylinder", "sphere"))
    else:
        CM.known_keys(g[k], set.union(*SF.PRIMITIVES[k]), f"{where} {k}")


def _strict(spec):
    """refuse anything the check would otherwise ignore or misread, at every level."""
    CM.known_keys(spec, SPEC_KEYS, "solid_contact")
    if not isinstance(spec.get("note", ""), str):
        raise ValueError("note must be text")
    _num(spec, "search_mm", "spec", above=0)
    _num(spec, "max_penetration_mm", "spec", above=0)
    _num(spec, "min_factor_of_safety", "spec", lo=1)
    _num(spec, "refine_factor", "spec", lo=MIN_REFINE)
    _num(spec, "max_mesh_change", "spec", above=0, hi=CM.MAX_MESH_CHANGE)
    _num(spec, "load_steps", "spec", lo=1)
    _num(spec, "stress_error_band", "spec", lo=STRESS_BAND, hi=10)
    _num(spec, "pressure_error_band", "spec", lo=PRESSURE_BAND, hi=10)
    if not isinstance(spec.get("bodies"), dict) or not spec["bodies"]:
        raise ValueError("spec needs bodies: {id: {geometry, maxh_mm, ...}}")
    for bn, b in spec["bodies"].items():
        w = f"body {bn!r}"
        CM.known_keys(b, BODY_KEYS, w)
        CM.flag(b, "bonded", where=w)
        CM.flag(b, "ductile", where=w)
        for k in ("maxh_mm", "E_mpa", "yield_mpa", "grading"):
            _num(b, k, w, above=0)
        _num(b, "nu", w)
        g = b.get("geometry")
        if isinstance(g, dict):
            _strict_primitive(g, w + " geometry", ("box", "cylinder", "sphere", "slab", "fuse"))
        for i, r in enumerate(b.get("refine_at") or ()):
            v = f"{w} refine_at {i + 1}"
            CM.known_keys(r, {"near", "radius", "line", "maxh_mm"}, v)
            k = _one_of(r, ("near", "line"), v)
            _vec(r[k], f"{v} {k}", (3,) if k == "near" else (2, 3))
            if "maxh_mm" not in r or (k == "line" and "radius" in r):
                raise ValueError(f"{v}: needs maxh_mm; radius goes with near only")
            _num(r, "maxh_mm", v, above=0)
            _num(r, "radius", v, lo=0)
        for i, x in enumerate(b.get("fixes") or ()):
            v = f"{w} fix {i + 1}"
            CM.known_keys(x, {"select", "dofs", "on", "value_mm"}, v)
            _strict_select(x, v)
            dofs = x.get("dofs", "xyz")
            if not isinstance(dofs, str) or not dofs or (dofs != "n" and (set(dofs) - set("xyz") or len(set(dofs)) < len(dofs))):
                raise ValueError(f"{v}: dofs must be letters from \"xyz\", or \"n\"")
            if x.get("on", "faces") not in ("faces", "points"):
                raise ValueError(f"{v}: on must be \"faces\" or \"points\"")
            if "value_mm" in x:
                if dofs == "n":
                    raise ValueError(f"{v}: dofs \"n\" cannot take value_mm")
                if isinstance(x["value_mm"], (list, tuple, np.ndarray)):
                    _vec(x["value_mm"], v + " value_mm")
                else:
                    _num(x, "value_mm", v)
        for i, x in enumerate(b.get("loads") or ()):
            v = f"{w} load {i + 1}"
            CM.known_keys(x, {"select", "force", "pressure"}, v)
            _strict_select(x, v)
            if _one_of(x, ("force", "pressure"), v) == "force":
                _vec(x["force"], v + " force")
            else:
                _num(x, "pressure", v)
    con = spec.get("contacts")
    if not con:
        raise ValueError("spec needs at least one contact pair")
    if isinstance(con, str):
        if con != "auto":
            raise ValueError(f"contacts must be a list or \"auto\", not {con!r}")
        con = [dict(spec.get("auto_contact") or {})]
        bad = (PAIR_KEYS - AUTO_KEYS) & set(con[0])
        if bad:
            raise ValueError(f"auto_contact cannot set {sorted(bad)}: list that contact by name instead")
        CM.known_keys(con[0], AUTO_KEYS, "auto_contact")
    elif not isinstance(con, (list, tuple)):
        raise ValueError("contacts must be a list or \"auto\"")
    elif "auto_contact" in spec:
        raise ValueError("auto_contact needs contacts: \"auto\"")
    for i, c in enumerate(con):
        v = f"contact {c.get('name', i + 1)!r}" if isinstance(c, dict) else f"contact {i + 1}"
        CM.known_keys(c, PAIR_KEYS, v)
        CM.flag(c, "may_stay_open", where=v)
        for k in ("max_pressure_mpa", "search_mm", "edge_radius_mm"):
            _num(c, k, v, above=0)
        _num(c, "must_stay_closed", v, above=0, hi=1)
        _num(c, "friction", v, lo=0, hi=MAX_FRICTION)
        _num(c, "clearance_mm", v)
        if "edge_indentation" in c:
            if c["edge_indentation"] != "accept":
                raise ValueError(f"{v}: edge_indentation must be \"accept\" (or leave it out), got {c['edge_indentation']!r}")
            for bn in [c[k] for k in ("a", "b") if c.get(k) in spec["bodies"]] or spec["bodies"]:
                _may_dent(spec["bodies"][bn], f"{v}: edge_indentation \"accept\" needs body {bn!r}")
        for k in ("select_a", "select_b"):
            if k in c:
                _strict_select({"select": c[k]}, f"{v} {k}")
        for k in ("surface_a", "surface_b"):
            if k in c:
                _strict_shape(c[k], f"{v} {k}", shapes=("sphere", "cylinder"))
        if "rigid" in c:
            _strict_shape(c["rigid"], v + " rigid", extra=("inside", "move_mm"))
            if CM.flag(c["rigid"], "inside", where=v + " rigid") and "plane" in c["rigid"]:
                raise ValueError(f"{v} rigid: inside goes with a cylinder or a sphere")
            if "move_mm" in c["rigid"]:
                _vec(c["rigid"]["move_mm"], v + " rigid move_mm")
            extra = {"b", "select_b", "surface_b", "slave"} & set(c)
            if extra:
                raise ValueError(f"{v}: {sorted(extra)} cannot go with rigid")


def _may_dent(b, who):
    """a body whose edge may yield locally: known yield strength, known to be ductile, not hardened."""
    from .materials import MATERIALS
    m = b.get("material")
    sy = b.get("yield_mpa") or (MATERIALS.get(m) or {}).get("sy")
    if b.get("ductile") is False:
        raise ValueError(f"{who} to be ductile: a brittle material cracks at a pressed edge instead of yielding")
    if "ductile" not in b and m not in DUCTILE:
        raise ValueError(f"{who} to say \"ductile\": true (not cast iron, ceramic, glass, stone or a brittle plastic: those crack at a pressed edge instead of yielding)")
    if not sy:
        raise ValueError(f"{who} to have a yield strength (material or yield_mpa)")
    if sy > DENT_YIELD:
        raise ValueError(f"{who} to have a yield strength of at most {DENT_YIELD:g} MPa, got {sy:g}: a hardened edge may crack instead of yielding")


def _requirements(spec):
    con = [spec.get("auto_contact") or {}] if isinstance(spec["contacts"], str) else spec["contacts"]
    return spec.get("min_factor_of_safety") is not None or any(c.get(k) is not None for c in con for k in ("max_pressure_mpa", "must_stay_closed"))


def _normalise(spec):
    """accept the vocabulary of the 17 Dec 2026 version (see the module docstring); refuse a mix of old and new keys by name, and any unknown key."""
    if not isinstance(spec, dict):
        raise ValueError("the spec must be an object")
    spec = CM.without_private(spec)

    def rename(d, old, new, what):
        if old in d:
            if new in d:
                raise ValueError(f"{what} has both {old!r} (old name) and {new!r}: keep {new!r}")
            d[new] = d.pop(old)
    if "refine" in spec:
        raise ValueError("'refine' is not a key of the whole spec: use 'refine_factor' for the second mesh, 'refine_at' in a body for local size")
    rename(spec, "penetration_tol_mm", "max_penetration_mm", "spec")
    if "parts" in spec:
        parts = spec["parts"]
        if not isinstance(parts, (list, tuple)) or not all(isinstance(p, dict) and p.get("name") for p in parts):
            raise ValueError("'parts' must be a list of parts with names; use 'bodies': {name: {...}}")
        if len({p["name"] for p in parts}) < len(parts):
            raise ValueError("two parts have the same name; use 'bodies': {name: {...}}")
        spec["parts"] = {p["name"]: p for p in parts}
        rename(spec, "parts", "bodies", "spec")
    bodies = spec.get("bodies")
    if isinstance(bodies, dict):
        spec["bodies"] = {}
        for bn, b in bodies.items():
            if not isinstance(b, dict):
                raise ValueError(f"body {bn!r}: expected an object, got {b!r}")
            b = spec["bodies"][bn] = dict(b)
            if "refine" in b:
                if not isinstance(b["refine"], (list, tuple)):
                    raise ValueError(f"body {bn!r}: 'refine' as a size is ambiguous here: use 'refine_factor' (whole spec) or 'refine_at' (local)")
                new = []
                for r in b["refine"]:
                    CM.known_keys(r, {"point", "line", "h"}, f"body {bn!r} refine")
                    if "h" not in r or ("point" in r) == ("line" in r):
                        raise ValueError(f"body {bn!r}: 'refine' entry needs point or line, and h; use 'refine_at'")
                    new.append({"near": r["point"], "maxh_mm": r["h"]} if "point" in r else {"line": r["line"], "maxh_mm": r["h"]})
                b["refine"] = new
                rename(b, "refine", "refine_at", f"body {bn!r}")
    if isinstance(spec.get("contacts"), (list, tuple)):
        con = []
        for i, c in enumerate(spec["contacts"]):
            if not isinstance(c, dict):
                raise ValueError(f"contact {i + 1}: expected an object, got {c!r}")
            c = dict(c)
            if isinstance(c.get("slave"), dict) or "master" in c:
                if not (isinstance(c.get("slave"), dict) and isinstance(c.get("master"), dict)) or {"a", "b", "select_a", "select_b", "rigid"} & set(c):
                    raise ValueError(f"contact {i + 1} mixes old and new keys: use 'a', 'select_a', 'b', 'select_b' and 'slave': 'a' or 'b'")
                sl, ma = c.pop("slave"), c.pop("master")
                for side, d in (("slave", sl), ("master", ma)):
                    CM.known_keys(d, {"part", "select"}, f"contact {i + 1} {side}")
                    if len(d) < 2:
                        raise ValueError(f"contact {i + 1} {side}: needs part and select")
                c.update(a=sl["part"], select_a=sl["select"], b=ma["part"], select_b=ma["select"], slave="a")
            con.append(c)
        spec["contacts"] = con
    _strict(spec)
    return spec


def _volume(geo):
    """volume of a part in mm3 where it is quick to know, else None"""
    if isinstance(geo, dict):
        return float(abs(np.prod(np.subtract(*geo["box"])))) if "box" in geo else None
    if isinstance(geo, str):
        if not geo.lower().endswith((".step", ".stp")):
            return None
        from build123d import import_step
        try:
            geo = import_step(geo)
        except Exception:  # a broken file: the mesher says what is wrong with it
            return None
    v = getattr(geo, "volume", None)
    return float(v) if isinstance(v, (int, float)) else None


def _build(spec, base, scale=1.0, hot=None, most=math.inf):
    """scale < 1 refines every size in the spec; hot = {body: (points, sizes, first body)} asks for
    elements of scale x those sizes there, and for MIN_DOF_RATIO times the dofs and 1.2 x the contact facets of the first mesh."""
    spec = _normalise(spec)
    bodies, src = {}, []
    bl = spec["bodies"]
    for bn, d in bl.items():
        try:
            E, nu, sy, s = SF.material_props(d.get("material"), d.get("E_mpa"), d.get("nu"), d.get("yield_mpa"), d.get("values_from"))
        except KeyError as e:
            raise ValueError(f"body {bn!r}: unknown material {e}")
        if not (E > 0 and -1 < nu < 0.5):
            raise ValueError(f"body {bn!r}: E must be > 0 and -1 < nu < 0.5")
        CM.check_material(E, sy, f"body {bn!r}")
        src += [f"{bn}: {t}" for t in s]
        if "mesh" in d:  # Python API: a mesh dict, or a function of the size scale returning one
            mesh = d["mesh"](scale) if callable(d["mesh"]) else d["mesh"]
        else:
            if "geometry" not in d or "maxh_mm" not in d:
                raise ValueError(f"body {bn!r} needs geometry and maxh_mm")
            geo = d["geometry"]
            if isinstance(geo, str):
                geo = geo if os.path.isabs(geo) else os.path.join(base or ".", geo)
                if not os.path.exists(geo):
                    raise ValueError(f"body {bn!r}: no such file {geo}")
                solids = CM.count_solids(geo)
            else:
                shape = getattr(geo, "shape", geo)
                solids = 1 if isinstance(geo, dict) else len(shape.solids() if callable(getattr(shape, "solids", None)) else getattr(shape, "solids", [0]))
            if solids > 1 and d.get("bonded"):
                src.append(f"{bn}: the spec states that its {solids} solids are one part, welded where they touch")
            CM.require_bonded(solids, d.get("bonded", False), f"body {bn!r}")
            loc = [{**r, "maxh_mm": float(r["maxh_mm"])} for r in d.get("refine_at") or ()]
            much = DOFS_PER_CELL * (_volume(geo) or 0.0) / (float(d["maxh_mm"]) * scale) ** 3
            if much > MAX_BODY_DOFS:  # before the mesher is asked for a mesh that fills the memory
                raise TooLarge(f"body {bn!r} would have about {much:.2g} unknowns with maxh_mm {float(d['maxh_mm']):g}, more than {MAX_BODY_DOFS}: use a coarser maxh_mm with refine_at near the contact")
            points, sizes, b1 = hot[bn] if hot else ((), (), None)
            faces = [c[f"select_{x}"] for c in spec["contacts"] if isinstance(c, dict) for x in "ab" if c.get(x) == bn and f"select_{x}" in c]
            for k in range(7):  # a maxh above the size of the part, or of its features, says nothing: go on until the mesh really is finer
                c = scale * 0.8 ** k
                mesh = mesh_body(geo, float(d["maxh_mm"]) * c, [{**r, "maxh_mm": r["maxh_mm"] * c} for r in loc], float(d.get("grading", 0.3)), c,
                                 [(q, 1.2 * h * c) for q, h in zip(points, sizes)])  # Netgen's elements come out at about 0.8 x the size asked for
                if b1 is None:
                    break
                b = Body(bn, mesh, E, nu, sy)
                if b.basis.N >= MIN_DOF_RATIO * b1.basis.N and all(len(b.facets(q)) >= 1.2 * len(b1.facets(q)) for q in faces):
                    break
        b = bodies[bn] = Body(bn, mesh, E, nu, sy)
        if sum(x.basis.N for x in bodies.values()) > most:
            raise TooLarge(f"more than {most} dofs")
        for fx in d.get("fixes") or ():
            fx = dict(fx)
            b.fix(fx.pop("select"), **fx)
        for ld in d.get("loads") or ():
            ld = dict(ld)
            b.load(ld.pop("select"), **ld)
        CM.check_mirror(b, d.get("symmetry"), f"solid_contact: body {bn!r}")
    con, search = spec["contacts"], spec.get("search_mm")
    extra = dict(spec.get("auto_contact") or {})
    if isinstance(con, str):
        pairs = auto_pairs(bodies, search, {"may_stay_open": True, **extra})
    else:
        pairs = [Pair({"search_mm": search, **c}, bodies, c.get("name", f"contact{i + 1}")) for i, c in enumerate(con)]
    if len({p.name for p in pairs}) < len(pairs):
        raise ValueError("two contacts have the same name")
    seen = {}
    for p in pairs:  # the same two bodies facing each other through the same facets twice
        if p.M is None:
            continue
        for bn, f in p.qf.items():
            b = bodies[bn]
            t = seen.setdefault((frozenset(p.qf), bn), np.zeros(b.mesh.facets.shape[1]))
            t += np.bincount(f, p.qw, minlength=len(t))
            k = np.unique(f)
            if np.any(t[k] > 1.05 * b.facet_area(k)) and any(q is not p and set(q.qf) == set(p.qf) for q in pairs[: pairs.index(p)]):
                raise ValueError(f"contact {p.name!r} repeats faces of {bn!r} that another contact between the same bodies already has; list each contact once")
    return bodies, pairs, src


def solve_spec(spec, base=".", scale=1.0, hot=None, most=math.inf):
    """mesh, assemble and solve one contact spec; returns (ContactModel, result dict)."""
    bodies, pairs, src = _build(spec, base, scale, hot, most)
    cm = ContactModel(bodies, pairs)
    cm.check_held()
    cm.solve(spec.get("load_steps"))
    cm._closed_twice()
    res = {"label": LABEL, "size_scale": scale, "kkt": cm.kkt, "iterations": cm.iterations, "load_steps": cm.load_steps,
           "contacts": [{**cm.pair_result(p), "edges": cm.contact_edges(p)} for p in pairs], "bodies": {}, "material_source": src,
           "applied_force_n": cm.applied.tolist(), "fix_reaction_n": cm.react.tolist(), "rigid_surface_force_n": cm.rigid_force.tolist()}
    for p, c in zip(pairs, res["contacts"]):
        if p.spec.get("edge_indentation"):
            d = cm.dents(p, c["edges"], float(spec.get("min_factor_of_safety") or 1.0))
            if d:
                p.dent_lines = d.pop("lines")
                c["dent"] = d
    for p, c in zip(pairs, res["contacts"]):
        p.hz = cm.hertz(p)
        if p.hz:
            c["hertz"] = p.hz
    for bn, b in bodies.items():
        vm = b.von_mises(b.nodal_stress())
        away = cm.outside_dents(b)
        U = np.linalg.norm(b.u.reshape(-1, 3), axis=1)
        k = int(vm.argmax())
        d = {"dofs": int(b.basis.N), "tets": int(b.mesh.nelements), "E_mpa": b.E, "nu": b.nu, "rigid_modes_held_by_contact": int(b.R.shape[1]),
             "curved": b.curved, "elements_left_straight": int(b.straightened),
             "max_von_mises_mpa": float(vm[k]), "max_von_mises_at": b.mesh.p[:, k].tolist(),
             "max_von_mises_unaveraged_mpa": float(b.von_mises(b._corner).max()), "max_displacement_mm": float(U.max())}
        if not away.all():
            k = int(np.where(away, vm, -1.0).argmax())
            d.update(max_von_mises_with_dents_mpa=d["max_von_mises_mpa"], max_von_mises_mpa=float(vm[k]), max_von_mises_at=b.mesh.p[:, k].tolist())
        own, led, at = cm.rims(b)
        if len(led):
            k, j = int(np.where(away & own, vm, -1.0).argmax()), int(led.argmax())
            v, x = max((float(vm[k]), b.mesh.p[:, k].tolist()), (float(led[j]), at[j].tolist()), key=lambda t: t[0])
            d.update(max_von_mises_with_rims_mpa=d["max_von_mises_mpa"], max_von_mises_mpa=v, max_von_mises_at=x, at_support_rim=bool(led[j] > vm[k]))
        out, top, x = cm.hertz_split(b)
        if top:
            k = int(np.where(cm.judged(b), vm, -1.0).argmax())
            led, at = cm.rims(b)[1:]
            v, x, what = max(((top, x, "at_hertz"), (float(vm[k]), b.mesh.p[:, k].tolist(), ""), *([(float(led.max()), at[int(led.argmax())].tolist(), "at_support_rim")] if len(led) else [])), key=lambda t: t[0])
            d.update(max_von_mises_of_the_mesh_mpa=d["max_von_mises_mpa"], max_von_mises_mpa=v, max_von_mises_at=x, at_support_rim=what == "at_support_rim", at_hertz=what == "at_hertz")
        d["judged_displacement_mm"], d["idle_motion_mm"] = cm.idle(bn)
        d["max_strain"], d["max_rotation_rad"] = cm.strain(b)
        d["stress_roughness"], d["peak_beside_contact"] = cm.rough(b)
        if b.sy:
            d["yield_mpa"] = b.sy
            d["factor_of_safety_yield"] = float(b.sy / d["max_von_mises_mpa"]) if d["max_von_mises_mpa"] > 0 else math.inf
        res["bodies"][bn] = d
    return cm, res


# ---------------------------------------------------------------- the check
def _row(text, plain, ok, value, limit, op, unit, assumes, method):
    return {"text": text, "plain": plain, "pass": bool(ok), "value": value, "limit": limit, "op": op, "unit": unit, "method": method, "assumes": assumes}


def _fin(*v):
    return all(x is not None and np.isfinite(x) for x in v)


def _overlap_limit(p, peak):
    """default limit on the pointwise overlap, mm. MY CHOICE, the larger of
    (a) 5 % of how far the gap changes: overlap is small against the motion that closes the contact;
    (b) the overlap that would push back with a quarter of the peak pressure found. On an elastic half-space a surface wave of height d and
        wavelength L carries a pressure wave pi E* d / L (half-space closed form); the shortest wave a mesh of size h holds is L = 2h, so
        d = 0.25 peak 2h / (pi E*). This is the floor for faces that touch from the start, whose gap hardly changes. Meshes that settle
        leave 0.01-0.2 of the peak by this measure, always beside the edge of the contact (docs/benchmarks/solid_contact.md).
    A missed contact that hides under (b) would carry less than a quarter of the peak pressure already judged; with no pressure at all (b)
    is zero, so a contact the mesh missed altogether cannot hide."""
    load = p.qw * p.q_p
    h = float(load @ p.qh / load.sum()) if load.sum() > 0 else 0.0
    soft = sum((1 - b.nu ** 2) / b.E for b in (p.S, p.M) if b is not None)
    return max(MAX_OVERLAP * float(np.abs(p.qg - p.q_gap).max()), OVERLAP_PRESSURE * max(peak, 0.0) * 2 * h * soft / math.pi) + 1e-12 * p.S.scale


def contact_check(spec, base="."):
    """run one contact spec on two meshes and judge the finer one. Returns {"name", "pass", "rows", "result"}."""
    return _judge(spec, base)[0]


def _unsafe(coarse, fine, sign):
    """the finer value moved to the unsafe side (sign +1 up, -1 down) by the change between the meshes."""
    return fine + sign * abs(fine - coarse)


def _judge(spec, base, need_requirement=True):
    from phlasma.core.jobs import BadJob
    try:
        spec = _normalise(spec)
        if need_requirement and not _requirements(spec):
            raise ValueError("nothing to judge: give min_factor_of_safety, or max_pressure_mpa or must_stay_closed on a contact")
        fixed = [bn for bn, b in (spec.get("bodies") or {}).items() if "mesh" in b and not callable(b["mesh"])]
        if fixed:  # the same mesh twice would always look settled
            raise ValueError(f"body {fixed[0]!r}: a fixed mesh cannot be refined, so it cannot be checked; give geometry or a function of the size scale")
        fac = float(spec.get("refine_factor", REFINE_FACTOR))
        want_fos = spec.get("min_factor_of_safety")
        hot = lambda cm: {bn: (*cm.hot(b), b) for bn, b in cm.bodies.items()}  # noqa: E731
        try:
            cm, r1 = solve_spec(spec, base, 1.0, None, BIG_FIRST)
            cm, r2 = solve_spec(spec, base, 1.0 / fac, hot(cm))
        except TooLarge:  # the mesh asked for is as fine as this can afford: judge that one, against a coarser one
            cm = None
            cm, r1 = solve_spec(spec, base, fac)
            cm, r2 = solve_spec(spec, base, 1.0, {bn: (x, h / fac, b) for bn, (x, h, b) in hot(cm).items()})
        if want_fos is not None and not all("yield_mpa" in b for b in r2["bodies"].values()):
            raise ValueError("min_factor_of_safety needs a yield strength (material or yield_mpa) on every body")
    except (ValueError, KeyError, TypeError) as e:
        raise BadJob(f"solid_contact: {e}")
    res, retry = _rows(spec, fac, cm, r1, r2)
    why, meshes = "", 2
    while retry and all(r["pass"] or i in retry for i, r in enumerate(res["rows"])) and meshes < 2 + LOCAL_MESHES:
        try:  # only a peak inside its error band, or one that has not settled, stands in the way: finer elements at the peaks alone cost little
            at = {bn: cm.peaks(b) for bn, b in cm.bodies.items()} if not cm.edge_plan else {bn: (np.zeros((0, 3)), np.zeros(0)) for bn in cm.bodies}
            for bodies, _, points, h in cm.edge_plan:
                for bn in bodies:
                    at[bn] = np.vstack([at[bn][0], points]), np.r_[at[bn][1], np.full(len(points), h * LOCAL_CUT)]
            if not any(len(h) for _, h in at.values()):
                raise ValueError("the stress is even, so there is no peak to refine")
            cm3, r3 = solve_spec(spec, base, 1.0 / fac, {bn: (c, h / LOCAL_CUT * fac, None) for bn, (c, h) in at.items()}, LOCAL_MAX_DOFS)
            cut = min(_shrunk(cm3.bodies[bn], *at[bn]) for bn in at if len(at[bn][1])) if not cm.edge_plan else _edge_cut(cm.edge_plan, r3)
            if cut < LOCAL_MIN:
                raise ValueError(f"its elements at the peaks are only {cut:.2f}x smaller")
        except (ValueError, CM.SolidError) as e:
            why += f" A further mesh, finer at the peaks, was tried and given up: {e}."
            break
        meshes += 1
        cm, (res, retry) = cm3, _rows(spec, fac, cm3, r2, r3, cut)
        r2, why = r3, f" Judged on mesh {meshes}, made {cut:.2g}x finer at the peaks because mesh {meshes - 1} left a peak inside its error band or unsettled."
    for r in res["rows"]:
        if "error band" in r["text"]:
            r["text"] += why
    res["result"].update(first=r1, meshes=meshes)
    if spec.get("note"):
        res["result"]["note"] = spec["note"]  # recorded, never judged
    return res, cm


def _shrunk(b, c, h):
    """how many times smaller the elements of body b are around the points c, where they had the sizes h."""
    from scipy.spatial import cKDTree
    size = (6 * math.sqrt(2) * b.basis.dx.sum(axis=1)) ** (1 / 3)
    near = cKDTree(b.mesh.p[:, b.mesh.t].mean(axis=1).T).query(c)[1]
    return float(np.mean(h / size[near]))


def _rows(spec, fac, cm, r1, r2, cut=None):
    """judge the mesh of r2 against the one of r1; cut = how much finer it is at the peaks, when it is finer only there. Returns (the check's result,
    numbers of the rows that fail only because of the error band or because a peak has not settled)."""
    band, edge_band = (STRESS_BAND, EDGE_STRESS_BAND) if cut is None else (STRESS_BAND_LOCAL, EDGE_STRESS_BAND_LOCAL)
    name, want_fos, inside = spec.get("name", "contact"), spec.get("min_factor_of_safety"), []
    how = "P2 tets, segment-to-segment mortar contact with linear pressure, primal-dual active set"
    asm = ("linear elastic, small displacement, small sliding, " + ("Coulomb friction" if any(p.mu > 0 for p in cm.pairs) else "no friction")
           + "; " + LABEL + ("; " + "; ".join(r2["material_source"]) if r2["material_source"] else ""))
    rows, track = [], []  # track: (what, coarse, fine, excused): a local peak far from its limit is excused from the mesh limit
    far = lambda a, b, clears: bool(_fin(a, b) and clears(b + (PEAK_MARGIN if abs(b - a) <= CM.MAX_MESH_CHANGE * abs(a) else FAR_MARGIN) * abs(b - a)))  # noqa: E731
    row = lambda *a: rows.append(_row(*a, asm, how))  # noqa: E731
    k = r2["kkt"]
    solved = bool(r1["kkt"]["converged"] and k["converged"])
    kmax = max(k["max"], r1["kkt"]["max"])
    ok = solved and _fin(kmax) and kmax <= KKT_TOL
    note = "" if solved else ", NOT CONVERGED"
    thin = [c for c in r2["contacts"] + r1["contacts"] if c.get("hertz")]
    if not ok and thin:
        note += f"; {thin[0]['name']!r} touches at only {thin[0]['closed_nodes']} mesh nodes: refine_at that contact with maxh_mm {HERTZ_FACET * thin[0]['hertz']['half_width']:.2g}"
    if not _fin(k["out_of_balance_rel"]) or k["out_of_balance_rel"] > KKT_TOL:
        note += ", a body slides or lifts off: contact cannot hold its load"
    row(f"{name}: the contact solution must settle and balance to {KKT_TOL:g} (got {kmax:.1e}{note}).",
        "Do the forces balance, with no pulling across a contact and no overlap left?", ok, kmax, KKT_TOL, "<=", "relative")
    first = {c["name"]: c for c in r1["contacts"]}
    if spec["contacts"] == "auto":
        v = sum(c["closed_nodes"] > 0 for c in r2["contacts"])
        row(f"{name}: {v} of the {len(cm.pairs)} facing pairs found touch; at least 1 must.", "Do any of the parts touch?", solved and v >= 1, v, 1, ">=", "pairs")
        for nm in set(first) ^ {p.name for p in cm.pairs}:
            track.append((f"pair {nm} found on one mesh only", 1.0, math.inf, False))
    # edges: what the edge law says for every pair; plan: edges worth a finer mesh; fresh: pairs whose edges this mesh resolves and the one before did
    # not, so that comparing the two says nothing yet; soft: rows that one more mesh there may settle
    edges, every, plan, fresh, soft = [], [], [], [], []
    for p, c in zip(cm.pairs, r2["contacts"]):
        c1 = first.get(p.name, c)
        dent = c.get("dent")
        edges.append(None if dent else _edge_worst(p, c, c1))
        s, nm, E = p.spec, f"{name}/{p.name}", edges[-1]
        if E is None and not dent and _edge_worst(p, c1, c1) is not None:
            fresh.append((p, c))

        every.append(None if dent else _edge_worst(p, c, c1, True))  # with the resolved ones: the closed form then vouches for a peak that has not settled

        def finer(share=1.0, p=p, c=c, E=E, hope=True):  # a row that fails because of an edge the mesh does not resolve is worth a finer mesh there, if one can do it
            if hope:
                soft.append(len(rows) - 1)
            if solved and not rows[-1]["pass"] and E is not None and _edge_plan(cm, p, c, share, plan):
                inside.append(len(rows) - 1)
        # a contact patch smaller than the mesh can be missed or smeared on BOTH meshes, which the mesh-change row cannot see: count nodes
        v, full = c["closed_nodes"], c["closed_area_mm2"] > 0.999 * c["facing_area_mm2"]
        hz = c.get("hertz")
        if hz and (v or not s.get("may_stay_open")):
            row(f"{nm}: a {hz['kind']} contact, {hz['half_width']:.3g} mm to each side of its middle, facets {hz['facet']:.3g} mm. Its peak pressure {hz['pressure']:.4g} MPa and the stress below it are Hertz's closed form "
                f"for the force found here; it holds because no other face of a part lies within {hz['zone']:.3g} mm.", "Do the parts touch, and is the tiny contact patch worked out?", solved and v >= 1, v, 1, ">=", "nodes")
            c, c1 = ({**q, "peak_pressure_mpa": (q.get("hertz") or hz)["pressure"], "pressure_drop_beside_peak": 0.0} for q in (c, c1))
        elif v or not s.get("may_stay_open"):
            row(f"{nm}: {v} mesh nodes carry pressure; a contact patch needs at least {MIN_PATCH_NODES} (or the whole face) to be resolved.",
                "Do the parts touch, over an area the mesh can see?", solved and (v >= MIN_PATCH_NODES or (v > 0 and full)), v, MIN_PATCH_NODES, ">=", "nodes")
            finer()
        own = _overlap_limit(p, max(c["peak_pressure_mpa"], E["pressure"] if E is not None else dent["strip_pressure_mpa"] if dent else 0.0))
        own = max(own, hz["sink"]) if hz else own
        own = max(own, DENT_OVERLAP) if dent else own  # the peak an unresolved edge really has, not the mesh's
        lim = float(spec["max_penetration_mm"]) if spec.get("max_penetration_mm") is not None else own
        v = c["max_penetration_mm"]
        tell = (f" The facets are too big for the force to land in the right place: refine_at the contact with maxh_mm {HERTZ_FACET * hz['half_width']:.2g} is enough, its peak comes from the closed form."
                if hz and not v <= lim else "")
        row(f"{nm}: local overlap between the surfaces {v:.2e} mm must stay under {lim:.2e} mm.{CM.loosened(lim, own, 'overlap')}{tell}", "Do the parts stay out of each other?",
            solved and _fin(v) and v <= lim, v, lim, "<=", "mm")
        finer()
        sl, ln = cm.slide(p)
        if ln != math.inf:  # inf: no loaded patch, or no sliding
            row(f"{nm}: the loaded faces slide {sl:.3g} mm; this method keeps each point facing its first partner, so at most {100 * MAX_SLIDE:g} % of the patch "
                f"({MAX_SLIDE * ln:.3g} mm) is allowed. Move the parts to where they end up and run again if it is more.",
                "Do the parts stay where they were put, so the contact is worked out in the right place?", solved and sl <= MAX_SLIDE * ln, sl,
                MAX_SLIDE * ln, "<=", "mm")
        if dent:
            _dent_rows(row, nm, p, c, c1, solved, float(want_fos or 1.0))
            track.append((f"{p.name} mean pressure", c1["dent"]["mean_pressure_mpa"] if c1.get("dent") else math.inf, dent["mean_pressure_mpa"],
                          far(c1["dent"]["mean_pressure_mpa"] if c1.get("dent") else math.inf, dent["mean_pressure_mpa"], lambda q, p=p: q * (1 + PRESSURE_BAND) * float(want_fos or 1.0) <= min(b.sy for b in (p.S, p.M) if b is not None))))
        if s.get("max_pressure_mpa") is not None:
            raw, lim = c["peak_pressure_mpa"], float(s["max_pressure_mpa"])
            if dent:
                raw = dent["pressure_away_mpa"]
                c1 = {**c1, "peak_pressure_mpa": (c1.get("dent") or dent)["pressure_away_mpa"]}
            known_edge = bool(c["edges"])
            edge = c["pressure_drop_beside_peak"] > ROUGH_PRESSURE and not known_edge
            m = 1 + max(EDGE_PRESSURE_BAND if edge else PRESSURE_BAND, float(spec.get("pressure_error_band", 0)))
            u = _unsafe(c1["peak_pressure_mpa"], raw, 1)
            v = u * m
            inband = solved and _fin(v) and u <= lim < v and E is None
            if inband:
                inside.append(len(rows))
            sure = every[-1] is not None and every[-1]["pressure"] * (1 + max(EDGE_LAW_BAND, m - 1)) <= lim
            at_edge = E is not None and E["pressure"] * (1 + max(EDGE_LAW_BAND, m - 1)) or 0.0
            bare = E is not None and E["sharp"] and not E["stated"] and at_edge > lim  # no finite peak to put in a row
            said = _edge_text(p, E, at_edge, lim, "MPa") if E is not None else ""
            at_edge = 0.0 if bare else at_edge
            if bare and solved and _fin(v) and v <= lim:
                row(f"not judged: edge drawn sharp. {nm}: peak contact pressure.{said} The mesh gives {v:.4g} MPa with its error band (limit {lim:g} MPa), which says nothing about the edge.",
                    "Is the surface pressure where the parts touch low enough?", False, 1, 0, "<=", "sharp edges not judged")
            else:
                row(f"{nm}: peak contact pressure {max(v, at_edge):.4g} MPa ({raw:.4g} on the finer mesh, raised by the mesh change to {u:.4g} and by the known error band x {m:.3g}"
                    + (", for a peak at the edge of the contact that the mesh does not resolve" if edge else "") + (f"; {at_edge:.4g} at an edge" if at_edge else "") + ("; away from the accepted dent" if dent else "") + f") must be at most {lim:g} MPa.{said}"
                    + (f" INSIDE the known error band: {u:.4g} MPa clears the limit, but it is not proven. What would clear it: {'smaller elements (refine_at) at the edge of the contact, or ' if edge else 'a finer mesh, or '}"
                       f"a peak of at most {lim / m:.4g} MPa before the band." if inband else ""),
                    "Is the surface pressure where the parts touch low enough?", solved and _fin(v) and max(v, at_edge) <= lim, max(v, at_edge), lim, "<=", "MPa")
            finer(min(1.0, lim / at_edge) if at_edge else 1.0, hope=raw <= lim or sure)
            track.append((f"{p.name} peak pressure", c1["peak_pressure_mpa"], raw, E is not None or sure or far(c1["peak_pressure_mpa"], raw, lambda q, m=m, lim=lim: q * m <= lim)))
        if s.get("must_stay_closed") is not None:
            raw, lim = c["closed_fraction"], float(s["must_stay_closed"])
            v = _unsafe(c1["closed_fraction"], raw, -1)
            row(f"{nm}: {100 * v:.1f} % of the whole selected face of {p.first!r} stays in contact ({100 * raw:.1f} % on the finer mesh, lowered by the mesh change); "
                f"at least {100 * lim:g} % is required.", "Do the faces stay pressed together?",
                solved and _fin(v) and v >= lim, v, lim, ">=", "fraction")
            track.append((f"{p.name} closed fraction", c1["closed_fraction"], raw, False))
        over = float(np.abs(p.q_gap - p.qg).max())
        if over > p.search:
            row(f"{nm}: the gap changes by {over:.3g} mm, more than the {p.search:.3g} mm searched for contact; raise search_mm.",
                "Was the contact search wide enough?", False, over, p.search, "<=", "mm")
    deep, lim, what = cm.collisions()
    what = what + "; declare that contact or raise search_mm" if what else ("no body ends up inside another away from the declared contacts. "
                                                                            "A body folding onto itself is NOT checked")
    row(f"{name}: {what}.", "Do the parts run into each other anywhere else?", deep <= lim, deep, lim, "<=", "mm")
    for key, lim, unit, word in (("max_strain", MAX_STRAIN, "strain", "strain"), ("max_rotation_rad", MAX_ROTATION, "rad", "rotation")):
        worst = max(r2["bodies"], key=lambda b: r2["bodies"][b][key])
        v = r2["bodies"][worst][key]
        row(f"{name}: largest {word} {v:.3g} {'rad ' if unit == 'rad' else ''}in {worst!r} must stay under {lim:g}, or this small-deformation answer does not hold."
            + (" Strength was NOT judged: no yield strength given for any body." if word == "strain" and not any(d.get("yield_mpa") for d in r2["bodies"].values()) else ""),
            "Are the deformations small enough for this kind of calculation?", _fin(v) and v <= lim, v, lim, "<=", unit)
    known = [b for b, d in r2["bodies"].items() if d.get("yield_mpa")]
    unknown = [b for b in r2["bodies"] if b not in known]
    if known:  # asked for or not: a part that yields is not the elastic part solved here
        lim = float(want_fos or 1.0)
        stress = {b: (r1["bodies"][b]["max_von_mises_mpa"], r2["bodies"][b]["max_von_mises_mpa"], r2["bodies"][b]["yield_mpa"]) for b in known}
        mine = {b: [(E, p, c) for E, p, c in zip(edges, cm.pairs, r2["contacts"]) if b in p.sel] for b in known}
        edge = {b: r2["bodies"][b]["peak_beside_contact"] and r2["bodies"][b]["stress_roughness"] > ROUGH_STRESS and not any(c["edges"] for _, _, c in mine[b]) for b in known}
        mul = {b: 1 + max(edge_band if edge[b] else band, float(spec.get("stress_error_band", 0))) for b in known}
        plain = {b: y / _unsafe(a, f, 1) if _unsafe(a, f, 1) > 0 else (math.inf if f == 0 else math.nan) for b, (a, f, y) in stress.items()}
        fe = {b: x / mul[b] for b, x in plain.items()}
        law = {b: max(((E["von_mises"] * (1 + max(EDGE_LAW_BAND, float(spec.get("stress_error_band", 0)))), E, p, c) for E, p, c in mine[b] if E is not None), key=lambda t: t[0], default=None) for b in known}
        sure = {b: any(E is not None and p.sel.get(b) is not None for E, p in zip(every, cm.pairs)) and all(
            E is None or E["von_mises"] * (1 + max(EDGE_LAW_BAND, float(spec.get("stress_error_band", 0)))) * lim <= stress[b][2] for E, p in zip(every, cm.pairs) if b in p.sel) and r2["bodies"][b]["peak_beside_contact"] for b in known}
        fos = {b: min(x, stress[b][2] / law[b][0]) if law[b] else x for b, x in fe.items()}
        bare = [b for b in known if law[b] and law[b][1]["sharp"] and not law[b][1]["stated"] and law[b][0] * lim > stress[b][2]]  # no finite peak to put in a row
        need = stress[max(bare, key=lambda b: law[b][0] / stress[b][2])][2] / lim if bare else None
        unjudged = law[max(bare, key=lambda b: law[b][0] / stress[b][2])] if bare else None
        for b in bare:
            fos[b], law[b] = fe[b], None
        worst = min(fos, key=lambda b: -math.inf if math.isnan(fos[b]) else fos[b])
        v, d, u, m = fos[worst], r2["bodies"][worst], plain[worst], mul[worst]
        short = [b for b in known if not fos[b] >= lim]
        if all(f * lim <= y or sure[b] for b, (_, f, y) in stress.items()):
            soft.append(len(rows))
        inband = solved and min(fe.values()) < lim <= min(plain.values()) and not any(law[b] for b in short)
        if inband:
            inside.append(len(rows))
        said = ""
        if law[worst]:
            said = _edge_text(law[worst][2], law[worst][1], law[worst][0], stress[worst][2] / lim, "MPa von Mises")
        # every body that falls short does so at an edge the mesh does not resolve (or inside its band): a finer mesh there can settle it
        if solved and short and not inband and any(law[b] for b in short) and all(
                _edge_plan(cm, law[b][2], law[b][3], min(1.0, stress[b][2] / lim / law[b][0]), plan) if law[b] else plain[b] >= lim for b in short):
            inside.append(len(rows))
        if unjudged and solved and v >= lim:
            row(f"not judged: edge drawn sharp. {name}: factor of safety against yield.{_edge_text(unjudged[2], unjudged[1], unjudged[0], need, 'MPa von Mises')} The mesh gives {v:.3g} in {worst!r} "
                f"with its error band (at least {lim:g} needed), which says nothing about the edge.", "Is the material far enough from permanent denting?", False, 1, 0, "<=", "sharp edges not judged")
        else:
            row(f"{name}: factor of safety against yield {v:.3g} in {worst!r} ({d['factor_of_safety_yield']:.3g} on the finer mesh, lowered by the mesh change to {u:.3g} and by the known error band / {m:.3g}"
                + (", for a peak at the edge of a contact that the mesh does not resolve" if edge[worst] else "")
                + f"; von Mises {d['max_von_mises_mpa']:.4g} MPa, surface and interior" + (f", and {law[worst][0]:.4g} MPa at an edge" if law[worst] else "") + (", away from the accepted dents" if "max_von_mises_with_dents_mpa" in d else "") + (", led back to the rim of the support there" if d.get("at_support_rim") else "") + (", below the contact (Hertz's closed form, plus the stress of the mesh around it)" if d.get("at_hertz") else "") + f") must be at least {lim:g}"
                + (" (not asked for, but this elastic answer does not hold in a part that yields)" if want_fos is None else "") + "." + said
                + (f" INSIDE the known error band: {u:.3g} clears the limit, but it is not proven. What would clear it: {'smaller elements (refine_at) at the edge of the contact, or ' if edge[worst] else 'a finer mesh, or '}"
                   f"a factor of at least {lim * m:.3g} before the band." if inband else "")
                + (f" Strength was NOT judged for {', '.join(map(repr, unknown))}: no yield strength given." if unknown else ""),
                "Is the material far enough from permanent denting?", solved and not math.isnan(v) and v >= lim, v, lim, ">=", "")
        for b, (a, f, y) in stress.items():
            if f >= 0.2 * stress[worst][1]:
                track.append((f"{b} max von Mises", a, f, ((law[b] is not None or b in bare) and r2["bodies"][b]["peak_beside_contact"]) or sure[b] or far(a, f, lambda q, y=y, m=mul[b]: q * m * lim <= y)))
    big = max(r2["bodies"], key=lambda b: r2["bodies"][b]["max_displacement_mm"])
    lim, idle = float(spec.get("max_mesh_change", MAX_MESH_CHANGE)), ""
    a, b = (r["bodies"][big]["max_displacement_mm"] for r in (r1, r2))
    a_, b_ = (r["bodies"][big]["judged_displacement_mm"] for r in (r1, r2))
    ref = min(a, b)  # what is left may be far smaller than the motion of the whole: its change counts against the smaller of the two whole motions
    if abs(b - a) > lim * a and abs(b_ - a_) <= lim * ref:  # what has not settled is a motion that nothing drives
        idle = max(r2["bodies"], key=lambda b: max(r["bodies"][b]["idle_motion_mm"] for r in (r1, r2)))
        was, now = (r["bodies"][idle]["idle_motion_mm"] for r in (r1, r2))
        ball = any(c.get("hertz") and idle in (c["slave_body"], c["master_body"]) for c in r2["contacts"])
        idle = (f" Not counted: {idle!r} turns or shifts as a whole by {now:.2g} mm ({was:.2g} mm on the coarser mesh), "
                + ("as far as its ball or roller contact lets it, which facets of this size do not show." if ball else "in a direction in which no load pushes and no contact pushes back."))
        a, b = ref, ref + b_ - a_
    track.append((f"{big} max displacement", a, b, False))
    cm.edge_plan = plan
    change = [(t, abs(b / a - 1) if a else (0.0 if b == a else math.inf), x) for t, a, b, x in track]
    w = max((t for t in change if not t[2]), key=lambda t: t[1] if not math.isnan(t[1]) else math.inf)
    spared = [f"{t} ({100 * v:.2g} %)" for t, v, x in change if x and v > lim]
    spared = (f" Not counted: {', '.join(spared)}. A peak at a sharp edge need not settle, and moved by {PEAK_MARGIN:g}x that change ({FAR_MARGIN:g}x if it is above {100 * CM.MAX_MESH_CHANGE:g} %) it still clears its limit."
              if spared else "") + CM.loosened(lim, MAX_MESH_CHANGE, "mesh-change")
    hint = [p.name for p in cm.pairs if p.faceted and p.act.sum() > 3 and np.std(p.nodal_p[p.act]) > 0.3 * np.mean(p.nodal_p[p.act])]
    hint = f" Contact {hint[0]!r} has curved faces and uneven pressure: give surface_a / surface_b so the gap is measured to the true surface." if hint else ""
    if solved and w[1] > lim and w[0].endswith(("peak pressure", "max von Mises")):
        inside.append(len(rows))
    row(f"{name}: refining the mesh {f'{fac:g}x' if cut is None else f'{cut:.2g}x at the peaks'} changes the judged numbers by at most {100 * w[1]:.2g} % ({w[0]}); limit {100 * lim:g} %.{spared}{idle}{hint}",
        "Is the mesh fine enough to trust these numbers?", solved and _fin(w[1]) and w[1] <= lim, w[1], lim, "<=", "relative")
    if cut is not None:
        row(f"{name}: the last mesh has elements {cut:.2g}x smaller at the peaks (at least {LOCAL_MIN:g}x), or comparing the two proves nothing.",
            "Was the last mesh really finer?", cut >= LOCAL_MIN, cut, LOCAL_MIN, ">=", "ratio")
        if solved and fresh and all(_edge_plan(cm, p, c, 0.0, plan, True) for p, c in fresh):
            inside += [i for i in soft if not rows[i]["pass"]] + [len(rows) - 2]
        return _result(name, rows, r1, r2, change), inside
    dof = {b: d["dofs"] / r1["bodies"][b]["dofs"] for b, d in r2["bodies"].items()}
    b = min(dof, key=dof.get)
    facet, fb = min(((first[c["name"]]["facet_mm"][k] / h, f"{c['name']}, {k}") for c in r2["contacts"] if c["name"] in first for k, h in c["facet_mm"].items()),
                    default=(math.nan, "none"))
    row(f"{name}: the second mesh has {dof[b]:.2f}x the unknowns (least in {b!r}; at least {MIN_DOF_RATIO:g}x) and contact facets {facet:.2f}x smaller (least in {fb}; "
        f"at least {MIN_FACET_RATIO:g}x), or comparing the two proves nothing.", "Was the second mesh really finer?",
        dof[b] >= MIN_DOF_RATIO and facet >= MIN_FACET_RATIO, dof[b], MIN_DOF_RATIO, ">=", "ratio")
    return _result(name, rows, r1, r2, change), inside


def _dent_rows(row, nm, p, c, c1, solved, sf):
    """what stands in for the edge peak of a contact whose edge indentation is accepted: mean pressure, mean pressure beside the edge, reach of the yielded zone."""
    d, d1 = c["dent"], c1.get("dent") or {}
    up = lambda k, band: _unsafe(d1.get(k, math.inf), d[k], 1) * (1 + band) if d1.get(k) != d[k] else d[k] * (1 + band)  # noqa: E731
    sides = [b for b in (p.S, p.M) if b is not None]
    soft = min(sides, key=lambda b: b.sy)
    lim, what = soft.sy / sf, f"the yield strength of {soft.name!r} / {sf:g}"
    if p.spec.get("max_pressure_mpa") is not None and float(p.spec["max_pressure_mpa"]) < lim:
        lim, what = float(p.spec["max_pressure_mpa"]), "max_pressure_mpa"
    at = lambda x: "(" + ", ".join(f"{v:.4g}" for v in x) + ")"  # noqa: E731
    v = up("mean_pressure_mpa", PRESSURE_BAND)
    row(f"{nm}: edge indentation accepted: mean pressure over the loaded area {v:.4g} MPa ({d['mean_pressure_mpa']:.4g} on the finer mesh) must be at most {lim:.4g} MPa, {what}.",
        "Is the pressure low enough on average, so the face as a whole does not sink in?", solved and _fin(v) and v <= lim, v, lim, "<=", "MPa")
    v = up("strip_pressure_mpa", PRESSURE_BAND)
    row(f"{nm}: edge indentation accepted: mean pressure over the {d['strip_mm']:.3g} mm beside the edge ({100 * DENT_STRIP:g} % of the contact width, worst at {at(d['strip_at'])}) {v:.4g} MPa "
        f"must be at most {lim:.4g} MPa, {what}.", "Is the pressure low enough beside the edge, so only the very edge gives way?", solved and _fin(v) and v <= lim, v, lim, "<=", "MPa")
    v = up("zone_share", EDGE_LAW_BAND)
    row(f"{nm}: edge indentation accepted: at {sf:g} x the load yielding reaches about {d['zone_mm']:.2g} mm from the edge of {d['zone_body']!r} at {at(d['zone_at'])} (closed form), {100 * v:.3g} % of the "
        f"smaller of contact width {d['width_mm']:.3g} mm and thinnest section under that edge {d['section_mm']:.3g} mm; at most {100 * DENT_SHARE:g} % (our own choice).",
        "Is the dent at the edge tiny against the part?", solved and _fin(v) and v <= DENT_SHARE, v, DENT_SHARE, "<=", "fraction")
    row(f"{nm}: edge indentation accepted by the spec: a small permanent dent at the pressed edge. NOT covered: fatigue, fretting, brittle materials, hardened fits and sealing faces. "
        f"Taken as ductile: {', '.join(repr(b.name) for b in sides)}.", "Is a small dent at the pressed edge acceptable for this material?", True, 0, 0, "<=", "brittle parts")


def _edge_worst(p, c, c1, every=False):
    """what _edge_peak gives for the worst edge of pair p that the mesh does not resolve (every: of all its edges), raised by its change from the coarser mesh; None without one."""
    def worst(edges):
        best = None
        for e in edges:
            R = e["radius"] or p.spec.get("edge_radius_mm") or SHARPEST
            q, vm, zone = _edge_peak(p, e, float(R))
            if (every or e["facet"] * EDGE_RESOLVED > zone) and (best is None or q > best["pressure"]):
                best = {**e, "pressure": q, "von_mises": vm, "zone": zone, "used": float(R), "stated": bool(e["sharp"] and p.spec.get("edge_radius_mm"))}
        return best
    a, b = worst(c1.get("edges") or ()), worst(c["edges"])
    if a is not None and b is not None:
        for k in ("pressure", "von_mises"):
            b[k] = _unsafe(a[k], b[k], 1)
    return b


DENT_OFFER = ('if a small permanent dent at this edge is acceptable (ductile metal, no fatigue, fretting, hardened fit or sealing face there), set "edge_indentation": "accept" '
              "on the contact: the mean pressure and the reach of the dent are then judged instead.")


def _edge_text(p, e, value, lim, unit):
    """one or two sentences on an edge the mesh does not resolve: where, what was assumed, and, where it fails, what would clear it."""
    where = f"the edge of {e['body']!r} at ({', '.join(f'{x:.4g}' for x in e['at'])})"
    if e["sharp"] and not e["stated"]:
        if value <= lim:
            return f" {where[0].upper() + where[1:]} is drawn perfectly sharp, where the stress has no finite peak; {value:.4g} {unit} is for a radius of {SHARPEST:g} mm, sharper than any machined edge."
        need = e["used"] * (value / lim) ** 3
        return (f" {where[0].upper() + where[1:]} is drawn PERFECTLY SHARP: the stress there has no finite peak. Two ways out: (1) give the contact its real edge_radius_mm, or draw it "
                f"({need:.2g} mm or more would clear this limit by the closed form for a rounded punch edge); (2) {DENT_OFFER}")
    src = "stated by the spec" if e["stated"] else "as drawn"
    say = (f" The mesh does not resolve {where}, radius {e['used']:.3g} mm {src}: its peak sits in {e['zone']:.2g} mm, the facets there are {e['facet']:.2g} mm. {value:.4g} {unit} is the closed form "
           "for a rounded punch edge with the line force found here, which is on the safe side.")
    return say if value <= lim else say + (f" NOT PROVEN to clear the limit: that takes elements of {e['zone'] / EDGE_RESOLVED:.2g} mm along this edge, or a radius of {e['used'] * (value / lim) ** 3:.2g} mm. Or {DENT_OFFER}")


def _edge_plan(cm, p, c, share, plan, again=False):
    """add the unresolved edges of pair p whose peak passes `share` of the worst one to the plan for a finer mesh (again: all its edges,
    resolved already, for a mesh to compare with). False if no mesh within LOCAL_MAX_DOFS can resolve them."""
    todo = []
    for e in c["edges"]:
        R = e["radius"] or p.spec.get("edge_radius_mm")
        if not R:
            return False
        q, _, zone = _edge_peak(p, e, float(R))
        if again or e["facet"] * EDGE_RESOLVED > zone:
            todo.append((q, zone, e))
    top = max(t[0] for t in todo)
    todo = [t for t in todo if t[0] > 0.8 * share * top]
    h = min(t[2]["facet"] for t in todo) / EDGE_AGAIN / NETGEN_OVER
    if not again:
        h = min(h, min(t[1] for t in todo) / EDGE_RESOLVED / NETGEN_OVER)
    # the mesh after this one, to compare with, is finer still: do not start what cannot be finished
    last = EDGE_DOFS * sum(t[2]["length"] for t in todo) / h * (1 if again else EDGE_AGAIN)
    if last + (0 if again else sum(b.basis.N for b in cm.bodies.values())) > LOCAL_MAX_DOFS:
        return False
    for _, zone, e in todo:
        if any(name == p.name and old is e for _, (name, old), _, _ in plan):
            continue
        at, t, m, n = (np.array(e[k]) for k in ("at", "along", "inward", "normal"))
        k = np.linspace(-0.5, 0.5, int(math.ceil(e["length"] / h)) + 1)[:, None] * e["length"] * t
        plan.append((list(p.sel), (p.name, e), np.vstack([at + k - a * zone * m + b * zone * n for a in (-0.5, 0, 0.5, 1) for b in (-0.5, 0, 0.5)]), h))
    return True


def _edge_cut(plan, r3):
    """how many times smaller the facets at the planned edges came out on the mesh of r3; the least of them, 0 for an edge that is not found again."""
    out = []
    for _, (pair, e), _, _ in plan:
        new = [q for c in r3["contacts"] if c["name"] == pair for q in c["edges"] if q["body"] == e["body"]]
        q = min(new, key=lambda q: np.linalg.norm(np.subtract(q["at"], e["at"])), default=None)
        out.append(e["facet"] / q["facet"] if q is not None and np.linalg.norm(np.subtract(q["at"], e["at"])) < e["length"] else 0.0)
    return min(out)


def _result(name, rows, r1, r2, change):
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows,
            "result": {"label": LABEL, "coarse": r1, "fine": r2, "mesh_change": {t: v for t, v, _ in change}}}


def solid_contact(job, out, log, **opts):
    """3D small-sliding contact between elastic solids, or a solid and a rigid plane/cylinder/sphere (mortar, P2 tets): peak contact pressure,
    closed area, factor of safety, KKT and force balance, on two meshes; simulation only.

    job: see the module docstring. Writes solid_contact.json, .npz and .vtu per body,
    and solid_contact_pressure.npz (finer mesh)."""
    res, cm = _judge(job, job.get("_dir") or ".", need_requirement=False)
    os.makedirs(out, exist_ok=True)
    files = cm.write(out)
    path = os.path.join(out, "solid_contact.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, default=float)
    fine = res["result"]["fine"]
    log("solid_contact_solved", ok=res["pass"], iterations=fine["iterations"])
    checks = {f"row{i + 1}": {"pass": r["pass"], "value": r["value"], "limit": r["limit"], "text": r["text"]} for i, r in enumerate(res["rows"])}
    # names of the 17 Dec 2026 version, for readers that still use them
    k, over = fine["kkt"], [r for r in res["rows"] if "local overlap" in r["text"]]
    worst = max(over, key=lambda r: r["value"] / r["limit"] if r["limit"] else math.inf)
    err = max(k["global_force_error_rel"], k["body_force_moment_error_rel"], k["out_of_balance_rel"])
    checks.update({"equilibrium": {"pass": err < 1e-6, "rel_error": err},
                   "penetration": {"pass": all(r["pass"] for r in over), "max_mm": worst["value"], "tol_mm": worst["limit"]},
                   "no_tensile_contact": {"pass": k["converged"] and k["max_tension_rel"] <= KKT_TOL}})
    asked = _requirements(_normalise(job))
    checks["requirement_given"] = {"pass": asked, "text": "the job states what it must hold: min_factor_of_safety, max_pressure_mpa or must_stay_closed"}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"max_contact_pressure_mpa": max(c["peak_pressure_mpa"] for c in fine["contacts"]),  # name used by the 17 Dec 2026 version
                        "peak_pressure_mpa": max(c["peak_pressure_mpa"] for c in fine["contacts"]),
                        "min_closed_fraction": min(c["closed_fraction"] for c in fine["contacts"]),
                        "max_von_mises_mpa": max(b["max_von_mises_mpa"] for b in fine["bodies"].values()),
                        "requirement_given": asked, "label": LABEL}}
