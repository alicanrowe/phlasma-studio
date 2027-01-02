"""Body block of the rider's coat: back yoke, back lower, the two (different) fronts, and the front with its lapel grown on.

Chest. x runs round the body, 0 at centre back and `cf` at centre front, so back (0 -> side_x) plus front (side_x -> cf) is
half the girth on the sewing lines: 275 + 295 = 570. The closure is off centre but the halves still add up, because what the
left front gains past centre front (zip at cf + 39) the right front gives up (zip at cf - 39): girth = 2 cf = 1140 mm. A coat
laid flat measures half its girth, so this block lies 570 flat against 550 on the chart. The extra 20 mm (3.6 %) is the
drape job's frame (place.py wraps x = 570 to centre front), kept so every piece shares it; it is an assumption, not a
measurement. cf = 550 gives the chart's chest exactly, but then place.py's 0.57 m has to follow.

Seams that match by construction: the yoke seam is one line; the front shoulder is the back shoulder mirrored; the front side
is the back side mirrored about side_x; the armhole is cut from one curve at the yoke. Armhole and neckline leave the shoulder
seam square on both sides, and the armhole reaches the plumb side seam level, so each runs smoothly through its seam.

The wearer's LEFT front is the over one: its edge carries a zip half. The RIGHT front runs on under it.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

import numpy as np

from . import core
from .core import Line, Part, bezier, par, polyline
from .hem import HemParams, back_hem, front_hem, resample, smooth


NECK_Y = -8.7        # height of the back neck seam in the drape-job frame, the same as y2.to_job


@dataclass
class BlockParams:
    cf: float = par(570.0, 550.0, 590.0, "assumed: drape-job frame, half girth; 20 mm over the chart's 550 flat chest")
    side_x: float = par(275.0, 270.0, 285.0, "assumed: side seam at half the chart's flat chest (550 / 2)")
    length: float = par(850.0, 820.0, 880.0, "chart: size 40 length, back neck seam to the lowest hem")
    # shoulder and neck
    shoulder: float = par(440.0, 430.0, 450.0, "chart: size 40 shoulder width, point to point")
    neck_half: float = par(100.9, 90.0, 110.0, "assumed: half back-neck width, from the v34 job")
    neck_rise: float = par(28.7, 20.0, 35.0, "assumed: shoulder neck end above the back neck seam, from the v34 job")
    shoulder_drop: float = par(39.0, 28.0, 50.0, "assumed: shoulder point below the neck end, from the v34 job")
    front_neck_drop: float = par(92.0, 75.0, 120.0, "photo: level of the front neckline at centre front, set so it passes the gorge (d 85)")
    gorge_arc: float = par(145.4, 110.0, 155.0, "photo: shoulder neck end to the gorge at u 39, d 85, along the assumed neckline")
    # armhole
    armhole_depth: float = par(235.3, 215.0, 255.0, "assumed: shoulder point to underarm level, from the v34 job; hidden by the sleeve")
    arm_front: float = par(55.0, 48.0, 68.0, "assumed: front shoulder point ahead of the side seam, from the v34 job")
    arm_hollow_back: float = par(0.42, 0.35, 0.50, "assumed: armhole handle at the back shoulder / depth", "")
    arm_hollow_front: float = par(0.48, 0.38, 0.55, "assumed: armhole handle at the front shoulder / depth", "")
    arm_scoop_back: float = par(0.92, 0.85, 1.05, "assumed: level run at the underarm / armhole width, back", "")
    arm_scoop_front: float = par(0.98, 0.85, 1.05, "assumed: level run at the underarm / armhole width, front", "")
    # side seam
    waist: float = par(0.0, 0.0, 25.0, "photo: body nearly straight; each side edge pulled in this much at the waist")
    waist_drop: float = par(420.0, 390.0, 450.0, "assumed: waist below the back neck seam")
    flare: float = par(0.0, 0.0, 25.0, "assumed: each side edge let out this much at the hem")
    # yoke
    yoke_cb: float = par(138.4, 110.0, 170.0, "assumed: yoke depth at centre back, from the v34 job")
    yoke_arm: float = par(76.4, 50.0, 110.0, "assumed: yoke seam below the shoulder point at the armhole, from the v34 job")
    # front edges, mm past centre front
    break_drop: float = par(272.0, 240.0, 310.0, "photo: zip slider, top of the closed front")
    over_break: float = par(46.0, 30.0, 60.0, "photo: break of the left front past centre front, on the line of its roll")
    over_hem: float = par(30.0, 20.0, 45.0, "photo: left front edge past centre front")
    zip_break: float = par(46.0, 35.0, 60.0, "photo: zip line off centre at the break")
    zip_hem: float = par(39.0, 30.0, 50.0, "photo: zip line off centre below")
    underlap_break: float = par(58.0, 30.0, 75.0, "assumed: right front past its zip line at the break; the "
                                "right lapel edge and roll, extended under the left, meet near u 12, d 274")
    underlap_hem: float = par(30.0, 12.0, 60.0, "assumed: right front past its zip line at the hem; "
                              "its corner is still rising where the left front hides it, 14 mm past")
    over_ramp: float = par(10.0, 4.0, 20.0, "assumed: how far the over front starts proud of the under one in the drape job")
    allowance: float = par(10.0, 6.0, 15.0, "assumed: seam allowance")

    # landmarks (drawn as a left part)
    @property
    def neck_y(self):
        return NECK_Y

    @property
    def snp(self):
        return np.array([self.neck_half, self.neck_y + self.neck_rise])

    @property
    def sp(self):
        return np.array([self.shoulder / 2.0, self.snp[1] - self.shoulder_drop])

    @property
    def sp_front(self):
        return np.array([self.side_x + self.arm_front, self.sp[1]])

    @property
    def snp_front(self):
        return self.sp_front + np.array([self.sp[0] - self.snp[0], self.shoulder_drop])

    @property
    def underarm(self):
        return np.array([self.side_x, self.sp[1] - self.armhole_depth])

    @property
    def hem_y(self):
        return self.neck_y - self.length


def _square(bp):
    """Unit vector square to the back shoulder seam, pointing into the back; x negated it serves the front."""
    d = bp.sp - bp.snp
    return np.array([d[1], -d[0]]) / np.linalg.norm(d)


def _armhole(bp, which):
    """Dense armhole, shoulder point -> underarm."""
    if which == "back":
        s, hollow, scoop, q = bp.sp, bp.arm_hollow_back, bp.arm_scoop_back, _square(bp)
    else:
        s, hollow, scoop, q = bp.sp_front, bp.arm_hollow_front, bp.arm_scoop_front, _square(bp) * [-1, 1]
    u = bp.underarm
    return bezier(s, s + q * hollow * bp.armhole_depth, (u[0] + scoop * (s[0] - u[0]), u[1]), u, 400)


def _split_back_armhole(bp):
    """(shoulder -> yoke seam, yoke seam -> underarm), cut from one curve."""
    P = _armhole(bp, "back")
    y = bp.sp[1] - bp.yoke_arm
    i = int(np.argmax(P[:, 1] < y))
    c = P[i - 1] + (P[i] - P[i - 1]) * (y - P[i - 1, 1]) / (P[i, 1] - P[i - 1, 1])
    return resample(np.vstack([P[:i - 1], c]), 3.5), resample(np.vstack([c, P[i + 1:]]), 3.5)


def _side(bp, hp, sign):
    """Side edge, underarm -> hem, plumb at both ends. sign -1 back, +1 front: one is the mirror of the other about side_x."""
    y0, y1, yw = bp.underarm[1], bp.hem_y + hp.side_rise, bp.neck_y - bp.waist_drop
    y = np.linspace(y0, y1, 241)
    s = lambda t: np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))
    low = s((yw - y) / (yw - y1))
    w = bp.waist * np.where(y > yw, s((y0 - y) / (y0 - yw)), 1 - low) - bp.flare * low
    return resample(np.c_[bp.side_x + sign * w, y], 15.0)


def back_yoke(bp):
    """Back yoke: cb (down), yoke_seam (cb -> armhole), armhole (up), shoulder (-> neck), neck (-> cb)."""
    c, n = np.array([0.0, bp.neck_y]), bp.snp
    low = np.array([0.0, bp.neck_y - bp.yoke_cb])
    arm = _split_back_armhole(bp)[0]
    neck = smooth(n, n + _square(bp) * 0.55 * bp.neck_rise, (0.6 * n[0], c[1]), c, 3.0)
    return Part("back_yoke_L", "back", dict(cb=polyline(c, low), yoke_seam=polyline(low, arm[-1]), armhole=arm[::-1],
                                            shoulder=polyline(bp.sp, n), neck=neck), allowance={"*": bp.allowance})


def back_lower(bp, hp=None):
    """Back below the yoke: yoke_seam (armhole -> cb), cb (down), hem (cb -> side), side (up), armhole (up)."""
    hp = hp or HemParams()
    low, bot = np.array([0.0, bp.neck_y - bp.yoke_cb]), np.array([0.0, bp.hem_y + hp.cb_rise])
    arm, side = _split_back_armhole(bp)[1], _side(bp, hp, -1)
    return Part("back_lower_L", "back", dict(yoke_seam=polyline(low, arm[0])[::-1], cb=polyline(low, bot), hem=back_hem(hp, bot, side[-1]),
                                             side=side[::-1], armhole=arm[::-1]), allowance={"*": bp.allowance, "hem": hp.allowance})


def front_neckline(bp):
    """Dense neckline, shoulder neck end -> centre front; the gorge point A lies gorge_arc along it."""
    n, e = bp.snp_front, np.array([bp.cf, bp.neck_y - bp.front_neck_drop])
    return bezier(n, n + _square(bp) * [-1, 1] * 0.55 * (n[1] - e[1]), (e[0] - 0.6 * (e[0] - n[0]), e[1]), e, 400)


def front(bp, hp=None, side="L"):
    """One front: shoulder (neck end -> point), armhole, side, hem (with the round corner), opening (up -> break B),
    roll (B -> gorge A, straight), neck (A -> shoulder). 'L' is the over front; 'R' the under front, drawn left, then mirrored.
    The opening is plumb at the hem and leans by a few mm towards the break, which sits on the line of the roll."""
    hp = hp or HemParams()
    if side not in ("L", "R"):
        raise ValueError("side must be L or R")
    over = side == "L"
    xb = bp.cf + bp.over_break if over else bp.cf - bp.zip_break + bp.underlap_break
    xh = bp.cf + bp.over_hem if over else bp.cf - bp.zip_hem + bp.underlap_hem
    B, O = np.array([xb, bp.neck_y - bp.break_drop]), np.array([xh, bp.hem_y + hp.corner_h])
    N = front_neckline(bp)
    L = core.length(N)
    if bp.gorge_arc > L:
        raise ValueError(f"gorge_arc {bp.gorge_arc:.0f} is longer than the front neckline ({L:.0f})")
    neck = resample(core.sub(N, 0.0, bp.gorge_arc / L), 5.0)
    A, edge = neck[-1], _side(bp, hp, 1)
    if B[0] - A[0] < 5.0 or A[1] - B[1] < 60.0:
        raise ValueError("the break must lie below the gorge and nearer the edge")
    third = (B - O) / 3.0                                          # a parabola: plumb at O, straightest lean to B
    p = Part("front_L", "front_main", dict(
        shoulder=polyline(bp.snp_front, bp.sp_front), armhole=resample(_armhole(bp, "front"), 3.5), side=edge,
        hem=front_hem(hp, edge[-1], O), opening=smooth(O, (O[0], O[1] + third[1]), (O[0] + third[0], B[1] - third[1]), B, 15.0),
        roll=polyline(B, A), neck=neck[::-1]), allowance={"*": bp.allowance, "hem": hp.allowance, "roll": 0.0},
        spec=dict(overlap_ramp_mm=bp.over_ramp if over else 0.0))
    return p if over else p.mirrored()


def grown_on_front(front, lapel, name=None):
    """The front and its lapel as the one flat piece they are cut as. The lapel must lie unfolded beyond the roll line, with edges
    roll (A -> B), outer, top, gorge. The shared roll edge becomes an inside Line 'roll'; every other edge keeps its name."""
    need = ["roll", "outer", "top", "gorge"]
    if [k for k in lapel.edges if k in need] != need or len(lapel.edges) != 4:
        raise ValueError(f"lapel edges must be {need}, got {list(lapel.edges)}")
    if front.side != lapel.side:
        raise ValueError(f"{lapel.name} does not belong to {front.name}")
    r, q = front.edges["roll"], lapel.edges["roll"][::-1]
    if max(np.linalg.norm(r[0] - q[0]), np.linalg.norm(r[-1] - q[-1]), abs(core.length(r) - core.length(q))) > 0.05:
        raise ValueError("the roll edges of front and lapel do not coincide")
    e = {}
    for k, v in front.edges.items():
        if k == "roll":
            e.update({j: lapel.edges[j].copy() for j in need[1:]})
            e["outer"][0], e["gorge"][-1] = r[0], r[-1]
        else:
            e[k] = v.copy()
    own = lambda part: [copy.deepcopy(n) for n in part.notches if n.edge != "roll"]
    g = Part(name or front.name, front.base, e, front.side, {k: (lapel if k in need else front).sa(k) for k in e}, own(front) + own(lapel),
             copy.deepcopy(front.lines + lapel.lines) + [Line("roll", "roll", r.copy())], copy.deepcopy(front.points + lapel.points),
             front.grain, front.layer, copy.deepcopy(front.spec), "front and lapel cut in one, folded on the roll line")
    if not g.polygon().is_valid:
        raise ValueError("the lapel overlaps the front")
    return g
