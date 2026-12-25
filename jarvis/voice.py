"""Optional cloud TTS & STT voice synthesis backends (with zero-key browser fallback)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import io
from typing import Any
import wave

import httpx
from agentscope.credential import DashScopeCredential
from agentscope.tts import DashScopeTTSModel

from .config import JarvisConfig, VOICE_LANGUAGE_MAP, VOICE_PRESETS

_GEMINI_TTS_CLIENTS: dict[str, Any] = {}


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

    client = _GEMINI_TTS_CLIENTS.get(api_key)
    if client is None:
        if len(_GEMINI_TTS_CLIENTS) >= 4:
            _GEMINI_TTS_CLIENTS.clear()
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        _GEMINI_TTS_CLIENTS[api_key] = client
    return client


def resolve_tts_profile(
    config: JarvisConfig,
    *,
    language: str | None = None,
    preset: str | None = None,
) -> dict[str, str]:
    """Resolve voice name, style direction, and language metadata for TTS."""
    raw_preset = (preset or config.voice_preset or "jarvis").strip().lower()
    preset_info = VOICE_PRESETS.get(raw_preset) or VOICE_PRESETS["jarvis"]
    preset_id = str(preset_info["id"])

    raw_lang = (language or config.voice_language or "auto").strip()
    lang_info = VOICE_LANGUAGE_MAP.get(raw_lang) or VOICE_LANGUAGE_MAP["auto"]
    lang_code = lang_info["code"]

    gemini_voice = (
        (config.gemini_tts_voice or str(preset_info["gemini_voice"]))
        if preset_id == "jarvis"
        else str(preset_info["gemini_voice"])
    )
    openai_voice = (
        (config.openai_tts_voice or str(preset_info["openai_voice"]))
        if preset_id == "jarvis"
        else str(preset_info["openai_voice"])
    )
    style = str(preset_info["style"])
    if lang_code != "auto":
        style = f"{style}, speaking naturally in {lang_info['label']}"
    else:
        style = f"{style}, matching the exact language of the text"

    return {
        "preset_id": preset_id,
        "language_code": lang_code,
        "language_label": lang_info["label"],
        "whisper_language": lang_info["whisper"],
        "gemini_voice": gemini_voice,
        "openai_voice": openai_voice,
        "style": style,
    }


@dataclass
class SynthesizedAudio:
    """Audio payload returned from a cloud TTS provider."""

    audio_bytes: bytes
    media_type: str
    backend: str


async def synthesize_speech(
    text: str,
    config: JarvisConfig,
    *,
    language: str | None = None,
    preset: str | None = None,
) -> SynthesizedAudio | None:
    """Synthesize speech via configured cloud TTS, or return None to use browser speech."""
    clean_text = (text or "").strip()
    if not clean_text:
        return None
    # Keep cloud TTS calls crisp and fast
    spoken = clean_text[:900]
    backend = config.active_tts_backend()
    profile = resolve_tts_profile(config, language=language, preset=preset)

    if backend == "gemini" and config.gemini_api_key:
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

    if backend == "openai" and config.openai_api_key:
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

    if backend == "dashscope" and config.dashscope_api_key:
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
