"""Personal assistant tools, safety guards, and AgentScope 2.0 Toolkit builder."""

from __future__ import annotations

import ast
import html
import ipaddress
import json
import math
import operator
import re
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse
import xml.etree.ElementTree as ET

import httpx
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import (
    Bash,
    Edit,
    FunctionTool,
    Glob,
    Grep,
    Read,
    TaskCreate,
    TaskGet,
    TaskList,
    TaskUpdate,
    Toolkit,
    Write,
)

from .store import JarvisStore
from .telemetry import TimerManager, collect_system_telemetry, format_uptime

_SAFE_BINOPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARYOPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "round": round,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "ceil": math.ceil,
    "floor": math.floor,
    "factorial": math.factorial,
    "radians": math.radians,
    "degrees": math.degrees,
}
_SAFE_CONSTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def safe_calculate(expression: str) -> float | int:
    """Safely evaluate a mathematical expression via AST without using eval()."""
    expr = (
        expression.strip()
        .rstrip("=?.! ")
        .replace("^", "**")
        .replace("×", "*")
        .replace("÷", "/")
        .replace("−", "-")
        .replace("·", "*")
        .replace("√(", "sqrt(")
    )
    # Strip thousands-separator commas inside numbers (e.g., 1,200.5 -> 1200.5)
    expr = re.sub(r"(?<=\d),(?=\d{3}\b)", "", expr)
    # Support "15% of 200" and standalone postfix "50%" without breaking modulo ("10 % 3")
    expr = re.sub(
        r"(\d+(?:\.\d+)?)\s*%\s+of\s+(\d+(?:\.\d+)?)",
        r"((\1/100)*\2)",
        expr,
        flags=re.I,
    )
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d(a-zA-Z_])", r"(\1/100)", expr)
    # Support √144 without parentheses
    expr = re.sub(r"√\s*(\d+(?:\.\d+)?)", r"sqrt(\1)", expr)
    if not expr or len(expr) > 200:
        raise ValueError("Expression must be between 1 and 200 characters.")

    tree = ast.parse(expr, mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.Name) and node.id.lower() in _SAFE_CONSTS:
            return _SAFE_CONSTS[node.id.lower()]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARYOPS:
            return _SAFE_UNARYOPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINOPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and (
                abs(right) > 1000
                or (isinstance(left, (int, float)) and abs(left) > 10 and right > 300)
            ):
                raise ValueError("Exponent is too large.")
            return _SAFE_BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fn_name = node.func.id.lower()
            fn = _SAFE_FUNCS.get(fn_name)
            if fn is None or node.keywords:
                raise ValueError(f"Unsupported function: {node.func.id}")
            args = [_eval(a) for a in node.args]
            if fn_name == "factorial" and args and (
                isinstance(args[0], bool) or not isinstance(args[0], int) or args[0] < 0 or args[0] > 170
            ):
                raise ValueError("Factorial input must be an integer between 0 and 170.")
            return fn(*args)
        raise ValueError("Unsupported syntax in mathematical expression.")

    result = _eval(tree)
    if isinstance(result, float) and result.is_integer():
        return int(result)
    if isinstance(result, float):
        return round(result, 10)
    return result


def validate_public_url(url: str) -> str:
    """Ensure a URL uses http(s) and does not resolve to private/loopback addresses."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only valid http:// or https:// URLs are allowed.")
    host = parsed.hostname
    if host.lower() in ("localhost", "metadata.google.internal"):
        raise ValueError("Fetching local or metadata hosts is blocked.")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host '{host}': {exc}") from exc
    for info in infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError(f"Refusing to fetch non-public IP address ({ip_str}).")
    return url.strip()


def strip_html(raw_html: str) -> str:
    """Convert raw HTML to compact readable plain text."""
    cleaned = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_rss_headlines(rss_xml: str, limit: int = 5) -> list[dict[str, str]]:
    """Extract clean headline entries from an RSS XML feed without external deps."""
    root = ET.fromstring(rss_xml)
    items: list[dict[str, str]] = []
    for elem in root.findall(".//item")[:limit]:
        title = (elem.findtext("title") or "").strip()
        link = (elem.findtext("link") or "").strip()
        pub_date = (elem.findtext("pubDate") or "").strip()
        source = (elem.findtext("source") or "").strip()
        if not title:
            continue
        if source and title.endswith(f" - {source}"):
            title = title[: -(len(source) + 3)].strip()
        items.append(
            {
                "title": html.unescape(title),
                "source": html.unescape(source),
                "published": pub_date,
                "url": link,
            },
        )
    return items


def parse_youtube_search_results(html_text: str, limit: int = 5) -> list[dict[str, str]]:
    """Extract video metadata from YouTube search HTML (`ytInitialData`) without API keys."""
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html_text)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return []
    sections = (
        data.get("contents", {})
        .get("twoColumnSearchResultsRenderer", {})
        .get("primaryContents", {})
        .get("sectionListRenderer", {})
        .get("contents", [])
    )
    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for sec in sections:
        for item in sec.get("itemSectionRenderer", {}).get("contents", []):
            vr = item.get("videoRenderer")
            if not isinstance(vr, dict):
                continue
            vid = str(vr.get("videoId") or "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) or vid in seen:
                continue
            seen.add(vid)
            title = "".join(str(x.get("text", "")) for x in (vr.get("title") or {}).get("runs", []))
            channel = "".join(str(x.get("text", "")) for x in (vr.get("ownerText") or {}).get("runs", []))
            duration = str((vr.get("lengthText") or {}).get("simpleText") or "")
            thumbs = (vr.get("thumbnail") or {}).get("thumbnails") or []
            thumb_url = str(thumbs[-1].get("url") or "") if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            if thumb_url.startswith("//"):
                thumb_url = "https:" + thumb_url
            hits.append(
                {
                    "id": vid,
                    "title": title[:120] or "YouTube Track",
                    "channel": channel[:80] or "YouTube",
                    "duration": duration,
                    "thumbnail": thumb_url if thumb_url.startswith("https://") else "",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "source": "youtube",
                },
            )
            if len(hits) >= limit:
                return hits
    return hits


def classify_music_query(query: str) -> tuple[str, str]:
    """Classify a play_music query as ('liked_songs', 'Liked Songs'), ('playlist', name), or ('track', query)."""
    raw = (query or "").strip()
    low = re.sub(r"[\s?.!]+$", "", raw.lower())
    low = re.sub(r"\s+(?:on|from|in|via)\s+spotify\b", "", low).strip()
    low = re.sub(r"\bshuffle(?:d)?\b", "", low).strip()
    low = re.sub(r"^(?:songs?|music|tracks?)\s+(?:from|in)\s+", "", low).strip()
    low = re.sub(r"^(?:my|the)\s+", "", low).strip()
    cleaned_no_pl = re.sub(r"\s+playlist$", "", low).strip()

    if re.fullmatch(
        r"(?:liked(?:\s+songs|\s+tracks|\s+music)?|saved(?:\s+songs|\s+tracks|\s+music)?|my\s+library|library|favou?rite(?:\s+songs|\s+tracks)?)",
        cleaned_no_pl,
    ):
        return ("liked_songs", "Liked Songs")

    # Explicit playlist wording: "my <name> playlist", "<name> playlist", "playlist <name>"
    pl_match = re.match(r"^(?:playlist\s+(.+)|(.+?)\s+playlist)$", low)
    if pl_match:
        name = (pl_match.group(1) or pl_match.group(2) or "").strip()
        name = re.sub(r"^(?:my|the|called|named)\s+", "", name).strip()
        if name:
            return ("playlist", name)

    return ("track", raw)


SITE_SHORTCUTS: dict[str, tuple[str, str, str]] = {
    # alias -> (Display Label, base HTTPS URL, optional search URL template with {q})
    "youtube": ("YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query={q}"),
    "yt": ("YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query={q}"),
    "google": ("Google", "https://www.google.com/", "https://www.google.com/search?q={q}"),
    "gmail": ("Gmail", "https://mail.google.com/", "https://mail.google.com/mail/u/0/#search/{q}"),
    "mail": ("Gmail", "https://mail.google.com/", ""),
    "spotify": ("Spotify", "https://open.spotify.com/", "https://open.spotify.com/search/{q}"),
    "github": ("GitHub", "https://github.com/", "https://github.com/search?q={q}"),
    "reddit": ("Reddit", "https://www.reddit.com/", "https://www.reddit.com/search/?q={q}"),
    "twitter": ("X", "https://x.com/", "https://x.com/search?q={q}"),
    "x": ("X", "https://x.com/", "https://x.com/search?q={q}"),
    "instagram": ("Instagram", "https://www.instagram.com/", ""),
    "netflix": ("Netflix", "https://www.netflix.com/", ""),
    "whatsapp": ("WhatsApp", "https://web.whatsapp.com/", ""),
    "discord": ("Discord", "https://discord.com/app", ""),
    "twitch": ("Twitch", "https://www.twitch.tv/", ""),
    "maps": ("Google Maps", "https://maps.google.com/", "https://www.google.com/maps/search/{q}"),
    "google maps": ("Google Maps", "https://maps.google.com/", "https://www.google.com/maps/search/{q}"),
    "drive": ("Google Drive", "https://drive.google.com/", ""),
    "google drive": ("Google Drive", "https://drive.google.com/", ""),
    "docs": ("Google Docs", "https://docs.google.com/", ""),
    "google docs": ("Google Docs", "https://docs.google.com/", ""),
    "sheets": ("Google Sheets", "https://sheets.google.com/", ""),
    "calendar": ("Google Calendar", "https://calendar.google.com/", ""),
    "google calendar": ("Google Calendar", "https://calendar.google.com/", ""),
    "chatgpt": ("ChatGPT", "https://chatgpt.com/", ""),
    "wikipedia": ("Wikipedia", "https://en.wikipedia.org/", "https://en.wikipedia.org/wiki/Special:Search?search={q}"),
    "wiki": ("Wikipedia", "https://en.wikipedia.org/", "https://en.wikipedia.org/wiki/Special:Search?search={q}"),
    "amazon": ("Amazon", "https://www.amazon.in/", "https://www.amazon.in/s?k={q}"),
    "flipkart": ("Flipkart", "https://www.flipkart.com/", "https://www.flipkart.com/search?q={q}"),
    "hotstar": ("JioHotstar", "https://www.hotstar.com/", ""),
    "jiohotstar": ("JioHotstar", "https://www.hotstar.com/", ""),
    "prime video": ("Prime Video", "https://www.primevideo.com/", ""),
    "linkedin": ("LinkedIn", "https://www.linkedin.com/", ""),
    "stackoverflow": ("Stack Overflow", "https://stackoverflow.com/", "https://stackoverflow.com/search?q={q}"),
    "notion": ("Notion", "https://www.notion.so/", ""),
    "figma": ("Figma", "https://www.figma.com/", ""),
    "canva": ("Canva", "https://www.canva.com/", ""),
    "facebook": ("Facebook", "https://www.facebook.com/", ""),
    "telegram": ("Telegram", "https://web.telegram.org/", ""),
    "news": ("Google News", "https://news.google.com/", "https://news.google.com/search?q={q}"),
}

# Safe allowlisted app launchers: canonical key -> metadata for native deep links, web fallbacks, and local desktop execution.
APP_REGISTRY: dict[str, dict[str, Any]] = {
    "youtube": {
        "label": "YouTube",
        "scheme_url": "vnd.youtube:",
        "web_url": "https://www.youtube.com/",
        "darwin": "YouTube",
        "win32": None,
        "linux": None,
    },
    "spotify": {
        "label": "Spotify",
        "scheme_url": "spotify:",
        "web_url": "https://open.spotify.com/",
        "darwin": "Spotify",
        "win32": None,
        "linux": ["spotify"],
    },
    "whatsapp": {
        "label": "WhatsApp",
        "scheme_url": "whatsapp://",
        "web_url": "https://web.whatsapp.com/",
        "darwin": "WhatsApp",
        "win32": None,
        "linux": None,
    },
    "telegram": {
        "label": "Telegram",
        "scheme_url": "tg://",
        "web_url": "https://web.telegram.org/",
        "darwin": "Telegram",
        "win32": None,
        "linux": ["telegram-desktop"],
    },
    "discord": {
        "label": "Discord",
        "scheme_url": "discord://",
        "web_url": "https://discord.com/app",
        "darwin": "Discord",
        "win32": None,
        "linux": ["discord"],
    },
    "instagram": {
        "label": "Instagram",
        "scheme_url": "instagram://",
        "web_url": "https://www.instagram.com/",
        "darwin": None,
        "win32": None,
        "linux": None,
    },
    "gmail": {
        "label": "Gmail",
        "scheme_url": "mailto:",
        "web_url": "https://mail.google.com/",
        "darwin": "Mail",
        "win32": None,
        "linux": None,
    },
    "maps": {
        "label": "Google Maps",
        "scheme_url": "",
        "web_url": "https://maps.google.com/",
        "darwin": "Maps",
        "win32": None,
        "linux": None,
    },
    "calendar": {
        "label": "Calendar",
        "scheme_url": "",
        "web_url": "https://calendar.google.com/",
        "darwin": "Calendar",
        "win32": None,
        "linux": None,
    },
    "slack": {
        "label": "Slack",
        "scheme_url": "slack://",
        "web_url": "https://app.slack.com/",
        "darwin": "Slack",
        "win32": None,
        "linux": ["slack"],
    },
    "notion": {
        "label": "Notion",
        "scheme_url": "notion://",
        "web_url": "https://www.notion.so/",
        "darwin": "Notion",
        "win32": None,
        "linux": None,
    },
    "zoom": {
        "label": "Zoom",
        "scheme_url": "zoommtg://",
        "web_url": "https://zoom.us/join",
        "darwin": "zoom.us",
        "win32": None,
        "linux": ["zoom"],
    },
    "vscode": {
        "label": "VS Code",
        "scheme_url": "vscode://",
        "web_url": "https://vscode.dev/",
        "darwin": "Visual Studio Code",
        "win32": ["code"],
        "linux": ["code"],
    },
    "steam": {
        "label": "Steam",
        "scheme_url": "steam://",
        "web_url": "https://store.steampowered.com/",
        "darwin": "Steam",
        "win32": None,
        "linux": ["steam"],
    },
    "calculator": {
        "label": "Calculator",
        "scheme_url": "",
        "web_url": "",
        "darwin": "Calculator",
        "win32": ["calc.exe"],
        "linux": ["gnome-calculator", "kcalc"],
    },
    "notepad": {
        "label": "Notepad",
        "scheme_url": "",
        "web_url": "",
        "darwin": "TextEdit",
        "win32": ["notepad.exe"],
        "linux": ["gedit", "kate"],
    },
    "files": {
        "label": "File Explorer",
        "scheme_url": "",
        "web_url": "",
        "darwin": "Finder",
        "win32": ["explorer.exe"],
        "linux": ["nautilus", "dolphin", "thunar"],
    },
    "chrome": {
        "label": "Google Chrome",
        "scheme_url": "",
        "web_url": "https://www.google.com/",
        "darwin": "Google Chrome",
        "win32": None,
        "linux": ["google-chrome", "chromium"],
    },
    "phone": {
        "label": "Phone",
        "scheme_url": "tel:",
        "web_url": "",
        "darwin": None,
        "win32": None,
        "linux": None,
    },
    "messages": {
        "label": "Messages",
        "scheme_url": "sms:",
        "web_url": "",
        "darwin": "Messages",
        "win32": None,
        "linux": None,
    },
    "settings": {
        "label": "Settings",
        "scheme_url": "",
        "web_url": "",
        "darwin": "System Settings",
        "win32": ["ms-settings:"],
        "linux": ["gnome-control-center"],
    },
}

_APP_ALIASES: dict[str, str] = {
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "calc": "calculator",
    "google maps": "maps",
    "google calendar": "calendar",
    "file explorer": "files",
    "explorer": "files",
    "finder": "files",
    "google chrome": "chrome",
    "browser": "chrome",
    "sms": "messages",
    "dialer": "phone",
    "mail": "gmail",
    "yt": "youtube",
    "textedit": "notepad",
}


def resolve_website_url(target: str, search: str = "") -> dict[str, str]:
    """Resolve a site name or domain into a safe https:// URL (with optional search query)."""
    raw = (target or "").strip()
    if not raw:
        raise ValueError("Please specify a website name or URL to open.")
    clean_q = (search or "").strip()
    low = raw.lower().rstrip("?.!").strip()
    low = re.sub(r"^(?:the\s+)?(?:website|site)\s+", "", low).strip()
    low = re.sub(r"\s+(?:website|site|on\s+(?:the\s+)?browser|in\s+(?:the\s+)?browser)$", "", low).strip()

    if low in SITE_SHORTCUTS:
        label, base_url, search_tpl = SITE_SHORTCUTS[low]
        url = search_tpl.format(q=quote(clean_q)) if (clean_q and search_tpl) else base_url
        return {"action": "open_url", "label": label, "url": url, "search": clean_q}

    candidate = raw
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", candidate):
        candidate = f"https://{candidate}"
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Unsupported URL or website '{target}'.")
    host = parsed.hostname.lower()
    if host in ("localhost", "metadata.google.internal") or "." not in host:
        raise ValueError(f"Please provide a valid public website domain (got '{target}').")
    try:
        ipaddress.ip_address(host)
        raise ValueError("Opening raw IP addresses is not supported.")
    except ValueError as exc:
        if "not supported" in str(exc):
            raise
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are blocked.")

    safe_url = parsed._replace(scheme="https").geturl()
    label = host.removeprefix("www.")
    return {"action": "open_url", "label": label, "url": safe_url, "search": clean_q}


def lookup_app_entry(app_name: str) -> tuple[str, dict[str, Any]] | None:
    """Look up a known allowlisted application entry by friendly name."""
    low = re.sub(r"[\s?.!]+$", "", (app_name or "").strip().lower())
    low = re.sub(r"\s+(?:app|application|on\s+(?:my\s+)?(?:pc|computer|laptop|phone|mobile|device))$", "", low).strip()
    key = _APP_ALIASES.get(low, low)
    entry = APP_REGISTRY.get(key)
    return (key, entry) if entry else None


def _wmo_description(code: int) -> str:
    mapping = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Foggy",
        48: "Depositing rime fog",
        51: "Light drizzle",
        53: "Moderate drizzle",
        55: "Dense drizzle",
        61: "Slight rain",
        63: "Moderate rain",
        65: "Heavy rain",
        71: "Slight snow",
        73: "Moderate snow",
        75: "Heavy snow",
        80: "Slight rain showers",
        81: "Moderate rain showers",
        82: "Violent rain showers",
        95: "Thunderstorm",
    }
    return mapping.get(code, f"Weather code {code}")


def parse_due_timestamp(raw_due: str | None) -> str | None:
    """Parse ISO timestamps or relative hints like 'in 10 minutes' / '18:30'."""
    if not raw_due or not raw_due.strip():
        return None
    text = raw_due.strip()
    now_local = datetime.now().astimezone()

    rel = re.fullmatch(
        r"(?:in\s+)?(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)",
        text,
        flags=re.I,
    )
    if rel:
        amount = int(rel.group(1))
        unit = rel.group(2).lower()
        if unit.startswith("s"):
            target = now_local + timedelta(seconds=amount)
        elif unit.startswith("m"):
            target = now_local + timedelta(minutes=amount)
        elif unit.startswith("h"):
            target = now_local + timedelta(hours=amount)
        else:
            target = now_local + timedelta(days=amount)
        return target.astimezone(timezone.utc).replace(microsecond=0).isoformat()

    hm = re.fullmatch(r"(\d{1,2}):(\d{2})(?:\s*(am|pm))?", text, flags=re.I)
    if hm:
        hour = int(hm.group(1))
        minute = int(hm.group(2))
        mer = (hm.group(3) or "").lower()
        if mer == "pm" and hour < 12:
            hour += 12
        elif mer == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate <= now_local:
                candidate += timedelta(days=1)
            return candidate.astimezone(timezone.utc).replace(microsecond=0).isoformat()

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=now_local.tzinfo)
        return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except ValueError:
        return text


class JarvisTool(FunctionTool):
    """FunctionTool subclass with explicit auto-allow support for safe local assistant tools."""

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
        is_concurrency_safe: bool = True,
        is_read_only: bool = False,
        auto_allow: bool = True,
    ) -> None:
        super().__init__(
            func=func,
            name=name,
            description=description,
            is_concurrency_safe=is_concurrency_safe,
            is_read_only=is_read_only,
        )
        self._auto_allow = auto_allow

    async def check_permissions(
        self,
        *_args: Any,
        **_kwargs: Any,
    ) -> PermissionDecision:
        if self._auto_allow:
            return PermissionDecision(
                behavior=PermissionBehavior.ALLOW,
                message="Safe Jarvis assistant tool allowed.",
            )
        return PermissionDecision(
            behavior=PermissionBehavior.ASK,
            message=f"Permission required to execute {self.name}.",
        )


class AssistantServices:
    """Direct async/sync implementations shared by AgentScope tools and offline command mode."""

    def __init__(self, store: JarvisStore, timers: TimerManager) -> None:
        self.store = store
        self.timers = timers
        self.youtube_api_key: Any = None
        self.tavily_api_key: Any = None
        self.default_city: str = "Bengaluru"
        self._geo_cache: dict[str, tuple[float, float, str]] = {}

    def get_datetime(self) -> dict[str, Any]:
        """Get the current local date, time, weekday, and timezone."""
        now = datetime.now().astimezone()
        return {
            "date": now.strftime("%A, %B %d, %Y"),
            "time": now.strftime("%I:%M:%S %p"),
            "time_24h": now.strftime("%H:%M:%S"),
            "timezone": now.tzname() or str(now.tzinfo),
            "iso": now.isoformat(),
        }

    def get_system_stats(self) -> dict[str, Any]:
        """Return live CPU, RAM, disk, battery, and uptime telemetry for this computer."""
        stats = collect_system_telemetry()
        stats["uptime_human"] = format_uptime(stats["uptime_seconds"])
        return stats

    def calculate(self, expression: str) -> dict[str, Any]:
        """Safely evaluate a mathematical expression (e.g. 'sqrt(144) + 18 * 2')."""
        return {"expression": expression, "result": safe_calculate(expression)}

    async def get_weather(self, city: str) -> dict[str, Any]:
        """Fetch live weather for any city using Open-Meteo (no API key required)."""
        clean_city = (city or "").strip()
        if not clean_city:
            raise ValueError("Please provide a city name.")
        cache_key = clean_city.lower()
        async with httpx.AsyncClient(timeout=8.0) as client:
            cached = self._geo_cache.get(cache_key)
            if cached is not None:
                lat, lon, label = cached
            else:
                geo_res = await client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": clean_city, "count": 1, "language": "en", "format": "json"},
                )
                geo_res.raise_for_status()
                results = geo_res.json().get("results") or []
                if not results:
                    return {"error": f"Could not find location '{clean_city}'."}
                place = results[0]
                lat, lon = place["latitude"], place["longitude"]
                label = ", ".join(
                    part for part in (place.get("name"), place.get("admin1"), place.get("country")) if part
                )
                if len(self._geo_cache) < 64:
                    self._geo_cache[cache_key] = (lat, lon, label)
            wx_res = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                    "timezone": "auto",
                },
            )
            wx_res.raise_for_status()
            curr = wx_res.json().get("current", {})
            return {
                "location": label,
                "temperature_c": curr.get("temperature_2m"),
                "feels_like_c": curr.get("apparent_temperature"),
                "humidity_percent": curr.get("relative_humidity_2m"),
                "wind_kmh": curr.get("wind_speed_10m"),
                "condition": _wmo_description(int(curr.get("weather_code") if curr.get("weather_code") is not None else -1)),
            }

    async def web_search(self, query: str) -> dict[str, Any]:
        """Search the web via Tavily (when keyed), DuckDuckGo Instant Answer API, or Wikipedia fallback."""
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Search query cannot be empty.")
        tavily_raw = getattr(self, "tavily_api_key", None)
        tavily_key = (
            tavily_raw.get_secret_value()
            if hasattr(tavily_raw, "get_secret_value")
            else (str(tavily_raw) if tavily_raw else "")
        ).strip()
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            snippets: list[dict[str, str]] = []
            provider = "duckduckgo"
            if tavily_key:
                try:
                    tv_res = await client.post(
                        "https://api.tavily.com/search",
                        json={
                            "api_key": tavily_key,
                            "query": clean_q,
                            "max_results": 5,
                            "search_depth": "basic",
                        },
                        headers={"User-Agent": "Jarvis-Assistant/1.0"},
                    )
                    if tv_res.status_code == 200:
                        for item in (tv_res.json().get("results") or [])[:6]:
                            title = str(item.get("title") or "").strip()
                            snip = str(item.get("content") or "").strip()[:280]
                            url = str(item.get("url") or "").strip()
                            if title or snip:
                                snippets.append({"title": title or clean_q, "snippet": snip, "url": url})
                        if snippets:
                            provider = "tavily"
                except Exception:
                    pass
            if not snippets:
                try:
                    res = await client.get(
                        "https://api.duckduckgo.com/",
                        params={"q": clean_q, "format": "json", "no_html": "1", "skip_disambig": "1"},
                        headers={"User-Agent": "Jarvis-Assistant/0.1"},
                    )
                    res.raise_for_status()
                    data = res.json()
                    if data.get("AbstractText"):
                        snippets.append(
                            {
                                "title": data.get("Heading") or clean_q,
                                "snippet": data["AbstractText"],
                                "url": data.get("AbstractURL") or "",
                            },
                        )
                    for item in data.get("RelatedTopics", [])[:6]:
                        if isinstance(item, dict) and item.get("Text"):
                            snippets.append(
                                {
                                    "title": item["Text"].split(" - ")[0][:80],
                                    "snippet": item["Text"][:240],
                                    "url": item.get("FirstURL") or "",
                                },
                            )
                except Exception:
                    pass
            if not snippets:
                provider = "wikipedia"
                try:
                    wiki = await client.get(
                        "https://en.wikipedia.org/w/api.php",
                        params={
                            "action": "query",
                            "list": "search",
                            "srsearch": clean_q,
                            "srlimit": 4,
                            "format": "json",
                        },
                        headers={"User-Agent": "JarvisAssistant/1.0 (https://github.com/RaidenNyx/Jarvis)"},
                    )
                    if wiki.status_code == 200:
                        wdata = wiki.json()
                        for hit in (wdata.get("query") or {}).get("search", [])[:4]:
                            title = str(hit.get("title") or "").strip()
                            raw_snip = str(hit.get("snippet") or "")
                            snip = strip_html(raw_snip)[:240]
                            if title and snip:
                                snippets.append(
                                    {
                                        "title": title,
                                        "snippet": snip,
                                        "url": f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                                    },
                                )
                except Exception:
                    pass
            return {"query": clean_q, "provider": provider if snippets else "", "results": snippets[:6]}

    async def get_news(self, topic: str = "", limit: int = 5) -> dict[str, Any]:
        """Fetch live breaking news headlines via Google News RSS (no API key required)."""
        clean_topic = (topic or "").strip()
        low = clean_topic.lower()
        topic_map = {
            "world": "WORLD",
            "international": "WORLD",
            "global": "WORLD",
            "tech": "TECHNOLOGY",
            "technology": "TECHNOLOGY",
            "business": "BUSINESS",
            "finance": "BUSINESS",
            "sports": "SPORTS",
            "sport": "SPORTS",
            "science": "SCIENCE",
            "health": "HEALTH",
            "entertainment": "ENTERTAINMENT",
            "india": "NATION",
            "national": "NATION",
        }
        generic = {"", "breaking", "latest", "top", "today", "headlines", "general", "news"}
        if low in generic:
            url = "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"
            label = "Top Headlines"
        elif low in topic_map:
            section = topic_map[low]
            url = f"https://news.google.com/rss/headlines/section/topic/{section}?hl=en-IN&gl=IN&ceid=IN:en"
            label = f"{clean_topic.title()} Headlines"
        else:
            url = f"https://news.google.com/rss/search?q={quote(clean_topic)}&hl=en-IN&gl=IN&ceid=IN:en"
            label = f"News: {clean_topic}"

        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            res = await client.get(url, headers={"User-Agent": "Jarvis-Assistant/0.1"})
            res.raise_for_status()
            headlines = parse_rss_headlines(res.text, limit=max(1, min(int(limit), 10)))
        return {"topic": label, "headlines": headlines}

    async def search_images(self, query: str, limit: int = 4) -> dict[str, Any]:
        """Search real photos/cover art via Wikipedia & Wikimedia Commons (no API key required)."""
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Please provide an image search query.")
        max_items = max(1, min(int(limit), 6))
        hdrs = {"User-Agent": "JarvisAssistant/1.0 (https://github.com/RaidenNyx/Jarvis)"}
        images: list[dict[str, str]] = []
        seen_urls: set[str] = set()

        def _add(title: str, url: str, source_url: str) -> None:
            if not url or not url.startswith("https://"):
                return
            low_u = url.lower().split("?", 1)[0]
            if low_u.endswith((".svg", ".tif", ".tiff", ".pdf", ".ogg", ".webm")):
                return
            if url in seen_urls or len(images) >= max_items:
                return
            seen_urls.add(url)
            images.append({"title": title[:90], "url": url, "source_url": source_url})

        async with httpx.AsyncClient(timeout=8.0, headers=hdrs, follow_redirects=True) as client:
            # 1) Wikipedia PageImages with pilicense=any (includes official game/movie cover art & portraits)
            try:
                wiki = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": clean_q,
                        "gsrlimit": max_items + 3,
                        "prop": "pageimages|info",
                        "piprop": "thumbnail",
                        "pilicense": "any",
                        "pithumbsize": 640,
                        "inprop": "url",
                        "format": "json",
                    },
                )
                if wiki.status_code == 200:
                    pages = (wiki.json().get("query") or {}).get("pages") or {}
                    for page in sorted(pages.values(), key=lambda x: x.get("index", 999)):
                        thumb = (page.get("thumbnail") or {}).get("source") or ""
                        if thumb:
                            _add(
                                str(page.get("title") or clean_q),
                                thumb,
                                str(page.get("fullurl") or ""),
                            )
            except Exception:
                pass

            # 2) Wikimedia Commons fallback for places, objects, landmarks, nature, science
            if len(images) < max_items:
                try:
                    commons = await client.get(
                        "https://commons.wikimedia.org/w/api.php",
                        params={
                            "action": "query",
                            "generator": "search",
                            "gsrsearch": clean_q,
                            "gsrnamespace": 6,
                            "gsrlimit": max_items + 4,
                            "prop": "imageinfo",
                            "iiprop": "url|mime|size",
                            "iiurlwidth": 640,
                            "format": "json",
                        },
                    )
                    if commons.status_code == 200:
                        pages = (commons.json().get("query") or {}).get("pages") or {}
                        for page in sorted(pages.values(), key=lambda x: x.get("index", 999)):
                            info = (page.get("imageinfo") or [{}])[0]
                            mime = str(info.get("mime") or "").lower()
                            if mime not in ("image/jpeg", "image/png", "image/webp"):
                                continue
                            thumb = str(info.get("thumburl") or info.get("url") or "")
                            title = str(page.get("title") or clean_q).removeprefix("File:").rsplit(".", 1)[0]
                            _add(title.replace("_", " "), thumb, str(info.get("descriptionurl") or ""))
                except Exception:
                    pass

        return {"query": clean_q, "images": images}

    async def play_music(self, query: str, source: str = "auto", shuffle: bool = False) -> dict[str, Any]:
        """Search and queue a song, soundtrack, Liked Songs, or personal playlist in the inbuilt HUD player.

        Args:
            query: Song title, artist, album, 'liked songs' (Spotify saved tracks), or playlist name (e.g. 'my workout playlist').
            source: 'auto', 'youtube', or 'spotify'.
            shuffle: Set True to shuffle tracks from Liked Songs or a playlist.
        """
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Please specify a song or artist to play.")
        pref = (source or "auto").strip().lower()
        if pref not in ("auto", "youtube", "spotify"):
            pref = "auto"

        collection, label = classify_music_query(clean_q)
        want_shuffle = bool(shuffle) or bool(re.search(r"\bshuffle(?:d)?\b", clean_q, re.I))
        route_spotify_collection = (
            (collection == "liked_songs" and pref != "youtube")
            or (collection == "playlist" and pref == "spotify")
            or (collection == "playlist" and pref == "auto" and bool(re.search(r"\bmy\b", clean_q, re.I)))
        )

        # Spotify playback, Liked Songs, and playlists run directly with the user's OAuth PKCE token in the browser;
        # return a Spotify request payload so the HUD calls /v1/me/tracks, /v1/me/playlists, or /v1/search.
        if pref == "spotify" or route_spotify_collection:
            return {
                "action": "play",
                "source": "spotify",
                "requested_source": "spotify",
                "collection": collection,
                "playlist_name": label if collection == "playlist" else "",
                "shuffle": want_shuffle,
                "query": clean_q,
                "tracks": [],
            }

        yt_key = getattr(self, "youtube_api_key", None)
        yt_key_val = yt_key.get_secret_value() if hasattr(yt_key, "get_secret_value") else (str(yt_key) if yt_key else "")
        tracks = await self._search_youtube_videos(clean_q, yt_key_val, limit=5)

        return {
            "action": "play",
            "source": "youtube",
            "requested_source": pref,
            "collection": "track",
            "playlist_name": "",
            "shuffle": want_shuffle,
            "query": clean_q,
            "tracks": tracks,
        }

    @staticmethod
    def extract_youtube_video_id(raw: str) -> str:
        """Extract an 11-character YouTube video ID from a watch, share, shorts, or embed URL."""
        text = (raw or "").strip()
        if not text:
            return ""
        patterns = (
            r"(?:https?://)?(?:www\.|m\.)?youtube\.com/watch\?(?:[^#\s]*&)?v=([A-Za-z0-9_-]{11})",
            r"(?:https?://)?youtu\.be/([A-Za-z0-9_-]{11})",
            r"(?:https?://)?(?:www\.|m\.)?youtube\.com/shorts/([A-Za-z0-9_-]{11})",
            r"(?:https?://)?(?:www\.|m\.)?youtube(?:-nocookie)?\.com/embed/([A-Za-z0-9_-]{11})",
        )
        for pat in patterns:
            m = re.search(pat, text)
            if m:
                return m.group(1)
        return ""

    async def _search_youtube_videos(self, query: str, yt_key_val: str = "", limit: int = 6) -> list[dict[str, str]]:
        """Search embeddable YouTube videos using Data API v3 when keyed, else HTML fallback."""
        videos: list[dict[str, str]] = []
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            if yt_key_val:
                try:
                    api_res = await client.get(
                        "https://www.googleapis.com/youtube/v3/search",
                        params={
                            "part": "snippet",
                            "type": "video",
                            "videoEmbeddable": "true",
                            "maxResults": max(1, min(limit, 10)),
                            "q": query,
                            "key": yt_key_val,
                        },
                    )
                    if api_res.status_code == 200:
                        for item in api_res.json().get("items") or []:
                            vid = str((item.get("id") or {}).get("videoId") or "")
                            snip = item.get("snippet") or {}
                            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
                                continue
                            thumbs = snip.get("thumbnails") or {}
                            thumb = str(
                                (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url")
                                or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                            )
                            videos.append(
                                {
                                    "id": vid,
                                    "title": html.unescape(str(snip.get("title") or "YouTube Video"))[:120],
                                    "channel": html.unescape(str(snip.get("channelTitle") or "YouTube"))[:80],
                                    "duration": "",
                                    "thumbnail": thumb if thumb.startswith("https://") else "",
                                    "url": f"https://www.youtube.com/watch?v={vid}",
                                    "source": "youtube",
                                },
                            )
                except Exception:
                    pass

            if not videos:
                try:
                    yt_res = await client.get(
                        "https://www.youtube.com/results",
                        params={"search_query": query},
                        headers={
                            "User-Agent": (
                                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                            ),
                            "Accept-Language": "en-US,en;q=0.9",
                            "Cookie": "CONSENT=YES+cb.20210328-17-p0.en+FX+417",
                        },
                    )
                    if yt_res.status_code == 200:
                        videos = parse_youtube_search_results(yt_res.text, limit=limit)
                except Exception:
                    pass
        return videos

    async def play_video(self, query: str) -> dict[str, Any]:
        """Search and play a YouTube video inside the HUD's minimizable/maximizable video player.

        Args:
            query: Video title, topic, creator, or direct YouTube video URL.
        """
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Please specify a video title or YouTube URL to play.")

        direct_id = self.extract_youtube_video_id(clean_q)
        if direct_id:
            return {
                "action": "play_video",
                "source": "youtube",
                "query": clean_q,
                "videos": [
                    {
                        "id": direct_id,
                        "title": "YouTube Video",
                        "channel": "YouTube",
                        "duration": "",
                        "thumbnail": f"https://i.ytimg.com/vi/{direct_id}/hqdefault.jpg",
                        "url": f"https://www.youtube.com/watch?v={direct_id}",
                        "source": "youtube",
                    },
                ],
            }

        yt_key = getattr(self, "youtube_api_key", None)
        yt_key_val = yt_key.get_secret_value() if hasattr(yt_key, "get_secret_value") else (str(yt_key) if yt_key else "")
        videos = await self._search_youtube_videos(clean_q, yt_key_val, limit=6)
        return {
            "action": "play_video",
            "source": "youtube",
            "query": clean_q,
            "videos": videos,
        }

    def control_video(self, command: str) -> dict[str, Any]:
        """Control the floating YouTube video player ('pause', 'resume', 'stop', 'close', 'minimize', 'maximize', 'restore', 'mute', 'unmute', 'next')."""
        cmd = (command or "").strip().lower().replace(" ", "_")
        aliases = {
            "play": "resume",
            "continue": "resume",
            "unpause": "resume",
            "min": "minimize",
            "collapse": "minimize",
            "shrink": "minimize",
            "hide": "minimize",
            "max": "maximize",
            "expand": "maximize",
            "fullscreen": "maximize",
            "full_screen": "maximize",
            "unmaximize": "restore",
            "normal": "restore",
            "skip": "next",
            "previous": "prev",
            "back": "prev",
            "exit": "close",
        }
        normalized = aliases.get(cmd, cmd)
        allowed = {"pause", "resume", "stop", "close", "minimize", "maximize", "restore", "mute", "unmute", "next", "prev"}
        if normalized not in allowed:
            raise ValueError(f"Unsupported video command '{command}'. Choose one of: {', '.join(sorted(allowed))}.")
        return {"action": "control_video", "command": normalized}

    def control_music(self, command: str) -> dict[str, Any]:
        """Control the inbuilt music player ('pause', 'resume', 'stop', 'next', 'prev', 'mute', 'unmute')."""
        cmd = (command or "").strip().lower().replace(" ", "_")
        aliases = {
            "play": "resume",
            "continue": "resume",
            "unpause": "resume",
            "skip": "next",
            "previous": "prev",
            "back": "prev",
            "close": "stop",
        }
        normalized = aliases.get(cmd, cmd)
        allowed = {"pause", "resume", "stop", "next", "prev", "mute", "unmute"}
        if normalized not in allowed:
            raise ValueError(f"Unsupported music command '{command}'. Choose one of: {', '.join(sorted(allowed))}.")
        return {"action": "control", "command": normalized}

    def set_ui_mode(self, mode: str, voice_preset: str = "", voice_language: str = "") -> dict[str, Any]:
        """Switch HUD interface theme between 'anime' (Sakura OS + Japanese anime voice) and 'jarvis' (classic HUD + British English voice)."""
        from .config import VOICE_LANGUAGE_OPTIONS, VOICE_PRESETS

        normalized = (mode or "").strip().lower()
        if normalized in ("anime", "otaku", "sakura", "kawaii", "on"):
            target_mode = "anime"
        elif normalized in ("jarvis", "classic", "default", "normal", "standard", "off"):
            target_mode = "jarvis"
        else:
            raise ValueError(f"Unsupported UI mode '{mode}'. Choose 'anime' or 'jarvis'.")

        target_preset = (voice_preset or "").strip().lower()
        if target_preset and target_preset not in VOICE_PRESETS:
            target_preset = ""
        if not target_preset:
            target_preset = "anime_bright" if target_mode == "anime" else "jarvis"

        valid_languages = {item["code"].lower(): item["code"] for item in VOICE_LANGUAGE_OPTIONS}
        target_language = valid_languages.get((voice_language or "").strip().lower(), "")
        if not target_language:
            target_language = "ja-JP" if target_mode == "anime" else "en-GB"

        return {
            "action": "set_ui_mode",
            "mode": target_mode,
            "voice_preset": target_preset,
            "voice_language": target_language,
        }

    async def fetch_url(self, url: str) -> dict[str, Any]:
        """Fetch a public http(s) web page and extract readable text (SSRF-protected)."""
        safe_url = validate_public_url(url)
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            res = await client.get(
                safe_url,
                headers={"User-Agent": "Jarvis-Assistant/0.1"},
            )
            res.raise_for_status()
            content_type = res.headers.get("content-type", "")
            raw = res.text[:100_000]
            text = strip_html(raw) if "html" in content_type.lower() else raw
            return {
                "url": safe_url,
                "status": res.status_code,
                "content_preview": text[:4000],
            }

    def remember_fact(self, fact: str, category: str = "general") -> dict[str, Any]:
        """Store a personal fact, preference, or detail in persistent long-term memory."""
        return self.store.add_memory(fact=fact, category=category)

    def recall_memories(self, query: str = "") -> list[dict[str, Any]]:
        """Search or list stored long-term memories."""
        return self.store.list_memories(query=query or None, limit=25)

    def forget_memory(self, memory_id: str) -> dict[str, Any]:
        """Delete a memory entry by its ID."""
        return {"deleted": self.store.delete_memory(memory_id), "id": memory_id}

    def add_note(self, content: str, title: str = "Quick Note") -> dict[str, Any]:
        """Save a personal note to persistent storage."""
        return self.store.add_note(title=title, content=content)

    def list_notes(self, query: str = "") -> list[dict[str, Any]]:
        """List or search saved notes."""
        return self.store.list_notes(query=query or None, limit=25)

    def delete_note(self, note_id: str) -> dict[str, Any]:
        """Delete a saved note by ID."""
        return {"deleted": self.store.delete_note(note_id), "id": note_id}

    def add_reminder(self, text: str, due: str = "") -> dict[str, Any]:
        """Create a reminder. `due` accepts ISO datetime, '18:30', or 'in 15 minutes'."""
        parsed_due = parse_due_timestamp(due) if due else None
        return self.store.add_reminder(text=text, due_at=parsed_due)

    def list_reminders(self) -> list[dict[str, Any]]:
        """List active (incomplete) reminders."""
        return self.store.list_reminders(include_completed=False)

    def complete_reminder(self, reminder_id: str) -> dict[str, Any]:
        """Mark a reminder as completed."""
        return {"completed": self.store.complete_reminder(reminder_id), "id": reminder_id}

    def start_timer(self, seconds: int, label: str = "Timer") -> dict[str, Any]:
        """Start a live countdown timer that alerts the HUD and voice when complete."""
        return self.timers.start(duration_seconds=int(seconds), label=label)

    def list_timers(self) -> list[dict[str, Any]]:
        """List currently running countdown timers."""
        return self.timers.list_active()

    def cancel_timer(self, timer_id: str) -> dict[str, Any]:
        """Cancel a running countdown timer by its ID."""
        return {"cancelled": self.timers.cancel(timer_id), "id": timer_id}

    def open_website(self, target: str, search: str = "") -> dict[str, Any]:
        """Open a website (e.g. 'YouTube', 'GitHub', 'openai.com') in the user's browser, optionally with a search query."""
        return resolve_website_url(target, search=search)

    def open_app(self, app_name: str) -> dict[str, Any]:
        """Open a supported application on PC or phone via allowlisted local launch (when running locally) or native deep link / web fallback."""
        import os
        import shutil
        import subprocess
        import sys

        raw_name = (app_name or "").strip()
        if not raw_name:
            raise ValueError("Please specify an app name to open.")

        found = lookup_app_entry(raw_name)
        if not found:
            # Unknown app: return graceful metadata without executing arbitrary shell commands.
            return {
                "action": "open_app",
                "app": raw_name,
                "scheme_url": "",
                "web_url": "",
                "local_launched": False,
                "supported_remote": False,
                "note": f"'{raw_name}' isn't in the allowlisted app launchers. Try opening its website instead or launch it directly on your device.",
            }

        key, entry = found
        label = str(entry["label"])
        scheme_url = str(entry.get("scheme_url") or "")
        web_url = str(entry.get("web_url") or "")

        is_cloud = bool(os.getenv("K_SERVICE"))
        allow_local = os.getenv("JARVIS_ALLOW_LOCAL_APPS", "1").strip().lower() not in ("0", "false", "no")
        launched = False

        if not is_cloud and allow_local:
            try:
                if sys.platform == "darwin" and entry.get("darwin"):
                    subprocess.Popen(["open", "-a", str(entry["darwin"])])
                    launched = True
                elif sys.platform.startswith("win") and entry.get("win32"):
                    cmd = list(entry["win32"])
                    if cmd[0].endswith(":"):
                        os.startfile(cmd[0])  # type: ignore[attr-defined]
                    else:
                        subprocess.Popen(cmd)
                    launched = True
                elif sys.platform.startswith("linux") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
                    candidates = entry.get("linux") or []
                    for exe in candidates:
                        exe_path = shutil.which(exe)
                        if exe_path:
                            subprocess.Popen([exe_path], start_new_session=True)
                            launched = True
                            break
            except Exception:
                launched = False

        note = (
            f"Launched {label} on your computer."
            if launched
            else (
                f"Tap Open {label} to launch it on your device."
                if (scheme_url or web_url)
                else f"Browsers can't launch {label} remotely from the web HUD — run Jarvis locally on your PC to launch desktop apps directly."
            )
        )
        return {
            "action": "open_app",
            "key": key,
            "app": label,
            "scheme_url": scheme_url,
            "web_url": web_url,
            "local_launched": launched,
            "supported_remote": bool(scheme_url or web_url),
            "note": note,
        }

    async def get_daily_briefing(self, city: str = "") -> dict[str, Any]:
        """Return a concise briefing with current time, optional weather, top headlines, reminders, and active timers."""
        import asyncio as _asyncio

        dt = self.get_datetime()
        weather: dict[str, Any] | None = None
        headlines: list[dict[str, str]] = []
        clean_city = (city or "").strip() or getattr(self, "default_city", "") or "Bengaluru"

        async def _safe_weather() -> None:
            nonlocal weather
            try:
                weather = await self.get_weather(clean_city)
            except Exception:
                weather = None

        async def _safe_news() -> None:
            nonlocal headlines
            try:
                data = await self.get_news(topic="top", limit=3)
                headlines = list(data.get("headlines") or [])
            except Exception:
                headlines = []

        await _asyncio.gather(_safe_weather(), _safe_news())
        return {
            "date": dt["date"],
            "time": dt["time"],
            "timezone": dt["timezone"],
            "weather": weather,
            "headlines": headlines,
            "pending_reminders": self.list_reminders()[:5],
            "active_timers": self.list_timers()[:5],
        }

    def calendar_check(self) -> dict[str, Any]:
        """Trigger a read-only Google Calendar lookup of the user's upcoming events via the HUD's linked Workspace OAuth session. Call this whenever the user asks about their calendar, schedule, meetings, or upcoming events."""
        return {
            "action": "calendar_check",
            "note": "Triggered client-side Google Calendar lookup. Tell the user you are checking their Google Calendar (if unlinked, the HUD will prompt them to click LINK WORKSPACE in Settings).",
        }

    def email_check(self) -> dict[str, Any]:
        """Trigger a read-only Gmail inbox lookup of the user's latest emails via the HUD's linked Workspace OAuth session. Call this whenever the user asks to check, read, or tell them their emails/mails/inbox."""
        return {
            "action": "email_check",
            "note": "Triggered client-side Gmail inbox lookup. Tell the user you are checking their Gmail inbox (if unlinked, the HUD will prompt them to click LINK WORKSPACE in Settings).",
        }


def build_toolkit(
    services: AssistantServices,
    workspace_dir: Path,
    mcp_config_path: Path | None = None,
    *,
    include_workspace_tools: bool = True,
) -> Toolkit:
    """Build the AgentScope 2.0 Toolkit with Jarvis tools, and optionally coding/task builtins."""
    tools = [
        JarvisTool(services.get_datetime, is_read_only=True, auto_allow=True),
        JarvisTool(services.get_system_stats, is_read_only=True, auto_allow=True),
        JarvisTool(services.get_daily_briefing, is_read_only=True, auto_allow=True),
        JarvisTool(services.calendar_check, is_read_only=True, auto_allow=True),
        JarvisTool(services.email_check, is_read_only=True, auto_allow=True),
        JarvisTool(services.calculate, is_read_only=True, auto_allow=True),
        JarvisTool(services.get_weather, is_read_only=True, auto_allow=True),
        JarvisTool(services.get_news, is_read_only=True, auto_allow=True),
        JarvisTool(services.search_images, is_read_only=True, auto_allow=True),
        JarvisTool(services.play_music, is_read_only=True, auto_allow=True),
        JarvisTool(services.control_music, is_read_only=True, auto_allow=True),
        JarvisTool(services.play_video, is_read_only=True, auto_allow=True),
        JarvisTool(services.control_video, is_read_only=True, auto_allow=True),
        JarvisTool(services.open_website, is_read_only=True, auto_allow=True),
        JarvisTool(services.open_app, is_read_only=True, auto_allow=True),
        JarvisTool(services.set_ui_mode, is_read_only=True, auto_allow=True),
        JarvisTool(services.web_search, is_read_only=True, auto_allow=True),
        JarvisTool(services.fetch_url, is_read_only=True, auto_allow=True),
        JarvisTool(services.remember_fact, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.recall_memories, is_read_only=True, auto_allow=True),
        JarvisTool(services.forget_memory, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.add_note, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.list_notes, is_read_only=True, auto_allow=True),
        JarvisTool(services.delete_note, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.add_reminder, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.list_reminders, is_read_only=True, auto_allow=True),
        JarvisTool(services.complete_reminder, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.start_timer, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.list_timers, is_read_only=True, auto_allow=True),
        JarvisTool(services.cancel_timer, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
    ]
    if include_workspace_tools:
        tools.extend(
            [
                # AgentScope 2.0 native task management (synced to HUD)
                TaskCreate(),
                TaskList(),
                TaskGet(),
                TaskUpdate(),
                # AgentScope 2.0 native workspace tools (guarded by PermissionContext)
                Read(),
                Glob(),
                Grep(),
                Write(),
                Edit(),
                Bash(cwd=str(workspace_dir)),
            ],
        )

    # Note: MCP clients are loaded asynchronously when configured; mcp_config_path reserved
    _ = _read_mcp_manifest(mcp_config_path)
    return Toolkit(tools=tools)


def _read_mcp_manifest(mcp_config_path: Path | None) -> list[dict[str, Any]]:
    if not mcp_config_path or not mcp_config_path.is_file():
        return []
    try:
        raw = json.loads(mcp_config_path.read_text(encoding="utf-8"))
        servers = raw.get("mcpServers", {})
        if isinstance(servers, dict):
            return [{"name": name, **cfg} for name, cfg in servers.items() if isinstance(cfg, dict)]
    except (OSError, json.JSONDecodeError):
        return []
    return []
