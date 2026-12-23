"""Integration tests for the Starlette REST API and WebSocket event stream."""

import json
from pathlib import Path

from starlette.testclient import TestClient

from jarvis.config import JarvisConfig
from jarvis.server import create_app


def _make_config(tmp_path: Path) -> JarvisConfig:
    return JarvisConfig(
        provider="auto",
        workspace_dir=tmp_path,
        data_dir=tmp_path / "data",
        env_file_path=tmp_path / ".env",
    )


def test_rest_api_and_secret_redaction(tmp_path: Path) -> None:
    app = create_app(_make_config(tmp_path))
    with TestClient(app) as client:
        idx_resp = client.get("/")
        assert idx_resp.status_code == 200
        assert "no-store" in idx_resp.headers.get("cache-control", "")
        static_resp = client.get("/static/app.js")
        assert static_resp.status_code == 200
        assert "no-cache" in static_resp.headers.get("cache-control", "")
        assert client.get("/favicon.ico").status_code == 200
        assert client.get("/api/health").json()["ok"] is True

        status = client.get("/api/status").json()
        assert status["mode"] == "local"

        # Update API key and verify it is NEVER returned in API responses
        dummy_key = "sk-" + "fake-redaction-test-000"
        upd = client.post(
            "/api/config",
            json={
                "provider": "openai",
                "api_key": dummy_key,
                "api_key_provider": "openai",
                "persist": False,
            },
        )
        assert upd.status_code == 200
        body_text = upd.text
        assert dummy_key not in body_text
        assert upd.json()["configured_providers"]["openai"] is True
        assert upd.json()["mode"] == "llm"

        # Memory / notes / reminders / timers CRUD
        m = client.post("/api/memory", json={"fact": "Likes espresso", "category": "preference"}).json()
        assert client.get("/api/memory").json()["items"][0]["id"] == m["id"]
        assert client.delete(f"/api/memory/{m['id']}").status_code == 200

        n = client.post("/api/notes", json={"title": "Todo", "content": "Test HUD"}).json()
        assert client.get("/api/notes").json()["items"][0]["id"] == n["id"]

        r = client.post("/api/reminders", json={"text": "Stretch", "due": "in 10m"}).json()
        assert client.post(f"/api/reminders/{r['id']}/complete").status_code == 200

        t = client.post("/api/timers", json={"seconds": 120, "label": "Focus"}).json()
        assert client.get("/api/timers").json()["items"][0]["id"] == t["id"]
        assert client.delete(f"/api/timers/{t['id']}").status_code == 200


def test_websocket_snapshot_and_local_reply(tmp_path: Path) -> None:
    app = create_app(_make_config(tmp_path))
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            snapshot = json.loads(ws.receive_text())
            assert snapshot["type"] == "state_snapshot"
            assert snapshot["config"]["mode"] == "local"

            ws.send_text(json.dumps({"type": "message", "text": "calculate 6 * 7", "source": "voice"}))

            seen_text = []
            got_end = False
            for _ in range(40):
                pkt = json.loads(ws.receive_text())
                if pkt.get("type") == "agent_event":
                    evt = pkt["event"]
                    if evt["type"] == "TEXT_BLOCK_DELTA":
                        seen_text.append(evt["delta"])
                    elif evt["type"] == "REPLY_END":
                        got_end = True
                        break
            assert got_end is True
            assert "42" in "".join(seen_text)

            ws.send_text(json.dumps({"type": "create_timer", "seconds": 60, "label": "WS Timer"}))
            for _ in range(10):
                pkt = json.loads(ws.receive_text())
                if pkt.get("type") == "telemetry" and pkt.get("timers"):
                    assert pkt["timers"][0]["label"] == "WS Timer"
                    break
            else:
                raise AssertionError("Did not receive telemetry with WS Timer")

            ws.send_text(json.dumps({"type": "create_memory", "fact": "Prefers cyan HUD", "category": "preference"}))
            for _ in range(10):
                pkt = json.loads(ws.receive_text())
                if pkt.get("type") == "data_sync" and pkt.get("memories"):
                    assert pkt["memories"][0]["fact"] == "Prefers cyan HUD"
                    break
            else:
                raise AssertionError("Did not receive data_sync with memory")
