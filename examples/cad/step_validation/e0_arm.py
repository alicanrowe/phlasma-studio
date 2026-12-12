"""Held-out joint-kind test on a public assembled robot arm with documented ground truth: 3rdemOkumus/E0-ARM_V1.0 (assembled STEP; README table of joints from the native assembly).
The STEP file is not copied into this repository (the repository states no license): this script downloads it to a directory you give, runs the frozen inference, and compares.
Run:  PYTHONPATH=<repo> python3 e0_arm.py /tmp/e0   (needs network access to raw.githubusercontent.com)"""
import os
import sys
import urllib.request

from phlasma.cad import step_mates as SM

URL = "https://raw.githubusercontent.com/3rdemOkumus/E0-ARM_V1.0/main/exports/step/assemblies/E0-ARM_V1.0_Montaj.step"
# README of that repository: J1 base rotation (revolute, -170..170), J2 shoulder, J3 elbow, J4 wrist (revolute, no numeric limit recorded), G1 and G2 jaws (sliders 0..30 mm); all else rigid.
TRUTH_REVOLUTE_PINS = {"P13A_Shoulder_Pin": "shoulder (J2)", "P13B_Elbow_Pin": "elbow (J3)", "P13C_Wrist_Pin": "wrist (J4)"}


def main(d):
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, "E0.step")
    if not os.path.exists(f):
        urllib.request.urlretrieve(URL, f)
    m, inf = SM.mech_from_step(f)
    rev = [x for x in inf["mates"] if x["kind"] == "revolute"]
    found = {x["pin_part"].split(":")[0] for x in rev}
    print("parts", len(m.parts), "mates", len(inf["mates"]), "revolutes asserted", len(rev))
    print("true pin hinges found:", sorted(found & set(TRUTH_REVOLUTE_PINS)), "of", sorted(TRUTH_REVOLUTE_PINS))
    print("false revolutes:", sorted(found - set(TRUTH_REVOLUTE_PINS)))
    print("candidates flagged for a person:", sorted({(x["a"].split(":")[0], x["b"].split(":")[0]) for x in inf["mates"] if x.get("candidate_revolute")}))
    print("limits swept:", SM.infer_limits(m))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/e0")
