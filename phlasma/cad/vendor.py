"""Vendor datasheet values the drive checks use, each with its source. Read 12 Dec 2026; re-read before relying on one.

PULLOUT: pull-out torque against speed, as the vendor's own chart reads (N cm at rpm), with the driver, supply and current the chart was measured at.
Torque at another current is scaled linearly with current (an estimate, stated wherever it is used; the vendor gives one curve).
The StepperOnline charts state their current as the PEAK of the driver (2.2 A peak is 1.56 A RMS). rated_a holds that peak and the run current it is compared with is RMS, so the scaling
here gives up to 1.41 times LESS torque than a literal reading of the chart. It is left that way on purpose: an older chart of the 17HS24-2104S gives the same torque at "2.1 A per phase".
NMRV030_40: Motovario NMRV 030 worm reducer, ratio 40 (Motovario technical catalogue VSF Series, IEC standard, section 2.5 "Mesh data"). The StepperOnline
NMRVS30 is sold to the same NMRV frame size and ratio; its own listing gives no lead angle, so this is a stand-in.
"""
import math

SRC_STEPPERONLINE = "https://www.omc-stepperonline.com/"

PULLOUT = {
    "17HS19-2004S1": {"rated_a": 2.2, "phase_a": 2.0, "driver": "DM542T", "volts": 24, "ppr": 1600, "holding_ncm": 59.0, "rotor_inertia_gcm2": 82.0, "output_is_gearbox": False,
                      "points_rpm_ncm": [[100, 41.2], [200, 40.6], [300, 40.6], [400, 42.2], [500, 40.2], [600, 36.2], [700, 32.4], [800, 28.6], [900, 25.4], [1000, 23.2], [1100, 20.0], [1200, 17.2]],
                      "source": SRC_STEPPERONLINE + "nema-17-bipolar-59ncm-84oz-in-2a-42x48mm-4-wires-w-1m-cable-connector-17hs19-2004s1 (speed-torque curve, 'values read from the factory chart'); datasheet files.omc-stepperonline.com/17HS19-2004S1_Full_Datasheet.pdf"},
    "17HS24-2104S": {"rated_a": 2.2, "phase_a": 2.1, "driver": "DM542T", "volts": 24, "ppr": 1600, "holding_ncm": 76.0, "rotor_inertia_gcm2": 148.0, "output_is_gearbox": False,
                     "points_rpm_ncm": [[100, 51.18], [200, 49.5], [300, 51.65], [400, 45.37], [500, 38.61], [600, 30.34], [700, 28.05], [800, 23.5], [900, 18.95], [1000, 14.49]],
                     "source": SRC_STEPPERONLINE + "nema-17-bipolar-1-8deg-65ncm-92oz-in-2-1a-3-36v-42x42x60mm-4-wires-17hs24-2104s (speed-torque curve at 24 V, 'values read from the factory chart'; the chart PDF says PEAK 2.2 A); inertia and 0.76 N m holding: files.omc-stepperonline.com/17HS24-2104S_Full_Datasheet.pdf, 30 Sep 2026; the 30 Oct 2020 sheet (download/17HS24-2104S.pdf) says 0.65. Margins use the speed-torque points, never the holding torque; the jam force uses the higher sheet. Read 1 Jan 2027"},
    # the same motor on the maker's older chart (2.1 A per phase, half step): lower above 250 rpm, used as a cross-check
    "17HS24-2104S/half-step chart": {"rated_a": 2.1, "phase_a": 2.1, "driver": "constant current, half step", "volts": 24, "ppr": 400, "holding_ncm": 76.0, "rotor_inertia_gcm2": 148.0, "output_is_gearbox": False,
                                     "points_rpm_ncm": [[75, 49.0], [150, 51.0], [225, 50.0], [300, 47.1], [375, 43.1], [450, 37.3], [525, 34.3]],
                                     "source": SRC_STEPPERONLINE + "download/17HS24-2104S_Torque_Curve.pdf (5000, 5200, 5100, 4800, 4400, 3800, 3500 gf cm, read off the chart by eye, +-50). Read 1 Jan 2027"},
    "23HS30-2804S": {"rated_a": 2.8, "phase_a": 2.8, "driver": "DM556T", "volts": 24, "ppr": 1600, "holding_ncm": 190.0, "rotor_inertia_gcm2": 300.0, "output_is_gearbox": False,
                     "points_rpm_ncm": [[50, 175.5], [100, 166.0], [150, 153.5], [200, 133.9], [250, 114.8], [300, 104.2], [350, 84.9], [400, 41.6], [450, 34.4], [500, 48.8], [550, 56.8], [600, 56.7]],
                     "source": SRC_STEPPERONLINE + "nema-23-bipolar-1-8deg-1-9nm-269oz-in-2-8a-3-2v-57x57x76mm-4-wires-23hs30-2804s (speed-torque curve, 'values read from the factory chart'); rotor inertia from files.omc-stepperonline.com/23HS30-2804S_Full_Datasheet.pdf, read 1 Jan 2027 (that sheet now says 2.00 N m holding; the chart is unchanged)"},
    "17HS15-1684S-PG5": {"rated_a": 1.68, "driver": "DM542T", "volts": 24, "ppr": 2000, "ratio": 5.18, "efficiency": 0.90, "max_ncm": 300.0, "output_is_gearbox": True,
                         "points_rpm_ncm": [[6, 149.184], [18, 145.04], [42, 157.472], [60, 153.328], [78, 149.184], [102, 132.608], [120, 120.176], [138, 103.6], [162, 91.168], [198, 70.448], [222, 53.872], [240, 41.44]],
                         "source": SRC_STEPPERONLINE + "nema-17-stepper-motor-bipolar-l-38mm-w-gear-ratio-5-1-planetary-gearbox-17hs15-1684s-pg5 (speed-torque curve at the gearbox OUTPUT; 90 % efficiency and 300 N cm permissible torque from the same page)"},
}

NMRV030_40 = {"ratio": 40, "starts": 1, "lead_angle_deg": 3 + 52 / 60.0, "axial_module_mm": 1.09, "dynamic_efficiency_1400rpm": 0.60, "static_efficiency": 0.35,
              "centre_distance_mm": 30.0,
              "source": "Motovario TECHNICAL CATALOGUE VSF Series / Standard / IEC, 2.5 Mesh data, NMRV 030 row, i = 40 (https://my.motovario.com/uploads/pdf_static/TECHNICAL%20CATALOGUE_VSF_IEC_STD_EN_rev0_2017.pdf)"}


def worm_pitch_diameter_mm(w=NMRV030_40):
    """d1 = Mx z1 / tan(lead angle); with z2 = 40 and Mx 1.09 this gives a centre distance (d1 + z2 Mx)/2 of about 30 mm, matching the frame size"""
    return w["axial_module_mm"] * w["starts"] / math.tan(math.radians(w["lead_angle_deg"]))


def trapezoidal_pitch_diameter_mm(nominal_mm, pitch_mm):
    """ISO 2904 trapezoidal thread: d2 = d - 0.5 P (a formula from the standard, not fetched from it; check against the screw's drawing)"""
    return float(nominal_mm) - 0.5 * float(pitch_mm)


def stall_nm(motor, current_a):
    """the most torque the motor can put out at standstill, for the force of a jam: holding torque (rated per phase, both phases on) x RMS run current / phase_a, or the
    chart's highest point when that is more or no holding torque is listed"""
    m = PULLOUT[motor]
    top = max(t for _, t in m["points_rpm_ncm"]) * current_a / m["rated_a"]
    return max(top, m.get("holding_ncm", 0.0) * current_a / m.get("phase_a", m["rated_a"])) / 100.0


def pullout_nm(motor, rpm, current_a):
    """available motor torque (N m) at a speed and a run current: the vendor curve at that rpm (held flat below its first point, zero past its last),
    scaled by current_a / the current the chart was measured at"""
    m = PULLOUT[motor]
    pts = m["points_rpm_ncm"]
    r = abs(float(rpm))
    if r <= pts[0][0]:
        t = pts[0][1]
    elif r > pts[-1][0]:
        t = 0.0
    else:
        t = pts[-1][1]
        for (r0, t0), (r1, t1) in zip(pts, pts[1:]):
            if r0 <= r <= r1:
                t = t0 + (t1 - t0) * (r - r0) / (r1 - r0)
                break
    return t * min(1.0, float(current_a) / m["rated_a"]) / 100.0


# HIWIN MG series miniature linear guideway blocks, read from HIWIN catalogue G99TE24-2410 (MG Series, "Miniature Type") dimension table on 13 Dec 2026.
# C = basic dynamic load rating (kN), C0 = basic static load rating (kN), static rated moments MR, MP, MY (N m), block mass (kg).
# A distributor page lists a different dynamic rating for MGN12H (4.27 kN), so the maker's table is used, not the distributor's.
# The catalogue excerpt read here gives no static safety factor and no rating distance basis, so neither is used here.
RAIL_BLOCKS = {
    "MGN9C": {"C_kN": 1.86, "C0_kN": 2.55, "MR_nm": 11.76, "MP_nm": 7.35, "MY_nm": 7.35, "block_kg": 0.016},
    "MGN9H": {"C_kN": 2.55, "C0_kN": 4.02, "MR_nm": 19.60, "MP_nm": 18.62, "MY_nm": 18.62, "block_kg": 0.026},
    "MGN12C": {"C_kN": 2.84, "C0_kN": 3.92, "MR_nm": 25.48, "MP_nm": 13.72, "MY_nm": 13.72, "block_kg": 0.034},
    "MGN12H": {"C_kN": 3.72, "C0_kN": 5.88, "MR_nm": 38.22, "MP_nm": 36.26, "MY_nm": 36.26, "block_kg": 0.054},
    "MGN15C": {"C_kN": 4.61, "C0_kN": 5.59, "MR_nm": 45.08, "MP_nm": 21.56, "MY_nm": 21.56, "block_kg": 0.059},
    "MGN15H": {"C_kN": 6.37, "C0_kN": 9.11, "MR_nm": 73.50, "MP_nm": 57.82, "MY_nm": 57.82, "block_kg": 0.092},
}
