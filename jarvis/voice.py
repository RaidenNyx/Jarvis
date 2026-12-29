"""Optional cloud TTS & STT voice synthesis backends (with zero-key browser fallback)."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
import io
import re
from typing import Any
import wave

import httpx
from agentscope.credential import DashScopeCredential
from agentscope.tts import DashScopeTTSModel

from .config import CLOUD_VOICE_CATALOG, JarvisConfig, VOICE_LANGUAGE_MAP, VOICE_PRESETS

_VOICE_LANGUAGE_CI_MAP: dict[str, str] = {k.lower(): k for k in VOICE_LANGUAGE_MAP}

_GEMINI_TTS_CLIENTS: dict[str, Any] = {}
_GEMINI_VOICE_IDS: dict[str, str] = {
    item["id"].lower(): item["id"] for item in CLOUD_VOICE_CATALOG.get("gemini", [])
}
_OPENAI_VOICE_IDS: dict[str, str] = {
    item["id"].lower(): item["id"] for item in CLOUD_VOICE_CATALOG.get("openai", [])
}
_DASHSCOPE_VOICE_IDS: set[str] = {
    item["id"].lower() for item in CLOUD_VOICE_CATALOG.get("dashscope", [])
}
_NON_GEMINI_VOICE_IDS: set[str] = set(_OPENAI_VOICE_IDS) | _DASHSCOPE_VOICE_IDS | {
    "cherry", "serena", "ethan", "chelsie",
}


def _assert_safe_openai_base_url(base_url: str) -> str:
    import os

    clean = (base_url or "https://api.openai.com/v1").strip().rstrip("/")
    is_cloud = bool(os.getenv("K_SERVICE")) or os.getenv("JARVIS_MULTI_USER", "").strip().lower() in ("1", "true", "yes")
    if is_cloud:
        from .tools import validate_public_url

        validate_public_url(clean)
    return clean


def _secret_cache_key(secret: str) -> str:
    """Return a non-reversible digest so raw API keys are never stored as dict keys."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:24]


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit little-endian PCM bytes in a playable RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _parse_pcm_params(mime_type: str) -> tuple[int, int]:
    """Parse sample rate and channel count from a PCM/L16 MIME type string."""
    sample_rate = 24000
    channels = 1
    m_rate = re.search(r"\brate\s*=\s*(\d+)", mime_type, re.I)
    if m_rate:
        parsed_rate = int(m_rate.group(1))
        if 8000 <= parsed_rate <= 192000:
            sample_rate = parsed_rate
    m_ch = re.search(r"\bchannels\s*=\s*(\d+)", mime_type, re.I)
    if m_ch:
        parsed_ch = int(m_ch.group(1))
        if 1 <= parsed_ch <= 8:
            channels = parsed_ch
    return sample_rate, channels


def _call_dashscope_tts_sync(
    api_key: str,
    model: str,
    voice: str,
    text: str,
    base_url: str | None = None,
) -> Any:
    """Run DashScope's synchronous MultiModalConversation TTS call off the event loop."""
    import dashscope

    cred_kwargs: dict[str, Any] = {}
    if base_url:
        cred_kwargs["base_url"] = base_url
    cred = DashScopeCredential(
        id="jarvis-dashscope-tts",
        name="Jarvis DashScope TTS",
        api_key=api_key,
        **cred_kwargs,
    )
    tts = DashScopeTTSModel(
        credential=cred,
        model=model,
        parameters=DashScopeTTSModel.Parameters(voice=voice),
        stream=False,
    )
    response = dashscope.MultiModalConversation.call(
        model=tts.model,
        api_key=tts.credential.api_key.get_secret_value(),
        text=text,
        voice=tts.parameters.voice,
        stream=True,
    )
    return tts._aggregate_sync(response)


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
    norm_lang = _VOICE_LANGUAGE_CI_MAP.get(raw_lang.lower(), "auto")
    lang_info = VOICE_LANGUAGE_MAP.get(norm_lang) or VOICE_LANGUAGE_MAP["auto"]
    lang_code = lang_info["code"]

    explicit_voice = (voice_id if voice_id is not None else config.cloud_tts_voice or "").strip()
    explicit_lower = explicit_voice.lower()

    if explicit_lower in _GEMINI_VOICE_IDS:
        gemini_voice = _GEMINI_VOICE_IDS[explicit_lower]
    elif (
        explicit_voice
        and explicit_voice.isalpha()
        and 3 <= len(explicit_voice) <= 16
        and explicit_lower not in _NON_GEMINI_VOICE_IDS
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
    ):
        dashscope_voice = explicit_voice
    else:
        preset_ds = str(preset_info.get("dashscope_voice") or "").strip()
        dashscope_voice = preset_ds or (config.dashscope_tts_voice or "Cherry").strip() or "Cherry"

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
        "dashscope_voice": dashscope_voice,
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

_EN_STOPWORDS = frozenset({
    "the", "is", "are", "and", "you", "your", "have", "that", "this",
    "with", "for", "from", "good", "hello", "sir", "here", "what",
    "when", "will", "not", "can", "was", "were", "please", "thank",
    "thanks", "how", "today", "there", "yes", "sure", "okay", "day",
})

_LATIN_STOPWORDS: dict[str, frozenset[str]] = {
    "es-ES": frozenset({
        "el", "la", "los", "las", "una", "que", "de", "en", "es", "por",
        "para", "con", "hola", "gracias", "buenos", "buenas", "cómo",
        "estás", "está", "qué", "sí", "muy", "también", "pero", "ahora",
        "claro", "señor", "hoy", "tarde", "días", "noches", "hasta",
    }),
    "fr-FR": frozenset({
        "le", "la", "les", "des", "une", "est", "et", "que", "qui",
        "pour", "dans", "pas", "vous", "bonjour", "merci", "oui", "avec",
        "sur", "plus", "très", "mais", "je", "tu", "nous", "suis",
        "bien", "comment", "ça", "allez", "soir", "salut", "toujours",
    }),
    "de-DE": frozenset({
        "der", "die", "das", "und", "ist", "ein", "eine", "ich", "nicht",
        "sie", "wir", "zu", "auf", "mit", "für", "wie", "hallo", "danke",
        "guten", "bitte", "aber", "auch", "noch", "sind", "kann", "werden",
        "sehr", "schön", "morgen", "tag", "abend", "ja", "dir", "geht",
    }),
    "pt-BR": frozenset({
        "os", "as", "não", "uma", "que", "você", "para", "com", "por",
        "olá", "obrigado", "obrigada", "bom", "dia", "tudo", "bem",
        "está", "estou", "como", "muito", "mais", "mas", "sim", "também",
        "isso", "meu", "seu", "boa", "noite", "tarde", "oi", "fazer",
    }),
    "it-IT": frozenset({
        "il", "lo", "gli", "le", "una", "che", "di", "non", "per", "con",
        "ciao", "grazie", "buongiorno", "buonasera", "come", "stai", "sono",
        "molto", "anche", "bene", "tutto", "questo", "questa", "prego",
        "buona", "sì", "oggi", "molti", "va", "posso", "aiutarti",
    }),
    "id-ID": frozenset({
        "yang", "dan", "tidak", "ada", "untuk", "dengan", "saya", "kamu",
        "anda", "ini", "itu", "halo", "terima", "kasih", "selamat", "pagi",
        "siang", "malam", "baik", "bisa", "akan", "sudah", "dari", "ke",
        "juga", "apa", "kabar", "bagaimana", "tolong", "maaf", "sore",
    }),
}


def _detect_latin_language(text: str) -> str:
    low = text.lower()
    words = re.findall(r"[^\W\d_]+", low, flags=re.UNICODE)
    if not words:
        return "en-GB"

    scores: dict[str, float] = {code: 0.0 for code in _LATIN_STOPWORDS}

    # Distinctive diacritics and punctuation
    if any(ch in low for ch in ("ñ", "¿", "¡")):
        scores["es-ES"] += 3.0
    if "ß" in low:
        scores["de-DE"] += 4.0
    if any(ch in low for ch in ("ä", "ö", "ü")):
        scores["de-DE"] += 2.0
    if any(ch in low for ch in ("ã", "õ")):
        scores["pt-BR"] += 3.0
    if any(ch in low for ch in ("œ", "è", "ê", "ë", "î", "ï", "û")):
        scores["fr-FR"] += 1.5
    if "ç" in low:
        scores["fr-FR"] += 1.0
        scores["pt-BR"] += 1.0
    if any(ch in low for ch in ("ì", "ò")):
        scores["it-IT"] += 1.5

    en_hits = sum(1 for w in words if w in _EN_STOPWORDS)
    for code, stopwords in _LATIN_STOPWORDS.items():
        scores[code] += sum(1.0 for w in words if w in stopwords)

    best_code, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score >= 2.0 and best_score > en_hits:
        return best_code
    return "en-GB"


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
            code = _detect_latin_language(text)
    male_v, female_v = _EDGE_VOICE_BY_LANG_GENDER.get(code, _EDGE_VOICE_BY_LANG_GENDER["en-GB"])
    voice = male_v if preferred_gender == "male" else female_v
    rate, pitch = _EDGE_PRESET_PROSODY.get(preset_id, ("+0%", "+0Hz"))
    return voice, rate, pitch


def _resolve_requested_backend(config: JarvisConfig, backend: str | None) -> str:
    req = (backend or "").strip().lower()
    if not req or req == "auto" or req == "elevenlabs":
        return config.active_tts_backend()
    if req == "browser":
        return "browser"
    if req == "edge":
        return "edge"
    if req in ("gemini", "openai", "dashscope"):
        return req if config.has_key(req) else "browser"
    return config.active_tts_backend()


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
        async def _stream_edge() -> bytes:
            comm = edge_tts.Communicate(spoken, voice=voice_name, rate=rate, pitch=pitch)
            buf = bytearray()
            async for chunk in comm.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buf.extend(chunk["data"])
            return bytes(buf)

        edge_bytes = await asyncio.wait_for(_stream_edge(), timeout=20.0)
        if not edge_bytes:
            raise RuntimeError("Edge TTS returned empty audio stream.")
        return SynthesizedAudio(
            audio_bytes=edge_bytes,
            media_type="audio/mpeg",
            backend="edge",
        )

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
                        sample_rate, channels = _parse_pcm_params(mime)
                        audio_bytes = _pcm16_to_wav(
                            audio_bytes,
                            sample_rate=sample_rate,
                            channels=channels,
                        )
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
        base_url = _assert_safe_openai_base_url(config.openai_base_url or "")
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
        resp = await asyncio.wait_for(
            asyncio.to_thread(
                _call_dashscope_tts_sync,
                config.dashscope_api_key.get_secret_value(),
                config.dashscope_tts_model,
                str(profile["dashscope_voice"]),
                spoken,
                config.dashscope_base_url,
            ),
            timeout=20.0,
        )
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

    raw_lang = (language or config.voice_language or "auto").strip()
    lang_key = _VOICE_LANGUAGE_CI_MAP.get(raw_lang.lower(), "auto")
    whisper_lang = (VOICE_LANGUAGE_MAP.get(lang_key) or {}).get("whisper", "")
    data: dict[str, str] = {"model": "whisper-1"}
    if whisper_lang:
        data["language"] = whisper_lang

    base_url = _assert_safe_openai_base_url(config.openai_base_url or "")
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
