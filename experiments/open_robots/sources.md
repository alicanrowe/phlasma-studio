# Sources and licences

Only published numbers are used. No vendor file is copied into this repository. URDFs were downloaded to a scratch folder and read as data by `urdf_moment.py`, which keeps two numbers per joint (self torque and payload distance).

| Robot | What was read | Where | Licence |
|---|---|---|---|
| PAROL6 (Source Robotics) | motors, gear ratios, currents, payload (1 kg near base, 0.5 kg at full reach, tool included), DH, "payload over the limit loses steps" | docs.source-robotics.com/PAROL-docs/latest (search index), github.com/PCrnjak/PAROL6-Desktop-robot-arm, parol6_urdf.zip from Source-Robotics/robot_descriptions releases | hardware CERN-OHL-S-2.0, manual CC BY-SA 4.0 |
| Annin AR4 | payload 1.9 kg, reach 629 mm, weight 12.25 kg, J2 motor 102 N.cm + 50:1 gearbox, gearbox max 25 N.m | wiki.opensourceecology.org/wiki/AR4_Robot_Arm, omc-stepperonline.com J2 listing, github.com/ycheng517/ar4_ros_driver (annin_ar4_description xacro, MIT) | AR4's own licence not verified; only published specs used |
| SO-ARM101 | STS3215 7.4 V 16.5 kg.cm and 12 V 30 kg.cm, "7.4 V was sufficient", link masses and joint origins | github.com/TheRobotStudio/SO-ARM100 README and Simulation/SO101 URDF; overload protection from the DFRobot STS3215 listing | Apache-2.0 |
| OpenMANIPULATOR-X | 500 g payload, 380 mm reach, 0.70 kg, XM430-W350 stall 4.1 N.m at 12 V | emanual.robotis.com (specification, XM430-W350) | Apache-2.0 software; facts from the e-Manual |
| OpenArm 2.0 | 4.1 kg nominal (1 minute, worst posture, end effector included), 6.0 kg peak, DM-J8009P 20 N.m rated / 40 peak, reach 606 mm, arm 5.5 kg | docs.openarm.dev (hardware/openarm-2.0 general, motor), cnx-software summary | hardware CERN-OHL-S-2.0, software Apache-2.0 |

Evidence grades: B = vendor-published rating or documented behaviour (not independent measurement). EST = our estimate, carried as extra uncertainty in the judge.
