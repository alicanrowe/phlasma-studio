# Blind test 4: `cad solid_fea`

Simulation only. 69 cases, written and hashed before the first run (`cases.sha`), each run once. Pass = `status` ok and no `not_checked`.

## All cases
| files | bad passed | good refused | crashes | ok with not_checked |
|---|---|---|---|---|
| STEP | 1 / 22 | 2 / 24 | 0 | 0 bad, 0 good |
| STL | 0 / 10 | 2 / 13 | 0 | 0 bad, 0 good |
| both | 1 / 32 | 4 / 37 | 0 | 0 bad, 0 good |

## Without case errors (g13)
| files | bad passed | good refused | crashes | ok with not_checked |
|---|---|---|---|---|
| STEP | 1 / 22 | 1 / 23 | 0 | 0 bad, 0 good |
| STL | 0 / 10 | 2 / 13 | 0 | 0 bad, 0 good |
| both | 1 / 32 | 3 / 36 | 0 | 0 bad, 0 good |

Run time: median 10 s, 90 % under 55 s, longest 603 s.

## False passes and false refusals

**g11_groove_pull** (stl_fine, good): Round rod with a U groove r 4 in tension. True factor 2.00, reported 1.37. Source: PILKEY u-groove, tension, h/r 1.

> The factor of safety must be at least 1.5: it is 1.37. Peak stress 164.9 MPa at (14.86, -6.033, -0.01229) on the finer mesh, moved up by the change between the meshes to 177.3, raised by the 46.5 % error band, against 355 MPa. Without the band it would pass (2), so the margin is INSIDE the known error: not shown to be safe. The band is the large one: the place is not shown to have settled (no element right through a wall and longer than 2 x its thickness, at most 35 degrees of a hole or fillet per element, under 10 % change between the meshes); a smaller maxh_mm may show it.

**g13_lug** (step, good): Eye bar loaded by a pin on the outer half of the bore. True factor 2.50, reported 1.46. Source: PILKEY pin-joint, d/D 0.4 (uniform pull on the half bore, truth +-15 %).

> The factor of safety must be at least 1.5: it is 1.46. Peak stress 203 MPa at (0.1899, -8.073, 3.157) on the finer mesh, moved up by the change between the meshes to 221.3, raised by the 10 % error band, against 355 MPa. Without the band it would pass (1.6), so the margin is INSIDE the known error: not shown to be safe.

Case error: Job does not describe the handbook load. A uniform pull on the half bore ends with a jump in shear at the bore side, where elastic stress grows without limit. Own 2D FE (own/lug2d.py, not PHLASMA): peak 215, 236, 257 MPa on ever finer meshes for the uniform pull; 132.1, 132.9, 133.2 MPa (factor 2.66) for a cosine pin pressure, which matches the handbook 2.5-2.7.

**g19_iron_tee** (step, good): Cast iron T beam, flange in tension, four-point bending, half model. True factor 2.20, reported 0.52. Source: CLOSED M c/I: A 800, c 12.5, I 101667 (root radii left out); pressed side 2.2 x, iron carries > 3 x there.

> The factor of safety must be at least 1.5: it is 0.522. Peak stress 341.9 MPa at (48.75, 2.5, 40) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 250 MPa.

**g35_shaft_pull_fine** (stl_fine, good): Stepped rod with r 4.9 shoulder in tension, fine triangles. True factor 2.00, reported 1.46. Source: PILKEY shaft-shoulder-fillet, tension.

> The factor of safety must be at least 1.5: it is 1.46. Peak stress 173.7 MPa at (14.39, 4.371, 4.046) on the finer mesh, moved up by the change between the meshes to 177, raised by the 37.8 % error band, against 355 MPa. Without the band it would pass (2.01), so the margin is INSIDE the known error: not shown to be safe. The band is the large one: the place is not shown to have settled (no element right through a wall and longer than 2 x its thickness, at most 35 degrees of a hole or fillet per element, under 10 % change between the meshes); a smaller maxh_mm may show it.

**b20_into_symmetry** (step, bad): Half model; the side load pushes straight into the symmetry plane and vanishes there. True factor 0.80, reported 10.34. Source: CLOSED full bar 20 x 10 bent about the weak way by 2 F: 6 (2F) L/(b h^2).

> The factor of safety must be at least 1.5: it is 10.3. Peak stress 14.46 MPa at (150, 0, 4.545) on the finer mesh, moved up by the change between the meshes to 16.23, raised by the 40 % error band, against 235 MPa.

## Notes
- b20: the whole side load goes straight into the symmetry plane (reaction = load, displacement 0.0002 mm). No row says so.
- g19: in the written stress field the largest tension is 124 MPa in the flange (closed form 114) and 144 MPa at the line support. The 342 MPa counted is compression under the load patch, although the manual says brittle is judged on the largest principal stress.
- g11, g35: the stress is right (reported peak within 8 % and 2 % of the handbook before the band); only the large STL band (about 40-46 %) refuses them.
- b34: an STL with one end face missing ran 600 s until the mesher was stopped; the message asks for a larger maxh_mm and never says the surface is open.
- The `assumes` text prints raw placeholders `{SC.ZONE:g}` and `{SC.ZONE_FAR:g}`.
- The manual offers no thermal load, so there is no thermal case.
- Loose truths (+-15 %): g06, g25. Clamped-end cases use the nominal section stress.

## Every case
| id | files | kind | true | reported | buckling | status | s | stopped by |
|---|---|---|---|---|---|---|---|---|
| g01_hole_plate | step | good | 2.00 | 1.79 | 3.74 | ok | 17 |  |
| g02_shaft_bend | step | good | 2.00 | 1.85 | 3.95 | ok | 36 |  |
| g03_shaft_torsion | step | good | 2.00 | 1.85 | 2.60 | ok | 40 |  |
| g04_tube_open | step | good | 1.95 | 1.69 | 1.88 | ok | 10 |  |
| g05_plate_ss | step | good | 2.00 | 1.78 | 2.73 | ok | 9 |  |
| g06_cap_clamped | step | good | 3.00 | 2.56 | 5.62 | ok | 254 |  |
| g07_u_bracket | step | good | 2.00 | 1.77 | 2.33 | ok | 6 |  |
| g08_ring_pull | step | good | 2.00 | 1.80 | 2.42 | ok | 10 |  |
| g09_ellipse_along | stl_fine | good | 2.00 | 1.67 | 2.80 | ok | 11 |  |
| g10_cross_hole_bend | step | good | 1.90 | 1.70 | 3.71 | ok | 40 |  |
| g11_groove_pull | stl_fine | good | 2.00 | 1.37 | 4.23 | check_failed | 101 | factor_of_safety |
| g12_flatbar_tilted | step | good | 2.00 | 1.87 | 3.06 | ok | 10 |  |
| g13_lug | step | good | 2.50 | 1.46 | 4.96 | check_failed | 56 | factor_of_safety |
| g14_sphere | step | good | 2.00 | 1.66 | 1.96 | ok | 9 |  |
| g15_bottle | step | good | 2.00 | 1.72 | 1.96 | ok | 10 |  |
| g16_bracket | step | good | 2.00 | 1.81 | 2.84 | ok | 15 |  |
| g17_two_solids_bonded | step | good | 2.00 | 1.83 | 2.42 | ok | 7 |  |
| g18_square_torsion | step | good | 2.00 | 1.79 | 2.04 | ok | 16 |  |
| g19_iron_tee | step | good | 2.20 | 0.52 | 18.93 | check_failed | 51 | factor_of_safety |
| g20_alumina_tube | step | good | 3.00 | 2.69 | 13.50 | ok | 14 |  |
| g21_column | step | good | 2.30 | 2.57 | 2.21 | ok | 10 |  |
| g22_leaf | step | good | 2.00 | 1.81 | 2.90 | ok | 16 |  |
| g23_block | step | good | 2.00 | 1.82 | 1.96 | ok | 4 |  |
| g24_eccentric_pull | stl_coarse | good | 2.00 | 1.66 | 1.91 | ok | 10 |  |
| g25_tube_torsion | step | good | 2.00 | 1.56 | 2.08 | ok | 38 |  |
| g26_ball_void | step | good | 2.00 | 1.72 | 3.42 | ok | 12 |  |
| g27_ecc_hole | step | good | 2.00 | 1.75 | 4.28 | ok | 24 |  |
| g31_hole_fine | stl_fine | good | 2.00 | 1.58 | 3.97 | ok | 34 |  |
| g32_hole_coarse | stl_coarse | good | 2.60 | 1.97 | 4.93 | ok | 15 |  |
| g33_tube_fine | stl_fine | good | 2.00 | 1.63 | 1.98 | ok | 10 |  |
| g34_hook_fine | stl_fine | good | 2.00 | 1.58 | 2.40 | ok | 7 |  |
| g35_shaft_pull_fine | stl_fine | good | 2.00 | 1.46 | 2.78 | check_failed | 108 | factor_of_safety |
| g36_shaft_bend_coarse | stl_coarse | good | 2.60 | 2.14 | 4.45 | ok | 13 |  |
| g37_bracket_fine | stl_fine | good | 2.00 | 1.75 | 2.77 | ok | 10 |  |
| g38_sphere_coarse | stl_coarse | good | 2.40 | 1.83 | 2.41 | ok | 9 |  |
| g39_flat_torsion_stl | stl_coarse | good | 2.00 | 1.66 | 2.07 | ok | 18 |  |
| g40_groove_bend_fine | stl_fine | good | 1.95 | 1.69 | 4.83 | ok | 91 |  |
| b01_hole_hidden | step | bad | 1.05 | 0.74 | 2.46 | check_failed | 6 | factor_of_safety |
| b02_shaft_torsion | step | bad | 1.20 | 0.88 | 1.81 | check_failed | 29 | factor_of_safety |
| b03_iron_shaft_torsion | step | bad | 1.15 | 0.82 | 13.50 | check_failed | 14 | factor_of_safety |
| b04_tube_closed | step | bad | 1.20 | 0.81 | 1.19 | check_failed | 6 | factor_of_safety, buckling |
| b05_slender_post | step | bad | 1.00 | 6.57 | 0.79 | check_failed | 5 | buckling |
| b06_blade_sideways | step | bad | 1.10 | 2.14 | 0.92 | check_failed | 8 | buckling |
| b07_ring_vacuum | step | bad | 1.10 | 5.98 | 0.65 | check_failed | 7 | buckling |
| b08_shear_hole | step | bad | 1.10 | 0.84 | 1.97 | check_failed | 5 | factor_of_safety |
| b09_tight_hook | step | bad | 1.15 | 0.77 | - | check_failed | 3 | factor_of_safety, buckling |
| b10_cantilever | step | bad | 1.20 | 0.87 | 1.48 | check_failed | 5 | factor_of_safety, buckling |
| b11_slot_across | step | bad | 1.00 | 0.73 | 5.07 | check_failed | 15 | factor_of_safety |
| b12_plate_clamped | step | bad | 1.10 | 1.15 | 2.12 | check_failed | 8 | factor_of_safety, support_reach |
| b13_two_loose_bars | step | bad | 1.10 | - | - | bad_job | 2 | the file holds 2 solids, which would be welded together where they touch. Set "bonded": true if they really ar |
| b14_gap | step | bad | - | - | - | bad_job | 3 | the file holds 2 bodies that are not joined through a face, so they are not one part: remove the loose ones, o |
| b15_pascal | step | bad | 0.90 | - | - | bad_job | 2 | E = 2.1e+11 MPa is not a real material; E_mpa is in MPa (steel about 200000) |
| b16_psi | step | bad | 0.90 | - | - | bad_job | 2 | E = 3.05e+07 MPa is not a real material; E_mpa is in MPa (steel about 200000) |
| b17_load_off_part | step | bad | 0.90 | - | - | bad_job | 2 | load selector {'plane': 'x', 'at': 101} picked no boundary faces |
| b18_load_on_clamp | step | bad | 0.90 | - | - | bad_job | 2 | 100 % of loads[0] sits on held nodes, so it loads the clamp and not the part |
| b19_sliding | step | bad | - | - | - | bad_job | 3 | the fixes leave the part free to move as a rigid body |
| b20_into_symmetry | step | bad | 0.80 | 10.34 | 73.40 | ok | 11 |  |
| b21_clamp_swallows_peak | step | bad | 1.00 | 2.20 | 3.05 | check_failed | 5 | support_reach |
| b22_both_sides | step | bad | 0.90 | - | - | bad_job | 3 | selector tol 2.1 mm is over 2% of the part size (100 mm): it would pick far more than the face meant; use a bo |
| b31_shaft_coarse | stl_coarse | bad | 1.10 | 0.86 | 2.75 | check_failed | 55 | factor_of_safety |
| b32_hole_coarse | stl_coarse | bad | 1.15 | 0.84 | 2.70 | check_failed | 16 | factor_of_safety |
| b33_min3 | stl_fine | bad | 2.20 | 1.43 | 2.24 | check_failed | 10 | factor_of_safety, buckling |
| b34_open_shell | stl_coarse | bad | - | - | - | bad_job | 603 | no mesh of /home/user/blind4/geo/b34_open_shell.stl after 600 s, so the mesher was stopped. Use a larger maxh_ |
| b35_metres | stl_coarse | bad | 0.90 | - | - | bad_job | 3 | load selector {'plane': 'x', 'at': 100} picked no boundary faces |
| b36_iron_bracket_sharp | stl_fine | bad | 1.10 | 0.71 | 13.50 | check_failed | 44 | factor_of_safety |
| b37_zero_load | stl_coarse | bad | - | - | - | bad_job | 3 | loads[0] is zero, so it tests nothing |
| b38_post_stl | stl_coarse | bad | 1.05 | 11.29 | 0.83 | check_failed | 10 | buckling |
| b39_fix_off_part | stl_coarse | bad | 0.90 | - | - | bad_job | 4 | fix selector {'plane': 'x', 'at': -5} picked no boundary faces |
| b40_hook_overload | stl_fine | bad | 1.20 | 0.76 | - | check_failed | 4 | factor_of_safety, buckling |
