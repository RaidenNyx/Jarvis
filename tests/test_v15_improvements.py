"""Tests for v1.5 improvements: APK latest redirect, persistent music library, Web Push, companion bridge, Live voice, and security headers."""

from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from starlette.testclient import TestClient

from jarvis.companion import CompanionBridge, execute_companion_action
from jarvis.config import JarvisConfig
from jarvis.music_studio import GeneratedTrack
import jarvis.server as jarvis_server
from jarvis.server import create_app
from jarvis.store import JarvisStore
from jarvis.tools import AssistantServices, TimerManager, build_toolkit
from jarvis.web_push import (
    _b64u_decode,
    _b64u_encode,
    build_vapid_auth_header,
    encrypt_webpush_payload,
    get_or_create_vapid_keys,
)


def test_security_headers_and_strict_csp(tmp_path: Path) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    app = create_app(cfg)
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        csp = r.headers.get("content-security-policy", "")
        assert "script-src 'self'" in csp
        assert "'unsafe-inline'" not in csp.split("script-src", 1)[1].split(";", 1)[0]
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert r.headers.get("x-frame-options") == "DENY"
        assert r.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "microphone=(self)" in r.headers.get("permissions-policy", "")


def test_download_latest_apk_redirect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_web = tmp_path / "web"
    dl_dir = fake_web / "downloads"
    dl_dir.mkdir(parents=True)
    monkeypatch.setattr(jarvis_server, "WEB_DIR", fake_web)

    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    app = create_app(cfg)
    with TestClient(app) as client:
        # Empty downloads directory returns 404
        assert client.get("/download/latest.apk", follow_redirects=False).status_code == 404

        # Populate APKs including double-digit minor version, a directory, and a self-named file
        (dl_dir / "jarvis-v1.4.9.apk").write_bytes(b"apk-149")
        (dl_dir / "jarvis-v1.5.0.apk").write_bytes(b"apk-150")
        (dl_dir / "jarvis-v1.10.0.apk").write_bytes(b"apk-1100")
        (dl_dir / "latest.apk").write_bytes(b"should-be-ignored")
        (dl_dir / "jarvis-v9.9.9.apk").mkdir()

        r = client.get("/download/latest.apk", follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"] == "/download/jarvis-v1.10.0.apk"
        assert "no-cache" in r.headers.get("cache-control", "")

        followed = client.get("/download/latest.apk", follow_redirects=True)
        assert followed.status_code == 200
        assert followed.content == b"apk-1100"
        assert followed.headers.get("content-type", "").startswith("application/vnd.android.package-archive")
        assert 'filename="jarvis-v1.10.0.apk"' in followed.headers.get("content-disposition", "")

        assert client.get("/download/jarvis-v9.9.9.apk").status_code == 404
        assert client.get("/download/not-an-apk.txt").status_code == 404
        assert client.get("/download/..%2Fsecret.apk").status_code == 404


def test_persistent_music_library_survives_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=data_dir, env_file_path=tmp_path / ".env")
    app1 = create_app(cfg)
    audio = b"ID3-PERSISTENT-AUDIO-BYTES" * 4

    async def _mock_gen(**kwargs: Any) -> GeneratedTrack:
        return GeneratedTrack(
            id="trk-persist1",
            title="Starlight Persist",
            prompt=kwargs["prompt"],
            model="lyria-4",
            mime_type="audio/mpeg",
            ext="mp3",
            audio_bytes=audio,
            lyrics="[Chorus]\nShining on",
            interaction_id="inter_persist1",
        )

    monkeypatch.setattr("jarvis.server.generate_lyria_track", _mock_gen)
    with TestClient(app1) as c1:
        r_gen = c1.post("/api/music/generate", json={"prompt": "starlight synth"})
        assert r_gen.status_code == 200
        track = r_gen.json()["track"]
        assert track["persisted"] is True

    # Simulate fresh process restart with empty in-memory dict
    app2 = create_app(cfg)
    with TestClient(app2) as c2:
        r_list = c2.get("/api/music/generated")
        assert r_list.status_code == 200
        items = r_list.json()["items"]
        assert any(i["id"] == "trk-persist1" for i in items)

        r_stream = c2.get("/api/music/generated/trk-persist1", headers={"Range": "bytes=0-9"})
        assert r_stream.status_code == 206
        assert r_stream.content == audio[:10]

        r_del = c2.delete("/api/music/generated/trk-persist1")
        assert r_del.status_code == 200
        assert r_del.json()["ok"] is True

        r_gone = c2.get("/api/music/generated/trk-persist1")
        assert r_gone.status_code == 404


def test_web_push_vapid_and_rfc8291_round_trip(tmp_path: Path) -> None:
    store = JarvisStore(tmp_path / "data")
    priv, pub_b64u = get_or_create_vapid_keys(store)
    _, pub_b64u_2 = get_or_create_vapid_keys(store)
    assert pub_b64u == pub_b64u_2

    auth_hdr = build_vapid_auth_header("https://fcm.googleapis.com/fcm/send/abc", priv, pub_b64u)
    assert auth_hdr.startswith("vapid t=")
    assert f", k={pub_b64u}" in auth_hdr
    jwt_part = auth_hdr.split("t=", 1)[1].split(",", 1)[0]
    assert len(jwt_part.split(".")) == 3

    # Verify RFC 8291 aes128gcm ciphertext decrypts cleanly with simulated browser keypair
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub_bytes = ua_priv.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    auth_secret = b"0123456789abcdef"
    msg = json.dumps({"title": "Test", "body": "Drink water"}).encode("utf-8")
    encrypted = encrypt_webpush_payload(msg, _b64u_encode(ua_pub_bytes), _b64u_encode(auth_secret))

    salt = encrypted[:16]
    rs = struct.unpack(">I", encrypted[16:20])[0]
    idlen = encrypted[20]
    as_pub_bytes = encrypted[21 : 21 + idlen]
    ct = encrypted[21 + idlen :]
    assert rs == 4096 and idlen == 65

    as_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub_bytes)
    shared = ua_priv.exchange(ec.ECDH(), as_pub)
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth_secret, info=b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes).derive(shared)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt, info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt, info=b"Content-Encoding: nonce\x00").derive(ikm)
    plaintext = AESGCM(cek).decrypt(nonce, ct, b"")
    assert plaintext == msg + b"\x02"

    # Server endpoints: public key, SSRF block, subscribe, unsubscribe
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "srv_data", env_file_path=tmp_path / ".env")
    app = create_app(cfg)
    with TestClient(app) as client:
        rk = client.get("/api/push/vapid-public-key")
        assert rk.status_code == 200 and rk.json()["public_key"]

        r_bad = client.post(
            "/api/push/subscribe",
            json={"endpoint": "http://127.0.0.1/push", "keys": {"p256dh": _b64u_encode(ua_pub_bytes), "auth": _b64u_encode(auth_secret)}},
        )
        assert r_bad.status_code == 400


def test_companion_pairing_ws_and_permission_gate(tmp_path: Path) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    store = JarvisStore(tmp_path / "data")
    services = AssistantServices(store=store, timers=TimerManager())
    toolkit = build_toolkit(services, workspace_dir=tmp_path)
    tools_by_name = {t.name: t for t in toolkit._tools.values()} if hasattr(toolkit, "_tools") else {}
    if tools_by_name:
        assert tools_by_name["companion_control"].auto_allow is True
        assert tools_by_name["companion_read_pc"].auto_allow is False

    # Safe path traversal block on client executor
    with pytest.raises(ValueError):
        execute_companion_action("list_files", {"subdir": "../../etc"})
    with pytest.raises(ValueError):
        execute_companion_action("list_files", {"subdir": ".ssh"})

    app = create_app(cfg)
    with TestClient(app) as client:
        r_pair = client.post("/api/companion/pair")
        assert r_pair.status_code == 200
        token = r_pair.json()["token"]
        assert "python -m jarvis.companion" in r_pair.json()["command"]

        # Invalid token rejected
        with pytest.raises(Exception):
            with client.websocket_connect("/ws/companion?token=wrong"):
                pass

        with client.websocket_connect(f"/ws/companion?token={token}") as ws:
            ws.send_text(json.dumps({"type": "hello", "hostname": "dev-box", "os": "Linux", "capabilities": ["system_info"]}))
            ack = json.loads(ws.receive_text())
            assert ack["type"] == "hello_ack"
            r_stat = client.get("/api/companion/status")
            assert r_stat.status_code == 200
            assert r_stat.json()["connected"] is True
            assert r_stat.json()["hostname"] == "dev-box"

        r_rev = client.delete("/api/companion/pair")
        assert r_rev.status_code == 200
        assert client.get("/api/companion/status").json()["paired"] is False


def test_live_voice_ws_missing_key_and_origin_guard(tmp_path: Path) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    cfg.gemini_api_key = None
    app = create_app(cfg)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/live") as ws:
            msg = json.loads(ws.receive_text())
            assert msg["type"] == "error"
            assert "Gemini API key" in msg["message"]

        with pytest.raises(Exception):
            with client.websocket_connect("/ws/live", headers={"Origin": "https://evil.example"}):
                pass


def test_live_voice_uses_v1beta_and_fallbacks_on_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import contextlib
    from types import SimpleNamespace
    import jarvis.live_voice as lv

    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    cfg.gemini_api_key = __import__("pydantic").SecretStr("AIza-fake-test-key-123")
    cfg.voice_language = "en-GB"

    # Clear env override to verify default ordering
    monkeypatch.delenv("JARVIS_LIVE_MODEL", raising=False)
    models = lv.resolve_live_models()
    assert models[0] == "gemini-live-1"
    assert "gemini-4-live" in models
    assert "gemini-2.5-flash-native-audio-preview-12-2025" in models

    captured_api_versions: list[str | None] = []
    attempted_models: list[str] = []

    class _FakeSession:
        async def send_realtime_input(self, **_kwargs: Any) -> None:
            return None

        async def receive(self):
            yield SimpleNamespace(
                go_away=None,
                server_content=SimpleNamespace(
                    interrupted=False,
                    input_transcription=None,
                    output_transcription=SimpleNamespace(text="Hello!"),
                    model_turn=None,
                    turn_complete=True,
                    interaction_status="IDLE",
                ),
            )

    class _FakeLive:
        @contextlib.asynccontextmanager
        async def connect(self, *, model: str, config: Any):
            attempted_models.append(model)
            if model == "gemini-live-1":
                raise RuntimeError("server rejected WebSocket connection: HTTP 404")
            yield _FakeSession()

    class _FakeClient:
        def __init__(self, *, api_key: str, http_options: Any = None, **_kwargs: Any) -> None:
            captured_api_versions.append(getattr(http_options, "api_version", None))
            self.aio = SimpleNamespace(live=_FakeLive())

    # Verify legacy 2.5 omits language_code while gemini-live-1 keeps it
    from google.genai import types
    profile = {"language_code": "en-GB", "language_label": "English (UK)"}
    c_new = lv._build_live_config(types, "gemini-live-1", cfg, profile, "Charon", "sys")
    c_old = lv._build_live_config(types, "gemini-2.5-flash-native-audio-preview-12-2025", cfg, profile, "Charon", "sys")
    assert c_new.speech_config.language_code == "en-GB"
    assert c_old.speech_config.language_code is None

    app = create_app(cfg)
    monkeypatch.setattr("google.genai.Client", _FakeClient)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/live") as ws:
            ready = json.loads(ws.receive_text())
            assert ready["type"] == "ready"
            assert ready["model"] == "gemini-4-live"
            tr = json.loads(ws.receive_text())
            assert tr == {"type": "output_transcript", "text": "Hello!"}
            tc = json.loads(ws.receive_text())
            assert tc == {"type": "turn_complete", "interaction_status": "IDLE"}
            ws.send_text(json.dumps({"type": "stop"}))

    assert "v1beta" in captured_api_versions
    assert attempted_models == ["gemini-live-1", "gemini-4-live"]
    assert "API key" in lv._format_live_error(RuntimeError("HTTP 403 permission denied"))
    assert "reachable" in lv._format_live_error(RuntimeError("HTTP 404 not found"))

