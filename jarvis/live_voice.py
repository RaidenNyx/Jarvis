"""Bidirectional Gemini Live API WebSocket proxy for low-latency voice with barge-in."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect

from .config import JarvisConfig
from .voice import resolve_tts_profile

_log = logging.getLogger("jarvis.live_voice")

DEFAULT_LIVE_MODEL = "gemini-2.5-flash-native-audio-preview-12-2025"


def resolve_live_model() -> str:
    return (os.getenv("JARVIS_LIVE_MODEL") or DEFAULT_LIVE_MODEL).strip() or DEFAULT_LIVE_MODEL


def _build_live_system_instruction(config: JarvisConfig, profile: dict[str, Any]) -> str:
    user_name = (config.user_name or "Sir").strip()
    city = (config.user_city or "Bengaluru").strip()
    if config.ui_mode == "anime":
        persona = (
            f"You are Sakura / J.A.R.V.I.S. in Anime Mode, an expressive, warm, bright AI companion talking live with {user_name}. "
            "Respond naturally in Japanese unless the user speaks in another language. Keep spoken replies concise, conversational, and lively."
        )
    else:
        lang = str(profile.get("language_label") or "auto")
        lang_rule = (
            f"Respond in {lang} unless the user explicitly speaks another language."
            if profile.get("language_code") != "auto"
            else "Match the exact language the user speaks."
        )
        persona = (
            f"You are J.A.R.V.I.S., a crisp, calm, witty AI assistant having a live voice conversation with {user_name} (default city: {city}). "
            f"{lang_rule} Keep replies concise and natural for spoken audio. Avoid markdown symbols or LaTeX."
        )
    return persona


async def run_live_voice_session(websocket: WebSocket, config: JarvisConfig) -> None:
    """Bridge browser PCM16 audio <-> Gemini Live API session without exposing the API key."""
    gem_key = config.gemini_api_key.get_secret_value() if config.gemini_api_key else ""
    if not gem_key:
        await websocket.send_text(
            json.dumps(
                {
                    "type": "error",
                    "message": "Gemini Live voice requires a Gemini API key in Settings.",
                },
            ),
        )
        await websocket.close(code=1008, reason="Missing Gemini API key")
        return

    from google import genai
    from google.genai import types

    profile = resolve_tts_profile(config)
    voice_name = str(profile.get("gemini_voice") or ("Aoede" if config.ui_mode == "anime" else "Charon"))
    model_name = resolve_live_model()
    sys_prompt = _build_live_system_instruction(config, profile)

    speech_cfg_kwargs: dict[str, Any] = {
        "voice_config": types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name),
        ),
    }
    lang_code = str(profile.get("language_code") or "auto")
    if lang_code and lang_code != "auto":
        speech_cfg_kwargs["language_code"] = lang_code

    live_cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(**speech_cfg_kwargs),
        system_instruction=sys_prompt,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )

    client = genai.Client(api_key=gem_key)

    try:
        async with client.aio.live.connect(model=model_name, config=live_cfg) as live_sess:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "ready",
                        "model": model_name,
                        "voice": voice_name,
                        "ui_mode": config.ui_mode,
                    },
                ),
            )

            async def _client_to_gemini() -> None:
                while True:
                    raw = await websocket.receive_text()
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    mtype = str(msg.get("type") or "")
                    if mtype == "audio":
                        b64 = str(msg.get("data") or "")
                        if not b64:
                            continue
                        try:
                            pcm_bytes = base64.b64decode(b64)
                        except Exception:
                            continue
                        rate = int(msg.get("sample_rate") or 16000)
                        rate = 16000 if rate < 8000 or rate > 48000 else rate
                        await live_sess.send_realtime_input(
                            audio=types.Blob(data=pcm_bytes, mime_type=f"audio/pcm;rate={rate}"),
                        )
                    elif mtype == "audio_end":
                        await live_sess.send_realtime_input(audio_stream_end=True)
                    elif mtype == "text":
                        text = str(msg.get("text") or "").strip()
                        if text:
                            await live_sess.send_realtime_input(text=text)
                    elif mtype == "stop":
                        break

            async def _gemini_to_client() -> None:
                async for server_msg in live_sess.receive():
                    sc = getattr(server_msg, "server_content", None)
                    if sc is None:
                        continue
                    if getattr(sc, "interrupted", False):
                        await websocket.send_text(json.dumps({"type": "interrupted"}))
                    in_tr = getattr(sc, "input_transcription", None)
                    if in_tr and getattr(in_tr, "text", None):
                        await websocket.send_text(
                            json.dumps({"type": "input_transcript", "text": str(in_tr.text)}),
                        )
                    out_tr = getattr(sc, "output_transcription", None)
                    if out_tr and getattr(out_tr, "text", None):
                        await websocket.send_text(
                            json.dumps({"type": "output_transcript", "text": str(out_tr.text)}),
                        )
                    model_turn = getattr(sc, "model_turn", None)
                    parts = getattr(model_turn, "parts", None) if model_turn is not None else None
                    if parts:
                        for part in parts:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                raw_data = inline.data
                                if isinstance(raw_data, bytes):
                                    b64_out = base64.b64encode(raw_data).decode("ascii")
                                else:
                                    b64_out = str(raw_data)
                                await websocket.send_text(
                                    json.dumps(
                                        {
                                            "type": "audio",
                                            "data": b64_out,
                                            "mime_type": str(getattr(inline, "mime_type", "") or "audio/pcm;rate=24000"),
                                            "sample_rate": 24000,
                                        },
                                    ),
                                )
                    if getattr(sc, "turn_complete", False):
                        await websocket.send_text(json.dumps({"type": "turn_complete"}))

            c2g = asyncio.create_task(_client_to_gemini())
            g2c = asyncio.create_task(_gemini_to_client())
            done, pending = await asyncio.wait({c2g, g2c}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            for task in done:
                exc = task.exception()
                if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                    raise exc
    except WebSocketDisconnect:
        return
    except Exception as exc:
        _log.warning("Gemini Live voice error: %s", exc)
        with contextlib.suppress(Exception):
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "error",
                        "message": f"Gemini Live session ended: {str(exc)[:220]}",
                    },
                ),
            )
        with contextlib.suppress(Exception):
            await websocket.close(code=1011, reason="Live session error")
