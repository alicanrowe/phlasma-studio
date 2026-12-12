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


## Held-out hinges: a public robot arm with documented joints (12 Dec 2026, afternoon)

File: 3rdemOkumus/E0-ARM_V1.0, assembled STEP (16 parts; 15 designs). Its README documents the joints of the native assembly, so this is the first file here with ground truth for joint kinds. It was chosen and run once with the rules frozen as they stood after the second pass; none of its numbers was used to tune a rule. The repository states no license, so the file is not copied here (`e0_arm.py` downloads it).

| Ground truth (README) | Inferred | Result |
|---|---|---|
| J2 shoulder, J3 elbow, J4 wrist: revolute on a pin | 3 revolutes, each a bracket turning on a pin held by the other part | 3 of 3 found, on the right pins, **0 false revolutes** |
| J1 base rotation, revolute (-170 to +170 degrees) | planar contact between base housing and rotating table: fixed (bolted assumed) | **missed**: a rotation about a face normal with no pin leaves no geometry to read |
| G1, G2 jaws, sliders (0 to 30 mm) | fixed: the guide rod is pressed into the gripper body, which counts as a fastener cue | **missed**; and there is no prismatic kind in the inference at all |
| everything else rigid | fixed | right |

After seeing this result I added one reporting change (not run on this file before): a pin whose only cue is "locked into another part, no head" is still asserted fixed but is now flagged `candidate_revolute`, so a person is told the four jaw-on-rod mates may be slides or turns. That change is not held out, and it also flags some screws on the earlier gripper (a candidate is a question, not an answer).

Travel limits by sweeping to first contact on the three inferred revolutes: shoulder -109.4 to +109.4 degrees, elbow -180 to +18.8, wrist -180 to +18.8 (2.6 s). The README records no numeric limits for these joints, so there is nothing to compare them to; they say where the solids first touch, not where the designer meant the joint to stop.

Summary of what is now known about joint kinds: on one real assembled arm, pin hinges with a pin through a bracket and a held pin are found without false positives; rotations without a pin (a turntable) and slides are not found. One arm is one sample.


## Second held-out arm: SO-ARM102 follower (12 Dec 2026, evening)

File: roboninecom/SO-ARM102, models/step/SO-ARM102_Follower.STEP (CERN-OHL-P-2.0, SolidWorks export, 220 parts, 34 MB), run once with the rules as they stood after the E0-ARM pass. Ground truth is the design itself: a five-joint arm plus a gripper, all revolute (servo horns).
Result: 99 mates inferred, **all fixed, 0 revolutes asserted, so 0 of the 6 true revolutes found** (no false ones either); 5 pins flagged as candidates; 201 part instances reported as having no mate (screws and servo internals without a pin-in-hole or plane contact the rules read). 88 s for 220 parts.
Why: here a revolute is a servo horn screwed to a link, so the rotation lies between a servo body and a horn that touch only through planes and screws; nothing in the geometry says which of those planar contacts rotates. This is the case the turntable on E0-ARM showed too (rotation about a face normal, no pin).
What this means for the earlier claims: the pin-hinge rule works where a pin goes through a bracket (E0-ARM, 3 of 3) and does nothing for servo-driven revolutes (SO-ARM102, 0 of 6). Prismatic inference (the E0-ARM jaws on two guide rods) was **not implemented**: no unseen assembly with sliders was available, and a rule written from E0-ARM alone could not be tested on anything held out. `mate_overrides` remains the way to state those joints.

## Names and motion hints (12 Dec 2026, late)
`step_mates.apply_hints` reads instance and product names (the reader now keeps the product name; SO-ARM102 instance names are bare ids like NAUO157, the product names carry STS3215_Servo). Planar contacts that touch an actuator-named part become candidates (SO-ARM102: 5 candidates before, 13 after, 0 asserted revolutes still), and `infer.motion_hints` states what moves. This does NOT find the six servo revolutes by itself: it narrows where a person must look. SO-ARM102 was already seen, so it is no held-out test, and a second unseen arm was not run.

## Servo grouping (12 Dec 2026, late)
`step_mates.servo_groups` joins actuator-named pieces that are mated to each other into one servo each. SO-ARM102 follower (6 servos in the design): 8 groups, six of 3 to 5 pieces (one per servo, 6 of 6) and two single loose "Main Wheel" pieces (horn discs that did not mate to a servo group). Each group lists the parts it touches (0 to 3), but which of those is the rotating output is not decided, so no revolute is asserted and the earlier "0 of 6 hinges" stands. Inference work on this file stops here: SO-ARM102 has been seen, so more rules written against it would not be a test.

## SO-ARM102 follower against its published numbers (12 Dec 2026)
What was and was not done. The STEP could not be used as a mate model: its instance poses are not one consistent assembly (for example the two "Upper arm" parts sit at (-107, -229, -239) and (-117, -227, -199) mm), and servo attachments are only partly found (see the grouping note above). So the joints are STATED: a serial chain (base rotation, shoulder at 85 mm height, links 119, 139 and 62 + 132 mm axis to axis, all from the maker's docs/specifications.md) was built by hand, and PHLASMA's holding-load solver (`mates.driver_loads`, virtual work) gave the torques. Script and output: `so_arm102_static.py`, `so_arm102_static.json`.
Inputs that are published: link lengths, horizontal radius 483 mm, rated payload 300 g, servo models (shoulder and elbow STS3250), peak current 3.28 A at 300 g. STS3250 stall: 50 kgf.cm (4.90 N m) peak at 12 V, 16 kgf.cm (1.57 N m) rated, stall current 4.2 A (retailer listing of the Feetech part, not the maker's sheet). Not published, so assumed: link masses (plastic volumes from the STEP, PET-CF 1.3 g/cm3 at 25 % to 100 % fill) and servo mass 70 g.
Results, arm straight out horizontally with the rated 300 g at the tip:
- Shoulder 2.17 to 2.71 N m, elbow 1.50 to 1.81 N m (hand check of the elbow at 25 % fill: 1.50). Against peak stall the margins are 1.8 to 2.3 (shoulder) and 2.7 to 3.3 (elbow): the rated payload is inside what the servo can deliver.
- Against the RATED 1.57 N m the shoulder is at 0.58 to 0.72 and the elbow 0.87 to 1.05: the published 300 g payload needs more than the servo's continuous rating at full extension, which fits the maker's own note that the tip sags about 50 mm at full extension under stock settings. PHLASMA does not claim the arm holds it indefinitely.
- Published peak current 3.28 A of a 4.2 A stall current scales to about 3.8 N m on the busiest servo, linearly (no-load current ignored). That sits above the static 2.2 to 2.7 N m, as it should for a moving trajectory, so the static numbers are consistent with the one measured figure available. This is a consistency check, not a match: it brackets, it does not validate to a percentage.
- Reach: the five published axis-to-axis lengths summed straight out give 452 mm against the published horizontal radius of 483 mm (-6.4 %). The table has no horizontal offsets, so PHLASMA cannot reproduce 483 from it; the gap is unexplained here, not confirmed as offsets.
Limits: one pose, statics only (no dynamic torque, no wrist-roll or gripper servo, STS3235 wrist stall torque not found), link masses and servo mass assumed, joints stated by hand rather than inferred.
