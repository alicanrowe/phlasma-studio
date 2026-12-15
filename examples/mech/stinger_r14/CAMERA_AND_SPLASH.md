# Stinger r14: will the camera see enough, and will water reach the electronics? (11 Dec 2026)

## 1. Camera: numbers
Smallest feature the optics can show = the larger of 2 pixels on the object and the diffraction spot (Airy disc, 550 nm) at the object. Depth of field allows 2 pixels of blur. The working distance is the existing 155 mm.

| Setup | um per pixel | field of view | depth of field | smallest feature |
|---|---|---|---|---|
| Pi Camera 3 (as in r13), f/1.8 | 44 | 204 mm | 10.4 mm | 89 um |
| Pi HQ camera (IMX477) + 16 mm lens, f/2 | 13.5 | 55 mm | 1.0 mm | 27 um |
| same, f/2.8 | 13.5 | 55 mm | 1.5 mm | 36 um |
| HQ + 25 mm, f/2.8 | 8.1 | 33 mm | 0.56 mm | 23 um |
| HQ + 35 mm, f/4, 155 mm | 5.3 | 22 mm | 0.38 mm | 24 um |

What an edge needs: scratches left by a 1,000 stone are about 10 to 15 um wide, 3,000 about 4 um, 10,000 about 1 um. A sharp edge has a radius of a few um or less; a wire edge (burr) is 5 to 20 um. Verdict:
- **The r13 camera (89 um) cannot judge an edge.** It only sees flats and chips wider than about 90 um: a grossly dull or unhoned edge.
- **HQ camera + 16 mm lens (27 um, 55 mm field so a 1 in chisel fits in one frame, 1 mm depth of field)** also sees nicks, missed spots and a visible wire edge, and can compare glint along the edge. It still cannot resolve 3,000 or 10,000 scratches or tell a 2 um edge from a 5 um edge. No camera at this price and distance can; that would take a 4x to 10x microscope objective. Treat the camera as a defect and missed-spot detector, not a finish gauge. The honing quality comes from the angle control and the stone sequence.
- Because depth of field is 1 mm, the edge must be within about +/-0.5 mm of focus. The robot can step Z in 0.0125 mm increments, so `edge_check` should take 3 frames at -0.4, 0, +0.4 mm and keep the sharpest.
- Lighting: the coaxial NeoPixel ring is kept; it is the reason a sharp edge reads dark and flats glint.
- Focus is manual on the 16 mm lens: set it at the 155 mm pose during calibration step 7 and lock the ring.

Decision: camera = HQ + 16 mm on a Pi Zero 2 W camera node on the bridge, sending JPEGs to the main Pi over the network (`firmware/camera_node.py`; `stinger_run.py` reads it with `CAMERA=http`, default). This removes the 1 m ribbon problem. The HQ camera is larger than the Pi Camera 3 (38 x 38 mm board, C-mount lens about 50 mm long): **the printed camera housing and bracket need a remake and a clash check; that is not done in the CAD yet.**

## 2. Splash: numbers
Method: Monte Carlo ballistic droplets (gravity, no drag) from the three mist nozzles (4 m/s, 33 degree cone), the rinse nozzle (5 m/s) and the air jet (9 m/s, half the droplets), flown through the CAD part bounding boxes (conservative) in the hone pose, with one bounce of secondary splash (15 % of impact speed) off whatever they hit. 700 droplets per source, stage at x = 0 and x = +111 mm. This is an estimate of relative exposure, not a fluid simulation.

Hits on electronics, out of 1,750 primary droplets (stage x = 0 / x = +111):
| Part | direct | after one splash |
|---|---|---|
| Camera and ring light | 0 / 0 | 370 / 388 (22 %) |
| X stepper | 10 / 0 | 25 / 0 |
| Pumps (mist, rinse, air) | 15 / 0 | 18 / 0 |
| 24 V supply (LRS-150-24, open frame) | 9 / 0 | 20 / 0 |
| Controller box (Pi, Octopus) | 12 / 12 | 9 / 4 |
| Y stepper, Z stepper, pitch motor, Geneva motor, hall sensor, encoder, load cell | 0 | 0 |

Reading it: the camera is the real problem (the rinse and air jets sit next to the lens, 155 mm from the edge, and droplets bounce back). The rest is stray overshoot (about 1 % of droplets, mostly mist passing over the stones) reaching the X motor, pumps, supply and the controller box. Motors above and behind the stones, the encoder and the load cell see nothing in this model.

Fixes:
- **Controller box (remade, in the CAD):** lid has no slots, a 15 mm skirt as a drip edge, e-stop hole; vents moved to the rear wall (the side facing away from the spray) under a hood with side cheeks, slots open downward; cut-outs for the rocker, USB-C, Ethernet and two M16 glands. New STLs `print/controller_box.stl`, `controller_lid.stl`, `controller_vent_hood.stl`. Clash check (hone pose): 0 clashes. Print in ASA, 4 walls, seal the lid with 2 x 3 mm EPDM cord or tape, use IP68 glands. Not tested with water.
- **24 V supply:** swap to the IP65 Mean Well HLG-150H-24A (BOM updated). The CAD still shows the old footprint.
- **Camera:** needs a cover that closes during mist, rinse and air. Design: micro servo on the camera node (GPIO 12 PWM), a printed flap hinged above the lens, 34 mm wide so it fits between the two nozzle blocks, opening forward and up for inspection only. **Not modelled or clash-checked; not in the firmware yet.** An air-purge snoot is the alternative.
- **X stepper and pumps:** IP20 parts with about 1 to 2 % exposure from stray mist. Add a printed drip hood over each; not modelled (a hood over the X motor must be checked against the stone table at full shift).
- **Real test:** run the machine with a sheet of water-sensitive paper (or dry paper towels) at each electronic part for one full chisel set before trusting any of this.

## Update 11 Dec (later): the fixes are in the CAD

What changed: Pi HQ camera + 16 mm lens in a printed housing (`camera|housing`), 24-LED ring (OD 66, ID 52), 2 mm acrylic window in a printed bezel, SG90 servo splash cover (closed for every wet move, swung aside only while a picture is taken: `/cover?state=open|closed` on `camera_node.py`, `cover()` in `stinger_run.py`), Pi Zero 2 W node box on the bridge mount plate, rinse and air jets moved 50 mm outboard and toed in at the edge 155 mm away, pump drip hood (wall + roof), X-motor splash guard, Mean Well HLG-150H-24A (IP65) placed at x -215, y -440. Printed parts: `print/camera_*.stl`, `pump_drip_hood.stl`, `x_motor_splash_guard.stl`.

Checks: full 38-pose `check_clip` sweep 0 clashes (cover open in the inspect pose, closed elsewhere); `audit_conn` passes (screw nuts engaged 16 of 16 mm at all three X positions).

Splash re-run (`tools/splash.py`, 1,750 primary droplets per stage position, one bounce; relative estimate, not fluid dynamics). The window, bezel and cover are tested exactly in the camera's own frame, because a bounding box of a thin tilted disc is far too big:
- **Splash window: 0 hits** at both stage positions (x = 0 and +111). The closed cover stopped 144 and 128 droplets, the bezel rim 17 and 19.
- The lens, ring and board sit behind the window and bezel, so they get wet only through the window. (The tool also prints a "lens, ring, board" count of about 650; that is the bounding box of the tilted lens barrel and is an artifact, not water.)
- Pumps: 8 hits (was 33, before the hood). X stepper: 27 (was 35, the guard helps only a little; bounding boxes overstate it). Controller box: 20 at x = 0 and 17 at +111 (about the same as before: about 1 % of droplets). The 24 V supply is IP65, so its 52 hits do not matter.
- Not tested: real water on paper, and what the open cover collects during the one-second picture (the jets are off then).
