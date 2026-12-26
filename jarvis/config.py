"""Runtime configuration for Jarvis with safe secret handling and .env support."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv, set_key
from pydantic import BaseModel, Field, SecretStr

ProviderName = Literal[
    "auto",
    "openai",
    "anthropic",
    "gemini",
    "dashscope",
    "deepseek",
    "ollama",
]
TTSProviderName = Literal["auto", "browser", "edge", "elevenlabs", "gemini", "openai", "dashscope"]
STTProviderName = Literal["auto", "browser", "openai"]
PermissionModeName = Literal["default", "accept_edits", "explore", "bypass"]
UIModeName = Literal["jarvis", "anime"]

VALID_PROVIDERS: tuple[str, ...] = (
    "auto",
    "openai",
    "anthropic",
    "gemini",
    "dashscope",
    "deepseek",
    "ollama",
)
VALID_TTS_PROVIDERS: tuple[str, ...] = ("auto", "browser", "edge", "elevenlabs", "gemini", "openai", "dashscope")
VALID_STT_PROVIDERS: tuple[str, ...] = ("auto", "browser", "openai")
VALID_PERMISSION_MODES: tuple[str, ...] = (
    "default",
    "accept_edits",
    "explore",
    "bypass",
)
VALID_UI_MODES: tuple[str, ...] = ("jarvis", "anime")

VOICE_LANGUAGE_OPTIONS: tuple[dict[str, str], ...] = (
    {"code": "auto", "label": "Auto-detect (match input)", "whisper": ""},
    {"code": "en-GB", "label": "English (UK)", "whisper": "en"},
    {"code": "en-US", "label": "English (US)", "whisper": "en"},
    {"code": "en-IN", "label": "English (India)", "whisper": "en"},
    {"code": "ja-JP", "label": "Japanese (日本語)", "whisper": "ja"},
    {"code": "hi-IN", "label": "Hindi (हिन्दी)", "whisper": "hi"},
    {"code": "es-ES", "label": "Spanish (Español)", "whisper": "es"},
    {"code": "fr-FR", "label": "French (Français)", "whisper": "fr"},
    {"code": "de-DE", "label": "German (Deutsch)", "whisper": "de"},
    {"code": "ko-KR", "label": "Korean (한국어)", "whisper": "ko"},
    {"code": "zh-CN", "label": "Chinese (中文)", "whisper": "zh"},
    {"code": "pt-BR", "label": "Portuguese (Português)", "whisper": "pt"},
    {"code": "it-IT", "label": "Italian (Italiano)", "whisper": "it"},
    {"code": "ar-SA", "label": "Arabic (العربية)", "whisper": "ar"},
    {"code": "ru-RU", "label": "Russian (Русский)", "whisper": "ru"},
    {"code": "ta-IN", "label": "Tamil (தமிழ்)", "whisper": "ta"},
    {"code": "bn-IN", "label": "Bengali (বাংলা)", "whisper": "bn"},
    {"code": "id-ID", "label": "Indonesian (Bahasa Indonesia)", "whisper": "id"},
)
VOICE_LANGUAGE_MAP: dict[str, dict[str, str]] = {item["code"]: item for item in VOICE_LANGUAGE_OPTIONS}

VOICE_PRESETS: dict[str, dict[str, Any]] = {
    "jarvis": {
        "id": "jarvis",
        "label": "J.A.R.V.I.S. (British Male)",
        "preferred_gender": "male",
        "gemini_voice": "Charon",
        "openai_voice": "onyx",
        "elevenlabs_voice": "fnYMz3F5gMEDGMWcH1ex",
        "elevenlabs_legacy_voice": "onwK4e9ZLuTAKqWW03F9",
        "elevenlabs_settings": {"stability": 0.62, "similarity_boost": 0.78, "style": 0.15, "speed": 0.96},
        "style": "calm, articulate, composed British male AI butler assistant",
        "rate": 0.96,
        "pitch": 0.86,
        "persona_hint": "",
    },
    "anime_bright": {
        "id": "anime_bright",
        "label": "Anime · Heroine (Bright & Bubbly)",
        "preferred_gender": "female",
        "gemini_voice": "Leda",
        "openai_voice": "nova",
        "elevenlabs_voice": "g7LVvkPWALzPxOQbF6OE",
        "elevenlabs_legacy_voice": "cgSgspJ2msm6clMCkdW9",
        "elevenlabs_settings": {"stability": 0.36, "similarity_boost": 0.78, "style": 0.50, "speed": 1.03},
        "style": "bright, youthful, expressive anime heroine voice full of sparkle and warmth",
        "rate": 1.08,
        "pitch": 1.28,
        "persona_hint": "Adopt a lightly upbeat, spirited, expressive tone reminiscent of a friendly anime companion while keeping facts crisp and accurate.",
    },
    "anime_soft": {
        "id": "anime_soft",
        "label": "Anime · Sweet & Kawaii",
        "preferred_gender": "female",
        "gemini_voice": "Achernar",
        "openai_voice": "shimmer",
        "elevenlabs_voice": "OZ0L6eISlOejga3XjDFt",
        "elevenlabs_legacy_voice": "EXAVITQu4vr4xnSDxMaL",
        "elevenlabs_settings": {"stability": 0.42, "similarity_boost": 0.78, "style": 0.42, "speed": 0.98},
        "style": "soft, gentle, sweet anime companion voice with delicate warmth and tender cadence",
        "rate": 0.99,
        "pitch": 1.22,
        "persona_hint": "Adopt a warm, gentle, polite anime companion tone while keeping answers clear and helpful.",
    },
    "anime_tsundere": {
        "id": "anime_tsundere",
        "label": "Anime · Tsundere (Sharp & Spirited)",
        "preferred_gender": "female",
        "gemini_voice": "Kore",
        "openai_voice": "coral",
        "elevenlabs_voice": "WQP7cQUF5aAS6Axh5yaa",
        "elevenlabs_legacy_voice": "FGY2WhTYpPnrIDTdsKH5",
        "elevenlabs_settings": {"stability": 0.32, "similarity_boost": 0.78, "style": 0.58, "speed": 1.04},
        "style": "crisp, spirited, playful teasing anime tsundere voice with lively inflection",
        "rate": 1.06,
        "pitch": 1.16,
        "persona_hint": "Keep a sharp, playful, spirited anime-style delivery while remaining concise and genuinely helpful.",
    },
    "anime_senpai": {
        "id": "anime_senpai",
        "label": "Anime · Onee-san / Senpai",
        "preferred_gender": "female",
        "gemini_voice": "Aoede",
        "openai_voice": "sage",
        "elevenlabs_voice": "22N9cF8z0o7y23njdyaY",
        "elevenlabs_legacy_voice": "pFZP5JQG7iQjIQuC4Bku",
        "elevenlabs_settings": {"stability": 0.44, "similarity_boost": 0.80, "style": 0.48, "speed": 0.98},
        "style": "graceful, warm, teasing-yet-composed anime senpai voice with poised charm",
        "rate": 0.98,
        "pitch": 1.08,
        "persona_hint": "Adopt a poised, caring, lightly teasing older-sister senpai anime companion tone while keeping facts clear and concise.",
    },
    "anime_shonen": {
        "id": "anime_shonen",
        "label": "Anime · Shonen Hero (Male)",
        "preferred_gender": "male",
        "gemini_voice": "Puck",
        "openai_voice": "echo",
        "elevenlabs_voice": "ktkP7Nsj67dw2zcplQYt",
        "elevenlabs_legacy_voice": "TX3LPaxmHKxFdv7VOQHJ",
        "elevenlabs_settings": {"stability": 0.36, "similarity_boost": 0.78, "style": 0.52, "speed": 1.04},
        "style": "energetic, heroic, passionate young male shonen anime protagonist voice",
        "rate": 1.08,
        "pitch": 1.06,
        "persona_hint": "Adopt an upbeat, confident shonen anime protagonist tone while keeping answers concise and accurate.",
    },
    "anime_cool": {
        "id": "anime_cool",
        "label": "Anime · Cool Strategist (Male)",
        "preferred_gender": "male",
        "gemini_voice": "Fenrir",
        "openai_voice": "fable",
        "elevenlabs_voice": "fs2OqxduwXgp9foh2xjK",
        "elevenlabs_legacy_voice": "N2lVS1w4EtoT3dr4eOWO",
        "elevenlabs_settings": {"stability": 0.54, "similarity_boost": 0.78, "style": 0.30, "speed": 0.98},
        "style": "calm, cool, confident low-pitched anime strategist voice with razor clarity",
        "rate": 0.98,
        "pitch": 0.90,
        "persona_hint": "Keep a composed, cool-headed anime strategist tone while staying concise and accurate.",
    },
    "warm": {
        "id": "warm",
        "label": "Warm Neutral",
        "preferred_gender": "female",
        "gemini_voice": "Sulafat",
        "openai_voice": "alloy",
        "elevenlabs_voice": "QtY3JBOUKEB5xzrRfOKc",
        "elevenlabs_legacy_voice": "XrExE9yKIg1WjnnlVkGX",
        "elevenlabs_settings": {"stability": 0.50, "similarity_boost": 0.78, "style": 0.25, "speed": 1.0},
        "style": "warm, natural, friendly conversational assistant",
        "rate": 1.0,
        "pitch": 1.0,
        "persona_hint": "",
    },
}

CLOUD_VOICE_CATALOG: dict[str, list[dict[str, str]]] = {
    "elevenlabs": [
        {"id": "g7LVvkPWALzPxOQbF6OE", "name": "Jade — Upbeat Bright Heroine (∞)", "gender": "female"},
        {"id": "OZ0L6eISlOejga3XjDFt", "name": "Talia — Warm & Sweet Companion (∞)", "gender": "female"},
        {"id": "WQP7cQUF5aAS6Axh5yaa", "name": "Elara — Crisp Spirited Narrator (∞)", "gender": "female"},
        {"id": "22N9cF8z0o7y23njdyaY", "name": "Florence — Atmospheric Senpai (∞)", "gender": "female"},
        {"id": "BFd5oBc2DDna33pSi4Gf", "name": "Alicia — Polished Expressive Lead (∞)", "gender": "female"},
        {"id": "QtY3JBOUKEB5xzrRfOKc", "name": "Maisie — Friendly Soft Casual (∞)", "gender": "female"},
        {"id": "dvbL7qkNGZY1IqPGZAjM", "name": "Elowen — Upbeat Modern (∞)", "gender": "neutral"},
        {"id": "ktkP7Nsj67dw2zcplQYt", "name": "Lawrence — Shonen Hero (∞)", "gender": "male"},
        {"id": "fs2OqxduwXgp9foh2xjK", "name": "Callum — Cool Husky Strategist (∞)", "gender": "male"},
        {"id": "10NkTYmU7tSz3Kkl3Lex", "name": "Kaelen — Fierce Warrior (∞)", "gender": "male"},
        {"id": "fnYMz3F5gMEDGMWcH1ex", "name": "Finley — Articulate Anchor (∞)", "gender": "male"},
        {"id": "6WwXjDDEMyNmFG95zycZ", "name": "Eldrin — British Baritone (∞)", "gender": "male"},
    ],
    "gemini": [
        {"id": "Leda", "name": "Leda — Youthful Anime Heroine", "gender": "female"},
        {"id": "Zephyr", "name": "Zephyr — Bright & Upbeat", "gender": "female"},
        {"id": "Achernar", "name": "Achernar — Sweet & Soft", "gender": "female"},
        {"id": "Kore", "name": "Kore — Crisp Spirited Tsundere", "gender": "female"},
        {"id": "Aoede", "name": "Aoede — Poised Senpai", "gender": "female"},
        {"id": "Puck", "name": "Puck — Energetic Shonen Hero", "gender": "male"},
        {"id": "Fenrir", "name": "Fenrir — Cool Strategist", "gender": "male"},
        {"id": "Charon", "name": "Charon — J.A.R.V.I.S. Calm British", "gender": "male"},
        {"id": "Sulafat", "name": "Sulafat — Warm Neutral", "gender": "neutral"},
    ],
    "openai": [
        {"id": "nova", "name": "Nova — Bright Anime Lead", "gender": "female"},
        {"id": "shimmer", "name": "Shimmer — Soft Sweet Companion", "gender": "female"},
        {"id": "coral", "name": "Coral — Crisp Spirited", "gender": "female"},
        {"id": "sage", "name": "Sage — Calm Poised Senpai", "gender": "female"},
        {"id": "echo", "name": "Echo — Upbeat Shonen Male", "gender": "male"},
        {"id": "fable", "name": "Fable — Expressive Strategist", "gender": "male"},
        {"id": "onyx", "name": "Onyx — Deep Butler (J.A.R.V.I.S.)", "gender": "male"},
        {"id": "alloy", "name": "Alloy — Warm Neutral", "gender": "neutral"},
    ],
}

DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
    "gemini": "gemini-3.5-flash-lite",
    "dashscope": "qwen-plus",
    "deepseek": "deepseek-chat",
    "ollama": "qwen2.5:7b",
}

API_KEY_ENV_MAP: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "dashscope": "DASHSCOPE_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "youtube": "YOUTUBE_API_KEY",
    "elevenlabs": "ELEVENLABS_API_KEY",
}


def _clean_secret(val: str | None) -> SecretStr | None:
    if not val:
        return None
    stripped = val.strip()
    return SecretStr(stripped) if stripped else None


def _sanitize_env_value(val: str) -> str:
    if any(ch in val for ch in ("\r", "\n", "\x00")):
        raise ValueError("Configuration values must not contain newlines.")
    return val.strip()


class JarvisConfig(BaseModel):
    """Centralized configuration for the Jarvis assistant and HUD server."""

    model_config = {"arbitrary_types_allowed": True}

    provider: ProviderName = "auto"
    model: str | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str | None = None
    gemini_api_key: SecretStr | None = None
    elevenlabs_api_key: SecretStr | None = None
    dashscope_api_key: SecretStr | None = None
    dashscope_base_url: str | None = None
    deepseek_api_key: SecretStr | None = None
    youtube_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    ollama_host: str | None = None
    ollama_model: str | None = None

    tts_provider: TTSProviderName = "auto"
    stt_provider: STTProviderName = "auto"
    voice_language: str = "auto"
    voice_preset: str = "jarvis"
    cloud_tts_voice: str = ""
    ui_mode: UIModeName = "jarvis"
    elevenlabs_tts_model: str = "eleven_flash_v2_5"
    elevenlabs_tts_voice: str = "g7LVvkPWALzPxOQbF6OE"
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_tts_voice: str = "onyx"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    gemini_tts_voice: str = "Charon"
    dashscope_tts_model: str = "qwen3-tts-flash"
    dashscope_tts_voice: str = "Cherry"

    wake_word: str = "jarvis"
    user_name: str = "Sir"
    user_city: str = "Bengaluru"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    permission_mode: PermissionModeName = "default"
    compact_tools: bool = False
    workspace_dir: Path = Field(default_factory=lambda: Path.cwd().resolve())
    data_dir: Path = Field(default_factory=lambda: (Path.cwd() / "data").resolve())
    mcp_config_path: Path | None = None
    env_file_path: Path = Field(default_factory=lambda: (Path.cwd() / ".env").resolve())

    @classmethod
    def from_env(
        cls,
        *,
        env_file: Path | str | None = None,
        workspace_dir: Path | str | None = None,
        data_dir: Path | str | None = None,
        provider: str | None = None,
        model: str | None = None,
        host: str | None = None,
        port: int | None = None,
    ) -> "JarvisConfig":
        """Load configuration from `.env` and process environment variables."""
        resolved_workspace = Path(
            workspace_dir or os.getenv("JARVIS_WORKSPACE") or Path.cwd(),
        ).resolve()
        resolved_env = Path(env_file or resolved_workspace / ".env").resolve()
        if resolved_env.is_file():
            load_dotenv(dotenv_path=resolved_env, override=False)

        raw_provider = (provider or os.getenv("JARVIS_PROVIDER") or "auto").strip().lower()
        if raw_provider not in VALID_PROVIDERS:
            raw_provider = "auto"

        raw_tts = (os.getenv("JARVIS_TTS_PROVIDER") or "auto").strip().lower()
        if raw_tts not in VALID_TTS_PROVIDERS:
            raw_tts = "auto"

        raw_stt = (os.getenv("JARVIS_STT_PROVIDER") or "auto").strip().lower()
        if raw_stt not in VALID_STT_PROVIDERS:
            raw_stt = "auto"

        raw_lang = (os.getenv("JARVIS_VOICE_LANGUAGE") or "auto").strip()
        if raw_lang not in VOICE_LANGUAGE_MAP:
            raw_lang = "auto"

        raw_preset = (os.getenv("JARVIS_VOICE_PRESET") or "jarvis").strip().lower()
        if raw_preset not in VOICE_PRESETS:
            raw_preset = "jarvis"

        raw_ui_mode = (os.getenv("JARVIS_UI_MODE") or "jarvis").strip().lower()
        if raw_ui_mode not in VALID_UI_MODES:
            raw_ui_mode = "jarvis"

        raw_perm = (os.getenv("JARVIS_PERMISSION_MODE") or "default").strip().lower()
        if raw_perm not in VALID_PERMISSION_MODES:
            raw_perm = "default"

        resolved_data = Path(
            data_dir or os.getenv("JARVIS_DATA_DIR") or (resolved_workspace / "data"),
        ).resolve()
        resolved_mcp_raw = os.getenv("JARVIS_MCP_CONFIG")
        resolved_mcp = (
            Path(resolved_mcp_raw).resolve()
            if resolved_mcp_raw
            else (resolved_workspace / "mcp.json")
        )

        env_port = os.getenv("JARVIS_PORT")
        resolved_port = port if port is not None else (int(env_port) if env_port else 8000)

        return cls(
            provider=raw_provider,  # type: ignore[arg-type]
            model=(model or os.getenv("JARVIS_MODEL") or None),
            openai_api_key=_clean_secret(os.getenv("OPENAI_API_KEY")),
            openai_base_url=(os.getenv("OPENAI_BASE_URL") or None),
            anthropic_api_key=_clean_secret(os.getenv("ANTHROPIC_API_KEY")),
            anthropic_base_url=(os.getenv("ANTHROPIC_BASE_URL") or None),
            gemini_api_key=_clean_secret(os.getenv("GEMINI_API_KEY")),
            elevenlabs_api_key=_clean_secret(os.getenv("ELEVENLABS_API_KEY")),
            dashscope_api_key=_clean_secret(os.getenv("DASHSCOPE_API_KEY")),
            dashscope_base_url=(os.getenv("DASHSCOPE_BASE_URL") or None),
            deepseek_api_key=_clean_secret(os.getenv("DEEPSEEK_API_KEY")),
            youtube_api_key=_clean_secret(os.getenv("YOUTUBE_API_KEY")),
            tavily_api_key=_clean_secret(os.getenv("TAVILY_API_KEY")),
            ollama_host=(os.getenv("OLLAMA_HOST") or None),
            ollama_model=(os.getenv("OLLAMA_MODEL") or None),
            tts_provider=raw_tts,  # type: ignore[arg-type]
            stt_provider=raw_stt,  # type: ignore[arg-type]
            voice_language=raw_lang,
            voice_preset=raw_preset,
            cloud_tts_voice=(os.getenv("JARVIS_CLOUD_TTS_VOICE") or "").strip(),
            ui_mode=raw_ui_mode,  # type: ignore[arg-type]
            elevenlabs_tts_model=os.getenv("ELEVENLABS_TTS_MODEL") or "eleven_flash_v2_5",
            elevenlabs_tts_voice=os.getenv("ELEVENLABS_TTS_VOICE") or "g7LVvkPWALzPxOQbF6OE",
            openai_tts_model=os.getenv("OPENAI_TTS_MODEL") or "gpt-4o-mini-tts",
            openai_tts_voice=os.getenv("OPENAI_TTS_VOICE") or "onyx",
            gemini_tts_model=os.getenv("GEMINI_TTS_MODEL") or "gemini-3.8-flash-lite-tts",
            gemini_tts_voice=os.getenv("GEMINI_TTS_VOICE") or "Charon",
            dashscope_tts_model=os.getenv("DASHSCOPE_TTS_MODEL") or "qwen3-tts-flash",
            dashscope_tts_voice=os.getenv("DASHSCOPE_TTS_VOICE") or "Cherry",
            wake_word=(os.getenv("JARVIS_WAKE_WORD") or "jarvis").strip().lower(),
            user_name=(os.getenv("JARVIS_USER_NAME") or "Sir").strip(),
            user_city=(os.getenv("JARVIS_USER_CITY") or "Bengaluru").strip() or "Bengaluru",
            host=(host or os.getenv("JARVIS_HOST") or "127.0.0.1").strip(),
            port=resolved_port,
            permission_mode=raw_perm,  # type: ignore[arg-type]
            compact_tools=(os.getenv("JARVIS_COMPACT_TOOLS") or "").strip().lower() in ("1", "true", "yes", "on"),
            workspace_dir=resolved_workspace,
            data_dir=resolved_data,
            mcp_config_path=resolved_mcp,
            env_file_path=resolved_env,
        )

    def has_key(self, provider_name: str) -> bool:
        """Return whether the specified provider is configured."""
        if provider_name == "openai":
            return bool(self.openai_api_key and self.openai_api_key.get_secret_value())
        if provider_name == "anthropic":
            return bool(self.anthropic_api_key and self.anthropic_api_key.get_secret_value())
        if provider_name == "gemini":
            return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value())
        if provider_name == "elevenlabs":
            return bool(self.elevenlabs_api_key and self.elevenlabs_api_key.get_secret_value())
        if provider_name == "dashscope":
            return bool(self.dashscope_api_key and self.dashscope_api_key.get_secret_value())
        if provider_name == "deepseek":
            return bool(self.deepseek_api_key and self.deepseek_api_key.get_secret_value())
        if provider_name == "tavily":
            return bool(self.tavily_api_key and self.tavily_api_key.get_secret_value())
        if provider_name == "edge":
            return True
        if provider_name == "ollama":
            return bool(
                self.ollama_model
                or (self.ollama_host and self.ollama_host.rstrip("/") != "http://127.0.0.1:11434"),
            )
        return False

    def active_provider(self) -> str | None:
        """Resolve which provider should be used, or None for local command mode."""
        if self.provider != "auto":
            return self.provider if self.has_key(self.provider) or self.provider == "ollama" else None
        for candidate in ("openai", "anthropic", "gemini", "dashscope", "deepseek", "ollama"):
            if self.has_key(candidate):
                return candidate
        return None

    def active_model_name(self) -> str | None:
        """Resolve the active model identifier for the chosen provider."""
        active = self.active_provider()
        if not active:
            return None
        if self.model:
            return self.model
        if active == "ollama" and self.ollama_model:
            return self.ollama_model
        return DEFAULT_MODELS.get(active, "default")

    def active_tts_backend(self) -> str:
        """Return the active TTS backend name."""
        if self.tts_provider == "browser":
            return "browser"
        if self.tts_provider == "edge":
            return "edge"
        if self.tts_provider == "elevenlabs":
            return "elevenlabs" if self.has_key("elevenlabs") else "browser"
        if self.tts_provider == "gemini":
            return "gemini" if self.has_key("gemini") else "browser"
        if self.tts_provider == "openai":
            return "openai" if self.has_key("openai") else "browser"
        if self.tts_provider == "dashscope":
            return "dashscope" if self.has_key("dashscope") else "browser"
        if self.has_key("elevenlabs"):
            return "elevenlabs"
        if self.has_key("openai"):
            return "openai"
        if self.has_key("gemini"):
            return "gemini"
        if self.has_key("dashscope"):
            return "dashscope"
        return "browser"

    def active_stt_backend(self) -> str:
        """Return the active STT backend name."""
        if self.stt_provider == "browser":
            return "browser"
        if self.stt_provider == "openai":
            return "openai" if self.has_key("openai") else "browser"
        return "openai" if self.has_key("openai") else "browser"

    def apply_updates(self, updates: dict[str, Any], *, persist: bool = False) -> None:
        """Apply safe runtime configuration updates atomically (never logging secret values)."""
        backup = {name: getattr(self, name) for name in type(self).model_fields}
        env_changes: dict[str, str] = {}
        try:
            self._apply_updates_inner(updates, env_changes)
        except Exception:
            for name, val in backup.items():
                setattr(self, name, val)
            raise

        if persist and env_changes:
            self.env_file_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.env_file_path.exists():
                self.env_file_path.touch(mode=0o600)
            for k, v in env_changes.items():
                set_key(str(self.env_file_path), k, v)

    def _apply_updates_inner(self, updates: dict[str, Any], env_changes: dict[str, str]) -> None:
        prev_provider = self.provider
        if "provider" in updates and updates["provider"] is not None:
            prov = str(updates["provider"]).strip().lower()
            if prov not in VALID_PROVIDERS:
                raise ValueError(f"Unsupported provider: {prov}")
            self.provider = prov  # type: ignore[assignment]
            env_changes["JARVIS_PROVIDER"] = prov
            if prov != prev_provider and not str(updates.get("model") or "").strip():
                self.model = None

        if "model" in updates:
            val = _sanitize_env_value(str(updates["model"] or ""))
            alias_map = {
                "gemini": "gemini-3.5-flash-lite",
                "gemini lite": "gemini-3.5-flash-lite",
                "gemini flash lite": "gemini-3.5-flash-lite",
                "gemini flash": "gemini-3.6-flash",
                "gemini pro": "gemini-2.5-pro",
                "gpt mini": "gpt-4o-mini",
                "gpt-mini": "gpt-4o-mini",
                "gpt4o mini": "gpt-4o-mini",
                "gpt 4o mini": "gpt-4o-mini",
            }
            if val.lower() in alias_map:
                val = alias_map[val.lower()]
            self.model = val or None
            if val:
                env_changes["JARVIS_MODEL"] = val

        if "openai_base_url" in updates:
            val = _sanitize_env_value(str(updates["openai_base_url"] or ""))
            self.openai_base_url = val or None
            if val:
                env_changes["OPENAI_BASE_URL"] = val

        if "ollama_host" in updates:
            val = _sanitize_env_value(str(updates["ollama_host"] or ""))
            self.ollama_host = val or None
            if val:
                env_changes["OLLAMA_HOST"] = val

        if "ollama_model" in updates:
            val = _sanitize_env_value(str(updates["ollama_model"] or ""))
            self.ollama_model = val or None
            if val:
                env_changes["OLLAMA_MODEL"] = val

        if "tts_provider" in updates and updates["tts_provider"] is not None:
            tts = str(updates["tts_provider"]).strip().lower()
            if tts not in VALID_TTS_PROVIDERS:
                raise ValueError(f"Unsupported TTS provider: {tts}")
            self.tts_provider = tts  # type: ignore[assignment]
            env_changes["JARVIS_TTS_PROVIDER"] = tts

        if "stt_provider" in updates and updates["stt_provider"] is not None:
            stt = str(updates["stt_provider"]).strip().lower()
            if stt not in VALID_STT_PROVIDERS:
                raise ValueError(f"Unsupported STT provider: {stt}")
            self.stt_provider = stt  # type: ignore[assignment]
            env_changes["JARVIS_STT_PROVIDER"] = stt

        if "voice_language" in updates and updates["voice_language"] is not None:
            lang = str(updates["voice_language"]).strip() or "auto"
            if lang not in VOICE_LANGUAGE_MAP:
                raise ValueError(f"Unsupported voice language: {lang}")
            self.voice_language = lang
            env_changes["JARVIS_VOICE_LANGUAGE"] = lang

        if "voice_preset" in updates and updates["voice_preset"] is not None:
            preset = str(updates["voice_preset"]).strip().lower() or "jarvis"
            if preset not in VOICE_PRESETS:
                raise ValueError(f"Unsupported voice preset: {preset}")
            self.voice_preset = preset
            env_changes["JARVIS_VOICE_PRESET"] = preset

        if "wake_word" in updates and updates["wake_word"] is not None:
            val = _sanitize_env_value(str(updates["wake_word"])).lower()
            if val:
                self.wake_word = val
                env_changes["JARVIS_WAKE_WORD"] = val

        if "user_name" in updates and updates["user_name"] is not None:
            val = _sanitize_env_value(str(updates["user_name"]))
            if val:
                self.user_name = val
                env_changes["JARVIS_USER_NAME"] = val

        if "user_city" in updates and updates["user_city"] is not None:
            val = _sanitize_env_value(str(updates["user_city"]))
            if val:
                self.user_city = val[:80]
                env_changes["JARVIS_USER_CITY"] = self.user_city

        if "openai_tts_voice" in updates and updates["openai_tts_voice"]:
            val = _sanitize_env_value(str(updates["openai_tts_voice"]))
            self.openai_tts_voice = val
            env_changes["OPENAI_TTS_VOICE"] = val

        if "gemini_tts_voice" in updates and updates["gemini_tts_voice"]:
            val = _sanitize_env_value(str(updates["gemini_tts_voice"]))
            self.gemini_tts_voice = val
            env_changes["GEMINI_TTS_VOICE"] = val

        if "dashscope_tts_voice" in updates and updates["dashscope_tts_voice"]:
            val = _sanitize_env_value(str(updates["dashscope_tts_voice"]))
            self.dashscope_tts_voice = val
            env_changes["DASHSCOPE_TTS_VOICE"] = val

        if "elevenlabs_tts_model" in updates and updates["elevenlabs_tts_model"]:
            val = _sanitize_env_value(str(updates["elevenlabs_tts_model"]))
            self.elevenlabs_tts_model = val
            env_changes["ELEVENLABS_TTS_MODEL"] = val

        if "elevenlabs_tts_voice" in updates and updates["elevenlabs_tts_voice"]:
            val = _sanitize_env_value(str(updates["elevenlabs_tts_voice"]))
            self.elevenlabs_tts_voice = val
            env_changes["ELEVENLABS_TTS_VOICE"] = val

        if "cloud_tts_voice" in updates and updates["cloud_tts_voice"] is not None:
            val = _sanitize_env_value(str(updates["cloud_tts_voice"]))
            self.cloud_tts_voice = val
            env_changes["JARVIS_CLOUD_TTS_VOICE"] = val

        if "ui_mode" in updates and updates["ui_mode"] is not None:
            ui_mode = str(updates["ui_mode"]).strip().lower()
            if ui_mode not in VALID_UI_MODES:
                raise ValueError(f"Unsupported UI mode: {ui_mode}")
            self.ui_mode = ui_mode  # type: ignore[assignment]
            env_changes["JARVIS_UI_MODE"] = ui_mode

        if "permission_mode" in updates and updates["permission_mode"] is not None:
            mode = str(updates["permission_mode"]).strip().lower()
            if mode not in VALID_PERMISSION_MODES:
                raise ValueError(f"Unsupported permission mode: {mode}")
            self.permission_mode = mode  # type: ignore[assignment]
            env_changes["JARVIS_PERMISSION_MODE"] = mode

        # Write-only ElevenLabs API key update: empty string leaves existing key untouched
        raw_eleven_key = updates.get("elevenlabs_api_key")
        if isinstance(raw_eleven_key, str) and raw_eleven_key.strip():
            clean_eleven = _sanitize_env_value(raw_eleven_key)
            self.elevenlabs_api_key = SecretStr(clean_eleven)
            env_changes["ELEVENLABS_API_KEY"] = clean_eleven

        # Write-only Tavily search API key update: empty string leaves existing key untouched
        raw_tavily_key = updates.get("tavily_api_key")
        if isinstance(raw_tavily_key, str) and raw_tavily_key.strip():
            clean_tavily = _sanitize_env_value(raw_tavily_key)
            self.tavily_api_key = SecretStr(clean_tavily)
            env_changes["TAVILY_API_KEY"] = clean_tavily

        # Write-only API key update: empty string leaves existing key untouched
        raw_api_key = updates.get("api_key")
        requested_key_provider = str(updates.get("api_key_provider") or self.provider).strip().lower()
        key_provider = requested_key_provider
        if isinstance(raw_api_key, str) and raw_api_key.strip():
            clean_key = _sanitize_env_value(raw_api_key)
            if key_provider == "auto":
                if clean_key.startswith(("AIza", "AQ.")):
                    key_provider = "gemini"
                elif clean_key.startswith("sk-ant-"):
                    key_provider = "anthropic"
                elif clean_key.startswith("sk_"):
                    raise ValueError(
                        "That key looks like an ElevenLabs key (starts with sk_). "
                        "Paste ElevenLabs keys in the 'ElevenLabs TTS API Key' field under Voice Settings.",
                    )
                elif clean_key.startswith("sk-") or self.openai_base_url:
                    key_provider = "openai"
                else:
                    raise ValueError(
                        "Could not auto-detect provider from that API key format. "
                        "Please select the LLM Provider explicitly (e.g. Google Gemini, OpenAI, Anthropic, DeepSeek, or DashScope).",
                    )
            elif key_provider == "openai" and not self.openai_base_url and clean_key.startswith(("AIza", "AQ.")):
                raise ValueError(
                    "That key looks like a Google Gemini key (starts with AQ. or AIza). "
                    "Switch LLM Provider to Google Gemini and try again.",
                )
            elif key_provider == "openai" and not self.openai_base_url and clean_key.startswith("sk-ant-"):
                raise ValueError(
                    "That key looks like an Anthropic key (starts with sk-ant-). "
                    "Switch LLM Provider to Anthropic and try again.",
                )
            elif key_provider == "anthropic" and not self.anthropic_base_url and clean_key.startswith(("AIza", "AQ.")):
                raise ValueError(
                    "That key looks like a Google Gemini key (starts with AQ. or AIza). "
                    "Switch LLM Provider to Google Gemini and try again.",
                )
            if key_provider not in API_KEY_ENV_MAP:
                raise ValueError(f"Provider '{key_provider}' does not use an API key.")
            setattr(self, f"{key_provider}_api_key", SecretStr(clean_key))
            env_changes[API_KEY_ENV_MAP[key_provider]] = clean_key
            if self.provider == "auto" and requested_key_provider == "auto":
                self.provider = key_provider  # type: ignore[assignment]
                env_changes["JARVIS_PROVIDER"] = key_provider
            # If user supplied a new key without specifying a model, clear any stale
            # model from a previous provider.
            if updates.get("model") is None or not str(updates.get("model")).strip():
                self.model = None

    def public_dict(self) -> dict[str, Any]:
        """Return a safe, secret-free dictionary suitable for the HUD API."""
        active_prov = self.active_provider()
        return {
            "provider": self.provider,
            "active_provider": active_prov,
            "mode": "llm" if active_prov else "local",
            "model": self.model or "",
            "active_model": self.active_model_name(),
            "openai_base_url": self.openai_base_url or "",
            "ollama_host": self.ollama_host or "http://127.0.0.1:11434",
            "ollama_model": self.ollama_model or "",
            "configured_providers": {
                name: self.has_key(name)
                for name in ("openai", "anthropic", "gemini", "dashscope", "deepseek", "ollama")
            },
            "configured_tts_providers": {
                name: self.has_key(name)
                for name in ("edge", "elevenlabs", "gemini", "openai", "dashscope")
            },
            "configured_search_providers": {
                "tavily": self.has_key("tavily"),
                "duckduckgo": True,
                "wikipedia": True,
            },
            "tts_provider": self.tts_provider,
            "active_tts_backend": self.active_tts_backend(),
            "stt_provider": self.stt_provider,
            "active_stt_backend": self.active_stt_backend(),
            "voice_language": self.voice_language,
            "voice_preset": self.voice_preset,
            "cloud_tts_voice": self.cloud_tts_voice,
            "ui_mode": self.ui_mode,
            "voice_languages": [dict(item) for item in VOICE_LANGUAGE_OPTIONS],
            "voice_presets": [dict(item) for item in VOICE_PRESETS.values()],
            "cloud_voices": CLOUD_VOICE_CATALOG,
            "elevenlabs_tts_model": self.elevenlabs_tts_model,
            "elevenlabs_tts_voice": self.elevenlabs_tts_voice,
            "openai_tts_voice": self.openai_tts_voice,
            "gemini_tts_voice": self.gemini_tts_voice,
            "dashscope_tts_voice": self.dashscope_tts_voice,
            "wake_word": self.wake_word,
            "user_name": self.user_name,
            "user_city": self.user_city,
            "permission_mode": self.permission_mode,
            "workspace_dir": str(self.workspace_dir),
            "default_models": DEFAULT_MODELS,
        }
