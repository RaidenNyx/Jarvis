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
    assert cfg.active_model_name() == "gemini-2.5-flash"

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
    assert cfg3.active_model_name() == "gemini-2.5-flash"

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
    assert cfg.model == "gemini-2.5-flash"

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
    assert model_name == "gemini-2.5-flash"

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
