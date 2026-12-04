# Stinger r13, 3 Dec 2026 (nothing ordered)

Checked in CAD and calculation only. Nothing has been built or bench tested.

## What changed from r11
- Parts are screwed together in the model (97 screws, 58 captive nuts). r11 had touching plates with nothing holding them.
- Yoke beam is full height. Yoke tip movement in the stress model: 1.07 mm and 0.23 deg before, 0.067 mm and 0.018 deg now (working force).
- Edge-tapped holes: 64 down to 2 (Z tongue). The rest are laser-cut T-slots with captive hex nuts.
- Tower gussets merged into the tower uprights as a sloped web (two parts gone).
- Camera mount plate merged into the bridge beam. Taller encoder bracket. Tower upright 4 mm deeper at the front.
- Electrics: tilt motor 23HS30-2804S in the parts list (1.5 A, heatsink, driver fan), drum motor 17HS15, HX711 on J43 with shielded cable, shielded encoder cable.

## Checks passed
Motor margins 2.03 to 2.73, thin walls, cut files, 35 touching joints with 0 unheld, connection audit 88/88, 31 working poses and 7 stone-flattening poses with 0 clashes.

## Not covered
- Electronics desk check (phlasma elec) not re-run on r13.
- Mounting of bought parts (rails, motors to plates) is outside the joint check.
- Cradle stress only partly analysed.
- MGN12H hole pattern and thread depth, and screw lengths, unconfirmed against bought parts.
- 101 hand operations on 14 parts remain, see DRILL_AND_TAP.md. Counterbores need a drill press or a machine shop.

## Quotes (SendCutSend, 3 Dec, before finishing, shipping, tax; nothing in cart)
| Part | Material | USD |
|---|---|---|
| yoke arm x2 | 6061 .500 | 147.80 |
| yoke beam | 6061 .500 | 175.13 |
| tower upright x2 | 6061 .313 | 146.00 |
| tower cross plate | 5052 .313 | 139.15 |
| cradle cheek x2 | 6061 .500 | 117.04 |
| cradle front plate | 6061 .500 | 131.06 |
| cradle rear plate | 6061 .500 | 129.35 |
| bridge beam | 6061 .500 | 115.00 |
| bridge leg x2 | 6061 .250 | 81.54 |
| bed plate | 5052 .250 | 139.04 |
| base plate | 5052 .250 | 259.58 |
| X plate | 5052 .250 | 88.62 |
| Z carriage plate | 6061 .250 | 36.69 |
| **13 changed plates** | | **1706.00** |

Same plates before: $1,582.11. Gussets no longer needed: -$16.76. Net about +$107.
Whole build: about $6,750 (was about $6,640), before finishing, shipping, tax and the unpriced small hardware rows.
