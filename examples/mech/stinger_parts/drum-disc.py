from build123d import *
import math
part = Cylinder(78, 6.23, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(10.2, 30)
for i in range(6):
    part -= Rot(0, 0, 60 * i) * Pos(0, -60.25, 0) * Cylinder(17, 30)
    part -= Rot(0, 0, 60 * i) * Pos(0, -76, 0) * Box(20, 34, 30)
    part -= Rot(0, 0, 60 * i) * Pos(30, 0, 0) * Cylinder(3.2, 30)
    part -= Rot(0, 0, 60 * i) * Pos(86, 0, 0) * Cylinder(15, 30)
