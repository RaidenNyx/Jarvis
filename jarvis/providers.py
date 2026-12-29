"""AgentScope 2.0 multi-provider chat model factory."""

from __future__ import annotations

import base64
from collections import OrderedDict
import re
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
_SKIP_THOUGHT_SIG_SENTINEL = b"skip_thought_signature_validator"
_HEX_ID_RE = re.compile(r"^[0-9a-fA-F]+$")
_KNOWN_THOUGHT_SIGS: OrderedDict[str, bytes] = OrderedDict()
_MAX_KNOWN_THOUGHT_SIGS = 512


def _record_thought_signature(sig_bytes: bytes) -> None:
    if not sig_bytes:
        return
    b64_key = base64.b64encode(sig_bytes).decode("utf-8")
    _KNOWN_THOUGHT_SIGS[b64_key] = sig_bytes
    _KNOWN_THOUGHT_SIGS.move_to_end(b64_key)
    while len(_KNOWN_THOUGHT_SIGS) > _MAX_KNOWN_THOUGHT_SIGS:
        _KNOWN_THOUGHT_SIGS.popitem(last=False)


def _record_response_signatures(response: Any) -> None:
    for cand in getattr(response, "candidates", None) or []:
        content = getattr(cand, "content", None)
        for part in getattr(content, "parts", None) or []:
            sig = getattr(part, "thought_signature", None)
            if isinstance(sig, (bytes, bytearray)):
                _record_thought_signature(bytes(sig))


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


def _decode_thought_signature(call_id: Any) -> bytes | None:
    """Recover raw thought_signature bytes stored by AgentScope 2.0.2 in ToolCallBlock.id."""
    if not isinstance(call_id, str):
        return None
    cached = _KNOWN_THOUGHT_SIGS.get(call_id)
    if cached is not None:
        return cached
    if len(call_id) < 24 or len(call_id) % 4 != 0:
        return None
    # Reject pure hex identifiers (e.g. 32-char UUIDs or hashes) that happen to be valid base64.
    if _HEX_ID_RE.fullmatch(call_id):
        return None
    has_b64_sym = any(ch in "+/=" for ch in call_id)
    has_mixed_alnum = (
        any(ch.isupper() for ch in call_id)
        and any(ch.islower() for ch in call_id)
        and any(ch.isdigit() for ch in call_id)
    )
    if not has_b64_sym and not (has_mixed_alnum and len(call_id) >= 32):
        return None
    try:
        decoded = base64.b64decode(call_id, validate=True)
    except Exception:
        return None
    if len(decoded) < 16 or base64.b64encode(decoded).decode("ascii") != call_id:
        return None
    return decoded


def restore_gemini_thought_signatures(
    formatted_messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach Gemini 3+/4+ thought_signature fields back onto replayed function_call parts.

    AgentScope 2.0.2 base64-encodes `part.thought_signature` into `ToolCallBlock.id`,
    but `GeminiChatFormatter` omits `thought_signature` when formatting history back
    to Gemini, which causes HTTP 400 `Function call is missing a thought_signature`.
    """
    for msg in formatted_messages:
        if msg.get("role") != "model":
            continue
        parts = msg.get("parts") or []
        fc_indices: list[int] = []
        any_sig = False
        for idx, part in enumerate(parts):
            if not isinstance(part, dict) or "function_call" not in part:
                continue
            fc_indices.append(idx)
            if part.get("thought_signature"):
                any_sig = True
                continue
            fc = part["function_call"]
            sig_bytes = _decode_thought_signature(fc.get("id") if isinstance(fc, dict) else None)
            if sig_bytes:
                part["thought_signature"] = sig_bytes
                any_sig = True
        if fc_indices and not any_sig:
            parts[fc_indices[0]]["thought_signature"] = _SKIP_THOUGHT_SIG_SENTINEL
    return formatted_messages


class JarvisGeminiChatModel(GeminiChatModel):
    """GeminiChatModel compatible with Gemini 3+/4+ thinking_level, thought signatures, and tool schemas."""

    def _format_tools(
        self,
        tools: list[dict] | None,
        tool_choice: Any = None,
    ) -> tuple[list[dict] | None, dict | None]:
        fmt_tools, fmt_choice = super()._format_tools(tools, tool_choice)
        if fmt_tools is not None:
            fmt_tools = sanitize_gemini_schema(fmt_tools)
        return fmt_tools, fmt_choice

    def _build_thinking_config(self, model_name: str) -> dict[str, Any]:
        low = model_name.lower()
        is_modern = low.startswith(("gemini-3", "gemini-4"))
        if is_modern:
            if self.parameters.thinking_enable:
                return {"include_thoughts": True, "thinking_level": "MEDIUM"}
            return {"include_thoughts": False, "thinking_level": "MINIMAL"}
        # gemini-2.5-pro requires thinking mode to remain enabled (minimum budget 128).
        if low.startswith("gemini-2.5-pro"):
            if self.parameters.thinking_enable:
                return {
                    "include_thoughts": True,
                    "thinking_budget": max(128, self.parameters.thinking_budget or 1024),
                }
            return {"include_thoughts": False, "thinking_budget": 128}
        if self.parameters.thinking_enable:
            return {
                "include_thoughts": True,
                "thinking_budget": self.parameters.thinking_budget or 1024,
            }
        return {"include_thoughts": False, "thinking_budget": 0}

    def _get_genai_client(self) -> Any:
        from google import genai

        key = self.credential.api_key.get_secret_value()
        cached_key = getattr(self, "_cached_api_key", None)
        client = getattr(self, "_cached_genai_client", None)
        if client is None or cached_key != key:
            client = genai.Client(**{"api_key": key, **self.client_kwargs})
            object.__setattr__(self, "_cached_genai_client", client)
            object.__setattr__(self, "_cached_api_key", key)
        return client

    async def _call_api(
        self,
        model_name: str,
        messages: list[Any],
        tools: list[dict] | None = None,
        tool_choice: Any = None,
        **config_kwargs: Any,
    ) -> Any:
        from datetime import datetime

        client = self._get_genai_client()
        formatted_messages = await self.formatter.format(messages)
        low_model = model_name.lower()
        if low_model.startswith(("gemini-3", "gemini-4")):
            formatted_messages = restore_gemini_thought_signatures(formatted_messages)
        config: dict[str, Any] = {**config_kwargs}
        if self.parameters.max_tokens is not None:
            config["max_output_tokens"] = self.parameters.max_tokens
        else:
            config["max_output_tokens"] = 640
        if not low_model.startswith(("gemini-3.5", "gemini-3.6", "gemini-3.7", "gemini-3.8", "gemini-4")):
            if self.parameters.temperature is not None:
                config["temperature"] = self.parameters.temperature
            if self.parameters.top_p is not None:
                config["top_p"] = self.parameters.top_p
        config["thinking_config"] = self._build_thinking_config(model_name)

        fmt_tools, fmt_tool_choice = self._format_tools(tools, tool_choice)
        if fmt_tools is not None:
            config["tools"] = fmt_tools
        if fmt_tool_choice is not None:
            config["tool_config"] = fmt_tool_choice

        kwargs: dict[str, Any] = {
            "model": model_name,
            "contents": formatted_messages,
            "config": config,
        }
        start_datetime = datetime.now()
        if self.stream:
            response = await client.aio.models.generate_content_stream(**kwargs)

            async def _tap_stream(stream_iter: Any) -> Any:
                async for chunk in stream_iter:
                    _record_response_signatures(chunk)
                    yield chunk

            return self._parse_stream_response(start_datetime, _tap_stream(response), client)
        response = await client.aio.models.generate_content(**kwargs)
        _record_response_signatures(response)
        return self._parse_completion_response(start_datetime, response)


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
