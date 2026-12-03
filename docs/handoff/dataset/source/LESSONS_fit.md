# PHLASMA fit lessons (each is an automatic check in garment/fitgate.py or glove_scene.py)
1. Slack is the failure, not strain. Wrist ease 66 mm made the glove humps while strain was fine. Check girth ease per section against a band.
2. Ease bands (glove, mm): knuckles 8-24, finger pip 3-12, dip 2-12, thumb 3-12, closed wrist 10-28.
3. A global girth number hides local bumps: run hump_score (gap minus its own smoothed envelope, limit 2 mm) on the SOLVED surface, not the smoothed render surface.
4. If the donning width (knuckle girth + ~30 mm) and the closed wrist band conflict, the pattern needs a closure (vent/snap) crossing the joint line. A wider wrist is not the answer.
5. Anything sewn on top (pocket, patch, tag) must lie on the cloth: patch_gap p95 <= 2 mm. The uniform v9 thigh pocket stood 20 mm off.
6. Every interior stitch hole needs a partner hole, a row of 4+, or a declared tack. Holes left by a moved tag or missing backing strip are orphans and must not render as stray stitches.
7. Renders must show the solved surface, or the check must run on the render surface too; a smoothed render hides a failing solve.
8. Leather limits come from a pull test of that leather; an uncalibrated leather fails the strain check.
