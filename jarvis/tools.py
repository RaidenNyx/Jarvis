"""Personal assistant tools, safety guards, and AgentScope 2.0 Toolkit builder."""

from __future__ import annotations

import ast
import asyncio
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
from urllib.parse import parse_qs, quote, quote_plus, urljoin, urlparse
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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


def _strip_thousands_commas(raw: str) -> str:
    """Strip thousands separators like 1,000 while keeping commas in 2-arg calls like round(1,100)."""
    sentinel = "\x00"
    protected = re.sub(
        r"\b(round|log)\(\s*([^,()]+),(\d{3})\s*\)",
        lambda m: f"{m.group(1)}({m.group(2)}{sentinel}{m.group(3)})",
        raw,
        flags=re.I,
    )
    cleaned = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", protected)
    return cleaned.replace(sentinel, ",")


def safe_calculate(expression: str) -> float | int:
    """Safely evaluate a mathematical expression via AST without using eval()."""
    if "\x00" in expression:
        raise ValueError("Invalid character in mathematical expression.")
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
    # Strip thousands-separator commas inside numbers (e.g., 1,200.5 -> 1200.5) without breaking round(1,100)
    expr = _strip_thousands_commas(expr)
    # Support "15% of (100+200)", "15% of 200", and standalone postfix "50%" without breaking modulo ("10 % 3")
    expr = re.sub(
        r"(\d+(?:\.\d+)?)\s*%\s+of\s+(?=\()",
        r"(\1/100)*",
        expr,
        flags=re.I,
    )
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
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.Name) and node.id.lower() in _SAFE_CONSTS:
            return _SAFE_CONSTS[node.id.lower()]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARYOPS:
            return _SAFE_UNARYOPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINOPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(left, bool) or isinstance(right, bool):
                raise ValueError("Boolean operands are not allowed.")
            if isinstance(node.op, ast.Pow):
                if abs(right) > 1000:
                    raise ValueError("Exponent is too large.")
                if right > 0:
                    if isinstance(left, int):
                        left_bits = max(1, abs(left).bit_length())
                    else:
                        abs_left = abs(float(left))
                        if not math.isfinite(abs_left):
                            raise ValueError("Base is too large.")
                        left_bits = 1 if abs_left <= 1.0 else max(1, math.ceil(math.log2(abs_left)))
                    if left_bits * right > 4096:
                        raise ValueError("Exponentiation result is too large.")
                    if isinstance(left, float) and abs_left > 1.0 and right * math.log10(abs_left) > 308:
                        raise ValueError("Floating-point exponentiation overflow.")
            val = _SAFE_BINOPS[type(node.op)](left, right)
            if isinstance(val, int) and abs(val).bit_length() > 4096:
                raise ValueError("Intermediate integer result is too large.")
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError("Mathematical result is not finite.")
            return val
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
            val = fn(*args)
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError("Mathematical result is not finite.")
            return val
        raise ValueError("Unsupported syntax in mathematical expression.")

    result = _eval(tree)
    if isinstance(result, float) and not math.isfinite(result):
        raise ValueError("Mathematical result is not finite.")
    if isinstance(result, float) and result.is_integer():
        return int(result)
    if isinstance(result, float):
        return round(result, 10)
    return result


def _is_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        elif ip_obj.sixtofour is not None and not ip_obj.sixtofour.is_global:
            return False
        elif ip_obj.teredo is not None:
            server_ip, client_ip = ip_obj.teredo
            if not server_ip.is_global or not client_ip.is_global:
                return False
    return bool(
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def _resolve_and_validate_public_ips(url: str) -> tuple[str, str, int, list[str]]:
    """Validate URL scheme/host and resolve to verified globally routable IP addresses."""
    clean_url = (url or "").strip()
    if not clean_url or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean_url):
        raise ValueError("Only valid http:// or https:// URLs are allowed.")
    parsed = urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only valid http:// or https:// URLs are allowed.")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are blocked.")
    try:
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError(f"Invalid port in URL: {exc}") from exc
    host = parsed.hostname
    host_low = host.lower().rstrip(".")
    if (
        not host_low
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in host)
        or host_low in ("localhost", "metadata.google.internal")
        or host_low.endswith(".localhost")
    ):
        raise ValueError("Fetching local or metadata hosts is blocked.")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host '{host}': {exc}") from exc
    if not infos:
        raise ValueError(f"Could not resolve host '{host}'.")
    validated_ips: list[str] = []
    seen: set[str] = set()
    for info in infos:
        ip_str = info[4][0]
        if "%" in ip_str:
            raise ValueError(f"Refusing to fetch scoped IP address ({ip_str}).")
        ip_obj = ipaddress.ip_address(ip_str)
        if not _is_public_ip(ip_obj):
            raise ValueError(f"Refusing to fetch non-public IP address ({ip_str}).")
        if ip_str not in seen:
            seen.add(ip_str)
            validated_ips.append(ip_str)
    return clean_url, host, port, validated_ips


def validate_public_url(url: str) -> str:
    """Ensure a URL uses http(s) and does not resolve to private/CGNAT/loopback addresses."""
    clean_url, _, _, _ = _resolve_and_validate_public_ips(url)
    return clean_url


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
    # Only strip standalone leading/trailing shuffle command modifiers so "my shuffle playlist" keeps its name.
    low = re.sub(r"^shuffle(?:d)?\s+", "", low).strip()
    low = re.sub(r"\s+shuffle(?:d)?$", "", low).strip()
    low = re.sub(r"^(?:songs?|music|tracks?)\s+(?:from|in)\s+", "", low).strip()
    low = re.sub(r"^(?:my|the)\s+", "", low).strip()
    cleaned_no_pl = re.sub(r"\s+playlist$", "", low).strip()

    if re.fullmatch(
        r"(?:liked(?:\s+songs|\s+tracks|\s+music)?|saved(?:\s+songs|\s+tracks|\s+music)?|my\s+library|library|favou?rites?(?:\s+songs|\s+tracks)?)",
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
    "flow music": ("Google Flow Music", "https://flowmusic.google/", ""),
    "flowmusic": ("Google Flow Music", "https://flowmusic.google/", ""),
    "google flow music": ("Google Flow Music", "https://flowmusic.google/", ""),
    "producer ai": ("Google Flow Music", "https://flowmusic.google/", ""),
    "kokoro": ("KOKORO 心", "https://raidennyx.github.io/kokoro/", "https://raidennyx.github.io/kokoro/search?q={q}"),
    "kokoro anime": ("KOKORO 心 Anime", "https://raidennyx.github.io/kokoro/anime", "https://raidennyx.github.io/kokoro/search?q={q}"),
    "kokoro radio": ("KOKORO RADIO 心ラジオ", "https://raidennyx.github.io/kokoro/music", ""),
    "kokoro music": ("KOKORO RADIO 心ラジオ", "https://raidennyx.github.io/kokoro/music", ""),
    "kokoro library": ("KOKORO 心 My Library", "https://raidennyx.github.io/kokoro/library", ""),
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

    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError(f"Unsupported URL or website '{target}'.")
    candidate = raw
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d+(?:[/?#]|$))", candidate) and not re.match(
        r"^https?://", candidate, re.I
    ):
        raise ValueError(f"Unsupported URL scheme in '{target}'.")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", candidate):
        candidate = f"https://{candidate}"
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Unsupported URL or website '{target}'.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in URL '{target}': {exc}") from exc
    host = parsed.hostname.lower()
    host_stripped = host.rstrip(".")
    if (
        not host_stripped
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in host)
        or host_stripped in ("localhost", "metadata.google.internal")
        or host_stripped.endswith(".localhost")
        or "." not in host_stripped
        or any(label == "" for label in host_stripped.split("."))
    ):
        raise ValueError(f"Please provide a valid public website domain (got '{target}').")
    try:
        ipaddress.ip_address(host_stripped)
        raise ValueError("Opening raw IP addresses is not supported.")
    except ValueError as exc:
        if "not supported" in str(exc):
            raise
    try:
        socket.inet_aton(host_stripped)
        raise ValueError("Opening raw IP addresses is not supported.")
    except OSError:
        pass
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are blocked.")

    safe_url = parsed._replace(scheme="https").geturl()
    label = host_stripped.removeprefix("www.")
    return {"action": "open_url", "label": label, "url": safe_url, "search": clean_q}


def lookup_app_entry(app_name: str) -> tuple[str, dict[str, Any]] | None:
    """Look up a known allowlisted application entry by friendly name."""
    low = re.sub(r"[\s?.!]+$", "", (app_name or "").strip().lower())
    low = re.sub(r"^the\s+", "", low).strip()
    suffix_re = re.compile(
        r"\s+(?:app|application|on\s+(?:my\s+)?(?:pc|computer|laptop|phone|mobile|device))$",
        re.I,
    )
    while True:
        nxt = suffix_re.sub("", low).strip()
        if nxt == low:
            break
        low = nxt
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
        56: "Light freezing drizzle",
        57: "Dense freezing drizzle",
        61: "Slight rain",
        63: "Moderate rain",
        65: "Heavy rain",
        66: "Light freezing rain",
        67: "Heavy freezing rain",
        71: "Slight snow",
        73: "Moderate snow",
        75: "Heavy snow",
        77: "Snow grains",
        80: "Slight rain showers",
        81: "Moderate rain showers",
        82: "Violent rain showers",
        85: "Slight snow showers",
        86: "Heavy snow showers",
        95: "Thunderstorm",
        96: "Thunderstorm with slight hail",
        99: "Thunderstorm with heavy hail",
    }
    return mapping.get(code, f"Weather code {code}")


def parse_due_timestamp(
    raw_due: str | None,
    now: datetime | None = None,
    tz_name: str | None = None,
) -> str | None:
    """Parse ISO timestamps, 'tomorrow at 9am', '18:30', or relative hints like '1h 30m'.

    Returns a UTC ISO-8601 string, or None when empty or unparseable.
    """
    if not raw_due or not raw_due.strip():
        return None
    text = raw_due.strip()
    if tz_name:
        try:
            target_tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown timezone '{tz_name}'.") from exc
    elif now is not None and now.tzinfo is not None:
        target_tz = now.tzinfo
    else:
        target_tz = datetime.now().astimezone().tzinfo
    if now is None:
        now_local = datetime.now(tz=target_tz)
    elif now.tzinfo is None:
        now_local = now.replace(tzinfo=target_tz)
    else:
        now_local = now.astimezone(target_tz)

    rel_body = re.sub(r"^in\s+", "", text, flags=re.I).strip()
    unit_pat = r"(?:s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)"
    if re.fullmatch(
        rf"(?:\d+\s*{unit_pat}(?:\s*,?\s*(?:and\s+)?|\s+))*\d+\s*{unit_pat}",
        rel_body,
        flags=re.I,
    ):
        delta = timedelta()
        for pm in re.finditer(rf"(\d+)\s*({unit_pat})\b", rel_body, flags=re.I):
            amount = int(pm.group(1))
            unit = pm.group(2).lower()
            try:
                if unit.startswith("s"):
                    delta += timedelta(seconds=amount)
                elif unit.startswith("m"):
                    delta += timedelta(minutes=amount)
                elif unit.startswith("h"):
                    delta += timedelta(hours=amount)
                else:
                    delta += timedelta(days=amount)
            except OverflowError:
                return None
        if delta.total_seconds() <= 0:
            return None
        try:
            return (now_local + delta).astimezone(timezone.utc).replace(microsecond=0).isoformat()
        except OverflowError:
            return None

    day_hm = re.fullmatch(
        r"(?:(today|tomorrow)\s+)?(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
        text,
        flags=re.I,
    )
    if day_hm and (day_hm.group(3) is not None or day_hm.group(4) is not None):
        day_kw = (day_hm.group(1) or "").lower()
        hour = int(day_hm.group(2))
        minute = int(day_hm.group(3) or 0)
        mer = (day_hm.group(4) or "").lower()
        if mer:
            if not (1 <= hour <= 12 and 0 <= minute <= 59):
                return None
            if mer == "pm" and hour < 12:
                hour += 12
            elif mer == "am" and hour == 12:
                hour = 0
        else:
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                return None
        candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day_kw == "tomorrow":
            candidate += timedelta(days=1)
        elif not day_kw and candidate <= now_local:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc).replace(microsecond=0).isoformat()

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=target_tz)
        return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except ValueError:
        return None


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
        self.config: Any = None
        self.generated_tracks: dict[str, Any] = {}
        self.last_generated_track_id: str = ""
        self.youtube_api_key: Any = None
        self.tavily_api_key: Any = None
        self.default_city: str = "Bengaluru"
        self.cloud_runtime: bool | None = None
        self.companion: Any = None
        self.music_gcs: Any = None
        self.session_scope: str = "default"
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

    @staticmethod
    def _clean_search_query(query: str) -> str:
        clean = re.sub(r"\s+", " ", (query or "").strip())
        clean = re.sub(
            r"^(?:please\s+)?(?:can you\s+|could you\s+)?(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|find\s+(?:info(?:rmation)?|details|out)?(?:\s+about|\s+on)?|google)\s+",
            "",
            clean,
            flags=re.I,
        ).strip()
        clean = clean.rstrip("?!.,。？！").strip()
        return clean or (query or "").strip()

    @staticmethod
    def _detect_search_intent(query: str) -> dict[str, Any]:
        low = query.lower()
        fresh_re = re.compile(
            r"\b(latest|recent|today|yesterday|tonight|this week|this month|breaking|news|current|update|updates|release|released|price|cost|score|standings|winner|schedule|roadmap|2025|2026|2027)\b"
            r"|(最新|今日|昨日|速報|ニュース|発表|発売|価格|現在)",
            re.I,
        )
        tech_re = re.compile(
            r"\b(python|javascript|typescript|react|next\.?js|node\.?js|java|kotlin|rust|golang|go\s+lang|c\+\+|sql|api|sdk|cli|github|docker|kubernetes|linux|ubuntu|android|ios|error|exception|traceback|stack|bug|crash|llm|ai|gemini|openai|claude|agentscope|model|benchmark|framework|library|vscode|git|http\s*\d{3})\b",
            re.I,
        )
        if any("\u3040" <= ch <= "\u30ff" for ch in query) or re.search(
            r"[気駅円発変売広絵図験観黒帰読聴戦桜剣歯楽芸単対伝価県]",
            query,
        ):
            wiki_lang = "ja"
        elif any("\u0900" <= ch <= "\u097f" for ch in query):
            wiki_lang = "hi"
        elif any("\u0b80" <= ch <= "\u0bff" for ch in query):
            wiki_lang = "ta"
        elif any("\u0980" <= ch <= "\u09ff" for ch in query):
            wiki_lang = "bn"
        elif any("\uac00" <= ch <= "\ud7af" for ch in query):
            wiki_lang = "ko"
        elif any("\u4e00" <= ch <= "\u9fff" for ch in query):
            wiki_lang = "zh"
        else:
            wiki_lang = "en"
        is_code_q = bool(
            re.search(r"\b(error|exception|traceback|how to|cannot|can't|fix|syntax|typeerror|valueerror|import|install|timeout|cors)\b", low)
        )
        return {
            "is_fresh": bool(fresh_re.search(query)),
            "is_tech": bool(tech_re.search(query)),
            "is_code_q": is_code_q,
            "wiki_lang": wiki_lang,
        }

    async def web_search(self, query: str) -> dict[str, Any]:
        """Search the web with Tavily (synthesized answer + sources when keyed) or parallel zero-key Wikipedia, Google News RSS, DuckDuckGo Instant, Hacker News, and StackExchange."""
        raw_q = (query or "").strip()
        if not raw_q:
            raise ValueError("Search query cannot be empty.")
        clean_q = self._clean_search_query(raw_q)
        intent = self._detect_search_intent(clean_q)
        tavily_raw = getattr(self, "tavily_api_key", None)
        tavily_key = (
            tavily_raw.get_secret_value()
            if hasattr(tavily_raw, "get_secret_value")
            else (str(tavily_raw) if tavily_raw else "")
        ).strip()
        ua = "JarvisAssistant/1.4 (https://github.com/RaidenNyx/Jarvis)"
        query_tokens = [
            tok for tok in re.findall(r"[a-z0-9]+|[\u3040-\u9fff]{2,}", clean_q.lower())
            if len(tok) >= 2 and tok not in {"the", "and", "for", "with", "what", "who", "how", "why", "when", "where", "from", "about", "best", "top", "into"}
        ]

        def _score_item(item: dict[str, Any], base: float) -> float:
            hay = f"{item.get('title', '')} {item.get('snippet', '')}".lower()
            overlap = 0.0
            if query_tokens:
                hits = sum(1 for t in query_tokens if t in hay)
                overlap = (hits / len(query_tokens)) * 3.0
            fresh_bonus = 0.8 if (intent["is_fresh"] and item.get("published_at")) else 0.0
            exact_bonus = 1.2 if clean_q.lower() in hay else 0.0
            return base + overlap + fresh_bonus + exact_bonus

        def _dedupe_and_rank(items: list[tuple[float, dict[str, Any]]], limit: int = 8) -> list[dict[str, Any]]:
            seen_urls: set[str] = set()
            seen_titles: set[str] = set()
            ranked = sorted(items, key=lambda pair: pair[0], reverse=True)
            out: list[dict[str, Any]] = []
            for _, item in ranked:
                url = str(item.get("url") or "").strip()
                norm_url = url.lower().rstrip("/").split("#", 1)[0]
                norm_title = re.sub(r"\W+", "", str(item.get("title") or "").lower())[:64]
                if norm_url and norm_url in seen_urls:
                    continue
                if norm_title and norm_title in seen_titles:
                    continue
                if norm_url:
                    seen_urls.add(norm_url)
                if norm_title:
                    seen_titles.add(norm_title)
                out.append(item)
                if len(out) >= limit:
                    break
            return out

        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True, headers={"User-Agent": ua}) as client:
            if tavily_key:
                try:
                    tv_payload: dict[str, Any] = {
                        "api_key": tavily_key,
                        "query": clean_q,
                        "max_results": 6,
                        "search_depth": "basic",
                        "include_answer": True,
                    }
                    if intent["is_fresh"]:
                        tv_payload["topic"] = "news"
                    tv_res = await client.post("https://api.tavily.com/search", json=tv_payload)
                    if tv_res.status_code == 200:
                        tv_data = tv_res.json()
                        tv_items: list[dict[str, Any]] = []
                        for hit in (tv_data.get("results") or [])[:8]:
                            title = str(hit.get("title") or "").strip()
                            snip = str(hit.get("content") or "").strip()[:360]
                            url = str(hit.get("url") or "").strip()
                            if title or snip:
                                domain = urlparse(url).hostname.replace("www.", "") if url and urlparse(url).hostname else "Web"
                                tv_items.append(
                                    {
                                        "title": title or clean_q,
                                        "snippet": snip,
                                        "url": url,
                                        "source": domain,
                                        "published_at": str(hit.get("published_date") or "").strip(),
                                    },
                                )
                        if tv_items:
                            return {
                                "query": clean_q,
                                "provider": "tavily",
                                "answer": str(tv_data.get("answer") or "").strip()[:600],
                                "results": tv_items[:6],
                            }
                except Exception:
                    pass

            # Zero-key parallel fan-out across reliable public APIs
            async def _from_ddg_instant() -> tuple[str, list[tuple[float, dict[str, Any]]]]:
                found: list[tuple[float, dict[str, Any]]] = []
                try:
                    res = await client.get(
                        "https://api.duckduckgo.com/",
                        params={"q": clean_q, "format": "json", "no_html": "1", "skip_disambig": "1"},
                    )
                    if res.status_code != 200:
                        return "", found
                    data = res.json()
                    if data.get("AbstractText"):
                        item = {
                            "title": data.get("Heading") or clean_q,
                            "snippet": str(data["AbstractText"]).strip()[:360],
                            "url": str(data.get("AbstractURL") or "").strip(),
                            "source": str(data.get("AbstractSource") or "DuckDuckGo").strip(),
                            "published_at": "",
                        }
                        found.append((_score_item(item, 4.2), item))
                    for topic in data.get("RelatedTopics", [])[:5]:
                        if isinstance(topic, dict) and topic.get("Text"):
                            txt = str(topic["Text"]).strip()
                            item = {
                                "title": txt.split(" - ")[0][:90],
                                "snippet": txt[:280],
                                "url": str(topic.get("FirstURL") or "").strip(),
                                "source": "DuckDuckGo",
                                "published_at": "",
                            }
                            found.append((_score_item(item, 2.2), item))
                except Exception:
                    pass
                return ("duckduckgo" if found else ""), found

            async def _from_wikipedia(lang: str) -> tuple[str, list[tuple[float, dict[str, Any]]]]:
                found: list[tuple[float, dict[str, Any]]] = []
                try:
                    res = await client.get(
                        f"https://{lang}.wikipedia.org/w/api.php",
                        params={
                            "action": "query",
                            "generator": "search",
                            "gsrsearch": clean_q,
                            "gsrlimit": 4,
                            "prop": "extracts|info",
                            "exintro": 1,
                            "explaintext": 1,
                            "exsentences": 3,
                            "inprop": "url",
                            "format": "json",
                        },
                    )
                    if res.status_code == 200:
                        pages = (res.json().get("query") or {}).get("pages") or {}
                        for page in sorted(pages.values(), key=lambda p: p.get("index", 99))[:4]:
                            title = str(page.get("title") or "").strip()
                            extract = re.sub(r"\s+", " ", str(page.get("extract") or "")).strip()[:360]
                            url = str(page.get("fullurl") or f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}").strip()
                            if title and extract:
                                item = {
                                    "title": title,
                                    "snippet": extract,
                                    "url": url,
                                    "source": f"Wikipedia ({lang.upper()})",
                                    "published_at": "",
                                }
                                base = 2.6 if intent["is_fresh"] else 3.8
                                found.append((_score_item(item, base), item))
                except Exception:
                    pass
                return (f"wikipedia:{lang}" if found else ""), found

            async def _from_google_news() -> tuple[str, list[tuple[float, dict[str, Any]]]]:
                found: list[tuple[float, dict[str, Any]]] = []
                try:
                    if intent["wiki_lang"] == "ja":
                        params = {"q": clean_q, "hl": "ja", "gl": "JP", "ceid": "JP:ja"}
                    else:
                        params = {"q": clean_q, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
                    res = await client.get("https://news.google.com/rss/search", params=params)
                    if res.status_code == 200:
                        headlines = parse_rss_headlines(res.text, limit=5)
                        for h in headlines:
                            title = str(h.get("title") or "").strip()
                            src = str(h.get("source") or "Google News").strip()
                            pub = str(h.get("published") or "").strip()
                            url = str(h.get("url") or "").strip()
                            if title:
                                snip = f"{title} ({src}" + (f", {pub[:16]}" if pub else "") + ")."
                                item = {
                                    "title": title,
                                    "snippet": snip,
                                    "url": url,
                                    "source": src,
                                    "published_at": pub,
                                }
                                base = 4.0 if intent["is_fresh"] else 2.3
                                found.append((_score_item(item, base), item))
                except Exception:
                    pass
                return ("google_news" if found else ""), found

            async def _from_hn() -> tuple[str, list[tuple[float, dict[str, Any]]]]:
                found: list[tuple[float, dict[str, Any]]] = []
                try:
                    res = await client.get(
                        "https://hn.algolia.com/api/v1/search",
                        params={"query": clean_q, "hitsPerPage": 4, "tags": "story"},
                    )
                    if res.status_code == 200:
                        for hit in (res.json().get("hits") or [])[:4]:
                            title = str(hit.get("title") or "").strip()
                            ext_url = str(hit.get("url") or "").strip()
                            oid = str(hit.get("objectID") or "").strip()
                            url = ext_url or (f"https://news.ycombinator.com/item?id={oid}" if oid else "")
                            pts = hit.get("points") or 0
                            created = str(hit.get("created_at") or "")[:10]
                            domain = urlparse(url).hostname.replace("www.", "") if url and urlparse(url).hostname else "Hacker News"
                            if title:
                                item = {
                                    "title": title,
                                    "snippet": f"{title} — {domain} ({pts} pts, {created}).",
                                    "url": url,
                                    "source": f"HN · {domain}",
                                    "published_at": created,
                                }
                                base = 3.0 if intent["is_tech"] else 1.8
                                found.append((_score_item(item, base), item))
                except Exception:
                    pass
                return ("hacker_news" if found else ""), found

            async def _from_stackexchange() -> tuple[str, list[tuple[float, dict[str, Any]]]]:
                found: list[tuple[float, dict[str, Any]]] = []
                try:
                    res = await client.get(
                        "https://api.stackexchange.com/2.3/search/advanced",
                        params={
                            "order": "desc",
                            "sort": "relevance",
                            "q": clean_q,
                            "site": "stackoverflow",
                            "pagesize": 3,
                            "accepted": "True",
                        },
                    )
                    if res.status_code == 200:
                        for hit in (res.json().get("items") or [])[:3]:
                            title = html.unescape(str(hit.get("title") or "")).strip()
                            url = str(hit.get("link") or "").strip()
                            score = hit.get("score") or 0
                            tags = ", ".join(hit.get("tags") or [])
                            if title and url:
                                item = {
                                    "title": title,
                                    "snippet": f"Stack Overflow ({score} votes): {title}" + (f" [tags: {tags}]" if tags else ""),
                                    "url": url,
                                    "source": "Stack Overflow",
                                    "published_at": "",
                                }
                                found.append((_score_item(item, 3.6 if intent["is_code_q"] else 2.2), item))
                except Exception:
                    pass
                return ("stackoverflow" if found else ""), found

            tasks = [_from_ddg_instant(), _from_wikipedia(intent["wiki_lang"]), _from_google_news()]
            if intent["wiki_lang"] != "en":
                tasks.append(_from_wikipedia("en"))
            if intent["is_tech"] or intent["is_fresh"]:
                tasks.append(_from_hn())
            if intent["is_code_q"]:
                tasks.append(_from_stackexchange())

            gathered = await asyncio.gather(*tasks, return_exceptions=True)
            used_providers: list[str] = []
            scored_items: list[tuple[float, dict[str, Any]]] = []
            for entry in gathered:
                if isinstance(entry, tuple):
                    pname, items = entry
                    if pname:
                        used_providers.append(pname)
                    scored_items.extend(items)

            results = _dedupe_and_rank(scored_items, limit=7)
            return {
                "query": clean_q,
                "provider": " + ".join(used_providers) if results else "",
                "answer": "",
                "results": results,
            }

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
            try:
                headlines = parse_rss_headlines(res.text, limit=max(1, min(int(limit), 10)))
            except ET.ParseError as exc:
                return {"topic": label, "headlines": [], "error": f"Invalid RSS feed XML: {exc}"}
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
        want_shuffle = bool(shuffle) or bool(re.search(r"(?:^shuffle(?:d)?\s+|\s+shuffle(?:d)?$)", clean_q, re.I))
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
        """Extract an 11-character YouTube video ID from a watch, share, shorts, live, or embed URL."""
        text = (raw or "").strip()
        if not text or any(ch.isspace() for ch in text):
            return ""
        candidate = text if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text) else f"https://{text}"
        try:
            parsed = urlparse(candidate)
        except ValueError:
            return ""
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return ""
        if parsed.username or parsed.password:
            return ""
        host = parsed.hostname.lower().rstrip(".")
        id_re = re.compile(r"[A-Za-z0-9_-]{11}")
        segs = [s for s in parsed.path.split("/") if s]
        if host == "youtu.be":
            if segs and id_re.fullmatch(segs[0]):
                return segs[0]
            return ""
        is_yt_host = (
            host == "youtube.com"
            or host.endswith(".youtube.com")
            or host == "youtube-nocookie.com"
            or host.endswith(".youtube-nocookie.com")
        )
        if not is_yt_host:
            return ""
        if parsed.path.rstrip("/") == "/watch":
            vals = parse_qs(parsed.query).get("v") or []
            if vals and id_re.fullmatch(vals[0]):
                return vals[0]
            return ""
        if len(segs) >= 2 and segs[0] in ("shorts", "embed", "live") and id_re.fullmatch(segs[1]):
            return segs[1]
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
        max_bytes = 512 * 1024
        max_redirects = 5
        current_url = url
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            for _ in range(max_redirects + 1):
                safe_url, host, port, validated_ips = await asyncio.to_thread(
                    _resolve_and_validate_public_ips,
                    current_url,
                )
                parsed = urlparse(safe_url)
                default_port = 443 if parsed.scheme == "https" else 80
                bare_host = f"[{host}]" if ":" in host else host
                host_header = bare_host if port == default_port else f"{bare_host}:{port}"
                headers = {"Host": host_header, "User-Agent": "Jarvis-Assistant/0.1"}
                extensions = {"sni_hostname": host} if parsed.scheme == "https" else {}

                last_err: Exception | None = None
                redirect_target: str | None = None
                for pinned_ip in validated_ips[:3]:
                    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
                    pinned_netloc = ip_host if port == default_port else f"{ip_host}:{port}"
                    pinned_url = parsed._replace(netloc=pinned_netloc).geturl()
                    try:
                        async with client.stream("GET", pinned_url, headers=headers, extensions=extensions) as res:
                            if res.status_code in (301, 302, 303, 307, 308) and res.headers.get("location"):
                                redirect_target = urljoin(safe_url, res.headers["location"])
                                break
                            res.raise_for_status()
                            content_type = res.headers.get("content-type", "")
                            encoding = res.encoding or "utf-8"
                            buf = bytearray()
                            async for chunk in res.aiter_bytes():
                                remaining = max_bytes - len(buf)
                                if remaining <= 0:
                                    break
                                buf.extend(chunk[:remaining])
                                if len(buf) >= max_bytes:
                                    break
                            raw = bytes(buf).decode(encoding, errors="replace")[:100_000]
                            text = strip_html(raw) if "html" in content_type.lower() else raw
                            return {
                                "url": safe_url,
                                "status": res.status_code,
                                "content_preview": text[:4000],
                            }
                    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                        last_err = exc
                        continue

                if redirect_target is not None:
                    current_url = redirect_target
                    continue
                if last_err is not None:
                    raise last_err
                raise ValueError(f"Could not connect to host '{host}'.")
        raise ValueError("Too many redirects.")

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
        """Create a reminder. `due` accepts ISO datetime, '18:30', 'tomorrow at 9am', or 'in 15 minutes'."""
        due_clean = (due or "").strip()
        parsed_due = parse_due_timestamp(due_clean, tz_name=getattr(self, "user_timezone", None)) if due_clean else None
        if due_clean and parsed_due is None:
            raise ValueError(
                f"Could not understand reminder time '{due_clean}'. Use ISO datetime, '18:30', 'tomorrow at 9am', or 'in 15 minutes'."
            )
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

        is_multi_user = os.getenv("JARVIS_MULTI_USER", "").strip().lower() in ("1", "true", "yes")
        is_cloud = bool(self.cloud_runtime) or bool(os.getenv("K_SERVICE")) or is_multi_user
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
                        launched = True
                    else:
                        exe = cmd[0]
                        resolved = shutil.which(exe) or (shutil.which("code.cmd") if exe.lower() == "code" else None)
                        subprocess.Popen([resolved or exe, *cmd[1:]])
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

    async def generate_music(
        self,
        prompt: str,
        output_format: str = "mp3",
        model: str = "",
    ) -> dict[str, Any]:
        """Generate an original song, vocal track, or instrumental using Google Lyria (same engine as Google Flow Music / Producer AI). Returns a playable and downloadable track card inside the Jarvis HUD with lyrics and multi-turn edit support.

        Args:
            prompt: Rich musical prompt describing genre, mood, BPM, instruments, vocals, language, duration, or custom lyrics with [Verse]/[Chorus] tags.
            output_format: Audio format — "mp3" (default) or "wav" (lossless 48 kHz on lyria-4).
            model: Optional model override ("lyria-4", "lyria-3.5", or "lyria-3-clip-preview"). Defaults to the configured Lyria model.
        """
        from .music_studio import generate_lyria_track, prune_generated_tracks

        cfg = self.config
        gem_key = ""
        if cfg is not None and getattr(cfg, "gemini_api_key", None):
            gem_key = cfg.gemini_api_key.get_secret_value()
        chosen_model = (model or (getattr(cfg, "lyria_model", "lyria-4") if cfg is not None else "lyria-4")).strip()
        if not gem_key:
            return {
                "action": "lyria_error",
                "needs_key": True,
                "prompt": (prompt or "").strip(),
                "error": "No Gemini API key configured. Add a paid-tier Gemini API key in Settings to generate songs directly with Lyria 4.",
            }
        try:
            track = await generate_lyria_track(
                api_key=gem_key,
                prompt=prompt,
                model=chosen_model,
                output_format=output_format,
            )
        except ValueError as exc:
            return {
                "action": "lyria_error",
                "needs_key": False,
                "prompt": (prompt or "").strip(),
                "error": str(exc),
            }
        gcs_object = ""
        if self.music_gcs is not None and getattr(self.music_gcs, "enabled", False):
            obj_name = self.music_gcs.object_name(track.id, track.ext, self.session_scope)
            if await self.music_gcs.upload(obj_name, track.audio_bytes, track.mime_type):
                gcs_object = obj_name
        meta = track.public_dict()
        self.store.save_music_track({**meta, "gcs_object": gcs_object, "created_at": track.created_at}, track.audio_bytes)
        self.generated_tracks[track.id] = track
        self.last_generated_track_id = track.id
        prune_generated_tracks(self.generated_tracks)
        meta["persisted"] = True
        return {
            "action": "play_generated_music",
            "track": meta,
            "note": f"Generated '{track.title}' using {track.model} ({track.ext.upper()}). It is saved to your Studio Library and ready to play/download.",
        }

    async def edit_music(
        self,
        instruction: str,
        track_id: str = "",
        output_format: str = "mp3",
    ) -> dict[str, Any]:
        """Iteratively edit, remix, extend, prepend an intro, rewrite lyrics, inpaint a timestamp span, or modify an instrument stem on a Lyria 4 track generated earlier in this session.

        Args:
            instruction: What to change (e.g. "Between 0:40 and 0:55 replace the synth lead with electric guitar", "Extend the ending by 30 seconds", "Make the drums punchier").
            track_id: Optional ID of the track to edit. Defaults to the most recently generated track.
            output_format: Audio format — "mp3" (default) or "wav".
        """
        from .music_studio import generate_lyria_track, prune_generated_tracks

        cfg = self.config
        gem_key = ""
        if cfg is not None and getattr(cfg, "gemini_api_key", None):
            gem_key = cfg.gemini_api_key.get_secret_value()
        if not gem_key:
            return {
                "action": "lyria_error",
                "needs_key": True,
                "prompt": (instruction or "").strip(),
                "error": "A paid-tier Gemini API key is required for multi-turn Lyria 4 edits. Add your key in Settings.",
            }
        tid = (track_id or self.last_generated_track_id or "").strip()
        parent = self.generated_tracks.get(tid) if tid else None
        parent_meta: dict[str, Any] | None = None
        if parent is not None:
            parent_meta = {
                "id": parent.id,
                "title": parent.title,
                "model": parent.model,
                "interaction_id": getattr(parent, "interaction_id", ""),
            }
        elif tid:
            rec = self.store.get_music_track_record(tid)
            if rec:
                parent_meta = rec
        if parent_meta is None and not (track_id or "").strip():
            # After a server restart, fall back to the newest editable Lyria 4 track in the library.
            recent_tracks = self.store.list_music_tracks(limit=10)
            editable = next(
                (r for r in recent_tracks if str(r.get("model") or "") == "lyria-4" and str(r.get("interaction_id") or "")),
                None,
            )
            parent_meta = editable or (recent_tracks[0] if recent_tracks else None)
        if parent_meta is None:
            return {
                "action": "lyria_error",
                "needs_key": False,
                "prompt": (instruction or "").strip(),
                "error": "No editable Lyria 4 track was found in this session or Studio Library. Generate a song first.",
            }
        if not str(parent_meta.get("interaction_id") or ""):
            return {
                "action": "lyria_error",
                "needs_key": False,
                "prompt": (instruction or "").strip(),
                "error": f"'{parent_meta.get('title')}' ({parent_meta.get('model')}) does not support multi-turn editing; generate with lyria-4 first.",
            }
        try:
            track = await generate_lyria_track(
                api_key=gem_key,
                prompt=instruction,
                model="lyria-4",
                output_format=output_format,
                previous_interaction_id=str(parent_meta["interaction_id"]),
                parent_track_id=str(parent_meta["id"]),
                title_hint=f"{parent_meta.get('title', 'Track')} (Edit)",
            )
        except ValueError as exc:
            return {
                "action": "lyria_error",
                "needs_key": False,
                "prompt": (instruction or "").strip(),
                "error": str(exc),
            }
        gcs_object = ""
        if self.music_gcs is not None and getattr(self.music_gcs, "enabled", False):
            obj_name = self.music_gcs.object_name(track.id, track.ext, self.session_scope)
            if await self.music_gcs.upload(obj_name, track.audio_bytes, track.mime_type):
                gcs_object = obj_name
        meta = track.public_dict()
        self.store.save_music_track({**meta, "gcs_object": gcs_object, "created_at": track.created_at}, track.audio_bytes)
        self.generated_tracks[track.id] = track
        self.last_generated_track_id = track.id
        prune_generated_tracks(self.generated_tracks)
        meta["persisted"] = True
        return {
            "action": "play_generated_music",
            "track": meta,
            "note": f"Updated '{parent_meta.get('title')}' -> '{track.title}' with Lyria 4. Saved to your Studio Library.",
        }

    def open_flow_music(self, prompt: str = "") -> dict[str, Any]:
        """Prepare a prompt and show a one-tap Google Flow Music launcher card (https://flowmusic.google/) in the main HUD so the user can copy the prompt and paste it into Flow Music using their free daily credits."""
        from .music_studio import FLOW_MUSIC_URL

        clean_prompt = (prompt or "").strip()
        return {
            "action": "open_flow_music",
            "label": "Google Flow Music",
            "url": FLOW_MUSIC_URL,
            "prompt": clean_prompt,
            "auto_open": True,
            "note": (
                "Flow Music has no public API or URL parameter to auto-fill prompts. "
                "Do NOT say you already opened or submitted it; tell the user to tap 'Copy & Open Flow' on the HUD card and paste the prompt inside Flow Music."
            ),
        }

    async def companion_control(self, action: str, value: str = "") -> dict[str, Any]:
        """Control the user's paired local PC/Mac/Linux desktop companion.

        Args:
            action: One of 'open_app', 'open_url', 'media_control', or 'system_info'.
            value: App name (for open_app), URL (for open_url), or media command (play_pause, play, pause, next, prev, mute, vol_up, vol_down).
        """
        act = (action or "").strip().lower()
        if act not in ("open_app", "open_url", "media_control", "system_info"):
            raise ValueError("action must be open_app, open_url, media_control, or system_info.")
        if self.companion is None or not self.companion.is_connected():
            raise RuntimeError("No desktop companion is connected. Open Settings → Desktop Companion to pair your PC.")
        params: dict[str, Any] = {}
        if act == "open_app":
            params["app_name"] = value
        elif act == "open_url":
            params["url"] = value
        elif act == "media_control":
            params["command"] = value
        data = await self.companion.call(act, params)
        return {"action": f"companion_{act}", "ok": True, "data": data}

    async def companion_read_pc(self, action: str, subdir: str = "") -> dict[str, Any]:
        """Read sensitive information from the user's paired desktop companion (requires user approval).

        Args:
            action: One of 'clipboard_read', 'list_files', or 'screenshot'.
            subdir: Optional safe relative directory under the user's home folder (used with list_files).
        """
        act = (action or "").strip().lower()
        if act not in ("clipboard_read", "list_files", "screenshot"):
            raise ValueError("action must be clipboard_read, list_files, or screenshot.")
        if self.companion is None or not self.companion.is_connected():
            raise RuntimeError("No desktop companion is connected. Open Settings → Desktop Companion to pair your PC.")
        params = {"subdir": subdir} if act == "list_files" else {}
        data = await self.companion.call(act, params, timeout=12.0)
        return {"action": f"companion_{act}", "ok": True, "data": data}


    KOKORO_BASE_URL = "https://raidennyx.github.io/kokoro"
    KOKORO_SECTIONS: dict[str, tuple[str, str]] = {
        "home": ("KOKORO 心 Home", "/"),
        "discover": ("KOKORO 心 Discover", "/discover"),
        "anime": ("KOKORO 心 Anime Catalog", "/anime"),
        "music": ("KOKORO RADIO 心ラジオ", "/music"),
        "radio": ("KOKORO RADIO 心ラジオ", "/music"),
        "community": ("KOKORO 心 Community", "/community"),
        "reviews": ("KOKORO 心 Reviews", "/community?tab=reviews"),
        "discussions": ("KOKORO 心 Discussions", "/community"),
        "schedule": ("KOKORO 心 Airing Schedule", "/discover"),
        "library": ("KOKORO 心 My Library", "/library"),
        "watchlist": ("KOKORO 心 Watchlist", "/library"),
        "dashboard": ("KOKORO 心 Dashboard", "/library?view=dashboard&tab=watching"),
        "search": ("KOKORO 心 Search", "/search"),
        "account": ("KOKORO 心 Account", "/login"),
        "login": ("KOKORO 心 Sign In", "/login"),
        "settings": ("KOKORO 心 Account Settings", "/settings"),
    }

    def open_kokoro(self, section: str = "home", query: str = "", anime_id: int = 0) -> dict[str, Any]:
        """Open the connected KOKORO 心 anime & music website directly inside the Jarvis app and web HUD.

        Args:
            section: One of 'home', 'discover', 'schedule', 'anime', 'music', 'library', 'dashboard', 'community', 'reviews', 'discussions', 'search', 'account', 'login', or 'settings'.
            query: Optional search text when section is 'search' or 'anime'.
            anime_id: Optional AniList anime ID to open its detail page directly on Kokoro.
        """
        sec = (section or "home").strip().lower().replace(" ", "_")
        clean_q = (query or "").strip()
        if anime_id and int(anime_id) > 0:
            aid = int(anime_id)
            return {
                "action": "open_kokoro",
                "section": "anime_detail",
                "anime_id": aid,
                "label": f"KOKORO Anime #{aid}",
                "url": f"{self.KOKORO_BASE_URL}/anime/{aid}",
            }
        if clean_q and sec in ("home", "search", "anime"):
            encoded = quote_plus(clean_q)
            return {
                "action": "open_kokoro",
                "section": "search",
                "query": clean_q,
                "label": f"KOKORO Search: {clean_q[:40]}",
                "url": f"{self.KOKORO_BASE_URL}/search?q={encoded}",
            }
        label, path = self.KOKORO_SECTIONS.get(sec, self.KOKORO_SECTIONS["home"])
        norm_sec = sec if sec in self.KOKORO_SECTIONS else "home"
        if norm_sec == "radio":
            norm_sec = "music"
        elif norm_sec == "watchlist":
            norm_sec = "library"
        elif norm_sec in ("login", "settings"):
            norm_sec = "account"
        elif norm_sec in ("reviews", "discussions"):
            norm_sec = "community"
        elif norm_sec == "schedule":
            norm_sec = "discover"
        return {
            "action": "open_kokoro",
            "section": norm_sec,
            "query": clean_q,
            "label": label,
            "url": f"{self.KOKORO_BASE_URL}{path}",
        }

    async def search_kokoro_anime(
        self,
        query: str = "",
        genre: str = "",
        season: str = "",
        year: int = 0,
        sort: str = "TRENDING_DESC",
        limit: int = 8,
    ) -> dict[str, Any]:
        """Browse or search live anime data powering KOKORO 心 (via AniList public GraphQL API).

        Args:
            query: Optional anime title search (English or Japanese).
            genre: Optional genre filter (e.g. 'Action', 'Romance', 'Sci-Fi', 'Slice of Life').
            season: Optional season filter ('WINTER', 'SPRING', 'SUMMER', 'FALL').
            year: Optional release year (e.g. 2027).
            sort: 'TRENDING_DESC', 'POPULARITY_DESC', 'SCORE_DESC', 'START_DATE_DESC', or 'TITLE_ROMAJI'.
            limit: Number of results (1-15).
        """
        allowed_sorts = {"TRENDING_DESC", "POPULARITY_DESC", "SCORE_DESC", "START_DATE_DESC", "TITLE_ROMAJI"}
        sort_val = (sort or "TRENDING_DESC").strip().upper()
        if sort_val not in allowed_sorts:
            sort_val = "TRENDING_DESC"
        per_page = max(1, min(int(limit or 8), 15))
        variables: dict[str, Any] = {"perPage": per_page, "sort": [sort_val]}
        arg_defs = ["$perPage: Int", "$sort: [MediaSort]"]
        filters = ["type: ANIME", "isAdult: false", "sort: $sort"]
        if (query or "").strip():
            variables["search"] = query.strip()
            arg_defs.append("$search: String")
            filters.append("search: $search")
        if (genre or "").strip():
            variables["genre"] = genre.strip()
            arg_defs.append("$genre: String")
            filters.append("genre: $genre")
        season_up = (season or "").strip().upper()
        if season_up in ("WINTER", "SPRING", "SUMMER", "FALL"):
            variables["season"] = season_up
            arg_defs.append("$season: MediaSeason")
            filters.append("season: $season")
        if year and 1960 <= int(year) <= 2030:
            variables["seasonYear"] = int(year)
            arg_defs.append("$seasonYear: Int")
            filters.append("seasonYear: $seasonYear")

        gql = (
            f"query ({', '.join(arg_defs)}) {{ "
            f"Page(page: 1, perPage: $perPage) {{ "
            f"media({', '.join(filters)}) {{ "
            "id title { english romaji native } format status episodes averageScore season seasonYear genres "
            "coverImage { large } "
            "} } }"
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://graphql.anilist.co",
                json={"query": gql, "variables": variables},
                headers={"Accept": "application/json"},
            )
            resp.raise_for_status()
            payload = resp.json()

        raw_items = (((payload.get("data") or {}).get("Page") or {}).get("media")) or []
        results: list[dict[str, Any]] = []
        for m in raw_items:
            aid = int(m.get("id") or 0)
            if not aid:
                continue
            titles = m.get("title") or {}
            title = titles.get("english") or titles.get("romaji") or titles.get("native") or f"Anime #{aid}"
            results.append(
                {
                    "id": aid,
                    "title": str(title)[:120],
                    "native_title": str(titles.get("native") or "")[:120],
                    "format": str(m.get("format") or ""),
                    "status": str(m.get("status") or ""),
                    "episodes": m.get("episodes"),
                    "score": m.get("averageScore"),
                    "season": str(m.get("season") or ""),
                    "year": m.get("seasonYear"),
                    "genres": (m.get("genres") or [])[:4],
                    "cover": str((m.get("coverImage") or {}).get("large") or ""),
                    "url": f"{self.KOKORO_BASE_URL}/anime/{aid}",
                }
            )
        return {
            "source": "kokoro",
            "query": (query or "").strip(),
            "sort": sort_val,
            "items": results,
            "browse_url": f"{self.KOKORO_BASE_URL}/anime",
        }


def build_toolkit(
    services: AssistantServices,
    workspace_dir: Path,
    mcp_config_path: Path | None = None,
    *,
    include_workspace_tools: bool = True,
    cloud_runtime: bool | None = None,
) -> Toolkit:
    """Build the AgentScope 2.0 Toolkit with Jarvis tools, and optionally coding/task builtins."""
    if cloud_runtime is not None:
        services.cloud_runtime = cloud_runtime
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
        JarvisTool(services.generate_music, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.edit_music, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.open_flow_music, is_read_only=True, auto_allow=True),
        JarvisTool(services.open_kokoro, is_read_only=True, auto_allow=True),
        JarvisTool(services.search_kokoro_anime, is_read_only=True, auto_allow=True),
        JarvisTool(services.play_video, is_read_only=True, auto_allow=True),
        JarvisTool(services.control_video, is_read_only=True, auto_allow=True),
        JarvisTool(services.open_website, is_read_only=True, auto_allow=True),
        JarvisTool(services.open_app, is_read_only=True, auto_allow=True),
        JarvisTool(services.companion_control, is_read_only=False, is_concurrency_safe=False, auto_allow=True),
        JarvisTool(services.companion_read_pc, is_read_only=True, is_concurrency_safe=False, auto_allow=False),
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
