"""Unit tests for Jarvis tools, math safety, SSRF guards, and AgentScope toolkit."""

from pathlib import Path

import pytest
from agentscope.permission import PermissionBehavior

from jarvis.store import JarvisStore
from jarvis.telemetry import TimerManager
from jarvis.tools import (
    AssistantServices,
    JarvisTool,
    build_toolkit,
    parse_due_timestamp,
    parse_rss_headlines,
    safe_calculate,
    strip_html,
    validate_public_url,
)


def test_parse_rss_headlines() -> None:
    sample = """
    <rss version="2.0"><channel>
      <item>
        <title>Example Breakthrough - Reuters</title>
        <link>https://example.com/1</link>
        <pubDate>Tue, 22 Dec 2026 05:00:00 GMT</pubDate>
        <source>Reuters</source>
      </item>
      <item>
        <title>Second Story &amp; Update</title>
        <link>https://example.com/2</link>
      </item>
    </channel></rss>
    """
    items = parse_rss_headlines(sample, limit=5)
    assert len(items) == 2
    assert items[0]["title"] == "Example Breakthrough"
    assert items[0]["source"] == "Reuters"
    assert items[1]["title"] == "Second Story & Update"


def test_safe_calculate() -> None:
    assert safe_calculate("sqrt(144) + 18 * 2") == 48
    assert safe_calculate("2^10") == 1024
    assert safe_calculate("round(pi, 2)") == 3.14
    assert safe_calculate("1,000 + 250 = ?") == 1250
    assert safe_calculate("15% of 200") == 30
    assert safe_calculate("50%") == 0.5
    assert safe_calculate("10 % 3") == 1
    assert safe_calculate("√144 − 2 · 3") == 6
    assert safe_calculate("factorial(5)") == 120
    with pytest.raises(ValueError):
        safe_calculate("factorial(171)")
    with pytest.raises(ValueError):
        safe_calculate("factorial(True)")
    with pytest.raises(ValueError):
        safe_calculate("__import__('os').system('echo hi')")
    with pytest.raises(ValueError):
        safe_calculate("10 ** 5000")
    with pytest.raises(ValueError):
        safe_calculate("999999 ** 500")


def test_edge_voice_script_and_verified_voices() -> None:
    from jarvis.voice import _EDGE_VOICE_BY_LANG_GENDER, _resolve_edge_voice

    assert _EDGE_VOICE_BY_LANG_GENDER["fr-FR"] == ("fr-FR-YvesNeural", "fr-FR-YvetteNeural")
    assert _EDGE_VOICE_BY_LANG_GENDER["de-DE"] == ("de-DE-ChristophNeural", "de-DE-TanjaNeural")
    assert _EDGE_VOICE_BY_LANG_GENDER["it-IT"] == ("it-IT-DiegoNeural", "it-IT-IsabellaNeural")
    assert _resolve_edge_voice("你好世界", "auto", "male", "jarvis")[0].startswith("zh-CN-")
    assert _resolve_edge_voice("こんにちは", "auto", "female", "anime_bright")[0].startswith("ja-JP-")
    assert _resolve_edge_voice("வணக்கம்", "auto", "male", "jarvis")[0].startswith("ta-IN-")
    assert _resolve_edge_voice("নমস্কার", "auto", "male", "jarvis")[0].startswith("bn-IN-")


def test_config_tavily_and_user_city_public_dict() -> None:
    from jarvis.config import JarvisConfig

    cfg = JarvisConfig()
    cfg.apply_updates({"tavily_api_key": "tvly-secret-test-123", "user_city": "Mumbai"}, persist=False)
    pub = cfg.public_dict()
    assert pub["user_city"] == "Mumbai"
    assert pub["configured_search_providers"]["tavily"] is True
    assert "tvly-secret-test-123" not in str(pub)


async def test_web_search_tavily_and_default_city_briefing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    store = JarvisStore(tmp_path)
    timers = TimerManager()
    services = AssistantServices(store, timers)
    services.tavily_api_key = "tvly-mock"
    services.default_city = "Tokyo"

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict:
            return self._payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    async def _fake_post(self, url, *args, **kwargs):
        assert "tavily.com" in str(url)
        return _FakeResp(
            200,
            {"results": [{"title": "Jarvis Result", "content": "Mocked Tavily snippet", "url": "https://example.com"}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    res = await services.web_search("latest AI news")
    assert res["provider"] == "tavily"
    assert res["results"][0]["title"] == "Jarvis Result"

    captured_city = ""

    async def _fake_weather(city: str):
        nonlocal captured_city
        captured_city = city
        return {"location": city, "temperature_c": 22}

    async def _fake_news(topic: str = "", limit: int = 3):
        return {"topic": "Top Headlines", "headlines": []}

    services.get_weather = _fake_weather  # type: ignore[method-assign]
    services.get_news = _fake_news  # type: ignore[method-assign]
    briefing = await services.get_daily_briefing()
    assert captured_city == "Tokyo"
    assert briefing["weather"]["location"] == "Tokyo"


def test_validate_public_url_blocks_private_hosts() -> None:
    with pytest.raises(ValueError):
        validate_public_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        validate_public_url("http://localhost:8000/api/status")
    with pytest.raises(ValueError):
        validate_public_url("http://127.0.0.1/secret")
    with pytest.raises(ValueError):
        validate_public_url("http://169.254.169.254/latest/meta-data")


def test_strip_html_and_due_parser() -> None:
    text = strip_html("<html><head><style>body{}</style></head><body><h1>Hello</h1><p>World &amp; AI</p></body></html>")
    assert text == "Hello World & AI"
    due = parse_due_timestamp("in 15 minutes")
    assert due is not None and due.endswith("+00:00")


async def test_toolkit_schemas_and_permissions(tmp_path: Path) -> None:
    store = JarvisStore(tmp_path)
    timers = TimerManager()
    services = AssistantServices(store, timers)
    toolkit = build_toolkit(services, workspace_dir=tmp_path)

    schemas = await toolkit.get_tool_schemas()
    names = {s["function"]["name"] for s in schemas}
    for expected in (
        "get_datetime",
        "get_system_stats",
        "get_news",
        "calendar_check",
        "email_check",
        "calculate",
        "remember_fact",
        "add_reminder",
        "start_timer",
        "Read",
        "Write",
        "Bash",
        "TaskCreate",
    ):
        assert expected in names

    calc_tool = await toolkit.get_tool("calculate")
    assert isinstance(calc_tool, JarvisTool)
    decision = await calc_tool.check_permissions({}, None)
    assert decision.behavior == PermissionBehavior.ALLOW
