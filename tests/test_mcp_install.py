"""the MCP server speaks typed tools; install registers it without damaging existing client config."""
import json, os, subprocess, sys
from phlasma.core import install as I


def _rpc(msgs):
    p = subprocess.run([sys.executable, "-m", "phlasma", "mcp"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, timeout=60)
    return {d["id"]: d for d in map(json.loads, p.stdout.splitlines())}


def test_tools_typed_help_and_sketch_call():
    r = _rpc([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
              {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
              {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "cad_sketch", "arguments": {"job": {
                  "points": {"a": [0, 0], "b": [4, 1]}, "lines": {"l": ["a", "b"]},
                  "constraints": [{"type": "fix", "p": "a"}, {"type": "horizontal", "a": "l"}, {"type": "length", "line": "l", "d": 4}]}}}},
              {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "phlasma_help", "arguments": {}}}])
    tools = {t["name"]: t for t in r[2]["result"]["tools"]}
    assert "phlasma_help" in tools and "oneOf" in tools["cad_sketch"]["inputSchema"]["properties"]["job"]
    out = json.loads(r[3]["result"]["content"][0]["text"])
    assert out["status"] == "ok" and not r[3]["result"]["isError"]
    assert "cad_sketch" in r[4]["result"]["content"][0]["text"]


def test_install_edits_config_keeps_other_servers_and_uninstalls(tmp_path, monkeypatch):
    cfg = tmp_path / "Claude" / "claude_desktop_config.json"
    cfg.parent.mkdir()
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}))
    monkeypatch.setitem(I.PATHS, "claude-desktop", lambda: str(cfg))
    assert I.install("claude-desktop", dry_run=True)["claude-desktop"]["changed"]
    assert "phlasma" not in json.loads(cfg.read_text())["mcpServers"]
    I.install("claude-desktop")
    d = json.loads(cfg.read_text())
    assert d["mcpServers"]["phlasma"] == I.server_command() and d["mcpServers"]["other"] == {"command": "x"} and d["theme"] == "dark"
    assert os.path.exists(str(cfg) + ".bak")
    I.install("claude-desktop", uninstall=True)
    assert "phlasma" not in json.loads(cfg.read_text())["mcpServers"]


def test_invalid_json_config_is_left_alone(tmp_path, monkeypatch):
    cfg = tmp_path / "c.json"
    cfg.write_text("{not json")
    monkeypatch.setitem(I.PATHS, "cursor", lambda: str(cfg))
    assert not I.install("cursor")["cursor"]["ok"] and cfg.read_text() == "{not json"
