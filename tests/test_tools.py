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
    with pytest.raises(ValueError):
        safe_calculate("__import__('os').system('echo hi')")
    with pytest.raises(ValueError):
        safe_calculate("10 ** 5000")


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
