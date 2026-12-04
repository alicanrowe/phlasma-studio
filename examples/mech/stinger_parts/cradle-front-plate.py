from build123d import *
part = Pos(0, 26.75, 6) * Box(220, 133.5, 12)
part -= Cylinder(21.05, 40)
part -= Pos(0, 63.5, 0) * Cylinder(11.5, 40)
for x in (-15.5, 15.5):
    for y in (-15.5, 15.5):
        part -= Pos(x, 63.5 + y, 0) * Cylinder(1.7, 40)
for x in (-70, 70):
    part -= Pos(x, 20, 0) * Cylinder(14, 40)
