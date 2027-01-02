"""`phlasma install [--target window|claude-desktop|claude-code|cursor|print|all] [--dry-run] [--uninstall]`:
make the icon that opens the PHLASMA window (PHLASMA.app in ~/Applications on a Mac, a menu entry on Linux, a Start menu shortcut on
Windows) and register the phlasma MCP server with whichever LLM client is on this machine, so a person installs phlasma, runs
this once, and tells their own LLM to use it. Works from pip, a venv, or the frozen phlasma.exe. Running it again is an upgrade;
--uninstall takes away only what it made. Runs are never touched."""
import json, os, platform, plistlib, shlex, shutil, subprocess, sys

NAME = "phlasma"


def server_command():
    """how a client launches the server: the frozen exe runs itself, a pip install runs this interpreter"""
    if getattr(sys, "frozen", False):
        return {"command": sys.executable, "args": ["mcp"]}
    return {"command": sys.executable, "args": ["-m", "phlasma", "mcp"]}


def _desktop_path():
    h = os.path.expanduser("~")
    if platform.system() == "Windows":
        return os.path.join(os.environ.get("APPDATA", os.path.join(h, "AppData", "Roaming")), "Claude", "claude_desktop_config.json")
    if platform.system() == "Darwin":
        return os.path.join(h, "Library", "Application Support", "Claude", "claude_desktop_config.json")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(h, ".config")), "Claude", "claude_desktop_config.json")


# ---- the icon that opens the window
BUNDLE = "studio.phlasma.window"
LINUX_MARK = "X-Phlasma-Installed=true"


def _icon(ext):
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "icon", "phlasma." + ext)


def window_command():
    exe = sys.executable
    if getattr(sys, "frozen", False):
        return [exe, "app", "--background"]
    quiet = os.path.join(os.path.dirname(exe), "pythonw.exe")  # Windows: no console window
    return [quiet if os.path.exists(quiet) else exe, "-P", "-m", "phlasma", "app", "--background"]


def _mac(uninstall, dry):
    """a small bundle that runs one script: it starts the server in the background, or opens the one already there, and quits"""
    app = os.path.join(os.path.expanduser("~"), "Applications", "PHLASMA.app")
    plist = os.path.join(app, "Contents", "Info.plist")
    if os.path.lexists(app):
        try:
            with open(plist, "rb") as f:
                ours = plistlib.load(f).get("CFBundleIdentifier") == BUNDLE
        except (OSError, ValueError, plistlib.InvalidFileException):
            ours = False
        if not ours or os.path.islink(app):
            return {"ok": False, "path": app, "why": "something else is there already; left untouched"}
    elif uninstall:
        return {"ok": True, "path": app, "changed": False, "dry_run": dry}
    if not dry:
        if os.path.isdir(app):
            shutil.rmtree(app)
        if not uninstall:
            from .. import __version__
            run = os.path.join(app, "Contents", "MacOS", "PHLASMA")
            os.makedirs(os.path.dirname(run))
            os.makedirs(os.path.join(app, "Contents", "Resources"))
            shutil.copyfile(_icon("icns"), os.path.join(app, "Contents", "Resources", "PHLASMA.icns"))
            with open(plist, "wb") as f:  # LSUIElement: no Dock icon for the second it runs; the architecture list keeps macOS from asking for Rosetta
                plistlib.dump({"CFBundleIdentifier": BUNDLE, "CFBundleName": "PHLASMA", "CFBundleDisplayName": "PHLASMA", "CFBundleExecutable": "PHLASMA", "CFBundleIconFile": "PHLASMA",
                               "CFBundlePackageType": "APPL", "CFBundleShortVersionString": __version__, "CFBundleVersion": __version__, "LSUIElement": True,
                               "LSArchitecturePriority": ["arm64", "x86_64"], "LSMinimumSystemVersion": "11.0"}, f)
            with open(run, "w") as f:
                f.write(f"""#!/bin/sh
cd "$HOME" || exit 1
said=$({shlex.join(window_command())} 2>&1) && exit 0
osascript -e 'on run a' -e 'display alert "PHLASMA could not open" message (item 1 of a)' -e 'end run' "$said"
""")
            os.chmod(run, 0o700)
    return {"ok": True, "path": app, "changed": True, "dry_run": dry}


def _linux(uninstall, dry):
    path = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "applications", "phlasma.desktop")
    def quote(x):  # the desktop entry format's own quoting
        for c in '\\"`$':
            x = x.replace(c, "\\" + c)
        return '"' + x.replace("\\", "\\\\").replace("%", "%%") + '"'
    text = "\n".join(["[Desktop Entry]", "Type=Application", "Name=PHLASMA", "Comment=Design parts that are checked before you make them", "Exec=" + " ".join(map(quote, window_command())),
                      "Icon=" + _icon("png"), "Terminal=false", "Categories=Engineering;Graphics;", LINUX_MARK, ""])
    try:
        with open(path) as f:
            old = f.read()
    except OSError:
        old = None
    if old is not None and LINUX_MARK not in old:
        return {"ok": False, "path": path, "why": "something else is there already; left untouched"}
    changed = old is not None if uninstall else old != text
    if changed and not dry:
        if uninstall:
            os.remove(path)
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
    return {"ok": True, "path": path, "changed": changed, "dry_run": dry}


def _windows(uninstall, dry):
    path = os.path.join(os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming"), "Microsoft", "Windows", "Start Menu", "Programs", "PHLASMA.lnk")
    there = os.path.exists(path)
    if dry or (uninstall and not there):
        return {"ok": True, "path": path, "changed": not uninstall or there, "dry_run": dry}
    if uninstall:
        os.remove(path)
        return {"ok": True, "path": path, "changed": True, "dry_run": False}
    exe, *args = window_command()
    ps = "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:PH_LNK);$s.TargetPath=$env:PH_EXE;$s.Arguments=$env:PH_ARGS;$s.IconLocation=$env:PH_ICO;$s.WorkingDirectory=$env:USERPROFILE;$s.Save()"
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                       env={**os.environ, "PH_LNK": path, "PH_EXE": exe, "PH_ARGS": " ".join(args), "PH_ICO": _icon("ico")})
    return {"ok": r.returncode == 0, "path": path, "changed": r.returncode == 0, "dry_run": False, **({"why": r.stderr.strip()[:300]} if r.returncode else {})}


def _window(uninstall, dry):
    try:
        return {"Darwin": _mac, "Windows": _windows}.get(platform.system(), _linux)(uninstall, dry)
    except OSError as e:
        return {"ok": False, "why": str(e)}


PATHS = {"claude-desktop": _desktop_path, "cursor": lambda: os.path.join(os.path.expanduser("~"), ".cursor", "mcp.json")}


def _edit_json(path, uninstall, dry):
    cfg = {}
    if os.path.exists(path):
        with open(path) as f:
            try:
                cfg = json.load(f)
            except json.JSONDecodeError:
                return {"path": path, "ok": False, "why": "existing config is not valid JSON; left untouched"}
    servers = cfg.setdefault("mcpServers", {})
    if uninstall:
        changed = servers.pop(NAME, None) is not None
    else:
        changed = servers.get(NAME) != server_command()
        servers[NAME] = server_command()
    if changed and not dry:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            shutil.copy2(path, path + ".bak")
        with open(path, "w") as f:
            json.dump(cfg, f, indent=2)
    return {"path": path, "ok": True, "changed": changed, "dry_run": dry}


def _claude_code(uninstall, dry):
    exe = shutil.which("claude")
    if not exe:
        return {"ok": False, "why": "claude CLI not on PATH"}
    sc = server_command()
    remove = [exe, "mcp", "remove", "--scope", "user", NAME]
    cmd = remove if uninstall else [exe, "mcp", "add", "--scope", "user", NAME, "--", sc["command"], *sc["args"]]
    if dry:
        return {"ok": True, "dry_run": True, "would_run": cmd}
    if not uninstall:
        subprocess.run(remove, capture_output=True, text=True)  # an upgrade: "add" refuses a name that is there already
    r = subprocess.run(cmd, capture_output=True, text=True)
    return {"ok": r.returncode == 0, "output": (r.stdout + r.stderr).strip()[:300]}


def install(target="all", dry_run=False, uninstall=False):
    res = {"server": server_command()}
    targets = ["window", "claude-desktop", "claude-code", "cursor"] if target == "all" else [target]
    for t in targets:
        if t == "print":
            continue
        if t == "window":
            res[t] = _window(uninstall, dry_run)
        elif t == "claude-code":
            res[t] = _claude_code(uninstall, dry_run)
        elif t in PATHS:
            p = PATHS[t]()
            # all = only touch clients that exist here; an explicit target creates its config
            if target == "all" and not os.path.isdir(os.path.dirname(p)):
                res[t] = {"ok": False, "why": "client not found on this machine", "path": p}
            else:
                res[t] = _edit_json(p, uninstall, dry_run)
        else:
            res[t] = {"ok": False, "why": "unknown target"}
    res["generic_config"] = {"mcpServers": {NAME: server_command()}}
    return res


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="phlasma install")
    ap.add_argument("--target", default="all", choices=["all", "window", "claude-desktop", "claude-code", "cursor", "print"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args(argv)
    print(json.dumps(install(a.target, a.dry_run, a.uninstall), indent=1))
    return 0
