"""Gauge: how far is a Coat from the two retailer photos, in millimetres. Measurement only, nothing here fits or passes.

  outline(view)        coat mask and sub-pixel outline from a photo (shadow, cords and header text excluded, neck lining included)
  silhouette(coat, v)  the same for a Coat, orthographic, on the same grid
  score(coat)          IoU, contour distance, signed edge error by height (body / sleeve / shoulder), top and hem lines, landmarks
  text(score)          the same as a printable table

View coordinates: u = mm to the image right of the centre line (front: u = -x, back: u = +x), z up. Edge errors are signed
so that + means the coat is too big there (sticks out past the photo) and - means it falls short.
Side names are image sides: 'left' of the front view is the wearer's right.
Photo edge accuracy is about half a pixel (0.6 mm) on lit edges, 1 px where the drop shadow touches the hem.
"""
import os
from fnmatch import fnmatchcase
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from . import frame

REF = os.environ.get("PHLASMA_COAT_REF", "/home/user/work/ref")     # private reference photos, never in the repo
STEP = frame.MM_PER_PX / 2                                          # measuring grid, mm
U = np.arange(-400, 400, STEP)                                      # grid columns, mm right of centre
Z = np.arange(960, -50, -STEP)                                      # grid rows, mm up
HEADER_PX = 130        # the shop's header is above this row
EDGE_LEVEL = 105.0     # leather is < 95, the drop shadow next to it is > 113, in 8-bit luminance
CORD_MM = 15.0         # anything narrower that hangs below a cuff is a zip-pull cord
Z_SHOULDER = 790.0     # above this the outline is shoulder / epaulette / collar


def path(view):
    return os.path.join(REF, f"{view}.jpg")


def load(view_or_path):
    from PIL import Image
    p = path(view_or_path) if view_or_path in ("front", "back") else view_or_path
    return np.asarray(Image.open(p).convert("RGB"))


def px_to_uz(px, view):
    p = (frame.front if view == "front" else frame.back)(px)
    return p * [-1.0 if view == "front" else 1.0, 1.0]


def uz_to_px(u, z, view):
    return frame.to_front_px(-np.asarray(u), z) if view == "front" else frame.to_back_px(u, z)


# ---- masks -------------------------------------------------------------------------------------------------------------
def _largest(m):
    lab, n = ndi.label(m)
    return lab == 1 + int(np.argmax(ndi.sum_labels(m, lab, np.arange(1, n + 1)))) if n else m


def _disk(r):
    y, x = np.mgrid[-int(r):int(r) + 1, -int(r):int(r) + 1]
    return x * x + y * y <= r * r


def coat_mask(rgb):
    """(mask, luminance with everything that is not coat edge cleaned away) at photo resolution."""
    lum = np.asarray(rgb, float)[..., :3] @ [0.299, 0.587, 0.114]
    lum[:HEADER_PX] = 255
    m = ndi.binary_fill_holes(_largest(lum < EDGE_LEVEL))
    # cords: what an opening wider than a cord removes, kept only if it is long and hangs free (rounded corners are not)
    op = ndi.binary_opening(m, _disk(CORD_MM / frame.MM_PER_PX / 2))
    lab, n = ndi.label(m & ~op, np.ones((3, 3)))
    for i, s in enumerate(ndi.find_objects(lab), 1):
        part = lab[s] == i
        if s[0].stop - s[0].start > 18 and part.sum() > 40 and s[0].start > 740:
            m[s] &= ~part
    m = _largest(m)
    inside = ndi.binary_erosion(m, iterations=2)
    near = ndi.binary_dilation(m, iterations=1)
    f = np.where(inside, 0.0, np.where(near, lum, 255.0))
    f = np.where(m, np.minimum(f, EDGE_LEVEL - 1), np.maximum(f, EDGE_LEVEL + 1))
    return m, f


def contours(f, level):
    """Marching squares, ordered closed loops of (row, col) with sub-pixel crossings, longest first. f < level is inside."""
    f = np.pad(np.asarray(f, float), 1, constant_values=level + 1e3) - level
    f[f == 0] = 1e-9
    H, W = f.shape; s = f < 0
    hid = np.arange(H * W).reshape(H, W); vid = hid + H * W        # edge (r,c)-(r,c+1) and (r,c)-(r+1,c)
    P = np.full((2 * H * W, 2), np.nan)
    r, c = np.nonzero(s[:, :-1] != s[:, 1:]); t = f[r, c] / (f[r, c] - f[r, c + 1]); P[hid[r, c]] = np.c_[r, c + t]
    r, c = np.nonzero(s[:-1] != s[1:]); t = f[r, c] / (f[r, c] - f[r + 1, c]); P[vid[r, c]] = np.c_[r + t, c]
    a, b, d, e = s[:-1, :-1], s[:-1, 1:], s[1:, 1:], s[1:, :-1]     # corners clockwise from top left
    top, right, bot, left = hid[:-1, :-1], vid[:-1, 1:], hid[1:, :-1], vid[:-1, :-1]
    side, corner = [top, right, bot, left], [a, b, d, e]
    nxt = np.full(2 * H * W, -1)
    for i in range(4):                                             # walk with the inside on the right
        enter = ~corner[i] & corner[(i + 1) % 4]                   # outside -> inside along side i, clockwise
        done = ~enter
        for k in (1, 2, 3):
            j = (i + k) % 4
            hit = ~done & corner[j] & ~corner[(j + 1) % 4]
            nxt[side[i][hit]] = side[j][hit]; done |= hit
    loops = []; todo = nxt.copy()
    for st in np.nonzero(nxt >= 0)[0]:
        if todo[st] < 0: continue
        L, k = [], st
        while todo[k] >= 0:
            L.append(k); k2 = todo[k]; todo[k] = -1; k = k2
        loops.append(P[L] - 1)
    return sorted(loops, key=len, reverse=True)


_cache = {}


def outline(view, rgb=None):
    """dict(mask on the (Z, U) grid, outline (n, 2) in (u, z) mm, px outline in photo pixels)."""
    if rgb is None and view in _cache: return _cache[view]
    m, f = coat_mask(load(view) if rgb is None else rgb)
    px = contours(f, EDGE_LEVEL)[0][:, ::-1]
    UU, ZZ = np.meshgrid(U, Z)
    q = uz_to_px(UU.ravel(), ZZ.ravel(), view)
    g = ndi.map_coordinates(f, [q[:, 1], q[:, 0]], order=1, cval=255).reshape(UU.shape) < EDGE_LEVEL
    out = dict(view=view, mask=g, outline=px_to_uz(px, view), px=px, px_mask=m)
    if rgb is None: _cache[view] = out
    return out


def view_points(P, view):
    P = np.asarray(P, float)
    return np.c_[-P[:, 0] if view == "front" else P[:, 0], P[:, 2]]


def silhouette(coat, view, pick=None):
    """Mask of the coat (or of the panels for which pick(name) is true) on the (Z, U) grid."""
    from .show import raster
    Vs, Fs, k = [], [], 0
    for p in coat.panels.values():
        if pick is None or pick(p.name):
            q = view_points(p.V, view); Vs.append(q); Fs.append(np.asarray(p.F) + k); k += len(q)
    if not Vs: return np.zeros((len(Z), len(U)), bool)
    q = np.vstack(Vs)
    X = np.c_[(q[:, 0] - U[0]) / STEP + 0.5, (Z[0] - q[:, 1]) / STEP + 0.5, np.zeros(len(q))]
    return raster(X, np.vstack(Fs), len(U), len(Z))[0] >= 0


def mask_outline(m):
    g = ndi.gaussian_filter(np.where(m, 0.0, 1.0), 0.7)
    c = contours(g, 0.5)[0]
    return np.c_[U[0] + c[:, 1] * STEP, Z[0] - c[:, 0] * STEP]


# ---- photo edges that are not on the silhouette, read off the photo (px) ------------------------------------------------
# front: visible inner edge of each sleeve, lying over the body. back: visible body edge, lying over each sleeve.
SLEEVE_INNER_FRONT = dict(
    left=[(219, 480), (211, 523), (203, 580), (200.5, 601), (198.5, 640), (198, 680), (199.5, 700), (201, 760), (204, 808)],
    right=[(551, 424), (558, 466), (563, 520), (569, 570), (571.5, 620), (574, 680), (577.5, 755), (577.5, 812)])
BODY_EDGE_BACK = dict(
    left=[(208, 440), (192, 508), (185, 556), (186, 646), (180, 700), (174, 740), (169, 778)],
    right=[(571, 480), (571, 530), (580, 590), (581, 640), (582, 700), (588, 740), (592, 780), (593, 804)])
CUFF_LOW = dict(front=dict(left=818, right=826), back=dict(left=784, right=806))      # lowest cuff pixel row

# ---- landmarks -------------------------------------------------------------------------------------------------------------
# name: (view, kind, photo px, coat features in order of preference, toward)
#   kind 'curve': the coat polyline is compared with the photo polyline along its length
#   kind 'corner': the coat corner is the point of the feature furthest along `toward` (image right, up)
#   kind 'point': centroid of the feature (snaps);  'start' / 'end': end of the feature nearest the photo point
# features: 'line:<pattern>' matches coat.lines names, '<panel pattern>.<edge pattern>' matches panel edges. Patterns are
# fnmatch style, case folded. Other modules name their own parts: add the name here, or pass names={landmark: [features]}.
_D = [(373, 444), (400, 443.5), (432, 447.5), (460, 456.5), (490, 469), (516, 486), (540, 506), (560, 534), (568, 558), (571, 580),
      (569.5, 604), (562, 628), (546, 652), (520, 670), (496, 680), (476, 682.5), (450, 680), (424, 673.5), (400, 669), (388, 646),
      (376, 621), (377, 570), (376, 500), (373, 444)]
LANDMARKS = {
    # collar (R = wearer's right = image left in the front view)
    "collar_point_R": ("front", "corner", [(235, 294)], ["line:collar*edge*", "collar*.outer*", "collar*.fall*", "collar*.*"], (-1, -1)),
    "collar_point_L": ("front", "corner", [(517, 309.5)], ["line:collar*edge*", "collar*.outer*", "collar*.fall*", "collar*.*"], (1, -1)),
    "collar_snap_R": ("front", "point", [(246.5, 284.5)], ["line:*collar*snap*r", "line:snap*collar*r"], None),
    "collar_snap_L": ("front", "point", [(506, 299)], ["line:*collar*snap*l", "line:snap*collar*l"], None),
    # lapels
    "lapel_point_R": ("front", "corner", [(269, 333)], ["line:lapel*r*edge*", "lapel_r*.*", "front_r.lapel*"], (-1, 0)),
    "lapel_point_L": ("front", "corner", [(481.5, 341)], ["line:lapel*l*edge*", "lapel_l*.*", "front_l.lapel*"], (1, 0)),
    "lapel_snap_R": ("front", "point", [(282, 334)], ["line:*lapel*snap*r", "line:snap*lapel*r"], None),
    "lapel_snap_L": ("front", "point", [(469.5, 339.5)], ["line:*lapel*snap*l", "line:snap*lapel*l"], None),
    "fold_R": ("front", "curve", [(351, 294), (358, 320), (364, 342), (369, 366), (374.5, 390)], ["front_r.roll"], None),
    "fold_L": ("front", "curve", [(408, 294), (404, 310), (390, 344), (382, 360), (374.5, 390), (362, 422), (351, 447)], ["front_l.roll"], None),
    "V_bottom": ("front", "cross", [(374.5, 390)], ["front_r.roll", "front_l.roll"], None),
    # front closure
    "front_edge_L": ("front", "curve", [(354, 825), (359, 892), (364, 945)], ["front_l.edge"], None),
    "main_zip": ("front", "curve", [(343.5, 480), (344.5, 500), (349, 600), (349.5, 700), (349, 800), (348.5, 822)], ["line:main_zip_r", "line:main_zip"], None),
    "zip_lapel_L": ("front", "curve", [(350, 453), (410, 407), (471, 360)], ["line:main_zip_l"], None),
    # D panel and pockets
    "D_panel": ("front", "curve", _D, ["line:d_panel*edge*", "line:d_panel*", "d_panel*.outline", "d_panel*.*"], None),
    "D_zip": ("front", "curve", [(403.5, 466), (405.5, 620)], ["line:zip_d_zip", "line:d_zip"], None),
    "patch_BR": ("front", "corner", [(430, 641)], ["line:pocket_edge", "pocket.outline"], (-1, -1)),
    "patch_BL": ("front", "corner", [(519, 642)], ["line:pocket_edge", "pocket.outline"], (1, -1)),
    "flap_TR": ("front", "corner", [(426, 517)], ["line:flap*edge*", "flap*.*"], (-1, 1)),
    "flap_TL": ("front", "corner", [(524.5, 514.5)], ["line:flap*edge*", "flap*.*"], (1, 1)),
    "flap_tip": ("front", "corner", [(474, 573)], ["line:flap*edge*", "flap*.*"], (0, -1)),
    "flap_snap": ("front", "point", [(474, 555.5)], ["line:*flap*snap*", "line:snap*flap*"], None),
    "chest_zip_in": ("front", "start", [(427, 416)], ["line:*chest*zip*", "line:zip*chest*"], None),
    "chest_zip_out": ("front", "end", [(525, 388)], ["line:*chest*zip*", "line:zip*chest*"], None),
    "slant_zip_top": ("front", "start", [(277.5, 501.5)], ["line:zip_hand_r_zip"], None),
    "slant_zip_low": ("front", "end", [(227, 658)], ["line:zip_hand_r_zip"], None),
    "welt_R_top_in": ("front", "corner", [(266, 711)], ["line:welt*r*edge*", "welt_r*.*"], (1, 1)),
    "welt_R_low_out": ("front", "corner", [(201, 820)], ["line:welt*r*edge*", "welt_r*.*"], (-1, -1)),
    "welt_L_top_in": ("front", "corner", [(490, 718.5)], ["line:welt*l*edge*", "welt_l*.*"], (-1, 1)),
    "welt_L_low_out": ("front", "corner", [(561, 831)], ["line:welt*l*edge*", "welt_l*.*"], (1, -1)),
    # hem, front
    "hem_corner_R": ("front", "corner", [(166, 949)], ["side_r.hem"], (-1, 0)),
    "hem_corner_L": ("front", "corner", [(607.5, 962)], ["side_l.hem"], (1, 0)),
    "hem_front_R": ("front", "curve", [(174, 953), (200, 967), (230, 980), (270, 986.5), (310, 986), (336, 980), (364, 950)], ["front_r.hem"], None),
    "hem_front_L": ("front", "curve", [(365, 949), (380, 962.5), (402.5, 974), (452, 974.5), (515, 980), (565, 977.5), (590, 971)], ["front_l.hem"], None),
    "side_seam_R": ("front", "curve", [(190, 830), (184, 870), (179, 910), (174, 950)], ["front_r.side"], None),
    "side_seam_L": ("front", "curve", [(584, 840), (587, 900), (590, 967)], ["front_l.side"], None),
    # armholes and cuffs, front
    "armhole_front_R": ("front", "curve", [(202.5, 250), (210, 295), (217.5, 350), (220, 400)], ["front_r.armhole"], None),
    "armhole_front_L": ("front", "curve", [(560, 262), (552, 277), (547, 310), (545, 350), (548, 400)], ["front_l.armhole"], None),
    "cuff_out_R": ("front", "corner", [(117.5, 815)], ["line:cuff*r*edge*", "cuff_r*.*", "sleeve_top_r.bottom"], (-1, -0.2)),
    "cuff_in_R": ("front", "corner", [(204, 816)], ["line:cuff*r*edge*", "cuff_r*.*", "sleeve_*_r.bottom"], (1, -0.2)),
    "cuff_out_L": ("front", "corner", [(665, 820)], ["line:cuff*l*edge*", "cuff_l*.*", "sleeve_top_l.bottom"], (1, -0.2)),
    "cuff_in_L": ("front", "corner", [(583, 819)], ["line:cuff*l*edge*", "cuff_l*.*", "sleeve_*_l.bottom"], (-1, -0.2)),
    # back (image left = wearer's left)
    "yoke_V": ("back", "corner", [(386.5, 337.5)], ["yoke.yoke_i?"], (0, -1)),
    "yoke_L": ("back", "curve", [(208, 306), (230, 305), (272, 310), (288, 311.5), (330, 321.5), (363, 331.5), (386.5, 337.5)], ["yoke.yoke_[oi]l"], None),
    "yoke_R": ("back", "curve", [(570, 310), (547, 311), (497, 315), (447, 321.5), (422, 328), (405, 333), (386.5, 337.5)], ["yoke.yoke_[oi]r"], None),
    "neck_back": ("back", "curve", [(322, 198), (355, 206.5), (390, 208.5), (405, 208), (430, 206), (455, 201.5)], ["yoke.neck_?"], None),
    "dart_L": ("back", "curve", [(221.5, 306.5), (230, 350), (236, 400), (242, 450), (249, 500), (255, 548), (262, 600)], ["back_center.dart_l"], None),
    "dart_R": ("back", "curve", [(554, 311.5), (546.5, 348), (536, 400), (528, 444), (518, 504), (510, 552), (501, 600)], ["back_center.dart_r"], None),
    "princess_L": ("back", "curve", [(206, 412), (218, 450), (223, 490), (225, 530), (225.5, 580), (225, 600), (224, 640), (220, 700), (215, 750), (209, 800), (203, 850), (196, 906), (190, 950)], ["side_l.princess_[ul]"], None),
    "princess_R": ("back", "curve", [(557, 440), (550, 480), (544, 520), (540, 544), (538.5, 600), (538.5, 640), (539.5, 700), (543, 770), (546, 840), (549, 890), (550.5, 960)], ["side_r.princess_[ul]"], None),
    "waist_L": ("back", "curve", [(224, 602), (270, 602), (310, 605), (380, 608)], ["skirt_l.waist_[oi]"], None),
    "waist_R": ("back", "curve", [(380, 608), (430, 608.5), (500, 606), (537, 608.5)], ["skirt_r.waist_[oi]"], None),
    "centre_back": ("back", "curve", [(380.5, 612), (380, 700), (379, 770)], ["skirt_r.cb"], None),
    "hem_back_corner_L": ("back", "corner", [(151, 937)], ["side_l.hem"], (-1, 0)),
    "hem_back_corner_R": ("back", "corner", [(609, 959)], ["side_r.hem"], (1, 0)),
    "hem_back_L": ("back", "curve", [(190, 952), (240, 962), (300, 972), (350, 978), (380, 979)], ["skirt_l.hem"], None),
    "hem_back_R": ("back", "curve", [(380, 971), (430, 964), (460, 957), (490, 953), (510, 956), (540, 965), (550, 967)], ["skirt_r.hem"], None),
    "armhole_back_L": ("back", "curve", [(203, 270), (211, 298), (211, 323), (209.5, 360), (207.5, 398)], ["yoke.armhole_l", "back_side_l.armhole"], None),
    "armhole_back_R": ("back", "curve", [(580, 266.5), (571, 306.5), (568, 320), (567.5, 340), (568, 373), (564, 398)], ["yoke.armhole_r", "back_side_r.armhole"], None),
    "sleeve_seam_L": ("back", "curve", [(211, 326), (196.5, 341.5), (186.5, 358), (176.5, 380), (170, 400), (160, 430), (151, 464), (145, 490), (140, 524)], ["sleeve_upper_l.last", "sleeve_lower_l.last"], None),
    "sleeve_seam_R": ("back", "curve", [(568, 328), (588, 350), (605, 371.5), (621, 398)], ["sleeve_upper_r.last"], None),
    "elbow_L": ("back", "curve", [(151, 464), (169, 473), (188, 482)], ["sleeve_lower_l.top"], None),
    "elbow_R": ("back", "curve", [(582, 494), (606, 484), (630, 471)], ["sleeve_lower_r.top"], None),
    "cuff_back_L": ("back", "corner", [(141, 771)], ["line:cuff*l*edge*", "cuff_l*.*", "sleeve_top_l.bottom"], (-1, -0.2)),
    "cuff_back_R": ("back", "corner", [(629, 784)], ["line:cuff*r*edge*", "cuff_r*.*", "sleeve_top_r.bottom"], (1, -0.2)),
}
UNION = {"yoke_L", "yoke_R", "yoke_V", "neck_back", "princess_L", "princess_R", "waist_L", "waist_R", "armhole_back_L", "armhole_back_R",
         "sleeve_seam_L", "cuff_in_R", "cuff_in_L"}        # these join every matching feature; the others take the first match


def _features(coat, pats, union):
    """polylines (n, 3) and the names matched, by the first pattern that matches anything (or by all when union)"""
    P, names = [], []
    for pat in pats:
        pat = pat.lower()
        if pat.startswith("line:"):
            for l in coat.lines:
                if fnmatchcase(l["name"].lower(), pat[5:]): P.append(np.asarray(l["P"], float)); names.append("line:" + l["name"])
        else:
            pp, pe = pat.split(".")
            for p in coat.panels.values():
                if fnmatchcase(p.name.lower(), pp):
                    for e, i in (p.meta.get("creases", {}) | p.edges).items():      # a fold inside a panel counts as an edge
                        if fnmatchcase(e.lower(), pe) and not e.endswith("~"): P.append(p.V[np.asarray(i)]); names.append(f"{p.name}.{e}")
        if P and not union: break
    return P, names


def _dense(p, step=1.0):
    p = np.asarray(p, float)
    if len(p) < 2: return p
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.linspace(0, d[-1], max(2, int(d[-1] / step) + 1))
    return np.stack([np.interp(s, d, p[:, k]) for k in range(p.shape[1])], 1)


def _cross(a, b):
    """lowest point where two view polylines meet: the closest pair, highest in the view if there are ties"""
    d, i = cKDTree(b).query(a)
    k = np.nonzero(d < d.min() + 0.5)[0]
    k = k[np.argmax(a[k, 1])]
    return (a[k] + b[i[k]]) / 2


def landmarks(coat, names=None):
    """name -> dict(feature, du, dz, err[, max]) in mm, coat minus photo (du > 0: too far to the image right, dz > 0: too high).
    Absent features give feature=None. Curves: err is the mean distance from the photo curve to the coat's, max the worst."""
    out = {}
    for n, (view, kind, px, pats, to) in LANDMARKS.items():
        pats = (names or {}).get(n, pats)
        q = px_to_uz(px, view)
        P, used = _features(coat, pats, n in UNION or kind == "cross")
        if not P or (kind == "cross" and len(P) < 2):
            out[n] = dict(view=view, feature=None); continue
        C = [view_points(p, view) for p in P]
        r = dict(view=view, feature=" + ".join(used[:3]) + (" ..." if len(used) > 3 else ""))
        if kind == "curve":
            c, t = np.vstack([_dense(c) for c in C]), _dense(q)
            d, i = cKDTree(c).query(t); e = c[i] - t
            r.update(du=e[:, 0].mean(), dz=e[:, 1].mean(), err=d.mean(), max=d.max())
        else:
            c = np.vstack([_dense(c) for c in C])
            if kind == "corner": w = c[np.argmax(c @ (np.array(to, float) / np.hypot(*to)))]
            elif kind == "point": w = c.mean(0)
            elif kind == "cross": w = _cross(_dense(C[0]), _dense(C[1]))
            else: w = min((e for k in C for e in (k[0], k[-1])), key=lambda e: np.hypot(*(e - q[0])))
            r.update(du=w[0] - q[0, 0], dz=w[1] - q[0, 1], err=float(np.hypot(*(w - q[0]))))
        out[n] = {k: round(float(v), 2) if k in ("du", "dz", "err", "max") else v for k, v in r.items()}
    return out


# ---- score -----------------------------------------------------------------------------------------------------------------
def _ends(m):
    """first and last set column of each row in mm (nan where the row is empty), to the outside of the end pixels"""
    any_ = m.any(1)
    a = np.where(any_, U[0] + (m.argmax(1) - 0.5) * STEP, np.nan)
    b = np.where(any_, U[0] + (m.shape[1] - 1 - m[:, ::-1].argmax(1) + 0.5) * STEP, np.nan)
    return a, b


def _bands(e, ok, step=20.0):
    """mean of a per-row signal in step-mm height bands: [(z centre, mean)], top first"""
    k = np.floor(Z / step).astype(int); out = []
    for b in np.unique(k)[::-1]:
        s = (k == b) & ok & np.isfinite(e)
        if s.sum() >= 0.5 * step / STEP: out.append((float((b + 0.5) * step), round(float(e[s].mean()), 1)))
    return out


def is_sleeve(name):
    return name.lower().startswith(("sleeve", "cuff"))


def _edge_row(pts, view):
    q = px_to_uz(pts, view); o = np.argsort(q[:, 1])
    return np.interp(Z, q[o, 1], q[o, 0], left=np.nan, right=np.nan)


def view_score(coat, view, ref=None):
    ref = ref or outline(view)
    P, C = ref["mask"], silhouette(coat, view)
    S, B = silhouette(coat, view, is_sleeve), silhouette(coat, view, lambda n: not is_sleeve(n))
    iou = lambda sel: round(float((P & C & sel).sum() / max(1, ((P | C) & sel).sum())), 4)
    every, rows = np.ones_like(P), lambda lo, hi: ((Z >= lo) & (Z < hi))[:, None] & np.ones_like(P)
    co, po = mask_outline(C), ref["outline"]
    d1, d2 = cKDTree(_dense(np.vstack([co, co[:1]]))).query(_dense(po))[0], cKDTree(_dense(np.vstack([po, po[:1]]))).query(_dense(co))[0]
    d = np.r_[d1, d2]
    (pl, pr), (cl, cr), (bl, br), (sl, sr) = _ends(P), _ends(C), _ends(B), _ends(S)
    zc = {s: (frame.Z0_PX - CUFF_LOW[view][s]) * frame.MM_PER_PX for s in ("left", "right")}
    R = {}
    for side, p, c, b, s, sg in (("left", pl, cl, bl, sl, -1), ("right", pr, cr, br, sr, 1)):
        low = Z < zc[side] - 3
        R[f"body_{side}"] = _bands(sg * (b - p), low & (Z > 30))
        if view == "back":
            R[f"body_{side}"] = _bands(sg * (b - _edge_row(BODY_EDGE_BACK[side], view)), ~low) + R[f"body_{side}"]
        R[f"sleeve_{side}"] = _bands(sg * (s - p), (Z > zc[side] + 8) & (Z < Z_SHOULDER))
        if view == "front":       # inner edge: + = the sleeve reaches too far over the body
            h = len(U) // 2; half = np.zeros_like(S); half[:, slice(0, h) if sg < 0 else slice(h, None)] = True
            i = _ends(S & half)[1 if sg < 0 else 0]
            R[f"sleeve_inner_{side}"] = _bands(-sg * (i - _edge_row(SLEEVE_INNER_FRONT[side], view)), np.ones(len(Z), bool))
        R[f"shoulder_{side}"] = _bands(sg * (c - p), Z >= Z_SHOULDER)
    def line(rev):                # top or bottom of each column, in 20 mm bins over u
        f = lambda m: np.where(m.any(0), (Z[m.shape[0] - 1 - m[::-1].argmax(0)] - STEP / 2) if rev else Z[m.argmax(0)] + STEP / 2, np.nan)
        e = (f(P) - f(C)) if rev else (f(C) - f(P)); k = np.floor(U / 20).astype(int)
        return [(float((b + .5) * 20), round(float(np.nanmean(e[k == b])), 1)) for b in np.unique(k) if np.isfinite(e[k == b]).mean() > 0.6]
    holes = ndi.binary_fill_holes(C) & ~C
    return dict(iou=iou(every), iou_body=iou(rows(-50, 180)), iou_mid=iou(rows(180, Z_SHOULDER)), iou_shoulder=iou(rows(Z_SHOULDER, 1000)),
                contour=dict(mean=round(float(d.mean()), 2), p95=round(float(np.percentile(d, 95)), 2), max=round(float(d.max()), 2)),
                area_photo=round(float(P.sum() * STEP ** 2)), area_coat=round(float(C.sum() * STEP ** 2)), hole_mm2=round(float(holes.sum() * STEP ** 2)),
                edges=R, top=line(False), hem=line(True))


def score(coat, names=None):
    return dict(front=view_score(coat, "front"), back=view_score(coat, "back"), landmarks=landmarks(coat, names))


def worst(sc, n=6):
    """the n edge bands furthest off: [(view, part, z, mm)]"""
    a = [(v, k, z, e) for v in ("front", "back") for k, b in sc[v]["edges"].items() for z, e in b]
    return sorted(a, key=lambda t: -abs(t[3]))[:n]


def text(sc):
    L = []
    for v in ("front", "back"):
        s = sc[v]; c = s["contour"]
        L += [f"{v}: IoU {s['iou']:.4f} (below cuffs {s['iou_body']:.3f}, cuffs to shoulder {s['iou_mid']:.3f}, above z {Z_SHOULDER:.0f} {s['iou_shoulder']:.3f})"
              f"  contour mm mean {c['mean']} p95 {c['p95']} max {c['max']}  see-through gaps {s['hole_mm2']} mm2"]
        cols = [k for k, b in s["edges"].items() if b]; D = {k: dict(s["edges"][k]) for k in cols}
        L.append("     z " + " ".join(f"{k.replace('sleeve_inner', 'sl_in').replace('shoulder', 'shld'):>12}" for k in cols))
        for z in sorted({z for k in cols for z in D[k]}, reverse=True):
            L.append(f"{z:6.0f} " + " ".join(f"{D[k][z]:+12.1f}" if z in D[k] else " " * 12 for k in cols))
        for k in ("top", "hem"):
            L.append(f"  {k} line, + = coat sticks out, by u: " + " ".join(f"{u:.0f}:{e:+.1f}" for u, e in s[k]))
    L.append("landmarks (coat - photo, mm; du + = image right, dz + = up)")
    for n, r in sc["landmarks"].items():
        L.append(f"  {n:18s} " + ("absent" if r["feature"] is None else f"du {r['du']:+6.1f}  dz {r['dz']:+6.1f}  err {r['err']:5.1f}"
                 + (f"  max {r['max']:5.1f}" if "max" in r else "") + f"   {r['feature']}"))
    return "\n".join(L)


if __name__ == "__main__":
    import sys
    from .coat import Coat
    if len(sys.argv) > 1: c = Coat.load(sys.argv[1])
    else:
        from . import body
        c = body.build()
    print(text(score(c)))
