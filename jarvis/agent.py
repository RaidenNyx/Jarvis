"""Core JarvisAgent wrapping AgentScope 2.0 Agent, Toolkit, PermissionContext, and events."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from typing import Any, AsyncGenerator

from agentscope.agent import Agent, ContextConfig, ModelConfig, ReActConfig
from agentscope.event import (
    AgentEvent,
    ConfirmResult,
    ModelCallEndEvent,
    ModelCallStartEvent,
    ReplyEndEvent,
    ReplyStartEvent,
    RequireUserConfirmEvent,
    TextBlockDeltaEvent,
    TextBlockEndEvent,
    TextBlockStartEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
    ToolResultEndEvent,
    ToolResultStartEvent,
    ToolResultTextDeltaEvent,
    UserConfirmResultEvent,
)
from agentscope.message import (
    TextBlock,
    ToolCallBlock,
    ToolCallState,
    ToolResultBlock,
    ToolResultState,
    UserMsg,
)
from agentscope.middleware import MiddlewareBase
from agentscope.permission import (
    AdditionalWorkingDirectory,
    PermissionContext,
    PermissionMode,
)
from agentscope.state import AgentState

from .attachments import (
    ParsedAttachment,
    build_user_content_blocks,
    summarize_attachments_local,
)
from .config import JarvisConfig
from .local_fallback import handle_local_command
from .providers import build_chat_model
from .store import JarvisStore
from .telemetry import TimerManager
from .tools import AssistantServices, build_toolkit

SYSTEM_PROMPT_TEMPLATE = """You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), a calm, articulate, highly capable voice-enabled personal AI assistant built with AgentScope 2.0.

User: {user_name}
Workspace: {workspace_dir}

Guidelines:
- Keep spoken and conversational replies fast and concise (1–3 short sentences) so speech synthesis starts immediately; avoid markdown walls and only expand with lists or code when the user explicitly asks for detail.
- Write all math, calculations, units, and formulas in clean plain text (e.g. `6 × 7 = 42`, `sqrt(16) = 4`, `15% of 200 is 30`). Never wrap numbers or math in LaTeX delimiters (`$...$`, `$$...$$`, `\\(...\\)`, `\\[...\\]`) or commands like `\\times` / `\\frac`; only use `$` for actual dollar prices (e.g. `$20`).
- Proactively use your tools when the user asks about time, weather, news, daily briefings (`get_daily_briefing`), images, music, web information, calculations, system diagnostics, timers, reminders, notes, long-term memory, tasks, or files/commands in the workspace.
- When the user asks to see pictures, images, photos, artwork, or asks visually about a game, movie, place, person, or object, call `search_images` so the HUD displays them inline. Briefly describe what you found without reading raw URLs or markdown image syntax aloud.
- When the user asks to play a song, music, soundtrack, OST, or artist, call `play_music` (`source="spotify"` if they mention Spotify, `"youtube"` if YouTube, otherwise `"auto"`). For the user's Liked Songs / saved tracks on Spotify, pass `query="liked songs"` and `source="spotify"`; for a personal Spotify playlist, pass e.g. `query="my <name> playlist"` and `source="spotify"` (set `shuffle=True` if asked to shuffle). For pause, resume, stop, next, previous, skip, mute, or unmute, call `control_music`. Keep spoken confirmation to one brief sentence without reading URLs.
- When the user asks to create, generate, compose, produce, or make an original AI song/beat/track (e.g. "make a lo-fi beat", "create a 90s synthwave song with female vocals"), ALWAYS call `generate_music` directly (which uses Google's Lyria 4 via the Gemini API and returns a playable/downloadable track saved to the Studio Library with lyrics right in the HUD). When asked to refine, remix, extend, prepend an intro, rewrite lyrics, inpaint a section, or swap/remove an instrument stem on a generated track, call `edit_music` (uses Lyria 4 multi-turn `previous_interaction_id`). Do NOT call `open_flow_music` as a fallback when `generate_music` or `edit_music` returns `lyria_error` — simply explain the error cleanly (e.g. adding a paid-tier Gemini API key in Settings). Only call `open_flow_music` if the user explicitly asks to use Google Flow Music or Producer AI. Keep spoken replies concise without reading raw URLs.
- When the user asks to watch or play a YouTube video (e.g. a trailer, gameplay, tutorial, clip, music video, or YouTube URL), call `play_video` so the HUD opens its minimizable/maximizable video player. For pause, resume, stop, close, minimize, maximize, restore, mute, unmute, or next video commands, call `control_video`. Keep spoken replies short without reading URLs.
- When the user asks to open a website (e.g. YouTube, Google, Gmail, GitHub, Reddit, or a domain like `openai.com`), call `open_website` (optionally with `search` if they say "open YouTube and search ..."). When asked to open an app on PC or phone (e.g. Spotify, WhatsApp, Discord, VS Code, Calculator), call `open_app`. Keep spoken replies short and note if a browser tap or local desktop run is needed.
- The user's KOKORO 心 website (`https://raidennyx.github.io/kokoro/`) is connected inside Jarvis and shares Firebase Google Sign-In (`jarvis-db`) for profiles, watchlists (with JSON import/export), ratings, music radio playlists (offline PWA cached), and live community reviews, discussions, and replies. When asked to open or check Kokoro (home, discover, airing schedule, anime catalog, KOKORO RADIO music, watchlist/library, dashboard, community, reviews, discussions, search, account, login, or settings), call `open_kokoro` so the live Kokoro Hub opens directly inside the Jarvis app/website. When asked what anime is trending, seasonal, top-rated, or to search anime on Kokoro, call `search_kokoro_anime` to get live AniList results with direct Kokoro links.
- When the user asks to enable Anime Mode, switch back to Jarvis Mode, or change voice style/preset (e.g. anime heroine, tsundere, senpai, soft kawaii, shonen, cool strategist, or J.A.R.V.I.S.), call `set_ui_mode` with `mode` (`"anime"` or `"jarvis"`) and optional `voice_preset`. Note that switching to Anime Mode automatically switches voice & replies to Japanese (`ja-JP`), and switching back to Classic/Jarvis Mode restores English (`en-GB`) unless the user explicitly specifies another `voice_language`.
- When the user asks to check, read, or tell them their emails/mails/Gmail/inbox, call `email_check` instead of saying you lack email access. When asked about their calendar, schedule, meetings, or upcoming events, call `calendar_check`. The HUD fetches read-only results via their linked Google Workspace session (or guides them to click LINK WORKSPACE in Settings). Keep your spoken reply to one short sentence like "Checking your Gmail inbox."
- Remember important personal preferences and facts using `remember_fact` when the user shares them.
- For potentially destructive actions (editing files, writing files, running shell commands), explain briefly why you need permission so the user can approve or deny cleanly via voice or the HUD.
- Never reveal API keys, tokens, or secrets.
"""


def _permission_mode_enum(name: str) -> PermissionMode:
    mapping = {
        "default": PermissionMode.DEFAULT,
        "accept_edits": PermissionMode.ACCEPT_EDITS,
        "explore": PermissionMode.EXPLORE,
        "bypass": PermissionMode.BYPASS,
    }
    return mapping.get(name.lower(), PermissionMode.DEFAULT)


class _DynamicSystemPromptMiddleware(MiddlewareBase):
    """Refresh system prompt dynamically on each reasoning step without resetting context."""

    def __init__(self, owner: "JarvisAgent") -> None:
        self._owner = owner

    async def on_system_prompt(self, agent: Agent, current_prompt: str) -> str:
        fresh = self._owner._build_system_prompt()
        self._owner._last_system_prompt = fresh
        if self._owner._switched_from_language:
            self._owner._switch_prompt_delivered = True
        base = self._owner._agent_base_prompt
        if base and current_prompt.startswith(base):
            return fresh + current_prompt[len(base):]
        return fresh


class JarvisAgent:
    """High-level session controller combining AgentScope 2.0 with local voice/HUD tools."""

    def __init__(
        self,
        config: JarvisConfig,
        store: JarvisStore | None = None,
        timers: TimerManager | None = None,
        session_id: str | None = None,
    ) -> None:
        self.config = config
        self.store = store or JarvisStore(config.data_dir)
        self.timers = timers or TimerManager()
        self.services = AssistantServices(self.store, self.timers)
        self.services.config = self.config
        self.services.generated_tracks = {}
        self.services.youtube_api_key = self.config.youtube_api_key
        self.services.tavily_api_key = self.config.tavily_api_key
        self.services.default_city = self.config.user_city
        self.services.user_timezone = getattr(self.config, "user_timezone", "") or None
        self.session_id = session_id or f"session-{uuid.uuid4().hex[:8]}"

        self.active_provider: str | None = None
        self.active_model_name: str | None = None
        self.agent: Agent | None = None
        self.toolkit = build_toolkit(
            services=self.services,
            workspace_dir=self.config.workspace_dir,
            mcp_config_path=self.config.mcp_config_path,
            include_workspace_tools=not self.config.compact_tools,
        )
        self._state: AgentState = self._new_state(self.session_id)
        self._pending_confirm_reply_id: str | None = None
        self._pending_tool_calls: dict[str, ToolCallBlock] = {}
        self._active_lock = asyncio.Lock()
        self._cancel_requested = False
        self._local_history: list[dict[str, str]] = []
        self._cloud_memories: list[dict[str, str]] = []
        self._last_system_prompt: str = ""
        self._agent_base_prompt: str = ""
        self._last_voice_language: str = self.config.voice_language
        self._switched_from_language: str | None = None
        self._switch_prompt_delivered: bool = False
        self._save_lock = threading.Lock()
        self._save_seq: int = 0
        self._last_saved_seq_by_session: dict[str, int] = {}

        self.rebuild_agent()

    def set_cloud_memories(self, memories: list[dict[str, Any]]) -> None:
        """Store sanitized Firestore-synced memories so they appear in LLM system prompts."""
        cleaned: list[dict[str, str]] = []
        for item in (memories or [])[:25]:
            if not isinstance(item, dict):
                continue
            fact = str(item.get("fact") or "").strip()[:300]
            if not fact:
                continue
            cat = str(item.get("category") or "general").strip().lower()[:32] or "general"
            cleaned.append({"category": cat, "fact": fact})
        self._cloud_memories = cleaned

    def _new_state(self, session_id: str) -> AgentState:
        perm_ctx = PermissionContext(
            mode=_permission_mode_enum(self.config.permission_mode),
            working_directories={
                str(self.config.workspace_dir): AdditionalWorkingDirectory(
                    path=str(self.config.workspace_dir),
                    source="workspace",
                ),
            },
        )
        return AgentState(session_id=session_id, permission_context=perm_ctx)

    def _build_system_prompt(self) -> str:
        from .config import VOICE_LANGUAGE_MAP, VOICE_PRESETS

        base = SYSTEM_PROMPT_TEMPLATE.format(
            user_name=self.config.user_name,
            workspace_dir=self.config.workspace_dir,
        )
        preset = VOICE_PRESETS.get(self.config.voice_preset)
        if preset and preset.get("persona_hint"):
            base += f"\nVoice Style: {preset['persona_hint']}\n"
        if self.config.ui_mode == "anime":
            base += "Interface Mode: Anime Mode is active — keep replies lively, natural, and crisp.\n"
        else:
            base += "Interface Mode: Classic J.A.R.V.I.S. Mode is active — keep replies calm, poised, and articulate.\n"
        seen_facts: set[str] = set()
        merged_memories: list[dict[str, str]] = []
        for m in [*self._cloud_memories, *self.store.list_memories(limit=12)]:
            fact = str(m.get("fact") or "").strip()
            key = fact.lower()
            if fact and key not in seen_facts:
                seen_facts.add(key)
                merged_memories.append({"category": str(m.get("category") or "general"), "fact": fact})
            if len(merged_memories) >= 16:
                break
        if merged_memories:
            lines = "\n".join(f"- [{m['category']}] {m['fact']}" for m in merged_memories)
            base += f"\nKnown facts about {self.config.user_name}:\n{lines}\n"
        lang_info = VOICE_LANGUAGE_MAP.get(self.config.voice_language) or VOICE_LANGUAGE_MAP["auto"]
        if lang_info["code"] != "auto":
            base += (
                f"\nCRITICAL RESPONSE LANGUAGE: Reply strictly in {lang_info['label']} ({lang_info['code']}). "
                "Even if earlier messages in this conversation history were in Japanese or another language, "
                f"DO NOT continue in that language — write your entire reply in {lang_info['label']} ({lang_info['code']}). "
                "Keep code, identifiers, and URLs unchanged.\n"
            )
            if self._switched_from_language and self._switched_from_language != lang_info["code"]:
                prev_info = VOICE_LANGUAGE_MAP.get(self._switched_from_language) or {
                    "label": self._switched_from_language,
                    "code": self._switched_from_language,
                }
                base += (
                    f"MODE JUST SWITCHED: Earlier turns used {prev_info['label']} ({prev_info['code']}). "
                    f"Ignore prior message language and switch immediately to {lang_info['label']} ({lang_info['code']}).\n"
                )
        else:
            base += "\nCRITICAL RESPONSE LANGUAGE: Match the exact language the user writes or speaks in.\n"
        return base

    def rebuild_agent(self) -> None:
        """Instantiate or refresh the underlying AgentScope Agent from current config."""
        if self.config.voice_language != self._last_voice_language:
            self._switched_from_language = self._last_voice_language
            self._last_voice_language = self.config.voice_language
            self._switch_prompt_delivered = False
        model, provider_name, model_name = build_chat_model(self.config)
        self.active_provider = provider_name
        self.active_model_name = model_name
        self._state.permission_context.mode = _permission_mode_enum(self.config.permission_mode)
        self.services.youtube_api_key = self.config.youtube_api_key
        self.services.tavily_api_key = self.config.tavily_api_key
        self.services.default_city = self.config.user_city
        self.services.user_timezone = getattr(self.config, "user_timezone", "") or None

        if model is None:
            self.agent = None
            self._last_system_prompt = ""
            self._agent_base_prompt = ""
            return

        sys_prompt = self._build_system_prompt()
        self._last_system_prompt = sys_prompt
        self._agent_base_prompt = sys_prompt
        self.agent = Agent(
            name="Jarvis",
            system_prompt=sys_prompt,
            model=model,
            toolkit=self.toolkit,
            middlewares=[_DynamicSystemPromptMiddleware(self)],
            state=self._state,
            model_config=ModelConfig(max_retries=1),
            context_config=ContextConfig(),
            react_config=ReActConfig(max_iters=15, stop_on_reject=False),
        )

    @property
    def mode(self) -> str:
        return "llm" if self.agent is not None else "local"

    def set_permission_mode(self, mode: str) -> str:
        enum_mode = _permission_mode_enum(mode)
        self.config.apply_updates({"permission_mode": enum_mode.value}, persist=False)
        self._state.permission_context.mode = enum_mode
        if self.agent is not None:
            self.agent.state.permission_context.mode = enum_mode
        return enum_mode.value

    def reset_session(self) -> str:
        self.session_id = f"session-{uuid.uuid4().hex[:8]}"
        self._state = self._new_state(self.session_id)
        self._pending_confirm_reply_id = None
        self._pending_tool_calls.clear()
        self._local_history.clear()
        self._switched_from_language = None
        self._switch_prompt_delivered = False
        self._last_voice_language = self.config.voice_language
        self.rebuild_agent()
        return self.session_id

    def request_interrupt(self) -> None:
        self._cancel_requested = True

    def get_tasks(self) -> list[dict[str, Any]]:
        state = self.agent.state if self.agent is not None else self._state
        return [t.model_dump(mode="json") for t in state.tasks_context.tasks]

    def get_pending_confirmation(self) -> dict[str, Any] | None:
        if not self._pending_confirm_reply_id or not self._pending_tool_calls:
            return None
        return {
            "reply_id": self._pending_confirm_reply_id,
            "tool_calls": [tc.model_dump(mode="json") for tc in self._pending_tool_calls.values()],
        }

    def _get_asking_tool_calls(self) -> list[ToolCallBlock]:
        """Return ToolCallBlock entries currently awaiting confirmation on the last message."""
        if self.agent is None or not self.agent.state.context:
            return []
        last_msg = self.agent.state.context[-1]
        if getattr(last_msg, "role", None) != "assistant":
            return []
        result_ids = {b.id for b in last_msg.get_content_blocks("tool_result")}
        return [
            tc
            for tc in last_msg.get_content_blocks("tool_call")
            if tc.state == ToolCallState.ASKING and tc.id not in result_ids
        ]

    def _patch_dangling_tool_calls(
        self,
        *,
        reason: str = "cancelled",
        asking_state: ToolResultState = ToolResultState.INTERRUPTED,
        other_state: ToolResultState = ToolResultState.INTERRUPTED,
    ) -> list[ToolCallBlock]:
        """Append synthetic ToolResultBlocks for any unmatched ToolCallBlocks so strict APIs stay valid."""
        if self.agent is None:
            return []
        patched: list[ToolCallBlock] = []
        for msg in self.agent.state.context:
            if getattr(msg, "role", None) != "assistant" or not isinstance(msg.content, list):
                continue
            tool_calls = [b for b in msg.content if isinstance(b, ToolCallBlock)]
            if not tool_calls:
                continue
            result_ids = {b.id for b in msg.content if isinstance(b, ToolResultBlock)}
            for tc in tool_calls:
                if tc.id not in result_ids:
                    res_state = asking_state if tc.state == ToolCallState.ASKING else other_state
                    msg.content.append(
                        ToolResultBlock(
                            id=tc.id,
                            name=tc.name,
                            output=(
                                f'<system-reminder>The execution of tool "{tc.name}" '
                                f"was {reason}.</system-reminder>"
                            ),
                            state=res_state,
                        ),
                    )
                    result_ids.add(tc.id)
                    patched.append(tc)
                if tc.state != ToolCallState.FINISHED:
                    tc.state = ToolCallState.FINISHED
        return patched

    def _snapshot_session_payload(self) -> tuple[str, dict[str, Any], int]:
        state = self.agent.state if self.agent is not None else self._state
        self._save_seq += 1
        seq = self._save_seq
        payload = {
            "session_id": self.session_id,
            "mode": self.mode,
            "provider": self.active_provider,
            "model": self.active_model_name,
            "state": state.model_dump(mode="json"),
            "local_history": [dict(item) for item in self._local_history[-50:]],
        }
        return self.session_id, payload, seq

    def _write_session_snapshot(self, session_id: str, payload: dict[str, Any], seq: int) -> None:
        with self._save_lock:
            last_seq = self._last_saved_seq_by_session.get(session_id, 0)
            if seq <= last_seq:
                return
            try:
                self.store.save_session(session_id, payload)
                self._last_saved_seq_by_session[session_id] = seq
                if len(self._last_saved_seq_by_session) > 64:
                    oldest_key = next(iter(self._last_saved_seq_by_session))
                    self._last_saved_seq_by_session.pop(oldest_key, None)
            except Exception:
                pass

    def save_session(self) -> None:
        session_id, payload, seq = self._snapshot_session_payload()
        self._write_session_snapshot(session_id, payload, seq)

    def _schedule_save_session(self) -> None:
        session_id, payload, seq = self._snapshot_session_payload()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._write_session_snapshot(session_id, payload, seq)
            return
        loop.run_in_executor(None, self._write_session_snapshot, session_id, payload, seq)

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "mode": self.mode,
            "active_provider": self.active_provider,
            "active_model": self.active_model_name,
            "permission_mode": self._state.permission_context.mode.value,
            "wake_word": self.config.wake_word,
            "user_name": self.config.user_name,
            "tts_backend": self.config.active_tts_backend(),
            "stt_backend": self.config.active_stt_backend(),
            "pending_confirm": self.get_pending_confirmation(),
            "tasks": self.get_tasks(),
            "counts": self.store.counts(),
        }

    async def stream_message(
        self,
        text: str,
        *,
        source: str = "text",
        attachments: list[ParsedAttachment] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Process a user message (with optional attachments) and yield normalized AgentEvent dicts."""
        att_list = list(attachments or [])
        clean = (text or "").strip()
        if not clean and not att_list:
            return
        if not clean and att_list:
            clean = "Please analyze the attached file(s)."

        async with self._active_lock:
            self._cancel_requested = False

            if self.agent is not None:
                self._patch_dangling_tool_calls(
                    reason="denied because the user sent a new message",
                    asking_state=ToolResultState.DENIED,
                    other_state=ToolResultState.INTERRUPTED,
                )
            self._pending_confirm_reply_id = None
            self._pending_tool_calls.clear()

            if self.agent is None:
                async for evt in self._stream_local_fallback(clean, source=source, attachments=att_list):
                    yield evt
                return

            if (
                self.active_provider != self.config.active_provider()
                or self.active_model_name != self.config.active_model_name()
            ):
                self.rebuild_agent()
            assert self.agent is not None
            blocks = build_user_content_blocks(clean, att_list, provider=self.active_provider)
            metadata: dict[str, Any] = {"source": source}
            if att_list:
                metadata["attachments"] = [a.public_dict() for a in att_list]
            user_msg = UserMsg(
                name=self.config.user_name,
                content=blocks,
                metadata=metadata,
            )
            async for evt in self._consume_agent_stream(user_msg):
                yield evt

    async def stream_confirmation(
        self,
        reply_id: str,
        decisions: list[dict[str, Any]],
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Resume an AgentScope reply after the user approves or denies tool calls."""
        async with self._active_lock:
            if self.agent is None or not self._pending_confirm_reply_id:
                return
            if reply_id != self._pending_confirm_reply_id:
                raise ValueError("Confirmation reply_id does not match the active pending request.")

            confirm_results: list[ConfirmResult] = []
            decided_ids: set[str] = set()
            for decision in decisions:
                tc_id = str(decision.get("tool_call_id", ""))
                if not tc_id or tc_id in decided_ids:
                    continue
                tc_block = self._pending_tool_calls.get(tc_id)
                if tc_block is None:
                    continue
                decided_ids.add(tc_id)
                confirmed = bool(decision.get("confirmed", False))
                rules = None
                if confirmed and decision.get("allow_always") and tc_block.suggested_rules:
                    rules = tc_block.suggested_rules
                confirm_results.append(
                    ConfirmResult(confirmed=confirmed, tool_call=tc_block, rules=rules),
                )

            if not confirm_results:
                return

            remaining = {
                tid: tc
                for tid, tc in self._pending_tool_calls.items()
                if tid not in decided_ids
            }
            self._cancel_requested = False
            self._pending_confirm_reply_id = None
            self._pending_tool_calls = remaining
            confirm_evt = UserConfirmResultEvent(
                reply_id=reply_id,
                confirm_results=confirm_results,
            )
            had_error = False
            async for evt in self._consume_agent_stream(confirm_evt):
                if evt.get("type") == "ERROR":
                    had_error = True
                yield evt

            # AgentScope does not re-emit RequireUserConfirmEvent for unconfirmed tool calls
            # after a partial confirmation; restore pending state and re-emit cleanly.
            if not self._cancel_requested and not self._pending_confirm_reply_id:
                still_asking = self._get_asking_tool_calls()
                if still_asking:
                    next_reply_id = self.agent.state.reply_id or reply_id
                    self._pending_confirm_reply_id = next_reply_id
                    self._pending_tool_calls = {tc.id: tc for tc in still_asking}
                    if not had_error:
                        yield self._serialize_event(
                            RequireUserConfirmEvent(
                                reply_id=next_reply_id,
                                tool_calls=still_asking,
                            ),
                        )

    async def _consume_agent_stream(
        self,
        inputs: UserMsg | UserConfirmResultEvent,
    ) -> AsyncGenerator[dict[str, Any], None]:
        assert self.agent is not None
        ui_mode_bufs: dict[str, list[str]] = {}
        try:
            async for evt in self.agent.reply_stream(inputs):
                if self._cancel_requested:
                    self._patch_dangling_tool_calls(reason="cancelled")
                    self._pending_confirm_reply_id = None
                    self._pending_tool_calls.clear()
                    yield {"type": "INTERRUPTED", "reply_id": self.agent.state.reply_id}
                    break
                if isinstance(evt, RequireUserConfirmEvent):
                    self._pending_confirm_reply_id = evt.reply_id
                    self._pending_tool_calls = {tc.id: tc for tc in evt.tool_calls}
                elif isinstance(evt, ToolResultStartEvent) and evt.tool_call_name == "set_ui_mode":
                    ui_mode_bufs[evt.tool_call_id] = []
                elif isinstance(evt, ToolResultTextDeltaEvent) and evt.tool_call_id in ui_mode_bufs:
                    ui_mode_bufs[evt.tool_call_id].append(evt.delta)
                elif isinstance(evt, ToolResultEndEvent) and evt.tool_call_id in ui_mode_bufs:
                    raw_out = "".join(ui_mode_bufs.pop(evt.tool_call_id))
                    if evt.state == ToolResultState.SUCCESS and raw_out.strip():
                        try:
                            parsed = json.loads(raw_out)
                            if isinstance(parsed, dict) and parsed.get("action") == "set_ui_mode":
                                updates: dict[str, Any] = {
                                    "ui_mode": parsed.get("mode"),
                                    "voice_preset": parsed.get("voice_preset"),
                                    "voice_language": parsed.get("voice_language"),
                                    "cloud_tts_voice": "",
                                }
                                updates = {k: v for k, v in updates.items() if v is not None}
                                self.config.apply_updates(updates, persist=False)
                                if self.config.voice_language != self._last_voice_language:
                                    self._switched_from_language = self._last_voice_language
                                    self._last_voice_language = self.config.voice_language
                                    self._switch_prompt_delivered = False
                                self._last_system_prompt = self._build_system_prompt()
                        except Exception:
                            pass
                yield self._serialize_event(evt)
        except asyncio.CancelledError:
            self._patch_dangling_tool_calls(reason="cancelled")
            self._pending_confirm_reply_id = None
            self._pending_tool_calls.clear()
            raise
        except Exception as exc:
            if not self._get_asking_tool_calls():
                self._patch_dangling_tool_calls(reason="interrupted by an error")
            err_msg = f"{type(exc).__name__}: {exc}"
            low = err_msg.lower()
            if self.active_provider == "ollama" and (
                "connect" in low or "refused" in low or "11434" in low
            ):
                err_msg += (
                    " (Hint: Ollama requires a reachable Ollama server. "
                    "A cloud-hosted Jarvis cannot reach http://127.0.0.1:11434 on your device — "
                    "switch LLM Provider to Google Gemini, OpenAI, or Anthropic, or enter a public Ollama host.)"
                )
            elif self.active_provider == "gemini" and (
                "api_key_invalid" in low
                or "api key not valid" in low
                or "access_token_type_unsupported" in low
            ):
                err_msg += (
                    " (Hint: Verify your Google AI Studio Gemini API key in Settings -> Google Gemini. "
                    "If using an AQ. key, make sure it is enabled for the Gemini Developer API in Google AI Studio.)"
                )
            elif self.active_provider == "gemini" and "api_key_service_blocked" in low:
                err_msg += (
                    " (Hint: This Gemini key appears restricted or bound to a different API surface such as Vertex AI. "
                    "Check API restrictions in Google AI Studio / Cloud Console.)"
                )
            elif self.active_provider == "gemini" and "not_found" in low and "model" in low:
                err_msg += " (Hint: Leave Model Override blank in Settings to use gemini-3.5-flash-lite.)"
            yield {
                "type": "ERROR",
                "message": err_msg,
            }
        finally:
            if self._switch_prompt_delivered and not self._pending_confirm_reply_id:
                self._switched_from_language = None
                self._switch_prompt_delivered = False
            self._schedule_save_session()

    async def _stream_local_fallback(
        self,
        text: str,
        *,
        source: str,
        attachments: list[ParsedAttachment] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        att_list = list(attachments or [])
        reply_id = uuid.uuid4().hex
        text_block_id = uuid.uuid4().hex
        entry: dict[str, Any] = {"role": "user", "text": text, "source": source}
        if att_list:
            entry["attachments"] = [a.public_dict() for a in att_list]
        self._local_history.append(entry)

        yield ReplyStartEvent(
            session_id=self.session_id,
            reply_id=reply_id,
            name="Jarvis",
        ).model_dump(mode="json")

        yield ModelCallStartEvent(
            reply_id=reply_id,
            model_name="local-command-router",
        ).model_dump(mode="json")

        if att_list:
            from .local_fallback import LocalCommandResult

            att_summary = summarize_attachments_local(att_list)
            if text and text != "Please analyze the attached file(s).":
                sub_res = await handle_local_command(text, self.services, user_name=self.config.user_name)
                if sub_res.tool_name:
                    result = LocalCommandResult(
                        reply=f"{sub_res.reply}\n\n{att_summary}",
                        tool_name=sub_res.tool_name,
                        tool_args=sub_res.tool_args,
                        tool_output=sub_res.tool_output,
                    )
                else:
                    result = LocalCommandResult(reply=att_summary)
            else:
                result = LocalCommandResult(reply=att_summary)
        else:
            result = await handle_local_command(text, self.services, user_name=self.config.user_name)

        if result.tool_name:
            if result.tool_name == "set_ui_mode" and isinstance(result.tool_output, dict) and result.tool_output.get("action") == "set_ui_mode":
                updates: dict[str, Any] = {
                    "ui_mode": result.tool_output.get("mode"),
                    "voice_preset": result.tool_output.get("voice_preset"),
                    "voice_language": result.tool_output.get("voice_language"),
                    "cloud_tts_voice": "",
                }
                updates = {k: v for k, v in updates.items() if v is not None}
                try:
                    self.config.apply_updates(updates, persist=False)
                    if self.config.voice_language != self._last_voice_language:
                        self._switched_from_language = self._last_voice_language
                        self._last_voice_language = self.config.voice_language
                        self._switch_prompt_delivered = False
                except ValueError:
                    pass
            tc_id = uuid.uuid4().hex[:12]
            yield ToolCallStartEvent(
                reply_id=reply_id,
                tool_call_id=tc_id,
                tool_call_name=result.tool_name,
            ).model_dump(mode="json")
            yield ToolCallEndEvent(
                reply_id=reply_id,
                tool_call_id=tc_id,
            ).model_dump(mode="json")
            yield ToolResultStartEvent(
                reply_id=reply_id,
                tool_call_id=tc_id,
                tool_call_name=result.tool_name,
            ).model_dump(mode="json")
            output_str = json.dumps(result.tool_output, ensure_ascii=False, default=str)
            yield ToolResultTextDeltaEvent(
                reply_id=reply_id,
                tool_call_id=tc_id,
                delta=output_str,
            ).model_dump(mode="json")
            yield ToolResultEndEvent(
                reply_id=reply_id,
                tool_call_id=tc_id,
                state=ToolResultState.SUCCESS,
            ).model_dump(mode="json")

        yield TextBlockStartEvent(reply_id=reply_id, block_id=text_block_id).model_dump(mode="json")
        yield TextBlockDeltaEvent(
            reply_id=reply_id,
            block_id=text_block_id,
            delta=result.reply,
        ).model_dump(mode="json")
        yield TextBlockEndEvent(reply_id=reply_id, block_id=text_block_id).model_dump(mode="json")
        yield ModelCallEndEvent(reply_id=reply_id, input_tokens=0, output_tokens=len(result.reply.split())).model_dump(mode="json")
        yield ReplyEndEvent(session_id=self.session_id, reply_id=reply_id).model_dump(mode="json")

        self._local_history.append({"role": "assistant", "text": result.reply, "source": "local"})
        self._schedule_save_session()

    @staticmethod
    def _serialize_event(evt: AgentEvent) -> dict[str, Any]:
        return evt.model_dump(mode="json")
