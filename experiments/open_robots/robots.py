"""Five open-source robots with published specs, as inputs to the physics judge (phlasma cad judge).
Every number carries its source and a grade: SRC = read from the project's own docs/CAD/URDF, EST = our estimate (the
judge is told, via extra_uncertainty). Nothing here is a PHLASMA hard rule; the judge decides.
Worst posture = arm stretched out horizontally; the joint judged is the one that carries the arm and the payload."""
G = 9.81

ROBOTS = {
 "parol6": dict(
    name="PAROL6", maker="Source Robotics", license="Hardware CERN-OHL-S-2.0; manual CC BY-SA 4.0 (facts only, no files copied)",
    src="https://docs.source-robotics.com/PAROL-docs/latest/ ; https://github.com/PCrnjak/PAROL6-Desktop-robot-arm",
    rated_payload_kg=0.5, rated_note="0.5 kg at full reach, tool included (1 kg near the base)",
    joints={
      "J2": dict(motor_nm=0.65, ratio=20.0, eff=0.90, rated_a=2.0, run_a=1.7, d_payload=0.381, self_nm=5.498, self_sd=0.10,
                 src="motor NEMA17 65 N.cm, EG planetary 20:1, moving current 1700 mA (docs, drives-and-ratios, operating-temperatures); gearbox eff 0.90 EST; rated_a 2.0 A EST; self torque 5.498 N.m and payload distance 0.381 m = worst posture of the published URDF (parol6_urdf.zip, link masses from CAD, read as data by urdf_moment.py)"),
      "J3": dict(motor_nm=0.45, ratio=18.095, eff=0.90, rated_a=1.9, run_a=1.615, d_payload=0.232, self_nm=1.888, self_sd=0.10,
                 src="motor NEMA17 45 N.cm, 20:1 planetary then 38:42 belt = 18.095:1, moving 1615 mA (docs); eff EST; self torque and payload distance from the published URDF, worst posture"),
    },
    weak="payload over the limit loses steps silently (docs: errors-and-recovery, drives-and-ratios 'why open loop works here')"),
 "ar4": dict(
    name="Annin AR4", maker="Annin Robotics", license="not verified here: only published specs are used, no files copied",
    src="https://wiki.opensourceecology.org/wiki/AR4_Robot_Arm ; https://www.omc-stepperonline.com (J2 motor listing) ; ycheng517/ar4_ros_driver annin_ar4_description (Apache-2.0 URDF)",
    rated_payload_kg=1.9, rated_note="1.9 kg (4.15 lb), reach 629 mm, robot 12.25 kg",
    joints={
      "J2": dict(motor_nm=1.02, ratio=50.0, eff=0.94, rated_a=1.0, run_a=1.0, cap_nm=25.0, d_payload=0.525, self_nm=3.135, self_sd=0.30,
                 src="23HS22-2804D-YGS50-AR4: 102 N.cm, 50:1, 94 % eff, gearbox max permissible torque 25 N.m (vendor listing, so the output is capped at 25); self torque and payload distance from the ar4_ros_driver URDF (MIT), worst posture; those link masses (2.9 kg of a 12.25 kg robot) may leave out motors and hardware, so its uncertainty stays wide"),
    },
    weak="J2 planetary gearbox permissible torque 25 N.m caps the joint; vendor warns the gearbox coupling is not locked tight"),
 "so101": dict(
    name="SO-ARM101", maker="TheRobotStudio / Hugging Face LeRobot", license="Apache-2.0",
    src="https://github.com/TheRobotStudio/SO-ARM100 (README, Simulation/SO101/so101_new_calib.urdf)",
    rated_payload_kg=None, rated_note="no payload rating published; README: the 7.4 V servo 'was sufficient', 12 V (30 kg.cm) for more power",
    joints={
      "shoulder_lift_7V4": dict(motor_nm=16.5 * 0.0980665, ratio=1.0, eff=1.0, rated_a=1.0, run_a=1.0, derate=0.8, d_payload=0.410, self_nm=0.863, self_sd=0.10,
                 src="STS3215 7.4 V stall 16.5 kg.cm (README); usable 0.8 of stall because the servo's overload protection trips at 80 % of stall for 2 s (DFRobot listing); self torque and payload distance from the Apache-2.0 URDF, worst posture"),
      "shoulder_lift_12V": dict(motor_nm=30 * 0.0980665, ratio=1.0, eff=1.0, rated_a=1.0, run_a=1.0, derate=0.8, d_payload=0.410, self_nm=0.863, self_sd=0.10,
                 src="STS3215 12 V stall 30 kg.cm (README), same geometry"),
    },
    weak="servo overload protection; 7.4 V version is the weaker option (README)"),
 "omx": dict(
    name="OpenMANIPULATOR-X", maker="ROBOTIS", license="Apache-2.0 (software); hardware facts from the e-Manual",
    src="https://emanual.robotis.com/docs/en/platform/openmanipulator_x/specification/ ; https://emanual.robotis.com/docs/en/dxl/x/xm430-w350/",
    rated_payload_kg=0.5, rated_note="500 g, reach 380 mm, arm 0.70 kg",
    joints={
      "joint2": dict(motor_nm=4.1, ratio=1.0, eff=1.0, rated_a=1.0, run_a=1.0, d_payload=0.37, self_kg=0.5, self_d=0.15, self_sd=0.30,
                 src="XM430-W350 stall 4.1 N.m at 12 V (e-Manual); reach 380 mm less ~10 mm; mass beyond joint 2 0.5 kg @0.15 m EST (arm 0.70 kg)"),
    },
    weak="none documented beyond the 500 g rating"),
 "openarm": dict(
    name="OpenArm 2.0", maker="Enactic", license="Hardware CERN-OHL-S-2.0, software Apache-2.0 (facts only)",
    src="https://docs.openarm.dev/hardware/openarm-2.0/general ; .../motor",
    rated_payload_kg=4.1, rated_note="4.1 kg nominal = held 1 minute in the worst posture, END EFFECTOR INCLUDED",
    joints={
      "shoulder_J2": dict(motor_nm=20.0, ratio=1.0, eff=1.0, rated_a=1.0, run_a=1.0, peak_nm=40.0, hold_s=60.0, d_payload=0.606, self_kg=4.0, self_d=0.22, self_sd=0.30,
                 src="DM-J8009P-2EC rated 20 N.m, peak 40 N.m (docs/motor); reach 606 mm (CAD-cited figure, cnx-software summary of the OpenArm 2.0 docs); arm ~5.5 kg: 4.0 kg beyond the shoulder motors @0.22 m is EST (no inertial table reachable from here)"),
    },
    weak="a held payload is limited by motor heating, not by a torque curve: 'nominal' is a 1-minute hold"),
}


def need_nm(j, payload_kg):
    self_nm = j["self_nm"] if "self_nm" in j else G * j["self_kg"] * j["self_d"]
    return G * payload_kg * j["d_payload"] + self_nm


def holding_nm(j):
    h = j["motor_nm"] * j["ratio"] * j["eff"] * j.get("derate", 1.0)
    return min(h, j["cap_nm"]) if "cap_nm" in j else h


def extra_uncertainty(j, payload_kg, geom_sd=0.03):
    """Relative sd of the need that this study did not measure: the self-weight part (CAD masses 0.10, our own estimates 0.30) and a
    3 % allowance on the payload arm. Computed per joint, not hand-picked per robot."""
    pay = G * payload_kg * j["d_payload"]; self_nm = j["self_nm"] if "self_nm" in j else G * j["self_kg"] * j["self_d"]
    tot = pay + self_nm
    return float(((self_nm * j["self_sd"]) ** 2 + (pay * geom_sd) ** 2) ** 0.5 / tot)
