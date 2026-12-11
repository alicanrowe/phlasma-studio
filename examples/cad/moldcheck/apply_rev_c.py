#!/usr/bin/env python3
"""K mold rev c = rev b + the hold-down fixes `phlasma cad moldcheck` found (usage: apply_rev_c.py REVB_DIR OUT_DIR).
HD1 bridge 820 -> 940 mm so each rod hole is 90 mm from the end (NDS 7 d = 67 mm); HD5 two 38 x 76 x 6 steel bearing plates under the top
nuts (SPF crushes at 5.1 MPa under a 1/4 in washer, allowable 2.9); HD6 two 76 x 76 x 6 steel plates under the bench board nuts."""
import os, shutil, sys, trimesh
src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
for f in os.listdir(src):
    if f.endswith(".stl") or f.endswith(".json"):
        shutil.copy(os.path.join(src, f), os.path.join(out, f))
box = lambda x0, x1, y0, y1, z0, z1: trimesh.creation.box(bounds=[[x0, y0, z0], [x1, y1, z1]])
os.remove(os.path.join(out, "HD1_Holddown_bridge_2x6_pull_up.stl"))
box(-470, 470, -19, 19, 578.0, 717.7).export(os.path.join(out, "HD1_Holddown_bridge_2x6_pull_up.stl"))
top = trimesh.util.concatenate([box(x - 38, x + 38, -19, 19, 717.7, 723.7) for x in (-380, 380)])
bot = trimesh.util.concatenate([box(x - 38, x + 38, -38, 38, -460.0, -454.0) for x in (-380, 380)])
top.export(os.path.join(out, "HD5_Holddown_top_bearing_plates_6mm_steel_pull_up.stl"))
bot.export(os.path.join(out, "HD6_Holddown_bench_bearing_plates_6mm_steel_pull_down.stl"))
