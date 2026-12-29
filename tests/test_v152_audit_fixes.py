"""Regression tests for v1.5.2 audit fixes: web push, companion, cookies, WS Live, and Studio delete fallback."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from jarvis.companion import _exec_screenshot, run_companion_client
from jarvis.config import JarvisConfig
from jarvis.music_studio import GeneratedTrack
from jarvis.server import create_app
from jarvis.store import JarvisStore
from jarvis.web_push import broadcast_web_push


def test_broadcast_web_push_prunes_malformed_subscription_and_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = JarvisStore(tmp_path / "data")
    store.add_push_subscription(
        endpoint="https://push.example.com/bad",
        p256dh="not-valid-base64!!!",
        auth="also-bad",
    )
    store.add_push_subscription(
        endpoint="https://push.example.com/good",
        p256dh="B" * 87,
        auth="A" * 22,
    )

    monkeypatch.setattr("jarvis.web_push.validate_public_url", lambda url: url)
    called_endpoints: list[str] = []

    def _fake_encrypt(raw: bytes, p256dh: str, auth: str) -> bytes:
        if p256dh.startswith("not-valid"):
            raise ValueError("Malformed p256dh key")
        return b"encrypted-payload"

    class _FakeResp:
        status_code = 201

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> _FakeResp:
            called_endpoints.append(url)
            return _FakeResp()

    monkeypatch.setattr("jarvis.web_push.encrypt_webpush_payload", _fake_encrypt)
    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)

    result = asyncio.run(broadcast_web_push(store, {"title": "Test", "body": "Hello"}))
    assert result == {"sent": 1, "failed": 1, "total": 2}
    assert called_endpoints == ["https://push.example.com/good"]
    remaining = [s["endpoint"] for s in store.list_push_subscriptions()]
    assert remaining == ["https://push.example.com/good"]


def test_companion_url_validation_token_encoding_and_windows_quote_escape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="http:// or https://"):
        asyncio.run(run_companion_client("ftp://evil.example", "tok"))

    seen_urls: list[str] = []

    class _StopLoop(BaseException):
        pass

    class _FakeWS:
        def __init__(self, url: str, **kwargs: Any) -> None:
            seen_urls.append(url)
            raise _StopLoop()

        async def __aenter__(self) -> _FakeWS:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    import websockets

    monkeypatch.setattr(websockets, "connect", _FakeWS)
    with pytest.raises(_StopLoop):
        asyncio.run(run_companion_client("https://jarvis-hud.cloud.run/", "a+b/c=d&e"))
    assert seen_urls == ["wss://jarvis-hud.cloud.run/ws/companion?token=a%2Bb%2Fc%3Dd%26e"]

    captured_cmds: list[list[str]] = []

    class _ProcRes:
        returncode = 0

    monkeypatch.setattr("jarvis.companion.sys.platform", "win32")

    def _fake_tempfile(*args: Any, **kwargs: Any) -> Any:
        class _Ctx:
            name = "C:\\Users\\O'Brien\\AppData\\Local\\Temp\\shot.png"

            def __enter__(self) -> _Ctx:
                return self

            def __exit__(self, *a: Any) -> None:
                return None

        return _Ctx()

    class _FakePath:
        def __init__(self, p: str) -> None:
            self._p = p

        def __str__(self) -> str:
            return self._p

        def is_file(self) -> bool:
            return True

        def read_bytes(self) -> bytes:
            return b"\x89PNG-fake"

        def unlink(self, missing_ok: bool = False) -> None:
            return None

    import tempfile

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _fake_tempfile)
    monkeypatch.setattr("jarvis.companion.Path", _FakePath)
    monkeypatch.setattr(
        "jarvis.companion.subprocess.run",
        lambda cmd, **kw: captured_cmds.append(list(cmd)) or _ProcRes(),
    )
    out = _exec_screenshot()
    assert base64.b64decode(out["data_b64"]) == b"\x89PNG-fake"
    assert "O''Brien" in captured_cmds[0][-1]


def test_voice_routes_and_ws_live_set_cookie_and_delete_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JARVIS_MULTI_USER", "true")
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    app = create_app(cfg)

    with TestClient(app) as client:
        r_bad_json = client.post("/api/voice/tts", content="{bad", headers={"Content-Type": "application/json"})
        assert r_bad_json.status_code == 400
        assert "jarvis_sid=" in (r_bad_json.headers.get("set-cookie") or "")

        client.cookies.clear()
        r_empty = client.post("/api/voice/tts", json={"text": ""})
        assert r_empty.status_code == 400
        assert "jarvis_sid=" in (r_empty.headers.get("set-cookie") or "")

        client.cookies.clear()
        r_big = client.post(
            "/api/voice/stt",
            content=b"x",
            headers={"Content-Length": str(50 * 1024 * 1024)},
        )
        assert r_big.status_code == 413
        assert "jarvis_sid=" in (r_big.headers.get("set-cookie") or "")

        # Verify ws_live_endpoint emits Set-Cookie when cookie is absent and releases _pending_clients
        from starlette.websockets import WebSocket

        captured_ws_headers: list[list[tuple[bytes, bytes]] | None] = []
        orig_accept = WebSocket.accept

        async def _spy_accept(self: Any, subprotocol: Any = None, headers: Any = None) -> None:
            captured_ws_headers.append(list(headers) if headers else None)
            await orig_accept(self, subprotocol=subprotocol, headers=headers)

        async def _fake_live(ws: Any, _cfg: Any) -> None:
            await ws.send_text('{"type":"ready"}')

        monkeypatch.setattr(WebSocket, "accept", _spy_accept)
        monkeypatch.setattr("jarvis.server.run_live_voice_session", _fake_live)
        client.cookies.clear()
        with client.websocket_connect("/ws/live") as ws:
            assert ws.receive_text() == '{"type":"ready"}'
        assert captured_ws_headers and captured_ws_headers[-1]
        cookie_hdrs = [v.decode("latin-1") for k, v in captured_ws_headers[-1] if k == b"set-cookie"]
        assert any("jarvis_sid=" in h for h in cookie_hdrs)

        # Verify delete_generated_music falls back to persisted store track when resetting last_generated_track_id
        monkeypatch.setenv("JARVIS_MULTI_USER", "false")
        cfg_single = JarvisConfig(workspace_dir=tmp_path / "single", data_dir=tmp_path / "single" / "data", env_file_path=tmp_path / ".env")
        app_single = create_app(cfg_single)
        with TestClient(app_single) as sc:
            svc = app_single.state.jarvis_agent.services
            t1 = GeneratedTrack(
                id="trk-keep",
                title="Keep Track",
                prompt="ambient",
                model="lyria-4",
                mime_type="audio/mpeg",
                ext="mp3",
                audio_bytes=b"aaa",
                interaction_id="inter-keep",
                created_at=1000.0,
            )
            t2 = GeneratedTrack(
                id="trk-drop",
                title="Drop Track",
                prompt="rock",
                model="lyria-4",
                mime_type="audio/mpeg",
                ext="mp3",
                audio_bytes=b"bbb",
                interaction_id="inter-drop",
                created_at=2000.0,
            )
            svc.store.save_music_track({**t1.public_dict(), "created_at": t1.created_at}, t1.audio_bytes)
            svc.store.save_music_track({**t2.public_dict(), "created_at": t2.created_at}, t2.audio_bytes)
            svc.generated_tracks.clear()
            svc.last_generated_track_id = "trk-drop"

            r_del = sc.delete("/api/music/generated/trk-drop")
            assert r_del.status_code == 200
            assert r_del.json()["ok"] is True
            assert svc.last_generated_track_id == "trk-keep"
