from build123d import *
A = (Align.MIN, Align.MIN, Align.MIN)
part = Pos(-174, -40, 0) * Box(74, 133.5, 12.7, align=A)
part += Pos(-100.5, -26, 0) * Box(100.5, 52, 12.7, align=A)
part += Cylinder(34, 12.7, align=(Align.CENTER, Align.CENTER, Align.MIN))
part -= Cylinder(6.05, 40)
part -= Pos(-56, 0, 0) * Cylinder(19, 40)
part -= Pos(-137, 34, 0) * Cylinder(18, 40)
