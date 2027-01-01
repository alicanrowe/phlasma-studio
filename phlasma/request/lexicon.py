"""Words and tables for the request parser. Every word of a request must be consumed by a rule in parse.py or stand here as harmless; anything else is reported as not understood."""

# NEMA motor faces: bolt square mm, pilot diameter mm, screw. Spacing and pilot from NEMA ICS 16 as tabulated at https://pic.hallikainen.org/techref/io/stepper/nemasizes.htm (17: 1.220 in and 0.866 in,
# 23: 1.854 in and 1.500 in, 14: 1.024 in and 0.866 in), read for this file; BOSL2 nema_steppers.scad (github.com/BelfrySCAD/BOSL2) gives the same spacing within 0.14 mm and the screw: 14 and 17 M3 (3.0),
# 23 a 5.1 mm through hole, which M5 does not clear at a normal fit; the motor itself has the hole, so the plate gets M5 clearance. Sizes 8, 11, 34 and 42 are left out: the two sources disagree on the screw or the spacing.
NEMA = {14: {"square": 26.0, "pilot": 22.0, "screw": "M3"}, 17: {"square": 31.0, "pilot": 22.0, "screw": "M3"}, 23: {"square": 47.14, "pilot": 38.1, "screw": "M5"}}
NEMA_SOURCE = "NEMA ICS 16 values tabulated at pic.hallikainen.org/techref/io/stepper/nemasizes.htm, screw from BOSL2 nema_steppers.scad"

# deep groove ball bearings: bore, outside diameter, width mm, as listed at igus.co.uk/ball-bearings/wiki/ball-bearing-dimension-table (DIN 625); 60xx from the NSK table in cad/shaft_bearing.py
BEARINGS = {"608": (8, 22, 7), "6200": (10, 30, 9), "6201": (12, 32, 10), "6202": (15, 35, 11), "6203": (17, 40, 12), "6204": (20, 47, 14), "6205": (25, 52, 15), "6206": (30, 62, 16),
            "6000": (10, 26, 8), "6001": (12, 28, 8), "6002": (15, 32, 9), "6003": (17, 35, 10), "6004": (20, 42, 12)}
BEARING_SOURCE = "igus bearing table, DIN 625"

# where a part may be fixed, by the direction the fixed face looks
WALL = set("wall post column door fence pegboard stud upright bulkhead pillar tree fridge mast brick drywall masonry studwork".split())
CEIL = set("ceiling joist rafter overhead underside soffit".split())
FLOOR = set("table desk bench floor workbench base baseplate breadboard deck bed chassis ground countertop frame machine extrusion panel worktop surface roof carriage gantry robot tabletop board plate beam structure truck trailer boat concrete rail".split())
# round things a bore holds or passes
ROUND = set("pipe rod shaft tube pin bar dowel axle cable hose conduit pole spindle handrail rail tubing bearing sensor cylinder microphone flashlight torch broom stick spigot wire rope barrel post nozzle mast antenna trunnion pushbutton button bottle roller".split())

# ordinary filler: says nothing about the part. Words with a geometric meaning (round, square, vertical, edge, corner, no, tapered ...) are NOT here: a rule must use them or the request is refused.
FILL = set("""a an the i i'd i'm i've i'll we we're we'd we've you it it's its is are be been being was were am my our your his her their this that these those there here which who what when where how so such as of for to in on at into onto
with from by and or but if then than also plus just please pls thanks thank hi hello hey need want wanted would like could can should must may might will let's let have has had having get getting got give make makes making made build design designed create
draw model generate produce fabricate cut part piece one some something thing simple basic small little big large nice good standard ordinary regular normal quick decent proper suitable
do does doesn't don't very quite fairly rather pretty actually basically maybe probably ok okay fine sure really
use used using go goe going come put sit sitting sat set keep kept mean called all both each every either other another own only even still again total overall exactly exact precisely about around roughly approximately say
available required requirement spec size sized dimension measure measuring across along via per them me us he she himself itself they
custom metric home house lab workshop shop garage project new old work working job person people someone somebody that's
drama problem trouble issue breaking break fail failing failure safely safe easily easy firmly properly nicely directly neatly trust
out up off down over under above below next near beside inside outside through between while during after before because since
type style kind version way main material stock grade
static steady load force weight capacity rated rating max min
mount fasten attach fix fit hold carry support take bear handle secure grip accept receive stand withstand stay hang holder carrier
unit thus note eg e.g etc i.e ie namely x = ~ where's whatever
screw bolt fastener hardware attached held loaded placed located positioned position point spot
look looking purpose intended application enough item object user everything anything
pull push act acting apply applied run running allow allowed lb
s t whole entire always normally usually typically ideally preferably accordingly each other comfortably reliably whose wherever it'll should've
pulled pushed pressed hung gets flat solid hobby overall
apart away spacing spaced space clear clearance fixed-size sitting rest resting""".split())
# things a part may hold: named, not modelled; the spec lists them under context
OBJECTS = set("""backpack bag coat jacket hat helmet shelf shelve plant pot planter lamp light camera speaker monitor tv television screen laptop tablet phone router bike bicycle tool toolbox drill hammer guitar sign picture mirror curtain bucket battery pump valve fan
motor gearbox actuator servo solenoid cell sensor switch relay psu supply power pcb board arduino raspberry pi electronics electronic circuit tank engine winch pulley hoist swing kayak ladder reel extinguisher basket cabinet drawer
telescope projector scaffold instrument gauge display key towel paper roll cup mug headphone clock vise vice gas water air electrical network wifi antenna garden fence gate door window bed chair table desk leg seat machine robot drone rover car truck boat rv camper van trailer
workbench bench saw cnc lathe mill printer conveyor belt apron stove sink faucet shower toilet kitchen bathroom office vial jar marker pen battery duct chain load-cell mirror hardware store customer wall rod pipe tube shaft linear guide dog child kid plumbing pipework piping ducting enclosure box case cabinet housing wheel caster beam girder joist rail frame post""".split())
