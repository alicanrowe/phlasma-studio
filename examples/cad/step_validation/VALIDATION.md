# STEP mate inference on public open-hardware assemblies (12 Dec 2026)

Reference = exact B-rep distance between every part pair (OpenCascade, <= 0.05 mm counts as touching). This checks that inferred mates sit on real contacts (precision) and that real contacts get a mate (recall). It does **not** check joint kinds: STEP carries no mates, and the source CAD's own mates were not available.

| Assembly (public repository, file) | Parts | Touching pairs | Mates inferred | Precision | Recall | Notes |
|---|---|---|---|---|---|---|
| iiotntust/1121robot, EOAT_Assembly_Gripper_Body-Only.step | 17 | 24 | 24 | 1.00 | 1.00 (0.625 before the thread rule) | 7 revolute inferred, none is a real hinge (see below) |
| gmsanchez/skd1_extra, hinge_assembly.step | 4 | 4 | 4 | 1.00 | 1.00 | all planar contacts, so all fixed |
| Makertech3D/ProForge-5, P5 Door Hinge Assembly.STEP | 3 | 2 | 0 | n/a | 0.00 | file is laid out exploded: the pin is not inside the hinge leaves; contacts are not plane-on-plane or pin-in-hole |
| richardjm/voron-parts, Simplish-Hinge | 2 | 0 | 0 | n/a | n/a | exploded, parts do not touch; reported as unmated, correctly |
| charMstr/these_armstrong_charlie_2025, pillow block x2 | 2 | 0 | 0 | n/a | n/a | two separate bearings; reported unmated, correctly |
| 5 single-part files (gripper finger, gearbox, actuator shaft, LCD hinge, Valkarye) | 1 | 0 | 0 | n/a | n/a | nothing to mate |

What the run found:
- **Threaded fasteners.** 9 of 24 gripper contacts were first missed: standoffs drawn at their thread's major diameter in tap-sized holes (0.33 to 0.38 mm of radial interference). I added a rule (interference up to 0.5 mm reads as a threaded engagement, fixed). The rule was written after seeing this file, so the 1.00 recall on it is not a held-out result.
- **Kinds are wrong for clamped fasteners.** A screw or standoff in a clearance hole reads as a revolute because geometry cannot tell it from a hinge pin. All 7 revolutes on the gripper are really fixed; 3 are now flagged AMBIGUOUS (the same pin is also locked into another part on its axis) and the other 4 are not caught. A person has to confirm revolutes (`mate_overrides` in the manifest).
- **Exploded layouts cannot be mated by geometry.** Two of the five multi-part files are exploded or separated, and get no mates (correct: unmated is reported, and `verify` fails its "every part has a mate" row).
- Speed: under 0.2 s per file here (the largest has 17 parts).

Three real contact-bearing assemblies is a small sample. The honest summary: contact detection is reliable where parts are assembled in place and joined by planes, pin-in-hole and threads; joint kind is only reliable for fixed joints, and revolute needs a person's check.
