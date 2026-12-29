"""Regression tests for v1.4.13 audit fixes."""

from __future__ import annotations

import asyncio
import io
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from agentscope.credential import GeminiCredential
from starlette.testclient import TestClient

from jarvis.attachments import (
    MAX_DOCX_UNCOMPRESSED_BYTES,
    _extract_docx_text,
    _is_likely_text,
)
from jarvis.config import JarvisConfig
from jarvis.music_studio import generate_lyria_track, parse_interactions_response
from jarvis.providers import JarvisGeminiChatModel
from jarvis.server import create_app
from jarvis.store import JarvisStore
from jarvis.tools import AssistantServices, TimerManager
from jarvis.voice import resolve_tts_profile


def test_multi_user_ssrf_endpoint_url_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    app = create_app(cfg, multi_user=True)
    with TestClient(app) as client:
        r_meta = client.post("/api/config", json={"openai_base_url": "http://169.254.169.254/latest/meta-data"})
        assert r_meta.status_code == 400
        r_ollama = client.post("/api/config", json={"ollama_host": "http://127.0.0.1:11434"})
        assert r_ollama.status_code == 400

    # Also verify config apply_updates enforces cloud SSRF check when JARVIS_MULTI_USER is set
    monkeypatch.setenv("JARVIS_MULTI_USER", "1")
    cfg2 = JarvisConfig(
        workspace_dir=tmp_path,
        data_dir=tmp_path / "data2",
        env_file_path=tmp_path / ".env2",
    )
    with pytest.raises(ValueError):
        cfg2.apply_updates({"openai_base_url": "http://169.254.169.254/v1"})


def test_reminder_respects_user_timezone(tmp_path: Path) -> None:
    cfg = JarvisConfig(
        workspace_dir=tmp_path,
        data_dir=tmp_path / "data",
        env_file_path=tmp_path / ".env",
        user_timezone="Asia/Kolkata",
    )
    store = JarvisStore(tmp_path / "jarvis.db")
    services = AssistantServices(store=store, timers=TimerManager())
    services.config = cfg
    services.user_timezone = cfg.user_timezone

    res = services.add_reminder("Evening chai", "2027-01-15 18:30")
    assert res["due_at"]
    due_dt = datetime.fromisoformat(res["due_at"].replace("Z", "+00:00"))
    ist = due_dt.astimezone(ZoneInfo("Asia/Kolkata"))
    assert ist.hour == 18 and ist.minute == 30

    app = create_app(cfg)
    with TestClient(app) as client:
        r = client.post("/api/reminders", json={"text": "Morning walk", "due": "2027-01-16 07:15"})
        assert r.status_code == 201
        data = r.json()
        item = data.get("reminder", data)
        dt_rest = datetime.fromisoformat(item["due_at"].replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Kolkata"))
        assert dt_rest.hour == 7 and dt_rest.minute == 15


def test_docx_bounded_read_rejects_spoofed_zip_header(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<w:document><w:p><w:t>tiny</w:t></w:p></w:document>")

    def _spoofed_infolist(self: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
        info = zipfile.ZipInfo("word/document.xml")
        info.file_size = 10
        return [info]

    def _bomb_open(self: zipfile.ZipFile, name: str, mode: str = "r") -> io.BytesIO:
        return io.BytesIO(b"A" * (MAX_DOCX_UNCOMPRESSED_BYTES + 2048))

    monkeypatch.setattr(zipfile.ZipFile, "infolist", _spoofed_infolist)
    monkeypatch.setattr(zipfile.ZipFile, "open", _bomb_open)
    with pytest.raises(ValueError, match="10 MB"):
        _extract_docx_text(buf.getvalue())


def test_is_likely_text_handles_utf8_char_split_at_4096() -> None:
    # 4095 ASCII bytes + a 3-byte Japanese character spans across the 4096-byte sample boundary
    data = (b"a" * 4095) + "あいうえお".encode("utf-8") + (b"b" * 100)
    assert len(data) > 4096
    assert _is_likely_text(data) is True


def test_lyria_thought_filter_and_image_ref_rejection() -> None:
    inter_id, audio_bytes, mime, lyrics = parse_interactions_response(
        {
            "id": "inter_thought",
            "steps": [
                {
                    "type": "thought",
                    "content": [{"type": "text", "text": "internal scratchpad"}],
                },
                {
                    "type": "model_output",
                    "content": [
                        {"type": "text", "text": "hidden thought", "thought": True},
                        {"type": "text", "text": "internal note", "internal": True},
                        {"type": "text", "text": "[Verse]\nNeon glow"},
                        {"type": "audio", "data": "SUQz", "mime_type": "audio/mpeg"},
                    ],
                },
            ],
        },
    )
    assert lyrics == "[Verse]\nNeon glow"
    assert audio_bytes == b"ID3"
    assert mime == "audio/mpeg"
    assert inter_id == "inter_thought"

    with pytest.raises(ValueError, match="image"):
        asyncio.run(
            generate_lyria_track(
                api_key="AIza-fake-key",
                prompt="ambient ocean",
                model="lyria-4",
                reference_blocks=[{"type": "image", "data": "abcd", "mime_type": "image/png"}],
            ),
        )


def test_dashscope_voice_does_not_leak_into_gemini_tts(tmp_path: Path) -> None:
    cfg = JarvisConfig(
        workspace_dir=tmp_path,
        data_dir=tmp_path / "data",
        env_file_path=tmp_path / ".env",
        cloud_tts_voice="Cherry",
        voice_preset="jarvis",
    )
    profile = resolve_tts_profile(cfg)
    assert profile["dashscope_voice"] == "Cherry"
    assert profile["gemini_voice"] != "Cherry"


def test_gemini_chat_model_case_insensitive_3_4_check(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: dict[str, Any] = {}
    restore_called = {"ok": False}

    class _Captured(Exception):
        pass

    class _FakeModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            captured_kwargs.update(kwargs)
            raise _Captured()

    class _FakeClient:
        aio = SimpleNamespace(models=_FakeModels())

    cred = GeminiCredential(id="test-gemini", name="Test Gemini", api_key="fake-key")
    model = JarvisGeminiChatModel(credential=cred, model="GEMINI-3.5-FLASH", stream=False)
    model.parameters.temperature = 0.7
    model.parameters.top_p = 0.9
    monkeypatch.setattr(model, "_get_genai_client", lambda: _FakeClient())

    async def _fake_format(self: Any, _msgs: Any) -> list[Any]:
        return []

    def _fake_restore(m: Any) -> Any:
        restore_called["ok"] = True
        return m

    monkeypatch.setattr(type(model.formatter), "format", _fake_format)
    monkeypatch.setattr("jarvis.providers.restore_gemini_thought_signatures", _fake_restore)

    with pytest.raises(_Captured):
        asyncio.run(model._call_api("GEMINI-3.5-FLASH", []))
    assert restore_called["ok"] is True
    assert "temperature" not in captured_kwargs["config"]
    assert "top_p" not in captured_kwargs["config"]
    assert captured_kwargs["config"]["thinking_config"]["thinking_level"] in {"MINIMAL", "MEDIUM"}


def test_chunked_upload_returns_413_with_sid_cookie(tmp_path: Path) -> None:
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    app = create_app(cfg, multi_user=True)

    oversized_body = (
        b'--b\r\nContent-Disposition: form-data; name="audio"; filename="a.webm"\r\n'
        b"Content-Type: audio/webm\r\n\r\n"
        + (b"x" * (12 * 1024 * 1024))
        + b"\r\n--b--\r\n"
    )

    def _chunk_gen():
        step = 512 * 1024
        for i in range(0, len(oversized_body), step):
            yield oversized_body[i : i + step]

    with TestClient(app) as client:
        r = client.post(
            "/api/voice/stt",
            content=_chunk_gen(),
            headers={"Content-Type": "multipart/form-data; boundary=b"},
        )
        assert r.status_code == 413
        assert "jarvis_sid" in r.cookies
