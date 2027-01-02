# Measure on arrival, before you cut, drill or print what depends on it

Every size here was taken from a data sheet of a similar part, a photo, or a guess. None was measured. If yours differs by more than the last column allows, stop: change the CAD and run `tools/make_package.py` again.

| Measure this | The CAD has | What depends on it | Allowed |
|---|---|---|---|
| Disc stack, all 20 clamped, at three places | 127.0 mm | drum core length (stack - 1.0), 5 mm rods (stack + 10), M6 rods (stack + 24) | no limit, the parts follow it |
| Rail: first hole from the end; spacing | 12.5 mm (ASSUMED); 25 mm | every rail hole in base, Y plate and cross plate. Check before you tap | 0.3 mm, else mark from the rail |
| Rail block: bolt pattern, thread depth, length | 20 x 20 mm, M3 x 3.5 deep, 45.4 (MGN12**H**) | Y plate, Z carriage plate, risers; counterbore depth | pattern 0.2; depth not under 3.3 |
| Lead screw nut: flange, holes, circle, barrel | 22, 4 x 3.5, 16, 10.2 mm | X nut block print, Z nut block holes | 0.2 mm |
| Lead of the screw: turns for 20 mm | 10 turns (2 mm) | `rotation_distance`; an 8 mm lead screw does not hold Z | exact |
| Y idler: bore, height, tooth count | 5, 9 mm, 16 | spacer washers, belt line | 0.3 mm |
| Reducer: bore, key, output face threads and their depth, mass | 14 H8, 5 mm, 4 x M6 on 65 mm, 11 deep (ASSUMED), 1.2 kg (ASSUMED) | flange plate, M6 x 12 length, pitch and Z margins | mass +0.3 kg |
| Reducer input flange: motor holes, threaded or through, thickness | 4 x **M5 threaded (ASSUMED)** on a 47.14 mm square, 6 mm thick | the four M5 x 12 screws; plain holes need M5 x 16 with nuts | buy to fit |
| NEMA 23: size, mass, shaft | 57.3 square, 76.5 long, 6.35 D shaft, 1.2 kg (ASSUMED) | sleeve, room behind the yoke arm | 0.5 mm |
| Z motor: length | 60 mm | room above the tower, cable | 1 mm |
| Load cell: hole pattern, which end is M4 | 80 x 12.7 x 12.7 | nut block and tongue | 0.2 mm |
| 6004, 6201, 6002: outside diameter | 42, 32, 32 mm | laser-cut seats: each bearing must go in by hand with 638 | try each one |
| 6002: radius of its inner corner | 0.3 mm (ASSUMED), clears the shaft's R0.25 | trunnion drive shaft: release it after this | not under 0.3 |
| 608 in the printed end block | 22 mm | `x_screw_end_block` | try it |
| LMK8UU: flange, holes | 25 square, 4 x 3.4 holes, 16.97 mm square (24 mm circle) | X plate | 0.2 mm |
| Springs, all six: free length; closed length; inside and outside | 32.0 mm; 8.3 or less; ID 8.5 or more, OD 13 or less. 1.6 N/mm: 1 kg shortens one by 6.1 mm | bed height and force | free length within 0.3 mm of each other |
| Spring plunger in an 8 H7 test hole | pushes in by hand pressure, stays | all six wedges: try one first | |
| Clamp collar for the axle: width | 10 mm | room between front plate and drum | not over 10 |
| M5 washer for the Geneva stack | 1.0 mm | gap to the wheel, 0.5 each side | 0.1 mm |
| AS5600 board: holes, chip height | 20.32 x 12.70, 1.75 mm (ASSUMED) | encoder bracket, magnet gap | 0.3 mm |
| Pumps: flange holes, tube size | 62 mm (ASSUMED; slots take 52 to 66), 2 x 4 mm | pump stands | in the slots |
| Air pump: can diameter | as the cradle (ASSUMED) | air pump cradle | try it |
| Relay board: holes | 59 x 33 mm (from a photo) | posts in the controller box print | 0.5 mm |
| USB-C plug: length of the body | 27 mm at most | controller box wall | |
| Float switches: stem under the shelf, float diameter | 36 mm and 17 mm at most (ASSUMED) | float switch bracket print, water level | not over |
| Cable chain: end bracket holes | ASSUMED | chain brackets | mark from the chain |
| Servo: ears, shaft offset | SG90 | camera housing | 0.3 mm |
| 1/8 in acrylic: thickness | 3.175 mm | drawers, jigs | 0.15 mm |
| Plate thickness, .250 and .500 | 6.35 and 12.7 mm | counterbore depth: leave a 3.0 mm web under the rail block screws | see the note |
| Each chisel: length over all | 273 mm at most | the longest one must clear the Geneva crank | not over 273 |
| Each chisel: width at the edge, thickness | bands in `chisel_params.json` | guide faces, wedges and jaws: order these last | inside the band |

SendCutSend's own sheet tolerances: .250 in 6061 +-0.027 in (0.69 mm), .313 +-0.014, .500 +-0.043, .250 in 4130 +0.030/-0.010. The Geneva wheel, disc and crank are 4130: measure them, and set the 0.5 mm gaps with washers.

**Chisels.** Calipers are not needed to start. The guides are made for the whole band of published sizes, and `stinger_run.py --calibrate` measures how each chisel really sits. See `reports/chisel_band.md`.
