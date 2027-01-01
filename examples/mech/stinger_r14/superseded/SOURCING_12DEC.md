# STINGER r14: in-stock sources (checked 12 Dec 2026)
Read from live product pages; stock moves daily, so re-check at purchase. Nothing has been ordered.

| Part | Plan line | State 12 Dec | Substitute that is in stock |
|---|---|---|---|
| Raspberry Pi 5 4 GB (Klipper host) | $130 Adafruit | Out of stock at Adafruit, PiShop ($110), SparkFun ($110) | **Pi 4 Model B 4 GB, $100.00, in stock at PiShop.** Klipper + Moonraker + Mainsail run on a Pi 4. Firmware needs no change; the camera runs on the Zero node, not the host. Power: 5.1 V 3 A is enough, so the 5 A buck on line 31 can be a 3 A one. |
| Pi Zero 2 W (camera node) | $19.80 Adafruit | Out of stock at Adafruit, PiShop ($17.25), SparkFun ($19.00, one per account) | **Pi 4 Model B 2 GB, $67.50, in stock at PiShop** (+$47.70). `camera_node.py` runs unchanged on any Pi with CSI and gpiozero. Keep the Zero line if you can wait for a restock. |
| Pi HQ camera (IMX477) | $55 | Out of stock at Adafruit | Not confirmed in the US. Any IMX477 C-mount board works (Arducam IMX477 HQ, Pi Hut). Check the board size against the 24 LED ring housing before ordering. |
| 16 mm lens | $77.50 | **In stock** at Adafruit (60) | none needed |
| Ohishi stones | $60 to $65 each | Unavailable at Lie-Nielsen | Kept per alican. The UK dealer Classic Hand Tools lists the same 205 x 75 x 25 mm size. A US stand-in at the same size is the Norton 1000 grit single stone (Zoro, $90.55) for the first stone only. |

Cost effect of the safe path (Pi 4 4 GB host + Pi 4 2 GB node): about +$85 over the plan. Not applied to `bom_v5_total.json`; apply it at purchase time.

## Applied 12 Dec (later)
- Host is now a **Pi 4 Model B 4 GB at $100** in `bom_v5.csv` and `bom_v5_total.json`. Same board size and mounting holes as the Pi 5, so the controller box is unchanged. Klipper config needs no edit.
- The camera node **stays the Zero 2 W** in the BOM. A Pi 4 2 GB node would not fit: `camera_node_box` is 69 x 34 x 16 mm, a Pi 4 is 85 x 56 mm. If the Zero stays out of stock, the box (the private CAD repo `pi_zero_node`) needs a 90 x 60 redraw and a clash sweep. Not done.
- IMX477 board: still no confirmed in-stock US listing. Newegg shows Arducam-type IMX477 C-mount kits (UCTRONICS about $95, one Arducam kit out of stock); Newegg and Arducam pages would not load for a stock check. Buy only after reading the live page.
- McMaster pages load by script and could not be read, so small hardware lines (screws, nuts) stay estimated at $0.08 to $0.22 each; the total effect of any error there is under $20.

## Pi 4 camera-node box (alternate, built 12 Dec)
`print/camera_node_box_pi4.stl`, 93 x 64 x 26 mm (the Zero box is 69 x 34 x 16). Select it in the CAD with `STINGER_NODE=pi4` (the private CAD repo `stinger_real.pi4_node`). Clash sweep in 5 poses (inspect, hone, back, lift, flatten) at X = -111, 0, +111: **the box adds no clash.** Three clashes show at X = -111 with the Zero box too, so they are not caused by it: bed plate against the suction tube (80 to 190 mm3; the tube is flexible and drawn at a fixed length in CAD) and, in the back pose only, chisel 0 against the felt (976 mm3). Those poses at the X end are not in the run plan; the 38 pose sweep of 11 Dec uses X = 0 only for these states. Not checked: wire routing inside the larger box, and the extra 30 g on the bracket.

## Recheck 12 Dec (afternoon, search snippets, undated retailer pages)
- HQ camera (IMX477): Micro Center lists it in store (Chicago 5, Brentwood 1), the only US source seen in stock; Waveshare US $79.99 out of stock; Newegg Arducam/KEHIPI boards out of stock. Confirm at microcenter.com before ordering; price runs above the $50 launch price.
- Zero 2 W: still no US bare-board stock found. In stock abroad: Rapid Online (UK, GBP 13.80 ex VAT), Galaxus (EU). Fallback stays the Pi 4 2GB alternate node box (print/camera_node_box_pi4.stl).
