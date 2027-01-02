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
        manifest_resp = client.get("/manifest.webmanifest")
        assert manifest_resp.status_code == 200
        assert manifest_resp.json()["start_url"] == "/"
        sw_resp = client.get("/sw.js")
        assert sw_resp.status_code == 200
        assert sw_resp.headers.get("service-worker-allowed") == "/"
        links_resp = client.get("/.well-known/assetlinks.json")
        assert links_resp.status_code == 200
        assert links_resp.json()[0]["target"]["package_name"] == "com.raidennyx.jarvis"
        assert client.get("/static/icons/icon-192.png").status_code == 200
        apk_path = Path("jarvis/web/downloads/jarvis-v1.4.0.apk")
        if apk_path.is_file():
            apk_resp = client.get("/download/jarvis-v1.4.0.apk")
            assert apk_resp.status_code == 200
            assert apk_resp.headers.get("content-type", "").startswith("application/vnd.android.package-archive")
            assert 'filename="jarvis-v1.4.0.apk"' in apk_resp.headers.get("content-disposition", "")
        assert client.get("/download/not-an-apk.txt").status_code == 404
        assert client.get("/download/missing-file.apk").status_code == 404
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


def test_tts_endpoint_and_elevenlabs_removed(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, patch

    from jarvis.voice import SynthesizedAudio

    app = create_app(_make_config(tmp_path))
    with TestClient(app) as client:
        # Removed ElevenLabs endpoint must return 404
        assert client.get("/api/voice/elevenlabs/voices").status_code == 404

        upd = client.post(
            "/api/config",
            json={
                "tts_provider": "elevenlabs",
                "ui_mode": "anime",
                "voice_preset": "anime_bright",
                "persist": False,
            },
        )
        assert upd.status_code == 200
        data = upd.json()
        assert "elevenlabs" not in data["configured_tts_providers"]
        assert "elevenlabs" not in data["cloud_voices"]
        assert data["tts_provider"] == "auto"
        assert data["ui_mode"] == "anime"
        assert data["voice_preset"] == "anime_bright"

        mocked_audio = SynthesizedAudio(audio_bytes=b"MP3BYTES", media_type="audio/mpeg", backend="edge")
        with patch("jarvis.server.synthesize_speech", new=AsyncMock(return_value=mocked_audio)):
            tts_res = client.post(
                "/api/voice/tts",
                json={"text": "Konichiwa!", "preset": "anime_bright", "backend": "edge"},
            )
            assert tts_res.status_code == 200
            assert tts_res.headers.get("x-jarvis-tts-backend") == "edge"
            assert tts_res.content == b"MP3BYTES"

        # Explicit browser override in live preview returns browser mode
        browser_res = client.post("/api/voice/tts", json={"text": "Test", "backend": "browser"})
        assert browser_res.status_code == 200
        assert browser_res.json()["mode"] == "browser"


def test_multi_user_isolation_and_origin_guards(tmp_path: Path) -> None:
    app = create_app(_make_config(tmp_path), multi_user=True)
    with TestClient(app) as client_a:
        client_b = TestClient(app)
        # Initial page load assigns distinct HttpOnly jarvis_sid cookies
        ra = client_a.get("/")
        rb = client_b.get("/")
        assert ra.status_code == 200 and rb.status_code == 200
        assert "jarvis_sid" in ra.cookies and "jarvis_sid" in rb.cookies
        assert ra.cookies["jarvis_sid"] != rb.cookies["jarvis_sid"]

        # /api/health with unknown cookie must not allocate a session or fail
        h_bad = client_a.get("/api/health", headers={"Cookie": "jarvis_sid=nonexistent_session_cookie_12345"})
        assert h_bad.status_code == 200 and h_bad.json()["ok"] is True

        # Cross-origin mutation rejected with 403
        bad = client_a.post(
            "/api/config",
            headers={"Origin": "https://evil.example"},
            json={"ui_mode": "anime"},
        )
        assert bad.status_code == 403

        # Client A configures a Gemini key + persist=True (must NOT write .env) + saves memory/note
        fake_gemini = "AIza" + "FakeIsolatedKey123456"
        upd_a = client_a.post(
            "/api/config",
            json={"provider": "gemini", "api_key": fake_gemini, "api_key_provider": "gemini", "persist": True},
        )
        assert upd_a.status_code == 200
        assert upd_a.json()["configured_providers"]["gemini"] is True
        assert not (tmp_path / ".env").exists()

        client_a.post("/api/memory", json={"fact": "Client A secret", "category": "general"})
        client_a.post("/api/notes", json={"title": "A", "content": "Private note A"})

        # Client B sees completely isolated config and empty data
        cfg_b = client_b.get("/api/config").json()
        assert cfg_b["configured_providers"]["gemini"] is False
        assert cfg_b["mode"] == "local"
        assert client_b.get("/api/memory").json()["items"] == []
        assert client_b.get("/api/notes").json()["items"] == []

        # WebSocket echoes req_id and keeps snapshots isolated
        with client_a.websocket_connect("/ws") as ws_a, client_b.websocket_connect("/ws") as ws_b:
            snap_a = json.loads(ws_a.receive_text())
            snap_b = json.loads(ws_b.receive_text())
            assert snap_a["config"]["configured_providers"]["gemini"] is True
            assert snap_b["config"]["configured_providers"]["gemini"] is False

            ws_b.send_text(json.dumps({"type": "update_config", "req_id": "cfg-77", "payload": {"ui_mode": "anime"}}))
            got_ack = False
            for _ in range(10):
                pkt = json.loads(ws_b.receive_text())
                if pkt.get("type") == "config_ack":
                    assert pkt["ok"] is True
                    assert pkt["req_id"] == "cfg-77"
                    got_ack = True
                    break
            assert got_ack is True

            # Client A's ui_mode stays untouched by Client B
            assert client_a.get("/api/config").json()["ui_mode"] == "jarvis"


def test_atomic_config_retry_after_and_hashed_voice_caches(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, patch

    from jarvis.voice import _secret_cache_key

    cfg = _make_config(tmp_path)
    # Invalid key alongside ui_mode change must roll back ui_mode completely
    try:
        cfg.apply_updates({"ui_mode": "anime", "api_key": "sk_wrong_slot", "api_key_provider": "auto"})
        raise AssertionError("Expected ValueError for unsupported sk_ key in LLM field")
    except ValueError:
        pass
    assert cfg.ui_mode == "jarvis"

    # Hashed cache key never exposes raw key
    raw_secret = "AIza" + "DoNotStoreRawKey98765"
    hashed = _secret_cache_key(raw_secret)
    assert raw_secret not in hashed and len(hashed) == 24

    app = create_app(cfg)
    with TestClient(app) as client:
        err_msg = "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'Please retry in 2h1m31s.', 'details': [{'retryDelay': '7291s'}]}}"
        with patch("jarvis.server.synthesize_speech", new=AsyncMock(side_effect=RuntimeError(err_msg))):
            resp = client.post("/api/voice/tts", json={"text": "Hello", "backend": "gemini"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["code"] == "quota_exceeded"
            assert data["retry_after_seconds"] == 7291
            assert "{" not in data["warning"]
            assert "~2h" in data["warning"]


def test_edge_tts_cloud_memories_briefing_and_pruning(tmp_path: Path) -> None:
    import asyncio
    from unittest.mock import AsyncMock, patch

    from jarvis.local_fallback import handle_local_command
    from jarvis.store import JarvisStore
    from jarvis.tools import AssistantServices
    from jarvis.telemetry import TimerManager
    from jarvis.voice import _resolve_edge_voice

    cfg = _make_config(tmp_path)
    cfg.apply_updates({"tts_provider": "edge"})
    assert cfg.active_tts_backend() == "edge"
    assert cfg.public_dict()["configured_tts_providers"]["edge"] is True

    v_en, _, _ = _resolve_edge_voice("Good day, Sir.", "auto", "male", "jarvis")
    v_ja, _, _ = _resolve_edge_voice("こんにちは！", "auto", "female", "anime_bright")
    assert v_en == "en-GB-RyanNeural"
    assert v_ja == "ja-JP-NanamiNeural"

    # Session JSON pruning keeps newest max_sessions
    store = JarvisStore(tmp_path / "prune_data")
    for i in range(6):
        store.save_session(f"sess-{i}", {"n": i}, max_sessions=3)
    assert len(store.list_sessions(limit=20)) == 3

    # Cloud memory sync flows into WebSocket agent's system prompt
    app = create_app(_make_config(tmp_path))
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            _ = json.loads(ws.receive_text())
            ws.send_text(json.dumps({
                "type": "sync_cloud_memories",
                "memories": [{"category": "preference", "fact": "Drinks matcha latte"}],
            }))
            ws.send_text(json.dumps({"type": "ping"}))
            _ = json.loads(ws.receive_text())
        assert "Drinks matcha latte" in app.state.jarvis_agent._build_system_prompt()

    # Daily briefing local fallback command works cleanly offline with mocked weather/news
    services = AssistantServices(store, TimerManager())
    with (
        patch.object(services, "get_weather", new=AsyncMock(return_value={"location": "Bengaluru", "temperature_c": 24, "condition": "Clear"})),
        patch.object(services, "get_news", new=AsyncMock(return_value={"headlines": [{"title": "Headline One"}]})),
    ):
        res = asyncio.run(handle_local_command("give me my morning briefing", services, user_name="Sir"))
        assert res.tool_name == "get_daily_briefing"
        assert "24°C" in res.reply and "Headline One" in res.reply


def test_music_search_endpoint(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, patch

    from jarvis.tools import AssistantServices

    app = create_app(_make_config(tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/music/search").status_code == 400
        mock_tracks = [
            {
                "id": "dQw4w9WgXcQ",
                "title": "Sample Track",
                "channel": "Sample Channel",
                "duration": "3:33",
                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "source": "youtube",
            }
        ]
        with patch.object(AssistantServices, "_search_youtube_videos", new=AsyncMock(return_value=mock_tracks)):
            resp = client.get("/api/music/search?q=sample+anime")
            assert resp.status_code == 200
            data = resp.json()
            assert data["source"] == "youtube"
            assert data["query"] == "sample anime"
            assert data["tracks"][0]["id"] == "dQw4w9WgXcQ"


def test_kokoro_integration(tmp_path: Path) -> None:
    import asyncio
    from unittest.mock import AsyncMock, patch

    from jarvis.local_fallback import handle_local_command
    from jarvis.store import JarvisStore
    from jarvis.telemetry import TimerManager
    from jarvis.tools import AssistantServices

    store = JarvisStore(tmp_path / "kdata")
    services = AssistantServices(store, TimerManager())
    assert services.open_kokoro("music")["url"] == "https://raidennyx.github.io/kokoro/music"
    assert services.open_kokoro("dashboard")["url"] == "https://raidennyx.github.io/kokoro/library?view=dashboard&tab=watching"
    assert services.open_kokoro("home", query="frieren")["url"] == "https://raidennyx.github.io/kokoro/search?q=frieren"
    assert services.open_kokoro(anime_id=16498)["url"] == "https://raidennyx.github.io/kokoro/anime/16498"

    loc = asyncio.run(handle_local_command("open kokoro music", services, user_name="Sir"))
    assert loc is not None and loc.tool_name == "open_kokoro"
    assert loc.tool_output["url"] == "https://raidennyx.github.io/kokoro/music"

    app = create_app(_make_config(tmp_path))
    with TestClient(app) as client:
        idx = client.get("/")
        assert "https://raidennyx.github.io" in idx.headers.get("content-security-policy", "")
        mock_payload = {
            "source": "kokoro",
            "query": "frieren",
            "sort": "TRENDING_DESC",
            "items": [{"id": 154587, "title": "Frieren", "url": "https://raidennyx.github.io/kokoro/anime/154587"}],
            "browse_url": "https://raidennyx.github.io/kokoro/anime",
        }
        with patch.object(AssistantServices, "search_kokoro_anime", new=AsyncMock(return_value=mock_payload)):
            resp = client.get("/api/kokoro/catalog?q=frieren")
            assert resp.status_code == 200
            assert resp.json()["items"][0]["id"] == 154587

