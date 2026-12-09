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
| Mission energy | Hover allowance plus cruise leg against 80 % of pack energy at 200 Wh/kg | stated defaults | arithmetic | `tests/test_propulsion.py` |

## Flight mechanics

| Check | Method | Reference | Validation | Test |
|---|---|---|---|---|
| Stall speed | V_s = sqrt(2 W / (rho S C_Lmax)) with C_Lmax = 1.25 (assumed, clean wing) | Anderson, *Introduction to Flight* | none yet | none yet |
| Static margin in cruise | Neutral point from wing, V tail (plan-view area and span) and fuselage. Lift-curve slopes from the Helmbold equation; tail downwash 2 a_w / (pi AR), capped at 0.6; tail dynamic-pressure ratio 0.9; fuselage destabilising term from Raymer's empirical factor | Helmbold 1942 as given in Raymer ch. 12; Raymer ch. 16 | none yet; a vortex-lattice cross-check is planned | none yet |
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
