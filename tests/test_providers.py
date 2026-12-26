"""Regression tests for provider auto-detection, model aliases, and Gemini schema sanitization."""

from pathlib import Path

from pydantic import SecretStr

from jarvis.config import JarvisConfig
from jarvis.providers import JarvisGeminiChatModel, build_chat_model, sanitize_gemini_schema
from jarvis.store import JarvisStore
from jarvis.telemetry import TimerManager
from jarvis.tools import AssistantServices, build_toolkit


def test_auto_key_prefix_detection_and_shadow_promotion(tmp_path: Path) -> None:
    cfg = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path)

    # First store a dummy OpenAI key so auto mode picks openai initially.
    cfg.apply_updates({"provider": "auto", "api_key": "sk-" + "fake-openai-test", "api_key_provider": "auto"})
    assert cfg.active_provider() == "openai"
    assert cfg.active_model_name() == "gpt-4o-mini"

    # Pasting a Gemini AIza key in auto mode must route to gemini and NOT be shadowed by openai.
    fake_gemini_key = "AIza" + "FakeTestKeyNotReal0000"
    cfg.apply_updates(
        {
            "provider": "auto",
            "api_key": fake_gemini_key,
            "api_key_provider": "auto",
            "model": "",
        },
    )
    assert cfg.has_key("gemini")
    assert cfg.active_provider() == "gemini"
    assert cfg.active_model_name() == "gemini-3.5-flash-lite"

    # Anthropic prefix check.
    cfg2 = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path)
    cfg2.apply_updates({"provider": "auto", "api_key": "sk-ant-" + "fake-test", "api_key_provider": "auto"})
    assert cfg2.active_provider() == "anthropic"
    assert cfg2.active_model_name() == "claude-sonnet-4-5"

    # New Google AI Studio Auth Key (AQ.) prefix check.
    cfg3 = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path)
    cfg3.apply_updates(
        {"provider": "auto", "api_key": "AQ." + "FakeAuthKeyNotReal0000", "api_key_provider": "auto"},
    )
    assert cfg3.has_key("gemini")
    assert cfg3.active_provider() == "gemini"
    assert cfg3.active_model_name() == "gemini-3.5-flash-lite"

    # Default localhost Ollama URL should not appear as configured.
    cfg3.apply_updates({"ollama_host": "http://127.0.0.1:11434"})
    assert cfg3.has_key("ollama") is False

    # Reject AQ. key accidentally pasted while OpenAI is selected without a custom base URL.
    import pytest

    cfg4 = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path, provider="openai")
    with pytest.raises(ValueError, match="Google Gemini"):
        cfg4.apply_updates({"provider": "openai", "api_key": "AQ." + "FakeAuthKeyNotReal0000", "api_key_provider": "openai"})

    # Reject unknown prefix in auto mode without a custom OpenAI base URL.
    cfg5 = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path, provider="auto")
    with pytest.raises(ValueError, match="auto-detect"):
        cfg5.apply_updates({"provider": "auto", "api_key": "zz-" + "unknown-key-format", "api_key_provider": "auto"})


def test_model_alias_normalization_and_stale_model_clear(tmp_path: Path) -> None:
    cfg = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path, provider="gemini")
    cfg.apply_updates({"model": "gemini"})
    assert cfg.model == "gemini-3.5-flash-lite"

    cfg.apply_updates({"model": "gemini pro"})
    assert cfg.model == "gemini-2.5-pro"

    cfg.apply_updates({"model": "gpt mini"})
    assert cfg.model == "gpt-4o-mini"

    # Switching provider without supplying a model clears the stale override.
    cfg.apply_updates({"provider": "openai"})
    assert cfg.model is None


def test_sanitize_gemini_schema_recursive() -> None:
    raw = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "metadata": {
                "anyOf": [
                    {"type": "object", "additionalProperties": True, "additional_properties": True},
                    {"type": "null"},
                ],
            },
        },
    }
    cleaned = sanitize_gemini_schema(raw)
    assert "additionalProperties" not in cleaned
    branch = cleaned["properties"]["metadata"]["anyOf"][0]
    assert "additionalProperties" not in branch
    assert "additional_properties" not in branch
    assert branch["type"] == "object"


async def test_gemini_format_tools_strips_additional_properties(tmp_path: Path) -> None:
    cfg = JarvisConfig(
        provider="gemini",
        gemini_api_key=SecretStr("AIza" + "FakeTestKeyNotReal0000"),
        data_dir=tmp_path,
        workspace_dir=tmp_path,
    )
    model, prov, model_name = build_chat_model(cfg)
    assert isinstance(model, JarvisGeminiChatModel)
    assert prov == "gemini"
    assert model_name == "gemini-3.5-flash-lite"

    toolkit = build_toolkit(AssistantServices(JarvisStore(tmp_path), TimerManager()), workspace_dir=tmp_path)
    schemas = await toolkit.get_tool_schemas()
    fmt_tools, _ = model._format_tools(schemas, None)
    assert fmt_tools is not None

    def has_forbidden_key(obj: object) -> bool:
        if isinstance(obj, dict):
            if "additionalProperties" in obj or "additional_properties" in obj:
                return True
            return any(has_forbidden_key(v) for v in obj.values())
        if isinstance(obj, list):
            return any(has_forbidden_key(i) for i in obj)
        return False

    assert not has_forbidden_key(fmt_tools)
    assert model._build_thinking_config("gemini-3.5-flash-lite") == {
        "include_thoughts": False,
        "thinking_level": "MINIMAL",
    }
    assert model._build_thinking_config("gemini-2.5-flash") == {
        "include_thoughts": False,
        "thinking_budget": 0,
    }

    compact_toolkit = build_toolkit(
        AssistantServices(JarvisStore(tmp_path), TimerManager()),
        workspace_dir=tmp_path,
        include_workspace_tools=False,
    )
    compact_schemas = await compact_toolkit.get_tool_schemas()
    compact_names = {s["function"]["name"] for s in compact_schemas}
    assert (
        "get_weather" in compact_names
        and "get_news" in compact_names
        and "search_images" in compact_names
        and "play_music" in compact_names
        and "control_music" in compact_names
    )
    assert "Bash" not in compact_names and "TaskUpdate" not in compact_names
    assert len(compact_schemas) < len(schemas)


def test_gemini_tts_backend_and_wav_wrapper(tmp_path: Path) -> None:
    from jarvis.voice import _pcm16_to_wav

    cfg = JarvisConfig(data_dir=tmp_path, workspace_dir=tmp_path)
    assert cfg.active_tts_backend() == "browser"
    cfg.apply_updates({"provider": "gemini", "api_key": "AQ." + "FakeAuthKeyNotReal0000", "api_key_provider": "gemini"})
    assert cfg.active_tts_backend() == "gemini"
    assert cfg.gemini_tts_voice == "Charon"
    cfg.apply_updates({"tts_provider": "browser"})
    assert cfg.active_tts_backend() == "browser"

    wav = _pcm16_to_wav(b"\x00\x00" * 16)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"


def test_restore_gemini_thought_signatures() -> None:
    import base64

    from jarvis.providers import restore_gemini_thought_signatures

    raw_sig = b"gemini-real-thought-signature-bytes-123456"
    b64_sig = base64.b64encode(raw_sig).decode("utf-8")

    # Single call with AgentScope base64-encoded signature in function_call.id
    msgs = [
        {"role": "user", "parts": [{"text": "weather in Bengaluru"}]},
        {
            "role": "model",
            "parts": [
                {"function_call": {"id": b64_sig, "name": "get_weather", "args": {"city": "Bengaluru"}}},
                {"function_call": {"id": "call_2", "name": "get_datetime", "args": {}}},
            ],
        },
        {
            "role": "model",
            "parts": [
                {"function_call": {"id": "legacy_id", "name": "get_weather", "args": {"city": "Delhi"}}},
            ],
        },
    ]
    out = restore_gemini_thought_signatures(msgs)
    assert out[1]["parts"][0]["thought_signature"] == raw_sig
    assert "thought_signature" not in out[1]["parts"][1]
    assert out[2]["parts"][0]["thought_signature"] == b"skip_thought_signature_validator"


def test_parse_youtube_search_results_and_control_music(tmp_path: Path) -> None:
    import json

    import pytest

    from jarvis.tools import parse_youtube_search_results

    fake_data = {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        {
                                            "videoRenderer": {
                                                "videoId": "dQw4w9WgXcQ",
                                                "title": {"runs": [{"text": "Elden Ring Main Theme"}]},
                                                "ownerText": {"runs": [{"text": "FromSoftware"}]},
                                                "lengthText": {"simpleText": "3:12"},
                                                "thumbnail": {
                                                    "thumbnails": [{"url": "//i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"}],
                                                },
                                            },
                                        },
                                        {"videoRenderer": {"videoId": "bad-id"}},
                                    ],
                                },
                            },
                        ],
                    },
                },
            },
        },
    }
    html_sample = f"<script>var ytInitialData = {json.dumps(fake_data)};</script>"
    hits = parse_youtube_search_results(html_sample, limit=3)
    assert len(hits) == 1
    assert hits[0]["id"] == "dQw4w9WgXcQ"
    assert hits[0]["title"] == "Elden Ring Main Theme"
    assert hits[0]["channel"] == "FromSoftware"
    assert hits[0]["duration"] == "3:12"
    assert hits[0]["thumbnail"] == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert hits[0]["source"] == "youtube"

    services = AssistantServices(JarvisStore(tmp_path), TimerManager())
    assert services.control_music("skip") == {"action": "control", "command": "next"}
    assert services.control_music("unpause") == {"action": "control", "command": "resume"}
    assert services.control_music("previous") == {"action": "control", "command": "prev"}
    with pytest.raises(ValueError, match="Unsupported music command"):
        services.control_music("warp_speed")


async def test_play_music_spotify_and_local_fallback(tmp_path: Path) -> None:
    from jarvis.local_fallback import handle_local_command
    from jarvis.tools import classify_music_query

    assert classify_music_query("my liked songs") == ("liked_songs", "Liked Songs")
    assert classify_music_query("songs from my liked songs playlist from spotify") == ("liked_songs", "Liked Songs")
    assert classify_music_query("my workout playlist") == ("playlist", "workout")
    assert classify_music_query("Blinding Lights") == ("track", "Blinding Lights")

    services = AssistantServices(JarvisStore(tmp_path), TimerManager())
    sp = await services.play_music("Blinding Lights", source="spotify")
    assert sp == {
        "action": "play",
        "source": "spotify",
        "requested_source": "spotify",
        "collection": "track",
        "playlist_name": "",
        "shuffle": False,
        "query": "Blinding Lights",
        "tracks": [],
    }

    liked = await services.play_music("songs from my liked songs playlist", source="auto")
    assert liked["source"] == "spotify"
    assert liked["collection"] == "liked_songs"
    assert liked["shuffle"] is False

    pl = await services.play_music("my chill vibes playlist", source="auto", shuffle=True)
    assert pl["source"] == "spotify"
    assert pl["collection"] == "playlist"
    assert pl["playlist_name"] == "chill vibes"
    assert pl["shuffle"] is True

    res_sp = await handle_local_command("play Blinding Lights on spotify", services)
    assert res_sp.tool_name == "play_music"
    assert res_sp.tool_args == {"query": "Blinding Lights", "source": "spotify", "shuffle": False}

    res_liked = await handle_local_command("shuffle songs from my liked songs playlist from spotify", services)
    assert res_liked.tool_name == "play_music"
    assert res_liked.tool_output["collection"] == "liked_songs"
    assert res_liked.tool_output["shuffle"] is True
    assert "Liked Songs" in res_liked.reply

    res_ctrl = await handle_local_command("pause the music", services)
    assert res_ctrl.tool_name == "control_music"
    assert res_ctrl.tool_output == {"action": "control", "command": "pause"}


async def test_open_website_and_open_app_safety_and_routing(tmp_path: Path) -> None:
    import pytest

    from jarvis.local_fallback import handle_local_command
    from jarvis.tools import resolve_website_url

    yt = resolve_website_url("YouTube", search="Elden Ring OST")
    assert yt["action"] == "open_url"
    assert yt["url"] == "https://www.youtube.com/results?search_query=Elden%20Ring%20OST"

    gh = resolve_website_url("github.com")
    assert gh["url"] == "https://github.com"

    with pytest.raises(ValueError, match="Unsupported|public website|not supported|credentials"):
        resolve_website_url("javascript:alert(1)")
    with pytest.raises(ValueError, match="public website"):
        resolve_website_url("localhost")
    with pytest.raises(ValueError, match="not supported"):
        resolve_website_url("http://127.0.0.1")

    services = AssistantServices(JarvisStore(tmp_path), TimerManager())
    r_yt = await handle_local_command("open youtube and search lo-fi beats", services)
    assert r_yt.tool_name == "open_website"
    assert r_yt.tool_output["url"] == "https://www.youtube.com/results?search_query=lo-fi%20beats"

    r_sp = await handle_local_command("launch spotify", services)
    assert r_sp.tool_name == "open_app"
    assert r_sp.tool_output["scheme_url"] == "spotify:"
    assert r_sp.tool_output["web_url"] == "https://open.spotify.com/"

    toolkit = build_toolkit(services, workspace_dir=tmp_path, include_workspace_tools=False)
    compact_names = {s["function"]["name"] for s in await toolkit.get_tool_schemas()}
    assert "open_website" in compact_names and "open_app" in compact_names


def test_voice_languages_and_anime_presets(tmp_path: Path) -> None:
    import pytest

    from jarvis.agent import JarvisAgent
    from jarvis.voice import resolve_tts_profile

    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    p_default = resolve_tts_profile(cfg)
    assert p_default["gemini_voice"] == "Charon"
    assert p_default["openai_voice"] == "onyx"
    assert p_default["language_code"] == "auto"

    cfg.apply_updates({"voice_language": "ja-JP", "voice_preset": "anime_bright"})
    p_anime = resolve_tts_profile(cfg)
    assert p_anime["gemini_voice"] == "Leda"
    assert p_anime["elevenlabs_voice"] == "g7LVvkPWALzPxOQbF6OE"
    assert p_anime["openai_voice"] == "nova"
    assert p_anime["whisper_language"] == "ja"
    assert "Japanese" in p_anime["style"]
    assert "anime" in p_anime["style"].lower()

    # Override per call
    p_shonen = resolve_tts_profile(cfg, language="hi-IN", preset="anime_shonen")
    assert p_shonen["gemini_voice"] == "Puck"
    assert p_shonen["elevenlabs_voice"] == "ktkP7Nsj67dw2zcplQYt"
    assert p_shonen["whisper_language"] == "hi"
    assert "Hindi" in p_shonen["style"]

    # Senpai preset check
    p_senpai = resolve_tts_profile(cfg, preset="anime_senpai")
    assert p_senpai["gemini_voice"] == "Aoede"
    assert p_senpai["elevenlabs_voice"] == "22N9cF8z0o7y23njdyaY"

    # System prompt reflects configured language, anime style cue, and anime UI mode
    cfg.apply_updates({"ui_mode": "anime"})
    agent = JarvisAgent(cfg)
    prompt = agent._build_system_prompt()
    assert "ja-JP" in prompt
    assert "anime" in prompt.lower()

    with pytest.raises(ValueError, match="Unsupported voice language"):
        cfg.apply_updates({"voice_language": "xx-BAD"})
    with pytest.raises(ValueError, match="Unsupported voice preset"):
        cfg.apply_updates({"voice_preset": "unknown_voice"})
    with pytest.raises(ValueError, match="Unsupported UI mode"):
        cfg.apply_updates({"ui_mode": "sepia"})


async def test_youtube_video_tools_and_routing(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, patch

    from jarvis.local_fallback import handle_local_command

    services = AssistantServices(JarvisStore(tmp_path), TimerManager())
    assert services.extract_youtube_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert services.extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ?t=42") == "dQw4w9WgXcQ"
    assert services.extract_youtube_video_id("https://www.youtube.com/shorts/abc123DEF45") == "abc123DEF45"
    assert services.extract_youtube_video_id("not a youtube url") == ""

    direct = await services.play_video("https://youtu.be/dQw4w9WgXcQ")
    assert direct["action"] == "play_video"
    assert direct["videos"][0]["id"] == "dQw4w9WgXcQ"

    assert services.control_video("min") == {"action": "control_video", "command": "minimize"}
    assert services.control_video("fullscreen") == {"action": "control_video", "command": "maximize"}
    assert services.control_video("normal") == {"action": "control_video", "command": "restore"}
    assert services.control_video("exit") == {"action": "control_video", "command": "close"}

    r_min = await handle_local_command("minimize video", services)
    assert r_min.tool_name == "control_video"
    assert r_min.tool_output == {"action": "control_video", "command": "minimize"}

    r_max = await handle_local_command("maximize the video player", services)
    assert r_max.tool_name == "control_video"
    assert r_max.tool_output == {"action": "control_video", "command": "maximize"}

    fake_videos = [{"id": "abc123DEF45", "title": "Elden Ring Trailer", "channel": "BANDAI", "duration": "2:30", "thumbnail": "", "url": "https://www.youtube.com/watch?v=abc123DEF45", "source": "youtube"}]
    with patch.object(services, "_search_youtube_videos", new=AsyncMock(return_value=fake_videos)):
        r_watch = await handle_local_command("watch Elden Ring trailer", services)
        assert r_watch.tool_name == "play_video"
        assert r_watch.tool_output["videos"][0]["id"] == "abc123DEF45"

        r_music = await handle_local_command("play Elden Ring main theme", services)
        assert r_music.tool_name == "play_music"

    toolkit = build_toolkit(services, workspace_dir=tmp_path, include_workspace_tools=False)
    compact_names = {s["function"]["name"] for s in await toolkit.get_tool_schemas()}
    assert "play_video" in compact_names and "control_video" in compact_names


async def test_elevenlabs_tts_and_ui_mode_routing(tmp_path: Path) -> None:
    from unittest.mock import patch
    import pytest

    from jarvis.local_fallback import handle_local_command
    from jarvis.voice import _ELEVENLABS_RESOLVED_VOICE_CACHE, _ELEVENLABS_VOICES_CACHE, resolve_tts_profile, synthesize_speech

    _ELEVENLABS_VOICES_CACHE.clear()
    _ELEVENLABS_RESOLVED_VOICE_CACHE.clear()
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    fake_el_key = "sk_" + "fake_elevenlabs_key_0000"

    # Pasting sk_ in LLM api_key box with auto provider gives helpful ElevenLabs hint
    with pytest.raises(ValueError, match="ElevenLabs"):
        cfg.apply_updates({"provider": "auto", "api_key": fake_el_key, "api_key_provider": "auto"})

    cfg.apply_updates({"elevenlabs_api_key": fake_el_key, "voice_preset": "anime_tsundere", "voice_language": "ja-JP"})
    assert cfg.has_key("elevenlabs") is True
    assert cfg.active_tts_backend() == "elevenlabs"
    assert fake_el_key not in str(cfg.public_dict())

    # Voice ID isolation: ElevenLabs ID must not override Gemini voice, and vice versa
    p_el_override = resolve_tts_profile(cfg, preset="anime_bright", voice_id="OZ0L6eISlOejga3XjDFt")
    assert p_el_override["elevenlabs_voice"] == "OZ0L6eISlOejga3XjDFt"
    assert p_el_override["gemini_voice"] == "Leda"

    p_gem_override = resolve_tts_profile(cfg, preset="anime_bright", voice_id="Kore")
    assert p_gem_override["gemini_voice"] == "Kore"
    assert p_gem_override["elevenlabs_voice"] == "g7LVvkPWALzPxOQbF6OE"

    captured_calls: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int = 200, content: bytes = b"ID3-MP3-DATA", payload=None) -> None:
            self.status_code = status_code
            self.content = content
            self._payload = payload or {}
            self.text = str(self._payload)

        def json(self):
            return self._payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def get(self, url: str, headers=None):
            return _FakeResp(
                200,
                payload={
                    "voices": [
                        {"voice_id": "cgSgspJ2msm6clMCkdW9", "name": "Jessica", "category": "premade", "labels": {"gender": "female"}},
                    ]
                },
            )

        async def post(self, url: str, headers=None, json=None):
            captured_calls.append({"url": url, "headers": headers, "json": json})
            if "voiceBlockedFree123" in url:
                return _FakeResp(402, payload={"detail": {"message": "Free users cannot use library voices via the API."}})
            return _FakeResp(200)

    with patch("jarvis.voice.httpx.AsyncClient", _FakeAsyncClient):
        audio = await synthesize_speech("Ohayo!", cfg, backend="elevenlabs", preset="anime_bright")
        assert audio is not None
        assert audio.backend == "elevenlabs"
        assert audio.media_type == "audio/mpeg"
        assert "g7LVvkPWALzPxOQbF6OE" in captured_calls[0]["url"]
        assert "mp3_44100_64" in captured_calls[0]["url"]
        assert captured_calls[0]["json"]["model_id"] == "eleven_flash_v2_5"
        assert captured_calls[0]["json"]["language_code"] == "ja"
        assert "style" in captured_calls[0]["json"]["voice_settings"]

        # Switch to eleven_multilingual_v2 and verify language_code is omitted
        cfg.apply_updates({"elevenlabs_tts_model": "eleven_multilingual_v2"})
        await synthesize_speech("Ohayo!", cfg, backend="elevenlabs", preset="anime_bright")
        assert captured_calls[1]["json"]["model_id"] == "eleven_multilingual_v2"
        assert "language_code" not in captured_calls[1]["json"]

        # Switch to eleven_v3 and check discrete stability-only payload
        cfg.apply_updates({"elevenlabs_tts_model": "eleven_v3"})
        await synthesize_speech("Sugoi!", cfg, backend="elevenlabs", preset="anime_tsundere")
        assert captured_calls[2]["json"]["voice_settings"] == {"stability": 0.0}

        # 402 Library block automatically retries using accessible premade account voice and caches it
        _ELEVENLABS_VOICES_CACHE.clear()
        _ELEVENLABS_RESOLVED_VOICE_CACHE.clear()
        cfg.apply_updates({"elevenlabs_tts_model": "eleven_flash_v2_5"})
        recovered = await synthesize_speech("Yatta!", cfg, backend="elevenlabs", preset="anime_bright", voice_id="voiceBlockedFree123")
        assert recovered is not None
        assert recovered.backend == "elevenlabs"
        assert "cgSgspJ2msm6clMCkdW9" in captured_calls[-1]["url"]
        calls_before = len(captured_calls)
        recovered2 = await synthesize_speech("Arigato!", cfg, backend="elevenlabs", preset="anime_bright", voice_id="voiceBlockedFree123")
        assert recovered2 is not None
        # Second call skips the blocked voice completely (only 1 HTTP request!)
        assert len(captured_calls) == calls_before + 1
        assert "cgSgspJ2msm6clMCkdW9" in captured_calls[-1]["url"]

        # Explicit browser backend override bypasses cloud synthesis cleanly
        browser_res = await synthesize_speech("Hi", cfg, backend="browser")
        assert browser_res is None

    # UI mode tool and local routing (including automatic ja-JP <-> en-GB switching)
    services = AssistantServices(JarvisStore(tmp_path), TimerManager())
    r_on = await handle_local_command("switch to tsundere anime mode", services)
    assert r_on.tool_name == "set_ui_mode"
    assert r_on.tool_output == {
        "action": "set_ui_mode",
        "mode": "anime",
        "voice_preset": "anime_tsundere",
        "voice_language": "ja-JP",
    }

    r_jp_on = await handle_local_command("アニメモードにして", services)
    assert r_jp_on.tool_name == "set_ui_mode"
    assert r_jp_on.tool_output == {
        "action": "set_ui_mode",
        "mode": "anime",
        "voice_preset": "anime_bright",
        "voice_language": "ja-JP",
    }

    r_off = await handle_local_command("turn off anime mode", services)
    assert r_off.tool_name == "set_ui_mode"
    assert r_off.tool_output == {
        "action": "set_ui_mode",
        "mode": "jarvis",
        "voice_preset": "jarvis",
        "voice_language": "en-GB",
    }

    r_jp_off = await handle_local_command("クラシックモードに戻して", services)
    assert r_jp_off.tool_name == "set_ui_mode"
    assert r_jp_off.tool_output == {
        "action": "set_ui_mode",
        "mode": "jarvis",
        "voice_preset": "jarvis",
        "voice_language": "en-GB",
    }

    toolkit = build_toolkit(services, workspace_dir=tmp_path, include_workspace_tools=False)
    compact_names = {s["function"]["name"] for s in await toolkit.get_tool_schemas()}
    assert "set_ui_mode" in compact_names


def test_agent_mode_switch_overrides_prior_japanese_language(tmp_path: Path) -> None:
    from jarvis.agent import JarvisAgent
    from jarvis.config import JarvisConfig

    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data")
    cfg.apply_updates({"ui_mode": "anime", "voice_preset": "anime_bright", "voice_language": "ja-JP"}, persist=False)
    agent = JarvisAgent(cfg)
    agent.store.add_memory("User likes espresso", category="preference")

    jp_prompt = agent._build_system_prompt()
    assert "CRITICAL RESPONSE LANGUAGE: Reply strictly in Japanese" in jp_prompt
    assert jp_prompt.index("User likes espresso") < jp_prompt.index("CRITICAL RESPONSE LANGUAGE:")

    cfg.apply_updates({"ui_mode": "jarvis", "voice_preset": "jarvis", "voice_language": "en-GB"}, persist=False)
    agent.rebuild_agent()
    en_prompt = agent._build_system_prompt()
    assert "CRITICAL RESPONSE LANGUAGE: Reply strictly in English (UK) (en-GB)" in en_prompt
    assert "Even if earlier messages in this conversation history were in Japanese" in en_prompt
    assert "MODE JUST SWITCHED: Earlier turns used Japanese (日本語) (ja-JP)" in en_prompt
    assert en_prompt.index("User likes espresso") < en_prompt.index("CRITICAL RESPONSE LANGUAGE:")
