# Algorithms behind each vehicle check

What PHLASMA computes when it judges a surfaced vehicle (`phlasma cad vehicle`), where the method comes from, and what
pins it. Every check is ordinary deterministic code: the same sentence gives the same numbers on every run. No language
model sits anywhere in this path. The sentence itself is read by regular expressions (`read_sentence` in each model
file), and anything the sentence does not say is a stated default that the evidence record prints.

"Validation" below means one of two things, and the table says which: a **textbook case** (the code reproduces a
closed-form answer) or **published data** (the code is compared with numbers a vendor or paper publishes). Where neither
exists yet, the cell says "none yet" and the evidence record lists the matching question as open.

## Geometry and motion

| Check | Method | Reference | Validation | Test |
|---|---|---|---|---|
| Solids, surfaces, STEP | Boundary-representation modelling with the OpenCascade kernel through build123d; lofts through sections, booleans, fillets | OpenCascade Technology documentation; ISO 10303-242 (STEP AP242) | STEP is written, re-read and compared part by part (`nx.check_step`): units, names, solid count, placements, constraints | `tests/test_nx.py`, `tests/test_surface.py` |
| Parts do not collide; joints reach their travel | Each joint is swept through its travel in fixed steps; at each pose the overlap volume of every pair of watertight meshes is taken with a manifold boolean. A joint's range counts only where every pose is clear | Manifold library (exact mesh booleans on watertight solids) | Textbook case: solids with a known overlap and a known gap | `tests/test_mech.py` |
| Mass and centre of mass | Sum over parts. Skins: area from the solid model times a ply-by-ply areal mass (fibre, resin at a stated fibre weight fraction, core, bond films, paint) at light, nominal and heavy resin content. Bought parts: class mass | Gurit, *Guide to Composites*; supplier data sheets for fabric and core | Textbook case: areal mass of a stated layup by hand | `tests/test_laminate.py` |
| Tip-over angle | Angle between vertical and the line from the centre of mass to the nearest edge of the support polygon | Raymer, *Aircraft Design: A Conceptual Approach*, ch. 11 | none yet | none yet |

## Propulsion and energy

| Check | Method | Reference | Validation | Test |
|---|---|---|---|---|
| Fan static thrust at rated power; hover power | Actuator-disc momentum theory for a ducted fan with exit-to-disc area ratio sigma: P_ideal = T^1.5 / sqrt(4 sigma rho A); shaft power = P_ideal / FM; electrical = shaft / eta. Conservative band FM 0.60, sigma 1.0; nominal FM 0.70 | Pereira, *Hover and Wind-Tunnel Testing of Shrouded Rotors*, Univ. of Maryland, 2008; Leishman, *Principles of Helicopter Aerodynamics*, ch. 2 and 6 | Textbook case: open-rotor limit T^1.5 / sqrt(2 rho A). Published data: three production ducted fans (Schuebeler HST 128, 152, 195 mm). Momentum theory reproduces each data sheet's stated overall efficiency within 3 points (0.72, 0.76, 0.78 against 0.72, 0.75, 0.78), and the conservative band asks for 1.42 to 1.53 times the published power, so it is never optimistic | `tests/test_propulsion.py` |
| Pack sized for hover | Fixed-point search: the pack mass at which usable energy equals hover power times the required time, with the pack's own weight in the loop | same as above | Textbook case: the sized pack returns the requested minutes | `tests/test_propulsion.py` |
| Cruise drag and power | Component drag build-up: flat-plate turbulent skin friction (Prandtl-Schlichting) times form factors for wings, bodies and duct rings, plus induced drag C_L^2 / (pi e AR) | Raymer, ch. 12; Schlichting, *Boundary-Layer Theory* | none yet (no wind-tunnel or flight data linked); the record lists cruise drag as open | `tests/test_propulsion.py` |
| Pack built from whole cells | Enumeration: for strings of 10, 12 and 14 cells, the smallest whole number of parallel strings that holds the needed energy; the lightest result wins; mass = cells x cell mass x 1.12 | Cell energy and mass from the Molicel INR-21700-P45B data sheet; the 12 % overhead is an assumption | none yet (no published pack weighed against it) | `tests/test_propulsion.py` |
| Mission energy | Hover allowance plus cruise leg against 80 % of pack energy at 200 Wh/kg | stated defaults | arithmetic | `tests/test_propulsion.py` |

## Flight mechanics

| Check | Method | Reference | Validation | Test |
|---|---|---|---|---|
| Stall speed | V_s = sqrt(2 W / (rho S C_Lmax)) with C_Lmax = 1.25 (assumed, clean wing) | Anderson, *Introduction to Flight* | none yet | none yet |
| Static margin in cruise | Neutral point from wing, V tail (plan-view area and span) and fuselage. Lift-curve slopes from the Helmbold equation; tail downwash 2 a_w / (pi AR), capped at 0.6; tail dynamic-pressure ratio 0.9; fuselage destabilising term from Raymer's empirical factor | Helmbold 1942 as given in Raymer ch. 12; Raymer ch. 16 | none yet; a vortex-lattice cross-check is planned | none yet |
| Cruise clear of the stall | Cruise speed = max(the sentence's minimum, 1.2 x stall speed at the mass limit); the check divides it by the stall speed at the built mass. Stall from W = 0.5 rho V^2 S CLmax with CLmax 1.25 | 1.2 to 1.3 x stall is the usual margin for sustained wing-borne flight (Raymer, *Aircraft Design*, approach and loiter speeds) | arithmetic; CLmax is cross-checked by the build-up's viscous sweep (1.34) | `tests/test_tern_sizing.py` |
| Centre of mass against the independent solve | The handbook neutral point is moved aft by 0.10 mean chords in the design rule. The judge then asks the lattice for: static margin with the hull, static margin with each duct added as a flat panel (least favourable end of a panel-to-cylinder bracket), and the V-tail incidence for level flight at 24 m/s; ruddervator = (that incidence minus the built incidence of -6 deg) / flap effectiveness (thin-airfoil theory, 34 % chord, times 0.8). Trim is a bounded least-squares solve finished with Newton steps | Katz and Plotkin, *Low-Speed Aerodynamics*; Glauert flap effectiveness | Lattice validated on the cases in the aero section below; the duct bracket and the trim deflection have no published case yet | `tests/test_aero.py` (trim closes) |
| Hover trim | Distance between the centre of mass and the centroid of the fan axes | statics | arithmetic | none yet |

## Structure

| Check | Method | Reference | Validation | Test |
|---|---|---|---|---|
| Fork prongs, landing gear, leg links | Euler-Bernoulli cantilever bending of a hollow elliptical tube (I from outer minus inner ellipse), load factor times 1.5 ultimate, against a data-sheet allowable | Bruhn, *Analysis and Design of Flight Vehicle Structures*; 14 CFR 23 practice (3.8 g manoeuvre, 1.5 ultimate) | Textbook case: a solid round bar gives sigma = 32 M / (pi d^3) | `tests/test_structures.py` |
| Wing root | Two spar caps as a two-flange beam: root moment = half-wing lift at 3.8 g times 1.5, acting at 0.42 of the semi span (assumed for a tapered wing), less the mass hung on the wing | Bruhn | Textbook case: cap stress by hand, and relief lowers it | `tests/test_structures.py` |
| Knee drives (WAYFARER) | Static joint torque in each pose against the drive's holding torque, sampled 4000 times over stated uncertainties; the 1st-percentile margin is reported | Monte Carlo with fixed seed | Textbook case: P(pass) equals the normal CDF at one sigma (0.8413) | `phlasma/cad/benchmarks.py`, `tests/test_judge.py`, `tests/test_drive.py` |

The plate and drive solvers used elsewhere in PHLASMA (linear-elastic finite elements on P1 triangles with a mesh
convergence check, minimum-jerk motion, winding thermal hold) are benchmarked against closed-form answers in
`phlasma/cad/benchmarks.py`; every evidence record runs those benchmarks and prints the result. The vehicle structure checks now
also run a 3D finite-element solver (see "Structural finite-element analysis" below) beside the hand calculations, and the record shows both.

## phlasma robot (problem in, buildable robot out)
Standard (alican, 8 Dec 2026): no vibe-coded agent slop. A language model may only read the person's words. Everything that
turns a problem into a design, chooses parts, sizes them and judges them is deterministic code with a named method, a reference,
a benchmark against an exact or independent solution, and tests that pin the numbers. Same input, same answer, every run.
Each section below belongs to one module; add yours when you add an algorithm.

Code: `phlasma/robot/`. Tests: `tests/test_robot.py`. Every `make` re-runs the solver benchmarks and puts each one in the sealed record.

| Step | Method | Reference | Checked against |
|---|---|---|---|
| Words to spec | rule parser (regular expressions, unit table, stated defaults). No model in the loop; a model in front may only fill the same JSON spec | `interview.py` | tests with feet, metres, budgets, power and water words |
| Part choice | exhaustive enumeration of every beam, leg, wheel, motor, belt, pulley, screw, board, supply, pump or valve, battery, panel in the parts set, filtered by performance predicates, ordered by cost: exact optimum under the stated cost, no heuristic and no randomness | `gantry.design`, `parts.candidates` | test pins the chosen set and the numbers; same result twice |
| Beam deflection and stress | Euler-Bernoulli beam, simply supported, midspan point load plus self weight; bending stress sigma = M c / I with a dynamic load factor 1.5 and safety factor 3 on yield | Gere and Goodno, Mechanics of Materials; Roark's Formulas for Stress and Strain | independent finite-element solve (cubic Hermite elements), error 2e-11 on the benchmark beams |
| Column buckling (leadscrew) | Euler, pinned ends, Pcr = pi^2 E I / L^2, safety 3 | Euler; Timoshenko and Gere, Theory of Elastic Stability | finite-element eigenvalue with geometric stiffness, error 1e-8 |
| Leg sway, tool column | cantilever tip deflection F L^3 / 3 E I, with a stated fixity fraction at the wheel plate | Roark | closed form pinned in tests |
| Wheel loads, tipping | static equilibrium with overturning couples from tool drag and axis acceleration | statics | pinned numbers |
| Wheel axle | cantilever bending of the bolt, sigma = M / (pi d^3 / 32), against 8.8 yield with safety 2.5 | Shigley, Mechanical Engineering Design, ch. 3 and 8 | pinned |
| Belt drive | force from m (a + mu g) + process force, torque at the motor with efficiency 0.88 and rotor inertia, motor speed from belt speed and pulley radius; the motor must deliver 1.6 times (2.0 for an assumed curve) the torque on its own datasheet speed-torque curve | motor datasheet curves (interpolated) | pinned |
| Power screw | torque and efficiency from the lead angle and friction angle with the thread half-angle correction; self-locking when tan(lead angle) < mu / cos(alpha) | Shigley eq. 8-5 | independent algebraic form, error 1e-16 |
| Energy and power | stepper power 0.5 V I per energised motor, pump power on the water rows, board idle all day; battery sized by energy (usable fraction, cold derate, converter loss) and by power (C-rate), panel by sun hours and loss factor | `gantry.pick_energy` | pinned; sized-by-power case tested |
| Motion judge | MuJoCo rigid-body model (three slide joints, reflected rotor inertia, Coulomb and viscous friction, process forces) run over the whole job under the same controller that is written out: trapezoid references, feed-forward plus PD, force clipped to the motor curve | MuJoCo (Todorov et al.) | a free mass under constant force matches F t^2 / 2m within 0.1 %; trapezoid distance and time exact; run is bit-identical twice |
| Manufacturing | minimum hole diameter, hole to edge, web between holes against plate thickness for the cutting process; stock thickness; fits the sheet; exact solid clash check (OpenCascade and manifold booleans); printed parts: bed fit and overhang area | `judge.PROCESS`, `phlasma/cad/buildable_rules.json` | tests plant mistakes in `tests/test_cad.py` and `tests/test_buildable.py` |
| Evidence | every check becomes a requirement with value, limit and margin, sealed and re-verified; two requirements stay open on purpose (vendor check, field use) | `phlasma/assure` | `test_end_to_end_small_bed_is_judged_sealed_and_the_controller_agrees` |
| Re-judging | same selection under new figures, and best selection now, over an updated parts set | `verbs.rejudge` | tested with a new battery |

### Rover family (`phlasma/robot/rover.py`)
| Step | Method | Reference | Checked against |
|---|---|---|---|
| Rolling resistance | Crr by soil class, scaled by (D / 0.4 m)^-0.4 so larger wheels sink less | Wong, Theory of Ground Vehicles, ch. 1; Bekker 1969 (class-typical soil data, to be replaced by measured values for a site) | hand calculation pinned in `test_rover_force_on_slope_matches_hand_calculation_and_is_deterministic` |
| Force on a slope | F = m g (sin theta + Crr cos theta) + m a, torque per wheel F r / (4 eta) against each gearmotor's own output-shaft curve at the wheel speed, margin 1.5 | mechanics; motor datasheet curves | pinned to 1e-6 |
| Traction | Coulomb: 1.25 F <= mu m g cos theta on the four driven wheels | Wong, soil friction classes | tested: 60 kg on a 20 % slope in mud is reported infeasible, with the nearest miss |
| Pivot turn | skid steering turning moment against scrub resistance mu_t m g L / 4 | Wong ch. 7 | closed form |
| Stability | static tip angles atan(B / 2h) and atan(L / 2h) against slope with safety 1.5 | statics | closed form |
| Frame | side rails simply supported at the axles, UDL from the sprung mass, dynamic factor 2.5 | Gere and Goodno | same beam solver as the gantry, benchmarked above |
| Drive cycle | MuJoCo 1-DOF model along a 200 m loop (flat, climb, flat, descent), force clipped to the motor curves and soil traction, battery energy from positive work over drive efficiency | MuJoCo | free-mass benchmark above; the written controller's dry run matches the loop time within 5 % |

### Arm family (`phlasma/robot/arm.py`)
| Step | Method | Reference | Checked against |
|---|---|---|---|
| Statics | worst pose is the arm stretched out horizontal; joint torque = sum of weight x lever arm of everything beyond the joint | statics | hand calculation pinned in `test_arm_static_torque_matches_hand_calculation_and_ik_roundtrips` |
| Moves | rest-to-rest trapezoid (1/3 accelerate, 1/3 cruise, 1/3 brake): w_pk = 1.5 D / t, a = 4.5 D / t^2; inertia of the stretched arm about each joint added to the static torque | Craig, Introduction to Robotics, ch. 7 | trapezoid benchmark above |
| Actuator sizing | peak torque with margin 1.3 over static + dynamic; rated torque against the RMS torque of the cycle with margin 1.1; peak joint speed against the actuator maximum | actuator datasheets (class-typical data) | tested: 40 kg at 1.5 m is reported infeasible with the nearest miss |
| Kinematics | two-link planar inverse kinematics (elbow up) plus base yaw; the controller and the CAD use the same function | Craig ch. 3 | round trip pinned to 1e-9; the simulated tip agrees with the forward kinematics at the start pose within 0.1 mm |
| Deflection | each link a cantilever under end load, end moment and own weight, plus reducer stiffness T / k at each joint | Roark, cases 1 and 3 | same beam family as the gantry, benchmarked above |
| Backlash | tip error = backlash x distance to the tip per joint, root-sum-square over three independent joints | standard error budgeting | closed form |
| Link stress | bending at the link roots, dynamic factor 2.0, against yield / 3 | Gere and Goodno | closed form |
| Base | overturning moment carried by the two far-side table bolts | statics | closed form |
| Cycle | MuJoCo three-joint model, computed-torque control (inverse dynamics plus PD), torques clipped to the actuator peak, copper loss (T / kt)^2 R plus mechanical power over efficiency; the controller dry run matches the cycle time | MuJoCo | tip path error, settle error, torque-to-peak and RMS-to-rated per joint are judge rows |

What these benchmarks do and do not show: they show the solvers are right on cases with known answers. They are not measurements of hardware.
The seed parts data is class-typical and not checked at any vendor; a record counts it as such. Nothing has been built.

## Constraint core, drive checks and tolerance (`phlasma/cad/constraints.py`, `mates.py`, `friction.py`, `vendor.py`, `tolerance.py`, `design.py`)

| Check | Method | Reference | Validation | Test |
|---|---|---|---|---|
| Sketch solving, degrees of freedom, redundant constraints | Damped least squares (Levenberg-Marquardt) on the residuals with a central-difference Jacobian found by probing which variables each constraint touches; dof from the SVD rank; redundancy found by adding constraints in order | Levenberg 1944; Marquardt 1963 | textbook cases: 3-4-5 triangle, tangent circles, a stadium slot (area to 0.01 %), a four-bar against the law of cosines | `tests/test_constraints.py` |
| Arcs and splines | Arc end points held on the circle; natural cubic spline through fit points with chord-length parameter (scipy `make_interp_spline`), DXF written with true ARC, CIRCLE and SPLINE entities | de Boor, *A Practical Guide to Splines* | entity counts and closed-form areas | `tests/test_constraints.py` |
| Mobility of a mechanism | Rigid bodies with 6 variables each, one equation block per mate, numerical rank of the constraint Jacobian at the solved pose; compared with the joint count | Gruebler-Kutzbach criterion (Norton, *Design of Machinery*) | textbook cases (revolute chain, slider) and agreement with an independent kinematic model to 1e-6 mm | `tests/test_mates.py` |
| Geneva index angle | Mate model against pin-in-slot geometry written separately | Norton, *Design of Machinery*, Geneva mechanisms | agree to 1.6e-14 degrees | `tests/test_mates.py` |
| Holding torque or force | Virtual work, tau_j = -sum F_i . dP_i / dq_j, the derivative taken by moving that joint on the solved mate model (followers ride their coupling) | Craig, *Introduction to Robotics*, ch. 5 (static forces, tau = J^T F); Tsai, *Robot Analysis* | textbook cases: m g L cos(theta), m g on a slider, a 1:3 gear ratio | `tests/test_mates.py` |
| Reflected inertia | M(q) = sum m_i |dc_i/dq|^2 + w_i . I_i w_i from central differences of each body's centre of mass and orientation on the mate model; tensor from the mesh at its material density | Spong, Hutchinson, Vidyasagar, *Robot Modeling and Control*, ch. 7 (kinetic energy and the inertia matrix) | parallel-axis value of a box on a hinge; a lumped mass equals m r^2 | `tests/test_mates.py` |
| Drive effort over a move | tau = M qdd + 0.5 dM/dq qd^2 + tau_load + Coulomb sign(qd) + viscous qd along a trapezoid or triangle profile | same as above (equation of motion of one driven joint) | J alpha + m g L cos(theta); a friction-only cruise has no inertial term | `tests/test_mates.py` |
| Worm efficiency, self-locking | eta = (cos a - mu tan L)/(cos a + mu / tan L); self-locks when mu / cos a >= tan L | Shigley, *Mechanical Engineering Design*, worm gearing | vendor values: the NMRV 030 i = 40 row (lead angle 3 deg 52 min, axial module 1.09) gives a 29.9 mm centre distance against the frame's 30, and its 0.60 dynamic efficiency implies mu 0.042, a believable bronze-on-steel value | `tests/test_mates.py` |
| Power screw torque | T = F dm / 2 (l + pi mu' dm) / (pi dm - mu' l), mu' = mu / cos(thread half-angle) | Shigley, power screws | frictionless limit F l / (2 pi); self-lock condition | `tests/test_mates.py` |
| Bearing friction | M = mu F d / 2 | Koyo bearing knowledge page (mu 0.0010 to 0.0015, deep-groove ball); leaves out seal drag | none: a first-order estimate | `tests/test_mates.py` |
| Motor torque at speed | The vendor's own pull-out chart, interpolated, zero past its end, scaled linearly by run current over the chart's current | StepperOnline product pages (charts read from the factory chart); Motovario catalogue for the reducer | the scaling by current is an estimate, no vendor gives it | `tests/test_mates.py` |
| Tolerance stack-up | Sensitivities by central difference on the solved sketch or mate model, worst case sum |S| t, RSS, and Monte Carlo through the full non-linear model | Chase and Greenwood, "Design Issues in Mechanical Tolerance Analysis", *Manufacturing Review* 1(1), 1988 | textbook sums on a linear stack; four-bar sensitivities against an independent law-of-cosines closed form | `tests/test_tolerance.py` |
| Parameters across parts | Feature histories rebuilt from the shared parameters, joint origins as expressions of the parameters and of each built part's bounding box, then mate solve | none (design rule: references by name) | a base thickness change moves the lid's mate and measured point by the same amount; hinge rotation against a hand calculation | `tests/test_tolerance.py` |
| GD&T dimension chain | Signed chain gap = sum(sign x nominal); contributions per link: size +-t, position (zone + MMC bonus)/2, form zone/2, datum shift |LMC-MMC|/2; worst case, RSS (+-contribution read as 3 sigma), by-datum totals; hole virtual condition MMC - zone | ASME Y14.5 rules as listed in the module docstring (standard not reproduced); Chase and Greenwood 1988 | hole 10.0/10.2 with a 0.2 MMC zone: bonus 0.2, virtual condition 9.8 | `tests/test_verify.py` |
| Drive check against vendor chart | Required motor torque = reflected inertia x acceleration + load + Coulomb + viscous (through worm, screw or belt efficiency), against the vendor's pull-out chart at each sample's speed, scaled to run current; outside the chart is margin 0 | StepperOnline pull-out curves read from the product pages; Shigley's worm and power-screw efficiency | Stinger r14 five drives; closed forms in `tests/test_mates.py` | `tests/test_mates.py` |
| Spline curvature continuity (G2) | Cubic spline with not-a-knot ends (free end curvature); a join matches the tangent line and the curvature vector kappa N (1/R toward the centre) with the arc or the next spline, which is independent of travel direction | Farin, *Curves and Surfaces for CAGD*, G2 continuity | a spline joined to an arc has end curvature 1/R to 1e-4 and tangent perpendicular to the radius; natural spline end curvature is exactly 0 | `tests/test_constraints.py` |
| `phlasma verify` | One manifest runs clash, mates, statics, drives, tolerance, electrical and any other PHLASMA verb; every check becomes a row of one sealed evidence record, recorded results from other machines are rows marked not-run-here | internal (evidence record) | Stinger r14 17 rows, K mold 5, IKIYA 3 recorded; a failing recorded row fails the record | `tests/test_verify.py` |
| Mate inference from STEP | Cylindrical faces as pins and holes (face orientation), coaxial pairs with overlapping extent and radial gap in [-0.5, 0.6] mm: press or thread = fixed; clearance = hinge only when two parts ride on the pin and no fastener cue (seated head, locked on axis, identical-pin pattern) applies; opposed coplanar overlapping planes = fixed (bolted assumed); tree grown from the largest part, extra mates reported as loops, unreached parts reported | ISO 286 fit classes for the gap bands; Shigley ch. 7 | a pin with 0.1 mm clearance in a hole is revolute, a flat contact is fixed, a no-clearance pin is a press fit, a far part is reported unmated | `tests/test_verify.py` |
| Name and motion hints for STEP mates | Part and product names classed as fastener / actuator / pivot; a planar contact touching an actuator-named part (servo, motor) is flagged `candidate_revolute` about the contact normal; `infer.motion_hints` lets a person state revolute / prismatic / fixed with axis and limits | convention, not a standard | unit test: servo-horn contact becomes a candidate (not asserted), a screw never does, a stated prismatic hint is applied; SO-ARM102 candidates 5 -> 13 | `tests/test_verify.py` | a name is a hint, not evidence; candidates are not hinges until a person confirms or hints; no ground-truth recall measured |
| Travel limits from geometry | Sweep each continuous joint from home both ways in steps, first overlap volume above a tolerance with a pair not allowed to touch, then bisection to 0.1 degree | internal (exact mesh overlap, manifold3d) | flap against a stop block: 19.1 degrees closed form, found within 0.5 degree | `tests/test_verify.py` |
| Section stress (spine, arm) | Cut the part mesh by a plane, polygon with holes by even-odd, area, centroid, second moments by Green's theorem; sigma = F/A + M c / I, n = Sy / sigma | Shigley 10th ed. ch. 3-4 (combined axial and bending) | box section: area, Iu, Iv to 1e-6 of b h^3/12; clamp spine row against the hand calculation to 2 % | tests/test_verify.py test_section_props_and_checks_closed_form, test_design_derived_parameters_and_clamp_end_to_end | straight-beam theory, no stress concentration at the corner, load assumed on the screw axis |
| Free parameter search | Differential evolution (rand1bin, Sobol start, seeded), death penalty on any verify row below its requirement, then shrinking coordinate polish; reports what breaks just below the optimum | Storn and Price 1997, J. Global Optimization 11 | clamp: the optimum passes every row and the same design with the arm 6 mm narrower fails the spine row | test_design_derived_parameters_and_clamp_end_to_end | a global optimum is not proved; only rows evaluated without the clash sweep are in the loop, the final verify re-runs clash |
| Clamp screw choice | Smallest ISO coarse thread whose hand-torque force T/(K d) reaches the force wanted and whose class 8.8 proof load is at least 1.5 times that force | Shigley 10th ed. eq. 8-27 (K = 0.2), ISO 898-1, Table 8-1 areas | 4 N m, 1500 N gives M6; 2 N m cannot make 9 kN | same test | K varies 0.15 to 0.3 with finish and lubrication |
| Declared function and fit rows | A ray from a part's extreme along an axis onto another part at a stated pose (the clamp's opening), and the measured radial gap of a shaft in a bore | exact mesh ray casting (trimesh), Mech.check_fits | clamp opening reads 80.00 mm; a declared 60 mm fails | tests/test_verify.py test_declared_function_and_fit_rows_fail_on_substance... | the thread fit is modelled at nominal diameter |
| Clash inside a search loop | Mech's bounding-box broad phase, then exact overlap volume (manifold3d) of moving pairs at n poses per joint; allowed pairs up to their declared volume | Ericson, Real-Time Collision Detection (broad phase) | a screw 0.5 mm too fat makes every (a, t) infeasible and the report names the pair | same test | n poses, not the full sweep; the final verify re-runs the sweep |
| Honing-guide roller fit | Trust-region least squares of the roller centre on m . O = m . E + R over a published projection table; closed-form angle A sin t + B cos t = R | scipy least_squares (Branch, Coleman, Li 1999); table: Lie-Nielsen guide page | reproduces the published fit (ln_fit.json) to 0.00 degrees for R 6.35 and 9.525 | tests/test_verify.py test_honing_guide_reproduces_the_published_projection_fit | equivalent geometry, not the vendor's jaw; max error 0.59 degree |
| ISO 286 limits and fits, thread geometry | Tabulated IT grades 5 to 11 and fundamental deviations (H G F, h g f e k m n p) up to 120 mm; ISO 68-1 basic profile, tap drill D1, tensile area | ISO 286-1:2010, ISO 68-1, ISO 965-1, ISO 898-1 | worked examples 25 H7/g6, 50 H7/p6, 10 H7/k6, 25 H7/f7, 40 H7/h6, 6 H7/g6; M6 area 20.1, D1 4.917, 6g major 5.974 | tests/test_fits.py | other letters and sizes above 120 mm are refused; thread tolerance grades are not tabulated |
| Bearing basic rating life (verify stage `bearing`) | L10 = a1 (C/P)^p, p 3 ball / 10/3 roller, a1 reliability factor; no modified (a_ISO) life | ISO 281:2007 | closed-form examples in the test | tests/test_fits.py | contamination, lubrication film and misalignment are not modelled |
| Bolted joint (verify stage `bolted`) | Preload from T/(K d), member stiffness from a pressure frustum, load factor, proof, separation and slip margins | Shigley ch. 8, VDI 2230 (simplified) | hand calculation in the test | tests/test_fits.py | no embedding loss, no thread-stripping beyond the formulas stage |
| Screw/nut and rolling friction ranges | Published ranges by material pair and lubrication (`friction_data.py`); stage and Stinger use the range ends | Shigley/Rothbart table (read through amesweb; books not opened), HIWIN catalogue 0.004 | Stinger Z carriage falls from 1.66x to 1.59x with oiled steel on bronze; dry steel falls to 1.24x | tests/test_regression.py | wiper and seal drag and belt (stroke) friction still assumed |
| Maintenance a margin depends on | check_drive re-runs a screw drive at the dry-nut friction (`mu_dry`) and, if the margin falls below the requirement, verify writes maintenance.json and a section in explain.md; belt drive efficiency 0.96 (published 96 to 98 %) | Autodesk Inventor help, Synchronous Belt Calculation Basics; Shigley/Rothbart | Stinger zcar flagged (1.59x lubricated, 1.24x dry); Y stroke belt 1.66x -> 1.59x | tests/test_regression.py | lubrication interval is not set unless the manifest gives one; stone friction (0.2 to 0.5) has no published source and stays assumed |
| Flat-face guide (`cad flat_guide`) | Sector wedge, stone-plane cut, blade slot, side jaw, plunger/relief/screw bores from blade width and thickness; comparison with a hand-built STL by volume and by principal moments of inertia over volume^(5/3) (independent of pose) | Stinger r14 `cartridge` geometry | all six r14 wedges: volume +1.0 to +1.8 %, normalised principal moments within 2 % (1 in: 1.93 %) | tests/test_verify.py (builds, scales); the STL comparison needs the r14 files, which are not in the repo | no loads or friction; the remaining ~1.5 % is features not modelled; the r14 STLs are the Stinger thread's, the generator was written from their source, so agreement shows it reproduces them, not that they are right |
| Verify stage cache | The clash, mates/statics and drives stages are skipped when a hash of their own config, the job inputs, every phlasma/cad source file and the manifest folder's files is unchanged; a hit replays the stored rows, work files and summary and says so in each row | content addressing (SHA-256) | Stinger r14 verify 68 s -> 6 s with identical requirement texts and statuses; changed stage config misses; `no_cache: true` disables | tests/test_verify.py | a false miss is possible (non-json files are keyed by size and mtime), a false hit is not; stages that write binary files are not cached; tolerance, electrical, fatigue and the rest are cheap and always run |
| What-if (`cad what_if`) | Applies stated manifest patches (set / mul / append), re-runs verify on both versions (unchanged stages replay from the cache), regenerates named parts with overrides, and lists every row whose status or value moved, newly failing rows, and the assumptions it could not know | none (bookkeeping over verify) | Stinger with a 1.5 in chisel: pitch 2.13x -> 1.43x and Y stroke 1.59x -> 1.22x fail at 45 N hone force; the flat guide keeps a 2.2 mm wall beside the jaw (45 mm blade: none) | tests/test_verify.py | the scaling rules (force with width, thickness extrapolated) are the job's assumptions, not measurements; CAD of drum, cradle and stages is not regenerated |
| Two-axis stage sizing | Candidate (motor, lead screw) per axis run through the drive check: inertia from CAD mass plus payload, process force, rolling friction, power-screw torque at two nut friction values, vendor pull-out torque at the move's rpm; smallest motor first, best margin among passing screws | Shigley 10th ed. ch. 8 (power screw torque); vendor chart (vendor.py) | hand calculation of the chosen axis agrees within 15 %; 2 mm lead at 60 mm/s rejected (1800 rpm past the 1200 rpm chart) | tests/test_verify.py test_stage_generator_sizes_drives_from_the_charts | friction values assumed; torque scales linearly with current; no frame stiffness |
| Flagship regression | Re-runs Stinger r14 verify, clamp, honing guide and stage and compares margins and dimensions with recorded baselines (3 % tolerance) | n/a | baselines recorded 12 Dec from this code | tests/test_regression.py, .github/workflows/regression.yml | the K mold is NOT RUN on CI (its STL set is built elsewhere) |
| Fatigue | Marin-modified endurance limit Se = ka kb ... 0.5 Sut; Goodman, Gerber and Soderberg safety factors; Basquin line (1e3, 0.9 Sut) to (1e6, Se); Palmgren-Miner damage; Kf = 1 + q(Kt-1) | Shigley's Mechanical Engineering Design, ch. 6 (Table 6-2 surface factors, eq. 6-20 size factor) | Goodman n = 1/(0.5+0.25) = 1.333 at (100, 100, Se 200, Sut 400); Basquin line passes through both anchor points; Miner 0.6 | `tests/test_verify.py` |
| Thermal | Free expansion alpha L dT, restrained stress E alpha dT, fit clearance change (alpha_hole - alpha_pin) r dT, steady rise P/(hA), lumped time constant with Biot < 0.1 | Incropera, *Fundamentals of Heat and Mass Transfer*, ch. 5 and 9; Shigley ch. 3 | steel bar 50 K restrained is 120 MPa; aluminium metre bar 10 K grows 0.236 mm | `tests/test_verify.py` |
| Verify explain | Plain-English account of an evidence record: question, answer, number against limit, how checked, run here or recorded, assumptions, weakest margins, what is unproven | internal | smallest margin listed first; failed and recorded rows labelled | `tests/test_verify.py` |
| Verify-driven search | Exhaustive over a stated space of option groups (at most N changes), evaluated cheapest first on the study's own costs; every candidate re-runs the watched drives and all thermal and fatigue rows, so a side effect that breaks another row rejects it; options resting on an assumption are flagged and a cheapest assumption-free change is reported too | internal (exhaustive search; no heuristic to validate) | Stinger pitch study: patches applied and ordered correctly; cheapest passing 2.0 A (assumed chart scaling), cheapest assumption-free 2.5 kg counterweight (Z falls to 1.51) | `tests/test_verify.py` |
| Drawing with GD&T | Datum feature symbols on the bounding faces, feature control frames (position with material modifier, flatness, parallelism) with leaders from the stated spec; frames carry the same zone, modifier and datum vocabulary as `gdt.py` chains | ASME Y14.5 symbol conventions (standard not reproduced) | frames, datums and size tolerances appear in the SVG and sidecar for a plate with five holes | `tests/test_verify.py` |
| Material and motor data | Typical strengths, expansion and winding resistance with the source of each number and whether it was read here or is textbook | Shigley Table A-20, Aluminum Association typical values (aerospacemetals.com sheet), SAE 304 data, StepperOnline pages | Stinger fatigue and thermal rows cite them | `phlasma/cad/materials.py` |

Not validated against anything published: the Stinger drive loads (proxy masses, an assumed radius of gyration), seal drag, torque scaling with current,
the screw's thread dimensions (from the formula, not the drawing), and every result about the real machine, which is not built.

## What is not validated yet

These are open in every vehicle evidence record, in the same words:

- cruise drag against a wind-tunnel or flight measurement
- structure against a load test (finite-element runs of idealised sections exist; joints, skins, fittings and the WAYFARER body shell are not modelled)
- static thrust of the exact fan in the design (the model is bounded by published fans, not by this fan)
- skin and structure mass against a weighed build
- bought parts confirmed at their vendors

## Structural finite-element analysis (`phlasma/cad/fea.py`)

**Problem.** Linear-elastic 3D stress in the load-carrying members of a generated vehicle (fan fork prongs, wing spar, landing gear,
robot leg links), at ultimate load, compared with published material allowables. The result goes into the sealed evidence record as a
check with numbers: peak stress, allowable, margin, tip deflection, the beam-theory value for the same member, and a mesh-convergence figure.

**Method.**
- Weak form of small-strain isotropic elasticity, `∫ λ tr(ε(u)) tr(ε(v)) + 2μ ε(u):ε(v) dV = ∫ t·v dS` (Hughes, *The Finite Element Method*, ch. 1; Zienkiewicz and Taylor, vol. 1).
- 20-node serendipity hexahedra (Irons 1966; scikit-fem `ElementHexS2`), 3x3x3 Gauss quadrature. Quadratic serendipity bricks are used because 8-node bricks lock in bending of thin walls.
- Stiffness assembled directly from the strain-displacement gradients with vectorised element matrices (about 10x faster than scikit-fem's generic vector form), sparse LU (SuperLU through scipy) on the free dofs. Rigid clamp at the root; traction on the free end face; consistent nodal loads from facet quadrature.
- Meshes are built structurally, not meshed from the B-rep: a hollow elliptical tube lofted between two sections (radial x circumferential x axial hexahedra), and a tapered carbon I-spar (caps and web, tensor grid with elements removed). The members are idealised sections taken from the same constants the CAD uses.
- Wing load: Schrenk's approximation, the mean of the chord distribution and an ellipse, normalised to the half-wing lift at the limit load factor (Schrenk 1940, NACA TM 948); fan and fork weight is a patch load of opposite sign at the fork station.
- Stress measure: element-averaged von Mises for the ductile printed aluminium, longitudinal stress for the unidirectional carbon caps. Limit load times 1.5 ultimate factor throughout.
- Every run is repeated on a finer mesh and fails the check if the peak moves by 10 % or more (25 % for the web peak, a local figure at the clamp and load patch).

**Materials** (design values, data-sheet figures with the usual knock-downs): AlSi10Mg stress-relieved E 70 GPa, nu 0.33, allowable 230 MPa (EOS data sheet); unidirectional carbon/epoxy caps E 120 GPa, 600 MPa design allowable (about half of coupon strength); quasi-isotropic carbon web E 45 GPa, 250 MPa (an assumption of this module, flagged as such).

**Validation** (`tests/test_fea.py`, closed-form answers):
- uniaxial tension: stress P/A and extension PL/EA within 2 % (patch test);
- end-loaded 10 x 20 x 200 mm cantilever: tip deflection within 1 % of the Timoshenko beam value (bending plus shear, Cowper's 1966 shear coefficient; the run gives 0.5722 mm against 0.5759 mm, Euler-Bernoulli alone 0.5714 mm), and the bending stress at every mid-span element within 4 % of F(L-z)y/I;
- thin circular tube built by the hollow-section mesher: tip deflection within 5 % of F L^3/3EI;
- hollow elliptical fork prong against `structures.cantilever_tube`: deflection within 10 %, stress 0.8 to 1.1 of the hand value (the solid model comes out lower because the hand formula ignores the load spreading into the wall);
- wing spar against the root-moment formula, and a regression pin on a fixed spar case.

**Known limits.** Linear and static only: no buckling, no fatigue, no composite failure criteria beyond a stress allowable, no skins carried in the wing (conservative), no joints, bolts, fillets, fittings or housings, rigid clamps (slightly conservative at the root). Nothing has been load tested; the record lists that as unverified.

**References.** Hughes, *The Finite Element Method* (Dover 2000). Zienkiewicz and Taylor, *The Finite Element Method*, 6th ed. Irons, "Engineering applications of numerical integration in stiffness methods", AIAA J. 4 (1966). Cowper, "The shear coefficient in Timoshenko's beam theory", J. Appl. Mech. 33 (1966). Timoshenko and Goodier, *Theory of Elasticity*. Schrenk, "A simple approximation method for obtaining the spanwise lift distribution", NACA TM 948 (1940). Gustafsson and McBain, scikit-fem, J. Open Source Software 5 (2020).

## Aerodynamic cross-check (`phlasma/cad/aero.py`)

**What it computes.** For a fixed-wing layout (TERN): lift-curve slope, neutral point, static margin, trim (angle of attack and V-tail incidence for CL = W/qS and Cm = 0 about the centre of mass) at 24 m/s, induced drag, CL max and stall speed. The judge check `aero_cross_check` writes these into the sealed evidence record next to the hand-rule numbers.

**Methods (all open source, MIT).**
- Vortex-lattice method (AeroSandbox `VortexLatticeMethod`, after Katz and Plotkin, *Low-Speed Aerodynamics*, 2nd ed., ch. 12; horseshoe vortices, flat-wake). Gives the wing-plus-tail neutral point including the wing's downwash on the tail, and the trim.
- AeroBuildup (AeroSandbox) with NeuralFoil section polars (Sharpe, NeuralFoil, MIT): the fuselage's slender-body effect on the neutral point (with-hull minus without-hull, added to the lattice result), and CL max from the viscous sweep.
- The lattice has no hinged surfaces, so trim turns the whole V-tail. The equivalent ruddervator deflection is that incidence over a flap effectiveness from thin-airfoil theory (flap 34 % of chord) times 0.8 (DATCOM-style viscous reduction).

**Validation (`python3 -m phlasma.cad.aero`, stored in `aero_validation.json`, pinned by `tests/test_aero.py`).**

| Case | Published reference | Result |
|---|---|---|
| Elliptic wing AR 8, lift-curve slope | Prandtl lifting line, 2πAR/(AR+2) | solver 5.0 % low |
| Elliptic wing AR 8, induced drag | Prandtl, CL²/(πAR) | +0.4 % |
| Rectangular wing AR 6, lift-curve slope | Helmbold (Raymer, *Aircraft Design*) | solver 7.0 % low |
| Swept tapered wing AR 6, 30 deg | Raymer eq. 12.6 (DATCOM) | 0.8 % low |
| NACA 2412 section CL max, Re 3e6 | Abbott and von Doenhoff 1959 | 1.8 % low |

Limits: 8 % on slopes, 5 % on induced drag, 10 % on CL max. I set the 8 % slope limit after seeing the 5 to 7 % gap; the direction is the known one (lifting-surface solutions sit below lifting-line and Helmbold values at moderate aspect ratio), so the solver errs conservative on lift but not necessarily on margin.

**Not validated.** No wind-tunnel dataset of a whole wing-plus-tail configuration is in the repo yet; the cases above are analytic theory and section data. The geometry leaves out the fan ducts, forks, gear and antennas, so the build-up L/D is a ceiling and the lattice NP does not include duct normal-force or inflow effects (the tilt ducts at cruise are the largest unmodelled item). Nothing has flown. Treat the output as a second opinion on the hand rules, never as a measurement.
