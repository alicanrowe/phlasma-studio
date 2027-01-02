"""`phlasma install` makes the icon that opens the window, touches nothing it did not make, and the icon really opens it."""
import os
import plistlib
import shutil
import subprocess

import pytest

from phlasma.app import instance
from phlasma.core import install as I

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def user(tmp_path, monkeypatch):
    h = tmp_path / "a user's home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("PHLASMA_APP_HOME", str(h / "data"))
    monkeypatch.setenv("BROWSER", "true")  # the command, which opens nothing
    monkeypatch.setenv("PYTHONPATH", ROOT)
    return h


def on(monkeypatch, system):
    monkeypatch.setattr(I.platform, "system", lambda: system)


@pytest.mark.skipif(os.name != "posix", reason="a shell script")
def test_mac_bundle_opens_the_window_and_only_ours_is_replaced(user, monkeypatch):
    on(monkeypatch, "Darwin")
    app = user / "Applications" / "PHLASMA.app"
    assert I.install("window", dry_run=True)["window"] == {"ok": True, "path": str(app), "changed": True, "dry_run": True} and not app.exists()
    for _ in range(2):  # again is an upgrade
        assert I.install("window")["window"]["ok"]
    with open(app / "Contents" / "Info.plist", "rb") as f:
        p = plistlib.load(f)
    assert p["CFBundleExecutable"] == "PHLASMA" and (app / "Contents" / "Resources" / (p["CFBundleIconFile"] + ".icns")).read_bytes()[:4] == b"icns"
    run = app / "Contents" / "MacOS" / "PHLASMA"
    try:
        subprocess.run([str(run)], check=True, timeout=60)  # what a double click does
        w = instance.running()
        assert w
        subprocess.run([str(run)], check=True, timeout=60)  # and a second one
        assert instance.running() == w
    finally:
        instance.stop()
    assert instance.running() is None
    I.install("window", uninstall=True)
    assert not app.exists() and I.install("window", uninstall=True)["window"]["changed"] is False
    (app / "Contents").mkdir(parents=True)
    for un in (False, True):
        assert not I.install("window", uninstall=un)["window"]["ok"] and app.exists()


def test_linux_entry(user, monkeypatch):
    on(monkeypatch, "Linux")
    monkeypatch.setattr(I.sys, "executable", "/opt/a \"b\" $c 100%/python")
    f = user / ".local" / "share" / "applications" / "phlasma.desktop"
    assert I.install("window", dry_run=True)["window"]["changed"] and not f.exists()
    assert I.install("window")["window"]["changed"] and not I.install("window")["window"]["changed"]
    lines = dict(x.split("=", 1) for x in f.read_text().splitlines() if "=" in x)
    assert lines["Exec"] == '"/opt/a \\\\"b\\\\" \\\\$c 100%%/python" "-P" "-m" "phlasma" "app" "--background"'
    assert os.path.isfile(lines["Icon"]) and lines["Terminal"] == "false"
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", str(f)], check=True)
    I.install("window", uninstall=True)
    assert not f.exists()
    f.write_text("[Desktop Entry]\nName=mine\n")
    for un in (False, True):
        assert not I.install("window", uninstall=un)["window"]["ok"] and "mine" in f.read_text()


def test_windows_shortcut_command(user, monkeypatch):
    on(monkeypatch, "Windows")
    monkeypatch.setenv("APPDATA", str(user / "AppData"))
    seen = {}

    def ps(cmd, env, **kw):
        seen.update(env, cmd=cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    assert I.install("window", dry_run=True)["window"]["changed"] and not seen
    monkeypatch.setattr(I.subprocess, "run", ps)
    assert I.install("window")["window"]["ok"]
    assert seen["cmd"][0] == "powershell" and seen["PH_ARGS"] == "-P -m phlasma app --background" and os.path.isfile(seen["PH_ICO"]) and seen["PH_LNK"].endswith("PHLASMA.lnk")


@pytest.mark.skipif(os.name != "posix", reason="a shell script stands in for the claude command")
def test_registering_again_with_claude_code_replaces_the_old_entry(user, monkeypatch, tmp_path):
    fake = tmp_path / "claude"
    fake.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/calls"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    assert I.install("claude-code")["claude-code"]["ok"]
    remove, add = (tmp_path / "calls").read_text().splitlines()
    assert remove == "mcp remove --scope user phlasma" and add.startswith("mcp add --scope user phlasma -- ") and add.endswith("-m phlasma mcp")


@pytest.mark.skipif(os.name != "posix", reason="the macOS and Linux installer")
def test_install_script_says_what_it_needs_and_leaves_other_folders_alone(user, tmp_path):
    sh = os.path.join(ROOT, "installer", "install.sh")
    old = tmp_path / "bin"
    old.mkdir()
    for n in ("python3", "python3.13", "python3.12", "python3.11"):
        (old / n).write_text("#!/bin/sh\nexit 1\n")
        (old / n).chmod(0o755)

    def go(*a, path=os.environ["PATH"], **env):
        return subprocess.run(["/bin/sh", sh, *a], capture_output=True, text=True, env={**os.environ, "PATH": path, **env})
    p = go(path=f"{old}:/usr/bin:/bin")
    assert p.returncode == 1 and "needs Python 3.11 or newer" in p.stdout and p.stdout.count("\n") == 1
    other = tmp_path / "other"
    other.mkdir()
    (other / "file").write_text("x")
    assert go(PHLASMA_HOME=str(other)).returncode == 1
    assert go("--uninstall", PHLASMA_HOME=str(other)).returncode == 0 and (other / "file").exists()
    (other / "pyvenv.cfg").write_text("")  # some other venv
    assert go("--uninstall", PHLASMA_HOME=str(other)).returncode == 0 and (other / "file").exists()
    p = go("--dry-run")
    assert p.returncode == 0 and "Would install" in p.stdout and not (user / ".phlasma").exists() and not (user / ".local").exists()
