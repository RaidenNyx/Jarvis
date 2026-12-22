"""AgentScope 2.0 multi-provider chat model factory."""

from __future__ import annotations

from typing import Any, Tuple

from agentscope.credential import (
    AnthropicCredential,
    DashScopeCredential,
    DeepSeekCredential,
    GeminiCredential,
    OllamaCredential,
    OpenAICredential,
)
from agentscope.model import (
    AnthropicChatModel,
    ChatModelBase,
    DashScopeChatModel,
    DeepSeekChatModel,
    GeminiChatModel,
    OllamaChatModel,
    OpenAIChatModel,
)

from .config import JarvisConfig

_GEMINI_UNSUPPORTED_SCHEMA_KEYS = frozenset({"additionalProperties", "additional_properties"})


def sanitize_gemini_schema(obj: Any) -> Any:
    """Recursively strip JSON Schema keys rejected by the Gemini API."""
    if isinstance(obj, dict):
        return {
            k: sanitize_gemini_schema(v)
            for k, v in obj.items()
            if k not in _GEMINI_UNSUPPORTED_SCHEMA_KEYS
        }
    if isinstance(obj, list):
        return [sanitize_gemini_schema(item) for item in obj]
    return obj


class JarvisGeminiChatModel(GeminiChatModel):
    """GeminiChatModel that strips unsupported additionalProperties fields from tool schemas."""

    def _format_tools(
        self,
        tools: list[dict] | None,
        tool_choice: Any = None,
    ) -> tuple[list[dict] | None, dict | None]:
        fmt_tools, fmt_choice = super()._format_tools(tools, tool_choice)
        if fmt_tools is not None:
            fmt_tools = sanitize_gemini_schema(fmt_tools)
        return fmt_tools, fmt_choice


def build_chat_model(config: JarvisConfig) -> Tuple[ChatModelBase | None, str | None, str | None]:
    """Instantiate an AgentScope 2.0 ChatModel from `JarvisConfig`.

    Returns:
        `(model_instance, provider_name, model_name)` or `(None, None, None)`
        when no LLM provider is configured (activating Local Command Mode).
    """
    provider = config.active_provider()
    model_name = config.active_model_name()
    if not provider or not model_name:
        return None, None, None

    if provider == "openai":
        if not config.openai_api_key:
            return None, None, None
        cred = OpenAICredential(
            id="jarvis-openai",
            name="Jarvis OpenAI",
            api_key=config.openai_api_key,
            base_url=config.openai_base_url or None,
        )
        return OpenAIChatModel(credential=cred, model=model_name, stream=True), provider, model_name

    if provider == "anthropic":
        if not config.anthropic_api_key:
            return None, None, None
        cred = AnthropicCredential(
            id="jarvis-anthropic",
            name="Jarvis Anthropic",
            api_key=config.anthropic_api_key,
            base_url=config.anthropic_base_url or None,
        )
        return AnthropicChatModel(credential=cred, model=model_name, stream=True), provider, model_name

    if provider == "gemini":
        if not config.gemini_api_key:
            return None, None, None
        cred = GeminiCredential(
            id="jarvis-gemini",
            name="Jarvis Gemini",
            api_key=config.gemini_api_key,
        )
        return JarvisGeminiChatModel(credential=cred, model=model_name, stream=True), provider, model_name

    if provider == "dashscope":
        if not config.dashscope_api_key:
            return None, None, None
        kwargs = {}
        if config.dashscope_base_url:
            kwargs["base_url"] = config.dashscope_base_url
        cred = DashScopeCredential(
            id="jarvis-dashscope",
            name="Jarvis DashScope",
            api_key=config.dashscope_api_key,
            **kwargs,
        )
        return DashScopeChatModel(credential=cred, model=model_name, stream=True), provider, model_name

    if provider == "deepseek":
        if not config.deepseek_api_key:
            return None, None, None
        cred = DeepSeekCredential(
            id="jarvis-deepseek",
            name="Jarvis DeepSeek",
            api_key=config.deepseek_api_key,
        )
        return DeepSeekChatModel(credential=cred, model=model_name, stream=True), provider, model_name

    if provider == "ollama":
        cred = OllamaCredential(
            id="jarvis-ollama",
            name="Jarvis Ollama",
            host=config.ollama_host or "http://127.0.0.1:11434",
        )
        return OllamaChatModel(credential=cred, model=model_name, stream=True), provider, model_name

    return None, None, None
