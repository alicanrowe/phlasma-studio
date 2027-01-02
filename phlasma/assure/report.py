"""One self-contained HTML page (no network, no external files) and a Markdown twin for an evidence record.

The page is the app's window on paper: the same type, the same names, questions and answers for the same checks (read from phlasma.app when the page is made
from a finished run's folder; a plain version of the record's own words otherwise), on white paper: it is handed over and printed, like the drawings.
File hashes, the full seal, the software versions and the solvers' standing assumptions are in the record's own file, sealed_record.json. The working is set by typeset.py.
The seal stands last, where a signature goes."""
import base64
import html
import os
import re

from . import typeset as T

LABEL = {"verified_simulated": "verified by simulation", "verified_imported": "verified, imported number", "failed": "FAILED", "unverified": "UNVERIFIED"}
FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "fonts")
VERB = {"c_clamp": "clamp", "xy_stage": "stage"}          # designs whose name is not their generator's
CSS = """:root{--bg:#fff;--ink:#000;--mid:#555;--rule:#ccc;--fail:#b3300c}
*{box-sizing:border-box}html{background:var(--bg)}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "DM Sans",system-ui,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
main{max-width:46rem;margin:0 auto;padding:clamp(1.5rem,5vw,4rem) clamp(1rem,4vw,2rem) 4rem}
h1,h2,h3{font-family:"Space Grotesk","DM Sans",system-ui,sans-serif;font-weight:500;line-height:1.15;letter-spacing:-.01em;text-wrap:balance}
h1{font-size:clamp(2rem,6vw,3rem);margin:0 0 .75rem}h2{font-size:1.5rem;margin:3.5rem 0 1rem}h3{font-size:1.06rem;margin:0}
p{margin:0 0 .75rem;text-wrap:pretty}a{color:inherit;text-underline-offset:.2em}.mid{color:var(--mid)}.lead{font-size:1.2rem;line-height:1.45}.fail,.fail .v{color:var(--fail)}
ol,ul{list-style:none;margin:0;padding:0}li{border-top:1px solid var(--rule);padding:.9rem 0 1rem;break-inside:avoid}
.top{display:flex;justify-content:space-between;gap:1rem;align-items:baseline}.v{font-variant-numeric:tabular-nums;white-space:nowrap}.top+p{margin:.15rem 0 0}
.bar{position:relative;height:4px;margin:.7rem 0 .1rem}.bar b,.bar u,.bar i{position:absolute;top:0;bottom:0}.bar b{left:0;background:var(--ink)}.bar i{left:40%;width:1px;top:-4px;bottom:-4px;background:var(--mid)}
.fail .bar b{background:var(--fail)}.fail .bar u{background:repeating-linear-gradient(135deg,var(--fail) 0 1px,transparent 1px 4px)}
.fig{position:relative;margin:2rem 0}.fig img{display:block;width:100%}.fig i{position:absolute;transform:translate(-50%,-50%);font:500 .8rem/1.5rem "DM Sans",sans-serif;width:1.5rem;text-align:center;background:var(--bg);border:1px solid var(--ink);border-radius:50%}
.shot{margin:2rem 0;background:#000}.shot img{display:block;width:100%;height:auto;max-height:30rem;object-fit:contain}.shot.both+.lines{display:none}.lines{margin:2rem 0}.lines svg{display:block;width:100%;max-height:26rem}
.work li{break-inside:auto}.work h3{margin-bottom:.4rem;break-after:avoid}.formula{break-after:avoid}.small{font-size:.86rem;line-height:1.5;color:var(--mid)}.small p{margin:0 0 .5rem;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.3rem 1.25rem;margin:0;font-size:.86rem;color:var(--mid)}dt,dd{margin:0;overflow-wrap:anywhere}dd{min-width:0}
.rec{margin-top:3.5rem;border-top:1px solid var(--rule);padding-top:1rem}.rec summary{cursor:pointer;color:var(--mid);min-height:1.5rem}.rec[open] summary{color:var(--ink);margin-bottom:1rem}.rec .seal{margin-top:1.5rem}
.seal{margin-top:3.5rem;border-top:1px solid var(--rule);padding-top:1rem}.seal span{overflow-wrap:anywhere}
@media(max-width:34rem){.top{flex-direction:column;gap:.1rem}dl{grid-template-columns:1fr}dd{margin-bottom:.4rem}}
@media print{:root{--bg:#fff;--mid:#444;--rule:#bbb}@page{margin:16mm}.rec::details-content{content-visibility:visible;display:block;block-size:auto}.shot{background:none}.shot img{max-width:60%}.shot.both{display:none}.shot.both+.lines{display:block;margin:1rem 0}.lines{margin:1rem 0}.lines svg{max-height:70mm}body{font-size:10.5pt}main{max-width:none;padding:0}h1{font-size:26pt}h2{font-size:15pt;margin-top:2rem;break-after:avoid}.lead{font-size:13pt}}"""


def _e(x):
    return html.escape(str(x))


def _num(x, d=3):
    return "" if x is None else (f"{x:.{d}g}" if isinstance(x, float) else str(x))


def _fonts():
    """the app's two typefaces inside the page, so that it looks the same with no network; without the files the system's own type is used"""
    out = ""
    for name, file in (("Space Grotesk", "SpaceGrotesk-var-latin.woff2"), ("DM Sans", "DMSans-var-latin.woff2")):
        try:
            with open(os.path.join(FONTS, file), "rb") as f:
                out += f'@font-face{{font-family:"{name}";font-weight:100 1000;src:url(data:font/woff2;base64,{base64.b64encode(f.read()).decode()}) format("woff2")}}'
        except OSError:
            continue
    return out


UNITS = {"x allowable": "times the strength it needs", "x need": "times the torque it needs", "T/W": "times its own weight", "MAC": "of the wing chord",
         "free fraction of travel": "of the travel is clear", "clashes": "collisions", "x published power": "times the power real fans publish",
         "kgf": "kg of thrust", "deg": "degrees", "min": "minutes", "pass": "", "C": "\u00b0C"}


def _g(x):
    """a number the way a person writes it"""
    if x is None:
        return ""
    x = float(x)
    return f"{x:.0f}" if abs(x - round(x)) < 5e-4 and abs(x) < 1e6 else (f"{x:.1f}" if abs(x) >= 100 else f"{x:.3g}")


def _unit(text, u):
    return text + "\u00d7" if u == "x" or u.startswith("x ") and u not in UNITS else f"{text} {UNITS.get(u, u)}".strip()


def _plain_row(r):
    """a check in the record's own words, for a record that no generator of ours made or a page made outside the app"""
    res = r.get("result") or {}
    st = "pass" if r["status"].startswith("verified") else "fail" if r["status"] == "failed" else "open"
    v, lim, op = res.get("value"), res.get("limit"), res.get("op") or ">="
    yes = v is None or lim is None or res.get("unit") == "pass"
    p = (r.get("safety") or {}).get("p_pass")
    name, ask = r.get("plain") or r["text"], r["text"] if r.get("plain") and r["plain"] != r["text"] else ""
    m = re.match(r"Mechanism check '(\w+)' passes", r["text"])
    if m:
        try:
            from ..app.checks import MECH
        except ImportError:
            MECH = {}
        name, ask = MECH.get(m[1], (m[1].replace("_", " ").capitalize(), ""))
    row = {"id": r["id"], "name": name, "question": ask, "status": st, "value": v, "limit": lim, "op": op, "unit": res.get("unit") or "", "yes_no": yes, "source": ""}
    row["value_text"] = (f"{100 * p:.0f}% likely to pass" if p is not None else "No" if st == "fail" else "Yes") if yes else _unit(_g(v), row["unit"])
    row["limit_text"] = "" if yes else ("at most " if op[0] == "<" else "at least ") + _unit(_g(lim), row["unit"] if row["unit"] not in UNITS else "")
    return row


def _rows(rec, run):
    """-> (rows, names of checks that had nothing to look at). In a finished run's folder these are the window's own checks: same names, questions, values and count"""
    reqs = {r["id"]: r for r in rec.get("requirements", [])}
    name = str((rec.get("design") or {}).get("name") or "")
    rows, skipped = None, []
    if run:
        try:
            from ..app import checks as C, words as W
            verb = VERB.get(name, name)
            rows, info = C.load(run, verb, {})
            if not info or info["digest"] != (rec.get("seal") or {}).get("digest"):          # the folder holds another record than the one on this page
                rows = None
            else:
                skipped = info["skipped"]
                for c in rows:
                    W._check(c, {}, None)
        except (ImportError, AttributeError, KeyError, TypeError, ValueError):
            rows = None
    if rows is None:
        return [_plain_row(r) for r in reqs.values()], []
    for c in rows:
        c.setdefault("short", None)
        plain = _plain_row(reqs[c["id"]])
        if c.get("unit") == "x" and isinstance(c.get("value"), (int, float)) and c["value"] >= 1e4:          # a ratio to an error of nothing
            c.update(yes_no=True, value_text="Yes", limit_text="")
        for k in ("name", "value_text", "limit_text"):
            c[k] = c.get(k) if c.get(k) is not None else plain[k]
    return rows, skipped


def _bar(c):
    """how the number stands to its limit: the line is the limit, and a longer bar is always the safer one"""
    v, lim = c.get("value"), c.get("limit")
    if c.get("yes_no") or not isinstance(v, (int, float)) or not isinstance(lim, (int, float)) or v < 0 or lim <= 0:
        return ""
    r = (lim / v if v else 9.0) if c["op"][0] == "<" else v / lim
    x = 40 * min(r, 2.5)
    short = f'<u style="left:{x:.1f}%;width:{40 - x:.1f}%"></u>' if x < 40 else ""
    return f'<div class="bar"><b style="width:{x:.1f}%"></b>{short}<i></i></div>'


def _room(c):
    """how many times over the limit is met; the tightest check is read first. A yes or no comes after every number"""
    v, lim = c.get("value"), c.get("limit")
    if c.get("yes_no") or not isinstance(v, (int, float)) or not isinstance(lim, (int, float)):
        return float("inf")
    return (lim / v if v > 0 else 1e9) if c["op"][0] == "<" else (v / lim if lim > 0 else 1e9)


def _answer(c):
    """the value in the answer's own words: "Yes", or "Yes: 2.1x, at least 2x" """
    yes = "No" if c["status"] == "fail" else "Yes"
    if c.get("limit") == 0 and c.get("value") == 0 and c["op"][0] == "<" and not str(c.get("question")).startswith("Can "):
        return f"{yes}: none found"
    if c.get("actual_text"):
        return f"{yes}: {c['actual_text']}" + (f" ({c['asked_text']})" if c.get("asked_text") else "")
    return yes if c.get("yes_no") or c["value_text"] in ("Yes", "No") else f"{yes}: {c['value_text']}" + (f", {c['limit_text']} needed" if c["limit_text"].startswith("at least") else f", {c['limit_text']} allowed" if c["limit_text"] else "")


def _given(r):
    """what a row takes as given and what it warns of, in plain words"""
    a = (r.get("result") or {}).get("assumes") or ""
    a = re.sub(r"(?:is|are) the (?:judge|checks)(?:'s)+ default", "is our usual one", str(a))
    a = re.sub(r"\bmanifest\b", "design", re.sub(r"(?:are )?the manifest's", "as entered", str(a)))
    warn = [w.strip(" ;") for w in re.findall(r"WARNING: (.*?)(?=; WARNING|$)", r.get("text", ""))]
    return ([f"Takes as given: {a.rstrip('. ')}."] if a and not re.match(r"inputs (?:are )?as entered", a) else []) + [f"Warning: {w.rstrip('. ')}." for w in warn]


# a requested part's checks, by the words of their method in the record: (the formula it is worked out with, where it comes from). The sources are those of the rules in request/judge.py
SHEAR = "a metal yields in shear at 0.577 of its yield strength: distortion energy, Shigley ch. 5"
BASIS = [(r"Tsai-Hill", "n = Y_t / sigma", "finite elements on the finished model, linear elastic and stiffer along the grain than across it; \u03c3 is the pull across the grain that uses up as much of the wood by the Tsai-Hill criterion, strengths from the Wood Handbook, FPL-GTR-282"),
         (r"highest von Mises", "n = S_y / sigma", "finite elements on the finished model, linear elastic; \u03c3 is the highest von Mises stress, distortion energy, Shigley ch. 5"),
         (r"^N/A \+ M c/I", "sigma = sqrt((N / A + M * c / I) ** 2 + 3 * (1.5 * V / A) ** 2)", "beam formulas, and von Mises stress, Shigley ch. 5"),
         (r"bearing on the members", "sigma = F / (t * d)", "Shigley ch. 8, bearing on the members"),
         (r"^two shear planes.*wood", "tau = F / (2 * L * t)", "two shear planes in the wood, with L from the hole's edge; strengths from the Wood Handbook, FPL-GTR-282"),
         (r"^two shear planes", "tau = F / (2 * L * t)", f"two shear planes, with L from the hole's edge as AISC measures it; {SHEAR}"),
         (r"mm ring x", "tau = F / (pi * D * t)", f"shear round the washer's edge; {SHEAR}"),
         (r" N pull and .* N shear on ", "sigma = sqrt((F / A) ** 2 + 3 * (V / A) ** 2)", "ISO 898-1, class 8.8 and the thread's stress area; von Mises stress, Shigley ch. 5"),
         (r"^\d+ mm3 of .* g/cm3", "m = V * rho", "the finished model's volume and the material's listed density"),
         (r"largest movement of any point", "", "finite elements on the finished model, linear elastic"),
         (r"largest change from \d+ to \d+ tets", "", "our own limit")]
WHERE = {"hubs.com": "Hubs (Protolabs Network), How to design parts for CNC machining"}          # a page is named, not just its address
VAGUE = ("a design rule", "assumed, not asked for", "what you asked for")          # these say who set a limit, not where the working comes from


def _told(c, r):
    """the working of a requested part's check: what was done, the formula with this run's numbers, and its source"""
    told, raw = c.get("told") or {}, c.get("sealed") or c
    how = str(raw.get("method") or r.get("method") or "")
    expr, src = next(((e, s) for p, e, s in BASIS if re.search(p, how)), ("", ""))
    out = f"<p>{T.prose(told['method'])[0]}</p>" if told.get("method") else ""
    if expr:
        left, right = expr.split(" = ")
        f = T.formula(right, left=left)
        out += f'<div class="working"><p class="formula">{f[0]}</p></div>'
        m = re.match(r"(?:M[\d.]+: )?([\d.]+ N .*?MPa.*?|two shear planes .*?MPa) against (?:0\.577 x |class [\d.]+ yield )?([\d.]+)", how)
        if m:
            said = re.sub(r"\s*\([^()]*\)", "", m[1])
            said = said[:1].upper() + said[1:].replace(" x ", " \u00d7 ") + ", against " + ("0.577 \u00d7 " if "0.577 x" in how else "") + m[2] + " MPa"
            out += f"<p>{T.prose(said)[0]}.</p>"
    cited = [f'<a href="{_e(s["url"])}">{_e(WHERE.get(s["title"], s["title"]))}</a>' if str(s.get("url") or "").startswith("https://") else _e(s["title"]) for s in told.get("sources") or []] if not src else [_e(src)]
    if src.startswith("our own"):
        return out + "<p>The limit is our own; no standard sets one.</p>"
    if cited:
        return out + f"<p>Source: {'; '.join(cited)}.</p>"
    return out + ("<p>The limit is what you asked for.</p>" if raw.get("source") == "what you asked for" else "")


def _about(rec, run):
    """(title, what was asked) as the app names them, from the run's own card when there is one"""
    d = rec.get("design") or {}
    card = T._load(os.path.join(os.path.dirname(os.path.abspath(run)), "app.json")) if run else None
    card = card if isinstance(card, dict) else {}
    name = str(d.get("name") or "Design").replace("_", " ")
    return card.get("title") or name[:1].upper() + name[1:], d.get("sentence") or card.get("request") or ""


UNIT = r"(?:N|kN|mm|cm|m|in|ft|g|kg|lb|oz|h|hours?|rpm|MPa|GPa|W|V|A|cycles|times|turns|\u00b0)"


def readable(text):
    """plain text of the page: 2000 N as 2,000 N, and a number never parted from its fraction or its unit at the end of a line"""
    text = re.sub(rf"(?<![\w.,#/-])(\d{{1,3}})(\d{{3}})(?=[ \u00a0]{UNIT}(?!\w))", r"\1,\2", text)
    text = re.sub(r"(?<![\d/])(\d+) (?=\d+/\d+(?!\d))", "\\1\u00a0", text)
    return re.sub(rf"(?<=\d) (?={UNIT}(?![\w]))", "\u00a0", text)


def _s(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def _shot(path):
    """a picture from disk as a data: address, so the page stays one file"""
    try:
        with open(path, "rb") as f:
            return f"data:image/{os.path.splitext(path)[1][1:].replace('jpg', 'jpeg')};base64,{base64.b64encode(f.read()).decode()}"
    except (OSError, TypeError):
        return None


def to_html(rec, findings=None, image=None, callouts=None, run=None, rows=None, about=None, shot=None, lines=None, uncovered=None, unchecked=None):
    """the page. run: the folder of the finished run the record came from, for the window's own names and the numbers in the formulas.
    From the app: rows (the window's own checks), about (title, what was asked), shot (path of the window's picture of the part), lines (the same part as an SVG line
    drawing, which is what gets printed) and uncovered (what the checks don't cover)"""
    d, s, reqs = rec.get("design") or {}, rec.get("seal") or {}, {r["id"]: r for r in rec.get("requirements", [])}
    title, asked = about if about and about[0] else _about(rec, run)
    asked = asked or ""
    asked = re.sub(r"(?<=\d) (?=(?:[a-zA-Z]{1,3}|hours?|kilos?)\b)", "\u00a0", asked)          # a number keeps its unit on the same line
    rows, skipped = (list(rows), []) if rows else _rows(rec, run)
    if not all("group" in c for c in rows):          # the window's rows come in its own order (app/words.py rank), which this page keeps
        rows.sort(key=lambda c: (c["status"] != "fail", _room(c)))
    own, rows = [c for c in rows if c.get("self") and c["status"] == "pass"], [c for c in rows if not (c.get("self") and c["status"] == "pass")]          # the program's checks of its own work stand apart and aren't counted
    done, open_ = [c for c in rows if c["status"] != "open"], [c for c in rows if c["status"] == "open"]
    bad = [c for c in done if c["status"] == "fail"]
    verdict = ("No check has been run." if not done else f"All {len(done)} checks pass." if not bad and len(done) > 1 else "The check passes." if not bad else f"{_s(len(bad), 'check')} of {len(done)} {'fails' if len(bad) == 1 else 'fail'}: {'; '.join(c['name'] for c in bad)}.")
    if unchecked and done and not bad:          # a part nobody gave a load: said in the verdict itself, as the window does
        verdict = f"{verdict.rstrip('.')}, {unchecked} not checked."
    names = T.run_names(run) if run else {"": {}}
    picture = _shot(shot)
    marks, items, work = [], [], []
    for k, c in enumerate(done, 1):
        r, at = reqs[c["id"]], (callouts or {}).get(c["id"])
        if at and image:          # the same number sits on the picture where that part is
            marks.append(f'<i style="left:{100 * at[0]:.2f}%;top:{100 * at[1]:.2f}%">{k}</i>')
        q = c.get("question") or ""
        items.append(f'<li{" class=fail" if c["status"] == "fail" else ""}><div class="top"><h3>{f"{k}. " if at and image else ""}{_e(c["name"])}</h3><span class="v">{_e(c.get("short") or c["value_text"])}</span></div>'
                     f'<p class="mid">{_e(q) + " " if q else ""}{_e(_answer(c).replace("mm2", "mm" + T.UP["2"]).replace("mm3", "mm" + T.UP["3"]))}.</p>{_bar(c) if c.get("kind") != "match" else ""}</li>')
        m = re.search(r"'([^']+)'", r.get("text", ""))
        res = r.get("result") or {}
        w = T.working(r.get("method") or "", names.get(m[1] if m else "", names[""]), res.get("value"), res.get("unit") or "", c.get("source") or "")
        cited = c.get("source") or r.get("source") or ""
        if c.get("told") and (c.get("sealed") or c).get("source") in VAGUE:
            work.append((c["name"], _told(c, r) + "".join(f"<p>{T.prose(x)[0]}</p>" for x in _given(r)), ""))
            continue
        linked = any(p["kind"] == "link" for p in w["pieces"])
        work.append((c["name"], T.to_html(w) if w["pieces"] else "", "".join(f"<p>{T.prose(x)[0]}</p>" for x in _given(r)) + (f"<p>{'Also from' if linked else 'Source'}: {_e(cited)}.</p>" if cited and not all(x in " ".join(p["text"] for p in w["pieces"]) for x in cited.split("; ")) else "")))
    blocks, seen = [], {}
    for name, h, more in work:          # nine mechanism checks are worked out in one way: say it once, under all their names
        if h + more in seen:
            seen[h + more].append(name)
        else:
            seen[h + more] = [name]
            blocks.append(h + more)
    working = "".join(f'<li><h3>{_e("; ".join(seen[b]))}</h3>{b}</li>' for b in blocks if b)
    sb, dh = (rec.get(k) or {} for k in ("solver_benchmarks", "data_handling"))
    cases = sb.get("cases") or []
    trust = [_e(x) for x in uncovered or rec.get("limits_of_this_record", [])]
    if cases:
        trust.append(f"The solvers were run on {_s(len(cases), 'textbook problem')} with known answers: {'all came out right' if sb.get('pass_') else '<span class=fail>not all came out right</span>'}.")
    trust += [_e(w["text"]) + (f" Accepted because: {_e(w['override'])}." if w.get("override") else "") for w in rec.get("rule_warnings", [])]
    facts = [("Record", f"{d.get('name') or ''} {d.get('revision') or ''}, {d.get('date') or ''}".strip(" ,")), ("Supersedes", d.get("supersedes")), ("Result", str(rec.get("status") or "").replace("_", " ")), ("Kind of data", None if dh.get("declared_class") in (None, "public-unclassified") else dh["declared_class"])]          # the code and library versions, and what the solvers assume whether or not this part uses it, are for a machine: they stand in the record's own file
    checked = ""
    if findings is not None:
        wrong = [f for f in findings if not f["ok"]]
        checked += (f"<p>This record was read back and checked {_s(len(findings), 'way')}: {'nothing was wrong' if not wrong else 'something is wrong'}.</p>" + "".join(f'<p class="fail">Wrong: {_e(f["text"])}.</p>' for f in wrong))
    proof = f"""<p class="mid">What someone needs to run it again is in sealed_record.json: every input, the versions of the code, what the solvers take as given, and a fingerprint of every file.</p><dl>{''.join(f'<dt>{_e(k)}</dt><dd>{_e(v)}</dd>' for k, v in facts if v)}</dl>
<div class="small" style="margin-top:1.5rem">{checked}</div>
""" if s.get("digest") else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light">
<title>{_e(title)}: check report</title><style>{_fonts()}{CSS}{T.CSS}</style></head><body><main>
<h1>{_e(title)}</h1>{f'<p class="lead mid">{_e(asked)}</p>' if asked else ''}
<p class="lead{' fail' if bad else ''}">{_e(verdict)}</p>
<p class="mid">Everything here is calculated. Nothing has been built, tested or measured{'' if not open_ else f', and {_s(len(open_), "question")} {"is" if len(open_) == 1 else "are"} still open'}.</p>
{f'<div class="shot{" both" if lines else ""}"><img alt="{_e(title)}" src="{picture}"></div>' if picture else ''}{f'<div class="lines">{lines}</div>' if lines else ''}
{f'<div class="fig"><img alt="The design, seen from outside" src="{image}">{"".join(marks)}</div>' if image else ''}
<h2>{_s(len(done), 'check')}</h2><p class="mid">{"Strength and function come first, the tightest of them at the top, then rules of thumb. " if any(c.get("group") == "rule" for c in done) else "The tightest comes first. " if len(done) > 1 else ""}The line on each bar is the limit. A bar that reaches past it passes, and longer is safer.</p><ol>{''.join(items)}</ol>
{'<h2>Checks of the files and the calculation</h2><p class="mid">The program checks its own work too. These say nothing about the part, so they are not counted above.</p><ul>' + ''.join(f'<li>{_e(c["name"])}: {_e(re.sub(r"^Yes: ", "", _answer(c)).lower() if _answer(c) == "Yes" else re.sub(r"^Yes: ", "", _answer(c)))}.</li>' for c in own) + '</ul>' if own else ''}
{f'<p class="small">Not counted, because this design has nothing for them to look at: {_e("; ".join(skipped))}.</p>' if skipped else ''}
{'<h2>Still open</h2><ul>' + ''.join(f'<li><h3>{_e(c["name"])}</h3><p class="mid">{_e((reqs[c["id"]].get("result") or {}).get("why") or c.get("question") or "Calculation alone cannot settle this.")}</p>{"".join(f"<p class=mid>{_e(x)}</p>" for x in _given(reqs[c["id"]]))}</li>' for c in open_) + '</ul>' if open_ else ''}
<h2>The working and its sources</h2><ol class="work">{working}</ol>
<h2>How far to trust it</h2><ul>{''.join(f'<li>{x}</li>' for x in trust)}</ul>
{'<details class="rec"><summary>Evidence record</summary>' if proof else ''}{proof}<div class="seal small">{f'<p>Previous revision: {_e(s["prev_digest"])}</p>' if s.get('prev_digest') else ''}{f'<p>Signed with key {_e(s.get("public_key"))}</p>' if s.get('signature') else ''}<p>Seal <span>{_e(s['digest'][:12] + ', in full in sealed_record.json' if s.get('digest') else 'none: this page was made from the run itself, which has no sealed record')}</span></p></div>{'</details>' if proof else ''}
</main></body></html>"""


def to_markdown(rec, findings=None):
    d = rec.get("design", {})
    L = [f"# Evidence record: {d.get('name')} {d.get('revision')}", "", *([f"Supersedes: {d['supersedes']}", ""] if d.get("supersedes") else []), f"Design status: **{rec.get('status')}**  (counts {rec.get('counts')})", ""]
    L += ["| ID | Requirement | Status | Method | Result |", "|---|---|---|---|---|"]
    for r in rec.get("requirements", []):
        sf, a = r.get("safety") or {}, (r.get("result") or {}).get("assumes")
        L.append(f"| {r['id']} | {r['text']} | {LABEL[r['status']]} | {r.get('method') or 'none'}{'. Assumes: ' + str(a) if a else ''} | {('P(pass) ' + _num(sf.get('p_pass'))) if sf.get('p_pass') is not None else ''} |")
    L += ["", "Still assumed (not measured): " + (", ".join(rec.get("calibration", {}).get("still_assumed", [])) or "none"), ""]
    if findings is not None:
        L += ["## Verification", ""] + [f"- {'PASS' if f['ok'] else 'FAIL'}: {f['text']}" for f in findings]
    s = rec.get("seal") or {}
    L += ["", f"Seal: `{s.get('digest', 'not sealed')}`"]
    return "\n".join(L) + "\n"
