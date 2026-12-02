from build123d import *
part = Cylinder(22, 6, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(2.55, 30)
part -= Pos(0, 63.5, 0) * Cylinder(56.5, 30)
