# Algorithms

What PHLASMA computes, how, and what it was checked against. Each section names the method, the references, the assumptions it makes,
and the tests that pin it.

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
