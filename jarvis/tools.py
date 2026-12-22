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
    expr = expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/")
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
            if isinstance(node.op, ast.Pow) and abs(right) > 1000:
                raise ValueError("Exponent is too large.")
            return _SAFE_BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fn = _SAFE_FUNCS.get(node.func.id.lower())
            if fn is None or node.keywords:
                raise ValueError(f"Unsupported function: {node.func.id}")
            args = [_eval(a) for a in node.args]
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
                "condition": _wmo_description(int(curr.get("weather_code", -1))),
            }

    async def web_search(self, query: str) -> dict[str, Any]:
        """Search the web via DuckDuckGo Instant Answer API and return concise results."""
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Search query cannot be empty.")
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            res = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": clean_q, "format": "json", "no_html": "1", "skip_disambig": "1"},
                headers={"User-Agent": "Jarvis-Assistant/0.1"},
            )
            res.raise_for_status()
            data = res.json()
            snippets: list[dict[str, str]] = []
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
            return {"query": clean_q, "results": snippets[:6]}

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
        tracks: list[dict[str, str]] = []

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            if yt_key_val:
                try:
                    api_res = await client.get(
                        "https://www.googleapis.com/youtube/v3/search",
                        params={
                            "part": "snippet",
                            "type": "video",
                            "videoEmbeddable": "true",
                            "maxResults": 5,
                            "q": clean_q,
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
                            tracks.append(
                                {
                                    "id": vid,
                                    "title": html.unescape(str(snip.get("title") or "YouTube Track"))[:120],
                                    "channel": html.unescape(str(snip.get("channelTitle") or "YouTube"))[:80],
                                    "duration": "",
                                    "thumbnail": thumb if thumb.startswith("https://") else "",
                                    "url": f"https://www.youtube.com/watch?v={vid}",
                                    "source": "youtube",
                                },
                            )
                except Exception:
                    pass

            if not tracks:
                try:
                    yt_res = await client.get(
                        "https://www.youtube.com/results",
                        params={"search_query": clean_q},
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
                        tracks = parse_youtube_search_results(yt_res.text, limit=5)
                except Exception:
                    pass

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
        JarvisTool(services.calculate, is_read_only=True, auto_allow=True),
        JarvisTool(services.get_weather, is_read_only=True, auto_allow=True),
        JarvisTool(services.get_news, is_read_only=True, auto_allow=True),
        JarvisTool(services.search_images, is_read_only=True, auto_allow=True),
        JarvisTool(services.play_music, is_read_only=True, auto_allow=True),
        JarvisTool(services.control_music, is_read_only=True, auto_allow=True),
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
