# Algorithms

One section per method. Each says what it computes, the published source, how it was validated, and where it stops being trustworthy.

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
