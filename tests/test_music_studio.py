"""Tests for Lyria 4 / 3.5 / 3 Clip music studio and Google Flow Music launcher."""

from __future__ import annotations

import asyncio
import base64
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from jarvis.config import JarvisConfig
from jarvis.local_fallback import handle_local_command
from jarvis.music_studio import (
    FLOW_MUSIC_URL,
    LYRIA_INTERACTIONS_URL,
    MAX_SESSION_GENERATED_TRACKS,
    GeneratedTrack,
    derive_track_title,
    generate_lyria_track,
    parse_interactions_response,
    prune_generated_tracks,
    sanitize_track_filename,
)
from jarvis.server import create_app
from jarvis.store import JarvisStore
from jarvis.tools import AssistantServices, TimerManager, build_toolkit


def _fake_audio_b64(raw: bytes = b"ID3-fake-mp3-audio-bytes") -> str:
    return base64.b64encode(raw).decode("ascii")


def test_parse_interactions_response_steps_and_fallbacks() -> None:
    raw_mp3 = b"ID3test-mp3-data"
    tid, audio, mime, lyrics = parse_interactions_response(
        {
            "id": "inter_123",
            "steps": [
                {"type": "user_input", "content": [{"type": "text", "text": "ignored"}]},
                {
                    "type": "model_output",
                    "content": [
                        {"type": "text", "text": "[Verse 1]\nNeon rain on glass"},
                        {"type": "audio", "data": _fake_audio_b64(raw_mp3), "mime_type": "audio/mp3"},
                    ],
                },
            ],
        },
    )
    assert tid == "inter_123"
    assert audio == raw_mp3
    assert mime == "audio/mpeg"
    assert "Neon rain on glass" in lyrics

    raw_wav = b"RIFF0000WAVEfmt "
    _, wav_bytes, wav_mime, _ = parse_interactions_response(
        {
            "id": "inter_wav",
            "steps": [
                {
                    "type": "model_output",
                    "content": [{"type": "audio", "data": _fake_audio_b64(raw_wav), "mime_type": "audio/x-wav"}],
                },
            ],
        },
    )
    assert wav_bytes == raw_wav
    assert wav_mime == "audio/wav"

    tid_fb, audio_fb, mime_fb, lyrics_fb = parse_interactions_response(
        {
            "id": "inter_fb",
            "output_audio": {"data": _fake_audio_b64(raw_mp3), "mime_type": "audio/mpeg"},
            "output_text": "[Chorus]\nFly away",
        },
    )
    assert tid_fb == "inter_fb"
    assert audio_fb == raw_mp3
    assert mime_fb == "audio/mpeg"
    assert lyrics_fb == "[Chorus]\nFly away"

    tid_out, audio_out, mime_out, lyrics_out = parse_interactions_response(
        {
            "id": "inter_out",
            "outputs": [
                {"type": "text", "text": "[Bridge]\nStars collide"},
                {"type": "audio", "data": _fake_audio_b64(raw_mp3), "mime_type": "audio/mpeg"},
            ],
        },
    )
    assert tid_out == "inter_out"
    assert audio_out == raw_mp3
    assert mime_out == "audio/mpeg"
    assert lyrics_out == "[Bridge]\nStars collide"

    with pytest.raises(ValueError, match="safety filters"):
        parse_interactions_response(
            {"errors": [{"code": "prohibited_content", "message": "Blocked by policy"}]},
        )

    with pytest.raises(ValueError, match="no audio data"):
        parse_interactions_response({"id": "empty", "steps": []})


def test_title_filename_and_pruning_helpers() -> None:
    assert sanitize_track_filename("Rainy Tokyo Lo-Fi Beat!", "wav") == "rainy-tokyo-lo-fi-beat.wav"
    assert sanitize_track_filename("   ", "mp3") == "jarvis-track.mp3"
    assert derive_track_title("Create a dreamy synthwave night drive!") == "Dreamy synthwave night drive"
    assert derive_track_title("", "[Chorus]\nMidnight stars") == "Midnight stars"

    store: dict[str, GeneratedTrack] = {}
    base_ts = time.time()
    for i in range(MAX_SESSION_GENERATED_TRACKS + 3):
        tr = GeneratedTrack(
            id=f"trk-{i}",
            title=f"Track {i}",
            prompt="test",
            model="lyria-4",
            mime_type="audio/mpeg",
            ext="mp3",
            audio_bytes=b"abc",
            created_at=base_ts + i,
        )
        store[tr.id] = tr
    prune_generated_tracks(store)
    assert len(store) == MAX_SESSION_GENERATED_TRACKS
    assert "trk-0" not in store
    assert f"trk-{MAX_SESSION_GENERATED_TRACKS + 2}" in store


def test_generate_lyria_track_request_contract_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeResponse:
        def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
            self.status_code = status_code
            self._payload = payload
            self.text = str(payload)

        def json(self) -> dict[str, Any]:
            return self._payload

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured["timeout"] = kwargs.get("timeout")

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> _FakeResponse:
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return _FakeResponse(
                captured.get("status", 200),
                captured.get(
                    "response",
                    {
                        "id": "inter_999",
                        "steps": [
                            {
                                "type": "model_output",
                                "content": [
                                    {"type": "text", "text": "[Intro]\nWarm Rhodes chords"},
                                    {"type": "audio", "data": _fake_audio_b64(b"RIFFWAVE"), "mime_type": "audio/wav"},
                                ],
                            },
                        ],
                    },
                ),
            )

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)

    with pytest.raises(ValueError, match="paid-tier Gemini API key"):
        asyncio.run(generate_lyria_track(api_key="", prompt="test beat"))

    # Explicit non-lyria-4 model on edit request is rejected clearly
    with pytest.raises(ValueError, match="lyria-4"):
        asyncio.run(
            generate_lyria_track(
                api_key="AIza-fake-key",
                prompt="Add electric guitar solo",
                model="lyria-3.5",
                output_format="wav",
                previous_interaction_id="inter_parent",
                parent_track_id="trk-parent",
            ),
        )

    # lyria-3.5 omits WAV response_format (only lyria-4 supports lossless WAV)
    asyncio.run(
        generate_lyria_track(
            api_key="AIza-fake-key",
            prompt="Acoustic folk song",
            model="lyria-3.5",
            output_format="wav",
        ),
    )
    assert captured["json"]["model"] == "lyria-3.5"
    assert "response_format" not in captured["json"]
    assert captured["timeout"] == 300.0

    # Empty/default model on edit request uses lyria-4, omits Api-Revision / system_instruction / thinking_config, includes WAV format
    tr = asyncio.run(
        generate_lyria_track(
            api_key="AIza-fake-key",
            prompt="Add electric guitar solo",
            model="",
            output_format="wav",
            previous_interaction_id="inter_parent",
            parent_track_id="trk-parent",
        ),
    )
    assert captured["url"] == LYRIA_INTERACTIONS_URL
    assert captured["headers"]["x-goog-api-key"] == "AIza-fake-key"
    assert "Api-Revision" not in captured["headers"]
    assert captured["json"]["model"] == "lyria-4"
    assert captured["json"]["previous_interaction_id"] == "inter_parent"
    assert captured["json"]["response_format"] == {"type": "audio", "mime_type": "audio/wav"}
    assert "system_instruction" not in captured["json"]
    assert "thinking_config" not in captured["json"]
    assert captured["timeout"] == 300.0
    assert tr.public_dict()["can_edit"] is True
    assert tr.ext == "wav"
    assert tr.interaction_id == "inter_999"
    assert tr.parent_track_id == "trk-parent"

    captured["status"] = 403
    captured["response"] = {"error": {"status": "PERMISSION_DENIED", "message": "paid tier required"}}
    with pytest.raises(ValueError, match="paid-tier Gemini API key"):
        asyncio.run(generate_lyria_track(api_key="AIza-fake-key", prompt="chill beat"))

    captured["status"] = 429
    captured["response"] = {"error": {"status": "RESOURCE_EXHAUSTED", "message": "quota exceeded"}}
    with pytest.raises(ValueError, match="quota"):
        asyncio.run(generate_lyria_track(api_key="AIza-fake-key", prompt="chill beat"))


def test_tools_and_local_fallback_flow_music(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    cfg.gemini_api_key = None
    store = JarvisStore(tmp_path / "jarvis.db")
    services = AssistantServices(store=store, timers=TimerManager())
    services.config = cfg

    toolkit = build_toolkit(services, workspace_dir=tmp_path)
    schemas = asyncio.run(toolkit.get_tool_schemas())
    tool_names = {s["function"]["name"] for s in schemas}
    assert {"generate_music", "edit_music", "open_flow_music"}.issubset(tool_names)

    # Unkeyed generate_music / edit_music return lyria_error instead of hijacking with Flow Music
    res_gen = asyncio.run(services.generate_music("chill synthwave loop"))
    assert res_gen["action"] == "lyria_error"
    assert res_gen["needs_key"] is True
    assert "Gemini API key" in res_gen["error"]

    res_edit = asyncio.run(services.edit_music("make drums louder"))
    assert res_edit["action"] == "lyria_error"
    assert res_edit["needs_key"] is True

    # Explicit open_flow_music remains available when user asks for Flow Music / Producer AI
    res_open = services.open_flow_music("anime OP rock 140bpm")
    assert res_open["action"] == "open_flow_music"
    assert res_open["prompt"] == "anime OP rock 140bpm"

    # Local fallback routes explicit Flow Music intents to open_flow_music
    r1 = asyncio.run(handle_local_command("open flow music and make a rainy lo-fi track", services, "Sir"))
    assert r1 is not None
    assert r1.tool_name == "open_flow_music"
    assert r1.tool_output["url"] == FLOW_MUSIC_URL
    assert "rainy lo-fi" in r1.tool_output["prompt"]

    # Unkeyed generic song generation returns direct Lyria 4 setup error (not Flow Music card)
    r2 = asyncio.run(handle_local_command("create a cyberpunk synthwave beat", services, "Sir"))
    assert r2 is not None
    assert r2.tool_name == "generate_music"
    assert r2.tool_output["action"] == "lyria_error"
    assert r2.tool_output["needs_key"] is True
    assert "Lyria 4" in r2.reply

    # With a Gemini API key set, local fallback calls generate_music directly via Lyria 4
    from pydantic import SecretStr

    cfg.gemini_api_key = SecretStr("AIza-test-key")
    seen_calls: list[dict[str, Any]] = []

    async def _fake_lyria(**kwargs: Any) -> GeneratedTrack:
        seen_calls.append(kwargs)
        is_edit = bool(kwargs.get("previous_interaction_id"))
        return GeneratedTrack(
            id="trk-edit-1" if is_edit else "trk-orig-1",
            title="Cyberpunk Beat (Edit)" if is_edit else "Cyberpunk Beat",
            prompt=kwargs["prompt"],
            model="lyria-4",
            mime_type="audio/mpeg",
            ext="mp3",
            audio_bytes=b"ID3fake",
            interaction_id="inter-edit-1" if is_edit else "inter-orig-1",
            parent_track_id=kwargs.get("parent_track_id", ""),
        )

    monkeypatch.setattr("jarvis.music_studio.generate_lyria_track", _fake_lyria)
    r2_keyed = asyncio.run(handle_local_command("create a cyberpunk synthwave beat", services, "Sir"))
    assert r2_keyed is not None
    assert r2_keyed.tool_name == "generate_music"
    assert r2_keyed.tool_output["action"] == "play_generated_music"
    assert r2_keyed.tool_output["track"]["id"] == "trk-orig-1"

    # Simulate server restart: edit_music falls back to newest editable track in store
    services.generated_tracks.clear()
    services.last_generated_track_id = ""
    res_edit_after_restart = asyncio.run(services.edit_music("add electric guitar solo"))
    assert res_edit_after_restart["action"] == "play_generated_music"
    assert res_edit_after_restart["track"]["id"] == "trk-edit-1"
    assert seen_calls[-1]["previous_interaction_id"] == "inter-orig-1"

    r3 = asyncio.run(handle_local_command("send prompt to flow music: dreamy anime piano ost", services, "Sir"))
    assert r3 is not None
    assert r3.tool_name == "open_flow_music"
    assert r3.tool_output["prompt"] == "dreamy anime piano ost"

    r4 = asyncio.run(handle_local_command("make a chill bossa nova track in flow music", services, "Sir"))
    assert r4 is not None
    assert r4.tool_name == "open_flow_music"
    assert "bossa nova" in r4.tool_output["prompt"]

    r5 = asyncio.run(handle_local_command("open flow music app", services, "Sir"))
    assert r5 is not None
    assert r5.tool_name == "open_flow_music"
    assert r5.tool_output["url"] == FLOW_MUSIC_URL

    r_question = asyncio.run(handle_local_command("why doesn't it open in flow music", services, "Sir"))
    assert r_question.tool_name is None


def test_server_music_studio_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    cfg.gemini_api_key = None
    app = create_app(cfg)

    sample_audio = b"0123456789ABCDEF" * 4

    async def _mock_generate(**kwargs: Any) -> GeneratedTrack:
        return GeneratedTrack(
            id="trk-mock1",
            title="Tokyo Rain Beat",
            prompt=kwargs["prompt"],
            model=kwargs["model"],
            mime_type="audio/mpeg",
            ext="mp3",
            audio_bytes=sample_audio,
            lyrics="[Verse]\nCity lights",
            interaction_id="inter_mock1",
        )

    with TestClient(app) as client:
        # Config advertises Lyria settings
        rc = client.get("/api/config")
        assert rc.status_code == 200
        cdata = rc.json()
        assert cdata["lyria_model"] == "lyria-4"
        assert cdata["flow_music_url"] == FLOW_MUSIC_URL
        assert any(m["id"] == "lyria-4" for m in cdata["lyria_models"])

        # Initially empty
        rl = client.get("/api/music/generated")
        assert rl.status_code == 200
        assert rl.json()["items"] == []

        # Missing key returns 400 with Flow Music URL
        r_unkeyed = client.post("/api/music/generate", json={"prompt": "lo-fi rain"})
        assert r_unkeyed.status_code == 400
        assert r_unkeyed.json()["flow_music_url"] == FLOW_MUSIC_URL

        # Cross-origin mutation rejected
        r_csrf = client.post(
            "/api/music/generate",
            json={"prompt": "lo-fi rain"},
            headers={"Origin": "https://evil.example"},
        )
        assert r_csrf.status_code == 403

        # Mocked successful generation + listing + Range 206 + invalid 416 + download + delete
        monkeypatch.setattr("jarvis.server.generate_lyria_track", _mock_generate)
        r_ok = client.post("/api/music/generate", json={"prompt": "tokyo rain lo-fi", "model": "lyria-4"})
        assert r_ok.status_code == 200
        track = r_ok.json()["track"]
        assert track["id"] == "trk-mock1"
        assert track["can_edit"] is True

        rl2 = client.get("/api/music/generated")
        assert len(rl2.json()["items"]) == 1

        r_full = client.get(track["stream_url"])
        assert r_full.status_code == 200
        assert r_full.content == sample_audio
        assert r_full.headers["accept-ranges"] == "bytes"
        assert "inline" in r_full.headers["content-disposition"]

        r_part = client.get(track["stream_url"], headers={"Range": "bytes=0-3"})
        assert r_part.status_code == 206
        assert r_part.content == sample_audio[:4]
        assert r_part.headers["content-range"] == f"bytes 0-3/{len(sample_audio)}"

        r_bad_range = client.get(track["stream_url"], headers={"Range": "bytes=999-1000"})
        assert r_bad_range.status_code == 416

        r_dl = client.get(track["download_url"])
        assert r_dl.status_code == 200
        assert "attachment;" in r_dl.headers["content-disposition"]
        assert "tokyo-rain-beat.mp3" in r_dl.headers["content-disposition"]

        r_del = client.delete(track["stream_url"])
        assert r_del.status_code == 200
        assert r_del.json()["ok"] is True

        r_missing = client.get(track["stream_url"])
        assert r_missing.status_code == 404
