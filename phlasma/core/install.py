"""`phlasma install [--target claude-desktop|claude-code|cursor|print|all] [--dry-run] [--uninstall]`:
register the phlasma MCP server with whichever LLM client is on this machine, so a person installs phlasma, runs
this once, and tells their own LLM to use it. Works from pip, a venv, or the frozen phlasma.exe."""
import json, os, platform, shutil, subprocess, sys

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
    cmd = [exe, "mcp", "remove", NAME] if uninstall else [exe, "mcp", "add", "--scope", "user", NAME, "--", sc["command"], *sc["args"]]
    if dry:
        return {"ok": True, "dry_run": True, "would_run": cmd}
    r = subprocess.run(cmd, capture_output=True, text=True)
    return {"ok": r.returncode == 0, "output": (r.stdout + r.stderr).strip()[:300]}


def install(target="all", dry_run=False, uninstall=False):
    res = {"server": server_command()}
    targets = ["claude-desktop", "claude-code", "cursor"] if target == "all" else [target]
    for t in targets:
        if t == "print":
            continue
        if t == "claude-code":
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
    ap.add_argument("--target", default="all", choices=["all", "claude-desktop", "claude-code", "cursor", "print"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args(argv)
    print(json.dumps(install(a.target, a.dry_run, a.uninstall), indent=1))
    return 0
