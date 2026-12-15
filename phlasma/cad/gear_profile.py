"""Involute spur gear tooth profile, standard geometry. Simulation only, nothing built.
20 degree pressure angle full-depth teeth (Shigley ch. 13 / 14): pitch radius r = m N / 2, base radius rb = r cos(phi), addendum m, dedendum 1.25 m, tooth thickness at the pitch circle pi m / 2 (zero backlash).
A point of the involute at radius ro has polar angle (from the tooth centre line) theta(ro) = pi / (2 N) + inv(phi) - inv(alpha), alpha = acos(rb / ro), inv(x) = tan x - x.
Flank below the base circle is a radial line to the root circle (the true trochoid fillet of a generating rack is NOT drawn, so the root is sharper than a real cut tooth and no fillet stress concentration is represented).
Contact ratio (Shigley): mc = (sqrt(ra1^2 - rb1^2) + sqrt(ra2^2 - rb2^2) - C sin(phi)) / (pi m cos(phi))."""
import math


def inv(a):
    return math.tan(a) - a


def contact_ratio(m, n1, n2, phi_deg=20.0):
    ph = math.radians(phi_deg)
    r1, r2 = m * n1 / 2.0, m * n2 / 2.0
    ra1, ra2 = r1 + m, r2 + m
    rb1, rb2 = r1 * math.cos(ph), r2 * math.cos(ph)
    C = r1 + r2
    return (math.sqrt(ra1 ** 2 - rb1 ** 2) + math.sqrt(ra2 ** 2 - rb2 ** 2) - C * math.sin(ph)) / (math.pi * m * math.cos(ph))


def tooth_outline(m, N, phi_deg=20.0, n_flank=14):
    """closed polygon (list of (x, y), counter-clockwise) of the whole gear, tooth 0 centred on the +x axis"""
    ph = math.radians(phi_deg)
    r = m * N / 2.0
    rb, ra, rr = r * math.cos(ph), r + m, r - 1.25 * m
    if rr <= 0:
        raise ValueError("too few teeth for the root circle")
    r_start = max(rb, rr)

    def half_angle(ro):                      # angle of the right flank of the tooth at radius ro, measured from the tooth centre line
        return math.pi / (2 * N) + inv(ph) - inv(math.acos(min(1.0, rb / ro)))
    pts = []
    for k in range(N):
        c = 2 * math.pi * k / N
        # right flank (negative angle side), root to tip
        side = []
        if rr < rb:
            side.append((rr, half_angle(rb)))                 # radial line from the root circle up to the base circle
        for i in range(n_flank + 1):
            ro = r_start + (ra - r_start) * i / n_flank
            side.append((ro, half_angle(ro)))
        right = [(ro, c - th) for ro, th in side]
        left = [(ro, c + th) for ro, th in reversed(side)]
        # root arc to the next tooth
        nxt = 2 * math.pi * (k + 1) / N - half_angle(rb if rr < rb else rr)
        arc_a0 = c + side[0][1]
        arc = [(rr, arc_a0 + (nxt - arc_a0) * j / 4.0) for j in range(1, 4)]
        seq = right + left + arc
        pts.extend((ro * math.cos(a), ro * math.sin(a)) for ro, a in seq)
    return pts
