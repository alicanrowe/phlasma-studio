"""Plain English -> spec, by rules only: no model, no network, the same text always gives the same spec.

    parse(text) -> {"verb", "module": "cad", "job", "assumed", "missing", "refused"}       (CONTRACT.md section 2)

How: units.tokenize() turns the text into atoms (numbers with units become typed symbols such as L12 for a length, words are lemmatised). A bottom-up rewriting grammar then replaces phrases by facts,
smallest phrases first: comparisons, limits, loads, hole spacings, hole groups, bores, shaped dimensions, places, mounts, part names. Each fact remembers its atoms. A frame for the named part
(plate, bracket, link, ...) turns the facts into interfaces. Nothing is dropped: a number or a word that no rule used, and a fact that no frame used, ends up in `unsupported`.
Defaults are only taken where a request commonly leaves them out, and every one is listed in `assumed` with its reason; they are my choices unless a source is named."""
import math
import re

from ..core.jobs import BadJob
from . import schema as S
from .lexicon import CEIL, FILL, FLOOR, OBJECTS, ROUND, WALL
from .units import G0, SCREWS, tokenize

LEN, N_ = r"[LC]\d+", r"C\d+"
ADJ = (r"(?:clearance|tapped|countersunk|countersink|csk|counterbored|counterbore|cbore|through|thru|plain|drill|drilled|mount|fixing|round|evenly|equally|even|equal|space|hex|socket|cap|head|machine|standard|metric|"
       r"screw|bolt|fastener|small|smooth|threaded|matching|same|corner|button|pan|flat-head|size|diameter|close|normal|clear|free|fit|pilot|wood|lag|anchor)")
NOUN = r"(?:hole|bolt|screw|fastener|thread|stud|anchor|drilling|cap-screw)"
OF_PLATE = r"@material\d+|flat|thin|thick|solid|plain|plywood|mount|base|cover|adapter|backing|end|top|table|bottom|wall|floor|blanking|blank"          # what may stand between "round" and the name of a plate
PARTS = [          # first match in this order wins; (pattern over lemmas, frame, shape words it carries)
    (r"(?:c|g)-clamp|(?:c|g) clamp", "verb:clamp"), (r"(?:round |dowel |clevis |hinge |solid |straight |plain |steel )*(?:pin|dowel|axle|rod)(?= |$)(?! (?:holder|hanger|support|bracket|mount|clamp|clip|stay|standoff|stand-off|end|hook|block|hole|bore))", "shaft"), (r"(?:compression |coil |helical |return )*spring", "verb:spring"), (r"(?:screw jack|screw-jack|jack screw|jackscrew|lead screw jack)", "verb:screw_jack"),
    (r"(?:spur )?gear (?:pair|set)|spur gear|gear", "verb:spur_gear"), (r"(?:pressure vessel|pressure-vessel|pressure tube|pressure chamber|pressure housing|pressure tank)", "verb:pressure_vessel"),
    (r"(?:xy|x-y|two-axis|2 axis|xy-stage) (?:stage|table|gantry)|stage", "verb:stage"), (r"honing (?:guide|jig)|sharpening (?:guide|jig)", "verb:honing_guide"), (r"(?:shaft |parallel |drive )key(?! holder| hook)|key joint|keyed joint|key(?= for)", "verb:shaft_key"),
    (r"pillow[- ]block(?: bearing)?|bearing (?:block|housing|support|mount|pedestal|holder)|shaft (?:support|block)|plummer block|support block", "pillow"),
    (r"(?:motor|stepper|nema)(?: motor)? (?:mount )?(?:mount|bracket|plate|holder)|motor-mount", "motor"),
    (r"(?:mount )?clevis(?: mount| bracket| block)?|yoke", "clevis"),
    (r"(?:u|channel|u-shape|c)[- ]?(?:shape )?(?:bracket|channel)|channel bracket|u-bracket|u-channel", "channel"),
    (r"(?:pipe|rod|tube|cable|hose|pole|conduit|handrail|rail|bar|closet rod|curtain rod|broom|sensor|dowel|tool|flashlight)(?: (?:wall|mount))? (?:holder|hanger|support|bracket|mount|stand-off|standoff|clamp|clip|stay)|pipe-holder", "holder"),
    (r"(?:mount |fix |adapter |adaptor |base |cover |end |backing |back |side |face |connector |connecting |splice |joining |motor |bolt |blanking |leg |flat |interface |wall |rectangular |square |thin |gusset |support |fixture |tooling |tool )*plate|adapter|adaptor|lid|cover|shim|blanking panel|panel|tab|strap", "plate"),
    (r"(?:pipe |blind |shaft )?flange", "flange"), (rf"(?:round |circular |flat |@material\d+ |thin |solid |plain |blank |base |cover |mount )*(?:disc|disk)|(?:round|circular|disc-shape|disk-shape)(?: (?:{OF_PLATE}))* (?:plate|cover|lid|sheet|board|panel|blank|blank panel|table-top|tabletop|top|shelf|seat|piece)|circle(?= (?:of|in|from|cut) )|@material\d+ circle(?= (?:,|[LC]\d))", "disc"), (r"(?:idler |guide |small |track )*(?:wheel|roller|idler)", "disc"),
    (r"(?:round |cylindrical |plain |thread |tapped |male |female |mount |shaft |reducer |reducing |step )*(?:spacer|stand-off|standoff|bushing|sleeve|washer|collar|ferrule|ring)(?: (?:tube|ring|block))?|tube spacer", "spacer"),
    (r"(?:coat |wall |ceiling |utility |bag |tool |bike |plant )*hook|hook", "hook"), (r"(?:wall |locating |tool |coat |mount )*peg|spigot|stub", "peg"),
    (r"(?:crank |lever |bell |control )*(?:lever|crank)(?: arm)?|rocker(?: arm)?", "lever"), (r"(?:torque|swing|pivot|idler|crank|actuator|control|rocker) arm", "lever"), (r"(?:connecting |tie |drag |flat )?link(?: arm| bar| plate)?|connecting rod|conrod|tie[- ]bar|tie[- ]rod|dogbone|dog-bone|linkage", "link"),
    (r"(?:electronics |project |junction |open |open-top )*(?:enclosure|box|case|tray|housing|tub)", "enclosure"), (r"(?:end |tube |pipe |dust )*(?:cap|plug|bung)", "cap"),
    (r"(?:corner |shelf |angle |wall |ceiling |right-angle |right angle |l |l-shape |metal |support |mount |cantilever |steel |90 )*(?:bracket|brace|angle|arm|cleat)|l-bracket|angle-bracket|shelf-bracket|l-shape bracket|angle iron|mount|support|holder|cantilever", "bracket"),
    (r"stepped shaft|shaft", "shaft"), (r"(?:solid |clamp |tie |cross |mount |rack |vial |tube |test |test-tube )*(?:block|blank|bar|slab|rack)|cube", "block"),
    (r"(?<!for a )(?<!for an )(?<!for the )(?<!for )(?:round |plain |straight )*tube(?= .*\b(?:bore|inside|id|hole)\b)", "spacer"),
]
# understood, but one rigid part from the contract's interfaces cannot express it; named so the refusal is plain
NOT_ONE_PART = re.compile(r"\b(?:hinge|assembly|gearbox|mechanism|linkage mechanism|ratchet|latch|snap|snaps|vise|scissor|folding|foldable|adjustable|telescop\w+|swivel\w*|rotating|moving|sliding|quick-release|spring-load\w*)\b")


class Fact(dict):
    """a reduced phrase: {"t": type, ...}; `at` are token indexes, `used` is set by the frame that turns it into geometry"""
    def __init__(self, t, **k):
        super().__init__(t=t, **k)
        self.at, self.used = set(), False

    __getattr__ = dict.get


class Parser:
    def __init__(self, text):
        self.text, self.tok = text, tokenize(text)
        self.atoms = []          # [symbol, token index set]
        self.facts, self.assumed, self.missing, self.unsupported, self.derived = [], [], [], [], []
        units = {t["u"] for t in self.tok if t["k"] == "L" and t["u"]}
        self.default = 25.4 if units and units <= {"in", "inch", "inches", '"', "''", "”", "″", "ins"} else 1.0
        self.no_unit = False
        for i, t in enumerate(self.tok):
            sym = f"{t['k']}{i}" if t["k"] not in "wp" else {"\n": ";", "!": ".", "?": ".", "(": "(", ")": ")"}.get(t["v"], t["v"])
            self.atoms.append([sym, {i}])

    # ---- atoms
    def s(self):
        return " ".join(a[0] for a in self.atoms)

    def span(self, a, b):
        """atom indexes covered by characters a..b of s()"""
        out, c = [], 0
        for i, (sym, _) in enumerate(self.atoms):
            if c >= a and c + len(sym) <= b:
                out.append(i)
            c += len(sym) + 1
        return out

    def rule(self, pattern, fn, keep=(), limit=60, before=False):
        """Rewrite every match. fn(m) -> symbol | Fact | None (drop the phrase) | False (leave it and look further). `keep` names groups whose atoms stay, after the new symbol (or before it). A material word inside another phrase (a steel pipe, a wooden post) is not the part's material."""
        rx, pos = re.compile(rf"(?<![^ ])(?:{pattern})(?![^ ])"), 0
        for _ in range(limit):
            m = rx.search(self.s(), pos)
            if not m:
                return
            r = fn(m)
            if r is False:
                pos = m.start() + 1
                continue
            idx = self.span(m.start(), m.end())
            kept = [i for g in keep if m.group(g) for i in self.span(*m.span(g))]
            toks = set().union(*(self.atoms[i][1] for i in idx if i not in kept)) if idx else set()
            if isinstance(r, Fact):
                r.at |= toks
                for i in idx:
                    f = self.fact_of(self.atoms[i][0])
                    if f is not None and f is not r and i not in kept:
                        r.at |= f.at
                        f.used = f.used or f["t"] == "material" and r["t"] not in ("material", "process")
                if r not in self.facts or not any(r is f for f in self.facts):
                    self.facts.append(r)
                r = next(f"@{f['t']}{n}" for n, f in enumerate(self.facts) if f is r)
            new = [[r or "_", toks]]
            new = [self.atoms[i] for i in kept] + new if before else new + [self.atoms[i] for i in kept]
            self.atoms[idx[0]:idx[-1] + 1] = new
            pos = 0 if r else m.start() + 1

    def fact_of(self, sym):
        m = re.fullmatch(r"@[a-z]+(\d+)", sym)
        return self.facts[int(m[1])] if m else None

    def val(self, sym):
        return self.tok[int(sym[1:])]["v"]

    def ln(self, sym):
        t = self.tok[int(sym[1:])]
        if t["k"] == "L":
            return t["v"]
        self.no_unit = True
        t["as_len"] = True
        return t["v"] * self.default

    def raw(self, toks):
        toks = sorted(toks)
        return re.sub(r"\s+", " ", self.text[self.tok[toks[0]]["a"]:self.tok[toks[-1]]["b"]]).strip() if toks else ""

    def find(self, t, **k):
        return [f for f in self.facts if f["t"] == t and not f.used and all(f.get(a) == b for a, b in k.items())]

    def assume(self, key, value, why):
        if not any(a["key"] == key for a in self.assumed):
            self.assumed.append({"key": key, "value": value, "why": why})

    def ask(self, key, question):
        if not any(a["key"] == key for a in self.missing):
            self.missing.append({"key": key, "question": question})

    def derive(self, key, value, expr, why):
        self.derived.append({"key": key, "value": value, "expr": expr, "why": why})

    def sentence(self, pos):
        """(start, end) characters in s() of the sentence around pos"""
        s = self.s()
        a = max(s.rfind(" . ", 0, pos), s.rfind(" ; ", 0, pos))
        ends = [e for e in (s.find(" . ", pos), s.find(" ; ", pos)) if e >= 0]
        return (a + 3 if a >= 0 else 0), (min(ends) if ends else len(s))


# ================================================================ grammar
def grammar(p):
    R, val, ln = p.rule, p.val, p.ln
    # ---- comparisons
    R(r"(?:no|not|never|n't|don't|doesn't|won't|can't|cannot|shouldn't|mustn't|isn't)(?P<mid>(?: [a-z']+){0,4}?) (?:more|greater|bigger|larger|longer|wider|taller|thicker|heavier|higher|deeper|over|exceed|above)(?: than)?(?= (?:[LCKFTP]\d+|an?\b))", lambda m: "<=", keep=("mid",), before=True)
    R(r"(?:no|not|never|don't|doesn't|won't|can't|cannot|shouldn't)(?P<mid>(?: [a-z']+){0,3}?) (?:less|smaller|thinner|lower|fewer|under|below|shorter|narrower)(?: than)?(?= [LCKFTP]\d+)", lambda m: ">=", keep=("mid",), before=True)
    R(r"(?:at most|less than|lighter than|smaller than|thinner than|shorter than|lower than|up to|max(?:imum)?(?: of)?|upper limit of|(?:stay |keep |kept )?(?:under|below|within)|limit(?:ed)? to)(?= [LCKFTP]\d+)", lambda m: "<=")
    R(r"(?:at least|at a minimum|more than|greater than|minimum(?: of)?|min(?: of)?|in excess of|upward of)(?= [LCKFTP]\d+)", lambda m: ">=")
    R(r"(?P<q>[LKFTP]\d+) (?:or less|or under|at most|max(?:imum)?|tops|or lighter|or smaller|or thinner)", lambda m: "<=", keep=("q",))
    R(r"(?P<q>[LKFTP]\d+) (?:or more|at least|min(?:imum)?|or thicker|or better)", lambda m: ">=", keep=("q",))
    R(r"(?:approximately|approx|about|around|roughly|circa|~|some|nearly|almost|say)(?= [LCKFTP]\d+)", lambda m: Fact("approx"))
    R(rf"(?P<op><=|>=) (?P<a>{LEN}) (?P<w>thick|wide|long|tall|high|deep) (?:and|or|x) (?P<b>{LEN}) (?P<w2>thick|wide|long|tall|high|deep)", lambda m: p.facts.append(Fact("dim", a=ATTR[m["w"]], of=None, op={"<=": "max", ">=": "min"}[m["op"]], v=ln(m["a"]))) or Fact("dim", a=ATTR[m["w2"]], of=None, op={"<=": "max", ">=": "min"}[m["op"]], v=ln(m["b"])))
    R(r"(?:with |has )?(?:no|without(?: any)?|zero) (?:drama|problem|trouble|issue|fuss|sweat|worry|breaking|failing|failure|yielding|snapping|breakage|damage|special tool|tool)", lambda m: None)
    # ---- limits
    OP = r"(?:(?P<op><=|>=) )?"
    R(rf"(?:with |and |has |have |a |an |the |want |need )*{OP}(?:safety[- ]factor|safety-factor|factor of safety|safety margin|sf|fos|fs)(?: (?:of|is|be|=|:|to|should|must|,))*(?: (?:<=|>=|at least))*(?: a)? (?P<v>[CJ]\d+)(?: (?:or better|or more|minimum|min|x|at least|on yield))*",
      lambda m: Fact("limit", key="min_safety_factor", v=val(m["v"])))
    R(r"(?:>= |with |a |an )*(?P<v>C\d+)(?: x|-x| times| -)?(?: a)? (?:safety[- ]factor|factor of safety|safety margin|safety|sf|fos)", lambda m: Fact("limit", key="min_safety_factor", v=val(m["v"])))
    BEND = r"(?:deflection|deflect|sag|sagging|flex|bend|bending|droop|give|movement|move|tip deflection|displacement|flexing)"
    R(rf"(?:(?:it|must|should|that|can|only|and|with|keep|kept|the|a|an|to|tip|end|total|maximum|max|allowable|limit|may|{BEND}|will|n't) )*{BEND}(?: (?:is|be|must|should|of|by|at the (?:end|tip)|at|limited|to|,|:|=|<=|stay|it|the|end|tip|under load|at full load|the load point))* (?P<v>L\d+)(?: (?:at the (?:end|tip|load point|load)|under (?:that|the|this|full) load|under load|at the load|total|of sag))*",
      lambda m: Fact("limit", key="max_deflection_mm", v=ln(m["v"])))
    R(rf"<=(?P<mid>(?: [a-z']+){{0,3}}?) (?P<v>L\d+)(?: (?:of|total|maximum|max|tip|end|vertical))* {BEND}(?: (?:at the (?:end|tip|load)|under (?:the |that |this )?(?:full )?load))*", lambda m: Fact("limit", key="max_deflection_mm", v=ln(m["v"])))
    R(r"(?:(?:it|must|should|can|needs?|to|the|part|whole|and|total|ideally|finished|has|have|n't) )*(?:weigh|weighing|weight|mass|lighter|keep it|keep the weight|keep weight|keep the mass|keep mass|kept)(?: (?:is|be|must|should|of|,|:|in at|in|to|it|total|limit|down|the|whole|thing|part|come|budget))* (?:<= )+(?P<v>K\d+)(?: (?:total|in weight|all in|limit|overall))*", lambda m: Fact("limit", key="max_mass_g", v=val(m["v"])))
    R(r"<= (?P<v>K\d+) (?:total|in weight|in mass|all in|weight|mass|limit)|(?:mass|weight) (?:limit|budget|cap)(?: (?:of|is|:))* (?P<w>K\d+)", lambda m: Fact("limit", key="max_mass_g", v=val(m["v"] or m["w"])))
    R(r"(?P<a>.*?)(?<![^ ])<= (?P<v>K\d+)", lambda m: Fact("limit", key="max_mass_g", v=val(m["v"])) if not re.search(r"(?:hold|carry|support|take|bear|withstand|load|handle|hang|rated|for|resist|lift|with)[^.;,]*$", m["a"]) and "@" not in m["a"][-30:] else False, keep=("a",))
    # ---- process, finish, quantity
    for rx, pr in ((r"(?:to be |it will be |will be |i'll |i will |we'll |is |be |can be |going to be |for )?(?:laser[- ]?cut|laser|laser-cut|lasercut)(?: (?:part|from|cut))?", "laser"),
                   (r"(?:to be |will be |is |i'll |i will |going to be |gonna be |can be )*(?:3d(?:[- ]print(?:ed|ing|er|able)?| - printed)?|fdm|fff|printed|3d-printed|print(?! bed))(?: (?:part|on my|it|on a|printer|print|in))*(?<!in)(?<!on a)(?<!on my)", "fdm"),
                   (r"(?:to be |will be |is |can be )*(?:cnc(?:[- ](?:machined|milled|cut|mill|part))?|cnc-machined|machined|milled|turned(?! down| to)|lathe|machine it|mill it|billet)", "cnc"),
                   (r"(?:bent |folded |press-brake |a )*(?:sheet[- ]metal|sheetmetal|bent|folded|sheet(?= ,| \.|$))(?: part)?", "sheet")):
        R(rx, lambda m, pr=pr: Fact("process", v=pr))
    R(r"(?:(?:made |cut |bent |folded )?(?:from |out of |of |in )(?:a )?)?(?:@material\d+ )?angle (?:iron|bar|section)", lambda m: p.fact_of(re.search(r"@material\d+", m[0])[0]) if "@material" in m[0] else None)          # what it starts from
    R(r"(?:finish(?:ed)? (?:in |is )?)?(?:hard |clear |black |powder |white |matte |red |silver |gray )*(?:anodi[sz]ed?|anodi[sz]ing|powder[- ]coat(?:ed)?|painted|brushed|polished|galvani[sz]ed|zinc plated|zinc-plated|plated|black(?: oxide)?|white|passivated|bead[- ]blasted|deburred?|deburr|raw finish)(?: (?:finish|edge|all edge))*", lambda m: Fact("context", key="finish", why="surface finish is recorded only, no rule uses it"))
    R(r"(?:i need |need |make |give me |want |order |quantity |qty )(?:a set of |of |: )*(?P<n>C\d+)(?= (?:of (?:them|these|those)|identical|off|copies|x )| (?:[a-z-]+ ){0,3}?(?:bracket|plate|spacer|washer|standoff|stand-off|bushing|link|hook)s? )(?: (?:of (?:them|these|those)|identical|off|copies|piece))*", lambda m: Fact("context", key="quantity", value=val(m["n"]), why="one part is designed; make this many") if val(m["n"]) > 1 else None)
    R(r"(?:i need |need |make |qty |quantity |x )*(?P<n>C\d+)(?: off| copies| of (?:them|these|those)| piece| identical)", lambda m: Fact("context", key="quantity", value=val(m["n"]), why="one part is designed; make this many"))
    R(r"(?P<m>M\d+)", lambda m: Fact("material", v=p.tok[int(m["m"][1:])]["v"], word=p.tok[int(m["m"][1:])]["raw"], short=p.tok[int(m["m"][1:])]["u"]))
    R(r"(?P<m>@material\d+) sheet|(?:in |from |of |out of |made (?:from|of|in) )(?P<n>@material\d+)", lambda m: p.fact_of(m["m"] or m["n"]))
    R(r"(?P<n>N\d+)(?: (?:stepper|motor|size|frame|standard|servo))*", lambda m: Fact("nema", size=p.tok[int(m["n"][1:])]["v"]))
    _parts(p)
    R(rf"(?:a |an |the |C\d+ )*(?P<a>{LEN}) x (?P<b>{LEN})(?: (?:aluminum|t-slot|@material\d+))* (?P<w>extrusion|profile|t-slot)", lambda m: p.facts.append(Fact("mount", side="wall", word="extrusion")) or Fact("context", key="fixed_to", value=[ln(m["a"]), ln(m["b"])], why="the profile it bolts to; the holes are not checked against its slots"))
    for m in re.finditer(rf"@material\d+(?= (?:{'|'.join(sorted(OBJECTS | ROUND | WALL | CEIL | FLOOR | {'screw', 'bolt', 'nut'}, key=len, reverse=True))})(?= |$))", p.s()):          # glass vials, wood screws, a steel post: what the other thing is made of
        p.fact_of(m[0]).used = True
    R(r"(?:(?:with|a|an|the|in|on) )*(?P<a>C\d+) (?:x|by) (?P<b>C\d+) (?:grid|array|matrix)(?= (?:of|with)? ?(?:[SCL]\d+ (?!spac|pitch|apart)|tapped|clearance|hole))(?: (?:of|with))?", lambda m: Fact("gridn", nu=int(val(m["a"])), nv=int(val(m["b"]))))
    # ---- hole spacing
    CEN = r"(?:between (?:the )?(?:hole |bolt |screw )?center|center to center|center-to-center|on center|c-c|c/c|ctc|hole center|center distance|center(?! (?:bore|hole|@|drill)))"
    FR = r"(?! (?:from|in from|off|inside|above|below|out|x|by)(?= ))"
    R(rf"(?P<v>{LEN})(?: diameter)? (?:bolt circle|bolt-circle|bcd|pcd|p\.c\.d|pitch circle|hole circle|circle(?= |$))(?: diameter)?|(?:bolt circle|bolt-circle|bcd|pcd|pitch circle|hole circle)(?: (?:diameter|of|is|=|:|at))* (?P<w>{LEN})", lambda m: Fact("pat", k="bcd", d=ln(m["v"] or m["w"]), expr=None))
    R(rf"(?:(?:on|in|at|with|arranged|as|a|an|the) )*(?P<a>C\d+) (?:x|by) (?P<b>C\d+) (?:grid|array|matrix)(?: (?:with|at|of|on|,|a|and))* (?P<v>{LEN})(?: (?:spacing|pitch|apart|center|between center))*", lambda m: Fact("pat", k="grid", nu=int(val(m["a"])), nv=int(val(m["b"])), d=ln(m["v"])))
    R(rf"(?:(?:on|in|at|with|to) )*(?:an? |the )?(?:standard |rectangular |square |bolt |hole |mount )*(?P<a>{LEN}) (?:x|by) (?P<b>{LEN}) (?:(?:square|rectangular|rectangle|bolt|hole|mount|spacing|screw|grid|on) )*(?:pattern|grid|center|spacing|pitch|apart|layout|rectangle|hole pattern|{CEN})(?: square)?", lambda m: False if re.match("hole|bolt|screw", m[0]) and re.search(r"[LCSU]\d+(?: [a-z-]+)? $", m.string[:m.start()]) else Fact("pat", k="rect", a=ln(m["a"]), b=ln(m["b"])))
    R(rf"(?:pattern|spacing|pitch|center|grid)(?: (?:of|is|:|at|=|are))* (?P<a>{LEN}) (?:x|by) (?P<b>{LEN})", lambda m: Fact("pat", k="rect", a=ln(m["a"]), b=ln(m["b"])))
    R(rf"(?:(?:on|in|at|with) )*(?:an? |the )?(?:standard )?(?P<a>{LEN}) (?:square (?:bolt |hole |mount )?(?:pattern|spacing|grid)|(?:bolt |hole |mount )?square(?= (?:\.|,|;|and|with|pattern|for|on)|$)(?! plate| block)|square center|square)(?! (?:plate|block|base|tube|,? ?{LEN} thick))", lambda m: False if not re.search(rf"(?:hole|bolt|screw|S\d+|clearance|tapped)[^.;]*$", m.string[:m.start()]) else Fact("pat", k="rect", a=ln(m["a"]), b=ln(m["a"])))
    R(rf"(?:on|in|at) (?:an? )?square (?:pattern )?(?:of |with )?(?P<a>{LEN})(?: (?:side|apart|spacing|pitch|center|on a side))*", lambda m: Fact("pat", k="rect", a=ln(m["a"]), b=ln(m["a"])))
    R(rf"(?:(?:set|space|spaced|placed|at|with|a|an|on|are|is|and|,|hole|bolt|screw|the|them|center|to|sit) )*?(?P<v>{LEN}) (?:(?:hole |bolt |screw |vertical |horizontal )?(?:apart|spacing|pitch|{CEN})(?: apart)?)(?: (?P<o>vertically|horizontally|vertical|horizontal|side by side|one above the other))?",
      lambda m: False if re.match("hole|bolt|screw", m[0]) and re.search(r"[LCSU]\d+(?: [a-z-]+)? $", m.string[:m.start()]) else Fact("pat", k="pair", d=ln(m["v"]), o=("v" if re.search(r"vertical|above", m[0]) else "h" if re.search(r"horizontal|side by side", m[0]) else None)))
    R(rf"(?:(?:hole|bolt|screw|center|the|a) )*(?:spacing|space|pitch|center distance|center-to-center|center to center|spaced|center|between center|distance between (?:the )?(?:hole |bolt |pin )?center|distance)(?: (?:of|is|at|:|=|by|distance|every|between))* (?P<v>{LEN}){FR}(?: (?:apart|between (?:the )?(?:hole|center)|center to center))?", lambda m: Fact("pat", k="pair", d=ln(m["v"]), o=None))
    R(rf"(?P<v>{LEN}) between (?:the )?(?:C\d+ )?(?:hole|bore|pin|eye|bolt|screw|them)(?: hole)?|(?:hole|bore|pin|eye)? ?(?P<w>{LEN}) (?:center(?! (?:bore|hole|drill)))", lambda m: Fact("pat", k="pair", d=ln(m["v"] or m["w"]), o=None))
    R(r"(?:(?:with|a|seat|pocket|bore|hole|for|to|hold|fit|an?|the|one|C\d+|press-fit|take|accept|standard) )*(?P<b>B\d+) (?:ball |deep groove )*bearing(?: \( (?P<d>L\d+) (?:od|diameter|outside diameter) , (?P<w>L\d+) (?:wide|thick|deep|width) \))?(?P<side>(?: (?:pressed|press|set|push|pushed|fit|in|into|from|one|side|on|the|end))*)", lambda m: Fact("bearing", code=p.tok[int(m["b"][1:])]["v"], od=m["d"] and ln(m["d"]), w=m["w"] and ln(m["w"]), side=bool(m["side"])))
    # ---- thing held, before holes so "hole for a 20 mm shaft" is a bore
    ROUNDS = "|".join(sorted(ROUND, key=len, reverse=True))
    HOLDV = r"(?:hold|holding|carry|support|grip|clamp|take|fit|fitting|accept|clear|clearing|pass|receive|house|slide over|slide on|slide onto|go over|goe over|go around|goe around|slip over|slip on|slip onto|pass through|run on|run through|hang|secure|mount|for|over|around|on|onto|locate)"
    BOREV = r"(?:(?:(?:through |clearance |center |central |round |press[- ]fit |blind |smooth |plain )*(?:hole|bore|eye|pocket|seat|socket)) (?:for|to|that|of|sized|in it|will|on)(?: (?:fit|suit|take|accept|pass|hold|for|clear|a|the|receive|let))*)"
    R(rf"(?:(?:hold|for|take|to|of|store|fit) )*(?P<n>C\d+) (?:@material\d+ )?(?:{ROUNDS}|{'|'.join(sorted(OBJECTS, key=len, reverse=True))})(?: (?:,|of|that are|each|with|\())* (?P<d>{LEN}) (?:diameter|od|round|across)(?: each| \))*", lambda m: Fact("holes", n=int(val(m["n"])), d=ln(m["d"]) + 0.5, held=ln(m["d"]), tap=False, csk=False, cbore=False) if val(m["n"]) > 1 and p.frame in ("block", "plate", "enclosure") else False)
    R(rf"(?:(?:{BOREV}|to|that|which|can|will|it|{HOLDV}) )*(?:{HOLDV}|{BOREV})(?: (?:an?|the|my|our|some|one|single|horizontal|vertical|C\d+|standard|steel|round|@material\d+))* (?P<d>{LEN})(?: (?P<x>od|diameter|outside diameter|outer diameter|round|steel|@material\d+|wood|wooden|linear|threaded|smooth|drive|closet|curtain|pivot|scaffold|water|gas|hardened|ground|clevis|pvc|copper|horizontal|vertical))* (?P<w>{ROUNDS})(?: (?P<fit>H\d+))?",
      lambda m: _bore(p, m))
    R(rf"(?P<h>an? )?(?P<d>{LEN}) (?P<x>(?:(?:od|diameter|round|steel|@material\d+|wooden|drive|clevis|pivot|smooth|scaffold|hardened|linear|horizontal|vertical) )*)(?P<w>{ROUNDS})(?: hole| bore)?(?= |$)(?! (?:cap|plug|diameter))(?: (?P<fit>H\d+))?", lambda m: _bore(p, m))
    R(rf"(?:an? |the |for |my )*(?P<w>{ROUNDS}) (?:that |which )?(?:is |of |has |with |diameter |od |a |, |\( |outer |outside |: )*(?P<d>{LEN})(?:(?: (?:in )?(?:diameter|od|round))(?: \))?(?= |$)|(?: \))?(?! (?:x|by|long|thick|wide|tall|high|deep|from|off|above|below|out|apart|away|center|spacing|between|in|hole|bore|@)))", lambda m: _bore(p, m))
    # ---- hole groups
    SZ = r"(?P<{0}>[SU]\d+|L\d+)"
    R(rf"(?:(?P<n>C\d+|a|an|single)(?: (?:x|off))? )?(?P<a1>(?:{ADJ} )*)(?P<no>{NOUN})(?P<mid>(?: (?:\(|for|to|suit|take|fit|accept|with|,|of|size|sized|at|is|are|:|diameter|that|all|clear|clearing)){{0,4}}) (?:(?:a|an|the|C\d+|{ADJ}) )*{SZ.format('s1')}(?P<a2>(?: (?:{ADJ}|{NOUN}|clearance|in diameter))*)(?: \))?(?! (?:x|by|from|thick|long|wide|deep|tall|high|off))(?P<thru> (?:through|thru)(?: all)?)?", lambda m: False if re.search(rf"(?:[SU]\d+|L\d+)(?: -)?(?: (?:{ADJ}|center|central|middle))* $", m.string[:m.start()]) or "," in m["mid"] and m["s1"][0] == "L" and re.search(rf"^ (?:thick|diameter|od|wide|long|tall|high|deep|plate|sheet|@material|radius|reach|arm|out|x|by)", m.string[m.end():]) else _holes(p, m))
    R(rf"(?:(?P<each>each|every) (?:with |has )?)?(?:(?P<n>C\d+|a|an|single)(?: (?:x|off|no|nos))? )?(?P<a1>(?:{ADJ} )*){SZ.format('s1')}(?: -)?(?P<a2>(?: {ADJ})*) (?P<no>{NOUN}|clearance|tapped|countersunk)(?: (?:hole|bolt|screw))*(?P<tail>(?: (?:\(|for|to|suit|take|fit|accept|with|,|of)){{1,3}} (?:(?:a|an|the|C\d+|{ADJ}) )*(?P<s2>[SU]\d+)(?: (?:{ADJ}|{NOUN}|clearance))*(?: \))?| \( (?P<s3>L\d+)(?: (?:{ADJ}|{NOUN}|clearance))* \)| (?:for|to fit|to take|to suit) (?:(?:a|an|the|{ADJ}) )*(?P<s4>L\d+) (?:{ADJ} )*(?:bolt|screw|stud))?(?P<thru> (?:(?:drilled |all the way |going )?(?:through|thru)(?: (?:all|it|the (?:plate|part|block)))?))?", lambda m: _holes(p, m))
    R(rf"(?:(?P<n>C\d+)(?: (?:x|off))? )(?P<a1>(?:{ADJ} )*)(?P<s1>[SU]\d+)(?P<a2>(?: {ADJ})*)|(?P<s2>S\d+)(?= (?:\.|,|;|\)|on|@pat\d+|at|into|to)|$)", lambda m: _holes(p, m))
    R(rf"(?:(?P<n>C\d+)(?: (?:x|off))? |(?P<one>an?|single|another) |(?P<un>the |its |with |by )?)(?P<a1>(?:{ADJ} |@material\d+ )*)(?P<no>{NOUN})(?! (?:circle|pattern))(?P<a2>(?: (?:clearance|through|countersunk|tapped))*)", lambda m: _holes(p, m) if m["n"] or m["one"] else False)
    R(r"(?P<a>@holes\d+) (?::|=|x) (?P<n>C\d+)(?= (?:;|,|\.)|$)", lambda m: p.fact_of(m["a"]).update(n=int(val(m["n"]))) or p.fact_of(m["a"]) if not p.fact_of(m["a"]).n else False)
    R(r"(?P<a>@holes\d+) (?:\( |, |with |using |and )?(?P<b>@holes\d+)(?: \))?", lambda m: _merge(p, m))
    # ---- pockets
    PK = r"(?:pocket|recess|blind hole|blind bore)"
    R(rf"(?:(?:with|and|has|a|an|the|one|single|round|circular) )*(?P<d>{LEN})(?: (?:diameter|round|circular|wide))* {PK}(?: (?:,|that is|is|and|\(|to))* (?P<h>{LEN})(?: (?:deep|depth))(?: \))?|(?:(?:with|and|has|a|an|the|one|single) )*(?:round|circular) {PK}(?: (?:,|of|with|that is|is))* (?P<d2>{LEN})(?: (?:diameter|across|wide|,|and|x|by))* (?P<h2>{LEN}) (?:deep|depth)", lambda m: Fact("bore", d=ln(m["d"] or m["d2"]), what="pocket", own=True, blind=True, depth=ln(m["h"] or m["h2"])))
    R(rf"(?:(?:with|and|has|a|an|the|one|single|rectangular) )*(?:(?P<a>{LEN}) (?:x|by) (?P<b>{LEN})(?: rectangular)? {PK}(?: (?:,|that is|is|and|to))*|{PK}(?: (?:,|of|that is|is))* (?P<a2>{LEN}) (?:x|by) (?P<b2>{LEN})(?: (?:,|and|x|by))*) (?P<h>{LEN})(?: (?:deep|depth))?", lambda m: Fact("window", a=ln(m["a"] or m["a2"]), b=ln(m["b"] or m["b2"]), depth=ln(m["h"])))
    # ---- bores named as such
    R(rf"(?:(?:and|with|has|a|an|the|single|one|through|center|central|inner|precision|reamed|clearance|round|smooth|C\d+) )*?(?P<d>{LEN})(?P<x>(?: (?:diameter|round|through|center|central|pivot|reamed|inner|inside|clearance|pin|press-fit))*) (?P<w>bore|eye|id|i\.d|inside diameter|inner diameter|hole)(?: (?P<fit>H\d+))?(?P<thru>(?: (?:all the way through|all the way|straight through|through|thru|drilled through|down the (?:center|middle)|through the (?:center|middle)|right through|through the rest))*)", lambda m: _bore(p, m, word="hole"))
    R(rf"(?:(?:and|with|has|a|an|the|single|one|through|center|central|inner|pivot) )*(?P<w>bore|id|i\.d|inside diameter|inner diameter|center hole|eye)(?: (?:diameter|of|is|=|:|to|at))* (?P<d>{LEN})(?: (?P<fit>H\d+))?(?P<thru>(?: (?:through|thru))?)(?! (?:thick|long|wide|deep))", lambda m: _bore(p, m, word="hole"))
    R(r"(?P<b>@bore\d+)(?: ,)?(?: (?:reamed|with|to|a|an|in|at|fit|for))* (?P<h>H\d+)(?: fit| tolerance| bore| reamed)*", lambda m: _fit(p, m))
    R(r"(?:, |\( )?(?P<h>H\d+)(?: fit| tolerance)?(?: \))?", lambda m: _fit_near(p, m))
    R(r"(?P<b>@bore\d+) (?:(?:with|as|a|an|in|\(|,|is) )*(?P<k>press[- ]fit|sliding fit|slip fit|slide fit|running fit|clearance fit|loose fit|close fit|interference fit|clearance|snug fit)(?: \))?", lambda m: p.fact_of(m["b"]).update(fit="press" if re.match("press|interf", m["k"]) else "clearance") or p.fact_of(m["b"]))
    # ---- slots, cutouts, edges
    R(rf"(?:(?P<n>C\d+) )?(?:a |an |vent |through |mount |long |curved |straight |elongated |adjustment |radial |through )*slot (?P<w>{LEN}) wide(?: and| ,| by| x)? (?P<l>{LEN}) long(?: each)?|(?:(?P<n2>C\d+) |a |an )(?P<w2>{LEN}) wide(?: and| ,| by| x)? (?P<l2>{LEN}) long (?:straight |through |radial )*slot|(?:(?P<n3>C\d+) )(?P<w3>{LEN}) wide (?:straight |through |radial )*slot(?: ,)? (?P<l3>{LEN}) long(?: each)?",
      lambda m: False if "curved" in m[0] else Fact("slot", n=int(val(m["n"] or m["n2"] or m["n3"])) if m["n"] or m["n2"] or m["n3"] else 1, w=ln(m["w"] or m["w2"] or m["w3"]), l=ln(m["l"] or m["l2"] or m["l3"]), way="out" if "radial" in m[0] else None))
    R(rf"(?P<n>C\d+) (?:straight |through |radial |mount )*slot (?P<k>(?:(?:equally|evenly|spaced|space|arranged|placed|around|round|on|in|a|an|the|at) )*@pat\d+)(?: ,| ,? each)* (?P<w>{LEN}) wide(?: and| ,| by| x)? (?P<l>{LEN}) long(?: each)?", lambda m: Fact("slot", n=int(val(m["n"])), w=ln(m["w"]), l=ln(m["l"]), way="out" if "radial" in m[0] else None), keep=("k",))
    R(rf"(?:(?P<n>C\d+) )?(?:a |an |vent |through |mount |long |elongated |adjustment |cable )*(?:(?P<a>{LEN}) (?:x|by) (?P<b>{LEN}) )(?:vent |mount |long |elongated |adjustment )*slot", lambda m: Fact("slot", n=int(val(m["n"])) if m["n"] else 1, w=min(ln(m["a"]), ln(m["b"])), l=max(ln(m["a"]), ln(m["b"]))))
    R(rf"(?:(?P<n>C\d+) )?(?:a |an |vent |through |mount |elongated )*slot(?: (?:each|of|,|\(|that is|is|are|measuring))* (?P<a>{LEN})(?: wide| long)? (?:x|by|and) (?P<b>{LEN})(?: wide| long)?(?: each)?(?: \))?", lambda m: Fact("slot", n=int(val(m["n"])) if m["n"] else 1, w=min(ln(m["a"]), ln(m["b"])), l=max(ln(m["a"]), ln(m["b"]))))
    R(rf"(?:a |an )?(?P<w>{LEN}) wide slot(?: ,)? (?P<l>{LEN}) long|(?:a |an )?slot (?P<w2>{LEN}) wide(?: and| ,)? (?P<l2>{LEN}) long", lambda m: Fact("slot", n=1, w=ln(m["w"] or m["w2"]), l=ln(m["l"] or m["l2"])))
    R(rf"(?:C\d+ |a |an )?(?:rectangular |square )?(?:window|cutout|cut-out|opening)(?: (?:of|,|is|measuring|that is))* (?P<a>{LEN}) (?:x|by) (?P<b>{LEN})|(?:a |an )?(?P<c>{LEN}) (?:x|by) (?P<d>{LEN}) (?:rectangular |square )?(?:window|cutout|cut-out|opening)", lambda m: Fact("window", a=ln(m["a"] or m["c"]), b=ln(m["b"] or m["d"])))
    R(rf"(?:with |and |has |a |an |one )*(?P<a>{LEN}) square (?:through |center |central )*(?:hole|opening|cutout|cut-out|window)|(?:with |and |has |a |an |one )*square (?:through |center |central )*(?:hole|opening|cutout|cut-out|window)(?: (?:of|,|is|measuring))* (?P<b>{LEN})(?: (?:across|wide|on a side|a side|side))?(?! (?:x|by) )", lambda m: Fact("window", a=ln(m["a"] or m["b"]), b=ln(m["a"] or m["b"])))
    CR = r"(?:corner radius|corner-radius|radiused corner|round corner|corner round|radius corner|corner radiused|radius on (?:the |all |each )?(?:C\d+ |outside |outer )*corner|round(?:ed)? the corner)"
    R(rf"(?:(?:with|and|a|an|the|all|C\d+) )*(?:(?P<a>{LEN})(?: radius)? {CR}|{CR}(?: (?:of|to|at|=|:|with|a|is|r|radius|,))* (?P<b>{LEN})(?: radius)?(?! (?:x|by) [LC]\d)|r (?P<c>{LEN}) corner|corner r (?P<d>{LEN}))", lambda m: Fact("feature", kind="corner_radius", v=ln(m["a"] or m["b"] or m["c"] or m["d"])))
    INS = r"(?: (?:in|on|at|to|along|around|for) (?:the |all |each |every |its )?(?:inside |inner |internal |outside |outer |top |sharp |exposed )*(?:corner|edge|bend))"
    R(rf"(?:(?:with|and|a|an|the|all|add|put) )*(?:(?P<a>{LEN})(?: radius| inside| internal)* (?P<k>fillet|chamfer)|(?P<k2>fillet|chamfer)(?: (?:of|to|at|with|a|all|:|=|the|edge|inside|corner|radius))* (?P<b>{LEN})(?! (?:x|by) [LC]\d))(?: radius)?{INS}?", lambda m: Fact("feature", kind=m["k"] or m["k2"], v=ln(m["a"] or m["b"])))
    R(rf"(?:(?:with|and|a|an|the|all|outside|inside) )*(?:fillet|chamfer|round corner|round|break|ease)(?: (?:the|all|sharp|outside|inside|inner|outer))* (?:corner|edge)|(?:with|and|has) (?:fillet|round corner)", lambda m: Fact("feature", kind="corner_radius" if "corner" in m[0] and "fillet" not in m[0] else "chamfer" if re.search("chamfer|break", m[0]) else "fillet", v=None))
    R(rf"(?:(?:with|and|a|an|the|C\d+|add|diagonal|triangular|stiffening|side|has) )*(?:gusset(?! plate)|rib|stiffener|web)(?= |$)(?! (?:plate|bracket))(?: (?P<t>{LEN}) thick)?", lambda m: Fact("feature", kind="rib", v=ln(m["t"]) if m["t"] else None))
    # ---- outer size
    R(rf"(?:(?:must|should|to|it|needs?|has|have|that|can|the|whole|thing|part|everything|n't|all) )*(?:fit|fits|stay|be|keep|within|envelope|inside|smaller)(?: (?:in|inside|within|a|an|the|envelope|of|be|is|it))* (?:<= )?(?P<a>{LEN}) (?:x|by) (?P<b>{LEN})(?: (?:x|by) (?P<c>{LEN}))?(?: (?:envelope|box|space|volume|footprint|area|overall))*|<= (?P<a2>{LEN}) (?:x|by) (?P<b2>{LEN})(?: (?:x|by) (?P<c2>{LEN}))?(?: (?:overall|envelope|in size|footprint))*", lambda m: Fact("box", op="max", v=[ln(x) for x in (m["a"] or m["a2"], m["b"] or m["b2"], m["c"] or m["c2"]) if x]) if re.search("<=|within|inside|envelope|in an?", m[0]) else False)
    DIMW = r"(?: (?:wide|long|thick|tall|high|deep|width|length|height|od|id|diameter))?"
    R(rf"(?:(?P<sq>square) )?(?P<pre>(?:(?:internal|inner|inside|outer|outside|external|interior|overall) (?:dimension |size |space )?(?:of |is |: )?)?)(?P<a>{LEN})(?P<aw>{DIMW}) (?:x|by) (?P<b>{LEN})(?P<bw>{DIMW})(?: (?:x|by) (?P<c>{LEN})(?P<cw>{DIMW}))?(?: (?:x|by) (?P<d>{LEN})(?P<dw>{DIMW}))?(?P<post>(?: (?:internal(?:ly)?|inner|inside|interior|outside|external(?:ly)?|outer|overall|in size|footprint))*)", lambda m: _box(p, m))
    R(rf"(?P<a>{LEN})(?: -)? square|square(?: ,)? (?P<b>{LEN})(?: (?:on a side|side|a side|per side))?|(?P<c>{LEN}) (?:on a side|per side)", lambda m: Fact("box", op="eq", v=[ln(m["a"] or m["b"] or m["c"])] * 2, square=True))
    _dims(p)
    if p.frame in ("link", "lever"):
        _ends(p)
    _distances(p)
    _mounts(p)
    _loads(p)
    _places(p)
    _negatives(p)


ATTR = {"thick": "thickness", "thickness": "thickness", "wide": "width", "width": "width", "long": "length", "length": "length", "tall": "height", "high": "height", "height": "height", "deep": "depth", "depth": "depth", "diameter": "diameter",
        "od": "od", "o.d": "od", "outside": "od", "outside diameter": "od", "outer diameter": "od", "radius": "radius", "center height": "center_height", "shaft height": "center_height", "reach": "reach", "projection": "reach", "overhang": "reach", "stick out": "reach", "gap": "gap", "opening": "gap",
        "wall thickness": "wall", "wall": "wall", "gauge": "thickness", "in diameter": "diameter", "across": "width", "across flat": "flats"}
COMP = {"plate": "plate", "leg": "leg", "side": "leg", "flange": "leg", "arm": "arm", "base": "base", "back": "plate", "backplate": "plate", "ear": "ear", "cheek": "ear", "lug": "ear", "wall": "wall", "shelf": "arm", "foot": "base", "floor": "floor", "bottom": "floor", "lip": "lip", "web": "web", "barrel": "barrel", "gap": "gap",
        "opening": "gap", "slot": "gap", "head": "head", "lid": "plate", "disc": "plate", "washer": "plate", "flat": "plate", "part": None, "bracket": None, "body": None, "sheet": "plate", "material": "plate", "stock": "plate"}


def _dims(p):
    R, ln = p.rule, p.ln
    if p.frame in ("bracket", "hook"):          # an edge turned up at the end, which keeps things from sliding off
        LIP = r"(?:(?:front |end )?(?:lip|upstand|upturn|turn-up|hook)|(?:raised|upturned|turned-up|turned up) (?:end|edge|tip|front|lip))"
        R(rf"(?:(?:with|and|has|have|a|an|the|plus|its|small|low|it|that|is) )*(?:(?P<v>{LEN})(?: -)?(?: (?:high|tall|deep|upturned|raised|front|end|upward))* {LIP}|{LIP}(?: (?:of|is|that is|height|high|,|:|at|=|be))* (?P<w>{LEN})(?! (?:x|by|from|apart|out|wide|long|thick))(?: (?:high|tall|deep|up|in height))*|(?<!no )(?<!without )(?:with|and|plus) (?:a |an |the )*(?:small |low |upturned |raised |front |end )*{LIP})"
          r"(?: (?:at|on|along|to) (?:the |its )?(?:very |front |free |far |outer )*(?:end|front|tip|edge|lip))?(?= |$)", lambda m: Fact("lip", v=ln(m["v"] or m["w"]) if m["v"] or m["w"] else None))
    if p.frame == "bracket":          # "wall leg 60 mm tall": how high the part that lies on the wall is
        R(rf"(?:(?:the|a|with|and|its|has) )*(?:wall|back|vertical|upright|screw|mount|fix) (?:leg|plate|side|flange)(?: (?:is|of|,|:|be|height|at))* (?P<v>{LEN})(?: (?:tall|high|long|in height))*(?! (?:x|by|thick|wide|from|off|apart|deep))|(?P<w>{LEN})(?: -)? (?:tall |high |long )?(?:wall|back|vertical|upright) (?:leg|flange|side)", lambda m: Fact("dim", a="height", of=None, op="eq", v=ln(m["v"] or m["w"])))
    R(rf"(?:stick|sticking|extend|extending|project|projecting|protrude|protruding|reach|reaching|stand|standing)(?: (?:out|by))* (?P<v>{LEN})(?: (?:straight|out|horizontally|from|off|of|away|the|a))*(?: (?:wall @part\d+|wall plate|back plate|wall|face))?", lambda m: Fact("dim", a="reach", of=None, op="eq", v=ln(m["v"])))
    R(rf"(?:(?:and|is|,|then) )*(?:turned|stepped|step|reduced|necked|machined)(?: (?:down|to))+ (?P<d>{LEN})(?: diameter)?(?: (?:for|over|on|along|the|last|first|final|at))* (?P<l>{LEN})(?: long)?(?P<b>(?: (?:on|at|of|from))* (?:each|both|one|either)(?: of)? end)", lambda m: Fact("step", d=ln(m["d"]), l=ln(m["l"]), both="one" not in m["b"]))
    A = "|".join(sorted((re.escape(a) for a in ATTR), key=len, reverse=True))
    C = "|".join(COMP)
    OP = r"(?:(?P<op><=|>=) )?"

    def fact(m, attr, of=None):
        gd = m.groupdict()
        of = COMP.get(of or gd.get("of"), None)
        op = {"<=": "max", ">=": "min", None: "eq"}[gd.get("op") or ("<=" if "<=" in m[0] else ">=" if ">=" in m[0] else None)]
        a = ATTR.get(attr, attr)
        if a == "wall" or of == "wall" and a == "thickness":
            a, of = "thickness", "wall"
        return Fact("dim", a=a, of=of, op=op, v=ln(gd["v"]), word=m[0])
    R(rf"(?:with |a |an |the )*(?P<v>{LEN}) (?:wide |width )?(?:inside|internal|internally|inner)(?: width| wide)?(?= |$)|(?:inside|internal|inner) (?:width|gap)(?: (?:of|is|:))* (?P<w>{LEN})", lambda m: Fact("dim", a="gap", of=None, op="eq", v=ln(m["v"] or m["w"])) if p.frame in ("channel", "clevis") else False)
    R(rf"(?:a |an |the )*(?P<v>{LEN}) (?P<of>peg|pin|post|dowel|spigot)(?= |$)(?! (?:hole|bore))", lambda m: Fact("dim", a="diameter", of=None, op="eq", v=ln(m["v"])) if p.frame == "peg" else False)
    R(rf"(?:each |both |the )*(?P<of>ear|cheek|leg|arm|base|plate|web|flange|lip|floor|bottom|back)(?: (?:is|are|be|must|should|:|to|of))* {OP}(?P<v>{LEN})(?: -)? (?P<at>{A})(?! (?:@|plate|base|arm|ear|leg))", lambda m: False if re.search(r"L\d+ $", m.string[:m.start()]) else fact(m, m["at"]))
    R(rf"{OP}(?P<v>{LEN})(?: -)? (?:wall thickness|(?:thick )?(?:side |outer )?wall)(?= |$)(?! (?:bracket|mount|plate|hook|peg))|(?<!to )(?<!the )(?<!a )(?<!into )(?<!from )(?<!off )(?:wall thickness|wall(?: (?:are|is|should be|must be|to be|all))*)(?: (?:of|is|:|at|=|should be|must be))* (?P<op2><=|>=)? ?(?P<w>{LEN})(?: thick)?(?! (?:out|from|off|away|below))",
      lambda m: Fact("dim", a="thickness", of="wall", op={"<=": "max", ">=": "min", None: "eq"}[m["op"] or m["op2"]], v=ln(m["v"] or m["w"])))
    R(rf"(?:each |both |the )*(?P<of>leg|arm)(?: (?:is|are|of|:|length))* (?P<v>L\d+)(?: each| long)*(?! (?:x|by|thick|wide|from|off|apart))", lambda m: fact(m, "length"))
    R(rf"(?:a |an |the )*{OP}(?P<v>{LEN})(?: -)? (?P<at>thick|wide|long|tall|high|deep)(?: and)?(?: @material\d+)? (?P<of>base|arm|leg|plate|ear|web|sheet|lip|lug|cheek|flange(?= |$)(?! \w+ diameter))(?= |$)(?! (?:bracket|arm|lever))", lambda m: fact(m, m["at"]))
    R(rf"(?:a |an |the |with |and )*{OP}(?P<v>{LEN})(?: -)? gap(?: between (?:the |its )?(?:C\d+ )?(?:ear|lug|cheek|arm|side|leg|plate|fork))?|(?:gap|opening|space|slot)(?: between (?:the |its )?(?:C\d+ )?(?:ear|lug|cheek|arm|side|leg|plate|fork))?(?: (?:of|is|:|=|between|must be))* (?P<w>{LEN})(?: wide)?|(?:ear|lug|cheek|fork|side)(?: (?:are|is|space|set))* (?P<x>{LEN}) (?:apart)|(?P<y>{LEN}) between (?:the |its )?(?:C\d+ )?(?:ear|lug|cheek|arm|side|leg|plate|fork)", lambda m: Fact("dim", a="gap", of=None, op="eq", v=ln(m["v"] or m["w"] or m["x"] or m["y"])))
    R(rf"(?:with |and |has |have |is |a |an |the |its |overall |total )*(?P<at>{A})(?: (?:of|is|=|:|to|at|must be|should be|be|about))* {OP}(?P<v>{LEN})(?! (?:x|by|id|{A})(?= |$))", lambda m: False if re.search(r"[LC]\d+ $", m.string[:m.start()]) else fact(m, m["at"]))
    R(rf"{OP}(?P<v>{LEN})(?: -)?(?: (?:in|total|overall))? (?P<at>{A})(?: (?:overall|total|anywhere))*(?: (?:x|by)(?= {LEN}))?", lambda m: fact(m, m["at"]))
    R(rf"(?:a |an )?{OP}(?P<v>L\d+)(?: -)? (?P<of>plate|arm|leg|ear|base|web|lip|sheet|stock)(?= |$)", lambda m: fact(m, "length" if m["of"] in ("arm", "leg") else "thickness"))
    R(rf"(?:a |an |in |from |of )*{OP}(?P<v>{LEN})(?: -)? (?P<mm>@material\d+)(?: (?P<of>plate|sheet|stock|bar))?", lambda m: Fact("dim", a="thickness", of="plate", op="eq", v=ln(m["v"])), keep=("mm",))
    R(rf"(?P<mm>@material\d+)(?: (?:plate|sheet|stock))?(?: ,)? (?P<v>{LEN})(?= (?:\.|,|;|@|and|with)|$)", lambda m: Fact("dim", a="thickness", of="plate", op="eq", v=ln(m["v"])), keep=("mm",))
    R(rf"(?P<d>@dim\d+) (?P<of>base|arm|leg|ear|plate|lip|web|lug)(?= |$)(?! (?:bracket|mount))", lambda m: _attach(p, m))
    R(rf"(?P<of>base|arm|leg|ear|plate|back|footprint)(?: (?:is|of|:|measuring|that is|are|to be))* (?P<d>@(?:dim|box)\d+)", lambda m: _attach(p, m))
    R(rf"(?P<d>@box\d+) (?P<of>base|footprint|back|leg|plate foot|foot)(?= |$)", lambda m: _attach(p, m))


def _attach(p, m):
    f = p.fact_of(m["d"])
    if f.of and f.of != COMP.get(m["of"]) or f.op == "max" and f["t"] == "box":
        return False
    f["of"] = COMP.get(m["of"], m["of"])
    return f


def _box(p, m):
    v = [p.ln(m[k]) for k in "abcd" if m[k]]
    w = [ATTR.get((m[k + "w"] or "").strip()) for k in "abcd" if m[k]]
    kind = m["pre"] + " " + (m["post"] or "")
    return Fact("box", op="eq", v=v, names=w if any(w) else None, inner=bool(re.search("inter|inner|inside", kind)), outer=bool(re.search("out|exter|overall", kind)))


def _count(p, m, g="n"):
    x = m.groupdict().get(g)
    return None if not x else 1 if x in ("a", "an", "single") else int(p.val(x)) if p.val(x) == int(p.val(x)) else False


def _holes(p, m):
    g = m.groupdict()
    n = _count(p, m)
    if n is False or n is not None and n < 1:
        return False
    size, second = g.get("s1") or g.get("s2"), (g.get("s2") or g.get("s3") or g.get("s4")) if g.get("s1") else None
    words = m[0]
    f = Fact("holes", n=n, one=bool(g.get("one")), tap=bool(re.search(r"\b(?:tapped|thread|threaded)\b", words)), csk=bool(re.search("csk|countersu|countersi|flat-head", words)), cbore=bool(re.search("counterbore|cbore", words)),
             wood=bool(re.search(r"\b(?:wood|lag|drywall)\b", words)), corner=bool(re.search(r"\bcorner\b", words)), even=bool(re.search("even|equal", words)), screw=None, d=None, usc=None, bolt=bool(re.search(r"\b(?:bolt|screw|clearance|clear|stud)\b", words)))
    for s in (size, second):
        if not s:
            continue
        t = p.tok[int(s[1:])]
        if t["k"] == "S":
            f["screw"] = t["v"]
            if t.get("len"):
                p.assume("context.screw_length", t["len"], "the screw length is recorded, the part does not use it")
        elif t["k"] == "U":
            f["usc"] = t["v"]
        else:
            isbolt = re.search(rf"(?:{s}(?: -)?(?: (?:wood|machine|hex|socket|cap|lag|head))* (?:bolt|screw|stud|fastener|anchor)|for (?:a |an |C\d+ )?{s})(?! hole)", words)
            if isbolt and not re.search("hole$", words):
                f["nominal"] = t["v"]
            elif f["d"] is None:
                f["d"] = t["v"]
            else:
                return False
    return f


def _merge(p, m):
    """"2 screws (5 mm holes)", "four holes, M5": one group said in two parts"""
    a, b = p.fact_of(m["a"]), p.fact_of(m["b"])
    if a["n"] and b["n"] and a["n"] != b["n"] or (a.screw or a.d or a.usc or a.nominal) and (b.screw or b.d or b.usc or b.nominal) and not ((a.screw or a.nominal) and b.d and not b.n) or " and " in m[0]:
        return False
    for k, v in b.items():
        if v and not a.get(k):
            a[k] = v
    b.used = True
    return a


def _bore(p, m, word=None):
    g = m.groupdict()
    what = word or g["w"]
    if what == "hole" and g.get("w") not in ("id", "i.d", "inside diameter", "inner diameter", "bore") and p.tok[int(g["d"][1:])]["k"] == "C":
        return False
    txt = m[0]
    fit = p.val(g["fit"]) if g.get("fit") else None
    if fit not in (None, "H7"):
        p.unsupported.append(f"fit {fit}")
    x = "vertical" if "vertical" in txt else "horizontal" if "horizontal" in txt else None
    return Fact("bore", d=p.ln(g["d"]), what=what, fit=fit or ("press" if re.search("press", txt) else None), pass_=bool(re.search("clear|pass|through a", txt)), axis=x, blind="blind" in txt, label=g.get("w"), pivot="pivot" in txt, clears=bool(re.search(r"\bclear(?:s|ing)?\b(?! hole| bore)", txt)),
                own=bool(word) or bool(re.search(r"\b(?:hole|bore|eye)\b", txt)))


def _fit_near(p, m):
    """"a 50 mm bore in the centre, H7": the fit of the last bore before it"""
    b = re.findall(r"@bore(\d+)", m.string[:m.start()]) or re.findall(r"@bore(\d+)", m.string[m.end():])[:1]
    if not b or p.val(m["h"]) != "H7" or p.facts[int(b[-1])].get("fit"):
        return False
    p.facts[int(b[-1])]["fit"] = "H7"
    return p.facts[int(b[-1])]


def _fit(p, m):
    f, h = p.fact_of(m["b"]), p.val(m["h"])
    if h != "H7":
        p.unsupported.append(f"fit {h}")
    f["fit"] = "H7"
    return f


DIRS = [(r"(?:straight |vertically |pointing |hanging |pressing |push |pushing |pulling |pull )*(?:downward|downwards|down)", "down"), (r"(?:straight |vertically |pulling |pushing |lifting )*(?:upward|upwards|up)(?= |$)(?! to)", "up"),
        (r"(?:sideway|sidewise|laterally|lateral|from the side|side to side|side-to-side|to one side|side load)", "side"),
        (r"(?:straight |directly |outward )*(?:away from|off|out of|out from|outward from) (?:the |its )?(?:wall|base|ceiling|table|floor|plate|mount)|outward|straight out|pull-out|pullout", "away"),
        (r"(?:straight |pushing |pressing |directly )*(?:into|toward|against|onto) (?:the |its )?(?:wall|base|table|floor)|inward", "into"),
        (r"(?:in |under )?(?:pure )?(?:tension|tensile)|(?:pulling )?along (?:its |the )?length|lengthwise|end to end", "tension"), (r"(?:in |under )?compression|compressive", "compression"),
        (r"(?:axially|axial|along (?:the )?(?:shaft|bore|pin|pipe|rod|axis)|thrust)", "axial"), (r"(?:radially|radial)", "radial"), (r"(?:in |from )?(?:any|every|all) direction", "any"), (r"(?:in )?either direction|both (?:way|direction)|back and forth|reversing", "both"),
        (r"(?:at |acting )?(?:perpendicular|square|at right angle|at 90)(?: to (?:the |its )?(?:arm|lever|link|handle|length|line))?", "perp"), (r"vertical(?:ly)?", "down"), (r"horizontal(?:ly)?", "horizontal")]


def _loads(p):
    """each force, mass or moment left in the text is a load; its direction and place are read from the words around it"""
    R = p.rule
    pre = r"(?:(?:it|that|which|must|should|needs?|to|has|have|can|will|able|be|and|safely|comfortably|easily|the|end|of|a|an|for|with|static|steady|constant|load|loaded|vertical|horizontal|force|weight|weighing|rated|design|working|radial|axial|downward|lateral|tip|by|under|someone|sees?|see|seeing|get|gets|hold|holding|carry|support|take|taking|bear|withstand|resist|hang|hanging|handle|apply|applied|pull|push|pulled|pushed|lift|up|" \
          r"total|peak|max|maximum|about|up to|<=|>=|other|each|tensile|compressive|torque|moment|twist|twisting|sideways|sideway|side|transmit|react|at|,|is|worth|approx|weigh|expect|expected|thrust|shear|pull-out) )*"
    post = r"(?: (?:load|force|weight|of|static|steady|vertical|horizontal|radial|axial|downward|lateral|tension|tensile|compression|compressive|torque|moment|thrust|pull|push|shear|total|worth|in(?= (?:tension|compression|shear))|each|per|apiece|acting|applied|pulling|pushing|pressing|hanging|sitting|resting|max|maximum|twist|side|sideway|upward|from|straight))*"
    done = set()
    for _ in range(12):
        s = p.s()
        m = next((m for m in re.finditer(r"(?<![^ ])([FKTP])(\d+)(?![^ ])", s) if m[0] not in done), None)
        if not m:
            break
        sym = m[0]
        done.add(sym)
        k, v = sym[0], p.val(sym)
        R(rf"(?P<pre>{pre}){sym}(?P<post>{post})", lambda m, k=k, v=v: Fact("load", kind=k, v=v, words=m[0], dirs=[], each=bool(re.search(r"\b(?:each|apiece|per)\b", m["post"]))), limit=1)
    for f in p.find("load"):
        for rx, d in DIRS:
            if re.search(rf"(?<![^ ]){rx}(?![^ ])", f["words"]) and d not in f["dirs"]:
                f["dirs"].append(d)
        if "upward" in f["words"]:
            f["dirs"] = [d for d in f["dirs"] if d != "down"]
    # words that belong to the nearest load in the same sentence
    def near(pos, end=None):
        end = end or pos
        a, b = p.sentence(pos)
        s, best = p.s(), None
        for m in re.finditer(r"@load\d+", s):
            if a <= m.start() < b:
                f = p.fact_of(m[0])
                d = pos - m.end() - 0.5 if m.end() <= pos else m.start() - end          # the load before it wins a tie: "50 N down and 20 N sideways"
                if best is None or d < best[0]:
                    best = (d, f)
        loads = [f for f in p.facts if f["t"] == "load"]
        return best[1] if best else loads[0] if len(loads) == 1 else None          # a later sentence may say more about the only load

    def give(m, **k):
        f = near(m.start(), m.end())
        if f is None:
            return False
        for a, v in k.items():
            if a == "dirs":
                if v not in f["dirs"]:
                    f["dirs"].append(v)
            elif f.get(a) in (None, False):
                f[a] = v
            else:
                return False
        return f
    if p.frame not in ("holder", "pillow", "clevis"):
        R(r"(?P<d>@dist\d+)", lambda m: p.fact_of(m["d"]).update(used_by="load") or _mark(p.fact_of(m["d"])) if give(m, reach=p.fact_of(m["d"])["v"]) else False)
    R(rf"(?:acting |act |with |at |on |and )*(?:an? )?(?P<v>{LEN})(?: long)? (?:out|lever arm|moment arm|offset|overhang|reach)(?= |$)|(?:at|with|on|over) (?:an? )?(?:reach|distance|offset|overhang|lever arm|arm)(?: of)? (?P<w>{LEN})", lambda m: give(m, reach=p.ln(m["v"] or m["w"]), rfrom="wall"))
    R(r"(?:(?:on|at|from|off|near|to|hung|hanging|placed|sitting|acting|applied|right|down|over) )+(?:the |its |one )?(?:very |far |free |outer |small |other |front |unsupported )*(?P<w>end|tip)(?: of (?:the |its )?(?:arm|lever|bracket|hook|peg|handle|link|it))?(?: hole| bore)?(?= |$)(?! (?:cap|plate|plug))", lambda m: give(m, tip=True))
    R(r"(?:(?:on|at|in|through|to|over|spread over|right in|distributed over|across|sitting on|onto|by) )+(?:the |its )?(?P<w>center|middle|pin|bore|shaft|pipe|rod|top|arm|shelf|plate|face|hook|peg|hole|bolt|top face|ear|tube|camera|whole top|other leg|second leg|horizontal leg|free leg|bar|small bore|other hole|small hole|second hole|other bore|eye|other eye)(?: (?:of it|face|plate|leg))?", lambda m: give(m, on=m["w"]))
    R(rf"(?:acting |applied )?at (?:a distance of )?(?P<v>{LEN})(?= (?:,|\.|;|and|with|@load\d+)|$)", lambda m: give(m, reach=p.ln(m["v"]), rfrom="wall") if p.frame in ("bracket", "hook", "peg") else False)
    R(r"(?:spread |distributed |evenly |uniformly )+(?:over|across|along)?(?: the| its)?(?: (?:top|whole|shelf|arm|plate|length|surface|face))*", lambda m: give(m, spread=True))
    for rx, d in DIRS:
        R(rx, lambda m, d=d: give(m, dirs=d) if near(m.start()) is not None and (d not in ("down", "horizontal") or not re.search("vertical|horizontal", m[0]) or not re.match(r" (?:@holes|spac|slot|leg|face|plate|pipe|arm)", m.string[m.end():])) else False)


def _mark(f):
    f.used = True
    return f


def _places(p):
    """where a hole group sits: attached to the nearest hole group or bore in the sentence, the one before it first"""
    R, ln = p.rule, p.ln

    def target(m, kinds="holes|bore|slot|window|pat|bearing"):
        a, b = p.sentence(m.start())
        before = [x for x in re.finditer(rf"@(?:{kinds})\d+", p.s()) if a <= x.start() < m.start()]
        after = [x for x in re.finditer(rf"@(?:{kinds})\d+", p.s()) if m.end() <= x.start() < b]
        pick = before[-1] if before else after[0] if after else None
        return p.fact_of(pick[0]) if pick else None

    def give(m, k, v, kinds="holes|bore|slot|window"):
        f = target(m, kinds)
        if f is None or f.get(k) not in (None, False):
            return False
        f[k] = v
        return f
    def ring(m):
        """slots on a circle: the pattern belongs to the group of slots named last before it, when no round hole stands between"""
        a, b = p.sentence(m.start())
        seen = [x for x in re.finditer(r"@(holes|slot|bore)\d+", p.s()) if a <= x.start() < m.start()] or [x for x in re.finditer(r"@(holes|slot|bore)\d+", p.s()) if m.end() <= x.start() < b]
        if not seen or not seen[-1][0].startswith("@slot") or p.fact_of(m["p"])["k"] != "bcd" or p.fact_of(seen[-1][0]).get("pat"):
            return False
        t = p.fact_of(seen[-1][0])
        t["pat"], p.fact_of(m["p"]).used = p.fact_of(m["p"]), True
        return t
    EVEN = r"(?:equally|evenly|equal|even|spaced|space|arranged|placed|around|round|on|in|a|an|the|at|,|set|laid out|center|cut|with their center)"
    R(rf"(?:{EVEN} )*(?P<p>@pat\d+)(?: (?:equally|evenly|spaced|space))*", ring)
    R(r"(?:,|and|point|run|cut|lie|set|arranged|all|they|each|long|way|pointing|running) ?(?:,|and|point|run|cut|lie|set|arranged|all|they|each|long|way|pointing|running| )*(?:radially|radial|outward|outwards|toward the center|to the center)", lambda m: give(m, "way", "out", "slot"))
    R(r"(?:radially|radial|outward|outwards|tangentially|tangential)", lambda m: give(m, "way", "round" if "tang" in m[0] else "out", "slot"))
    # spacing first: it names the group
    def pat(m):
        f = p.fact_of(m["p"])
        t = target(m, "holes")
        if t is None or t.get("pat"):
            a, b = p.sentence(m.start())
            t = next((p.fact_of(x[0]) for x in re.finditer(r"@holes\d+", p.s()) if a <= x.start() < b and not p.fact_of(x[0]).get("pat")), None)
        if t is None:          # a list: `M6 holes: 2; spacing: 80 mm`
            free = [x for x in p.find("holes") if not x.get("pat")]
            t = free[0] if len(free) == 1 and len(p.find("holes")) == 1 else None
        if t is None:
            return False
        if f["k"] == "pair" and t.n == 1 and not t.one:
            return False
        gn = next(iter(p.find("gridn")), None)
        if gn and f["k"] == "pair":
            gn.used = True
            f.update(k="grid", nu=gn["nu"], nv=gn["nv"])
        t["pat"] = f
        f.used = True
        return t
    R(r"(?:(?:on|in|at|with|,|spaced|arranged|evenly|equally|space|laid out|they're|a|an|the|to|set|around|placed) )*(?P<p>@pat\d+)", pat)
    R(rf"(?:(?:on|in|at|with|using|space) )+(?:an? |the )?(?P<d>@box\d+)(?= |$)", lambda m: _box_as_pattern(p, m, target(m, "holes")))
    R(rf"(?P<v>{LEN}) in(?= (?:,|\.|;|and|with)|$)", lambda m: give(m, "edge", (ln(m["v"]), None), "holes"))
    EDGE = r"(?:the |each |every |all |its |any )*(?P<e>left|right|top|bottom|long|short|near|nearest|front|back|upper|lower|side)?(?: side)? ?(?:edge|side|end)(?: of (?:the |it)(?:plate|part)?)?"
    R(rf"(?:(?:with|their|its|the|center|set|inset|placed|located|,|at|sit|about|and|hole|in|each|hole-center) )*(?P<v>{LEN})(?: (?:in|center))? (?:from|off|inside|in from) {EDGE}", lambda m: give(m, "edge", (ln(m["v"]), m["e"]), "holes|bore"))
    R(r"(?:(?:one|a|single|hole|,|placed|located|set|near|close to) )*(?:in|at|near|on|to|by) (?:the |each |every |all |its )*(?:C\d+ )?corner(?: of (?:the |it)(?:plate|part)?)?|one (?:per|each) corner|(?:one )?near each corner", lambda m: give(m, "corners", "each" if re.search("each|every|all|per", m[0]) else "the", "holes"))
    R(rf"(?:(?:offset|shifted|moved|placed|located|by|,) )*(?P<v>{LEN})(?: (?P<w>up|down|left|right|above|below))? (?:from|off|of)? ?(?:the )?(?:center|middle)(?: of (?:the |it)(?:plate|part)?)?(?= |$)", lambda m: give(m, "off", (ln(m["v"]), m["w"])) if m["w"] or "offset" in m[0] or "shifted" in m[0] or " from " in m[0] else False)
    R(r"(?:(?:right|dead|exactly|placed|located|centered|set) )*(?:in|at|through|down|on) (?:the |its )?(?:very |exact )?(?:center|middle|centre)(?: of (?:the |it|them|that)(?:plate|part|base|pattern|disc|square)?)?|centered(?: on (?:the |it)(?:plate|part|disc|pattern|base)?| in the (?:plate|part)| on each other)?|both pattern centered on each other|concentric(?: with (?:the |it)\w*)?|center(?= @)|both (?:pattern |group )?concentric", lambda m: give(m, "center", True))
    R(r"(?:one )?(?:at|on|near|in) (?:each|both|either|the two|opposite) (?:end|side)(?: of (?:the |it)\w*)?|one (?:each|per|on each) (?:end|side)|one each side", lambda m: give(m, "ends", True, "holes|bore|bearing"))
    R(r"(?:(?:in|on|through|at|for) )?(?:each|both|either|per|the two) (?:leg|flange|arm|face|plate|side)(?: of (?:the |it)\w*)?", lambda m: give(m, "legs", "both", "holes"))
    R(r"(?:(?:in|on|through|at|for) )(?:the )?(?P<w>other|second|horizontal|top|upper|bottom|lower|vertical|back|first|long|short|wall|one|base)(?: (?:leg|flange|arm|face|plate|side))(?: of (?:the |it)\w*)?", lambda m: give(m, "legs", m["w"], "holes|bore"))
    R("shelfward", lambda m: give(m, "legs", "upper", "holes"))          # shelf.py
    R(r"(?:in|on) (?:a |one )?(?:single )?(?:vertical|horizontal)? ?(?:row|line|column)(?: along (?:the |its )?(?:center|middle|length|long side))?", lambda m: give(m, "line", "v" if re.search("vertical|column", m[0]) else "h" if "horizontal" in m[0] else True, "holes"))
    R(r"(?:arranged |stacked |set |lined up )*(?:one above the other|one over the other|stacked|vertically|above each other|on top of each other)", lambda m: give(m, "line", "v", "holes"))
    R(r"(?:arranged |set )*(?:side by side|side-by-side|horizontally|next to each other)", lambda m: give(m, "line", "h", "holes"))
    R(r"(?:arranged |placed )*(?:in|on) (?:a |the )?(?:square|circle|rectangle|ring)(?= |$)", lambda m: give(m, "shape", re.search("square|circle|rectangle|ring", m[0])[0], "holes"))
    R(r"(?:spaced |arranged )*(?:equally|evenly|equal)(?: (?:spaced|space|around|distributed))*", lambda m: give(m, "even", True, "holes"))
    R(r"(?:at |for |on )?(?:the )?(?P<w>pivot|big|small|large|other|drive|motor|free|driven|handle|far)(?: end)?(?= |$)(?! @)", lambda m: give(m, "end", m["w"], "bore|holes"))
    R(r"(?:the |its )?(?:pivot )?(?:end )?(?:is |are |will be )?(?:keyed|welded|clamped|pinned|fixed|splined|locked)(?: (?:solid|rigidly|solidly|firmly|tight))? (?:to|on|onto) (?:a |the )?shaft", lambda m: Fact("rigid") if p.frame == "lever" else False)
    R(rf"(?P<v>@dim\d+)(?: (?:hole|thread|tapped))?(?= |$)", lambda m: _hole_depth(p, m, target(m, "holes|bore|bearing") or next((h for h in p.find("holes") if h.get("held")), None)))


def _box_as_pattern(p, m, t):
    f = p.fact_of(m["d"])
    if t is None or t.get("pat") or len(f["v"]) != 2 or not t.n or t.n != 4 or f.names:
        return False
    t["pat"] = Fact("pat", k="rect", a=f["v"][0], b=f["v"][1])
    f.used = True
    return t


def _hole_depth(p, m, t):
    f = p.fact_of(m["v"])
    if t is None or f.a != "depth" or t.get("depth") or t["t"] == "holes" and not t.tap and not (t.get("pat") and t["pat"]["k"] == "grid"):
        return False
    t["depth"], f.used = f["v"], True
    return t


def _distances(p):
    """`40 mm off the wall`: the distance of whatever it follows from the fixed face"""
    FROM = r"(?:(?:out |away |measured |up |down )*(?:from|off|out from|past|beyond|in front of)|out of|above|below)"
    p.rule(rf"(?:(?:at|acting|act|placed|centered|sitting|about|is|a distance of|located|its|the|center|axis|centerline|center of gravity|center of mass|cg|of|point) )*(?P<v>{LEN})(?: (?:out|away|horizontally|straight))* {FROM} (?P<r>(?:the |its |an? |my )?(?:vertical |brick |concrete |wooden |flat )?(?:wall|ground|surface|desk|base plate|mount|base|plate|pivot|fix(?:ed)? end|bolt|screw|face|ceiling|table|mount face|back|post|backplate|wall face|support|floor|bench|bottom|mount(?:ing)? surface|mount hole)s?)(?: face| center| plate)?(?= |$)", lambda m: Fact("dist", v=p.ln(m["v"]), ref=m["r"].split()[-1], above=" above " in m[0], below=" below " in m[0]))


def _ends(p):
    """which end of a link or lever a hole is at"""
    R, ln = p.rule, p.ln
    R(r"(?P<b>@(?:bore|holes)\d+)(?: ,)? (?:at|in|on|for) (?:the |its |one )?(?P<w>pivot|big|small|large|one|other|drive|motor|free|driven|handle|far)(?: (?:end|hole|side))?(?= |$)", lambda m: p.fact_of(m["b"]).update(end=m["w"]) or p.fact_of(m["b"]))
    R(rf"(?:and |, )*(?P<d>{LEN}) (?:at|in|on|for) (?:the |its )?(?P<w>other|small|far|free|big|large|handle|second)(?: (?:end|one|hole))?(?= |$)", lambda m: Fact("bore", d=ln(m["d"]), what="hole", own=True, end=m["w"]) if p.frame in ("link", "lever") else False)


def _mounts(p):
    R = p.rule
    V = r"(?:bolt|screw|mount|attach|fix|fasten|go|goe|fit|hang|secure|hung|sit|stand|clamp|installed|hold)"
    surf = "|".join(sorted(WALL | CEIL | FLOOR, key=len, reverse=True))

    def mk(m, where=None, through=False):
        w = where or m["w"]
        side = "wall" if w in WALL else "ceiling" if w in CEIL or re.search(r"\bunder(?:neath|side)?\b", m[0]) else "floor"
        return Fact("mount", side=side, word=m.groupdict().get("w") or w)
    R(r"(?:(?:bolt|screw|fix|mount|attach|fasten|to|on|onto|against|a|an|the|it|sensor|goe|go) )*(?:side|front|vertical face|back) of (?:a |an |the |my )?(?P<w>" + surf + r"|machine|cabinet|box|workbench)(?= |$)", lambda m: mk(m, "wall"))
    R(r"wall[- ]mount(?: bracket)?(?= |$)|wall-hung", lambda m: mk(m, "wall"))
    R(r"(?:(?:one|the|first|vertical|back) (?:leg|side|flange|face) )?(?:(?:it|that|which|and|to|be|will|is|gets?|can|,|down|flat|directly|i'll) )*(?:" + V + r")(?: (?:down|up|flat|directly|it|straight|securely|flush|the (?:bracket|part|plate|thing)))*(?: (?P<h>(?:with |by |using )@holes\d+))?(?: (?:to|on|onto|into|against|off|from|in|under|underneath|over))+ (?:(?:a|an|the|my|our|some|flat|solid|brick|concrete|wooden|wood|steel|@material\d+|@dim\d+|thick|existing|vertical|machine|t-slot) )*(?P<w>" + surf + r")(?= |$)(?! (?:plate|bracket))", lambda m: mk(m), keep=("h",))
    R(r"(?:(?:to|on|onto|into|against|off|from|under|underneath|in|for) )+(?:(?:a|an|the|my|our|flat|solid|brick|concrete|wooden|steel|@material\d+|vertical|machine|t-slot) )*(?P<w>" + surf + r")(?= |$)(?! (?:plate|bracket|thickness))", lambda m: mk(m) if not (m["w"] in ("plate", "base") and not re.search(r"@holes\d+ $", m.string[:m.start()])) else False)
    R(r"(?:it |that |which |and |to |gets? |is |be )*(?:bolt|screw|fix|mount|fasten)(?: it)? (?:down|flat)(?: flat)?", lambda m: Fact("mount", side="floor", word="down"))


def _parts(p):
    s = p.s()
    bad = NOT_ONE_PART.search(s)
    if bad and not (re.search(r"\bstage\b", s) and bad[0] in ("moving", "sliding")):
        p.unsupported.append(f"{bad[0]} (more than one rigid part)")
    best = None
    for n, (rx, frame) in enumerate(PARTS):
        for m in re.finditer(rf"(?<![^ ])(?:{rx})(?![^ ])", s):
            # the part is usually named first: the earliest name wins, the longest at the same place, then the table order
            k = (m.start(), -(m.end() - m.start()), n)
            pre = s[:m.start()].split()[-3:]
            if n == 1 and not re.fullmatch(r"(?:(?:i|we|need|want|make|design|me|a|an|the|simple|please|C\d+|@material\d+|M\d+|L\d+) )*", s[:m.start()]):          # a pin or a rod is the part only when the request opens with it
                continue
            if re.search(r"(?:for|to|on|onto|from|under|hold|into|support|of|with|between|carry|has|and|,) (?:the |a |an |my |our |each |C\d+ )?$", s[:m.start()]) and best is None:
                k = (k[0] + 100000, k[1], n)
            if m[0] in ("mount", "support", "holder", "arm", "bar", "panel", "tab", "strap", "stage", "gear", "brace", "housing", "stub", "collar", "tray"):          # also ordinary words: only when nothing else names the part
                k = (k[0] + 50000, k[1], n)
            if best is None or k < best[0]:
                best = (k, rx, frame, m, pre)
    if not best or p.unsupported and best[2].startswith("verb:"):
        return
    p.frame, m = best[2], best[3]
    if p.frame == "plate":          # "steel plate, round, 160 mm diameter", "the plate is round"
        late = re.match(r"(?: ,)?(?: (?:is|that is|which is))? (?:round|circular|disc-shape|disk-shape)(?= (?:,|\.|;|and|with|@|[LC]\d)|$)", s[m.end():])
        if late:
            p.frame, best = "disc", (*best[:2], "disc", *best[3:])
            for i in p.span(m.end() + 1, m.end() + late.end())[::-1]:
                del p.atoms[i]
    if p.frame == "plate" and re.search(r"(?:^| )(?:peg|spigot)(?= |$)", s):          # a wall plate with a peg is a peg
        p.frame = "peg"
    f = Fact("part", frame=best[2], word=re.sub(r"@\w+ ", "", m[0]))
    idx = p.span(m.start(), m.end())
    for i in idx:
        f.at |= p.atoms[i][1]
    f.used = True
    p.facts.append(f)
    p.head = f
    p.atoms[idx[0]:idx[-1] + 1] = [[f"@part{len(p.facts) - 1}", f.at]]
    p.rule(r"(?P<p>@part\d+) (?:(?:l|angle|l-shape|mount|flat) )*(?:bracket|plate|mount|block|piece|holder)(?= |$)", lambda m: p.head)
    if p.frame in ("bracket", "motor"):
        p.rule(r"(?:an? )?(?:l|angle|right-angle)[- ]?(?:shape|shaped)|l-shaped?", lambda m: Fact("context", key="shape", value="L", why="an angle with two legs"))
    if p.frame in ("holder", "pillow"):          # a 12 mm rod holder; rod axis 25 mm up
        p.rule(rf"(?P<d>{LEN})(?: diameter)? (?P<p>@part\d+)", lambda m: Fact("bore", d=p.ln(m["d"]), what=next((w for w in re.split(r"[ -]", f["word"]) if w in ROUND), "shaft"), own=False), keep=("p",))
        p.rule(rf"(?:\w+ )?(?:axis|center|centerline) (?:is |at )?(?P<v>{LEN}) (?:up|high|above it)(?= |$)", lambda m: Fact("dist", v=p.ln(m["v"]), ref="base", above=True, below=False))
    if p.frame in ("disc", "flange"):
        p.rule(rf"(?P<d>{LEN})(?: diameter| round)* (?P<p>@part\d+)", lambda m: Fact("dim", a="diameter", of=None, op="eq", v=p.ln(m["d"])), keep=("p",))
    if p.frame == "holder" or re.search("ceiling", p.text, re.I):
        p.rule(rf"(?P<v>{LEN}) (?:down|lower)(?= (?:,|\.|;|and|with)|$)", lambda m: Fact("dist", v=p.ln(m["v"]), ref="ceiling", above=False, below=True) if re.search("ceiling", p.text, re.I) else False)
    if p.frame in ("link", "lever"):
        p.rule(rf"(?P<p>@part\d+)(?: ,)? (?P<v>L\d+)(?= (?:,|\.|;|with|and)|$)", lambda m: Fact("dim", a="length", of=None, op="eq", v=p.ln(m["v"]), word="length"), keep=("p",))
    if p.frame == "block":
        p.rule(r"on (?:the )?top(?: (?:face|side))?|in the top(?: face)?", lambda m: Fact("context", key="holes_on", value="top", why="the holes run along z"))
    p.rule(r"(?:slide|slip|fit|go|goe)(?= (?:over|onto|on) )", lambda m: None)
    p.rule(r"(?:gusset|rib|stiffened)(?: |, )(?P<p>@part\d+)", lambda m: Fact("feature", kind="rib", v=None), keep=("p",))
    if p.frame == "enclosure":
        p.rule(r"(?:for|to (?:hold|fix|take|fasten|secure|attach|screw on)) (?:the |a |its )?(?:lid|cover)(?= |$)|(?:for the |with a |and a )?(?:separate|no) lid|without (?:a )?lid", lambda m: Fact("context", key="lid", why="the lid is a separate part, not made here"))
    p.rule(r"(?:nothing fancy|nothing special|keep it simple|no frill)", lambda m: None)
    p.rule(r"(?:(?:with|has|have|in|at|,) )*(?:an? |the )?(?:(?P<a>A\d+)(?: degree)?|right angle|right-angle)(?: (?:bend|angle|corner|bracket))*", lambda m: Fact("context", key="bend", value=90.0, why="an angle bracket is square unless told otherwise") if p.frame == "bracket" and (not m["a"] or p.val(m["a"]) == 90) and not re.search(r"[FK]\d+ $", m.string[:m.start()]) else False)
    if p.frame == "spacer":
        p.rule(r"(?P<s>S\d+) (?P<p>@part\d+)(?P<t>(?: ,? ?(?:internally )?tapped(?: (?:both end|through|all the way|all the way through))?)?)(?= |$)|(?P<p2>@part\d+)(?: ,)? (?P<t2>(?:internally )?(?:tapped )?)(?P<s2>S\d+)(?= ?(?:,|\.|$))", lambda m: Fact("holes", n=1, d=None, tap=bool(m["t"] or m["t2"]) or "standoff" in f["word"] or "stand-off" in f["word"], csk=False, cbore=False, screw=p.val(m["s"] or m["s2"]), sized="name"), keep=("p", "p2"))
        h = next(iter(p.find("holes")), None)
        if h:
            p.rule(r"(?:internally )?tapped(?: (?:both end|through|all the way through))?(?= (?:,|\.)|$)", lambda m: h.update(tap=True, told=True) or h)
            if h["tap"] and not h.told and not re.search("thread|tapped", p.text, re.I):
                p.assume("interfaces.bore.hole", "tapped", "a standoff named by its screw is read as threaded inside")


def _negatives(p):
    """"no holes", "without ribs": kept as a promise the spec must meet"""
    p.rule(r"(?:no|without(?: any)?|zero)(?: (?:extra|other|visible))? (?P<w>hole|pocket|fillet|chamfer|rib|gusset|slot|cutout|weld|support|rib or gusset)(?: needed)?", lambda m: Fact("no", w=m["w"]))
    p.rule(r"(?:no|without(?: any)?) (?P<h>@(?:holes|feature)\d+)", lambda m: Fact("no", w="hole" if "holes" in m["h"] else p.fact_of(m["h"])["kind"], inner=p.fact_of(m["h"])))


# ================================================================ generators that already exist
def _slot(key, kinds, cues, need=True, default=None, scale=1.0, ask=None):
    return {"key": key, "kinds": kinds, "cues": cues, "need": need, "default": default, "scale": scale, "ask": ask or key.replace("_", " ")}


VERBS = {          # verb -> the numbers it takes, with the words that name each one (near it in the text)
    "clamp": [_slot("opening_mm", "L", "open|opening|jaw|workpiece|wide|capacity|grip|max", ask="How wide must it open (mm)?"), _slot("throat_mm", "L", "throat|deep|depth|reach", ask="How deep is the throat (mm)?"),
              _slot("force_n", "FK", "force|clamp|clamping|press|squeeze|hold|load", ask="What clamping force?"), _slot("hand_torque_nm", "T", "hand|torque|tighten|screw|twist", default=(5.0, "hand torque on the screw not stated: 5 N m, MY CHOICE (middle of the range the clamp generator is tested on)"), scale=1e-3)],
    "spring": [_slot("force_n", "FK", "force|push|load|give|at|hold", ask="What force at the working point?"), _slot("deflection_mm", "L", "deflection|deflect|travel|stroke|compress|compressed|squash|at|movement", ask="At what deflection (mm)?"),
               _slot("max_od_mm", "L", "od|outside|outer|diameter|fit|bore|hole|max|od-max", ask="What is the largest outside diameter that fits (mm)?"), _slot("min_id_mm", "L", "id|inside|inner|rod|over|shaft|guide", need=False), _slot("cycles", "X", "cycle|life", need=False)],
    "screw_jack": [_slot("load_n", "FK", "load|lift|raise|hold|force", ask="What load does it lift?"), _slot("stroke_mm", "L", "stroke|travel|lift|height|high", ask="What stroke (mm)?"), _slot("speed_mm_s", "V", "speed|at", ask="At what speed (mm/s)?")],
    "spur_gear": [_slot("torque_nm", "T", "torque|pinion|transmit|carry|input", need=False, scale=1e-3), _slot("power_kw", "Y", "power|motor|transmit", need=False), _slot("pinion_rpm", "W", "rpm|speed|pinion", ask="How fast does the pinion turn (rpm)?"), _slot("ratio", "JC", "ratio|reduction|reduce", ask="What gear ratio?"),
                  _slot("design_factor", "C", "safety|factor", need=False)],
    "shaft_bearing": [_slot("radial_load_n", "FK", "load|radial|force|carry|belt|pull", ask="What radial load?"), _slot("span_mm", "L", "span|apart|between|center|space|spacing|long", ask="How far apart are the bearings (mm)?"), _slot("rpm", "W", "rpm|speed|at", ask="What speed (rpm)?"),
                      _slot("required_life_h", "O", "life|hour|last|run", ask="What bearing life (hours)?"), _slot("torque_nm", "T", "torque|transmit", need=False, scale=1e-3), _slot("min_bore_mm", "L", "bore|diameter|shaft|least", need=False)],
    "shaft_key": [_slot("shaft_diameter_mm", "L", "shaft|diameter", ask="What shaft diameter (mm)?"), _slot("torque_nm", "T", "torque|transmit", scale=1e-3, ask="What torque?"), _slot("hub_length_mm", "L", "hub|long|length|wide", ask="How long is the hub (mm)?"), _slot("safety_factor", "C", "safety|factor", need=False)],
    "pressure_vessel": [_slot("pressure_mpa", "P", "pressure|bar|hold|psi|at", ask="What pressure?"), _slot("inner_diameter_mm", "L", "bore|inner|inside|internal|diameter|id", ask="What inside diameter (mm)?"), _slot("length_mm", "L", "long|length|tall|deep", ask="What length (mm)?"), _slot("yield_factor", "C", "safety|factor", need=False),
                        _slot("min_wall_mm", "L", "wall|thick", need=False)],
    "stage": [_slot("x_travel_mm", "L", "x|travel", ask="What X travel (mm)?"), _slot("y_travel_mm", "L", "y|travel", ask="What Y travel (mm)?"), _slot("payload_kg", "K", "payload|carry|load|weigh|camera", scale=1e-3, ask="What payload (kg)?"), _slot("max_speed_mm_s", "V", "speed|at|fast", ask="What speed (mm/s)?"),
              _slot("accel_mm_s2", "Q", "acceleration|accelerate", default=(500.0, "acceleration not stated: 500 mm/s2, MY CHOICE (lowest of the range the stage generator is tested on)")), _slot("resolution_mm", "L", "resolution|step|accuracy|precision", need=False), _slot("process_force_n", "F", "force|cut|cutting|process|push", need=False)],
    "honing_guide": [_slot("blade_width_mm", "L", "wide|width|blade|chisel", ask="How wide is the blade (mm)?"), _slot("blade_thickness_mm", "L", "thick|thickness", default=(6.0, "blade thickness not stated: 6 mm, as in examples/cad/honing_guide")), _slot("setup_angle_deg", "A", "angle|degree|bevel", default=(30.0, "angle not stated: 30 degrees, as in examples/cad/honing_guide")),
                     _slot("roller_radius_mm", "L", "roller|radius|wheel", need=False)],
}
VERB_WORDS = set("""open compression coil helical spring jack screw lead gear pair set spur pinion wheel teeth tooth vessel chamber tube housing stage table xy x-y axis two-axis motorised motorized stepper driven honing guide sharpening jig chisel plane blade shaft key keyed joint hub between two bearing
c-clamp g-clamp clamp jaw frame flat end closed ground music wire drive drives mm mpa pressure internal pressurised gauge transmit transmits transmitting deliver radial rotate rotating spin spinning turn turning torque stroke travel speed lift lifting raise raising ratio reduction life hour
payload deflection compress compressed working point opening throat hand tighten force bevel angle roller wide long deep diameter id od inside outside inner outer bore length width thickness thick span apart resolution acceleration center middle mid-span x y axial hold bolted cap caps lid rod over slide safety factor
at least most more less than last lasting belt reduce resist squeeze input output power rpm pulley tall high pinned parallel >= <= fitting fits single no max minimum maximum trapezoidal cutting process wall diameter supported supports ends through""".split())


def _known(w):
    return any(x in VERB_WORDS or x in FILL or x in OBJECTS for x in (w, w.removesuffix("ing"), w.removesuffix("s"), w.removesuffix("ed"), w.removesuffix("ing") + "e"))


def _verb_job(p, verb):
    """Fill a generator's requirements: every number goes to the slot whose kind fits and whose cue word is nearest; numbers nobody takes are refused."""
    from ..cad.generator_contract import GRIDS
    toks, slots, job = p.tok, VERBS[verb], {}
    nums = [i for i, t in enumerate(toks) if t["k"] in "LCFKTPARVQWOYXEZIJ"]
    said = {i for i in nums if toks[i]["k"] == "C" and i + 1 < len(toks) and toks[i + 1]["v"] in ("bearing", "end", "axis", "cap", "gear", "lid", "ball", "support")}          # `two bearings`: part of the name
    cand = []
    for i in nums:
        t = toks[i]
        for s in slots:
            if t["k"] not in s["kinds"] and not (t["k"] == "C" and "L" in s["kinds"]) or i in said:
                continue
            rx, best = re.compile(rf"(?:{s['cues']})s?"), None
            for j in range(max(0, i - 6), min(len(toks), i + 5)):
                if j == i or toks[j]["k"] != "w" or not any(rx.fullmatch(part) for part in [str(toks[j]["v"]), *str(toks[j]["v"]).split("-")]):
                    continue
                d = abs(j - i) + 0.4 * (j < i) + 4 * sum(toks[q]["v"] in (",", ".", ";", "and", "with") for q in range(min(i, j), max(i, j))) + 3 * sum(q in nums for q in range(min(i, j) + 1, max(i, j)))
                best = d if best is None else min(best, d)
            only = sum(1 for o in slots if set(o["kinds"]) & {t["k"]}) == 1
            if best is not None or only:
                cand.append((min(best, 9.0) if best is not None and only else best if best is not None else 9.0, slots.index(s), i, s))
    used = set()
    for d, _, i, s in sorted(cand, key=lambda c: c[:3]):
        if s["key"] in job or i in used or d > 9.0:
            continue
        v = toks[i]["v"]
        if toks[i]["k"] == "K" and "F" in s["kinds"]:
            v = v / 1000 * G0
        job[s["key"]] = round(v * s["scale"], 9)
        used.add(i)
    rate = [i for i, t in enumerate(toks) if t["k"] == "R"]
    if verb == "spring" and rate and "force_n" not in job and "deflection_mm" in job:
        job["force_n"] = round(toks[rate[0]]["v"] * job["deflection_mm"], 6)
        used.add(rate[0])
        p.assume("force_n", job["force_n"], "rate times deflection")
    if verb == "stage" and "x_travel_mm" in job and "y_travel_mm" not in job and re.search(r"both|each|square", p.text.lower()):
        job["y_travel_mm"] = job["x_travel_mm"]
        p.assume("y_travel_mm", job["y_travel_mm"], "same travel on both axes")
    for s in slots:
        if s["key"] in job:
            continue
        if s["default"]:
            job[s["key"]] = s["default"][0]
            p.assume(s["key"], *s["default"])
        elif s["need"]:
            p.ask(s["key"], s["ask"])
    if verb == "spur_gear" and "torque_nm" not in job and "power_kw" not in job:
        p.ask("torque_nm", "What torque at the pinion, or what power?")
    mats = [(i, t) for i, t in enumerate(toks) if t["k"] == "M"]
    key = {"clamp": "frame_material", "pressure_vessel": "material", "spur_gear": "material", "shaft_bearing": "shaft_material", "shaft_key": "shaft_material", "screw_jack": "screw_material"}.get(verb)
    for i, t in mats:
        if t["v"] and key and key not in job:
            job[key] = t["v"]
            if verb == "shaft_key":
                job.update(hub_material=t["v"], key_material=t["v"])
        else:
            p.unsupported.append(f"material {t['raw']} for a {verb.replace('_', ' ')}")
    base = GRIDS[verb][0]
    if isinstance(base, str):
        import json
        import os
        from ..cad.generator_contract import ROOT
        full = json.load(open(os.path.join(ROOT, base)))
        job = {**full, **job}
        p.assume("projection_table_mm", full["projection_table_mm"], f"the published table of {base} ({full.get('table_source', '')})")
    else:
        job = {**{k: v for k, v in base.items() if k != "name" and k not in job and k not in {s["key"] for s in slots}}, **job}
        for k, v in base.items():
            if k != "name" and k not in {s["key"] for s in slots} and k != "material":
                p.assume(k, v, "the generator's usual setting")
    job["name"] = verb.replace("_", "-")
    left = [p.raw({i}) for i, t in enumerate(toks) if (i in nums and i not in used and i not in said) or t["k"] in "SUNBH"]
    left += sorted({p.raw({i}) for i, t in enumerate(toks) if t["k"] == "w" and not _known(t["v"])})
    if left:
        p.unsupported.append(f"{', '.join(left)} (the {verb} generator takes no such input)")
    if verb == "spring" and re.search(r"\b(?:extension|tension|torsion|leaf|gas|constant[- ]force)\b", p.text, re.I):
        p.unsupported.append("only helical compression springs")
    return job


# ================================================================ parse
OWN = {"clevis": ("base", "ear", "lug", "cheek"), "channel": ("base", "side", "leg", "flange"), "bracket": ("leg", "arm", "flange", "plate", "back", "side", "angle", "anywhere"), "lever": ("pivot", "end", "arm", "handle"), "link": ("end", "eye", "arm"), "holder": ("base", "back", "plate"),
       "enclosure": ("wall", "floor", "side", "bottom", "top", "open"), "hook": ("arm", "back", "plate"), "pillow": ("base",), "peg": ("plate", "back"), "motor": ("base", "face", "plate", "leg"), "spacer": ("through", "center", "middle", "block"), "plate": ("through", "face"), "flange": ("face",), "disc": ("rest", "through"), "shaft": ("middle", "center", "long"), "block": ("through",)}          # a frame's own members, named without a number


def _leftovers(p):
    """atoms no rule used -> phrases for `unsupported`, objects -> context"""
    run, out, things = [], [], []

    size, heads = {}, set(re.split(r"[ -]", p.head["word"])) if p.head else set()
    for b in p.facts:
        if b["t"] == "box" and b.used and len(b["v"]) >= 2:
            size = {"square": abs(b["v"][0] - b["v"][1]) < 1e-9}

    def flush():
        if run:
            out.append(p.raw(set().union(*run)))
            run.clear()
    for sym, toks in p.atoms:
        if sym in ("_", ".", ",", ";", ":", "(", ")", "-", "/", "&", "+", "'") or sym.startswith("@"):
            flush()
        elif re.fullmatch(r"[A-Z]\d+", sym):
            run.append(toks)
            flush()
        elif sym in heads or sym in OWN.get(p.frame, ()) or sym == "square" and size.get("square") or sym in ("round", "cylindrical", "circular") and p.frame in ("disc", "flange", "spacer", "cap", "shaft", "peg"):
            flush()
        elif sym in OBJECTS or sym in ROUND:
            things.append(sym)
            flush()
        elif sym in FILL or sym in ("<=", ">=") and not run or all(w in FILL for w in sym.split("-")):
            flush()
        else:
            run.append(toks)
    flush()
    return out, things


_STRONG = re.compile(r"\b(?:strong|sturdy|heavy-duty|heavy duty|heavy|robust|stiff|rigid|beefy|tough)\b", re.I)


def _name(p):
    w = re.sub(r"[^a-z0-9]+", "-", (p.head["word"] if p.frame else "part").lower()).strip("-")
    return w or "part"


_END = r"(?:at|on|in|near) (?:each|both|either) ends?(?: of (?:it|the \w+))?"


_NUM = r"\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?(?:\s?(?:mm|cm|in(?:ch(?:es)?)?\b|\"))?"
_STUFF = r"(?:(?:(?:mild|stainless|cold[- ]rolled|galvani[sz]ed|cast|solid|flat|thick|thin|white|birch|metal|steel|alumini?um|brass|bronze|copper|titanium|oak|ply(?:wood)?|acrylic|delrin|pla|petg|abs|plastic|leather|\d{4}(?:-?t\d+)?)|\d+(?:[.,/]\d+)?\s?(?:mm|cm|in(?:ch)?|\")(?:\s(?:thick|dia(?:meter)?))?)\s+)*"
_FLAT = r"(?:(?:mounting|base|cover|adapter|end|back(?:ing)?|blanking|top)\s+)?(?:plates?|covers?|lids?|blanks?)"


def _discs(t):
    """a plate that is called round is a disc: "round steel plate 120 mm across", "a 100 mm round brass plate", "plate, round, 110 mm". The words change places, no number does"""
    R = r"(?:round|circular)"
    t = re.sub(rf"\b{R}\s+({_STUFF})(?:table\s*top|tabletop)\b", r"round \1plate", t, flags=re.I)
    t = re.sub(rf"\b{R}\s+({_STUFF})base\b(?!\s+(?:plate|for|of|with\s+a\s+(?:post|column)))", r"round \1plate", t, flags=re.I)
    t = re.sub(rf"(?<![\w.])({_NUM}) {R}\s+({_STUFF})({_FLAT})\b", r"\2round \3 \1 diameter", t, flags=re.I)
    t = re.sub(rf"\b{R}\s+({_STUFF})({_FLAT})\b(?!\s+(?:holder|stand|rack))", r"\1round \2", t, flags=re.I)
    t = re.sub(rf"\b({_FLAT})\s*,\s*{R}\b(?!\s+(?:hole|bar|rod|corner))", r"round \1", t, flags=re.I)
    if re.search(rf"\bdis[ck]\b|\bflange\b|\bround {_FLAT}", t, re.I):          # "90 mm dia x 10 mm": how wide it is, then how thick
        t = re.sub(rf"(?<![\w.])({_NUM})\s*(?:dia(?:meter)?|od|\u00d8)\.?\s*(?:x|by|\u00d7)\s*({_NUM})(?!\s*(?:x|by|\u00d7|\d))(?:\s+thick)?", r"\1 diameter, \2 thick", t, flags=re.I)
        t = re.sub(r"(\bdis[ck],?\s+)(\d+(?:\.\d+)?)\s*(mm|cm|in)?\s*(?:x|by|\u00d7)\s*(\d+(?:\.\d+)?)\s*(mm|cm|in)\b(?!\s*(?:x|by|\u00d7|\d))(?:\s+thick)?", lambda m: f"{m[1]}{m[2]} {m[3] or m[5]} diameter, {m[4]} {m[5]} thick", t, flags=re.I)
    return t


_ROUND_PART = re.compile(r"\b(?:spacer|washer|bush(?:ing)?|sleeve|ring|collar|stand-?off|ferrule|flange|tube)s?\b", re.I)


def reword(text):
    """the same words in an order the grammar knows: "one hole at each end for M8 screws" is one M8 hole at each end, and a flat strip with stated sizes is a plate. No number is added, left out or changed"""
    t = re.sub(rf"\b(holes?)((?:,| and)? (?:one )?{_END}),? (?:for|to take|to fit|sized for) (?:an? )?(M\d+(?:\.\d+)?)(?: (?:screws?|bolts?))?\b", r"\3 \1\2", text, flags=re.I)
    t = re.sub(rf"\b(holes?),? (?:for|to take|to fit|sized for) (?:an? )?(M\d+(?:\.\d+)?)(?: (?:screws?|bolts?))?,? ((?:one )?{_END})", r"\2 \1 \3", t, flags=re.I)
    t = re.sub(rf"\b((?:one |an? )?)(holes? {_END}),? ({_NUM})(?= ?(?:$|[,.;]|dia))(?: dia(?:meter)?)?", r"\1\3 \2", t, flags=re.I)
    t = re.sub(r"\bpass-through(?= holes?\b)", "clearance", t, flags=re.I)
    t = re.sub(r"\bhole (cent(?:er|re)|middle)(?=\s*(?:$|[,.;]))", r"hole in the \1", t, flags=re.I)
    if re.search(r"\bholes\b", t, re.I):          # both distances at a corner are the one number; holes along the middle stand in a row
        t = re.sub(r"(?<=\d)(\s*(?:mm|cm|in(?:ch(?:es)?)?|\")?)\s+(?:in(?:wards?)?\s+)?from\s+(?:(?:the|each|every|all|its)\s+)*(?:(?:four|4)\s+)?corners?\b", r"\1 from the edges, at the corners", t, flags=re.I)
        t = re.sub(r"\b(?:along|down) the (?:middle|cent(?:er|re)(?:\s?line)?)\b", "in a row", t, flags=re.I)
    if re.search(r"\b(?:box|case|enclosure|tray)\b", t, re.I):
        t = re.sub(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(mm|cm|in(?:ch)?)\s+cubed?\b", r"\1 x \1 x \1 \2", t, flags=re.I)
    t = _discs(t)
    if _ROUND_PART.search(t):
        t = re.sub(rf"(?<![\d.])(?<!\d )(?<!mm )(?<!in )\b(OD|ID)\b[\s:=]*({_NUM})(?![\d.])(?!\s*(?:OD|ID)\b(?!\s*[:=]?\s*\d))", r"\2 \1,", t, flags=re.I)
        t = re.sub(r",(\s*,)+", ",", t)
        if re.search(r"\b(?:outside|od|outer)\b", t, re.I):
            t = re.sub(r"(?<=\d)(\s*(?:mm|cm|in(?:ch(?:es)?)?|\")?\s+(?:inside|inner))\b(?!\s+(?:dia|wid|len))", r"\1 diameter", t, flags=re.I)
    return re.sub(r"\b(?:flat )?(?:strip|flat bar)(?= (?:\d|of (?:steel|alumin|brass|copper|metal)))", "plate", t, flags=re.I) if not re.search(r"\b(?:led|light|weather|rubber|power) strip", t, re.I) else t


def parse(text):
    if not isinstance(text, str) or not text.strip():
        raise BadJob("text must be a sentence describing one part")
    from . import shelf, timber
    way, rest = timber.asked(text)
    rest, wall = shelf.reword(rest)
    p = Parser(reword(rest))
    p.shelf = wall["shelf"]
    p.frame = p.head = None
    grammar(p)
    res = {"verb": "make", "module": "cad", "job": {}, "assumed": p.assumed, "missing": p.missing, "refused": None}
    if p.frame is None and p.find("bore") and p.find("mount"):
        p.frame, p.head = "holder", Fact("part", frame="holder", word="holder")
    two_bearings = re.search(r"\bshaft\b.*\b(?:two|2|pair of)\b[^.]*\bbearings?\b|\bbearings?\b.*\bshaft\b", text, re.I | re.S) and any(t["k"] == "W" for t in p.tok)
    if wall["behind"]:
        p.assume("context.behind", f"{wall['behind']}: {wall['said']}", "what the screws go into, as the request says")
    if wall["shelf"] and not wall["counted"]:
        p.assume("interfaces.leg.count", 2, "the number of screws into the shelf is not stated: two, MY CHOICE")
    if wall["deep"]:
        p.assume("context.depth", "the one length", "a shelf bracket with one length and no word for it: how deep it is")
    verb = p.frame[5:] if p.frame and p.frame.startswith("verb:") else "shaft_bearing" if two_bearings else None
    if verb:
        job = _verb_job(p, verb)
        res.update(verb=verb, job=job)
        res["refused"] = S.refusal({"missing": p.missing, "unsupported": p.unsupported})
        return res
    from .frames import FRAMES, Frame
    for f in p.find("holes"):          # one plain round hole with a stated diameter is a bore, not a screw pattern
        if f.get("n") in (None, 1) and f.get("d") and not any(f.get(k) for k in ("screw", "usc", "nominal", "pat", "corners", "ends", "tap", "csk", "cbore", "legs")) and (f.get("n") == 1 or f.get("center") or p.frame == "spacer"):
            f.used = True
            b = Fact("bore", d=f["d"], what="hole", own=True, **{k: f.get(k) for k in ("edge", "center", "depth", "end", "off")})
            b.at = f.at
            p.facts.append(b)
    fr = Frame(p)
    if p.frame is None:
        p.ask("part", "What part is it (for example a plate, an L bracket, a spacer, a pipe holder), with its main sizes and the load?")
    elif not p.unsupported or p.frame:
        FRAMES[p.frame](fr)
    fr.features()
    spec = {"schema": S.SCHEMA, "name": _name(p), "text": text, "material": None, "process": None, **fr.spec()}
    for f in p.find("limit"):
        f.used = True
        if f["key"] in spec["limits"] and spec["limits"][f["key"]] != f["v"]:
            p.unsupported.append(f"two values for {f['key']}")
        spec["limits"][f["key"]] = f["v"]
    for f in p.find("dim"):          # a wall thickness limit on any part
        if f.of == "wall" and f.a == "thickness":
            f.used = True
            if f.op == "min":
                spec["limits"]["min_wall_mm"] = f["v"]
            else:
                spec["stated_dims"].append({"what": "wall_thickness", "value": f["v"], "of": None, **({"op": "max"} if f.op == "max" else {})})
    _material(p, spec)
    procs = p.find("process")
    for f in procs:
        f.used = True
    if {f["v"] for f in procs} == {"laser", "sheet"}:          # cut flat, then bent
        procs = [f for f in procs if f["v"] == "sheet"]
        p.assume("context.cut", "laser", "the blank is laser cut and then bent")
    if len({f["v"] for f in procs}) > 1:
        p.unsupported.append("two processes (" + ", ".join(sorted({f["v"] for f in procs})) + ")")
    elif procs:
        spec["process"] = procs[0]["v"]
    _context(p)
    fr.no_load()
    strong = _STRONG.search(text)
    left, things = _leftovers(p)
    if strong:
        left = [x for x in (_STRONG.sub("", u).strip(" ,-") for u in left) if x]
        if not fr.loads:
            p.ask("load", f"How strong is {strong[0]!r}: what weight or force, and where?")
    if things:
        p.assume("context.things", sorted(set(things)), "named in the request, not modelled")
    for f in p.facts:
        if not f.used and f["t"] in ("holes", "bore", "dim", "box", "pat", "slot", "window", "load", "dist", "nema", "bearing", "feature", "mount", "step", "gridn", "lip"):
            left.append(p.raw(f.at))
        elif f["t"] == "load" and f.get("reach") and not f.get("placed"):
            left.append(f"load distance {f['reach']:g} mm")
        elif f["t"] == "holes" and f.get("edge_left"):
            left.append(f"hole {f['edge'][0]:g} mm from the edge")
        if f["t"] == "no" and (any(k["kind"] in ("bolt_pattern", "bore", "slot", "cavity") for k in fr.ifs) if f["w"] in ("hole", "pocket", "slot", "cutout") else any(k["kind"] in (f["w"], {"gusset": "rib"}.get(f["w"])) for k in fr.feats)):
            p.unsupported.append(f"{p.raw(f.at)}, but the part has some")
        elif f["t"] == "no" and f["w"] in ("rib", "gusset", "support", "rib or gusset", "weld"):
            p.unsupported.append(f"{p.raw(f.at)} (the spec has no key to forbid it)")
    seen = []
    for u in p.unsupported + [x for x in left if x.strip(" ,.;")]:
        if u not in seen:
            seen.append(u)
    if any(t.get("as_len") and any(i in f.at for f in p.facts if f.used and f["t"] in ("dim", "box", "pat", "bore", "slot", "window", "feature", "load", "limit")) for i, t in enumerate(p.tok)):
        unit = "inch" if p.default != 1.0 else "mm"
        p.assume("units", unit, f"numbers without a unit are read as {unit}")
    if any(f["t"] == "approx" for f in p.facts):
        p.assume("approximate", "exact", "`about` and `roughly` numbers are used as they are written")
    spec.update(assumed=p.assumed, missing=p.missing, unsupported=seen, derived=p.derived)
    try:
        for f in spec["interfaces"]:
            if f.get("role") == "fixed" and f.get("kind") in ("bolt_pattern", "pad"):
                f["backed"] = True if S.backed(text) is None and wall["behind"] in ("stud", "plugs") else S.backed(text)          # the boards on a stud wall are in front of its studs
        timber.settle(spec, text, way)
        if way and not spec.get("grain"):
            spec["unsupported"].append("grain")
        spec = S.validate(spec)
        g = S.ground(spec, text)
        if g["unused_numbers"]:
            spec["unsupported"] += [f"{n} (not understood)" for n in g["unused_numbers"]]
    except BadJob as e:
        if not (spec["missing"] or spec["unsupported"]):
            res["refused"] = str(e)
    res.update(job={"spec": spec}, assumed=spec["assumed"], missing=spec["missing"])
    res["refused"] = res["refused"] or S.refusal(spec)
    return res


def _material(p, spec):
    ms = p.find("material")
    for f in ms:
        f.used = True
    names = []
    for f in ms:
        if f["word"].lower() not in names:
            names.append(f["word"].lower())
    if not ms:          # "a turned brass leg ferrule": a name the grammar takes whole may hold the one metal that was asked for, and it must never be dropped without a word
        from .facts import materials
        head = re.split(r"\d|[,.;:]|\b(?:for|that|which|with|to|from|on|in|into|under|over|round|around|between|of)\b", str(spec.get("text") or ""), maxsplit=1, flags=re.I)[0]
        w = materials(head.lower())
        if len(w) == 1:
            names, ms = [w[0]], [Fact("material", v=_lookup(w[0]), word=w[0])]
    if not ms:
        p.assume("material", None, "no material stated: the generator chooses")
        return
    from .matdb import MATERIALS
    known = {_lookup(f["word"]) or f["v"] for f in ms}
    if len(known) > 1:
        p.unsupported.append(f"two materials ({', '.join(names)})")
        return
    key = known.pop()
    if key is None and ms[0]["word"].lower() == "plastic":          # a bare family name, as "steel" is
        spec["material"] = "PLA"
        p.assume("material", "PLA", "'plastic' is taken as PLA, the commonest grade (matdb.py)")
        return
    if key is None:
        p.unsupported.append(f"material {ms[0]['word']} (no record; the table has {', '.join(MATERIALS)})")
        return
    spec["material"] = key
    if re.search("galvani|zinc", ms[0]["word"].lower()):
        p.assume("context.finish", ms[0]["word"], "zinc coating is recorded only, no rule uses it")
    if ms[0]["word"].lower() == "pine":
        p.assume("material", key, "'pine' is taken as eastern white pine, the weaker of the two on record (matdb.py)")
    elif not re.search(r"\d", ms[0]["word"]) and re.sub(r"[\s-]+", "_", ms[0]["word"].strip().lower()) != key.lower():
        p.assume("material", key, f"{ms[0]['word']!r} is taken as {key}, the commonest grade (matdb.py)")


def _lookup(word):
    """what was written -> key of matdb.MATERIALS; None when there is no record (never the nearest one)"""
    from .matdb import resolve
    w = re.sub(r"\s+", " ", re.sub(r"plastic|galvani[sz]ed|zinc[- ]plated", "", word.lower())).strip()
    bare = re.sub(r"\b(?:aluminium|aluminum|alloy|stainless|steel|carbon|alu|aisi|sae|type|ss|t6(?:51)?)\b|(?<=\d)[- _]?[th]\d+\b", "", w).strip(" -")
    for x in (w, bare):
        try:
            return resolve(x) if x else None
        except KeyError:
            continue
    return None


def _context(p):
    for f in p.find("context"):
        f.used = True
        p.assume(f"context.{f['key']}" if f["key"] != "quantity" else "quantity", f.get("value") or p.raw(f.at), f["why"])
    for f in p.find("approx"):
        f.used = True
