"""report.md of a `make` run: a short plain-English account. Reads the make.json document only; adds no judgement of its own."""
import os


def _n(x):
    return f"{x:.4g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def _cell(x):
    return str(x).replace("|", "/").replace("\n", " ")


def _row(r):
    if isinstance(r.get("value"), (int, float)) and isinstance(r.get("limit"), (int, float)) and r.get("unit") not in ("pass", None):
        a, b = f"{_n(r['value'])} {r.get('unit') or ''}".strip() if abs(r["value"]) < 1e8 else "none in the part", f"{r.get('op', '')} {_n(r['limit'])} {r.get('unit') or ''}".strip()
    else:
        a, b = ("yes" if r["ok"] else "no") if r.get("unit") in ("pass", None) else _n(r.get("value")), "pass" if r.get("limit") is None or r.get("unit") in ("pass", None) else _n(r["limit"])
    return f"| {_cell(r.get('name'))} | {_cell(a)} | {_cell(b)} | {('yes, warning' if r.get('warning') else 'yes') if r['ok'] else '**NO**'} | {_cell(r.get('source') or '')} |"


def _fact(u):
    """one unmeasured fact in words, whatever form it comes in"""
    if not isinstance(u, dict):
        return str(u)
    what = u.get("fact_plain") or u.get("plain") or (f'"{u["quote"]}"' if u.get("quote") else u.get("name")) or "a fact without words"
    why = u.get("why") or u.get("method")
    return f"{what}: {why}" if why else what


def report(doc, out="."):
    s, spec = doc["status"], doc.get("spec") or {}
    L = [f"# {spec.get('name') or doc.get('generator') or 'Request'}: {s}", "", f"{doc['label'][0].upper() + doc['label'][1:]}.", ""]
    if spec.get("text"):
        L += ["> " + str(spec["text"]).replace("\n", "\n> "), ""]
    if s == "verified":
        if doc.get("generator"):
            L += [f"Made by the existing generator `{doc['generator']}`. Every requirement in its sealed record passes.", ""]
        else:
            L += [f"The part meets every requirement checked: design `{doc['winner']}`, {_n(doc['mass_g'])} g of {spec.get('material')}." + (" It is the lightest part this search found, which does not prove that no lighter one exists." if doc.get("params") else ""), "",
                  "Dimensions chosen by the search: " + ", ".join(f"{k} = {_n(v)}" for k, v in doc["params"].items()) + "." if doc.get("params") else "Every dimension was given or assumed by the reading, so nothing was searched.", ""]
    elif s == "refused":
        L += [f"No part was made because the request was not accepted. {str(doc['reason'])[:1].upper() + str(doc['reason'])[1:]}.", ""]
    else:
        L += [f"No part was made because no design tried meets every requirement. {str(doc['reason'])[:1].upper() + str(doc['reason'])[1:]}.", ""]
        d = doc.get("diagnosis") or {}
        if d.get("others"):
            L += ["The closest design also misses:", ""] + [f"- {x}" for x in d["others"]] + [""]
        if d.get("would_pass_with"):
            L += ["Changing one of these gives a design that passed the final check:", ""] + [f"- {r['plain']} ({r['candidate']}, {_n(r['mass_g'])} g)" for r in d["would_pass_with"]] + [""]
    rd = doc.get("readings") or {}
    if rd.get("spec") == "outside" and spec.get("text"):
        L += [f"The request was read by an outside reader (try {doc.get('tries', 1)}). " + ("A second, separate reading listed the facts of the request, and each was measured on the part (rows marked `fact`)." if rd.get("facts") else
              "There was no second reading, so a misreading of the request that keeps its numbers would not be noticed."), ""]
    if doc.get("grades"):
        L += ["Grades tried, because the request names none: " + "; ".join(f"{g['material']} {'passes' if g['passes'] else 'does not'}" for g in doc["grades"]) + ".", ""]
    if doc.get("clearances"):
        L += ["Screw holes: " + "; ".join(c["say"] for c in doc["clearances"]) + ".", ""]
    if doc.get("asked"):
        L += ["**Asked for in words.** What the request says beyond the shape, and what became of it:", "", "| the request says | kind | what became of it |", "|---|---|---|"] + [f"| {_cell(w['says'])} | {w['kind']} | {'**not done:** ' if w['state'] == 'open' else ''}{_cell(w['how'])} |" for w in doc["asked"]] + [""]
    if doc.get("unread"):
        L += ["**Words of the request that nothing here used:** " + "; ".join(f'"{x}"' for x in doc["unread"]) + ". If one of them matters to the part, say it with a size or a load.", ""]
    if doc.get("unmeasured"):
        L += ["**Not checked.** The request says this and no measuring tool here could confirm it on the part, so look at it yourself:", ""] + [f"- {_fact(u)}" for u in doc["unmeasured"]] + [""]
    told = [w["words"] for w in doc.get("asked") or []]
    warn = [w for w in doc.get("warnings") or [] if not any(str(w).startswith('"') and t in str(w) for t in told)]          # those stand in the table above
    if warn:
        L += ["**Warnings.** These do not stop the part, because they follow from what the request states or from a limit of the simulation:", ""] + [f"- {w}" for w in warn] + [""]
    if doc.get("feedback"):
        L += ["What the reader needs to know for another try:", ""] + [f"- {x}" for x in doc["feedback"]] + [""]
    if doc.get("rows"):
        weak = sorted([r for r in doc["rows"] if r["ok"] and isinstance(r.get("margin"), (int, float)) and (r.get("unit") == "x" or r.get("name") == "mass" or str(r.get("name")).startswith("deflection"))],
                      key=lambda r: r["margin"])[:3]
        if s == "verified" and weak:
            L += ["Closest to the limit: " + "; ".join(f"{r['name']} ({r['margin']:.2f}x)" for r in weak) + ".", ""]
        L += ["## Checks" + (f" ({doc['rows_are']})" if doc.get("rows_are") else ""), "", "| check | result | limit | met | from |", "|---|---|---|---|---|"] + [_row(r) for r in doc["rows"]] + [""]
    if doc.get("assumed"):
        L += ["## Assumed, not in the request", ""] + [f"- {a.get('key')}: {_n(a.get('value'))}. {a.get('why') or ''}".rstrip() if isinstance(a, dict) else f"- {a}" for a in doc["assumed"]] + [""]
    if doc.get("candidates"):
        L += ["## Designs tried", ""] + [f"- {c['id']}: " + ("used" if c["won"] else c["why_lost"]) + (f" ({_n(c['best_mass_g'])} g)" if c.get("best_mass_g") else "") for c in doc["candidates"]] + [""]
    if any(v for v in doc["files"].values()):
        L += ["## Files", ""] + [f"- {k}: `{os.path.relpath(v, out)}`" for k, v in doc["files"].items() if isinstance(v, str)] + [""]
    L += ["## What this does not show", "", "- Nothing was built or tested. Strength and stiffness are linear elastic simulation with typical material values.",
          "- Fatigue, impact, corrosion, weld or print quality, and the screws themselves are checked only where a row above says so.", "- Tolerances on the drawing are defaults and need an engineer's review.", ""]
    return "\n".join(L)


def write_report(doc, path):
    with open(path, "w") as f:
        f.write(report(doc, os.path.dirname(path) or "."))
    return path
