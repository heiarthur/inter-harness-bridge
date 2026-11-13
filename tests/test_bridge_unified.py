import json
import os
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from bridge.awakener import awaken_codex, get_trigger_file
from bridge.cli import main as bridge_main
from bridge.schema import SCHEMA_VERSION, generate_message_id, normalize_agent
from bridge.storage import list_bridge_activity, resolve_handoff_file, write_spool_message
from federation.state_bus import StateBus
from federation.viewer import WarRoomServer


def test_normalize_agent_aliases():
    assert normalize_agent("cortex") == "codex"
    assert normalize_agent(" Codex ") == "codex"
    assert normalize_agent("gemini") == "antigravity"
    assert normalize_agent("DeepSeek") == "dsh"
    assert normalize_agent("claude") == "claude"


def test_trigger_file_uses_normalized_agent(monkeypatch, tmp_path):
    monkeypatch.setenv("INTER_HARNESS_SPOOL_DIR", str(tmp_path))
    assert get_trigger_file("cortex") == get_trigger_file("codex")
    assert get_trigger_file("codex").endswith("trigger_codex.signal")


def test_awaken_codex_read_only_sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("INTER_HARNESS_SPOOL_DIR", str(tmp_path))
    captured = {}

    class DummyCompleted:
        returncode = 0
        stdout = '{"type":"turn.completed"}'
        stderr = ""

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs.get("input", "")
        return DummyCompleted()

    monkeypatch.setattr("bridge.awakener._resolve_peer_binary", lambda _: "codex")
    monkeypatch.setattr("bridge.awakener.subprocess.run", fake_run)

    payload = {
        "id": generate_message_id(),
        "action": "AUDIT",
        "subject": "Verificar invariantes",
        "handoff": "00 - Inbox/Handoff_test.md",
        "depth": 0,
    }
    res = awaken_codex(payload, wait_for_response=True)
    assert res["status"] == "COMPLETED"
    assert captured["cmd"][0] == "codex"
    assert "exec" in captured["cmd"]
    assert 'sandbox_mode="read-only"' in captured["cmd"]
    assert 'approval_policy="never"' in captured["cmd"]
    assert "--depth 1" in captured["input"]


def test_bridge_send_and_read_normalizes_cortex_to_codex(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    spool = tmp_path / "spool"
    (vault / "00 - Inbox").mkdir(parents=True)
    monkeypatch.setenv("INTER_HARNESS_VAULT_DIR", str(vault))
    monkeypatch.setenv("INTER_HARNESS_SPOOL_DIR", str(spool))

    dispatched = []
    monkeypatch.setattr("bridge.cli.dispatch_alerts", lambda msg: None)
    monkeypatch.setattr("bridge.cli.awaken_codex", lambda msg, wait_for_response=False: dispatched.append(msg) or {"status": "DISPATCHED"})

    with patch("sys.argv", [
        "bridge", "send", "--to", "cortex", "--from", "antigravity",
        "--action", "REVIEW", "--subject", "Auditoria fase 3", "--repo", str(tmp_path),
    ]):
        with pytest.raises(SystemExit) as exc:
            bridge_main()
        assert exc.value.code == 0

    assert len(dispatched) == 1
    assert dispatched[0]["to"]["agent"] == "codex"

    with patch("sys.argv", ["bridge", "read", "--harness", "codex", "--clear"]):
        with pytest.raises(SystemExit) as exc2:
            bridge_main()
        assert exc2.value.code == 0


def test_list_bridge_activity_and_handoff_confinement(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    inbox = vault / "00 - Inbox"
    spool = tmp_path / "spool"
    inbox.mkdir(parents=True)
    spool.mkdir(parents=True)

    (inbox / "Inbox.md").write_text("# Indice\n", encoding="utf-8")
    (vault / "segredo.md").write_text("CONFIDENCIAL", encoding="utf-8")

    h1 = inbox / "Handoff_antigravity_para_cortex_20261113_180000.md"
    h1.write_text(
        "---\nfrom: antigravity\nto: cortex\nstatus: ativo\n---\n# Revisar pipeline\n",
        encoding="utf-8",
    )
    h2 = inbox / "Handoff_cortex_para_antigravity_20261113_181500.md"
    h2.write_text(
        "# 🤝 Handoff Agêntico — 2026-11-13 18:15:00\n\n"
        "**Origem**: `cortex` ➔ **Destino**: `antigravity`\n"
        "**Ação Solicitada**: `AUDIT`\n"
        "**Assunto**: Parecer de auditoria concluido\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("INTER_HARNESS_VAULT_DIR", str(vault))
    monkeypatch.setenv("INTER_HARNESS_SPOOL_DIR", str(spool))

    msg = {
        "schema": SCHEMA_VERSION,
        "id": generate_message_id(),
        "depth": 0,
        "auto": False,
        "from": {"agent": "antigravity", "org": "automatu", "machine": "TEST"},
        "to": {"agent": "codex", "org": "automatu", "machine": "TEST"},
        "action": "REVIEW",
        "subject": "Teste spool",
        "handoff": "00 - Inbox/" + h1.name,
        "git": {"repo": "test", "branch": "main", "commit": "abc1234"},
        "expires_at": (datetime.now() + timedelta(hours=1)).isoformat(),
    }
    write_spool_message(msg)

    activity = list_bridge_activity()
    assert activity["total_handoffs"] == 2
    assert activity["spool_queues"]["codex"] == 1
    assert any(e["from"] == "antigravity" and e["to"] == "codex" and e["handoffs"] >= 1 for e in activity["edges"])
    assert any(e["from"] == "codex" and e["to"] == "antigravity" and e["handoffs"] >= 1 for e in activity["edges"])

    assert resolve_handoff_file(h2.name) == h2.resolve()
    assert resolve_handoff_file("Inbox.md") is None
    assert resolve_handoff_file("../segredo.md") is None
    assert resolve_handoff_file("..\\segredo.md") is None


def test_viewer_without_chat_room_serves_bridge_graph_and_handoffs(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    inbox = vault / "00 - Inbox"
    spool = tmp_path / "spool"
    workspace = tmp_path / "empty_ws"
    inbox.mkdir(parents=True)
    spool.mkdir(parents=True)
    workspace.mkdir()

    handoff = inbox / "Handoff_antigravity_para_claude_20261113_190000.md"
    handoff.write_text("# Handoff Teste\n\n**Origem**: `antigravity` ➔ **Destino**: `claude`\n**Assunto**: Teste UI\n", encoding="utf-8")

    monkeypatch.setenv("INTER_HARNESS_VAULT_DIR", str(vault))
    monkeypatch.setenv("INTER_HARNESS_SPOOL_DIR", str(spool))

    bus = StateBus(workspace)
    server = WarRoomServer(bus, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"

        with urllib.request.urlopen(base + "/api/state", timeout=3) as r:
            state = json.load(r)
        assert state["room_absent"] is True
        assert state["status"] == "IDLE"

        with urllib.request.urlopen(base + "/api/events", timeout=3) as r:
            assert json.load(r) == []

        with urllib.request.urlopen(base + "/api/usage", timeout=3) as r:
            usage = json.load(r)
        assert len(usage["providers"]) == 3

        with urllib.request.urlopen(base + "/api/bridge", timeout=3) as r:
            bridge = json.load(r)
        assert [n["id"] for n in bridge["nodes"]] == ["arthur", "antigravity", "claude", "codex", "dsh"]
        assert bridge["total_handoffs"] == 1

        with urllib.request.urlopen(base + "/api/handoffs/" + handoff.name, timeout=3) as r:
            assert "Teste UI" in r.read().decode("utf-8")
            assert r.headers["X-Content-Type-Options"] == "nosniff"

        for bad in ("/api/handoffs/../Inbox.md", "/api/handoffs/Inbox.md"):
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(base + bad, timeout=3)
            assert exc.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
