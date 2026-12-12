# STINGER r14: CNC request for quote (one RFQ, 16 parts)
Upload the STEP files in `cnc/` with the drawings in `drawings/` (SVG). Quantity 1 each unless noted. Tolerance: general +/-0.1 mm; bores for bearings and shafts per the drawing; moving jaws and the guide slot reference faces flat 0.02 mm and square to the bore axis 0.05 degrees.

| File | Qty | Material | Notes |
|---|---|---|---|
| moving_jaw_0..5.step | 1 each (6) | 303 stainless | clamps one chisel each |
| drum_axle.step | 1 | 20 mm h6 shaft stock, turned | |
| trunnion_drive_shaft.step | 1 | steel or stainless | 14 mm keyed journal, key 5x5 |
| trunnion_idle_shaft.step | 1 | steel or stainless | |
| geneva_hub.step, geneva_driver_hub.step | 1 each | 6061 or steel | grub screw on shaft flat |
| drum_front_flange.step, drum_rear_plate.step | 1 each | 6061-T6 | the rear plate has new lightening holes (r14b) |
| drum_core.step | 1 | 303 stainless | **pitch counterweight, 3.2 kg, see BALANCE.md.** 68.0 +0/-0.1 OD, 20.4 bore on the axis, 6 x 6.4 on a 60 mm circle. Ground or turned finish; the laminations slip over it |
| tower_top_plate.step | 1 | 6061-T6 | |
| reducer_flange_plate.step | 1 | 6061-T6 | M6 x12 to gearbox, M5 x16 to yoke arm |

Vendors that machine 6061 and 303: Xometry, PCBWay CNC, SendCutSend CNC (6061 only). Prices in `bom_v5.csv` are estimates until a shop quotes. Nothing has been sent to a shop.
