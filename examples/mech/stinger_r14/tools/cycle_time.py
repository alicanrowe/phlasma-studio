"""Honing cycle time for HSS (64-66 HRC) on Ohishi waterstones: a Preston-law model (removal depth per stroke = Kp x contact pressure x
stroke length, Preston 1927) with the removal rate as an INPUT. There is no published removal rate for M2 / PM HSS on Ohishi stones
(only relative effort scores, Lee Valley 'ease of sharpening': O1 10, A2 6), so this tool does not claim one; it shows how many strokes the plan
needs for each assumed rate, and what the fixed 30 N plan does to different chisel widths. One weigh-in test replaces the assumption:
hone one chisel for N strokes at known force, weigh before/after (0.01 g scale), enter the result as --um-per-stroke-ref.
usage: python3 cycle_time.py [--um-per-stroke-ref 0.3] [--hss-factor 0.5]"""
import argparse, json
ap = argparse.ArgumentParser()
ap.add_argument("--um-per-stroke-ref", type=float, default=None, help="removal depth per stroke on O1 at 1,000 grit, 30 N on 25.4 mm width (um)")
ap.add_argument("--hss-factor", type=float, default=0.5, help="HSS removal relative to O1 (assumption, no published value)")
a = ap.parse_args()
WIDTHS = [6.35, 9.525, 12.7, 15.875, 19.05, 25.4]
LC = 2.0                      # mm of bevel in contact, assumed (the 0.4 mm micro bevel stage is far smaller)
STROKE_S = 140 / 60 + 0.3     # 140 mm at 60 mm/s (F3600) + 0.3 s turn-around and the X scrub move
X_MM_S = 30.0                  # every X move is fed at F1800 (30 mm/s): the 17HS19 chart on the 2 mm screw ends at 40 mm/s
BACK_X_S = 10 * 2 * 100 / X_MM_S   # back pass: 10 strokes, +/-50 mm scrub each way (plan row "back")
SHIFT_X_S = 6 * 86 / X_MM_S        # stone-to-stone shifts per chamber (about 6 of 86 mm)
PLAN = {"1,000": (40, 30.0, 40.0), "3,000": (30, 30.0, 8.0), "10,000 micro": (16, 12.5, 2.0)}   # strokes, force N, depth to remove um
GRIT_RATE = {"1,000": 1.0, "3,000": 0.35, "10,000 micro": 0.12}       # relative removal per stroke (assumed, finer stone cuts less)
rates = [a.um_per_stroke_ref] if a.um_per_stroke_ref else [0.05, 0.2, 1.0]
out = {}
for r in rates:
    print(f"\nO1 reference {r} um/stroke at 1,000 grit, 30 N, 25.4 mm wide; HSS factor {a.hss_factor}")
    print(f"{'width':>6} | " + " | ".join(f"{g:>22}" for g in PLAN))
    for w in WIDTHS:
        cells = []
        tot_s = 0
        for g, (n, F, need) in PLAN.items():
            per = r * a.hss_factor * GRIT_RATE[g] * (F / 30.0) * (25.4 / w)      # Preston: depth per stroke ~ pressure ~ F / width
            need_n = need / per
            tot_s += need_n * STROKE_S
            cells.append(f"{per:6.2f} um/str -> {need_n:5.0f} str")
        print(f"{w/25.4:6.3f} | " + " | ".join(f"{c:>22}" for c in cells) + f" | {tot_s/60:6.1f} min")
        out[f"{r}|{w}"] = round(tot_s / 60, 1)
    print(f"  X moves at {X_MM_S:.0f} mm/s add about {BACK_X_S + SHIFT_X_S:.0f} s per chisel ({BACK_X_S:.0f} s back-pass scrub + {SHIFT_X_S:.0f} s stone shifts), not included in the minutes above")
    print(f"  plan has {sum(n for n,_,_ in PLAN.values())} strokes = {sum(n for n,_,_ in PLAN.values())*STROKE_S/60:.1f} min of strokes per chisel")
json.dump(out, open("cycle_time_result.json", "w"), indent=1)
