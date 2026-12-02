from build123d import *
part = Cylinder(96, 8, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(10.2, 30)
for i in range(6):
    part -= Rot(0, 0, 60 * i) * Pos(0, -60.25, 0) * Cylinder(17, 30)
    part -= Rot(0, 0, 60 * i) * Pos(30, 0, 0) * Cylinder(3.0, 30)
    for x in (-12, 12):
        part -= Rot(0, 0, 60 * i) * Pos(x, -45.5, 0) * Cylinder(2.05, 30)
