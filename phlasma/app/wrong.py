"""What a check says when it isn't met. A check is named after what has to be true ("Frame survives repeated use"), and that name is the key everything else
goes by, so it never changes. Beside a failure the window needs the other half: what goes wrong ("The frame cracks with repeated use").

`wrong(name)` -> that sentence without its full stop, or the name itself when nothing better is known. `answer(c)` -> the sentence or two that answer a check
about being as asked: what it came to, and what was asked."""
import re

SAYS = {  # the name the window shows -> what goes wrong
    "Parts are connected": "A part is loose", "Moves only where it should": "Something moves that shouldn't", "Every part is a whole solid": "A part isn't a whole solid", "Nothing collides through the travel": "Parts run into each other", "Reaches both ends of travel": "It can't reach both ends of its travel",
    "Does its job at both ends": "It doesn't do its job at both ends", "Fits have the right gap": "A fit has the wrong gap", "No wall too thin": "A wall is too thin", "Parts go together": "The parts can't be put together", "Bought parts are named": "A bought part isn't named",
    "Inside corners hold the load": "The inside corners bend for good under the load", "Full opening with the pad on": "The pad takes up some of the opening", "Hand torque makes the force": "A hand can't make the force", "Screw stays straight": "The screw bows sideways", "Frame threads don't strip": "The frame's threads strip",
    "Enough metal beside the screw hole": "Too little metal beside the screw hole", "Frame wide enough to cut": "The frame is too narrow to cut", "Screw reaches the full opening": "The screw is too short for the opening", "Frame survives repeated use": "The frame cracks with repeated use", "Screw survives repeated use": "The screw cracks with repeated use",
    "Handle is short enough": "The handle gets too long", "Handle doesn't bend": "The handle bends for good",
    "Base plate stays flat": "The base plate sags too much", "Brackets and screws clear everything": "A bracket or screw is in the way", "Every screw has its hole": "A screw has no hole",
    "Survives being squeezed shut": "It stays short once it is squeezed shut", "Doesn't buckle": "It buckles", "Fits the hole": "It is too wide for the hole", "Pushes hard enough with the softest wire": "It pushes too softly with the softest wire", "Not too strong with the stiffest wire": "It pushes too hard with the stiffest wire",
    "Doesn't ring": "It rings", "Survives repeated squeezing": "It cracks with repeated squeezing",
    "Bearings don't dent under the load": "The load dents the bearings", "Bearings last long enough": "The bearings wear out too soon", "Shaft is strong enough": "The shaft bends for good", "Shaft stays straight in the bearings": "The shaft tilts too much in the bearings", "Shaft doesn't sag too much": "The shaft sags too much",
    "Bearings can run this fast": "This is too fast for the bearings", "Shaft survives turning under load": "The shaft cracks from turning under load", "Shaft step survives turning": "The shaft cracks at its step",
    "Thrust bearing carries the load": "The load is too much for the thrust bearing", "Screw is strong enough": "The screw bends for good", "Screw doesn't buckle": "The screw buckles", "Motor is strong enough": "The motor is too weak", "Screw turns without whipping": "The screw whips as it turns", "Holds the load with the power off": "The load sinks with the power off",
    "Teeth aren't too fast": "The teeth run too fast", "Teeth hand over smoothly": "The teeth don't overlap enough", "Teeth overlap enough": "The teeth don't overlap enough", "Teeth mesh without clashing": "The teeth clash", "Teeth have room to turn": "The teeth have no room to turn", "Teeth are not too loose": "The teeth are too loose", "Teeth are the right thickness": "The teeth are the wrong thickness",
    "Gears are wide enough": "The gears are too narrow", "Gear width suits the tooth size": "The gears are too wide for their teeth", "Ratio is what you asked for": "The ratio isn't what you asked for", "Tooth faces don't pit": "The tooth faces pit", "Small gear has enough teeth": "The small gear has too few teeth",
    "Wall holds where the flange bends it": "The wall bends for good at the flange", "Flanges hold the end force": "The flanges bend for good", "Bolts hold the caps": "The bolts stretch for good", "Caps stay shut": "The caps open", "Caps don't slide": "The caps slide", "Tube wall holds the pressure": "The wall gives way under the pressure",
    "End caps hold the pressure": "The end caps bend for good", "Bolts have room": "The bolts have too little room", "Shaft holds the twist": "The shaft twists for good", "Key doesn't shear": "The key shears", "Key sides don't crush": "The key's sides crush", "Key fits in the hub": "The key is too long for the hub",
    "Cloth stays outside the body": "Cloth sinks into the body", "Cloth has come to rest": "The cloth is still moving", "Cloth isn't stretched too far": "The cloth is stretched too far", "Seams are closed": "A seam gapes", "Sewn edges match": "Sewn edges don't match", "Length is what you asked for": "The length isn't what you asked for",
    "Room round the chest is as asked": "The room round the chest isn't what you asked for", "Room round the waist is as asked": "The room round the waist isn't what you asked for", "There is room round the hips": "There is too little room round the hips",
    "One solid piece": "It isn't one solid piece", "Light enough": "It is too heavy", "Stays out of the space you keep free": "It is in the space you keep free", "Files are the part that was checked": "A file isn't the part that was checked", "Drawing gives every size": "The drawing leaves out a size", "Drawing matches the part": "The drawing doesn't match the part",
    "Screws pass right through": "A screw can't pass through", "Screw heads fit in their recess": "The screw heads don't fit their recess", "Enough thread for the screws": "Too little thread for the screws", "Strong enough where it is held": "It gives way where it is held", "Screws don't crush the holes": "The screws crush the holes",
    "Screws don't tear out to the edge": "The screws tear out to the edge", "Screw heads don't pull through": "The screw heads pull through", "Screws are strong enough": "The screws are too weak", "Screws hold in the stud": "The screws pull out of the stud", "Screws hold in the timber behind": "The screws pull out of the timber behind", "The load has a face to rest on": "The load has no face to rest on", "Flat where it is held": "It isn't flat where it is held",
    "Holes can be made": "A hole is too small to make", "A normal drill reaches": "A hole is too deep for a normal drill", "A cutter reaches the inside corners": "An inside corner is too tight for a cutter", "Pegs are thick enough to print": "A peg is too thin to print", "Can be cut from one flat sheet": "It can't be cut from one flat sheet",
    "Strips between cuts are wide enough": "A strip between cuts is too narrow", "Sheet is thin enough to cut": "The sheet is too thick to cut", "One thickness throughout": "It isn't one thickness throughout", "Bends without cracking": "It cracks where it is bent", "Holes are clear of the bends": "A hole is too near a bend",
    "Strength figure is good enough to go by": "The strength figure isn't good enough to go by", "Bending figure is good enough to go by": "The bending figure isn't good enough to go by"}
RULES = [  # families of names -> the same
    (r"Holds the load(, .*)?", "It doesn't hold the load{0}"), (r"Doesn't bend too much(, .*)?", "It bends too much{0}"), (r"Doesn't buckle(, .*)?", "It buckles{0}"),
    (r"(Back of the frame|Top arm|Frame) (holds the load|survives over-tightening)", lambda m: f"The {_low(m[1])} bends for good " + ("under the load" if m[2].startswith("holds") else "when over-tightened")),
    (r"(Inside corners|Screw) survives? over-tightening", lambda m: f"The {_low(m[1])} {'bends' if m[1] == 'Screw' else 'bend'} for good when over-tightened"),
    (r"([XY]) motor is strong enough", "The {0} motor is too weak"), (r"([XY]) motor stays cool enough", "The {0} motor gets too hot"), (r"([XY]) steps are fine enough", "The {0} steps are too coarse"), (r"([XY]) carriage stays flat", "The {0} carriage sags too much"),
    (r"([XY]) guide blocks carry the load", "The load is too much for the {0} guide blocks"), (r"([XY]) screw support holds", "The {0} screw support gives way"), (r"([XY]) guide blocks resist (.*)", "The {0} guide blocks give way to {1}"),
    (r"(Small|Large) gear.s teeth are strong enough", lambda m: f"The {m[1].lower()} gear's teeth bend for good"), (r"(Small|Large) gear key holds", lambda m: f"The {m[1].lower()} gear's key gives way"), (r"(Small|Large) gear shaft holds the twist", lambda m: f"The {m[1].lower()} gear's shaft twists for good"),
    (r"Gear has enough metal under its teeth", "Too little metal under the gear's teeth"),
    (r"(Small|Large) gear has enough metal under its teeth", lambda m: f"Too little metal under the {m[1].lower()} gear's teeth"),
    (r"(.+) doesn't (crush|tear) (.*)", lambda m: f"The {_low(m[1])} {m[2]}{'es' if m[2] == 'crush' else 's'} {m[3]}"), (r"(.+) is long enough", lambda m: f"The {_low(m[1])} is too short"), (r"(.+) stays (under|over) the limit", lambda m: f"The {_low(m[1])} is {'over' if m[2] == 'under' else 'under'} the limit"),
    (r"(.+) are far enough from the edge", lambda m: f"The {_low(m[1])} are too near the edge"), (r"(?:The )?(.+) (is|are) (as asked|as assumed|right|the right size|in the right places?)", lambda m: f"The {_low(m[1])} {m[2]}n't " + ("what you asked for" if m[3] == "as asked" else "what was assumed" if m[3] == "as assumed" else m[3]))]


def _low(s):
    return s[:1].lower() + s[1:] if re.match(r"[A-Z][a-z]", s) else s


def wrong(name):
    plain = str(name).replace("\u2019", "'")
    row = re.match(r"(Wall|Shelf) screw", plain)
    if row:          # a bracket with two rows of screws: the same check, and which row it is about
        one = plain[len(row[1]) + 1:]
        said = wrong(one[:1].upper() + one[1:])
        return re.sub(r"\bscrew", f"{row[1].lower()} screw", said, count=1, flags=re.I) if said.replace("\u2019", "'") != one[:1].upper() + one[1:] else str(name).replace("'", "\u2019")
    got = SAYS.get(plain)
    for rx, say in RULES if got is None else ():
        m = re.fullmatch(rx, plain)
        if m:
            got = say(m) if callable(say) else say.format(*(g or "" for g in m.groups()))
            break
    return (got or plain).replace("'", "\u2019")


CAME = {"matches": "It matches", "closed": "They are closed", "they match": "They match", "none inside": "None of it is inside", "no overlap": "Nothing overlaps", "in place": "Everything is in place", "missing": "It is missing", "fills it exactly": "It fills it exactly"}


def answer(c):
    """"It's 105 mm. At least 80 mm is needed." of a check that has `actual_text` and `asked_text`"""
    a, b = str(c.get("actual_text") or "").strip(), str(c.get("asked_text") or "").strip()
    if not a:
        return ""
    n = re.fullmatch(r"(\d+) of \1", a)
    came = CAME.get(a) or (f"All {n[1]} are as asked" if n else f"It has {a}" if a.endswith("to spare") else f"They are {a}" if a.endswith(" apart") else f"{a[:1].upper()}{a[1:-7]} is inside" if a.endswith(" inside") else f"It\u2019s {a}")
    if not b:
        return f"{came}."
    rules = ((r"asked (.*)", "You asked for {0}."), (r"aimed for (.*)", "Phlasma aimed for {0}."), (r"assumed (.*)", "You gave none, so {0} was assumed."), (r"spacing assumed, (within .*)", "It has to be {0} of its place. You gave no spacing, so it was assumed."), (r"as asked, (within .*)", "It has to be {0} of where you asked for it."), (r"(at (?:most|least)) (.*)", lambda m: f"{m[1].capitalize()} {m[2]} is {'allowed' if m[1] == 'at most' else 'needed'}."), (r"(within .*)", "It has to be {0}."),
             (r"lets (\S+) slide through, (within .*)", "The right size lets an {0} screw slide through, {1}."), (r"(the size to drill .*)", "It has to be {0}."), (r"still (.*)", "The part still has {0}."), (r"(.* is asked for)", "{0}."), (r"(in the .*)", "It has to fit {0}."))
    for rx, say in rules:
        m = re.fullmatch(rx, b)
        if m:
            return f"{came}. " + (say(m) if callable(say) else say.format(*m.groups()))
    return f"{came}. {b[:1].upper()}{b[1:]}."
