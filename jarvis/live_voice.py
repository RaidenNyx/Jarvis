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

DEFAULT_LIVE_MODEL = "gemini-live-1"
FALLBACK_LIVE_MODELS: tuple[str, ...] = (
    "gemini-live-1",
    "gemini-4-live",
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-preview-12-2025",
)
LIVE_API_VERSION = "v1beta"


def resolve_live_model() -> str:
    return (os.getenv("JARVIS_LIVE_MODEL") or DEFAULT_LIVE_MODEL).strip() or DEFAULT_LIVE_MODEL


def resolve_live_models() -> list[str]:
    """Return ordered, deduplicated Live API model candidates."""
    primary = resolve_live_model()
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in (primary, *FALLBACK_LIVE_MODELS):
        clean = (candidate or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            ordered.append(clean)
    return ordered


def _is_model_unavailable_error(exc: Exception) -> bool:
    """Return True when the Live endpoint rejected the model name/version itself."""
    msg = str(exc).lower()
    markers = (
        "http 404",
        "404",
        "not found",
        "not supported for bidi",
        "not supported",
        "does not exist",
        "unknown model",
        "invalid model",
        "is not available",
        "deprecated",
    )
    return any(m in msg for m in markers)


def _format_live_error(exc: Exception) -> str:
    raw = str(exc).strip()
    low = raw.lower()
    if any(k in low for k in ("401", "403", "api key not valid", "invalid api key", "permission denied", "unauthenticated")):
        return "Gemini Live rejected the API key. Double-check your Gemini API key in Settings."
    if any(k in low for k in ("429", "quota", "resource exhausted", "rate limit")):
        return "Gemini Live quota or rate limit reached. Try again in a moment."
    if "404" in low or "not found" in low:
        return "No Gemini Live voice model is currently reachable on this API key. Check key access or set JARVIS_LIVE_MODEL."
    return f"Gemini Live session ended: {raw[:200]}"


def _build_live_system_instruction(config: JarvisConfig, profile: dict[str, Any]) -> str:
    user_name = (config.user_name or "Sir").strip()
    city = (config.user_city or "Bengaluru").strip()
    if config.ui_mode == "anime":
        return (
            f"You are Sakura / J.A.R.V.I.S. in Anime Mode, an expressive, warm, bright AI companion talking live with {user_name}. "
            "Respond naturally in Japanese unless the user speaks in another language. Keep spoken replies concise, conversational, and lively."
        )
    lang = str(profile.get("language_label") or "auto")
    lang_rule = (
        f"Respond in {lang} unless the user explicitly speaks another language."
        if profile.get("language_code") != "auto"
        else "Match the exact language the user speaks."
    )
    return (
        f"You are J.A.R.V.I.S., a crisp, calm, witty AI assistant having a live voice conversation with {user_name} (default city: {city}). "
        f"{lang_rule} Keep replies concise and natural for spoken audio. Avoid markdown symbols or LaTeX."
    )


def _build_live_config(
    types_mod: Any,
    model_name: str,
    config: JarvisConfig,
    profile: dict[str, Any],
    voice_name: str,
    sys_prompt: str,
) -> Any:
    speech_cfg_kwargs: dict[str, Any] = {
        "voice_config": types_mod.VoiceConfig(
            prebuilt_voice_config=types_mod.PrebuiltVoiceConfig(voice_name=voice_name),
        ),
    }
    lang_code = str(profile.get("language_code") or "auto").strip()
    # Legacy Gemini 2.5 native audio models reject language_code in speech_config.
    if lang_code and lang_code != "auto" and not model_name.lower().startswith("gemini-2.5"):
        speech_cfg_kwargs["language_code"] = lang_code

    return types_mod.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=types_mod.SpeechConfig(**speech_cfg_kwargs),
        system_instruction=sys_prompt,
        input_audio_transcription=types_mod.AudioTranscriptionConfig(),
        output_audio_transcription=types_mod.AudioTranscriptionConfig(),
    )


def _create_live_client(genai_mod: Any, types_mod: Any, api_key: str) -> Any:
    # google-genai defaults to v1, while BidiGenerateContent Live models are served on v1beta.
    return genai_mod.Client(
        api_key=api_key,
        http_options=types_mod.HttpOptions(api_version=LIVE_API_VERSION),
    )


async def _bridge_live_session(websocket: WebSocket, live_sess: Any, types_mod: Any, model_name: str, voice_name: str, ui_mode: str) -> None:
    await websocket.send_text(
        json.dumps(
            {
                "type": "ready",
                "model": model_name,
                "voice": voice_name,
                "ui_mode": ui_mode,
            },
        ),
    )

    _MAX_PCM_B64_LEN = 350_000  # ~256 KB raw PCM16 per WebSocket message

    async def _client_to_gemini() -> None:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "")
            if mtype == "audio":
                b64 = str(msg.get("data") or "")
                if not b64 or len(b64) > _MAX_PCM_B64_LEN:
                    continue
                try:
                    pcm_bytes = base64.b64decode(b64, validate=False)
                except Exception:
                    continue
                if not pcm_bytes or len(pcm_bytes) > 262_144:
                    continue
                try:
                    rate = int(msg.get("sample_rate") or 16000)
                except (TypeError, ValueError):
                    rate = 16000
                rate = 16000 if rate < 8000 or rate > 48000 else rate
                await live_sess.send_realtime_input(
                    audio=types_mod.Blob(data=pcm_bytes, mime_type=f"audio/pcm;rate={rate}"),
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
            if getattr(server_msg, "go_away", None) is not None:
                await websocket.send_text(
                    json.dumps({"type": "status", "message": "Live session refreshing soon…"}),
                )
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
            interaction_status = getattr(sc, "interaction_status", None)
            turn_complete = bool(getattr(sc, "turn_complete", False))
            if turn_complete or interaction_status:
                payload: dict[str, Any] = {"type": "turn_complete" if turn_complete else "interaction_status"}
                if interaction_status:
                    payload["interaction_status"] = str(interaction_status)
                await websocket.send_text(json.dumps(payload))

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
    sys_prompt = _build_live_system_instruction(config, profile)
    client = _create_live_client(genai, types, gem_key)
    candidates = resolve_live_models()
    last_exc: Exception | None = None

    try:
        for idx, model_name in enumerate(candidates):
            live_cfg = _build_live_config(types, model_name, config, profile, voice_name, sys_prompt)
            connected = False
            try:
                async with client.aio.live.connect(model=model_name, config=live_cfg) as live_sess:
                    connected = True
                    await _bridge_live_session(websocket, live_sess, types, model_name, voice_name, config.ui_mode)
                    return
            except WebSocketDisconnect:
                return
            except Exception as exc:
                last_exc = exc
                if not connected and idx < len(candidates) - 1 and _is_model_unavailable_error(exc):
                    _log.info("Gemini Live model '%s' unavailable (%s); trying fallback '%s'.", model_name, exc, candidates[idx + 1])
                    continue
                raise
        if last_exc is not None:
            raise last_exc
    except WebSocketDisconnect:
        return
    except Exception as exc:
        _log.warning("Gemini Live voice error: %s", exc)
        friendly = _format_live_error(exc)
        with contextlib.suppress(Exception):
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "error",
                        "message": friendly,
                    },
                ),
            )
        with contextlib.suppress(Exception):
            await websocket.close(code=1011, reason="Live session error")
