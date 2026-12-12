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
