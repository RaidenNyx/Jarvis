"""Optional cloud TTS & STT voice synthesis backends (with zero-key browser fallback)."""

from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx
from agentscope.credential import DashScopeCredential
from agentscope.tts import DashScopeTTSModel

from .config import JarvisConfig


@dataclass
class SynthesizedAudio:
    """Audio payload returned from a cloud TTS provider."""

    audio_bytes: bytes
    media_type: str
    backend: str


async def synthesize_speech(text: str, config: JarvisConfig) -> SynthesizedAudio | None:
    """Synthesize speech via configured cloud TTS, or return None to use browser speech."""
    clean_text = (text or "").strip()
    if not clean_text:
        return None
    # Keep cloud TTS calls crisp and bounded
    spoken = clean_text[:1500]
    backend = config.active_tts_backend()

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
                    "voice": config.openai_tts_voice,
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
) -> dict[str, str] | None:
    """Transcribe uploaded audio using OpenAI Whisper when configured."""
    if config.active_stt_backend() != "openai" or not config.openai_api_key:
        return None
    if not audio_bytes:
        raise ValueError("Uploaded audio is empty.")

    base_url = (config.openai_base_url or "https://api.openai.com/v1").rstrip("/")
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            f"{base_url}/audio/transcriptions",
            headers={"Authorization": f"Bearer {config.openai_api_key.get_secret_value()}"},
            data={"model": "whisper-1"},
            files={"file": (filename or "speech.webm", audio_bytes, content_type or "audio/webm")},
        )
        res.raise_for_status()
        payload = res.json()
        return {"text": str(payload.get("text", "")).strip(), "backend": "openai"}
