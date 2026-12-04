"""Data-handling guard. PHLASMA is meant to run on public, unclassified, non-export-controlled inputs. This scans text
inputs (and the job itself) for the markings that mean they are not, and says so before a record is made. It is a
tripwire, not a legal review: absence of a marking proves nothing, and a person still decides what may be processed."""
import os
import re

PATTERNS = [
    ("classified", r"\b(TOP SECRET|SECRET//|CONFIDENTIAL//|//NOFORN|\bNOFORN\b|\bSCI\b//|\bTS//)"),
    ("CUI", r"\b(CUI//|CONTROLLED UNCLASSIFIED INFORMATION|\bCUI\b(?! ?(?:ratio|file)))"),
    ("export control", r"\b(ITAR|International Traffic in Arms|EAR99|ECCN\s*\d[A-E]\d{3}|USML Category|Export[- ]Controlled|Distribution Statement [B-F]\b|DISTRIBUTION STATEMENT [B-F]\b)"),
    ("proprietary", r"\b(FOUO|FOR OFFICIAL USE ONLY|COMPANY PROPRIETARY|PROPRIETARY AND CONFIDENTIAL)\b"),
]
TEXT_EXT = {".json", ".txt", ".md", ".csv", ".cfg", ".yaml", ".yml", ".py", ".dxf", ".html", ".xml", ".net", ".toml", ".urdf", ".step", ".stp"}


def scan_text(text):
    hits = []
    for kind, pat in PATTERNS:
        for m in re.finditer(pat, text):
            hits.append(dict(kind=kind, match=m.group(0), at=m.start()))
    return hits


def scan_files(paths, base="."):
    """-> [{file, kind, match}], and the list of files that were not text and so were not scanned."""
    found, skipped = [], []
    for p in paths:
        fp = os.path.join(base, p)
        if not os.path.isfile(fp):
            continue
        if os.path.splitext(fp)[1].lower() not in TEXT_EXT:
            skipped.append(p)
            continue
        with open(fp, "r", errors="ignore") as f:
            txt = f.read(4_000_000)
        for h in scan_text(txt):
            found.append(dict(file=p, kind=h["kind"], match=h["match"]))
    return found, skipped
