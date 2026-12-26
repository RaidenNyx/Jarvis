"""Unit tests for offline Local Command Mode."""

from pathlib import Path

from jarvis.local_fallback import handle_local_command
from jarvis.store import JarvisStore
from jarvis.telemetry import TimerManager
from jarvis.tools import AssistantServices


async def test_local_commands(tmp_path: Path) -> None:
    services = AssistantServices(JarvisStore(tmp_path), TimerManager())

    r_hi = await handle_local_command("Hey Jarvis", services, user_name="Tony")
    assert "Tony" in r_hi.reply
    assert r_hi.tool_name == "get_system_stats"

    r_time = await handle_local_command("What time is it?", services)
    assert r_time.tool_name == "get_datetime"

    r_calc = await handle_local_command("calculate sqrt(81) + 7", services)
    assert "16" in r_calc.reply

    r_mem = await handle_local_command("remember I prefer dark roast coffee", services)
    assert r_mem.tool_name == "remember_fact"
    r_recall = await handle_local_command("what do you remember?", services)
    assert "dark roast coffee" in r_recall.reply

    r_note = await handle_local_command("note buy USB-C cable", services)
    assert r_note.tool_name == "add_note"

    r_note2 = await handle_local_command("save a note with the content buy milk", services)
    assert r_note2.tool_name == "add_note"
    assert r_note2.tool_output["content"] == "buy milk"

    r_rem = await handle_local_command("remind me to deploy v2 in 10 minutes", services)
    assert r_rem.tool_name == "add_reminder"

    r_timer = await handle_local_command("set a 2 minute timer for tea", services)
    assert r_timer.tool_name == "start_timer"
    assert len(services.list_timers()) == 1

    async def _fake_news(topic: str = "", limit: int = 5):
        return {
            "topic": "Top Headlines",
            "headlines": [{"title": "Solar record set", "source": "AP", "published": "", "url": ""}],
        }

    services.get_news = _fake_news  # type: ignore[method-assign]
    r_news = await handle_local_command("say the breaking news", services)
    assert r_news.tool_name == "get_news"
    assert "Solar record set" in r_news.reply

    r_spoken_math = await handle_local_command("what is 12 times 4?", services)
    assert r_spoken_math.tool_name == "calculate"
    assert "48" in r_spoken_math.reply

    r_pct_math = await handle_local_command("what is 15 percent of 200", services)
    assert r_pct_math.tool_name == "calculate"
    assert "30" in r_pct_math.reply

    r_jp_math = await handle_local_command("6 × 7 はいくつ？", services)
    assert r_jp_math.tool_name == "calculate"
    assert "42" in r_jp_math.reply

    r_jp_math2 = await handle_local_command("計算 15 + 25", services)
    assert r_jp_math2.tool_name == "calculate"
    assert "40" in r_jp_math2.reply

    r_cal = await handle_local_command("what's on my schedule today?", services)
    assert r_cal.tool_name == "calendar_check"

    r_mail = await handle_local_command("check my emails", services)
    assert r_mail.tool_name == "email_check"

    r_mail2 = await handle_local_command("tell me my mails", services)
    assert r_mail2.tool_name == "email_check"

    r_mail3 = await handle_local_command("read my mail", services)
    assert r_mail3.tool_name == "email_check"

    # Regression: words like "help", "ram", "battery" must not hijack reminders/notes/music
    r_help_rem = await handle_local_command("remind me to help mom in 10 minutes", services)
    assert r_help_rem.tool_name == "add_reminder"
    r_ram_note = await handle_local_command("save a note about upgrading ram", services)
    assert r_ram_note.tool_name == "add_note"
    r_help = await handle_local_command("help", services)
    assert "Local Command Mode" in r_help.reply
    r_diag = await handle_local_command("system diagnostics", services)
    assert r_diag.tool_name == "get_system_stats"

    # Regression: weather without city uses default_city, and briefing handles error weather dict safely
    seen_city = ""

    async def _fake_wx(city: str):
        nonlocal seen_city
        seen_city = city
        return {"location": city, "condition": "Clear", "temperature_c": 26, "feels_like_c": 26, "humidity_percent": 40, "wind_kmh": 8}

    services.default_city = "Pune"
    services.get_weather = _fake_wx  # type: ignore[method-assign]
    r_wx = await handle_local_command("what's the weather?", services)
    assert r_wx.tool_name == "get_weather"
    assert seen_city == "Pune"

    async def _err_wx(city: str):
        return {"error": f"Could not find location '{city}'."}

    services.get_weather = _err_wx  # type: ignore[method-assign]
    r_brief_err = await handle_local_command("morning briefing", services)
    assert r_brief_err.tool_name == "get_daily_briefing"
