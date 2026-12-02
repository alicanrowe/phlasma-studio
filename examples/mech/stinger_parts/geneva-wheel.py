from build123d import *
part = Cylinder(55, 6, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(10.05, 30)
for i in range(6):
    part -= Rot(0, 0, 60 * i) * Pos(23.25 + 20, 0, 0) * Box(40, 8.6, 30)
    part -= Rot(0, 0, 60 * i) * Pos(23.25, 0, 0) * Cylinder(4.3, 30)
    part -= Rot(0, 0, 60 * i + 30) * Pos(63.5, 0, 0) * Cylinder(23, 30)
