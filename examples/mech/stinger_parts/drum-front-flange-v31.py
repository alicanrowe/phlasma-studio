from build123d import *
part = Cylinder(96, 8, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(10.2, 30)
for i in range(6):
    part -= Rot(0, 0, 60 * i) * Pos(0, -60.25, 0) * Cylinder(17, 30)
    part -= Rot(0, 0, 60 * i) * Pos(30, 0, 0) * Cylinder(3.0, 30)
    for x in (-12, 12):
        part -= Rot(0, 0, 60 * i) * Pos(x, -40.5, 0) * Cylinder(2.05, 30)
# v3.1: the guide-screw pair moved from Y -45.5 to Y -40.5. At -45.5 the 4.1 mm holes sit 19.015 mm from the chamber
# centre and break into the 34 mm bore by 0.035 mm (found by the mech wall check). The part rule asks for a wall of
# half the plate thickness (4 mm): at -40.5 it is 4.02 mm. The guide wedges ride on these screws: confirm the fit.
