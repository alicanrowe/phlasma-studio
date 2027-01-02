"""A check's working, in sentences. The record keeps its own text (formula, symbols, where a number was read) for whoever audits it; the window says the
same thing so that a maker can follow it, with each source by its title and, where the code knows the page, a link.

`say(c)` -> {"method", "sources", "assumes"} from a check's recorded text. Every number in a sentence is read out of that text; when the text has changed
so much that a pattern here no longer fits, the recorded words are used, without addresses, symbols in front or search notes."""
import re

N = r"(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)"


def _n(s):
    v = float(s)
    return f"{v:,.0f}" if abs(v) >= 10000 else f"{v:.0f}" if abs(v) >= 100 else f"{float(f'{v:.3g}'):g}"


SPINE = (rf"A {N} mm2(?:, bent about \w+)?, I {N} mm4, c {N} mm", "The back of the frame is squeezed and bent at the same time. The stress is the force over the metal's area ({0} mm²) plus the bending moment over the section's stiffness, taken at the edge, {2} mm from the middle. The figure is the stress at which the metal stays bent, over that.")
ARM = (r"cantilever", "The arm is worked out as a beam held at the back of the frame and pushed at the screw. The figure is the stress at which the metal stays bent, over the stress in the arm where it meets the back.")
BEAM = (rf"centre load {N} N.*?span {N} mm, width {N} mm, thickness {N} mm", "The plate is worked out as a beam held at its two edges, {1} mm apart, {2} mm wide and {3} mm thick, with everything it carries, {0} N, in the middle.")
SHAPES = (r"Worked out on the solid shapes", "Worked out on the 3D model, moved through its whole travel.")
DRIVE = (r"speed-torque chart", "The torque the move needs (speeding up, the load and friction) against what the motor gives at that speed on its maker's own chart.")
HEAT = (rf"Copper loss {N} W.*?\+{N} K on {N} C", "The windings give off {0} W. Cooled from its outside in still air at {2} °C, the motor settles {1} °C warmer than the room. The limit is the temperature its insulation is made for. The figure is how much warmer than the room it may get, over how much warmer it gets.")
GUIDE = (rf"HIWIN (\S+) basic static load rating C0 {N} kN.*?against {N} N per block.*?factor {N}", "Each {0} guide block is rated for {1} kN. It carries {2} N here, and {3} times that is allowed for.")
STEP = (rf"\({N}\)", "How far the lead screw moves in one turn, over the {0} steps the driver makes in a turn.")
TIRED = (r"", "The stress swings from nothing to full each time. It is compared with what the metal can take for that many times, allowing for its surface, its size and the steady part of the load.")
WIRE = (rf"{N} N/mm at G {N} GPa", "The spring's stiffness comes from its wire, diameter and turns: {0} N/mm. Published values for how stiff the wire's steel is differ, so the force is worked out at both ends of that range.")
FACE = (r"", "The usual rule for gears is a width of 3 to 5 times the distance from one tooth to the next.")
SAY = {  # the check's name in the record's own table (checks.ROWS, checks.MECH) -> (pattern in its text, sentence)
    **dict.fromkeys(("Parts are connected", "Moves only where it should", "Every part is a whole solid", "Nothing collides through the travel", "Reaches both ends of travel", "Does its job at both ends", "Fits have the right clearance"), SHAPES),
    "Frame spine holds the load": SPINE, "Frame spine holds a hard twist": SPINE, "Top arm holds the load": ARM, "Top arm holds a hard twist": ARM,
    "Hand torque makes the force": (r"", "Force is the torque over 0.2 times the screw's diameter. The 0.2 is the usual figure for a plain steel screw that turns freely. Oil the thread: a dry or dirty one needs more hand torque for the same squeeze."),
    "Screw survives a hard twist": (rf"= {N} mm: pull.*?yield {N} MPa", "At the bottom of its thread the screw is {0} mm thick. A hand that gives all it has pulls on it and twists it at once. The figure is the stress at which the steel stays bent, {1} MPa, over the two together."),
    "Screw stays straight": (rf"length {N} mm.*?root diameter {N} mm(?:.*?free to slide sideways \(C = 1/4\) it would be {N} times)?", "Wound right down, {0} mm of screw stands free, {1} mm thick at the bottom of its thread. The figure is the force at which a rod like that bows sideways, over the most a hand can make. Both its ends are taken as held from moving sideways, by the thread and by the grip of the pad, and free to tilt, though the thread and the pad also help to keep them in line.{2}"),
    "Frame threads don't strip": (r"shear area", "The force a full twist makes, spread over half the thread's surface in the frame, against the stress at which that metal shears."),
    "Enough metal beside the screw hole": (r"", "Half of what is left of the plate's thickness beside the screw hole. It should be at least half the screw's diameter."),
    "Frame wide enough to cut": (r"", "A strip narrower than the plate is thick is hard to cut cleanly with a waterjet or a laser, so the frame is at least that wide."),
    "Screw reaches the full opening": (r"", "The screw's length, less the arm it passes through."),
    "Screw survives repeated use": TIRED, "Shaft survives turning under load": (r"", "As the shaft turns, its surface is pulled and pushed once a turn. That swing is compared with what the metal can take for ever, allowing for its surface and its size."),
    "Handle is short enough": (rf"\({N} N", "The hand torque over the pull of your hand, {0} N, gives the length the handle needs."), "Handle doesn't bend": (r"", "The handle is worked out as a round bar bent by the full hand torque."),
    "X motor is strong enough": DRIVE, "Y motor is strong enough": DRIVE, "X steps are fine enough": STEP, "Y steps are fine enough": STEP, "X carriage stays flat": BEAM, "Y carriage stays flat": BEAM,
    "Base plate stays flat": [(rf"centre load {N} N.*?5/8 of the plate's own {N} N.*?span {N} mm, width {N} mm, thickness {N} mm", "The base is worked out as a beam held at its two long edges, {2} mm apart, {3} mm wide and {4} mm thick. In the middle it carries {0} N: both carriages, the payload, the process force and five eighths of its own {1} N. A weight spread over a beam bends it as much as five eighths of that weight in the middle."), (rf"centre load {N} N.*?span {N} mm, width {N} mm, thickness {N} mm", "The base is worked out as a beam held at its two long edges, {1} mm apart, {2} mm wide and {3} mm thick. In the middle it carries {0} N: both carriages, the payload and the process force. Its own weight isn't counted in this older run.")],
    "X guide blocks carry the load": GUIDE, "Y guide blocks carry the load": GUIDE, "X motor stays cool enough": HEAT, "Y motor stays cool enough": HEAT,
    "Survives being squeezed shut": (rf"d {N}, D {N}, C {N}; Sut {N} MPa.*?solid {N} N", "With the coils touching, the {0} mm wire carries {4} N. The figure is the stress at which this wire stays bent, over the stress in it then."),
    "Doesn't buckle": (r"", "A spring bows sideways when it is long for its diameter. The longest that stays straight, held this way, over this one's length."),
    "Fits the hole": (rf"OD {N} mm", "The hole's diameter over the spring's outside diameter, {0} mm."),
    "Pushes hard enough with the softest wire": WIRE, "Not too strong with the stiffest wire": (r"", "The same stiffness, worked out with the stiffest published value for the wire's steel."),
    "Bearings last long enough": [(rf"rated for {N} N and carries {N} N", "By {2}, this bearing is rated for {0} N. It carries {1} N. The one over the other, cubed, gives a life in millions of turns. At this speed that is the hours shown."), (r"", "The bearing maker's load rating over the load on it, cubed, gives a life in turns. At this speed that is the hours shown.")],
    "Bearings don't dent under the load": (r"", "The load the bearing is rated for standing still, over the load on it."),
    "Shaft is strong enough": (rf"bore {N} mm.*?= {N} N mm", "Bending and twist together in a plain {0} mm rod, under a bending moment of {1} N mm. The figure is the stress at which the steel stays bent, over the stress in the shaft."),
    "Shaft stays straight in the bearings": (rf"limit {N} rad", "The bend of the shaft is added up along its length, which gives its tilt inside each bearing. The most allowed is {0} of a radian."),
    "Bearings can run this fast": (rf"grease, {N} 1/min for (\w+)", "A {1} bearing with grease can run at up to {0} rpm."),
    "Screw is strong enough": (rf"(Tr[\dx.]+): root d3 {N} mm, axial {N} MPa, torsion {N} MPa", "At the bottom of its thread the screw is {1} mm thick. The load presses on it with {2} MPa and the motor twists it with {3} MPa. The figure is the stress at which the steel stays bent, over the two together, with the margin taken off."),
    "Thrust bearing carries the load": (rf"NSK (\S+), {N} x {N} x {N} mm: C0a {N} N against the load {N} N.*?L10 {N} h of lifting at {N} rpm", "The screw stands on a {0} bearing, {1} by {2} by {3} mm. Standing still it is rated for {4} N and it carries {5} N. The maker asks for up to twice the load, where it has to run quietly, and that is the limit used here."),
    "Screw doesn't buckle": (rf"L {N} mm", "The load at which a thin rod {0} mm long, held this way, suddenly bows sideways, over your load with the margin."),
    "Screw turns without whipping": (r"", "A long screw bows out like a skipping rope at one speed, worked out from its root thickness and how its ends are held. The figure is that speed over this one's."),
    "Teeth aren't too fast": (rf"V {N} m/s", "The teeth pass each other at {0} m/s. The figure is the fastest recommended for teeth cut this way, over that."),
    "Shaft holds the twist": [(rf"= {N} MPa on the full {N} mm section, against 0.577 Sy x 0.75", "The torque twists the {1} mm shaft with {0} MPa. The groove for the key weakens it, so a quarter is taken off what the steel may carry. The figure is what is left, with the margin, over that."), (rf"= {N} MPa on the full {N} mm", "The torque twists the whole {1} mm shaft with {0} MPa. The groove for the key weakens it further, and that isn't counted in this older run.")],
    "Motor is strong enough": (rf"(\S+) chart at {N} rpm.*?raising torque {N} N m at friction {N}", "Raising the load takes {2} N m at {1} rpm, with friction at the worse end of the published range ({3}). The figure is what the {0} motor gives at that speed, run at 70% of its rated current, over that."),
    "Holds the load with the power off": (rf"mu {N}", "A screw stays put when friction holds more than the slope of its thread gives back. This is worked out with the most slippery published value, {0}."),
    "Pinion teeth are strong enough": (rf"Wt {N} N, F {N} mm, m {N} mm, Y {N} \({N} teeth.*?V {N} m/s, Kv {N}.*?Sy {N} MPa over {N}", "Each tooth is worked out as a short beam, {1} mm wide, pushed with {0} N near its tip and {6} times harder because it meets the next tooth at speed. The figure is the stress the margin of {8} allows, over the stress at the tooth's root."),
    "Gear teeth are strong enough": (rf"on {N} teeth", "The same push on one of the large gear's {0} teeth, which are thicker at the root."),
    "Teeth hand over smoothly": (rf"minimum {N}", "How many pairs of teeth are in touch on average, worked out from the gears' sizes, over the {0} wanted here."),
    "Teeth mesh without clashing": (rf"{N} steps", "The two drawn outlines are turned against each other in {0} steps, and any overlap is measured as a share of one tooth."),
    "Teeth are the right thickness": (r"", "The drawn tooth is measured along the circle where the gears meet, and compared with half the distance from one tooth to the next."),
    "Pinion has enough teeth": (rf"{N} teeth", "With fewer than {0} teeth of this shape, the cutter eats into the tooth's root."),
    "Gears are wide enough": FACE, "Gears are not too wide": FACE, "Ratio is what you asked for": (rf"{N}/{N} =", "{0} teeth on the large gear over {1} on the small one."),
    "Tooth faces don't pit": (rf"= {N} MPa.*?Sc {N} MPa", "The two curved tooth faces press on each other with {0} MPa. The surface can take {1} MPa."),
    "Bolts hold the caps": (r"", "Each bolt is tightened to a set torque. The pressure then adds its share of the load. The figure is the most the bolt can take before it stays stretched, over the two together."),
    "Caps stay shut": (r"", "The force that presses the cap down when the bolts are tight, over the force the pressure lifts it with."), "Caps don't slide": (r"", "The grip under the tightened bolts, over the sideways force."),
    "Tube wall holds the pressure": (rf"ri {N}, ro {N} mm: hoop {N}, axial {N}", "The wall runs from {0} to {1} mm from the middle. The pressure pulls it round with {2} MPa and lengthwise with {3} MPa. The figure is the stress the margin allows, over those together."),
    "Wall holds where the flange bends it": (rf"bolts pull {N} mm outside the wall and turn the flange {N} degrees: ring of {N} mm.*?has {N} MPa along it and {N} MPa round it", "The bolts pull {0} mm outside the wall, so the {2} mm flange tips by {1} of a degree and bends the wall with it. That adds up to {3} MPa along the wall and {4} MPa round it. The figure is the stress the margin allows, over those together. The flange is taken where a bolt hole and the O-ring groove make it weakest."),
    "End caps hold the pressure": (rf"bolt circle {N} mm, pressure inside the bore radius {N} mm.*?t {N} mm", "The cap is worked out as a flat disc {2} mm thick, held only at its circle of bolts, {0} mm from the middle, with the pressure pushing on the {1} mm inside them. The holes aren't counted."),
    "Bolts have room": (rf"radius {N} mm", "The bolts sit on a circle {0} mm from the middle. Their spacing should be at least 3 bolt diameters."),
    "Key doesn't shear": (rf"= {N} MPa, key (\S+) x (\S+) x (\S+) mm", "The torque tries to slice the {1} by {2} by {3} mm key along its length with {0} MPa. The figure is the stress the margin allows, over that."),
    "Key sides don't crush": (rf"= {N} MPa", "Half the key's height presses on the shaft and half on the hub, with {0} MPa. The figure is what the weakest of the three can take with the margin, over that."),
    "Seams are closed": (r"", "The gap between the sewn edges once the cloth has settled. At 95 points in 100 it is smaller than this."), "Cloth stays outside the body": (rf"{N} mm inside", "How much of the cloth ends up more than {0} mm inside the body."),
    "Cloth isn't stretched too far": (r"", "How much longer the cloth is than its flat pattern. At 95 places in 100 it is stretched less than this."), "Sewn edges match": (r"", "The two edges of each seam are measured on the pattern. This is the largest difference."),
    "Cloth has come to rest": (r"", "The speed of the fastest point of the cloth when the drape was stopped. The limit is our own."), "Pieces fit the hide": (r"", "The narrowest strip the largest piece can be cut from, seam allowance included, turned any way."),
    "Room round the chest is as asked": (rf"{N} mm of room", "The length of the cloth round the body, less the body itself."), "Room round the waist is as asked": (rf"{N} mm of room", "The length of the cloth round the body, less the body itself."), "There is room round the hips": (r"", "The length of the cloth round the hips, less the hips themselves."),
    "Length is what you asked for": (r"centre (back|front)", "Measured along the cloth down the middle of the {0}, from the top edge to the hem."),
    "Key fits in the hub": (rf"hub {N} mm", "The hub's {0} mm over the length of the key.")}

GIVEN = [  # what a check takes for granted
    (r"proxy shapes", "simple shapes stand in for parts without a full model"), (r"no stress concentration at the corner", "the inside corner of the frame doesn't raise the stress"), (r"^the load and its line", "the load acts where the drawing shows it"),
    (r"surface, size and reliability", "a typical strength for this material, and a surface and size as drawn"), (r"basic life only", "clean, well greased bearings, and a life that 9 in 10 reach"), (r"no shock load", "no shocks"),
    (r"one bolt; NOT checked", "every bolt carries an equal share; threads stripping, a load off centre, heat and repeated loading aren't included"), (r"run-current scaling", "the maker's chart scales with the current, and the parts that aren't drawn weigh about what is usual"),
    (r"convection coefficient", "still air round the motor, cooling it from the outside only"), (r"leather bending", "leather that bends as much as the middle of the published range")]

BOOK = "Shigley's Mechanical Engineering Design"
ALU = "https://www.aerospacemetals.com/wp-content/uploads/2023/06/Aluminum-6061-T6-6061-T651.pdf"
TITLES = [  # (what a cited name looks like, title, page). A page is given only where the engine's own source notes name it.
    (r"Aluminum Association", "Aluminum Association, typical values for 6061-T6", ALU), (r"SAE 304", "SAE 304 stainless steel, Wikipedia", "https://en.wikipedia.org/wiki/SAE_304_stainless_steel"), (r"HIWIN", "HIWIN linear guideway catalogue, G99TE24-2410", None),
    (r"motor maker's speed|StepperOnline", None, None), (r"E728g", "NSK Technical Report E728g, section 2.9, misalignment of deep groove ball bearings", "https://www.nsk.com/content/dam/nsk/common/catalogs/ctrgPdf/bearings/e728.pdf"), (r"NSK", None, None), (r"drape engine's own", "The limit PHLASMA's cloth simulation warns at", None), (r"ISO 898-1", "ISO 898-1, strength of steel bolts and screws", None), (r"ISO 281", "ISO 281, rated life of rolling bearings", None), (r"VDI 2230", "VDI 2230, bolted joints", None),
    (r"ASTM A228", "ASTM A228, music wire", None), (r"Palmgren-Miner", "Palmgren-Miner rule for adding up wear from repeated loads", None), (r"EN 13402", "EN 13402, clothing sizes, Wikipedia", "https://en.wikipedia.org/wiki/EN_13402"),
    (r"Backlash \(eng|Jones and Ryffel", "Wikipedia, Backlash (engineering), a rule of thumb it takes from Jones and Ryffel", "https://en.wikipedia.org/wiki/Backlash_(engineering)"),
    (r"J\. Eng\. Studies", "Journal of Engineering Studies and Research 29 (2023), no. 1, flat ring flanges", "https://jesr.ub.ro/1/article/download/365/345"), (r"ASME III", "ASME III, appendix A-2000, cylinders bent at their edge, as copied at MIT", "https://ocw.mit.edu/courses/22-314j-structural-mechanics-in-nuclear-power-technology-fall-2006/c9f2e8fc045450dffd352495c2301509_article_a_2000.pdf"),
    (r"Garrett Leather", "Garrett Leather, average dimensions of a typical cowhide", "https://garrettleather.com/media/wysiwyg/cmspage/Hide-Sizes-Pdf-1.pdf"), (r"The geometry itself", "Measured on the 3D model", None), (r"Stress is force over area", "Stress is force over area", None)]
METHODS = [  # words in the record -> what the method is called, for a row that names no book (the formulas themselves are in the record)
    (r"curved beam", ["Curved beam (Winkler): " + BOOK + ", 10th edition, table 3-4", "The frame metal's handbook yield strength"]), (r"[Cc]ircular plate", ["Flat round plate, resting on its bolt circle", "The cap metal's handbook yield strength"]),
    (r"tau = 16 T", ["Round bar in torsion", "Distortion energy theory"]), (r"sigma = 4 T / \(d h L\)", ["Force over the key's side", "The handbook yield strength of the weakest metal"]),
    (r"rod length less|gap between the jaws|^OD |^hub ", ["Adding up the drawn sizes"]), (r"tooth outline|involute outlines", ["Measured on the drawn tooth outlines"]), (r"^\d+/\d+ =", ["Counting the teeth"])]
MOTORS = {k: "https://www.omc-stepperonline.com/" + v for k, v in {          # as in cad/vendor.py, kept here so that reading a view does not load the CAD engine (a test holds them together)
    "17HS19-2004S1": "nema-17-bipolar-59ncm-84oz-in-2a-42x48mm-4-wires-w-1m-cable-connector-17hs19-2004s1", "23HS30-2804S": "nema-23-bipolar-1-8deg-1-9nm-269oz-in-2-8a-3-2v-57x57x76mm-4-wires-23hs30-2804s"}.items()}
FRICTION = ("Screw and nut friction table, Amesweb", "https://amesweb.info/Screws/screw-nut-collar-friction-table.aspx")
KOYO = ("Koyo bearing knowledge, static load", "https://koyo.jtekt.co.jp/en/support/bearing-knowledge/5-5000.html")


def _shigley(s):
    m = re.match(r"Shigley,?(?: (\d+)th ed\.)?,?\s*(?:(ch\.|eq\.|[Tt]able|fig\.) ?(\S+))?", s)
    what = {"ch.": "chapter", "eq.": "equation", "table": "table", "fig.": "figure"}.get((m[2] or "").lower())
    return BOOK + (f", {m[1]}th edition" if m[1] else "") + (f", {what} {m[3]}" if what else "")


def sources(text, cited):
    """the titles behind a check: [{title, url}], from the names checks.cite() found and the recorded text; and whether the limit was chosen here, and read at second hand"""
    out, chosen, second = [], False, False
    for rx, now in ((r"Shigley table 7-2", "NSK Technical Report E728g"), (r"Shigley table 10-4", "Shigley solutions manual ch. 10, table 10-4"), (r"Shigley Table 8-17", "Shigley solutions manual ch. 8, table 8-17"), (r"; quoted at second hand", "")):          # a run saved before these were read at their source
        cited = re.sub(rx, now, str(cited or ""))
    for s in [x.strip() for x in str(cited or "").split(";") if x.strip()]:
        if re.search(r"chosen here", s):
            chosen = True
            continue
        if s == "quoted at second hand":
            second = True
            continue
        hit = next((q for q in TITLES if re.search(q[0], s)), None)
        manual = re.match(r"Shigley solutions manual ch\. (\d+), table ([\d-]+)", s)
        title, url = (f"{BOOK}, 11th edition, solutions manual, chapter {manual[1]}, which uses table {manual[2]}", f"https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH{manual[1]}.pdf") if manual else (_shigley(s), None) if s.startswith("Shigley") else (hit[1], hit[2]) if hit else (s, None)
        if "E1102m" in s:
            title, url = "NSK Rolling Bearings, catalogue E1102m, table 5.8", None
        elif hit and hit[1] is None and "NSK" in s and re.search(r"\b51[12]0\d\b", text):
            title, url = "NSK single-direction thrust ball bearings, " + re.search(r"\b51[12]0\d\b", text)[0], "https://www.nsk.com/engineering/products/bearings/ball-bearings/thrust-ball-bearings/single-direction-thrust-ball-bearings.html"
        elif hit and hit[1] is None and "NSK" in s:
            m = re.search(r"\b(6\d{3})\b", text)
            title, url = ("NSK deep groove ball bearings" + (f", {m[1]}" if m else ""), f"https://www.nsk.com/engineering/{m[1]}-dgbb-sr.html" if m else None)
        elif hit and hit[1] is None:
            m = next((k for k in MOTORS if k in text), None)
            title, url = "StepperOnline, motor " + m if m else "The motor maker's speed and torque chart", MOTORS.get(m)
        out.append({"title": title, "url": url})
    if "worse end of the published range" in text or re.search(r"pi mu' d2", text):
        out.append(dict(zip(("title", "url"), FRICTION)))
    if re.search(r"cantilever|circular plate", text):
        out = [{"title": "Flat round plate, held at its edge" if "circular plate" in text else "Beam bending formula", "url": None} if q["title"] == "Measured on the 3D model" else q for q in out]
    if "Koyo" in text:
        out = [q for q in out if q["title"] != "Measured on the 3D model"] + [dict(zip(("title", "url"), KOYO))]
    if any(q["title"] in ("Measured on the 3D model", "Stress is force over area") for q in out):          # a formula names its method, and where its strength comes from
        said = next((say for rx, say in METHODS if re.search(rx, text)), None)
        if said:
            i = next(i for i, q in enumerate(out) if q["title"] in ("Measured on the 3D model", "Stress is force over area"))
            out[i:i + 1] = [{"title": t, "url": None} for t in said]
    seen = {}
    for q in out:
        seen.setdefault(q["title"], q)
    return list(seen.values()), chosen, second


def _bare(text):
    """recorded words nobody has written a sentence for: without addresses, file names, search notes and the materials table's own remarks"""
    s = re.split(r";?\s*material data:", text)[0]
    s = re.sub(r"\(?https?://\S+|\([^()]*(?:search|excerpt|opened|not read|re-read)[^()]*\)|[,;][^,;.]*(?:search excerpt|not opened|not re-read)[^,;.]*", "", s)
    s = re.sub(r"\bmm2\b", "mm²", re.sub(r"\bmm4\b", "mm⁴", s))
    s = re.sub(r"\s+([,;.)])", r"\1", re.sub(r"\s{2,}", " ", s)).strip(" ,;")
    return s[:1].upper() + s[1:] + ("" if not s or s[-1] in ".?!" else ".") if s else ""


def _method(name, text):
    ways = SAY.get(name) or (None, None)
    rx, say, m = None, None, None
    for rx, say in ways if isinstance(ways, list) else [ways]:          # newest first; the others read runs saved before
        m = re.search(rx, text, re.S) if rx is not None else None
        if m:
            break
    if not m:
        return _bare(text)
    if name == "Bearings last long enough" and say.count("{") == 3:          # cad/shaft_bearing.py takes the lower figure where it has both makers'
        nsk = float(m[1]) in (5050, 5600, 6150, 6600, 10300)
        return say.format(_n(m[1]), _n(m[2]), "its maker NSK" if nsk else "SKF, whose figure is lower than NSK's")
    if name == "Screw stays straight":          # the same rod with its pad slipping, for whoever wonders; runs saved before have no such figure
        loose = float(m[3]) if m[3] else None
        return say.format(_n(m[1]), _n(m[2]), "" if loose is None else f" If the pad could slide freely the figure would be {loose:.2f}: " + ("it would still stay straight, with less to spare." if loose >= 1 else "it would bow, so keep the pad from slipping."))
    return say.format(*[_n(g) if re.fullmatch(N, g or "") and not re.fullmatch(r"6\d{3}|51[12]0\d", g) else g for g in m.groups()])


def say(name, text, cited, assumes):
    """the working of one check, from the record's `method`, `source` and `assumes`"""
    src, chosen, second = sources(text, cited)
    s = _method(name, text)
    if chosen and s:
        s += " The limit is a choice made here, not taken from a standard."
    if second:
        s += " The source was read in a summary, not in the original."
    given = [w for rx, w in GIVEN if re.search(rx, assumes or "")]
    if not given and assumes and not re.match(r"inputs are the manifest", assumes):
        given = [_bare(re.split(r";?\s*taken by default", assumes.replace("the manifest's", "as entered").replace("manifest", "design"))[0]).rstrip(".")]
    a = "; ".join(g for g in given[:2] if g)
    return {"method": s, "sources": src, "assumes": a[:1].upper() + a[1:] + "." if a else ""}


COVERS = {  # what the proof of each kind of part leaves out: plain, and true of every run of it
    "clamp": ["Cracks are checked for 20,000 tightenings at the force you asked for. Using it longer, always as hard as a hand can, with deep scratches inside the corners or out in salt water isn't.", "Wear of the screw, and a clamp that is dropped or hit, aren't checked."], "stage": ["How long the guides and screws last, and how much play is in the lead screws, aren't checked."],
    "spring": ["How it lasts when it is squeezed again and again isn't checked, unless there is a line above that says so."], "shaft_bearing": ["Shocks, dirt and poor greasing shorten a bearing's life, and none of them is counted."],
    "screw_jack": ["Friction in the bearing under the screw isn't counted, so the motor has a little less to spare than shown.", "The collar that rests on the bearing, and the plate and posts that hold it over the motor, aren't checked. They carry the whole load.", "A load that shakes can still turn a screw that holds still by itself."],
    "spur_gear": ["Wear from dirt or too little oil, and teeth that tire and crack at the root over millions of turns, aren't checked."], "pressure_vessel": ["This isn't a pressure vessel code calculation, and it doesn't replace one. Test it with water, never with air, and keep people away from it.", "Leaks, and filling it again and again, aren't checked."],
    "shaft_key": ["Shocks, and a torque that keeps changing direction, aren't checked. Ask for a larger safety margin if yours does either."],
    "vest": ["How it moves and wears with you isn't checked. The body it hangs on is built from your measurements, not scanned."], "skirt": ["How it moves and wears with you isn't checked. The body it hangs on is built from your measurements, not scanned."]}
SKIPPED = {"No wall too thin": "How thin each wall is for the way it is made isn't checked.", "Bought parts are named": "Bought parts are chosen by size. Their price and whether they are in stock aren't checked.",
           "Does its job at both ends": "There is no separate check of the job it does at each end of its travel.", "Fits have the right clearance": "The gaps between parts that slide or press together aren't checked."}


def uncovered(verb, skipped=(), wooden=False):
    """what a proof doesn't cover, as sentences"""
    first = ["Everything here is worked out on a computer. " + ("Nobody has sewn this pattern or worn it, so make a trial in cheap cloth first." if verb in ("vest", "skirt") else "Nobody has built this part and put a load on it, so test yours before you rely on it.")]
    if verb not in ("vest", "skirt"):
        first.append("The strengths used are published averages for clear, dry wood. The wood you buy can be weaker, above all near a knot." if wooden else "The strengths used are typical published values. The metal you buy can be weaker.")
    return first + COVERS.get(verb, []) + [SKIPPED[s] for s in skipped if s in SKIPPED]
