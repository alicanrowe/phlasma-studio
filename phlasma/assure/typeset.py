"""A check's working, set the way a textbook sets it: \u03c3 and mm\u00b2 for sigma and mm2, a real fraction for a division, the run's numbers filled in, and the
source as a named link instead of a raw address.

    w = working(method, names={"F": 2000, ...}, value=2.69, unit="x")      # method: a record row's own text; names and the rest are optional
    w["pieces"]      [{"kind": "formula" | "numbers" | "text" | "link", "html": safe HTML, "text": the same in plain characters, "url": links only}]
    to_html(w)       the whole block, ready to put in a page; CSS holds the few rules it needs, all under .working

Everything from the record is escaped here; the HTML holds only span, b, i, sub, sup, p and a (https only). Numbers go into the formula's
places as the run recorded them; when one of them is not known, the line with numbers is left out."""
import ast
import html
import json
import os
import re

CSS = """.working p{margin:0 0 .5em}.working .formula,.working .numbers{font-size:1.06em;line-height:1.9;overflow-x:auto}.working i{font-style:italic}
.working sub,.working sup{font-size:.72em;line-height:0}.working .frac{display:inline-flex;flex-direction:column;vertical-align:middle;text-align:center;line-height:1.3;margin:0 .15em}
.working .frac>span+span{border-top:1px solid currentColor}.working .frac>span{padding:.08em .3em .12em}.working .frac>span:first-child{padding-bottom:.22em}.working .root{display:inline-block;border-top:1px solid currentColor;padding:.1em .15em 0;line-height:1.2}
.working .brk{display:inline-flex;align-items:center;vertical-align:middle;margin:0 .15em}.working .brk>b{align-self:stretch;margin:.1em 0;width:.28em;overflow:hidden;text-indent:-9em;font-weight:400}
.working .brk>b:first-child{border-left:1.3px solid;border-radius:100% 0 0 100%/50% 0 0 50%}.working .brk>b:last-child{border-right:1.3px solid;border-radius:0 100% 100% 0/0 50% 50% 0}.working .brk>span{padding:0 .05em}"""

GREEK = {"alpha": "\u03b1", "beta": "\u03b2", "delta": "\u03b4", "eta": "\u03b7", "theta": "\u03b8", "lambda": "\u03bb", "mu": "\u03bc", "nu": "\u03bd", "pi": "\u03c0", "rho": "\u03c1", "sigma": "\u03c3", "tau": "\u03c4", "phi": "\u03c6", "omega": "\u03c9"}
# names the generators write as one word -> (letter, what stands under it)
NAMES = {"Sh": ("S", "half"), "Th": ("T", "hand"), "Fh": ("F", "hand"), "At": ("A", "t"), "Sp": ("S", "p"), "Sy": ("S", "y"), "Sut": ("S", "ut"), "Ssy": ("S", "sy"), "Se": ("S", "e"), "Ks": ("K", "s"), "Kv": ("K", "v"), "Kf": ("K", "f"), "Wt": ("W", "t"),
         "Na": ("N", "a"), "mc": ("m", "c"), "L10": ("L", "10"), "L10h": ("L", "10h"), "ri": ("r", "i"), "ro": ("r", "o"), "ra1": ("r", "a1"), "ra2": ("r", "a2"), "rb1": ("r", "b1"), "rb2": ("r", "b2"), "a1": ("a", "1"), "C0": ("C", "0"), "P0": ("P", "0"), "L0": ("L", "0"), "D1": ("D", "1"), "d2": ("d", "2"), "d3": ("d", "3")}
UP = dict(zip("0123456789-", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b"))
FUNCS = ("sqrt", "min", "max", "ln", "sin", "cos", "tan", "abs")
SITES = {"omc-stepperonline.com": "StepperOnline"}
URL = re.compile(r"https?://[^\s<>\"')\]]+[^\s<>\"')\].,;:]")


def _n(v):
    """a number as the working shows it: four figures, no machine tails"""
    v = float(v)
    if v == 0:
        return "0"
    if abs(v) >= 1e7 or abs(v) < 1e-4:
        m, e = f"{v:.3e}".split("e")
        return f"{m.rstrip('0').rstrip('.')}\u00d710^{int(e)}"
    s = f"{v:.0f}" if abs(v) >= 1000 else f"{v:.4g}"
    return s.replace("-", "\u2212")


def _up(s):
    return re.sub(r"\^(-?\d+)(?![.\d])", lambda m: "".join(UP[c] for c in m[1]), s)


def _num(v):
    s = _n(v)
    return re.sub(r"\^(-?\d+)", lambda m: "<sup>" + m[1].replace("-", "\u2212") + "</sup>", s), _up(s)


def _name(n):
    """a variable as letter and index, as (html, text)"""
    if n in FUNCS:
        return n, n
    if n in GREEK:
        return f"<i>{GREEK[n]}</i>", GREEK[n]
    a, b = NAMES.get(n) or NAMES.get(n.split("_")[0]) or (n.split("_", 1) if "_" in n else (n, ""))
    a = GREEK.get(a, a)
    return f"<i>{html.escape(a)}</i>" + (f"<sub>{html.escape(b)}</sub>" if b else ""), a + (f"_{b}" if b else "")


# ---------------------------------------------------------------- formulas
def _plus(s):
    """2 T / (d b L), F/A + M c/I, d^4 -> what ast can read"""
    s = s.replace("^", "**").replace("[", "(").replace("]", ")").replace("'", "_")
    out, last = [], None
    for t in re.findall(r"\d+(?:\.\d+)?(?:e[+-]?\d+)?|[A-Za-z_]\w*|\*\*|[-+*/(),]|\S", s):
        operand = bool(re.match(r"[\w(]", t))
        if last and operand and (re.match(r"[\w)]", last)) and not (t == "(" and last in FUNCS):
            out.append("*")
        out.append(t)
        last = t
    # a product written with spaces belongs together under a slash: 2 T / (d b L) * x never occurs in the records, M c/I does
    return " ".join(out)


def _tree(s):
    try:
        t = ast.parse(s.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None
    ok = (ast.BinOp, ast.UnaryOp, ast.USub, ast.Name, ast.Load, ast.Constant, ast.Call, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
    if not all(isinstance(n, ok) for n in ast.walk(t)) or any(isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in FUNCS) for n in ast.walk(t)):
        return None
    return t if all(isinstance(n.value, (int, float)) for n in ast.walk(t) if isinstance(n, ast.Constant)) else None


def _names(t):
    return {n.id for n in ast.walk(t) if isinstance(n, ast.Name)} - set(FUNCS) - {"pi"}


def _rank(t):
    if isinstance(t, ast.BinOp):
        return {ast.Add: 1, ast.Sub: 1, ast.Mult: 2, ast.Div: 4, ast.Pow: 3}[type(t.op)]          # a fraction holds itself together
    return 2 if isinstance(t, ast.UnaryOp) else 4


def _round(h):
    """html in round brackets, as tall as what they hold: a pair of letters beside a fraction stands loose"""
    return f'<span class="brk"><b>(</b><span>{h}</span><b>)</b></span>' if 'class="frac"' in h or 'class="brk"' in h else f"({h})"


def _set(t, put):
    """(html, text) of a tree; put: {name: number} to fill in, or None for the letters"""
    def part(x, need):
        h, s = _set(x, put)
        r = _rank(x)
        plain = r >= need if not (isinstance(x, ast.BinOp) and isinstance(x.op, ast.Div)) else True
        return (h if r >= need else _round(h)), (s if plain and not (need > 1 and isinstance(x, ast.BinOp) and isinstance(x.op, ast.Div)) else f"({s})")
    if isinstance(t, ast.Constant):
        return _num(t.value)
    if isinstance(t, ast.Name):
        if put is not None and t.id in put and t.id != "pi":
            return _num(put[t.id])
        return _name(t.id)
    if isinstance(t, ast.UnaryOp):
        h, s = part(t.operand, 2)
        return "\u2212" + h, "\u2212" + s
    if isinstance(t, ast.Call):
        args = [_set(a, put) for a in t.args]
        h, s = ", ".join(a[0] for a in args), ", ".join(a[1] for a in args)
        return (f"\u221a<span class=\"root\">{h}</span>", f"\u221a({s})") if t.func.id == "sqrt" else (f"{t.func.id}{_round(h)}", f"{t.func.id}({s})")
    a, b, op = t.left, t.right, type(t.op)
    if op is ast.Div:
        (ah, as_), (bh, bs) = _set(a, put), _set(b, put)
        return f'<span class="frac"><span>{ah}</span><span>{bh}</span></span>', f"{part(a, 2)[1]} / {'(' + bs + ')' if isinstance(b, ast.UnaryOp) or isinstance(b, ast.BinOp) and not isinstance(b.op, ast.Pow) else bs}"
    if op is ast.Pow:
        (ah, as_), (bh, bs) = part(a, 4), _set(b, put)
        if isinstance(a, ast.BinOp) and isinstance(a.op, ast.Div):
            ah = _round(ah)
        return f"{ah}<sup>{bh}</sup>", as_ + (UP.get(bs) or f"^{bs}")
    if op in (ast.Add, ast.Sub):
        (ah, as_), (bh, bs) = part(a, 1), part(b, 1 if op is ast.Add else 2)
        sign = "+" if op is ast.Add else "\u2212"
        return f"{ah} {sign} {bh}", f"{as_} {sign} {bs}"
    (ah, as_), (bh, bs) = part(a, 2), part(b, 2)
    dot = put is not None or bs[0].isdigit() or not _names(b) and bs[0] == "("
    sign = " \u00d7 " if dot else "\u2009"
    return f"{ah}{sign}{bh}", f"{as_}{' × ' if dot else ' '}{bs}"


def formula(expr, names=None, left=None):
    """(html, text, filled html or None, filled text) of an expression in Python's or a textbook's ascii; None when it is not one"""
    t = _tree(expr) or _tree(_plus(expr))
    if t is None:
        return None
    lh, ls = _name(left) if left else ("", "")
    eq = (f"{lh} = ", f"{ls} = ") if left else ("", "")
    h, s = _set(t, None)
    used = _names(t)
    fill = None
    bare = any(isinstance(n, ast.Name) and n.id in FUNCS and not any(isinstance(c, ast.Call) and c.func is n for c in ast.walk(t)) for n in ast.walk(t))          # "sin phi" without brackets reads well and can't be worked out
    if used and names and used <= set(names) and not bare:
        fill = _set(t, names)
    return eq[0] + h, eq[1] + s, *(fill or (None, None)), t


# ---------------------------------------------------------------- prose
def _plain(s):
    """the record's shorthand for its own files and materials, as a reader knows them"""
    try:
        from ..app.checks import LABELS          # the window's names; outside the app the words stay as they are
    except ImportError:
        LABELS = {}
    for k, v in LABELS.items():
        s = s.replace(k, v)
    s = re.sub(r"\s*\[replayed from the cache[^\]]*\]", "", s)
    s = re.sub(r"\s*\((?:\w+/)*\w+\.(?:py|json)\)|,?\s*\b(?:\w+/)*\w+\.(?:py|json)\b", "", s)
    s = s.replace("not in that sheet's search excerpt", "not found in the part of that sheet that was read").replace("my choice", "a choice made here").replace(" used by the sketch verb", "").replace("goodman line", "Goodman line").replace("Lame thick", "Lam\u00e9 thick")
    return re.sub(r"\(\s*[,;]\s*", "(", s)


def _begin(s):
    """a capital for a sentence that starts with a word, none for one that starts with a letter of a formula"""
    w = re.match(r"(a(?= [a-z]{3})|[a-z]{2,})\b", s)
    return s[:1].upper() + s[1:] if w and w[0] not in GREEK and w[0] not in NAMES else s


def _chars(s):
    """units, Greek and signs in running text, as plain characters"""
    s = re.sub(r"\b(mm|cm|m|in)([234])(?=\b|K)", lambda m: m[1] + UP[m[2]], s)
    s = re.sub(r"\bum/m K\b", "\u03bcm/(m\u00b7K)", s)
    s = re.sub(r"\bW/m\u00b2\s?K\b", "W/(m\u00b2\u00b7K)", s)
    s = re.sub(r"\bum\b", "\u03bcm", s)
    s = re.sub(r"\b(N|kN) m\b", "\\1\u00b7m", re.sub(r"\bN mm\b", "N\u00b7mm", s))
    s = re.sub(r"(?<=\d) C\b(?! ?[=/0])", " \u00b0C", s)
    s = re.sub(r"(?<![\w.])-?\d+\.\d{4,}(?:e[+-]?\d+)?(?![\w.])|(?<![\w.])-?\d+(?:\.\d+)?e[+-]?\d+(?![\w.])", lambda m: _n(m[0]), s)
    s = s.replace("<=", "\u2264").replace(">=", "\u2265").replace("sqrt(", "\u221a(").replace(" +- ", " \u00b1")
    s = re.sub(r" x (?=\d|[A-Z][\^ ,)])", " \u00d7 ", s)
    s = re.sub(r"(?<=\d) (?:deg|degrees?)\b", "\u00b0", s)
    return re.sub(r"\b(" + "|".join(GREEK) + r")\b(?! Dynamics)", lambda m: GREEK[m[1]], s)


def prose(s):
    """(html, text) of running text with its small formulas' letters, indices and powers set"""
    s = _chars(s)
    s = re.sub(r"\b(?:[A-Za-z0-9]{3,}|[A-Za-z]+_[A-Za-z]+|mu)_\w+", lambda m: m[0].replace("_", " "), s).replace("NOT checked", "not checked")          # names from a program
    h = html.escape(s, quote=False)
    h = re.sub(r"(?<=[\w)\u0370-\u03ff'])\^(-?\d+(?:\.\d+)?|\w)", r"<sup>\1</sup>", h)
    h = re.sub(r"(?<![\w/.&;])(" + "|".join(sorted(NAMES, key=len, reverse=True)) + r")(?![\w'(])", lambda m: _name(m[1])[0], h)
    h = re.sub(r"(?<![\w/.&;<>])([A-Za-z])_(\w+)\b", lambda m: _name(m[0])[0], h)
    return h, _up(s)


def _site(url):
    host = re.sub(r"^www\.", "", re.match(r"https?://([^/]+)", url)[1])
    return SITES.get(host, host)


def links(text):
    """(text without its web addresses, [(name, url)]): a source named before its address keeps that name"""
    out = []
    for u in URL.findall(text):
        before = text[:text.index(u)]
        m = re.search(r"(?:^|[:;,(] ?)([A-Z][^:;,()]{3,80}?) (?:as printed in|as given (?:in|at|by)|from|in|at|on)\s*$", before)
        out.append((f"{m[1].strip()}, {_site(u)}" if m else _site(u), u))
        text = text.replace(u, "\0")
    text = re.sub(r"\s*(?:as printed in|as given (?:in|at|by)|from|in|at|on)?\s*\0", "", text)
    return re.sub(r"\(\s*\)", "", text), out


def _clauses(s, cut=",;:"):
    """the text cut at , ; : and brackets that stand outside round brackets of a formula"""
    out, depth, cur = [], 0, ""
    for c in s:
        depth += (c in "([") - (c in ")]")
        if depth <= 0 and c in cut:
            out.append(cur)
            cur = ""
        else:
            cur += c
    return [x.strip() for x in out + [cur] if x.strip()]


def _textbook(s):
    """the first formula written out in a sentence: (left, right, the words it was written in)"""
    for c in _clauses(s):
        m = re.search(r"(?:^|\s)([A-Za-z]\w{0,5}(?:_\w+)?'?) = (.+)", c)
        if not m:
            continue
        right = re.split(r" = | (?:on|at|for|with|where|against|over the|is)\b", m[2])[0].strip()
        t = _tree(_plus(right))
        if t is not None and isinstance(t, ast.BinOp) and all(n in GREEK or n in NAMES or re.fullmatch(r"[A-Za-z]{1,2}_?|[A-Za-z]{1,2}_\w+", n) for n in _names(t)) and len(_names(t)) >= 2:
            return m[1].replace("'", ""), right, f"{m[1]} = {right}"
    return None


def _given(s):
    """numbers a sentence gives to letters: "A 293.7 mm2, I 13519 mm4" -> {"A": 293.7, "I": 13519.0}"""
    return {m[1]: float(m[2]) for m in re.finditer(r"(?:^|[\s(,])([A-Za-z][\w]{0,2}) (-?\d+(?:\.\d+)?)(?=[\s,;)]|$)", s)}


def _split(method):
    """expression and explanation of "expr (why)" or "expr: why"; ("", method) when it does not start with a formula"""
    s = method.strip()
    if s.endswith(")"):
        depth = 0
        for i in range(len(s) - 1, -1, -1):
            depth += (s[i] == ")") - (s[i] == "(")
            if depth == 0:
                if i and s[i - 1] == " " and _tree(s[:i]) is not None:
                    return s[:i].strip(), s[i + 1:-1].strip()
                break
    a, _, b = s.partition(": ")
    if b and _tree(a) is not None and isinstance(_tree(a), (ast.BinOp, ast.Name)):
        return a, b
    return (s, "") if _tree(s) is not None else ("", s)


def working(method, names=None, value=None, unit="", source=""):
    """the pieces of one check's working, see the top of this file. source: more text whose addresses become links"""
    pieces, seen = [], set()

    def put(kind, h, t, **kw):
        if t.strip() and t not in seen:
            seen.add(t)
            pieces.append({"kind": kind, "html": h, "text": t, **kw})
    text, urls = links(_plain(method or ""))
    _, more = links(source or "")
    expr, why = _split(text)
    names = {**(names or {}), **_given(why)}          # what the row says itself is nearer than the design's list
    unit = {"x": "", "x safety factor": "", "x margin": ""}.get(unit, unit)
    end = (f" = {_num(value)[0]}" + (f" {html.escape(_chars(unit))}" if unit else ""), f" = {_num(value)[1]}" + (f" {_chars(unit)}" if unit else "")) if isinstance(value, (int, float)) else ("", "")
    perfect = not unit and isinstance(value, (int, float)) and abs(value) >= 1e4          # a ratio to an error of nothing says nothing
    f = formula(expr, names) if expr else None
    for _ in range(3):          # the formulas written out in the explanation
        book = None if f and _names(f[4]) else _textbook(why)
        g = formula(book[1], names, book[0]) if book else None
        if not g:
            break
        said = re.search(re.escape(book[2]) + r"( = -?\d[\d.]*(?: [A-Za-z%/]+(?: mm)?)?)?(?= |,|;|\)|$)", why)          # "... = 75.0 MPa": its own result belongs to it
        tail = prose(said[1]) if said and said[1] else ("", "")
        got = _value(g[4], names) if g[2] else None
        put("formula", g[0] + ("" if g[2] else tail[0]), g[1] + ("" if g[2] else tail[1]))
        if g[2]:
            lh, ls = _name(book[0])
            if not tail[1] and got is not None:
                mpa = " MPa" if book[0] in ("sigma", "tau") else ""          # every length here is in mm and every force in N
                tail = (f" = {_num(got)[0]}{mpa}", f" = {_num(got)[1]}{mpa}")
            put("numbers", f"{lh} = {g[2]}{tail[0]}", f"{ls} = {g[3]}{tail[1]}")
            if got is not None:
                names.setdefault(book[0], got)
        why = why.replace(said[0] if said else book[2], "", 1)
    if f and isinstance(f[4], ast.BinOp) and not perfect:
        if _names(f[4]):
            put("formula", f[0], f[1])
            if f[2]:
                put("numbers", f[2] + end[0], f[3] + end[1])
        else:
            put("numbers", f[0] + end[0], f[1] + end[1])
    why = re.sub(r"\s+([,;:.)])", r"\1", why)
    for s in _clauses(why, ";"):
        s = re.sub(r"(?:[,:] ?){2,}", ", ", s).strip(" ,:.")
        if s:
            put("text", *prose(_begin(s) + "."))
    for name, u in urls + more:
        if u not in seen and u.startswith("https://"):
            seen.add(u)
            pieces.append({"kind": "link", "html": f'<a href="{html.escape(u)}" rel="noopener noreferrer" target="_blank">{html.escape(name)}</a>', "text": name, "url": u})
    return {"pieces": pieces}


def to_html(w):
    return '<div class="working">' + "".join(f'<p class="{p["kind"]}">{"Source: " if p["kind"] == "link" else ""}{p["html"]}</p>' for p in w["pieces"]) + "</div>"


# ---------------------------------------------------------------- a run's own numbers
def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _value(t, known):
    """what an expression over known numbers comes to, or None"""
    import math
    f = {"sqrt": math.sqrt, "min": min, "max": max, "ln": math.log, "sin": math.sin, "cos": math.cos, "tan": math.tan, "abs": abs}
    if isinstance(t, ast.Constant):
        return float(t.value)
    if isinstance(t, ast.Name):
        return math.pi if t.id == "pi" else known.get(t.id)
    if isinstance(t, ast.UnaryOp):
        v = _value(t.operand, known)
        return None if v is None else -v
    args = [_value(x, known) for x in (t.args if isinstance(t, ast.Call) else (t.left, t.right))]
    if None in args:
        return None
    if isinstance(t, ast.Call):
        return float(f[t.func.id](*args))
    a, b = args
    try:
        return float({ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b, ast.Pow: lambda: a ** b}[type(t.op)]())
    except (ArithmeticError, TypeError):
        return None


def run_names(out):
    """{"": the design's own sizes and loads, <section name>: the same with that section's force, moment and shape} of a finished run's folder"""
    files = sorted(os.listdir(out)) if os.path.isdir(out) else []
    first = lambda end: next((d for d in (_load(os.path.join(out, f)) for f in files if f.endswith(end)) if d), {})
    man, known, todo = first(".verify.json"), {}, {}
    for k, v in {**(first(".design.json").get("params") or {}), **(man.get("params") or {})}.items():
        if isinstance(v, (int, float)):
            known[k] = float(v)
        elif isinstance(v, str) and _tree(v) is not None:
            todo[k] = _tree(v)
    stages = man.get("stages") or {}
    for r in stages.get("formulas") or []:
        if r.get("as") and _tree(str(r.get("expr"))) is not None:
            todo[r["as"]] = _tree(str(r["expr"]))
    for _ in range(len(todo)):
        for k, t in list(todo.items()):
            v = _value(t, known)
            if v is not None:
                known[k] = v
                del todo[k]
    done = {"": known}
    loads = {s["name"]: s for s in stages.get("section") or []}
    for s in _load(os.path.join(out, "verify", "work", "section.json")) or []:
        t = _tree(str(loads.get(s["name"], {}).get("load_n")))
        force = _value(t, known) if t is not None else None
        mine = {"M": s.get("moment_nmm"), "F": force, "Sy": s.get("yield_mpa")}
        done[s["name"]] = {k: v for k, v in mine.items() if v is not None}          # A, I and c stand in the row's own text
    return done
