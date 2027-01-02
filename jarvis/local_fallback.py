"""Offline Local Command Mode router when no LLM API key is configured.

Allows users to test voice commands, wake words, HUD reactivity, timers,
reminders, notes, persistent memory, math, weather, search, and live system
telemetry immediately out of the box without configuring an external LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .tools import AssistantServices


@dataclass
class LocalCommandResult:
    """Structured output from handling a command locally without an LLM."""

    reply: str
    tool_name: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    tool_output: Any = None


_DURATION_UNIT_RE = re.compile(
    r"(\d+)\s*(hour|hours|hr|hrs|h|minute|minutes|min|mins|m|second|seconds|sec|secs|s)\b",
    re.I,
)
_PURE_DURATION_RE = re.compile(
    r"^(?:in\s+)?"
    r"(?:\d+\s*(?:hour|hours|hr|hrs|h|minute|minutes|min|mins|m|second|seconds|sec|secs|s)(?:\s*,?\s*(?:and\s+)?|\s+))*"
    r"\d+\s*(?:hour|hours|hr|hrs|h|minute|minutes|min|mins|m|second|seconds|sec|secs|s)$",
    re.I,
)
_NON_CITY_WORDS = {
    "morning",
    "the morning",
    "afternoon",
    "the afternoon",
    "evening",
    "the evening",
    "night",
    "tonight",
    "today",
    "tomorrow",
    "yesterday",
    "now",
    "me",
    "us",
    "week",
    "the week",
    "weekend",
    "the weekend",
    "day",
    "the day",
    "outside",
    "report",
    "forecast",
}


def _format_timer_label(candidate: str) -> str:
    clean = candidate.strip()
    if not clean:
        return "Timer"
    # Preserve mixed/numeric labels like "10m run", capitalize plain lowercase phrases like "mom" -> "Mom".
    if clean.islower() and clean[0].isalpha():
        return clean[0].upper() + clean[1:]
    return clean


def _extract_city(raw_city: str) -> str:
    cand = raw_city.strip().rstrip("?!.,。？").strip()
    cand = re.sub(r"\s+(?:today|tomorrow|tonight|now|please)$", "", cand, flags=re.I).strip()
    if not cand or any(ch.isdigit() for ch in cand):
        return ""
    if cand.lower() in _NON_CITY_WORDS:
        return ""
    return cand


def _parse_duration_seconds(text: str) -> tuple[int, str] | None:
    clean = (text or "").strip().rstrip("?!.,。？").strip()
    dur_text = clean
    label = "Timer"

    # Extract explicit named label first so digits/units inside the label (e.g. "called 10m run") don't alter duration.
    named_match = re.search(r"\b(?:called|named|labeled|labelled)\s+(.{1,40})$", dur_text, re.I)
    if named_match:
        cand = named_match.group(1).strip().rstrip("?!.,")
        if cand:
            label = _format_timer_label(cand)
        dur_text = dur_text[: named_match.start()].strip()
    else:
        for_match = re.search(r"\bfor\s+((?:(?!\bfor\b).){1,40})$", dur_text, re.I)
        if for_match:
            cand = for_match.group(1).strip().rstrip("?!.,")
            prefix = dur_text[: for_match.start()].strip()
            if cand and not _PURE_DURATION_RE.fullmatch(cand) and _DURATION_UNIT_RE.search(prefix):
                label = _format_timer_label(cand)
                dur_text = prefix

    matches = list(_DURATION_UNIT_RE.finditer(dur_text))
    if not matches:
        return None
    total = 0
    for m in matches:
        val = int(m.group(1))
        unit = m.group(2).lower()
        if unit.startswith("h"):
            total += val * 3600
        elif unit.startswith("m"):
            total += val * 60
        else:
            total += val
    return (total, label) if total > 0 else None


async def handle_local_command(
    text: str,
    services: AssistantServices,
    user_name: str = "Sir",
) -> LocalCommandResult:
    """Route a voice or text utterance to local Jarvis tools without an LLM."""
    raw = (text or "").strip()
    clean_raw = raw.rstrip("?!.,。？").strip()
    low = clean_raw.lower()

    # --- Explicit prefix-anchored commands first so embedded words (timer, recall, news, anime mode) never hijack them ---

    # Reminders creation
    rem_match = re.match(
        r"^(?:remind me to|add (?:a )?reminder(?: to)?|set (?:a )?reminder(?: to)?)\s+(.+)$",
        clean_raw,
        re.I,
    )
    if rem_match:
        body = rem_match.group(1).strip().rstrip("?!.,")
        due_expr = ""
        in_match = re.search(
            r"\b(in\s+(?:\d+\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)(?:\s*(?:and\s+)?\d+\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?))*))\s*$",
            body,
            re.I,
        )
        at_match = re.search(
            r"\b((?:(?:today|tomorrow)\s+)?at\s+\d{1,2}(?::\d{2})?(?:\s*(?:am|pm))?)\s*$",
            body,
            re.I,
        )
        if in_match:
            due_expr = in_match.group(1).strip()
            body = body[: in_match.start()].strip()
        elif at_match:
            due_expr = re.sub(r"^at\s+", "", at_match.group(1).strip(), flags=re.I)
            body = body[: at_match.start()].strip()
        try:
            item = services.add_reminder(text=body, due=due_expr)
        except ValueError as exc:
            return LocalCommandResult(
                reply=str(exc),
                tool_name="add_reminder",
                tool_args={"text": body, "due": due_expr},
                tool_output={"error": str(exc)},
            )
        when = f" due {due_expr}" if due_expr else ""
        return LocalCommandResult(
            reply=f"Reminder saved{when}: {item['text']}.",
            tool_name="add_reminder",
            tool_args={"text": body, "due": due_expr},
            tool_output=item,
        )

    # Memory creation
    mem_match = re.match(r"^(?:remember(?: that)?|memorize)\s+(.+)$", clean_raw, re.I)
    if mem_match:
        fact = mem_match.group(1).strip().rstrip("?!.,")
        try:
            item = services.remember_fact(fact=fact, category="preference" if "prefer" in fact.lower() else "fact")
        except ValueError as exc:
            return LocalCommandResult(
                reply=str(exc),
                tool_name="remember_fact",
                tool_args={"fact": fact},
                tool_output={"error": str(exc)},
            )
        return LocalCommandResult(
            reply=f"Committed to memory: {item['fact']}.",
            tool_name="remember_fact",
            tool_args={"fact": fact},
            tool_output=item,
        )

    # Notes creation
    note_match = re.match(
        r"^(?:save|create|write|take|add)\s+(?:a\s+)?note(?:\s+(?:with(?:\s+the)?\s+content|saying|that|reading))?\s*:?\s+(.+)$|^note\s*:?\s+(.+)$",
        clean_raw,
        re.I,
    )
    if note_match:
        content = (note_match.group(1) or note_match.group(2) or "").strip()
        if content:
            try:
                item = services.add_note(content=content, title=content[:36])
            except ValueError as exc:
                return LocalCommandResult(
                    reply=str(exc),
                    tool_name="add_note",
                    tool_args={"content": content},
                    tool_output={"error": str(exc)},
                )
            return LocalCommandResult(
                reply=f"Note saved: {item['content']}.",
                tool_name="add_note",
                tool_args={"content": content},
                tool_output=item,
            )

    # Image search (zero API key via Wikipedia / Wikimedia Commons)
    img_match = re.match(
        r"^(?:show(?:\s+me)?(?:\s+(?:an?|some))?\s+(?:images?|pictures?|pics?|photos?|artwork|cover)(?:\s+of)?\s+|(?:images?|pictures?|pics?|photos?)\s+of\s+|find\s+(?:an?|some)\s+(?:images?|pictures?|pics?|photos?)\s+of\s+)(.+)$",
        clean_raw,
        re.I,
    )
    if img_match:
        query = img_match.group(1).strip().rstrip("?!.,")
        try:
            res = await services.search_images(query, limit=4)
            imgs = res.get("images") or []
            if not imgs:
                return LocalCommandResult(
                    reply=f"I couldn't find images for '{query}'.",
                    tool_name="search_images",
                    tool_args={"query": query},
                    tool_output=res,
                )
            return LocalCommandResult(
                reply=f"Here are {len(imgs)} image(s) for {query}, {user_name}.",
                tool_name="search_images",
                tool_args={"query": query},
                tool_output=res,
            )
        except Exception as exc:
            return LocalCommandResult(
                reply=f"Image search is currently unavailable ({exc}).",
                tool_name="search_images",
                tool_args={"query": query},
                tool_output={"error": str(exc)},
            )

    # Web search (English + Japanese triggers)
    search_match = re.match(
        r"^(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|find\s+(?:info(?:rmation)?|details|out)\s+(?:about|on)|google)\s+(.+)$",
        clean_raw,
        re.I,
    )
    jp_search_match = re.match(r"^(.+?)\s*(?:を|について)?(?:検索して|調べて|ググって|検索|調査)[。!！?？]?$", clean_raw)
    if search_match or jp_search_match:
        query = (search_match.group(1) if search_match else jp_search_match.group(1)).strip().rstrip("?!.,。？！")
        try:
            res = await services.web_search(query)
            if not res.get("results") and not res.get("answer"):
                return LocalCommandResult(
                    reply=f"No results found for '{query}'. Add a Tavily or LLM API key in Settings for deeper research.",
                    tool_name="web_search",
                    tool_args={"query": query},
                    tool_output=res,
                )
            lines: list[str] = []
            if res.get("answer"):
                lines.append(str(res["answer"]).strip())
            results = res.get("results") or []
            if results:
                if not lines:
                    lines.append(f"Top results for '{query}':")
                for idx, item in enumerate(results[:3], 1):
                    src = f" ({item['source']})" if item.get("source") else ""
                    title = str(item.get("title") or "").strip()
                    snip = str(item.get("snippet") or "").strip()
                    detail = f"{title}: {snip}" if (title and snip and title.lower() not in snip.lower()[:len(title) + 5]) else (snip or title)
                    lines.append(f"{idx}. {detail[:240]}{src}")
            return LocalCommandResult(
                reply="\n".join(lines),
                tool_name="web_search",
                tool_args={"query": query},
                tool_output=res,
            )
        except Exception as exc:
            return LocalCommandResult(
                reply=f"Web search is currently unreachable ({exc}).",
                tool_name="web_search",
                tool_args={"query": query},
                tool_output={"error": str(exc)},
            )

    # Daily / morning briefing
    if re.search(r"\b(morning|daily|today'?s)\s+(?:briefing|summary|digest|update|rundown)\b|\bbrief\s+me\b", low):
        city_m = re.search(r"\b(?:for|in)\s+([^\W\d_][\w\s,.'-]{1,39})$", clean_raw, re.I)
        city = _extract_city(city_m.group(1)) if city_m else ""
        brief = await services.get_daily_briefing(city=city)
        parts = [f"Good day, {user_name}. It is {brief['time']} on {brief['date']}."]
        if brief.get("weather") and not brief["weather"].get("error") and "location" in brief["weather"]:
            w = brief["weather"]
            parts.append(f"In {w['location']}, it's {w['temperature_c']}°C and {w['condition']}.")
        if brief.get("headlines"):
            top = "; ".join(h["title"] for h in brief["headlines"][:3])
            parts.append(f"Top headlines: {top}.")
        if brief.get("pending_reminders"):
            parts.append(f"You have {len(brief['pending_reminders'])} pending reminder(s).")
        if brief.get("active_timers"):
            parts.append(f"{len(brief['active_timers'])} active timer(s) running.")
        return LocalCommandResult(
            reply=" ".join(parts),
            tool_name="get_daily_briefing",
            tool_args={"city": city},
            tool_output=brief,
        )

    # Greetings / identity
    if re.fullmatch(r"(hi|hello|hey|good morning|good afternoon|good evening|yo|status report|wake up)(?:\s+jarvis)?", low):
        stats = services.get_system_stats()
        return LocalCommandResult(
            reply=(
                f"At your service, {user_name}. All core subsystems are online. "
                f"CPU is at {stats['cpu_percent']}%, memory at {stats['memory_percent']}%, "
                f"and I'm currently running in Local Command Mode. "
                "Ask for time, weather, diagnostics, timers, reminders, notes, math, or add an API key in Settings for full AI reasoning."
            ),
            tool_name="get_system_stats",
            tool_output=stats,
        )

    if re.fullmatch(r"(?:help|commands|what can you do|capabilities|jarvis help|show commands|list commands)", low):
        return LocalCommandResult(
            reply=(
                "I'm currently in Local Command Mode. You can ask me: "
                "'what time is it', 'system diagnostics', 'weather in Tokyo', "
                "'anime mode' or 'jarvis mode', "
                "'calculate sqrt(144) + 18 * 2', 'set a 5 minute timer', "
                "'remind me to review PRs in 20 minutes', 'list reminders', "
                "'remember I prefer dark roast coffee', 'what do you remember', "
                "'note buy USB-C cable', or 'search AgentScope 2.0'. "
                "Open Settings to connect OpenAI, Anthropic, Gemini, DashScope, DeepSeek, or Ollama for full autonomous tool use."
            ),
        )

    # UI Mode / Anime Mode switching
    if (
        re.search(
            r"\b(turn off anime|disable anime|exit anime|leave anime|anime mode off|switch to jarvis|jarvis mode|classic mode|normal mode)\b",
            low,
        )
        or any(
            jp in low
            for jp in (
                "クラシックモード",
                "ジャービスモード",
                "通常モード",
                "アニメモードオフ",
                "アニメモード終了",
                "英語に戻",
                "元のモード",
            )
        )
    ):
        result = services.set_ui_mode("jarvis", voice_preset="jarvis", voice_language="en-GB")
        return LocalCommandResult(
            reply=f"Restoring classic J.A.R.V.I.S. HUD and English voice, {user_name}.",
            tool_name="set_ui_mode",
            tool_output=result,
        )

    if (
        re.search(
            r"\b(switch to anime|enable anime|turn on anime|activate anime|anime mode on|anime theme|anime mode)\b",
            low,
        )
        or any(jp in low for jp in ("アニメモード", "アニメテーマ", "アニメにして"))
    ):
        preset = ""
        if "tsundere" in low or "ツンデレ" in low:
            preset = "anime_tsundere"
        elif "soft" in low or "kawaii" in low or "sweet" in low or "かわいい" in low:
            preset = "anime_soft"
        elif "senpai" in low or "onee" in low or "先輩" in low or "お姉" in low:
            preset = "anime_senpai"
        elif "shonen" in low or "少年" in low:
            preset = "anime_shonen"
        elif "cool" in low or "strategist" in low or "クール" in low:
            preset = "anime_cool"
        result = services.set_ui_mode("anime", voice_preset=preset, voice_language="ja-JP")
        return LocalCommandResult(
            reply="こんにちは！アニメモードを起動しました。日本語ボイスでサポートしますね。",
            tool_name="set_ui_mode",
            tool_output=result,
        )

    # Time / Date
    if re.search(
        r"^(?:what(?:'s| is)\s+(?:the\s+)?)?(?:current\s+time|time\s+is\s+it|time|date(?:\s+today)?|today'?s\s+date|what\s+day(?:\s+is\s+it)?)$",
        low,
    ) or any(p in low for p in ("what time is it", "current time", "today's date", "date today")):
        dt = services.get_datetime()
        return LocalCommandResult(
            reply=f"It is {dt['time']} on {dt['date']}, {dt['timezone']}, {user_name}.",
            tool_name="get_datetime",
            tool_output=dt,
        )

    # System diagnostics (explicit diagnostic phrases only so reminders/notes/music/search aren't hijacked)
    if re.search(
        r"^(?:(?:run|show|check|get|give me)\s+)?(?:system\s+(?:diagnostics?|stats?|status|info|vitals?)|diagnostics?|vitals?|cpu(?:\s+usage)?|ram(?:\s+usage)?|memory\s+usage|disk(?:\s+usage|\s+space)?|uptime|battery(?:\s+status|\s+level)?)$"
        r"|\b(?:system\s+diagnostics?|memory\s+usage|cpu\s+usage|disk\s+usage|battery\s+(?:level|percentage|status))\b",
        low,
    ):
        stats = services.get_system_stats()
        batt_txt = (
            f" Battery is at {stats['battery']['percent']}% ({'charging' if stats['battery']['plugged'] else 'discharging'})."
            if stats.get("battery")
            else ""
        )
        return LocalCommandResult(
            reply=(
                f"System diagnostics for {stats['hostname']}: "
                f"CPU {stats['cpu_percent']}% across {stats['cpu_cores']} cores, "
                f"memory {stats['memory_used_gb']} of {stats['memory_total_gb']} GB ({stats['memory_percent']}%), "
                f"disk {stats['disk_percent']}% used, uptime {stats['uptime_human']}.{batt_txt}"
            ),
            tool_name="get_system_stats",
            tool_output=stats,
        )

    # Timers (explicit start / list / cancel commands only)
    if re.search(r"\btimers?\b", low):
        cancel_m = re.match(
            r"^(?:please\s+)?(?:cancel|stop|clear|delete|remove|abort|end)\s+(?:my\s+|the\s+|active\s+)?(?:(.+?)\s+)?timers?$",
            low,
        )
        if cancel_m or re.search(r"\b(?:cancel|stop|clear|delete|remove)\s+(?:my\s+|the\s+|all\s+)?timers?\b", low):
            target_hint = (cancel_m.group(1) or "").strip() if cancel_m else ""
            active = services.list_timers()
            if not active:
                return LocalCommandResult(
                    reply="You have no active timers to cancel.",
                    tool_name="cancel_timer",
                    tool_args={"timer_id": ""},
                    tool_output={"cancelled": False, "id": ""},
                )
            if target_hint in ("all", "every") or re.search(r"\ball\s+timers?\b", low):
                for t in active:
                    services.cancel_timer(t["id"])
                return LocalCommandResult(
                    reply=f"Cancelled {len(active)} active timer(s), {user_name}.",
                    tool_name="cancel_timer",
                    tool_args={"timer_id": "all"},
                    tool_output={"cancelled": True, "count": len(active)},
                )
            chosen = None
            if target_hint and target_hint not in ("current", "latest", "last", "running", "active", "that", "this"):
                for t in active:
                    if target_hint in t["label"].lower() or t["id"].lower() == target_hint:
                        chosen = t
                        break
                if chosen is None:
                    return LocalCommandResult(
                        reply=f"I couldn't find an active timer matching '{target_hint}'.",
                        tool_name="cancel_timer",
                        tool_args={"timer_id": ""},
                        tool_output={"cancelled": False, "id": ""},
                    )
            else:
                chosen = max(active, key=lambda t: t.get("started_at_ms", 0))
            res = services.cancel_timer(chosen["id"])
            return LocalCommandResult(
                reply=f"Cancelled timer '{chosen['label']}', {user_name}.",
                tool_name="cancel_timer",
                tool_args={"timer_id": chosen["id"]},
                tool_output=res,
            )

        if re.search(
            r"^(?:please\s+)?(?:list|show|check|get|what(?:'s| are)(?:\s+my)?|any)\s+(?:my\s+|the\s+|active\s+|running\s+)?timers?(?:\s+status|\s+running|\s+active)?$"
            r"|\b(?:active|running)\s+timers?\b|\btimer\s+status\b",
            low,
        ):
            active = services.list_timers()
            if not active:
                return LocalCommandResult(
                    reply="You have no active timers running.",
                    tool_name="list_timers",
                    tool_output=active,
                )
            desc = ", ".join(f"{t['label']} ({int(t['remaining_seconds'])}s left)" for t in active)
            return LocalCommandResult(
                reply=f"Active timers: {desc}.",
                tool_name="list_timers",
                tool_output=active,
            )

        is_explicit_start = bool(
            re.search(
                r"^(?:please\s+)?(?:set|start|create|add|run|make|put)(?:\s+(?:a|an|me|the))?\b|\btimer\s+for\s+\d",
                low,
            )
            or re.fullmatch(
                r"(?:a\s+)?(?:\d+\s*(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\s+)+timer(?:\s+(?:for|called|named|labeled|labelled)\s+.+)?",
                low,
            )
        )
        if is_explicit_start:
            parsed = _parse_duration_seconds(clean_raw)
            if parsed:
                seconds, label = parsed
                try:
                    timer = services.start_timer(seconds, label=label)
                except ValueError as exc:
                    return LocalCommandResult(
                        reply=str(exc),
                        tool_name="start_timer",
                        tool_args={"seconds": seconds, "label": label},
                        tool_output={"error": str(exc)},
                    )
                return LocalCommandResult(
                    reply=f"Timer '{timer['label']}' set for {seconds} seconds, {user_name}. I will alert you when it completes.",
                    tool_name="start_timer",
                    tool_args={"seconds": seconds, "label": label},
                    tool_output=timer,
                )

    # Reminders listing
    if any(p in low for p in ("list reminders", "show reminders", "my reminders", "pending reminders")):
        items = services.list_reminders()
        if not items:
            return LocalCommandResult(
                reply="You have no pending reminders.",
                tool_name="list_reminders",
                tool_output=items,
            )
        summary = "; ".join(f"{r['text']}" + (f" (due {r['due_at']})" if r["due_at"] else "") for r in items[:5])
        return LocalCommandResult(
            reply=f"You have {len(items)} pending reminder(s): {summary}.",
            tool_name="list_reminders",
            tool_output=items,
        )

    # Memory recall
    if re.search(r"\b(?:what do you remember|list memories|show memories|my memories|recall)\b", low):
        items = services.recall_memories()
        if not items:
            return LocalCommandResult(
                reply="My long-term memory bank is currently empty.",
                tool_name="recall_memories",
                tool_output=items,
            )
        summary = "; ".join(m["fact"] for m in items[:5])
        return LocalCommandResult(
            reply=f"I have {len(items)} stored memory item(s): {summary}.",
            tool_name="recall_memories",
            tool_output=items,
        )

    # Notes listing
    if any(p in low for p in ("list notes", "show notes", "my notes")):
        items = services.list_notes()
        if not items:
            return LocalCommandResult(
                reply="You have no saved notes yet.",
                tool_name="list_notes",
                tool_output=items,
            )
        summary = "; ".join(n["content"] for n in items[:5])
        return LocalCommandResult(
            reply=f"You have {len(items)} note(s): {summary}.",
            tool_name="list_notes",
            tool_output=items,
        )

    # Calculator (supports ?, %, √, −, ·, spoken word math, and Japanese math)
    calc_raw = raw.strip().rstrip("？?。!！= ")
    calc_norm = (
        calc_raw.replace("×", "*")
        .replace("÷", "/")
        .replace("−", "-")
        .replace("·", "*")
    )
    jp_calc = re.match(
        r"^(計算(?:して)?\s*)?([0-9+\-*/().,^\s%√]+)\s*(はいくつ|を計算(?:して)?|っていくつ|は)?$",
        calc_norm,
    )
    spoken_calc = re.match(
        r"^(?:calculate|compute|eval|what is|what's)\s+(.+)$",
        calc_norm,
        re.I,
    )
    expr_candidate = ""
    if spoken_calc:
        body = spoken_calc.group(1).strip()
        body = re.sub(r"\btimes\b|\bmultiplied by\b", "*", body, flags=re.I)
        body = re.sub(r"\bdivided by\b|\bover\b", "/", body, flags=re.I)
        body = re.sub(r"\bplus\b", "+", body, flags=re.I)
        body = re.sub(r"\bminus\b", "-", body, flags=re.I)
        body = re.sub(r"\bpercent\b", "%", body, flags=re.I)
        body = re.sub(r"\bsquare root of\s+([0-9.]+)", r"sqrt(\1)", body, flags=re.I)
        if re.fullmatch(r"[0-9+\-*/().,^\s%√a-zA-Z]+", body) and any(ch.isdigit() for ch in body):
            expr_candidate = body
    elif jp_calc:
        cand = jp_calc.group(2).strip()
        has_calc_framing = bool(jp_calc.group(1) or jp_calc.group(3))
        is_date_literal = bool(
            re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}|\d{4}/\d{1,2}/\d{1,2}|\d{1,2}/\d{1,2}/\d{4}", cand),
        )
        if (
            (has_calc_framing or not is_date_literal)
            and any(op in cand for op in ("+", "-", "*", "/", "^", "%", "√"))
            and any(ch.isdigit() for ch in cand)
        ):
            expr_candidate = cand

    if expr_candidate:
        try:
            res = services.calculate(expr_candidate)
            return LocalCommandResult(
                reply=f"{expr_candidate} equals {res['result']}.",
                tool_name="calculate",
                tool_args={"expression": expr_candidate},
                tool_output=res,
            )
        except Exception:
            pass

    # Weather
    wx_match = re.search(r"\bweather\s+(?:in|for|at)\s+([^\W\d_][\w\s,.'-]{1,39})", clean_raw, re.I)
    wx_city = _extract_city(wx_match.group(1)) if wx_match else ""
    wx_generic = not wx_city and bool(
        re.search(
            r"\b(?:what(?:'s| is)\s+(?:the\s+)?weather|weather\s+(?:today|now|outside|report|forecast)|how(?:'s| is)\s+the\s+weather)\b",
            low,
        )
        or low == "weather"
        or bool(wx_match)
    )
    if wx_city or wx_generic:
        city = wx_city or (getattr(services, "default_city", "") or "Bengaluru")
        try:
            wx = await services.get_weather(city)
            if "error" in wx:
                return LocalCommandResult(reply=wx["error"], tool_name="get_weather", tool_args={"city": city}, tool_output=wx)
            return LocalCommandResult(
                reply=(
                    f"Weather in {wx['location']}: {wx['condition']}, "
                    f"{wx['temperature_c']}°C (feels like {wx['feels_like_c']}°C), "
                    f"humidity {wx['humidity_percent']}%, wind {wx['wind_kmh']} km/h."
                ),
                tool_name="get_weather",
                tool_args={"city": city},
                tool_output=wx,
            )
        except Exception as exc:
            return LocalCommandResult(
                reply=f"I couldn't reach the weather service right now ({exc}).",
                tool_name="get_weather",
                tool_args={"city": city},
                tool_output={"error": str(exc)},
            )

    # Breaking news / live headlines (zero API key via Google News RSS)
    if re.search(
        r"\b(breaking news|latest news|top headlines|headlines|news today|world news|tech news|sports news|business news|india news|science news|health news|entertainment news|news about|news on|the news|any news)\b",
        low,
    ) or low == "news":
        topic = ""
        about_match = re.search(r"\bnews\s+(?:about|on|for)\s+([a-zA-Z0-9\s,.-]{2,40})", clean_raw, re.I)
        if about_match:
            topic = about_match.group(1).strip().rstrip("?!.,")
        else:
            for key in ("world", "tech", "technology", "business", "sports", "science", "health", "entertainment", "india"):
                if re.search(rf"\b{key}\s+news\b", low):
                    topic = key
                    break
        try:
            news = await services.get_news(topic=topic, limit=5)
            headlines = news.get("headlines") or []
            if not headlines:
                return LocalCommandResult(
                    reply=f"I couldn't find live headlines for {news.get('topic', 'right now')}.",
                    tool_name="get_news",
                    tool_args={"topic": topic},
                    tool_output=news,
                )
            lines = [
                f"{idx}. {h['title']}" + (f" ({h['source']})" if h.get("source") else "")
                for idx, h in enumerate(headlines, start=1)
            ]
            return LocalCommandResult(
                reply=f"Here are the latest {news['topic']}, {user_name}:\n" + "\n".join(lines),
                tool_name="get_news",
                tool_args={"topic": topic},
                tool_output=news,
            )
        except Exception as exc:
            return LocalCommandResult(
                reply=f"I couldn't reach the news feed right now ({exc}).",
                tool_name="get_news",
                tool_args={"topic": topic},
                tool_output={"error": str(exc)},
            )

    # Open websites or apps ("open youtube", "open youtube and search lo-fi", "launch spotify", "open calculator")
    open_match = re.match(r"^(?:open|launch|go to|start)\s+(.+)$", clean_raw, re.I)
    if open_match:
        body = open_match.group(1).strip().rstrip("?!.,")
        search_q = ""
        and_search = re.match(r"^(.+?)\s+(?:and\s+)?(?:search(?:\s+for)?|find)\s+(.+)$", body, re.I)
        if and_search:
            body = and_search.group(1).strip()
            search_q = and_search.group(2).strip()
        # Avoid intercepting timers/reminders/notes/sessions or Flow Music (handled by open_flow_music below).
        if (
            not re.search(r"\b(?:timer|reminder|note|session)s?\b", body, re.I)
            and not re.search(r"\b(?:flow\s*music|producer\s*ai)\b", body, re.I)
            and not re.search(r"\bkokoro\b", body, re.I)
        ):
            body_clean = body
            suffix_re = re.compile(
                r"\s+(?:in\s+(?:the\s+)?browser|on\s+(?:the\s+)?browser|on\s+(?:my\s+)?(?:pc|computer|laptop|phone|mobile|device)|website|site|app|application)$",
                re.I,
            )
            while True:
                nxt = suffix_re.sub("", body_clean).strip()
                if nxt == body_clean:
                    break
                body_clean = nxt
            from .tools import SITE_SHORTCUTS, lookup_app_entry

            is_explicit_app = bool(
                re.search(r"\b(?:app|application|on\s+(?:my\s+)?(?:pc|computer|laptop|phone|mobile|device))\b", body, re.I),
            )
            is_domain = bool(
                re.fullmatch(
                    r"(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d{1,5})?(?:/\S*)?",
                    body_clean,
                    re.I,
                ),
            )
            app_hit = lookup_app_entry(body)
            site_key = body_clean.lower()
            site_has_search = bool(site_key in SITE_SHORTCUTS and SITE_SHORTCUTS[site_key][2])

            if search_q and (site_has_search or is_domain):
                try:
                    res = services.open_website(body_clean, search=search_q)
                    return LocalCommandResult(
                        reply=f"Opening {res['label']} for '{search_q}', {user_name}.",
                        tool_name="open_website",
                        tool_args={"target": body_clean, "search": search_q},
                        tool_output=res,
                    )
                except ValueError as exc:
                    return LocalCommandResult(reply=str(exc))

            if is_explicit_app or (
                app_hit
                and not is_domain
                and not search_q
                and site_key not in ("google", "gmail", "reddit", "github", "wikipedia", "wiki", "amazon", "flipkart")
            ):
                if app_hit and site_key in SITE_SHORTCUTS and re.search(r"\b(?:website|site|browser)\b", body, re.I):
                    try:
                        res = services.open_website(body_clean, search=search_q)
                        return LocalCommandResult(
                            reply=f"Opening {res['label']} in your browser, {user_name}.",
                            tool_name="open_website",
                            tool_args={"target": body_clean, "search": search_q},
                            tool_output=res,
                        )
                    except ValueError:
                        pass
                res = services.open_app(body)
                return LocalCommandResult(
                    reply=res["note"],
                    tool_name="open_app",
                    tool_args={"app_name": body},
                    tool_output=res,
                )

            if site_key in SITE_SHORTCUTS or is_domain:
                try:
                    res = services.open_website(body_clean, search=search_q)
                    extra = f" for '{search_q}'" if search_q else ""
                    return LocalCommandResult(
                        reply=f"Opening {res['label']}{extra}, {user_name}.",
                        tool_name="open_website",
                        tool_args={"target": body_clean, "search": search_q},
                        tool_output=res,
                    )
                except ValueError as exc:
                    return LocalCommandResult(reply=str(exc))

    # Video player controls & playback (minimizable/maximizable YouTube player)
    vctrl_match = re.fullmatch(
        r"(pause|resume|unpause|continue|stop|close|exit|minimize|min|collapse|shrink|hide|maximize|max|expand|fullscreen|full screen|restore|unmaximize|normal|skip|next|previous|prev|back|mute|unmute)\s+(?:the\s+)?(?:youtube\s+)?video(?:\s+player)?",
        low,
    )
    if vctrl_match:
        vcmd = vctrl_match.group(1).lower()
        res = services.control_video(vcmd)
        return LocalCommandResult(
            reply=f"Video player: {res['command'].replace('_', ' ')}, {user_name}.",
            tool_name="control_video",
            tool_args={"command": res["command"]},
            tool_output=res,
        )

    watch_match = re.match(
        r"^(?:watch|play\s+(?:a\s+|the\s+)?video(?:\s+of|\s+for|\s+about)?|show\s+(?:me\s+)?(?:a\s+|the\s+)?video(?:\s+of|\s+for|\s+about)?|open\s+video(?:\s+of|\s+for)?)\s+(.+)$",
        clean_raw,
        re.I,
    )
    if not watch_match:
        yt_direct = ""
        for tok in re.findall(
            r"https?://\S+|(?:www\.|m\.)?(?:youtu\.be|(?:music\.)?youtube(?:-nocookie)?\.com)/\S+",
            clean_raw,
            re.I,
        ):
            yt_direct = services.extract_youtube_video_id(tok.rstrip(").,!?'\""))
            if yt_direct:
                break
        if yt_direct and re.search(r"\b(play|watch|show|open)\b", low):
            watch_match = re.match(r"^(?:play|watch|show|open)\s+(.+)$", clean_raw, re.I)
    if not watch_match and re.match(r"^(?:play|put on)\s+.+\b(?:music video|official video|trailer|gameplay|video)\b", clean_raw, re.I):
        watch_match = re.match(r"^(?:play|put on)\s+(.+)$", clean_raw, re.I)

    if watch_match:
        vreq = watch_match.group(1).strip().rstrip("?!.,")
        vreq = re.sub(r"\s+(?:on|from|via)\s+youtube\s*$", "", vreq, flags=re.I).strip()
        if vreq:
            try:
                res = await services.play_video(vreq)
                videos = res.get("videos") or []
                if videos:
                    return LocalCommandResult(
                        reply=f"Playing video: {videos[0]['title']}, {user_name}.",
                        tool_name="play_video",
                        tool_args={"query": vreq},
                        tool_output=res,
                    )
                return LocalCommandResult(
                    reply=f"I couldn't find a playable YouTube video for '{vreq}'.",
                    tool_name="play_video",
                    tool_args={"query": vreq},
                    tool_output=res,
                )
            except Exception as exc:
                return LocalCommandResult(
                    reply=f"Video search is currently unavailable ({exc}).",
                    tool_name="play_video",
                    tool_args={"query": vreq},
                    tool_output={"error": str(exc)},
                )

    # KOKORO 心 Anime & Radio Hub (embedded live website + AniList GraphQL catalog)
    kokoro_open_m = re.match(
        r"^(?:open|launch|show|check|go to)\s+(?:my\s+)?kokoro(?:\s+(home|discover|anime|music|radio|library|watchlist|dashboard|community))?(?:\s+(?:and\s+search|search|for)\s+(.+))?$",
        clean_raw,
        re.I,
    )
    if kokoro_open_m:
        sec = (kokoro_open_m.group(1) or "home").lower()
        q = (kokoro_open_m.group(2) or "").strip()
        res = services.open_kokoro(section=sec, query=q)
        return LocalCommandResult(
            reply=f"Opening {res.get('label', 'KOKORO 心')} inside Jarvis, {user_name}.",
            tool_name="open_kokoro",
            tool_args={"section": sec, "query": q},
            tool_output=res,
        )

    kokoro_trend_m = re.search(r"\btrending\b.*\bkokoro\b|\bkokoro\b.*\btrending\b", clean_raw, re.I)
    if kokoro_trend_m:
        try:
            res = await services.search_kokoro_anime(sort="TRENDING_DESC", limit=6)
            titles = [it["title"] for it in res.get("items", [])[:5]]
            reply = (
                f"Trending on KOKORO right now: {', '.join(titles)}."
                if titles
                else "I couldn't load trending anime from KOKORO right now."
            )
            return LocalCommandResult(
                reply=reply,
                tool_name="search_kokoro_anime",
                tool_args={"sort": "TRENDING_DESC", "limit": 6},
                tool_output=res,
            )
        except Exception as exc:
            return LocalCommandResult(
                reply=f"I couldn't reach KOKORO's anime catalog: {exc}",
                tool_name="search_kokoro_anime",
                tool_args={"sort": "TRENDING_DESC"},
                tool_output={"error": str(exc)},
            )

    # AI Music Generation (Google Flow Music launcher / Lyria 4 studio)
    flow_open_m = re.match(
        r"^(?:open|launch|go to)\s+(?:google\s+)?(?:flow\s*music|producer\s*ai)(?:\s+(?:app|website|site))?(?:\s+(?:with|and\s+(?:make|create|generate|prompt)|for|:\s*)(.+))?$",
        clean_raw,
        re.I,
    )
    flow_send_m = re.match(
        r"^(?:send|give|put|pass|route)\s+(?:this\s+|a\s+|the\s+)?prompt\s+(?:to|in|into)\s+(?:google\s+)?(?:flow\s*music|producer\s*ai)\s*[:\-]?\s*(.*)$",
        clean_raw,
        re.I,
    )
    flow_inline_m = (
        None
        if re.match(r"^(?:what|why|how|when|where|is|are|can|could|does|did|do\s+you|will|would)\b", clean_raw, re.I)
        else re.search(
            r"\b(?:in|on|with|using|via)\s+(?:google\s+)?(?:flow\s*music|producer\s*ai)\b",
            clean_raw,
            re.I,
        )
    )
    if flow_open_m or flow_send_m or flow_inline_m:
        if flow_open_m:
            prompt_text = (flow_open_m.group(1) or "").strip(" :,-?!.")
        elif flow_send_m:
            prompt_text = (flow_send_m.group(1) or "").strip(" :,-?!.")
        else:
            prompt_text = re.sub(
                r"\b(?:in|on|with|using|via)\s+(?:google\s+)?(?:flow\s*music|producer\s*ai)\b",
                "",
                clean_raw,
                flags=re.I,
            ).strip(" :,-?!.")
        res = services.open_flow_music(prompt=prompt_text)
        msg = (
            f"Google Flow Music can't auto-fill prompts externally, so I've put your prompt on the card below. Tap Copy & Open Flow, then paste it into Flow Music."
            if prompt_text
            else f"Tap Open in Flow Music on the card below to launch Google Flow Music, {user_name}."
        )
        return LocalCommandResult(
            reply=msg,
            tool_name="open_flow_music",
            tool_args={"prompt": prompt_text},
            tool_output=res,
        )

    gen_song_m = re.match(
        r"^(?:create|generate|make|compose|produce)\s+(?:me\s+)?(?:a|an)?\s*(?:\d+\s*(?:s|sec|second|min|minute)[s]?\s+)?(?:[\w-]+\s+){0,3}?(?:song|music|track|beat|instrumental|melody|lofi|lo-fi|anthem|ballad|jingle|ost|soundtrack)\b(.*)$",
        clean_raw,
        re.I,
    )
    if gen_song_m and not re.search(r"\b(?:playlist|note|reminder|timer|video)\b", low):
        cfg = getattr(services, "config", None)
        has_gemini_key = bool(cfg is not None and getattr(cfg, "gemini_api_key", None))
        if has_gemini_key:
            res = await services.generate_music(prompt=clean_raw)
            if res.get("action") == "play_generated_music" and isinstance(res.get("track"), dict):
                tr = res["track"]
                return LocalCommandResult(
                    reply=f"Generated '{tr.get('title', 'your song')}' with {tr.get('model', 'lyria-4')}, {user_name}. It's saved to your Studio Library and ready to play.",
                    tool_name="generate_music",
                    tool_args={"prompt": clean_raw},
                    tool_output=res,
                )
            return LocalCommandResult(
                reply=str(res.get("error") or "Lyria 4 generation failed. Please check your Gemini API key in Settings."),
                tool_name="generate_music",
                tool_args={"prompt": clean_raw},
                tool_output=res,
            )
        err_msg = "To generate songs directly in Jarvis with Lyria 4, add a paid-tier Gemini API key in Settings (or open Systems → Studio Library)."
        return LocalCommandResult(
            reply=err_msg,
            tool_name="generate_music",
            tool_args={"prompt": clean_raw},
            tool_output={
                "action": "lyria_error",
                "needs_key": True,
                "prompt": clean_raw,
                "error": err_msg,
            },
        )

    # Music playback & controls (inbuilt YouTube / Spotify player)
    ctrl_match = re.fullmatch(
        r"(pause|resume|unpause|continue|stop|skip|next|previous|prev|mute|unmute)(?:\s+(?:the\s+)?(?:music|song|track|audio|playback|player))?",
        low,
    )
    if ctrl_match:
        cmd = ctrl_match.group(1).lower()
        res = services.control_music(cmd)
        return LocalCommandResult(
            reply=f"Music player: {res['command'].replace('_', ' ')}, {user_name}.",
            tool_name="control_music",
            tool_args={"command": res["command"]},
            tool_output=res,
        )

    play_match = re.match(r"^(play|put on|shuffle)\s+(.+)$", clean_raw, re.I)
    if play_match:
        verb = play_match.group(1).lower()
        req = play_match.group(2).strip().rstrip("?!.,")
        src = "auto"
        trailing_shuffle = False
        src_match = re.search(r"\s+(?:on|from|via)\s+(youtube|spotify)(\s+shuffle(?:d)?)?\s*$", req, re.I)
        if src_match:
            src = src_match.group(1).lower()
            trailing_shuffle = bool(src_match.group(2))
            req = req[: src_match.start()].strip()
        elif re.search(r"\s+shuffle(?:d)?$", req, re.I):
            trailing_shuffle = True
            req = re.sub(r"\s+shuffle(?:d)?$", "", req, flags=re.I).strip()
        shuffle = verb == "shuffle" or trailing_shuffle
        if req and req.lower() not in ("a game", "music"):
            try:
                res = await services.play_music(req, source=src, shuffle=shuffle)
                if res.get("source") == "spotify":
                    coll = res.get("collection")
                    action_word = "Shuffling" if shuffle else "Playing"
                    if coll == "liked_songs":
                        reply_txt = f"{action_word} your Liked Songs from Spotify, {user_name}."
                    elif coll == "playlist" and res.get("playlist_name"):
                        reply_txt = f"{action_word} your {res['playlist_name']} playlist from Spotify, {user_name}."
                    else:
                        reply_txt = f"Looking up {req} on Spotify, {user_name}."
                    return LocalCommandResult(
                        reply=reply_txt,
                        tool_name="play_music",
                        tool_args={"query": req, "source": "spotify", "shuffle": shuffle},
                        tool_output=res,
                    )
                tracks = res.get("tracks") or []
                if tracks:
                    return LocalCommandResult(
                        reply=f"Playing {tracks[0]['title']} on YouTube, {user_name}.",
                        tool_name="play_music",
                        tool_args={"query": req, "source": "youtube"},
                        tool_output=res,
                    )
                return LocalCommandResult(
                    reply=f"I couldn't find a playable track for '{req}' on YouTube.",
                    tool_name="play_music",
                    tool_args={"query": req, "source": src},
                    tool_output=res,
                )
            except Exception as exc:
                return LocalCommandResult(
                    reply=f"Music search is currently unavailable ({exc}).",
                    tool_name="play_music",
                    tool_args={"query": req, "source": src},
                    tool_output={"error": str(exc)},
                )

    # Google Calendar / Gmail read-only checks (fulfilled client-side when Workspace is linked)
    if re.search(
        r"\b(my calendar|my schedule|what'?s on my (?:schedule|calendar)|tell me my (?:schedule|calendar)|upcoming events|today'?s events|calendar events)\b",
        low,
    ):
        return LocalCommandResult(
            reply=f"Checking your Google Calendar, {user_name}.",
            tool_name="calendar_check",
            tool_args={},
            tool_output={"action": "calendar_check"},
        )
    if re.search(
        r"\b((?:check|read|show|tell me|get|fetch|list|what are)\s+(?:my\s+)?(?:e-?mails?|mails?|gmail|inbox)|(?:latest|recent|new|unread|any(?:\s+new)?)\s+(?:e-?mails?|mails?|gmail|inbox)|my\s+(?:e-?mails?|mails?|gmail|inbox))\b",
        low,
    ):
        return LocalCommandResult(
            reply=f"Checking your latest Gmail messages, {user_name}.",
            tool_name="email_check",
            tool_args={},
            tool_output={"action": "email_check"},
        )

    return LocalCommandResult(
        reply=(
            f"I heard \"{raw}\", {user_name}. I'm running in Local Command Mode without an LLM API key right now, "
            "so I handle direct commands like time, weather in <city>, system diagnostics, math, timers, reminders, notes, memory, and web search. "
            "Configure a provider in Settings (OpenAI, Anthropic, Gemini, DashScope, DeepSeek, or Ollama) to unlock full AgentScope 2.0 conversation and coding tools."
        ),
    )
