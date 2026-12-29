"""Regression tests covering the full-repo bug audit fixes."""

from __future__ import annotations

import asyncio
import sys
import types
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from jarvis.config import JarvisConfig
from jarvis.local_fallback import handle_local_command
from jarvis.providers import JarvisGeminiChatModel, _decode_thought_signature
from jarvis.server import _is_same_origin, _parse_retry_after_seconds, create_app
from jarvis.store import JarvisStore
from jarvis.tools import (
    AssistantServices,
    TimerManager,
    _wmo_description,
    classify_music_query,
    lookup_app_entry,
    parse_due_timestamp,
    resolve_website_url,
    safe_calculate,
    validate_public_url,
)
from jarvis.voice import _call_dashscope_tts_sync, _resolve_edge_voice


def test_resolve_website_url_hardening() -> None:
    for bad in (
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "ftp://example.com",
        "http://127.1",
        "http://0177.0.0.1",
        "node.js docs",
        "https://example.com:99999",
    ):
        with pytest.raises(ValueError):
            resolve_website_url(bad)
    ok = resolve_website_url("example.com:8080")
    assert ok["url"] == "https://example.com:8080"


def test_safe_calculate_audit_edge_cases() -> None:
    assert safe_calculate("round(1,100)") == 1
    assert safe_calculate("15% of (100+200)") == 45
    assert safe_calculate("10 % 3") == 1
    with pytest.raises(ValueError):
        safe_calculate("True + True")
    with pytest.raises(ValueError):
        safe_calculate("((9**1000)**300)**300")


def test_due_parser_and_url_ssrf_and_tool_helpers() -> None:
    assert parse_due_timestamp("13:00 pm") is None
    assert parse_due_timestamp("0:30 am") is None
    assert parse_due_timestamp("25:99") is None
    assert parse_due_timestamp("tomorrow at 9am") is not None
    assert parse_due_timestamp("1h 30m") is not None
    assert parse_due_timestamp("18:30", tz_name="Asia/Kolkata") is not None

    with pytest.raises(ValueError):
        validate_public_url("http://100.64.0.1/")

    assert AssistantServices.extract_youtube_video_id("https://evil-youtube.com/watch?v=dQw4w9WgXcQ") == ""
    assert AssistantServices.extract_youtube_video_id("https://notyoutu.be/dQw4w9WgXcQ") == ""
    assert AssistantServices.extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ12345") == ""
    assert AssistantServices.extract_youtube_video_id("https://youtube.com/live/dQw4w9WgXcQ") == "dQw4w9WgXcQ"

    assert classify_music_query("my favorites")[0] == "liked_songs"
    assert classify_music_query("my shuffle playlist") == ("playlist", "shuffle")
    assert lookup_app_entry("the spotify app") is not None
    assert lookup_app_entry("spotify app on my pc") is not None
    assert "hail" in _wmo_description(96).lower()


async def test_local_fallback_collisions_and_value_errors(tmp_path: Path) -> None:
    svc = AssistantServices(JarvisStore(tmp_path), TimerManager())

    r_big = await handle_local_command("set a 200 hour timer", svc)
    assert r_big is not None and "7 days" in r_big.reply

    r_empty_rem = await handle_local_command("remind me to in 5 minutes", svc)
    assert r_empty_rem is not None and "empty" in r_empty_rem.reply.lower()

    r_mem = await handle_local_command("remember that I prefer anime mode", svc)
    assert r_mem is not None and r_mem.tool_name == "remember_fact"

    r_note = await handle_local_command("note: morning briefing agenda", svc)
    assert r_note is not None and r_note.tool_name == "add_note"

    r_batt = await handle_local_command("remind me to check battery level", svc)
    assert r_batt is not None and r_batt.tool_name == "add_reminder"

    r_ktimer = await handle_local_command("remind me to buy a kitchen timer in 20 minutes", svc)
    assert r_ktimer is not None and r_ktimer.tool_name == "add_reminder"

    r_pasta = await handle_local_command("Set a 5 minute timer for pasta.", svc)
    assert r_pasta is not None and r_pasta.tool_name == "start_timer" and "Pasta" in r_pasta.reply

    r_cancel = await handle_local_command("cancel my timer", svc)
    assert r_cancel is not None and r_cancel.tool_name == "cancel_timer"

    r_multi = await handle_local_command("set a timer for 1 hour 30 minutes", svc)
    assert r_multi is not None and r_multi.tool_args["seconds"] == 5400

    r_lbl = await handle_local_command("set a 2 second timer called 10m run", svc)
    assert r_lbl is not None and r_lbl.tool_args["seconds"] == 2 and "10m run" in r_lbl.reply

    r_open_sp = await handle_local_command("open spotify on my pc and search Daft Punk", svc)
    assert r_open_sp is not None and r_open_sp.tool_name == "open_website" and "Daft" in r_open_sp.reply

    r_open_note = await handle_local_command("open youtube and search study note", svc)
    assert r_open_note is not None and r_open_note.tool_name == "open_website"

    r_docs = await handle_local_command("open node.js docs", svc)
    assert r_docs is not None and r_docs.tool_name is None

    r_date = await handle_local_command("2026-12-26", svc)
    assert r_date is not None and r_date.tool_name is None


def test_providers_thinking_budget_and_uuid_signature() -> None:
    model = object.__new__(JarvisGeminiChatModel)
    model.parameters = types.SimpleNamespace(thinking_enable=False, thinking_budget=0)
    assert model._build_thinking_config("gemini-2.5-pro")["thinking_budget"] >= 128
    assert _decode_thought_signature(uuid.uuid4().hex) is None


def test_dashscope_tts_uses_parameters_voice_and_edge_latin_heuristic() -> None:
    captured: dict = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return []

    fake_ds = types.SimpleNamespace(
        MultiModalConversation=types.SimpleNamespace(call=fake_call)
    )
    with patch.dict(sys.modules, {"dashscope": fake_ds}):
        with patch("jarvis.voice.DashScopeTTSModel._aggregate_sync", return_value="ok"):
            assert _call_dashscope_tts_sync("sk-test", "qwen3-tts-flash", "Cherry", "Hello") == "ok"
    assert captured["voice"] == "Cherry"
    assert captured["model"] == "qwen3-tts-flash"

    es_voice, _, _ = _resolve_edge_voice("Hola, ¿cómo estás hoy? Buenos días.", "auto", "male", "jarvis")
    assert es_voice.startswith("es-")


def test_store_like_escape_and_tiebreaker(tmp_path: Path) -> None:
    st = JarvisStore(tmp_path)
    st.add_memory("50% discount", category="note")
    st.add_memory("500 apples", category="note")
    hits = st.list_memories(query="50%")
    assert [h["fact"] for h in hits] == ["50% discount"]

    st.add_note("first", "one")
    st.add_note("second", "two")
    notes = st.list_notes()
    assert notes[0]["title"] == "second"


def test_config_port_lang_and_env_model_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_PORT", "   notanumber   ")
    monkeypatch.setenv("JARVIS_VOICE_LANGUAGE", "ja-jp")
    cfg = JarvisConfig.from_env(data_dir=tmp_path)
    assert cfg.port == 8000
    assert cfg.voice_language == "ja-JP"

    env_file = tmp_path / ".env"
    env_file.write_text("JARVIS_PROVIDER=auto\nJARVIS_MODEL=gpt-4o-mini\n", encoding="utf-8")
    cfg2 = JarvisConfig(data_dir=tmp_path, env_file_path=env_file, model="gpt-4o-mini")
    cfg2.apply_updates({"api_key": "AIza" + "x" * 30, "api_key_provider": "youtube"}, persist=False)
    assert cfg2.model == "gpt-4o-mini"

    cfg2.apply_updates({"api_key": "AIza" + "y" * 30, "api_key_provider": "gemini"}, persist=True)
    assert cfg2.model is None
    assert "JARVIS_MODEL" not in env_file.read_text(encoding="utf-8")


def test_server_retry_origin_static_and_payload_guards(tmp_path: Path) -> None:
    assert _parse_retry_after_seconds("retry in 500ms") == 60
    assert _parse_retry_after_seconds("retry in 1m 2s") == 62
    assert _is_same_origin(
        {"origin": "http://jarvis-hud.cloud.run", "host": "jarvis-hud.cloud.run"},
        request_scheme="https",
    ) is False

    cfg = JarvisConfig(data_dir=tmp_path, env_file_path=tmp_path / ".env", mode="local")
    with TestClient(create_app(cfg, multi_user=True)) as client:
        assert client.get("/static/downloads/jarvis-v1.4.8.apk").status_code == 404
        assert client.post("/api/config", json=["not", "a", "dict"]).status_code == 400
        too_big = b"0" * (10 * 1024 * 1024 + 10)
        res = client.post(
            "/api/voice/stt",
            files={"file": ("big.webm", too_big, "audio/webm")},
        )
        assert res.status_code == 413
