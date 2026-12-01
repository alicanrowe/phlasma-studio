#!/usr/bin/env python3
"""Adds a "working on" panel (live Organon hub tasks) to the existing tower screen, C:\\tower-screen.

  python apply_to_tower_screen.py C:\\tower-screen            apply (backs up collector.py and screen\\index.html first)
  python apply_to_tower_screen.py C:\\tower-screen --revert   put the backups back

It edits exact lines and stops without writing anything if one of them is not found (the screen was changed since this was
written). The collector asks the local router for the hub context every 3 s with the access code read from the file named
by hub_code_file in sources.json (default C:\\router\\data\\access_code); the code is never sent anywhere else. The panel
shows up to four running tasks (title, owner, progress, latest detail, elapsed) and how many are waiting.
Standard library only. Restart the collector afterwards (the watchdog does that if it is ended).
"""
import shutil, sys
from pathlib import Path

COLLECTOR = [
    ('STATE = {}\n', 'STATE = {}\nHUB = {"ok": False, "tasks": [], "waiting": 0, "recent": [], "ts": 0}  # live tasks from the Organon hub\n'),
    ('class H(SimpleHTTPRequestHandler):', '''def hub_loop():
    """Poll the local Organon router for what is being worked on. Read-only; never blocks the screen."""
    url = CFG.get("hub_url", "http://127.0.0.1:8790").rstrip("/")
    code_file = os.path.expandvars(CFG.get("hub_code_file", r"C:\\router\\data\\access_code"))
    while True:
        try:
            raw = open(code_file, encoding="utf-8").read().strip()
            try:
                code = json.loads(raw)
            except ValueError:
                code = raw
            req = urllib.request.Request(url + "/api/hub/context?for=tower-screen", headers={"X-Router-Code": code})
            with urllib.request.urlopen(req, timeout=4) as r:
                c = json.load(r)
            now = c["as_of"]
            run = [t for t in c["open_tasks"] if t["status"] in ("running", "blocked", "interrupted")]
            HUB.update(ok=True, ts=time.time(), waiting=sum(1 for t in c["open_tasks"] if t["status"] == "queued"),
                       tasks=[{"title": t["title"], "owner": t["owner"] or "", "status": t["status"], "progress": t["progress"],
                               "detail": t["detail"] or "", "stale": t["stale"], "age": int(now - (t["started"] or t["created"]))} for t in run[:4]],
                       recent=[{"title": t["title"], "status": t["status"], "age": int(now - (t["finished"] or t["created"]))} for t in c["recent_tasks"][:2]])
        except Exception:
            HUB.update(ok=False)
        time.sleep(3)


class H(SimpleHTTPRequestHandler):'''),
    ('            return self.send_json(STATE)', '            return self.send_json({**STATE, "hub": HUB})'),
    ('    threading.Thread(target=fast_loop, daemon=True).start()', '    threading.Thread(target=fast_loop, daemon=True).start()\n    threading.Thread(target=hub_loop, daemon=True).start()'),
]
INDEX = [
    ('const LX = 56, LY0 = 120, LY1 = 1028, LH = 21, LW = 560;', 'const LX = 56, LY0 = 330, LY1 = 1028, LH = 21, LW = 560;'),
    ('  txt("live", LX, 78, 15, .6, 300);', '  txt("live", LX, LY0 - 26, 15, .6, 300);'),
    ('  drawLog(now);\n', '  drawLog(now);\n  drawHub(now);\n'),
    ('// ------------------------------------------------------------------ stats column', '''// ------------------------------------------------------------------ working on (Organon hub)
function fit(s, size, w, wt = 400) { cx.font = F(size, wt); while (cx.measureText(s).width > w && s.length > 4) s = s.slice(0, -2); return s; }
const dur = (s) => s < 90 ? Math.round(s) + "s" : s < 5400 ? Math.round(s / 60) + "m" : (s / 3600).toFixed(1) + "h";
function drawHub(now) {
  const h = state.hub || {}, tk = h.tasks || [];
  txt("working on", LX, 78, 15, .6, 300);
  if (!h.ok) { txt("hub not answering", LX + 120, 78, 14, .6, 300); return; }
  if (!tk.length) txt("nothing registered right now" + (h.recent && h.recent[0] ? "   last: " + fit(h.recent[0].title, 14, 300, 300) + " " + h.recent[0].status + " " + dur(h.recent[0].age) + " ago" : ""), LX, 112, 15, .55, 300);
  tk.forEach((t, i) => {
    const y = 112 + i * 54;
    txt(fit((t.stale ? "! " : "") + t.title, 17, LW - 170), LX, y, 17, 1);
    txt(fit(t.owner, 13, 160, 300), LX + LW, y, 13, .6, 300, "right");
    txt(fit(t.detail || t.status, 13, LW - 70, 300) , LX, y + 19, 13, .6, 300);
    txt(dur(t.age), LX + LW, y + 19, 13, .5, 300, "right");
    if (t.progress != null) bar(LX, y + 26, LW, 3, t.progress);
    else { cx.fillStyle = g(.14); cx.fillRect(LX, y + 26, LW, 3); const p = (now / 1500) % 1; cx.fillStyle = g(.9); cx.fillRect(LX + p * (LW - 80), y + 26, 80, 3); }
  });
  if (h.waiting) txt("+ " + h.waiting + " waiting", LX, 112 + Math.max(1, tk.length) * 54 - 6, 13, .5, 300);
}

// ------------------------------------------------------------------ stats column'''),
]


def patch(path, edits, apply=True):
    s = path.read_text(encoding="utf-8")
    if "drawHub" in s or "hub_loop" in s:
        raise SystemExit(f"{path} already has the hub panel")
    for old, new in edits:
        if s.count(old) != 1:
            raise SystemExit(f"stopped, nothing written: expected exactly one of this in {path.name}:\n  {old.splitlines()[0]}")
        s = s.replace(old, new)
    return s


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    root = Path(argv[0])
    files = {root / "collector.py": COLLECTOR, root / "screen" / "index.html": INDEX}
    if "--revert" in argv:
        for p in files:
            b = p.with_suffix(p.suffix + ".bak-hub")
            if not b.exists():
                raise SystemExit(f"no backup {b}")
            shutil.copy2(b, p)
        print("reverted")
        return 0
    new = {p: patch(p, e) for p, e in files.items()}          # check every anchor before writing anything
    for p, s in new.items():
        shutil.copy2(p, p.with_suffix(p.suffix + ".bak-hub"))
        p.write_text(s, encoding="utf-8")
        print("patched", p)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
