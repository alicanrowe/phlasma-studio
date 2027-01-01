# STINGER r14 camera node: assembly and wiring check (12 Dec 2026)
Geometry from `stinger_real.pi_zero_node()` (the private CAD repo). Every pair of parts in the node was intersected: **0 mm3 overlap** (box, Zero, chip, buck, coil). 8 poses re-swept against the machine: clean. What the check changed:

- The first buck design stood the shelf on posts at x +/-18, y +/-9, which went straight through the Zero's circuit board. Posts now sit at the Zero's own mounting holes (58 x 23 mm pattern): a 2.2 mm seat boss under the board, an M2.5 pin through the hole (1.4 mm radius hole) up to a 2 mm shelf at z 8 to 10. The buck sits on the shelf (z 10 to 13), its coil to z 22. Zero chip top is z 6.4, so the shelf clears it by 1.6 mm.

**r15: the node box was redrawn for the Pololu D24V50F5 regulator and screwed boards. The wire list below still holds; the box coordinates in it are those of r14.**

Wires (22 to 26 AWG, silicone insulation, about 1.6 mm OD, minimum bend radius taken as 10 mm):
| Wire | From | To | Route in the box | Length to cut |
|---|---|---|---|---|
| 24 V in, 2-core | cable from the drag chain, 2 A fuse at the supply end | buck IN+ / IN- at the +x end | enters the +x slot (x 31 to 34.6, z 14 to 24), 9.5 mm to the buck end, straight in | 40 mm inside the box |
| 5 V, 2-core | buck OUT+ / OUT- | Zero 5 V and GND pads | down the +x side past the shelf edge (shelf ends x 31.5, buck at 21.5: 10 mm gap, one 90 degree bend) | 45 mm |
| Ring data | Zero GPIO18 | 74AHCT125 input, then ring DIN | the 74AHCT125 goes on the shelf beside the buck (free area x 22 to 31, y +/-13), 3-core out through the -x slot | 120 mm to the ring |
| Ring 5 V and GND | buck OUT | out through the -x slot to the ring | shares the 5 V tap | 120 mm |
| Servo, 3-core | Zero GPIO13, 5 V, GND | SG90 in the camera housing stand | -x slot | 150 mm |
| Camera ribbon | Zero CSI | HQ camera | -x slot (x -34.6 to -31, z 6 to 12, 20 mm wide) | 150 mm |

Findings still open:
1. **Fixed in this pass:** the camera ribbon slot was 12 mm wide and the FPC is 16 to 17 mm wide, so it is now 20 mm (`print/camera_node_box.stl` re-exported).
2. A Zero 2 W has no header. GPIO13, GPIO18, 5 V and GND are soldered to the pads (the CAD has none); a soldered pin header 8.5 mm tall would hit the shelf, so do not fit one.
3. Strain relief at the +x slot is a zip-tie point on the box wall; not modelled.
4. For the Pi 4 alternate (`camera_node_box_pi4.stl`, 93 x 64 x 26) there is no buck bay yet: the buck would sit beside the board (free area about 93 x 30).
5. **Servo angles (r15).** Power the node first: the servo goes to -50 degrees. Fit the horn so the flap lies over the window there; +50 swings it aside. GPIO13 carries the servo, GPIO18 the ring.
6. Software on the node: Raspberry Pi OS Lite, `python3-picamera2`, `gpiozero`, `rpi_ws281x`, `camera_node.py` run as root from a systemd unit. Pictures are 2028 x 1520 (whole 4:3 sensor); the edge score depends on that shape.
