# Stinger r15: what to order, from whom, in which order

# {{banner}}

Nothing has been bench tested. Most prices below are estimates or old quotes.

## Measure these on arrival, before you cut, drill or order what depends on them

| Measure first | Then release |
|---|---|
| The 20 drum discs, clamped in one stack | drum core (CNC), the two 5 mm rods, the six M6 rods |
| Rails: first hole from the end, spacing. Blocks: pattern and thread depth | base plate, Y plate, cross plate, Z carriage plate; tapping any rail hole |
| Lead screw nuts: flange, holes, barrel. Lead: 10 turns for 20 mm | Z nut block, `x_nut_block` print |
| Reducer: output threads and depth, bore, key, mass. Motor flange: M5 threads or plain holes | reducer flange plate (CNC), right yoke arm, the four motor screws |
| 6004, 6201 and 6002: outside diameter; inner corner of the 6002 | both yoke arms, cradle plates, trunnion drive shaft (CNC) |
| LMK8UU: hole pattern, 16.97 mm square | X plate |
| Load cell: hole pattern, which end is M4 | Z tongue, Z nut block |
| Springs: free length 32.0, closed 8.3 or less | bed assembly |
| One spring plunger in a reamed 8 H7 test hole | reaming the six guide wedges |
| Your six chisels: width, thickness, length | guide faces, guide wedges, jaws (CNC). Last of all |
| Pumps, relay board, servo, AS5600 board, float switches, Y idler | the prints that hold them |

`MEASURE_ME.md` has the sizes and how far off each may be.

Before you order anything, run this. It must say that the package matches its CAD:

```
python3 examples/mech/stinger_r14/tools/make_package.py --cad <CAD folder> --check
```

**Money, as of 1 Jan 2027: {{total}}** in {{total_rows}} rows, without shipping, tax and duty. Most of it is not a firm price:

{{basis_table}}

{{supplier_table}}

## The order of ordering

**Wave 1. Things that decide sizes. Order, measure, then go on.** Rails and blocks, the lead screws with their nuts, the Y idler, the reducer, all five motors, the load cell, the bearings, LMK8UU, the spring plungers (one extra), springs, pumps, relay, the magnet and the cable chain. Ask for the six custom springs now: they take longest. Also the 20 drum discs (`scs/drum_lamination_0.250in.dxf` x 6 and `scs/drum_lamination_open_0.250in.dxf` x 14), because the drum core's length follows their stack. Measure everything in `MEASURE_ME.md`. If a size differs from the CAD, change the CAD and make the package again before wave 2.

**Wave 2. Plates.** The rest of `scs/`. Ask SendCutSend's order review about each file; a person has not looked at them yet.

**Wave 3. CNC.** Send `CNC_RFQ.md` for quotes now if you like: a quote costs nothing. Release the drum core only after the disc stack is measured, and the drive shaft and the reducer flange plate only after the 6002 and the reducer are. Release the six jaws last, after the chisel widths are settled.

**Wave 4. Electronics, water, screws, consumables.** No sizes depend on them, except the controller board stack.

**Last.** The six guide faces, guide wedges and jaws: they depend on your chisels.

**Print any time.** But print the parts that hold a bought part (`x_motor_bracket`, `x_nut_block`, `encoder_bracket`, `pump_stand`, `camera_housing`) after you have measured that part.

## Recommended, not required: a second e-stop at the front

The e-stop sits in the lid of the controller box, at the back. Someone who loads chisels stands at the front and has to reach over the machine. A second latching button at the front, its NC contact **in series** with the first one in the relay's coil wire, costs about $12 with 2 m of cable. It is not in the BOM total and not in the CAD.

## Out of stock on 1 Jan 2027

{{out_of_stock}}

- Lie-Nielsen has had no Ohishi stones since at least 11 Dec. The machine is drawn for 205 x 75 x 25 mm stones. Another brand in that size fits the pan, but the honing numbers are for Ohishi.

## SendCutSend: {{scs_total}}

{{scs_n}} files, {{scs_pieces}} pieces. **The CAD says 6061-T6 for every aluminium plate.** Most of the quotes of 3 Dec were for 5052-H32 and for older shapes, so **every line needs a new quote**. Upload the files as they are (millimetres). Order no tapping and no countersinking there: `DRILL_AND_TAP.md` has it all, and the holes that are missing in the files are meant to be missing (`drill_table.csv`, {{drill_n}} holes).

Anodising is optional. Their limit is 23 x 23 in, so the base plate does not fit.

{{scs_table}}

## CNC shop: {{cnc_total}}, all estimates

{{cnc_n}} parts, one of each. See `CNC_RFQ.md`.

## Your own machines

- **Laser (xTool P3, CO2, acrylic only):** `laser/drawers_sheet1_305x610.svg` and `laser/drawers_sheet2_305x610.svg` from 1/8 in, `laser/camera_window_2.0mm_acrylic.dxf` from 2 mm, and the {{jig_n}} drilling jigs: {{jig_list}}.
- **Printer:** {{print_pieces}} pieces, {{print_kg}} kg. 0.2 mm layers, 40 % gyroid. ASA where water lands, PETG elsewhere.

{{print_table}}

## Shops, line by line

"listed" was read on the seller's page. "seen" comes from a search result or an earlier day. "est." is a guess. Screws are bought in tens with a few spare.

{{shops}}
