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


## Joint-kind rules, second pass (12 Dec 2026, later the same day)

The first pass read every pin in a clearance hole as a revolute, and on the held-out files below that was wrong every time. New rule. The fastener cues (1) were written from the gripper (the training file) and physics before the other files were run. Rules 2 and 3 (the conservative default) were written **after** I saw that cues alone left every revolute on the OpenROV and roller-holder files wrong, so those two files are not clean held-out data for rules 2 and 3; the other seven were never looked at before the final run, but none has a hinge either:
1. Cues that a pin is a fastener: a head or flange seated on the hole part's face; the same pin locked into another part on its axis (thread or press); three or more identical pins through the same part (a bolt pattern, decisive alone). Any cue makes it `fixed`.
2. Otherwise a pin is a hinge pin only if two different parts ride on it (clearance in both). The larger part holds the pin and the others turn on it; the faces where hinge leaves touch are sliding contacts, not mates.
3. A pin in one part's clearance hole alone is `fixed` and listed as a candidate hinge (`mate_overrides` makes it revolute).

Results with the rules frozen:

| Set | Files | Parts | Revolutes asserted | Truth (read from part names and geometry) |
|---|---|---|---|---|
| training | gripper body (iiotntust/1121robot) | 17 | 0 (was 7) | none: standoffs and screws |
| held out (see the note above) | OpenROV battery tube, IMU and topside assemblies (OpenROV/openrov-hardware); roller holder assembly of M8 bolts, washers, nuts and 608 bearings (fellesverkstedet/fabricatable-machines); CAD Pad, Retro-Lite speaker, AGI shm sensor, ProForge door hinge, gmsanchez hinge | 3 to 23 each, 9 files | 0 (the first pass had asserted 15 on the first two) | none that I can see: fasteners, washers, nuts, tube-and-endcap fits |

So the false-hinge problem is fixed on these files. What this does not show: none of the held-out files contains a hinge assembled in place, so the true-hinge side is tested only on synthetic assemblies (`tests/test_verify.py`: a two-leaf hinge on one pin is found as a revolute with a sliding leaf contact). I did not find a public STEP assembly with a hinge in place and a stated joint type to test on. A shaft through two parts with a bolt-like head or thread elsewhere will be read as a fastener, and a hinge whose pin passes through one part only needs `mate_overrides`.

Travel limits (`infer_limits`) sweep each continuous joint to its first contact with a part the pair may not touch, bisected to 0.1 degree. Closed form check: a flap beside a stop block hits it at 19.1 degrees and the sweep finds 19.1 within 0.5 degree (tolerance 0.01 mm3 of overlap; the default 0.5 mm3 adds about 1.5 degrees on that corner).
