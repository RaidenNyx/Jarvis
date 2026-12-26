"""Optional cloud TTS & STT voice synthesis backends (with zero-key browser fallback)."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
import io
from typing import Any
import wave

import httpx
from agentscope.credential import DashScopeCredential
from agentscope.tts import DashScopeTTSModel

from .config import CLOUD_VOICE_CATALOG, JarvisConfig, VOICE_LANGUAGE_MAP, VOICE_PRESETS

_REAL_ASYNC_CLIENT = httpx.AsyncClient
_ELEVENLABS_HTTP_CLIENTS: dict[int, httpx.AsyncClient] = {}
_GEMINI_TTS_CLIENTS: dict[str, Any] = {}
_ELEVENLABS_VOICES_CACHE: dict[str, list[dict[str, str]]] = {}
_ELEVENLABS_RESOLVED_VOICE_CACHE: dict[tuple[str, str], str] = {}
_GEMINI_VOICE_IDS: dict[str, str] = {
    item["id"].lower(): item["id"] for item in CLOUD_VOICE_CATALOG.get("gemini", [])
}
_OPENAI_VOICE_IDS: dict[str, str] = {
    item["id"].lower(): item["id"] for item in CLOUD_VOICE_CATALOG.get("openai", [])
}


def _secret_cache_key(secret: str) -> str:
    """Return a non-reversible digest so raw API keys are never stored as dict keys."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:24]


def _get_pooled_elevenlabs_client() -> httpx.AsyncClient | None:
    """Return a keep-alive AsyncClient per event loop when httpx is not mocked."""
    if httpx.AsyncClient is not _REAL_ASYNC_CLIENT:
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    key = id(loop)
    # Prune already-closed entries before adding a new one.
    for old_key in [k for k, c in _ELEVENLABS_HTTP_CLIENTS.items() if c.is_closed]:
        _ELEVENLABS_HTTP_CLIENTS.pop(old_key, None)
    client = _ELEVENLABS_HTTP_CLIENTS.get(key)
    if client is None or client.is_closed:
        while len(_ELEVENLABS_HTTP_CLIENTS) >= 6:
            old_key, old_client = next(iter(_ELEVENLABS_HTTP_CLIENTS.items()))
            _ELEVENLABS_HTTP_CLIENTS.pop(old_key, None)
            if old_key == key and not old_client.is_closed:
                loop.create_task(old_client.aclose())
        client = httpx.AsyncClient(
            timeout=12.0,
            limits=httpx.Limits(max_keepalive_connections=6, max_connections=12),
        )
        _ELEVENLABS_HTTP_CLIENTS[key] = client
    return client


async def close_pooled_clients() -> None:
    """Gracefully close pooled HTTP client bound to the current event loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    client = _ELEVENLABS_HTTP_CLIENTS.pop(id(loop), None)
    if client is not None and not client.is_closed:
        await client.aclose()


def _extract_elevenlabs_error(res: httpx.Response) -> str:
    """Return a clean diagnostic message from an ElevenLabs HTTP error response."""
    try:
        payload = res.json()
        detail = payload.get("detail")
        if isinstance(detail, dict):
            msg = str(detail.get("message") or detail.get("status") or "").strip()
            if msg:
                return msg
        elif isinstance(detail, str) and detail.strip():
            return detail.strip()
        if payload.get("message"):
            return str(payload["message"]).strip()
    except Exception:
        pass
    text = (res.text or "").strip()
    return text[:220] if text else f"HTTP {res.status_code}"


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit little-endian PCM bytes in a playable RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _get_gemini_tts_client(api_key: str) -> Any:
    from google import genai

    ckey = _secret_cache_key(api_key)
    client = _GEMINI_TTS_CLIENTS.get(ckey)
    if client is None:
        if len(_GEMINI_TTS_CLIENTS) >= 8:
            _GEMINI_TTS_CLIENTS.clear()
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        _GEMINI_TTS_CLIENTS[ckey] = client
    return client


def resolve_tts_profile(
    config: JarvisConfig,
    *,
    language: str | None = None,
    preset: str | None = None,
    voice_id: str | None = None,
) -> dict[str, Any]:
    """Resolve voice name, style direction, and language metadata for TTS."""
    raw_preset = (preset or config.voice_preset or "jarvis").strip().lower()
    preset_info = VOICE_PRESETS.get(raw_preset) or VOICE_PRESETS["jarvis"]
    preset_id = str(preset_info["id"])

    raw_lang = (language or config.voice_language or "auto").strip()
    lang_info = VOICE_LANGUAGE_MAP.get(raw_lang) or VOICE_LANGUAGE_MAP["auto"]
    lang_code = lang_info["code"]

    explicit_voice = (voice_id if voice_id is not None else config.cloud_tts_voice or "").strip()
    explicit_lower = explicit_voice.lower()

    if explicit_lower in _GEMINI_VOICE_IDS:
        gemini_voice = _GEMINI_VOICE_IDS[explicit_lower]
    elif (
        explicit_voice
        and explicit_voice.isalpha()
        and 3 <= len(explicit_voice) <= 16
        and explicit_lower not in _OPENAI_VOICE_IDS
    ):
        gemini_voice = explicit_voice
    else:
        gemini_voice = (
            (config.gemini_tts_voice or str(preset_info["gemini_voice"]))
            if preset_id == "jarvis"
            else str(preset_info["gemini_voice"])
        )

    if explicit_lower in _OPENAI_VOICE_IDS:
        openai_voice = _OPENAI_VOICE_IDS[explicit_lower]
    else:
        openai_voice = (
            (config.openai_tts_voice or str(preset_info["openai_voice"]))
            if preset_id == "jarvis"
            else str(preset_info["openai_voice"])
        )

    if (
        explicit_voice
        and explicit_lower not in _GEMINI_VOICE_IDS
        and explicit_lower not in _OPENAI_VOICE_IDS
        and len(explicit_voice) >= 10
        and all(ch.isalnum() or ch in ("-", "_") for ch in explicit_voice)
    ):
        elevenlabs_voice = explicit_voice
        has_explicit_elevenlabs = True
    else:
        elevenlabs_voice = str(
            preset_info.get("elevenlabs_voice")
            or config.elevenlabs_tts_voice
            or "g7LVvkPWALzPxOQbF6OE"
        )
        has_explicit_elevenlabs = False

    style = str(preset_info["style"])
    if lang_code != "auto":
        style = f"{style}, speaking naturally in {lang_info['label']}"
    else:
        style = f"{style}, matching the exact language of the text"

    return {
        "preset_id": preset_id,
        "preferred_gender": str(preset_info.get("preferred_gender") or "female"),
        "language_code": lang_code,
        "language_label": lang_info["label"],
        "whisper_language": lang_info["whisper"],
        "gemini_voice": gemini_voice,
        "openai_voice": openai_voice,
        "elevenlabs_voice": elevenlabs_voice,
        "elevenlabs_legacy_voice": str(preset_info.get("elevenlabs_legacy_voice") or ""),
        "elevenlabs_explicit": has_explicit_elevenlabs,
        "elevenlabs_settings": dict(preset_info.get("elevenlabs_settings") or {}),
        "style": style,
    }


@dataclass
class SynthesizedAudio:
    """Audio payload returned from a cloud TTS provider."""

    audio_bytes: bytes
    media_type: str
    backend: str


_EDGE_VOICE_BY_LANG_GENDER: dict[str, tuple[str, str]] = {
    # code: (male, female)
    "en-GB": ("en-GB-RyanNeural", "en-GB-HollieNeural"),
    "en-US": ("en-US-AndrewNeural", "en-US-AriaNeural"),
    "en-IN": ("en-IN-PrabhatNeural", "en-IN-NeerjaNeural"),
    "ja-JP": ("ja-JP-KeitaNeural", "ja-JP-NanamiNeural"),
    "hi-IN": ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural"),
    "es-ES": ("es-ES-AlvaroNeural", "es-ES-ElviraNeural"),
    "fr-FR": ("fr-FR-YvesNeural", "fr-FR-YvetteNeural"),
    "de-DE": ("de-DE-ChristophNeural", "de-DE-TanjaNeural"),
    "ko-KR": ("ko-KR-InJoonNeural", "ko-KR-SunHiNeural"),
    "zh-CN": ("zh-CN-YunxiNeural", "zh-CN-XiaoxiaoNeural"),
    "pt-BR": ("pt-BR-AntonioNeural", "pt-BR-FranciscaNeural"),
    "it-IT": ("it-IT-DiegoNeural", "it-IT-IsabellaNeural"),
    "ar-SA": ("ar-SA-HamedNeural", "ar-SA-ZariyahNeural"),
    "ru-RU": ("ru-RU-DmitryNeural", "ru-RU-SvetlanaNeural"),
    "ta-IN": ("ta-IN-ValluvarNeural", "ta-IN-PallaviNeural"),
    "bn-IN": ("bn-IN-BashkarNeural", "bn-IN-TanishaaNeural"),
    "id-ID": ("id-ID-ArdiNeural", "id-ID-GadisNeural"),
}

_EDGE_PRESET_PROSODY: dict[str, tuple[str, str]] = {
    # preset_id: (rate, pitch)
    "jarvis": ("-3%", "-4Hz"),
    "anime_bright": ("+6%", "+10Hz"),
    "anime_soft": ("-2%", "+6Hz"),
    "anime_tsundere": ("+5%", "+8Hz"),
    "anime_senpai": ("-2%", "+2Hz"),
    "anime_shonen": ("+5%", "+4Hz"),
    "anime_cool": ("-3%", "-6Hz"),
    "warm": ("+0%", "+0Hz"),
}


def _resolve_edge_voice(text: str, lang_code: str, preferred_gender: str, preset_id: str) -> tuple[str, str, str]:
    code = lang_code
    if code == "auto":
        # Check Hiragana/Katakana before Hanzi so Chinese replies aren't misrouted to ja-JP
        if any("\u3040" <= ch <= "\u30ff" for ch in text):
            code = "ja-JP"
        elif any("\u4e00" <= ch <= "\u9fff" for ch in text):
            code = "zh-CN"
        elif any("\u0900" <= ch <= "\u097f" for ch in text):
            code = "hi-IN"
        elif any("\u0b80" <= ch <= "\u0bff" for ch in text):
            code = "ta-IN"
        elif any("\u0980" <= ch <= "\u09ff" for ch in text):
            code = "bn-IN"
        elif any("\uac00" <= ch <= "\ud7af" for ch in text):
            code = "ko-KR"
        elif any("\u0600" <= ch <= "\u06ff" for ch in text):
            code = "ar-SA"
        elif any("\u0400" <= ch <= "\u04ff" for ch in text):
            code = "ru-RU"
        else:
            code = "en-GB"
    male_v, female_v = _EDGE_VOICE_BY_LANG_GENDER.get(code, _EDGE_VOICE_BY_LANG_GENDER["en-GB"])
    voice = male_v if preferred_gender == "male" else female_v
    rate, pitch = _EDGE_PRESET_PROSODY.get(preset_id, ("+0%", "+0Hz"))
    return voice, rate, pitch


def _resolve_requested_backend(config: JarvisConfig, backend: str | None) -> str:
    req = (backend or "").strip().lower()
    if not req or req == "auto":
        return config.active_tts_backend()
    if req == "browser":
        return "browser"
    if req == "edge":
        return "edge"
    if req in ("elevenlabs", "gemini", "openai", "dashscope"):
        return req if config.has_key(req) else "browser"
    return config.active_tts_backend()


async def fetch_elevenlabs_voices(config: JarvisConfig) -> list[dict[str, str]]:
    """Fetch available voices from the user's ElevenLabs account."""
    if not config.elevenlabs_api_key:
        return []
    api_key = config.elevenlabs_api_key.get_secret_value()
    async with httpx.AsyncClient(timeout=15.0) as client:
        res = await client.get(
            "https://api.elevenlabs.io/v1/voices",
            headers={
                "xi-api-key": api_key,
                "Accept": "application/json",
            },
        )
        if res.status_code >= 400:
            raise RuntimeError(f"ElevenLabs voices HTTP {res.status_code}: {_extract_elevenlabs_error(res)}")
        payload = res.json() or {}
    voices: list[dict[str, str]] = []
    for item in (payload.get("voices") or [])[:80]:
        vid = str(item.get("voice_id") or "").strip()
        if not vid:
            continue
        labels = item.get("labels") or {}
        voices.append(
            {
                "id": vid,
                "name": str(item.get("name") or vid),
                "category": str(item.get("category") or ""),
                "accent": str(labels.get("accent") or ""),
                "gender": str(labels.get("gender") or ""),
                "description": str(labels.get("description") or item.get("description") or "")[:120],
                "preview_url": str(item.get("preview_url") or ""),
            }
        )
    if len(_ELEVENLABS_VOICES_CACHE) >= 16:
        _ELEVENLABS_VOICES_CACHE.clear()
    _ELEVENLABS_VOICES_CACHE[_secret_cache_key(api_key)] = voices
    return voices


def _rank_elevenlabs_candidates(
    voices: list[dict[str, str]],
    *,
    preferred_gender: str,
    exclude_ids: set[str],
    legacy_id: str = "",
) -> list[str]:
    """Rank accessible ElevenLabs account voices matching preset gender and avoiding paid library blocks."""
    scored: list[tuple[int, str]] = []
    for item in voices:
        vid = item.get("id", "")
        if not vid or vid in exclude_ids:
            continue
        score = 0
        cat = (item.get("category") or "").lower()
        gender = (item.get("gender") or "").lower()
        if vid == legacy_id:
            score += 120
        if cat in ("premade", "default", "generated", "cloned"):
            score += 45
        elif cat in ("professional", "high_quality"):
            score -= 60
        if gender == preferred_gender:
            score += 35
        elif not gender:
            score += 10
        elif preferred_gender and gender and gender != preferred_gender:
            score -= 20
        scored.append((score, vid))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [vid for _, vid in scored]


async def synthesize_speech(
    text: str,
    config: JarvisConfig,
    *,
    language: str | None = None,
    preset: str | None = None,
    backend: str | None = None,
    voice_id: str | None = None,
) -> SynthesizedAudio | None:
    """Synthesize speech via configured cloud TTS, or return None to use browser speech."""
    clean_text = (text or "").strip()
    if not clean_text:
        return None
    # Keep cloud TTS calls crisp and fast
    spoken = clean_text[:900]
    active_backend = _resolve_requested_backend(config, backend)
    if active_backend == "browser":
        return None
    profile = resolve_tts_profile(config, language=language, preset=preset, voice_id=voice_id)

    if active_backend == "edge":
        import edge_tts

        voice_name, rate, pitch = _resolve_edge_voice(
            spoken,
            str(profile["language_code"]),
            str(profile["preferred_gender"]),
            str(profile["preset_id"]),
        )
        comm = edge_tts.Communicate(spoken, voice=voice_name, rate=rate, pitch=pitch)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                buf.extend(chunk["data"])
        if not buf:
            raise RuntimeError("Edge TTS returned empty audio stream.")
        return SynthesizedAudio(
            audio_bytes=bytes(buf),
            media_type="audio/mpeg",
            backend="edge",
        )

    if active_backend == "elevenlabs" and config.elevenlabs_api_key:
        api_key = config.elevenlabs_api_key.get_secret_value()
        model_id = (config.elevenlabs_tts_model or "eleven_flash_v2_5").strip()
        preset_settings = dict(profile.get("elevenlabs_settings") or {})

        def _build_eleven_body(use_language_code: bool = True, minimal_settings: bool = False) -> dict[str, Any]:
            body: dict[str, Any] = {
                "text": spoken,
                "model_id": model_id,
            }
            if model_id == "eleven_v3":
                raw_stab = float(preset_settings.get("stability", 0.5))
                discrete_stab = 0.0 if raw_stab < 0.35 else (0.5 if raw_stab < 0.8 else 1.0)
                body["voice_settings"] = {"stability": discrete_stab}
            elif minimal_settings:
                body["voice_settings"] = {
                    "stability": float(preset_settings.get("stability", 0.42)),
                    "similarity_boost": float(preset_settings.get("similarity_boost", 0.78)),
                }
            else:
                body["voice_settings"] = {
                    "stability": float(preset_settings.get("stability", 0.42)),
                    "similarity_boost": float(preset_settings.get("similarity_boost", 0.78)),
                    "style": float(preset_settings.get("style", 0.40)),
                    "use_speaker_boost": True,
                    "speed": float(preset_settings.get("speed", 1.0)),
                }
            if (
                use_language_code
                and profile["whisper_language"]
                and model_id in ("eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_v3")
            ):
                body["language_code"] = profile["whisper_language"]
            return body

        key_hash = _secret_cache_key(api_key)
        requested_vid = str(profile["elevenlabs_voice"])
        primary_vid = _ELEVENLABS_RESOLVED_VOICE_CACHE.get((key_hash, requested_vid), requested_vid)
        legacy_vid = str(profile.get("elevenlabs_legacy_voice") or "")
        cached_voices = _ELEVENLABS_VOICES_CACHE.get(key_hash)
        if primary_vid == requested_vid and cached_voices and not profile.get("elevenlabs_explicit"):
            cached_ids = {v["id"] for v in cached_voices}
            if primary_vid not in cached_ids:
                ranked = _rank_elevenlabs_candidates(
                    cached_voices,
                    preferred_gender=str(profile.get("preferred_gender") or "female"),
                    exclude_ids=set(),
                    legacy_id=legacy_vid,
                )
                if ranked:
                    primary_vid = ranked[0]

        async def _run_with_client(client: httpx.AsyncClient) -> SynthesizedAudio:
            async def _post_tts(vid: str, body: dict[str, Any]) -> httpx.Response:
                return await client.post(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=mp3_44100_64",
                    headers={
                        "xi-api-key": api_key,
                        "Content-Type": "application/json",
                        "Accept": "audio/mpeg",
                    },
                    json=body,
                )

            payload = _build_eleven_body(use_language_code=True, minimal_settings=False)
            res = await _post_tts(primary_vid, payload)
            status = getattr(res, "status_code", 200)
            last_err = _extract_elevenlabs_error(res) if status >= 400 else ""

            if status == 400 and "language_code" in last_err.lower() and "language_code" in payload:
                payload = _build_eleven_body(use_language_code=False, minimal_settings=False)
                res = await _post_tts(primary_vid, payload)
                status = getattr(res, "status_code", 200)
                last_err = _extract_elevenlabs_error(res) if status >= 400 else ""

            if status in (400, 422) and ("voice_settings" in last_err.lower() or "speed" in last_err.lower()):
                payload = _build_eleven_body(use_language_code="language_code" in payload, minimal_settings=True)
                res = await _post_tts(primary_vid, payload)
                status = getattr(res, "status_code", 200)
                last_err = _extract_elevenlabs_error(res) if status >= 400 else ""

            if status in (400, 402, 404, 422):
                account_voices = cached_voices
                if account_voices is None:
                    try:
                        account_voices = await fetch_elevenlabs_voices(config)
                    except Exception:
                        account_voices = []
                tried = {primary_vid}
                candidates: list[str] = []
                if legacy_vid and legacy_vid not in tried:
                    candidates.append(legacy_vid)
                for cid in _rank_elevenlabs_candidates(
                    account_voices or [],
                    preferred_gender=str(profile.get("preferred_gender") or "female"),
                    exclude_ids=tried | ({legacy_vid} if legacy_vid else set()),
                    legacy_id=legacy_vid,
                ):
                    candidates.append(cid)
                for fallback_vid in candidates[:3]:
                    res_fb = await _post_tts(fallback_vid, payload)
                    fb_status = getattr(res_fb, "status_code", 200)
                    if fb_status < 400:
                        res = res_fb
                        status = fb_status
                        if len(_ELEVENLABS_RESOLVED_VOICE_CACHE) >= 32:
                            _ELEVENLABS_RESOLVED_VOICE_CACHE.clear()
                        _ELEVENLABS_RESOLVED_VOICE_CACHE[(key_hash, requested_vid)] = fallback_vid
                        break
                    last_err = _extract_elevenlabs_error(res_fb)

            if status >= 400:
                raise RuntimeError(f"ElevenLabs HTTP {status}: {last_err}")
            res.raise_for_status()
            return SynthesizedAudio(
                audio_bytes=res.content,
                media_type="audio/mpeg",
                backend="elevenlabs",
            )

        pooled = _get_pooled_elevenlabs_client()
        if pooled is not None:
            return await _run_with_client(pooled)
        async with httpx.AsyncClient(timeout=12.0) as client:
            return await _run_with_client(client)

    if active_backend == "gemini" and config.gemini_api_key:
        from google.genai import types

        client = _get_gemini_tts_client(config.gemini_api_key.get_secret_value())
        resp = await client.aio.models.generate_content(
            model=config.gemini_tts_model,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part(
                        text=spoken,
                        speech_metadata=types.SpeechMetadata(style=profile["style"]),
                    ),
                ],
            ),
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(voice=profile["gemini_voice"]),
                ),
            ),
        )
        for cand in resp.candidates or []:
            for part in (cand.content.parts if cand.content and cand.content.parts else []):
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    raw_data = inline.data
                    audio_bytes = base64.b64decode(raw_data) if isinstance(raw_data, str) else bytes(raw_data)
                    mime = str(getattr(inline, "mime_type", "") or "audio/wav").lower()
                    if "pcm" in mime or "l16" in mime:
                        audio_bytes = _pcm16_to_wav(audio_bytes)
                        mime = "audio/wav"
                    elif mime.startswith("audio/x-wav"):
                        mime = "audio/wav"
                    return SynthesizedAudio(
                        audio_bytes=audio_bytes,
                        media_type=mime.split(";")[0] or "audio/wav",
                        backend="gemini",
                    )
        return None

    if active_backend == "openai" and config.openai_api_key:
        base_url = (config.openai_base_url or "https://api.openai.com/v1").rstrip("/")
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(
                f"{base_url}/audio/speech",
                headers={
                    "Authorization": f"Bearer {config.openai_api_key.get_secret_value()}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": config.openai_tts_model,
                    "voice": profile["openai_voice"],
                    "input": spoken,
                    "response_format": "mp3",
                },
            )
            res.raise_for_status()
            return SynthesizedAudio(
                audio_bytes=res.content,
                media_type="audio/mpeg",
                backend="openai",
            )

    if active_backend == "dashscope" and config.dashscope_api_key:
        cred_kwargs = {}
        if config.dashscope_base_url:
            cred_kwargs["base_url"] = config.dashscope_base_url
        cred = DashScopeCredential(
            id="jarvis-dashscope-tts",
            name="Jarvis DashScope TTS",
            api_key=config.dashscope_api_key,
            **cred_kwargs,
        )
        tts = DashScopeTTSModel(
            credential=cred,
            model=config.dashscope_tts_model,
            stream=False,
        )
        resp = await tts.synthesize(spoken, voice=config.dashscope_tts_voice)
        if resp.content and getattr(resp.content, "source", None):
            source = resp.content.source
            data_b64 = getattr(source, "data", None)
            media_type = getattr(source, "media_type", "audio/wav")
            if data_b64:
                return SynthesizedAudio(
                    audio_bytes=base64.b64decode(data_b64),
                    media_type=media_type,
                    backend="dashscope",
                )
        return None

    return None


async def transcribe_audio(
    audio_bytes: bytes,
    filename: str,
    content_type: str,
    config: JarvisConfig,
    *,
    language: str | None = None,
) -> dict[str, str] | None:
    """Transcribe uploaded audio using OpenAI Whisper when configured."""
    if config.active_stt_backend() != "openai" or not config.openai_api_key:
        return None
    if not audio_bytes:
        raise ValueError("Uploaded audio is empty.")

    lang_key = (language or config.voice_language or "auto").strip()
    whisper_lang = (VOICE_LANGUAGE_MAP.get(lang_key) or {}).get("whisper", "")
    data: dict[str, str] = {"model": "whisper-1"}
    if whisper_lang:
        data["language"] = whisper_lang

    base_url = (config.openai_base_url or "https://api.openai.com/v1").rstrip("/")
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            f"{base_url}/audio/transcriptions",
            headers={"Authorization": f"Bearer {config.openai_api_key.get_secret_value()}"},
            data=data,
            files={"file": (filename or "speech.webm", audio_bytes, content_type or "audio/webm")},
        )
        res.raise_for_status()
        payload = res.json()
        return {"text": str(payload.get("text", "")).strip(), "backend": "openai"}
