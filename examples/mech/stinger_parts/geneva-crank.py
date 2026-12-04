from build123d import *
A = (Align.CENTER, Align.CENTER, Align.MIN)
part = Cylinder(8, 5.7, align=A) + Pos(0, 31.75, 0) * Cylinder(8.5, 5.7, align=A) + Pos(0, 31.75 / 2, 0) * Box(12, 31.75, 5.7, align=A)
part -= Cylinder(2.55, 30)
part -= Pos(0, 31.75, 0) * Cylinder(4.02, 30)
