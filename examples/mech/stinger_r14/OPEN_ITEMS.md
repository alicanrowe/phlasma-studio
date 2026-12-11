# STINGER r14: what is still open (11 Dec 2026)

1. **r13 CAD source is not in the cloud.** The generator (stinger.py r13, fasten.py, check_clip.py, joint audit) was not saved to the project files. I changed only the output DXFs (removed undersized holes, no outline changes), so the r13 clash results (31 working + 7 flatten poses, 0 clashes) still describe the same plate geometry, but I could not re-run them. A search of the tower and the Mac has been requested.
2. **Prices.** 3 Dec SendCutSend quotes ($2,616 of the BOM) were taken before the hole change; holes removed should not raise them but re-quote in the cart. Checked 11 Dec: NeoPixel ring, HX711 (backorder), Pi 5 4 GB (Adafruit out of stock). Seen in search only: 23HS30 motor, MGN12H rails, Octopus, Kamoer pumps. About 40 BOM rows (standard fasteners, couplers, lead screws, bearings) have no price. Vendor sites that block automated fetches (STEPPERONLINE, VXB, McMaster, Amazon) were not read.
3. **CNC quotes.** Moving jaws, turned parts, drum flange and plate, tower top plate, gearbox flange: estimates only until the STEP files are uploaded to a shop.
4. **Guide face material** (304 stainless 0.060 in) is my assumption; the r13 files only give 0.060 in.
5. **Bought-part mounting** (MGN12H hole pattern and thread depth, screw lengths) is unconfirmed against real parts, as in r13.
6. **Cables** are not modelled in the CAD. A wiring map exists (`WIRING.md`); cable lengths need measuring on the first build.
7. **Controller box** is the plain printed box from r13 (`print/controller_box.stl`); no redesign.
8. **Electronics desk check** (phlasma elec) was not re-run on r13.
9. **Hand drilling accuracy.** The acrylic jigs spot the holes to roughly 0.2 mm; the Geneva parts (4130 steel) and the M5 taps in 0.5 in aluminium need a drill press.
