"""Starlette real-time WebSocket and REST server for the Jarvis HUD."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
from pathlib import Path
import posixpath
import re
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from .agent import JarvisAgent
from .attachments import (
    MAX_BATCH_BYTES,
    MAX_FILE_BYTES,
    MAX_FILES_PER_MESSAGE,
    ParsedAttachment,
    parse_uploaded_attachment,
    prune_attachments,
)
from .cloud_logging import is_cloud_logging_enabled, log_cloud_event
from .companion import CompanionBridge
from .config import JarvisConfig
from .live_voice import run_live_voice_session
from .music_studio import (
    FLOW_MUSIC_URL,
    VALID_LYRIA_MODELS,
    GcsMusicBackend,
    generate_lyria_track,
    prune_generated_tracks,
    record_public_dict,
    sanitize_track_filename,
)
from .store import JarvisStore
from .telemetry import TimerManager, collect_system_telemetry
from .tools import parse_due_timestamp
from .voice import synthesize_speech, transcribe_audio
from .web_push import broadcast_web_push, get_or_create_vapid_keys, send_web_push

WEB_DIR = Path(__file__).parent / "web"

INDEX_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}

_SID_COOKIE = "jarvis_sid"
_SID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_MAX_ISOLATED_SESSIONS = 32
_SESSION_COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
_MAX_STT_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB


class _SessionCapacityError(RuntimeError):
    """Raised when all isolated session slots are occupied by active clients."""


_CSP_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' https://www.gstatic.com https://www.youtube.com https://s.ytimg.com https://sdk.scdn.co https://open.spotify.com https://apis.google.com",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' data: https://fonts.gstatic.com",
        "img-src 'self' data: blob: https:",
        "media-src 'self' data: blob: https:",
        "frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com https://open.spotify.com https://raidennyx.github.io https://accounts.google.com https://*.firebaseapp.com",
        "connect-src 'self' wss: ws: https://*.googleapis.com https://*.gstatic.com https://*.firebaseio.com https://*.firebaseapp.com https://api.spotify.com https://accounts.spotify.com https://api.github.com https://www.youtube.com https://open.spotify.com https://graphql.anilist.co https://api.open-meteo.com https://geocoding-api.open-meteo.com",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    ],
)


def _extract_trace_id(headers: Any) -> str:
    raw = (headers.get("x-cloud-trace-context") or "").strip()
    return raw.split("/", 1)[0] if raw else ""


class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Any) -> Response:
        started = time.perf_counter()
        trace_id = _extract_trace_id(request.headers)
        try:
            response = await call_next(request)
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
            log_cloud_event(
                "http_exception",
                f"Unhandled exception on {request.method} {request.url.path}: {type(exc).__name__}",
                level=logging.ERROR,
                logger_name="jarvis.server",
                method=request.method,
                path=request.url.path,
                latency_ms=latency_ms,
                **({"trace_id": trace_id} if trace_id else {}),
                exc_info=True,
            )
            raise
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        if response.status_code >= 500:
            log_cloud_event(
                "http_error",
                f"{request.method} {request.url.path} -> {response.status_code}",
                level=logging.ERROR,
                logger_name="jarvis.server",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                latency_ms=latency_ms,
                **({"trace_id": trace_id} if trace_id else {}),
            )
        elif response.status_code >= 400 and request.url.path.startswith("/api/"):
            log_cloud_event(
                "api_warning",
                f"{request.method} {request.url.path} -> {response.status_code}",
                level=logging.WARNING,
                logger_name="jarvis.server",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                latency_ms=latency_ms,
                **({"trace_id": trace_id} if trace_id else {}),
            )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "microphone=(self), clipboard-write=(self), autoplay=(self), camera=(), geolocation=()",
        )
        if not request.url.path.startswith("/download/"):
            response.headers.setdefault("Content-Security-Policy", _CSP_POLICY)
        return response


def _normalize_host_port(netloc: str, scheme: str) -> tuple[str, int] | None:
    if not netloc or "@" in netloc or any(ch.isspace() for ch in netloc):
        return None
    try:
        parsed = urlparse(f"{scheme}://{netloc}")
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if not host:
        return None
    default_port = 443 if scheme == "https" else 80
    return (host, port if port is not None else default_port)


def _is_same_origin(headers: Any, request_scheme: str | None = None) -> bool:
    """Allow requests with no Origin header or matching scheme and Host/X-Forwarded-Host."""
    origin = (headers.get("origin") or "").strip()
    if not origin:
        return True
    try:
        parsed = urlparse(origin)
        origin_scheme = (parsed.scheme or "").lower()
        _ = parsed.port
    except ValueError:
        return False
    if origin_scheme not in ("http", "https") or not parsed.netloc:
        return False
    if parsed.username or parsed.password:
        return False
    origin_hp = _normalize_host_port(parsed.netloc, origin_scheme)
    if origin_hp is None:
        return False

    fwd_proto = (headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_proto in ("http", "https"):
        expected_scheme = fwd_proto
    elif request_scheme:
        req_s = request_scheme.lower()
        expected_scheme = {"ws": "http", "wss": "https"}.get(req_s, req_s)
        if expected_scheme not in ("http", "https"):
            return False
    else:
        expected_scheme = ""

    if expected_scheme and origin_scheme != expected_scheme:
        return False

    compare_scheme = expected_scheme or origin_scheme
    allowed: set[tuple[str, int]] = set()
    for h in ("host", "x-forwarded-host"):
        raw = (headers.get(h) or "").split(",")[0].strip().lower()
        if raw:
            hp = _normalize_host_port(raw, compare_scheme)
            if hp is not None:
                allowed.add(hp)
    return origin_hp in allowed if allowed else False


def _is_https_conn(conn: Any) -> bool:
    scheme = (getattr(getattr(conn, "url", None), "scheme", "") or "").lower()
    if scheme in ("https", "wss"):
        return True
    proto = (conn.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return proto == "https"


def _is_https_request(request: Request) -> bool:
    return _is_https_conn(request)


def _parse_retry_after_seconds(raw_err: str) -> int:
    """Extract RetryInfo/retry-in duration from cloud TTS quota errors (clamped 60s..24h)."""
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)\s*(ms|s)\b", raw_err, re.I)
    if m:
        val = float(m.group(1))
        secs = val / 1000.0 if m.group(2).lower() == "ms" else val
        return max(60, min(86400, int(secs)))
    m2 = re.search(
        r"retry in\s+"
        r"(?:(\d+)\s*h(?:ours?|rs?)?(?![a-zA-Z]))?\s*"
        r"(?:(\d+)\s*m(?:in(?:ute)?s?)?(?!s|[a-zA-Z]))?\s*"
        r"(?:(\d+(?:\.\d+)?)\s*(ms|s(?:ec(?:ond)?s?)?)(?![a-zA-Z]))?",
        raw_err,
        re.I,
    )
    if m2 and any(m2.groups()):
        hours = int(m2.group(1) or 0)
        mins = int(m2.group(2) or 0)
        raw_secs = float(m2.group(3) or 0)
        if (m2.group(4) or "").lower() == "ms":
            raw_secs /= 1000.0
        total = hours * 3600 + mins * 60 + raw_secs
        if total > 0:
            return max(60, min(86400, int(total)))
    low = raw_err.lower()
    if "per day" in low or "perday" in low:
        return 3600
    return 300


def _format_wait_duration(seconds: int) -> str:
    if seconds >= 3600:
        hours = round(seconds / 3600, 1)
        return f"~{hours:g}h"
    if seconds >= 120:
        return f"~{round(seconds / 60)} min"
    return f"{seconds}s"


class _RevalidatingStaticFiles(StaticFiles):
    """StaticFiles mount that instructs browsers to revalidate via ETag."""

    async def get_response(self, path: str, scope: Any) -> Response:
        norm = posixpath.normpath("/" + path.replace("\\", "/")).lstrip("/")
        norm_low = norm.lower()
        if norm_low in ("downloads", ".well-known") or norm_low.startswith(("downloads/", ".well-known/")):
            return JSONResponse({"error": "File not found."}, status_code=404)
        return await super().get_response(path, scope)

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
        return resp


class JarvisHub:
    """Manages active WebSocket HUD clients, background telemetry, and agent turns."""

    def __init__(self, agent: JarvisAgent, *, cloud_runtime: bool = False) -> None:
        self.agent = agent
        self.cloud_runtime = cloud_runtime
        self.clients: set[WebSocket] = set()
        self.active_task: asyncio.Task[None] | None = None
        self.started_at = time.time()
        self._bg_task: asyncio.Task[None] | None = None
        self._cached_sys: dict[str, Any] | None = None
        self._cached_sys_at: float = 0.0
        self._turn_lock = asyncio.Lock()
        self._turn_gen = 0
        self._pending_clients = 0
        self._closed = False

    async def start(self) -> None:
        if self._bg_task is None and not self._closed:
            self._bg_task = asyncio.create_task(self._watcher_loop())

    async def _cancel_active_turn_locked(self) -> None:
        self.agent.request_interrupt()
        task = self.active_task
        self.active_task = None
        if task and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def stop(self) -> None:
        self._closed = True
        async with self._turn_lock:
            await self._cancel_active_turn_locked()
        if self._bg_task:
            self._bg_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._bg_task
            self._bg_task = None

    async def broadcast(self, payload: dict[str, Any]) -> int:
        if not self.clients:
            return 0
        text = json.dumps(payload, ensure_ascii=False, default=str)
        dead: list[WebSocket] = []
        sent = 0
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
                sent += 1
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)
        return sent

    def build_telemetry_payload(self) -> dict[str, Any]:
        now = time.time()
        ttl = 10.0 if self.cloud_runtime else 0.0
        if self._cached_sys is None or (now - self._cached_sys_at) >= ttl:
            sys_info = collect_system_telemetry()
            sys_info["runtime"] = "cloud" if self.cloud_runtime else "local"
            self._cached_sys = sys_info
            self._cached_sys_at = now
        return {
            "type": "telemetry",
            "system": self._cached_sys,
            "timers": self.agent.timers.list_active(),
            "tasks": self.agent.get_tasks(),
            "counts": self.agent.store.counts(),
            "server_uptime_seconds": int(now - self.started_at),
        }

    def build_state_snapshot(self) -> dict[str, Any]:
        return {
            "type": "state_snapshot",
            "status": self.agent.status_snapshot(),
            "config": self.agent.config.public_dict(),
            "telemetry": self.build_telemetry_payload(),
            "memories": self.agent.store.list_memories(limit=30),
            "notes": self.agent.store.list_notes(limit=30),
            "reminders": self.agent.store.list_reminders(include_completed=True)[:30],
        }

    async def _watcher_loop(self) -> None:
        tick = 0
        while True:
            try:
                await asyncio.sleep(1.0)
                tick += 1

                has_push = bool(tick % 5 == 0 and self.agent.store.list_push_subscriptions())
                if not self.clients and not has_push:
                    continue

                if self.clients:
                    for timer in self.agent.timers.pop_completed():
                        if not self.clients:
                            break
                        await self.broadcast({"type": "timer_done", "timer": timer})

                for reminder in self.agent.store.pop_due_reminders():
                    if self.clients:
                        await self.broadcast({"type": "reminder_due", "reminder": reminder})
                        await self.broadcast(
                            {
                                "type": "data_sync",
                                "reminders": self.agent.store.list_reminders(include_completed=True)[:30],
                            },
                        )
                    if self.agent.store.list_push_subscriptions():
                        asyncio.create_task(
                            broadcast_web_push(
                                self.agent.store,
                                {
                                    "title": "J.A.R.V.I.S. Reminder",
                                    "body": str(reminder.get("text") or "Reminder due"),
                                    "tag": f"jarvis-rem-{reminder.get('id', '')}",
                                    "url": "/",
                                },
                            ),
                        )

                if self.clients and tick % 2 == 0:
                    await self.broadcast(self.build_telemetry_payload())
            except asyncio.CancelledError:
                break
            except Exception:
                continue

    async def cancel_active_turn(self) -> None:
        async with self._turn_lock:
            await self._cancel_active_turn_locked()

    async def launch_message_turn(
        self,
        text: str,
        source: str = "text",
        attachments: list[ParsedAttachment] | None = None,
    ) -> None:
        att_list = list(attachments or [])
        att_meta = [a.public_dict() for a in att_list]
        async with self._turn_lock:
            await self._cancel_active_turn_locked()
            self._turn_gen += 1
            gen = self._turn_gen

            async def _run() -> None:
                interrupted_emitted = False
                try:
                    await self.broadcast(
                        {
                            "type": "user_message",
                            "text": text,
                            "source": source,
                            "attachments": att_meta,
                        },
                    )
                    async for evt in self.agent.stream_message(
                        text,
                        source=source,
                        attachments=att_list,
                    ):
                        if evt.get("type") == "INTERRUPTED":
                            interrupted_emitted = True
                        await self.broadcast({"type": "agent_event", "event": evt})
                    await self.broadcast(self.build_telemetry_payload())
                    await self.broadcast(
                        {
                            "type": "data_sync",
                            "memories": self.agent.store.list_memories(limit=30),
                            "notes": self.agent.store.list_notes(limit=30),
                            "reminders": self.agent.store.list_reminders(include_completed=True)[:30],
                            "tasks": self.agent.get_tasks(),
                        },
                    )
                except asyncio.CancelledError:
                    if not interrupted_emitted:
                        interrupted_emitted = True
                        await self.broadcast({"type": "agent_event", "event": {"type": "INTERRUPTED"}})
                except Exception as exc:
                    await self.broadcast(
                        {
                            "type": "agent_event",
                            "event": {"type": "ERROR", "message": f"{type(exc).__name__}: {exc}"},
                        },
                    )
                finally:
                    if self._turn_gen == gen:
                        self.active_task = None

            self.active_task = asyncio.create_task(_run())

    async def launch_confirm_turn(self, reply_id: str, decisions: list[dict[str, Any]]) -> None:
        async with self._turn_lock:
            await self._cancel_active_turn_locked()
            self._turn_gen += 1
            gen = self._turn_gen

            async def _run() -> None:
                interrupted_emitted = False
                try:
                    async for evt in self.agent.stream_confirmation(reply_id, decisions):
                        if evt.get("type") == "INTERRUPTED":
                            interrupted_emitted = True
                        await self.broadcast({"type": "agent_event", "event": evt})
                    await self.broadcast(self.build_telemetry_payload())
                    await self.broadcast(
                        {
                            "type": "data_sync",
                            "memories": self.agent.store.list_memories(limit=30),
                            "notes": self.agent.store.list_notes(limit=30),
                            "reminders": self.agent.store.list_reminders(include_completed=True)[:30],
                            "tasks": self.agent.get_tasks(),
                        },
                    )
                except asyncio.CancelledError:
                    if not interrupted_emitted:
                        interrupted_emitted = True
                        await self.broadcast({"type": "agent_event", "event": {"type": "INTERRUPTED"}})
                except Exception as exc:
                    await self.broadcast(
                        {
                            "type": "agent_event",
                            "event": {"type": "ERROR", "message": f"{type(exc).__name__}: {exc}"},
                        },
                    )
                finally:
                    if self._turn_gen == gen:
                        self.active_task = None

            self.active_task = asyncio.create_task(_run())


@dataclass
class _ClientSession:
    session_id: str
    config: JarvisConfig
    store: JarvisStore
    timers: TimerManager
    agent: JarvisAgent
    hub: JarvisHub
    last_used: float
    companion: CompanionBridge | None = None
    attachments: dict[str, ParsedAttachment] = field(default_factory=dict)


def create_app(
    config: JarvisConfig | None = None,
    *,
    store: JarvisStore | None = None,
    timers: TimerManager | None = None,
    multi_user: bool | None = None,
) -> Starlette:
    """Create the configured Starlette ASGI application for Jarvis."""
    base_cfg = config or JarvisConfig.from_env()
    raw_mu = os.getenv("JARVIS_MULTI_USER", "").strip().lower()
    multi_user_enabled = (
        multi_user
        if multi_user is not None
        else (raw_mu in ("1", "true", "yes") if raw_mu else bool(os.getenv("K_SERVICE")))
    )
    gcs_music = GcsMusicBackend()

    resolved_store = store or JarvisStore(base_cfg.data_dir)
    resolved_timers = timers or TimerManager()
    default_companion = CompanionBridge(resolved_store)
    default_agent = JarvisAgent(base_cfg, store=resolved_store, timers=resolved_timers)
    default_agent.services.cloud_runtime = multi_user_enabled
    default_agent.services.companion = default_companion
    default_agent.services.music_gcs = gcs_music
    default_agent.services.session_scope = "default"
    default_hub = JarvisHub(default_agent, cloud_runtime=multi_user_enabled)
    default_session = _ClientSession(
        session_id="default",
        config=base_cfg,
        store=resolved_store,
        timers=resolved_timers,
        agent=default_agent,
        hub=default_hub,
        last_used=time.time(),
        companion=default_companion,
    )
    isolated_sessions: dict[str, _ClientSession] = {}
    sessions_lock = asyncio.Lock()

    async def _close_and_stop_hub(hub: JarvisHub) -> None:
        clients = list(hub.clients)
        hub.clients.clear()
        for ws in clients:
            with contextlib.suppress(Exception):
                await ws.close(code=1013, reason="Session closed")
        await hub.stop()

    async def _get_session_by_id(sid: str, *, reserve_ws: bool = False) -> _ClientSession:
        evicted: list[_ClientSession] = []
        async with sessions_lock:
            existing = isolated_sessions.get(sid)
            if existing is not None:
                existing.last_used = time.time()
                if reserve_ws:
                    existing.hub._pending_clients += 1
                return existing
            while len(isolated_sessions) >= _MAX_ISOLATED_SESSIONS:
                idle_sids = [
                    k
                    for k, s in isolated_sessions.items()
                    if not s.hub.clients and s.hub._pending_clients == 0
                ]
                if not idle_sids:
                    raise _SessionCapacityError(
                        "Server is at maximum active session capacity. Please retry shortly."
                    )
                oldest_sid = min(idle_sids, key=lambda k: isolated_sessions[k].last_used)
                evicted.append(isolated_sessions.pop(oldest_sid))
            digest = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16]
            s_cfg = base_cfg.model_copy(deep=True)
            s_store = JarvisStore(base_cfg.data_dir / "sessions" / digest)
            s_timers = TimerManager()
            s_companion = CompanionBridge(s_store)
            s_agent = JarvisAgent(s_cfg, store=s_store, timers=s_timers)
            s_agent.services.cloud_runtime = multi_user_enabled
            s_agent.services.companion = s_companion
            s_agent.services.music_gcs = gcs_music
            s_agent.services.session_scope = digest
            s_hub = JarvisHub(s_agent, cloud_runtime=multi_user_enabled)
            if reserve_ws:
                s_hub._pending_clients += 1
            sess = _ClientSession(
                session_id=sid,
                config=s_cfg,
                store=s_store,
                timers=s_timers,
                agent=s_agent,
                hub=s_hub,
                last_used=time.time(),
                companion=s_companion,
            )
            isolated_sessions[sid] = sess
        for old in evicted:
            await _close_and_stop_hub(old.hub)
        return sess

    async def _resolve_http_session(request: Request) -> tuple[_ClientSession, str | None]:
        if not multi_user_enabled:
            return default_session, None
        raw_sid = (request.cookies.get(_SID_COOKIE) or "").strip()
        if _SID_RE.match(raw_sid):
            return await _get_session_by_id(raw_sid), None
        new_sid = secrets.token_urlsafe(24)
        return await _get_session_by_id(new_sid), new_sid

    def _with_sid_cookie(resp: Response, request: Request, new_sid: str | None) -> Response:
        if new_sid:
            resp.set_cookie(
                _SID_COOKIE,
                new_sid,
                max_age=_SESSION_COOKIE_MAX_AGE,
                httponly=True,
                samesite="lax",
                secure=_is_https_request(request),
                path="/",
            )
        return resp

    def _reject_cross_origin(request: Request) -> JSONResponse | None:
        if not _is_same_origin(request.headers, request.url.scheme):
            return JSONResponse({"error": "Cross-origin request blocked."}, status_code=403)
        return None

    def _enforce_cloud_endpoint_urls(updates: dict[str, Any]) -> None:
        if not multi_user_enabled:
            return
        from .tools import validate_public_url

        for field_name in ("openai_base_url", "ollama_host"):
            raw = updates.get(field_name)
            if isinstance(raw, str) and raw.strip():
                validate_public_url(raw.strip())

    async def _read_bounded_form(request: Request, max_bytes: int) -> Any:
        total = 0
        chunks: list[bytes] = []
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise OverflowError("Upload exceeds maximum allowed size.")
            chunks.append(chunk)
        body = b"".join(chunks)

        async def _replay_receive() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        bounded_req = Request(request.scope, receive=_replay_receive)
        return await bounded_req.form()

    async def _handle_capacity_error(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"error": str(exc)}, status_code=503)

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette):
        if not multi_user_enabled:
            await default_hub.start()
        log_cloud_event(
            "startup",
            "Jarvis HUD service started",
            logger_name="jarvis.server",
            multi_user=multi_user_enabled,
            mode=default_agent.mode,
            revision=os.getenv("K_REVISION", ""),
        )
        try:
            yield
        finally:
            log_cloud_event("shutdown", "Jarvis HUD service stopping", logger_name="jarvis.server")
            await _close_and_stop_hub(default_hub)
            async with sessions_lock:
                to_stop = list(isolated_sessions.values())
                isolated_sessions.clear()
            for sess in to_stop:
                await _close_and_stop_hub(sess.hub)

    async def index(request: Request) -> Response:
        index_file = WEB_DIR / "index.html"
        if not index_file.is_file():
            return JSONResponse({"error": "HUD frontend assets missing."}, status_code=500)
        _, new_sid = await _resolve_http_session(request)
        return _with_sid_cookie(FileResponse(index_file, headers=INDEX_CACHE_HEADERS), request, new_sid)

    async def favicon(_request: Request) -> Response:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
            '<circle cx="16" cy="16" r="14" fill="#05090d" stroke="#38d9f5" stroke-width="2.5"/>'
            '<circle cx="16" cy="16" r="5" fill="#38d9f5"/>'
            "</svg>"
        )
        return Response(content=svg, media_type="image/svg+xml")

    async def web_manifest(_request: Request) -> Response:
        manifest_path = WEB_DIR / "manifest.webmanifest"
        if not manifest_path.is_file():
            return JSONResponse({"error": "Web manifest missing."}, status_code=404)
        return FileResponse(
            manifest_path,
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache, must-revalidate"},
        )

    async def service_worker(_request: Request) -> Response:
        sw_path = WEB_DIR / "sw.js"
        if not sw_path.is_file():
            return Response(content="", status_code=404)
        return FileResponse(
            sw_path,
            media_type="application/javascript",
            headers={
                "Cache-Control": "no-cache, must-revalidate",
                "Service-Worker-Allowed": "/",
            },
        )

    async def asset_links(_request: Request) -> Response:
        import os

        env_pkg = (os.getenv("JARVIS_TWA_PACKAGE") or "").strip()
        env_sha = (os.getenv("JARVIS_TWA_SHA256") or "").strip()
        if env_pkg and env_sha:
            fps = [fp.strip() for fp in env_sha.split(",") if fp.strip()]
            return JSONResponse(
                [
                    {
                        "relation": ["delegate_permission/common.handle_all_urls"],
                        "target": {
                            "namespace": "android_app",
                            "package_name": env_pkg,
                            "sha256_cert_fingerprints": fps,
                        },
                    }
                ],
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )
        links_path = WEB_DIR / ".well-known" / "assetlinks.json"
        if not links_path.is_file():
            return JSONResponse([], headers={"Cache-Control": "no-cache, must-revalidate"})
        return FileResponse(
            links_path,
            media_type="application/json",
            headers={"Cache-Control": "no-cache, must-revalidate"},
        )

    async def download_apk(request: Request) -> Response:
        import re

        filename = request.path_params.get("filename", "")
        downloads_dir = (WEB_DIR / "downloads").resolve()
        if filename == "latest.apk":
            apks = []
            if downloads_dir.is_dir():
                for p in downloads_dir.glob("*.apk"):
                    if p.name == "latest.apk" or ".." in p.name or not re.fullmatch(r"[A-Za-z0-9._-]+\.apk", p.name):
                        continue
                    resolved = p.resolve()
                    if resolved.parent != downloads_dir or not resolved.is_file():
                        continue
                    ver_m = re.search(r"(\d+)\.(\d+)\.(\d+)", p.name)
                    ver = tuple(int(g) for g in ver_m.groups()) if ver_m else (0, 0, 0)
                    apks.append((ver, resolved.stat().st_mtime, p.name))
            if not apks:
                return JSONResponse({"error": "No APK available."}, status_code=404)
            apks.sort(reverse=True)
            return RedirectResponse(
                url=f"/download/{apks[0][2]}",
                status_code=302,
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )
        if not re.fullmatch(r"[A-Za-z0-9._-]+\.apk", filename) or ".." in filename:
            return JSONResponse({"error": "File not found."}, status_code=404)
        target = (downloads_dir / filename).resolve()
        if target.parent != downloads_dir or not target.is_file():
            return JSONResponse({"error": "APK not found."}, status_code=404)
        return FileResponse(
            target,
            media_type="application/vnd.android.package-archive",
            filename=filename,
            headers={"Cache-Control": "no-cache, must-revalidate"},
        )

    async def firebase_config(_request: Request) -> JSONResponse:
        fb_path = base_cfg.workspace_dir / "firebase-applet-config.json"
        if not fb_path.is_file():
            fb_path = Path(__file__).resolve().parent.parent / "firebase-applet-config.json"
        if not fb_path.is_file():
            return JSONResponse({})
        try:
            raw = json.loads(fb_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return JSONResponse({})
        allowed_keys = (
            "apiKey",
            "appId",
            "authDomain",
            "messagingSenderId",
            "projectId",
            "projectNumber",
            "storageBucket",
            "firestoreDatabaseId",
            "version",
        )
        return JSONResponse({k: raw[k] for k in allowed_keys if k in raw})

    async def health(request: Request) -> JSONResponse:
        raw_sid = (request.cookies.get(_SID_COOKIE) or "").strip()
        sess = isolated_sessions.get(raw_sid) if (multi_user_enabled and raw_sid) else None
        if sess is None:
            sess = default_session
        return JSONResponse(
            {
                "ok": True,
                "mode": sess.agent.mode,
                "session_id": sess.agent.session_id,
                "multi_user": multi_user_enabled,
                "revision": os.getenv("K_REVISION", ""),
                "cloud_logging": is_cloud_logging_enabled(),
            }
        )

    async def get_status(request: Request) -> JSONResponse:
        if multi_user_enabled:
            raw_sid = (request.cookies.get(_SID_COOKIE) or "").strip()
            sess = isolated_sessions.get(raw_sid) if _SID_RE.match(raw_sid) else None
            if sess is not None:
                sess.last_used = time.time()
            else:
                sess = default_session
            new_sid = None
        else:
            sess, new_sid = default_session, None
        return _with_sid_cookie(
            JSONResponse(
                {
                    **sess.agent.status_snapshot(),
                    "config": sess.config.public_dict(),
                    "server_uptime_seconds": int(time.time() - sess.hub.started_at),
                },
            ),
            request,
            new_sid,
        )

    async def get_telemetry(request: Request) -> JSONResponse:
        sess, new_sid = await _resolve_http_session(request)
        return _with_sid_cookie(JSONResponse(sess.hub.build_telemetry_payload()), request, new_sid)

    # --- Config ---
    async def get_config(request: Request) -> JSONResponse:
        sess, new_sid = await _resolve_http_session(request)
        return _with_sid_cookie(JSONResponse(sess.config.public_dict()), request, new_sid)

    async def update_config(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "JSON body must be an object."}, status_code=400)
        persist = bool(body.pop("persist", False)) and not multi_user_enabled
        try:
            _enforce_cloud_endpoint_urls(body)
            sess.config.apply_updates(body, persist=persist)
            sess.agent.rebuild_agent()
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        payload = sess.config.public_dict()
        await sess.hub.broadcast({"type": "config_updated", "config": payload, "status": sess.agent.status_snapshot()})
        return _with_sid_cookie(JSONResponse(payload), request, new_sid)

    # --- Memories ---
    async def list_memories(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        q = request.query_params.get("q")
        return _with_sid_cookie(JSONResponse({"items": sess.store.list_memories(query=q)}), request, new_sid)

    async def create_memory(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
            item = sess.store.add_memory(
                fact=str(body.get("fact", "")),
                category=str(body.get("category", "general")),
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await sess.hub.broadcast({"type": "data_sync", "memories": sess.store.list_memories(limit=30)})
        return _with_sid_cookie(JSONResponse(item, status_code=201), request, new_sid)

    async def delete_memory(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        ok = sess.store.delete_memory(request.path_params["item_id"])
        await sess.hub.broadcast({"type": "data_sync", "memories": sess.store.list_memories(limit=30)})
        return _with_sid_cookie(JSONResponse({"deleted": ok}, status_code=200 if ok else 404), request, new_sid)

    # --- Notes ---
    async def list_notes(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        q = request.query_params.get("q")
        return _with_sid_cookie(JSONResponse({"items": sess.store.list_notes(query=q)}), request, new_sid)

    async def create_note(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
            content = str(body.get("content", ""))
            title = str(body.get("title") or content[:36] or "Quick Note")
            item = sess.store.add_note(title=title, content=content)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await sess.hub.broadcast({"type": "data_sync", "notes": sess.store.list_notes(limit=30)})
        return _with_sid_cookie(JSONResponse(item, status_code=201), request, new_sid)

    async def delete_note(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        ok = sess.store.delete_note(request.path_params["item_id"])
        await sess.hub.broadcast({"type": "data_sync", "notes": sess.store.list_notes(limit=30)})
        return _with_sid_cookie(JSONResponse({"deleted": ok}, status_code=200 if ok else 404), request, new_sid)

    # --- Reminders ---
    async def list_reminders(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        return _with_sid_cookie(JSONResponse({"items": sess.store.list_reminders(include_completed=True)}), request, new_sid)

    async def create_reminder(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        await sess.hub.start()
        try:
            body = await request.json()
            due_raw = body.get("due_at") or body.get("due")
            due_str = str(due_raw).strip() if due_raw else ""
            parsed_due = parse_due_timestamp(due_str, tz_name=sess.config.user_timezone or None) if due_str else None
            if due_str and parsed_due is None:
                raise ValueError(f"Could not understand reminder time '{due_str}'.")
            item = sess.store.add_reminder(text=str(body.get("text", "")), due_at=parsed_due)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await sess.hub.broadcast(
            {"type": "data_sync", "reminders": sess.store.list_reminders(include_completed=True)[:30]},
        )
        return _with_sid_cookie(JSONResponse(item, status_code=201), request, new_sid)

    async def complete_reminder(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        ok = sess.store.complete_reminder(request.path_params["item_id"])
        await sess.hub.broadcast(
            {"type": "data_sync", "reminders": sess.store.list_reminders(include_completed=True)[:30]},
        )
        return _with_sid_cookie(JSONResponse({"completed": ok}, status_code=200 if ok else 404), request, new_sid)

    async def delete_reminder(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        ok = sess.store.delete_reminder(request.path_params["item_id"])
        await sess.hub.broadcast(
            {"type": "data_sync", "reminders": sess.store.list_reminders(include_completed=True)[:30]},
        )
        return _with_sid_cookie(JSONResponse({"deleted": ok}, status_code=200 if ok else 404), request, new_sid)

    # --- Timers ---
    async def list_timers(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        return _with_sid_cookie(JSONResponse({"items": sess.timers.list_active()}), request, new_sid)

    async def create_timer(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        await sess.hub.start()
        try:
            body = await request.json()
            item = sess.timers.start(
                duration_seconds=int(body.get("seconds", 60)),
                label=str(body.get("label", "Timer")),
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await sess.hub.broadcast(sess.hub.build_telemetry_payload())
        return _with_sid_cookie(JSONResponse(item, status_code=201), request, new_sid)

    async def delete_timer(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        ok = sess.timers.cancel(request.path_params["item_id"])
        await sess.hub.broadcast(sess.hub.build_telemetry_payload())
        return _with_sid_cookie(JSONResponse({"cancelled": ok}, status_code=200 if ok else 404), request, new_sid)

    # --- Sessions ---
    async def list_sessions(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        return _with_sid_cookie(JSONResponse({"items": sess.store.list_sessions()}), request, new_sid)

    async def new_session(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        await sess.hub.cancel_active_turn()
        sess.attachments.clear()
        sid = sess.agent.reset_session()
        await sess.hub.broadcast(sess.hub.build_state_snapshot())
        return _with_sid_cookie(JSONResponse({"session_id": sid}), request, new_sid)

    # --- Attachments ---
    async def upload_attachments(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        cl_header = request.headers.get("content-length")
        if cl_header:
            with contextlib.suppress(ValueError):
                if int(cl_header) > MAX_BATCH_BYTES + 2 * 1024 * 1024:
                    return _with_sid_cookie(
                        JSONResponse(
                            {"error": "Attachment batch exceeds maximum allowed size (15 MB)."},
                            status_code=413,
                        ),
                        request,
                        new_sid,
                    )
        prune_attachments(sess.attachments)
        form = None
        created: list[dict[str, Any]] = []
        try:
            form = await _read_bounded_form(request, MAX_BATCH_BYTES + 2 * 1024 * 1024)
            raw_files = [item for item in form.getlist("files") if hasattr(item, "read")]
            if not raw_files:
                single = form.get("file")
                if single is not None and hasattr(single, "read"):
                    raw_files = [single]
            if not raw_files:
                return _with_sid_cookie(
                    JSONResponse({"error": "No file uploaded."}, status_code=400),
                    request,
                    new_sid,
                )
            if len(raw_files) > MAX_FILES_PER_MESSAGE:
                return _with_sid_cookie(
                    JSONResponse(
                        {"error": f"You can attach up to {MAX_FILES_PER_MESSAGE} files per message."},
                        status_code=400,
                    ),
                    request,
                    new_sid,
                )
            parsed_batch: list[ParsedAttachment] = []
            total_bytes = 0
            for upload in raw_files:
                buf = bytearray()
                while True:
                    chunk = await upload.read(min(1024 * 1024, (MAX_FILE_BYTES + 1) - len(buf)))
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > MAX_FILE_BYTES:
                        raise ValueError(
                            f"'{getattr(upload, 'filename', 'file') or 'file'}' exceeds the 8 MB per-file limit.",
                        )
                total_bytes += len(buf)
                if total_bytes > MAX_BATCH_BYTES:
                    return _with_sid_cookie(
                        JSONResponse(
                            {"error": "Attachment batch exceeds the 15 MB total limit."},
                            status_code=413,
                        ),
                        request,
                        new_sid,
                    )
                parsed = parse_uploaded_attachment(
                    filename=getattr(upload, "filename", "file") or "file",
                    content_type=getattr(upload, "content_type", "application/octet-stream") or "application/octet-stream",
                    data=bytes(buf),
                )
                parsed_batch.append(parsed)
            for parsed in parsed_batch:
                sess.attachments[parsed.id] = parsed
                created.append(parsed.public_dict())
            prune_attachments(sess.attachments)
        except OverflowError:
            return _with_sid_cookie(
                JSONResponse({"error": "Attachment batch exceeds maximum allowed size (15 MB)."}, status_code=413),
                request,
                new_sid,
            )
        except ValueError as exc:
            return _with_sid_cookie(JSONResponse({"error": str(exc)}, status_code=400), request, new_sid)
        finally:
            if form is not None:
                with contextlib.suppress(Exception):
                    await form.close()
        return _with_sid_cookie(JSONResponse({"ok": True, "attachments": created}), request, new_sid)

    async def delete_attachment(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        att_id = str(request.path_params.get("att_id") or "")
        removed = sess.attachments.pop(att_id, None) is not None
        return _with_sid_cookie(JSONResponse({"ok": removed}), request, new_sid)

    # --- Lyria Music Studio ---
    def _get_generated_store(sess: _ClientSession) -> dict[str, Any]:
        store = getattr(sess.agent.services, "generated_tracks", None)
        if not isinstance(store, dict):
            store = {}
            sess.agent.services.generated_tracks = store
        return store

    async def list_generated_music(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        mem_store = _get_generated_store(sess)
        prune_generated_tracks(mem_store)
        by_id: dict[str, dict[str, Any]] = {}
        for rec in sess.store.list_music_tracks(limit=40):
            tid = str(rec.get("id") or "")
            if tid:
                by_id[tid] = record_public_dict(rec)
        for tid, tr in mem_store.items():
            if tid not in by_id:
                by_id[tid] = tr.public_dict()
        items = sorted(by_id.values(), key=lambda t: int(t.get("created_at") or 0), reverse=True)
        return _with_sid_cookie(
            JSONResponse(
                {
                    "items": items,
                    "flow_music_url": FLOW_MUSIC_URL,
                    "storage_backend": "gcs" if gcs_music.enabled else "local",
                },
            ),
            request,
            new_sid,
        )

    async def search_music_api(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        q = (request.query_params.get("q") or "").strip()[:160]
        if not q:
            return _with_sid_cookie(JSONResponse({"error": "Missing query parameter 'q'."}, status_code=400), request, new_sid)
        try:
            yt_key = getattr(sess.agent.services, "youtube_api_key", None)
            yt_key_val = yt_key.get_secret_value() if hasattr(yt_key, "get_secret_value") else (str(yt_key) if yt_key else "")
            tracks = await sess.agent.services._search_youtube_videos(q, yt_key_val, limit=5)
            return _with_sid_cookie(JSONResponse({"query": q, "source": "youtube", "tracks": tracks}), request, new_sid)
        except Exception:
            return _with_sid_cookie(JSONResponse({"query": q, "source": "youtube", "tracks": []}), request, new_sid)

    async def kokoro_catalog_api(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        qp = request.query_params
        q = (qp.get("q") or "").strip()[:120]
        genre = (qp.get("genre") or "").strip()[:40]
        season = (qp.get("season") or "").strip()[:16]
        sort = (qp.get("sort") or "TRENDING_DESC").strip()[:24]
        try:
            year = int(qp.get("year") or 0)
        except ValueError:
            year = 0
        try:
            limit = int(qp.get("limit") or 10)
        except ValueError:
            limit = 10
        try:
            data = await sess.agent.services.search_kokoro_anime(
                query=q,
                genre=genre,
                season=season,
                year=year,
                sort=sort,
                limit=limit,
            )
            return _with_sid_cookie(JSONResponse(data), request, new_sid)
        except Exception as exc:
            return _with_sid_cookie(
                JSONResponse({"source": "kokoro", "items": [], "error": str(exc)[:200]}, status_code=502),
                request,
                new_sid,
            )

    _kokoro_themes_cache: dict[int, tuple[float, dict[str, Any]]] = {}

    async def kokoro_themes_api(request: Request) -> Response:
        origin = request.headers.get("origin", "")
        allowed_origin = origin if origin in ("https://raidennyx.github.io", "https://jarvis-hud.cloud.run") else "https://raidennyx.github.io"
        cors_headers = {
            "Access-Control-Allow-Origin": allowed_origin,
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Cache-Control": "public, max-age=86400",
        }
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=cors_headers)

        try:
            id_mal = int(request.path_params.get("id_mal") or 0)
        except ValueError:
            id_mal = 0
        if id_mal <= 0:
            return JSONResponse({"error": "Invalid id_mal"}, status_code=400, headers=cors_headers)

        now = time.time()
        cached = _kokoro_themes_cache.get(id_mal)
        if cached and now - cached[0] < 7 * 86400:
            return JSONResponse(cached[1], headers=cors_headers)

        openings: list[str] = []
        endings: list[str] = []
        source = "none"
        import httpx
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            # 1) AnimeThemes API (server-side, avoids browser CORS)
            try:
                at_url = (
                    "https://api.animethemes.moe/anime"
                    f"?filter[has]=resources&filter[site]=MyAnimeList&filter[external_id]={id_mal}"
                    "&include=animethemes.song.artists"
                )
                r = await client.get(at_url, headers={"Accept": "application/json", "User-Agent": "JarvisKokoroProxy/1.0"})
                if r.status_code == 200:
                    j = r.json()
                    items = ((j.get("anime") or [{}])[0]).get("animethemes") or []
                    for it in items:
                        song = it.get("song") or {}
                        title = str(song.get("title") or "").strip()
                        if not title:
                            continue
                        artists = [str(a.get("name") or "").strip() for a in (song.get("artists") or []) if a.get("name")]
                        label = f'"{title}" by {", ".join(artists)}' if artists else f'"{title}"'
                        t = str(it.get("type") or "").upper()
                        if t == "OP":
                            openings.append(label)
                        elif t == "ED":
                            endings.append(label)
                    if openings or endings:
                        source = "animethemes"
            except Exception as exc:
                logger.debug("AnimeThemes proxy fallback for %s: %s", id_mal, exc)

            # 2) Jikan fallback
            if not openings and not endings:
                try:
                    rj = await client.get(
                        f"https://api.jikan.moe/v4/anime/{id_mal}/themes",
                        headers={"Accept": "application/json", "User-Agent": "JarvisKokoroProxy/1.0"},
                    )
                    if rj.status_code == 200:
                        data = (rj.json() or {}).get("data") or {}
                        openings = [str(x) for x in (data.get("openings") or []) if x]
                        endings = [str(x) for x in (data.get("endings") or []) if x]
                        if openings or endings:
                            source = "jikan"
                except Exception as exc:
                    logger.debug("Jikan proxy failed for %s: %s", id_mal, exc)

        if not openings and not endings:
            return JSONResponse({"openings": [], "endings": [], "source": source}, status_code=503, headers=cors_headers)

        payload = {"openings": openings, "endings": endings, "source": source}
        _kokoro_themes_cache[id_mal] = (now, payload)
        return JSONResponse(payload, headers=cors_headers)

    async def generate_music_api(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("Request body must be a JSON object.")
        except Exception:
            return _with_sid_cookie(
                JSONResponse({"error": "Invalid JSON body.", "flow_music_url": FLOW_MUSIC_URL}, status_code=400),
                request,
                new_sid,
            )

        prompt = str(body.get("prompt") or "").strip()
        output_format = str(body.get("output_format") or "mp3").strip().lower()
        requested_model = str(body.get("model") or getattr(sess.config, "lyria_model", "lyria-4") or "lyria-4").strip().lower()
        if requested_model not in VALID_LYRIA_MODELS:
            requested_model = "lyria-4"
        previous_track_id = str(body.get("previous_track_id") or "").strip()
        raw_att_ids = body.get("attachment_ids") if isinstance(body.get("attachment_ids"), list) else []

        store = _get_generated_store(sess)
        prune_generated_tracks(store)
        prev_interaction_id = ""
        parent_track_id = ""
        if previous_track_id:
            parent_obj = store.get(previous_track_id)
            parent_meta: dict[str, Any] | None = None
            if parent_obj is not None:
                parent_meta = {
                    "id": parent_obj.id,
                    "model": parent_obj.model,
                    "interaction_id": parent_obj.interaction_id,
                }
            else:
                rec = sess.store.get_music_track_record(previous_track_id)
                if rec is not None:
                    parent_meta = rec
            if parent_meta is None:
                return _with_sid_cookie(
                    JSONResponse(
                        {"error": "Previous track not found or expired. Generate a new track first.", "flow_music_url": FLOW_MUSIC_URL},
                        status_code=400,
                    ),
                    request,
                    new_sid,
                )
            if str(parent_meta.get("model") or "") != "lyria-4" or not str(parent_meta.get("interaction_id") or ""):
                return _with_sid_cookie(
                    JSONResponse(
                        {"error": "Multi-turn editing is only supported on Lyria 4 tracks.", "flow_music_url": FLOW_MUSIC_URL},
                        status_code=400,
                    ),
                    request,
                    new_sid,
                )
            prev_interaction_id = str(parent_meta["interaction_id"])
            parent_track_id = str(parent_meta["id"])
            requested_model = "lyria-4"

        reference_blocks: list[dict[str, Any]] = []
        if raw_att_ids:
            prune_attachments(sess.attachments)
            for aid in raw_att_ids:
                att = sess.attachments.get(str(aid))
                if att is None or not att.raw_b64:
                    continue
                if requested_model == "lyria-4":
                    if att.kind == "audio" and att.media_type in ("audio/mpeg", "audio/wav"):
                        reference_blocks.append({"type": "audio", "mime_type": att.media_type, "data": att.raw_b64})
                        break
                elif att.kind == "image" and len(reference_blocks) < 10:
                    reference_blocks.append({"type": "image", "mime_type": att.media_type, "data": att.raw_b64})

        gem_key = sess.config.gemini_api_key.get_secret_value() if sess.config.gemini_api_key else ""
        try:
            track = await generate_lyria_track(
                api_key=gem_key,
                prompt=prompt,
                model=requested_model,
                output_format=output_format,
                previous_interaction_id=prev_interaction_id,
                parent_track_id=parent_track_id,
                reference_blocks=reference_blocks,
            )
        except ValueError as exc:
            log_cloud_event(
                "music_generate_error",
                f"Lyria generation rejected ({requested_model})",
                level=logging.WARNING,
                logger_name="jarvis.music_studio",
                model=requested_model,
                is_edit=bool(previous_track_id),
                error=str(exc)[:180],
            )
            return _with_sid_cookie(
                JSONResponse({"error": str(exc), "flow_music_url": FLOW_MUSIC_URL}, status_code=400),
                request,
                new_sid,
            )

        gcs_object = ""
        if gcs_music.enabled:
            obj_name = gcs_music.object_name(track.id, track.ext, sess.agent.services.session_scope)
            if await gcs_music.upload(obj_name, track.audio_bytes, track.mime_type):
                gcs_object = obj_name
        meta = track.public_dict()
        sess.store.save_music_track({**meta, "gcs_object": gcs_object, "created_at": track.created_at}, track.audio_bytes)
        meta["persisted"] = True
        store[track.id] = track
        sess.agent.services.last_generated_track_id = track.id
        prune_generated_tracks(store)
        log_cloud_event(
            "music_generate_ok",
            f"Generated Lyria track ({track.model}, {track.ext})",
            logger_name="jarvis.music_studio",
            model=track.model,
            ext=track.ext,
            size_bytes=track.size,
            is_edit=bool(parent_track_id),
            gcs_backed=bool(gcs_object),
        )
        return _with_sid_cookie(
            JSONResponse({"ok": True, "track": meta, "flow_music_url": FLOW_MUSIC_URL}),
            request,
            new_sid,
        )

    async def stream_generated_music(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        store = _get_generated_store(sess)
        prune_generated_tracks(store)
        track_id = str(request.path_params.get("track_id") or "")
        track = store.get(track_id)
        data: bytes | None = track.audio_bytes if track is not None else None
        title = track.title if track is not None else ""
        ext = track.ext if track is not None else "mp3"
        mime_type = track.mime_type if track is not None else "audio/mpeg"

        if data is None:
            rec = sess.store.get_music_track_record(track_id)
            if rec is not None:
                title = str(rec.get("title") or "jarvis-track")
                ext = "wav" if str(rec.get("ext") or "mp3").lower() == "wav" else "mp3"
                mime_type = str(rec.get("mime_type") or ("audio/wav" if ext == "wav" else "audio/mpeg"))
                data = sess.store.read_music_audio(track_id, ext)
                if data is None and gcs_music.enabled and rec.get("gcs_object"):
                    data = await gcs_music.download(str(rec["gcs_object"]))

        if data is None:
            return _with_sid_cookie(
                JSONResponse({"error": "Generated track not found or expired."}, status_code=404),
                request,
                new_sid,
            )

        total = len(data)
        filename = sanitize_track_filename(title, ext)
        download_flag = str(request.query_params.get("download") or "").lower() in ("1", "true", "yes")
        disposition = f'attachment; filename="{filename}"' if download_flag else f'inline; filename="{filename}"'
        base_headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, no-store",
            "Content-Disposition": disposition,
        }

        range_header = (request.headers.get("range") or "").strip()
        if range_header and total > 0:
            m = re.match(r"^bytes=(\d*)-(\d*)$", range_header)
            if not m or (m.group(1) == "" and m.group(2) == ""):
                return _with_sid_cookie(
                    Response(status_code=416, headers={**base_headers, "Content-Range": f"bytes */{total}"}),
                    request,
                    new_sid,
                )
            start_s, end_s = m.group(1), m.group(2)
            if start_s == "":
                suffix_len = int(end_s)
                if suffix_len <= 0:
                    return _with_sid_cookie(
                        Response(status_code=416, headers={**base_headers, "Content-Range": f"bytes */{total}"}),
                        request,
                        new_sid,
                    )
                start = max(0, total - suffix_len)
                end = total - 1
            else:
                start = int(start_s)
                end = int(end_s) if end_s != "" else total - 1
                if start >= total or end < start:
                    return _with_sid_cookie(
                        Response(status_code=416, headers={**base_headers, "Content-Range": f"bytes */{total}"}),
                        request,
                        new_sid,
                    )
                end = min(end, total - 1)
            chunk = data[start : end + 1]
            return _with_sid_cookie(
                Response(
                    content=chunk,
                    status_code=206,
                    media_type=mime_type,
                    headers={
                        **base_headers,
                        "Content-Range": f"bytes {start}-{end}/{total}",
                        "Content-Length": str(len(chunk)),
                    },
                ),
                request,
                new_sid,
            )

        return _with_sid_cookie(
            Response(
                content=data,
                status_code=200,
                media_type=mime_type,
                headers={**base_headers, "Content-Length": str(total)},
            ),
            request,
            new_sid,
        )

    async def delete_generated_music(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        store = _get_generated_store(sess)
        track_id = str(request.path_params.get("track_id") or "")
        removed_mem = store.pop(track_id, None) is not None
        rec = sess.store.get_music_track_record(track_id)
        if rec and gcs_music.enabled and rec.get("gcs_object"):
            await gcs_music.delete(str(rec["gcs_object"]))
        removed_db = sess.store.delete_music_track(track_id)
        removed = removed_mem or removed_db
        if removed and getattr(sess.agent.services, "last_generated_track_id", "") == track_id:
            newest = max(store.values(), key=lambda t: t.created_at, default=None)
            if newest is not None:
                sess.agent.services.last_generated_track_id = newest.id
            else:
                remaining = sess.store.list_music_tracks(limit=10)
                editable = next(
                    (r for r in remaining if str(r.get("model") or "") == "lyria-4" and str(r.get("interaction_id") or "")),
                    None,
                )
                pick = editable or (remaining[0] if remaining else None)
                sess.agent.services.last_generated_track_id = str(pick.get("id") or "") if pick else ""
        return _with_sid_cookie(JSONResponse({"ok": removed}), request, new_sid)

    # --- Voice ---
    async def voice_tts(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
            text = str(body.get("text", "")).strip()
            language = str(body.get("language", "")).strip() or None
            preset = str(body.get("preset", "")).strip() or None
            backend = str(body.get("backend", "")).strip() or None
            voice_id = str(body.get("voice_id", "")).strip() or None
        except Exception:
            return _with_sid_cookie(JSONResponse({"error": "Invalid JSON body."}, status_code=400), request, new_sid)
        if not text:
            return _with_sid_cookie(JSONResponse({"error": "Text is required."}, status_code=400), request, new_sid)
        try:
            audio = await synthesize_speech(
                text,
                sess.config,
                language=language,
                preset=preset,
                backend=backend,
                voice_id=voice_id,
            )
        except Exception as exc:
            import logging

            used_backend = (backend or sess.config.active_tts_backend() or "cloud").strip().lower()
            raw_err = str(exc)
            logging.getLogger("jarvis.server").warning("Cloud TTS (%s) failed: %s", used_backend, raw_err)
            low_err = raw_err.lower()
            if "429" in low_err or "resource_exhausted" in low_err or "quota" in low_err or "rate limit" in low_err:
                retry_after = _parse_retry_after_seconds(raw_err)
                wait_label = _format_wait_duration(retry_after)
                return _with_sid_cookie(
                    JSONResponse(
                        {
                            "mode": "browser",
                            "code": "quota_exceeded",
                            "backend": used_backend,
                            "retry_after_seconds": retry_after,
                            "warning": f"{used_backend.title()} TTS quota reached (retry in {wait_label}) — using browser voice.",
                        }
                    ),
                    request,
                    new_sid,
                )
            short_msg = raw_err.split("{", 1)[0].strip(" .:-") or f"{used_backend.title()} TTS request failed"
            return _with_sid_cookie(
                JSONResponse(
                    {
                        "mode": "browser",
                        "code": "tts_error",
                        "backend": used_backend,
                        "warning": short_msg[:140],
                    }
                ),
                request,
                new_sid,
            )
        if audio is None:
            return _with_sid_cookie(JSONResponse({"mode": "browser"}), request, new_sid)
        return _with_sid_cookie(
            Response(
                content=audio.audio_bytes,
                media_type=audio.media_type,
                headers={"X-Jarvis-TTS-Backend": audio.backend},
            ),
            request,
            new_sid,
        )

    async def voice_stt(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        cl_header = request.headers.get("content-length")
        if cl_header:
            with contextlib.suppress(ValueError):
                if int(cl_header) > _MAX_STT_UPLOAD_BYTES + 1024 * 1024:
                    return _with_sid_cookie(
                        JSONResponse(
                            {"error": "Audio upload exceeds maximum allowed size (10 MB)."},
                            status_code=413,
                        ),
                        request,
                        new_sid,
                    )
        form = None
        try:
            form = await _read_bounded_form(request, _MAX_STT_UPLOAD_BYTES + 1024 * 1024)
            upload = form.get("file")
            language = str(form.get("language", "")).strip() or None
            if upload is None or not hasattr(upload, "read"):
                return _with_sid_cookie(
                    JSONResponse({"error": "Missing audio file upload."}, status_code=400),
                    request,
                    new_sid,
                )
            buf = bytearray()
            while True:
                chunk = await upload.read(min(1024 * 1024, (_MAX_STT_UPLOAD_BYTES + 1) - len(buf)))
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > _MAX_STT_UPLOAD_BYTES:
                    return _with_sid_cookie(
                        JSONResponse(
                            {"error": "Audio upload exceeds maximum allowed size (10 MB)."},
                            status_code=413,
                        ),
                        request,
                        new_sid,
                    )
            audio_bytes = bytes(buf)
            result = await transcribe_audio(
                audio_bytes=audio_bytes,
                filename=getattr(upload, "filename", "speech.webm") or "speech.webm",
                content_type=getattr(upload, "content_type", "audio/webm") or "audio/webm",
                config=sess.config,
                language=language,
            )
        except OverflowError:
            return _with_sid_cookie(
                JSONResponse({"error": "Audio upload exceeds maximum allowed size (10 MB)."}, status_code=413),
                request,
                new_sid,
            )
        except ValueError as exc:
            return _with_sid_cookie(JSONResponse({"error": str(exc)}, status_code=400), request, new_sid)
        except Exception as exc:
            return _with_sid_cookie(
                JSONResponse({"error": f"Transcription failed: {exc}"}, status_code=502),
                request,
                new_sid,
            )
        finally:
            if form is not None:
                with contextlib.suppress(Exception):
                    await form.close()
        if result is None:
            return _with_sid_cookie(JSONResponse({"mode": "browser", "text": ""}), request, new_sid)
        return _with_sid_cookie(JSONResponse(result), request, new_sid)

    # --- WebSocket ---
    async def ws_endpoint(websocket: WebSocket) -> None:
        if not _is_same_origin(websocket.headers, websocket.url.scheme):
            await websocket.close(code=1008)
            return
        accept_headers: list[tuple[bytes, bytes]] | None = None
        if multi_user_enabled:
            raw_sid = (websocket.cookies.get(_SID_COOKIE) or "").strip()
            if _SID_RE.match(raw_sid):
                sid = raw_sid
            else:
                sid = secrets.token_urlsafe(24)
                cookie_parts = [
                    f"{_SID_COOKIE}={sid}",
                    f"Max-Age={_SESSION_COOKIE_MAX_AGE}",
                    "Path=/",
                    "HttpOnly",
                    "SameSite=Lax",
                ]
                if _is_https_conn(websocket):
                    cookie_parts.append("Secure")
                accept_headers = [(b"set-cookie", "; ".join(cookie_parts).encode("latin-1"))]
            try:
                sess = await _get_session_by_id(sid, reserve_ws=True)
            except _SessionCapacityError:
                await websocket.close(code=1013, reason="Server busy")
                return
        else:
            sess = default_session
        reserved = multi_user_enabled
        try:
            if sess.hub._closed:
                await websocket.close(code=1013, reason="Server closing")
                return
            await sess.hub.start()
            await websocket.accept(headers=accept_headers)
            sess.hub.clients.add(websocket)
            if reserved:
                sess.hub._pending_clients = max(0, sess.hub._pending_clients - 1)
                reserved = False
            await websocket.send_text(json.dumps(sess.hub.build_state_snapshot(), ensure_ascii=False, default=str))
            while True:
                raw_msg = await websocket.receive_text()
                sess.last_used = time.time()
                try:
                    msg = json.loads(raw_msg)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "agent_event",
                                "event": {"type": "ERROR", "message": "Invalid message payload: expected JSON object."},
                            }
                        )
                    )
                    continue
                msg_type = msg.get("type")
                if msg_type == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
                elif msg_type == "message":
                    text = str(msg.get("text", "")).strip()
                    source = "voice" if msg.get("source") == "voice" else "text"
                    raw_ids = msg.get("attachment_ids")
                    turn_attachments: list[ParsedAttachment] = []
                    if isinstance(raw_ids, list):
                        prune_attachments(sess.attachments)
                        for aid in raw_ids[:MAX_FILES_PER_MESSAGE]:
                            att = sess.attachments.pop(str(aid), None)
                            if att is not None:
                                turn_attachments.append(att)
                    if text or turn_attachments:
                        await sess.hub.launch_message_turn(text, source=source, attachments=turn_attachments)
                elif msg_type == "confirm":
                    reply_id = str(msg.get("reply_id", ""))
                    decisions = msg.get("decisions", [])
                    if reply_id and isinstance(decisions, list):
                        await sess.hub.launch_confirm_turn(reply_id, decisions)
                elif msg_type == "interrupt":
                    await sess.hub.cancel_active_turn()
                elif msg_type == "set_permission_mode":
                    mode = str(msg.get("mode", "default"))
                    applied = sess.agent.set_permission_mode(mode)
                    await sess.hub.broadcast(
                        {
                            "type": "config_updated",
                            "config": sess.config.public_dict(),
                            "status": sess.agent.status_snapshot(),
                            "permission_mode": applied,
                        },
                    )
                elif msg_type == "new_session":
                    await sess.hub.cancel_active_turn()
                    sess.attachments.clear()
                    sess.agent.reset_session()
                    await sess.hub.broadcast(sess.hub.build_state_snapshot())
                elif msg_type == "create_timer":
                    try:
                        sess.timers.start(
                            duration_seconds=int(msg.get("seconds", 60)),
                            label=str(msg.get("label", "Timer")),
                        )
                        await sess.hub.broadcast(sess.hub.build_telemetry_payload())
                    except Exception as exc:
                        await websocket.send_text(json.dumps({"type": "error_toast", "message": str(exc)}))
                elif msg_type == "delete_timer":
                    sess.timers.cancel(str(msg.get("id", "")))
                    await sess.hub.broadcast(sess.hub.build_telemetry_payload())
                elif msg_type == "create_reminder":
                    try:
                        due_raw = msg.get("due_at") or msg.get("due")
                        due_str = str(due_raw).strip() if due_raw else ""
                        parsed_due = parse_due_timestamp(due_str, tz_name=sess.config.user_timezone or None) if due_str else None
                        if due_str and parsed_due is None:
                            raise ValueError(f"Could not understand reminder time '{due_str}'.")
                        sess.store.add_reminder(text=str(msg.get("text", "")), due_at=parsed_due)
                        await sess.hub.broadcast(
                            {"type": "data_sync", "reminders": sess.store.list_reminders(include_completed=True)[:30]},
                        )
                    except Exception as exc:
                        await websocket.send_text(json.dumps({"type": "error_toast", "message": str(exc)}))
                elif msg_type == "complete_reminder":
                    sess.store.complete_reminder(str(msg.get("id", "")))
                    await sess.hub.broadcast(
                        {"type": "data_sync", "reminders": sess.store.list_reminders(include_completed=True)[:30]},
                    )
                elif msg_type == "delete_reminder":
                    sess.store.delete_reminder(str(msg.get("id", "")))
                    await sess.hub.broadcast(
                        {"type": "data_sync", "reminders": sess.store.list_reminders(include_completed=True)[:30]},
                    )
                elif msg_type == "create_memory":
                    try:
                        sess.store.add_memory(
                            fact=str(msg.get("fact", "")),
                            category=str(msg.get("category", "general")),
                        )
                        await sess.hub.broadcast({"type": "data_sync", "memories": sess.store.list_memories(limit=30)})
                    except Exception as exc:
                        await websocket.send_text(json.dumps({"type": "error_toast", "message": str(exc)}))
                elif msg_type == "delete_memory":
                    sess.store.delete_memory(str(msg.get("id", "")))
                    await sess.hub.broadcast({"type": "data_sync", "memories": sess.store.list_memories(limit=30)})
                elif msg_type == "create_note":
                    try:
                        content = str(msg.get("content", ""))
                        title = str(msg.get("title") or content[:36] or "Quick Note")
                        sess.store.add_note(title=title, content=content)
                        await sess.hub.broadcast({"type": "data_sync", "notes": sess.store.list_notes(limit=30)})
                    except Exception as exc:
                        await websocket.send_text(json.dumps({"type": "error_toast", "message": str(exc)}))
                elif msg_type == "delete_note":
                    sess.store.delete_note(str(msg.get("id", "")))
                    await sess.hub.broadcast({"type": "data_sync", "notes": sess.store.list_notes(limit=30)})
                elif msg_type == "sync_cloud_memories":
                    raw_memories = msg.get("memories")
                    if isinstance(raw_memories, list):
                        sess.agent.set_cloud_memories(raw_memories)
                elif msg_type == "update_config":
                    req_id = msg.get("req_id")
                    try:
                        raw_payload = msg.get("payload") if msg.get("payload") is not None else msg.get("updates")
                        if raw_payload is None:
                            raw_payload = {}
                        if not isinstance(raw_payload, dict):
                            raise ValueError("Configuration payload must be a JSON object.")
                        updates = dict(raw_payload)
                        persist = bool(updates.pop("persist", False)) and not multi_user_enabled
                        _enforce_cloud_endpoint_urls(updates)
                        sess.config.apply_updates(updates, persist=persist)
                        sess.agent.rebuild_agent()
                        pub = sess.config.public_dict()
                        await sess.hub.broadcast({"type": "config_updated", "config": pub, "status": sess.agent.status_snapshot()})
                        ack: dict[str, Any] = {"type": "config_ack", "ok": True, "config": pub}
                        if req_id is not None:
                            ack["req_id"] = str(req_id)
                        await websocket.send_text(json.dumps(ack))
                    except Exception as exc:
                        ack_err: dict[str, Any] = {"type": "config_ack", "ok": False, "error": str(exc)}
                        if req_id is not None:
                            ack_err["req_id"] = str(req_id)
                        await websocket.send_text(json.dumps(ack_err))
        except WebSocketDisconnect:
            pass
        finally:
            if reserved:
                sess.hub._pending_clients = max(0, sess.hub._pending_clients - 1)
            sess.hub.clients.discard(websocket)

    # --- Web Push (VAPID) ---
    async def push_vapid_public_key(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        _, pub_b64u = get_or_create_vapid_keys(sess.store)
        subs = sess.store.list_push_subscriptions()
        return _with_sid_cookie(
            JSONResponse({"public_key": pub_b64u, "subscription_count": len(subs)}),
            request,
            new_sid,
        )

    async def push_subscribe(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
            endpoint = str(body.get("endpoint") or "").strip()
            keys = body.get("keys") if isinstance(body.get("keys"), dict) else {}
            p256dh = str(keys.get("p256dh") or "").strip()
            auth = str(keys.get("auth") or "").strip()
            if not endpoint.startswith("https://"):
                raise ValueError("Push endpoint must be an https:// URL.")
            from .tools import validate_public_url

            validate_public_url(endpoint)
            sess.store.add_push_subscription(
                endpoint=endpoint,
                p256dh=p256dh,
                auth=auth,
                user_agent=request.headers.get("user-agent", ""),
            )
            return _with_sid_cookie(JSONResponse({"ok": True}), request, new_sid)
        except Exception as exc:
            return _with_sid_cookie(JSONResponse({"error": str(exc)}, status_code=400), request, new_sid)

    async def push_unsubscribe(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        try:
            body = await request.json()
            endpoint = str(body.get("endpoint") or "").strip()
            removed = sess.store.delete_push_subscription(endpoint)
            return _with_sid_cookie(JSONResponse({"ok": removed}), request, new_sid)
        except Exception as exc:
            return _with_sid_cookie(JSONResponse({"error": str(exc)}, status_code=400), request, new_sid)

    async def push_test(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        subs = sess.store.list_push_subscriptions()
        if not subs:
            return _with_sid_cookie(JSONResponse({"error": "No push subscriptions registered."}, status_code=400), request, new_sid)
        ok, code = await send_web_push(
            sess.store,
            subs[0],
            {
                "title": "J.A.R.V.I.S. Push Active",
                "body": "Background reminder notifications are working.",
                "tag": "jarvis-push-test",
                "url": "/",
            },
        )
        return _with_sid_cookie(JSONResponse({"ok": ok, "status_code": code}, status_code=200 if ok else 502), request, new_sid)

    # --- Desktop Companion Agent ---
    async def companion_status(request: Request) -> Response:
        sess, new_sid = await _resolve_http_session(request)
        bridge = sess.companion
        info = bridge.status_dict() if bridge is not None else {"paired": False, "connected": False}
        return _with_sid_cookie(JSONResponse(info), request, new_sid)

    async def companion_pair(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        if sess.companion is None:
            return _with_sid_cookie(JSONResponse({"error": "Companion bridge unavailable."}, status_code=500), request, new_sid)
        token = sess.companion.generate_pairing_token()
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
        server_url = f"{scheme}://{host}"
        cmd = f"python -m jarvis.companion --server {server_url} --token {token}"
        return _with_sid_cookie(
            JSONResponse({"ok": True, "token": token, "command": cmd, "status": sess.companion.status_dict()}),
            request,
            new_sid,
        )

    async def companion_revoke(request: Request) -> Response:
        blocked = _reject_cross_origin(request)
        if blocked is not None:
            return blocked
        sess, new_sid = await _resolve_http_session(request)
        if sess.companion is not None:
            sess.companion.revoke_pairing_token()
        return _with_sid_cookie(JSONResponse({"ok": True}), request, new_sid)

    async def ws_companion_endpoint(websocket: WebSocket) -> None:
        token = (websocket.query_params.get("token") or "").strip()
        if not token:
            await websocket.close(code=4001, reason="Missing token")
            return
        matched: CompanionBridge | None = None
        if default_session.companion and default_session.companion.verify_token(token):
            matched = default_session.companion
        else:
            async with sessions_lock:
                candidates = list(isolated_sessions.values())
            for sess in candidates:
                if sess.companion and sess.companion.verify_token(token):
                    matched = sess.companion
                    break
        if matched is None:
            await websocket.close(code=4001, reason="Invalid companion token")
            return
        await websocket.accept()
        await matched.handle_ws(websocket)

    # --- Gemini Live Bidirectional Voice ---
    async def ws_live_endpoint(websocket: WebSocket) -> None:
        if not _is_same_origin(websocket.headers, websocket.url.scheme):
            await websocket.close(code=1008, reason="Cross-origin WebSocket rejected")
            return
        accept_headers: list[tuple[bytes, bytes]] | None = None
        if multi_user_enabled:
            raw_sid = (websocket.cookies.get(_SID_COOKIE) or "").strip()
            if _SID_RE.match(raw_sid):
                sid = raw_sid
            else:
                sid = secrets.token_urlsafe(24)
                cookie_parts = [
                    f"{_SID_COOKIE}={sid}",
                    f"Max-Age={_SESSION_COOKIE_MAX_AGE}",
                    "Path=/",
                    "HttpOnly",
                    "SameSite=Lax",
                ]
                if _is_https_conn(websocket):
                    cookie_parts.append("Secure")
                accept_headers = [(b"set-cookie", "; ".join(cookie_parts).encode("latin-1"))]
            try:
                sess = await _get_session_by_id(sid, reserve_ws=True)
            except _SessionCapacityError:
                await websocket.close(code=1013, reason="Server busy")
                return
        else:
            sess = default_session
        reserved = multi_user_enabled
        try:
            await websocket.accept(headers=accept_headers)
            if reserved:
                sess.hub._pending_clients = max(0, sess.hub._pending_clients - 1)
                reserved = False
            log_cloud_event("live_voice_connect", "Gemini Live voice session opened", logger_name="jarvis.live_voice")
            await run_live_voice_session(websocket, sess.config)
        except Exception as exc:
            log_cloud_event(
                "live_voice_error",
                f"Gemini Live voice session error: {type(exc).__name__}",
                level=logging.WARNING,
                logger_name="jarvis.live_voice",
                error=str(exc)[:180],
            )
            with contextlib.suppress(Exception):
                await websocket.send_text(json.dumps({"type": "error", "message": str(exc)[:200]}))
                await websocket.close(code=1011)
        finally:
            if reserved:
                sess.hub._pending_clients = max(0, sess.hub._pending_clients - 1)

    routes = [
        Route("/", index, methods=["GET"]),
        Route("/favicon.ico", favicon, methods=["GET"]),
        Route("/manifest.webmanifest", web_manifest, methods=["GET"]),
        Route("/sw.js", service_worker, methods=["GET"]),
        Route("/.well-known/assetlinks.json", asset_links, methods=["GET"]),
        Route("/download/{filename}", download_apk, methods=["GET"]),
        Route("/api/firebase-config", firebase_config, methods=["GET"]),
        Route("/api/health", health, methods=["GET"]),
        Route("/api/status", get_status, methods=["GET"]),
        Route("/api/telemetry", get_telemetry, methods=["GET"]),
        Route("/api/config", get_config, methods=["GET"]),
        Route("/api/config", update_config, methods=["POST"]),
        Route("/api/memory", list_memories, methods=["GET"]),
        Route("/api/memory", create_memory, methods=["POST"]),
        Route("/api/memory/{item_id}", delete_memory, methods=["DELETE"]),
        Route("/api/notes", list_notes, methods=["GET"]),
        Route("/api/notes", create_note, methods=["POST"]),
        Route("/api/notes/{item_id}", delete_note, methods=["DELETE"]),
        Route("/api/reminders", list_reminders, methods=["GET"]),
        Route("/api/reminders", create_reminder, methods=["POST"]),
        Route("/api/reminders/{item_id}/complete", complete_reminder, methods=["POST"]),
        Route("/api/reminders/{item_id}", delete_reminder, methods=["DELETE"]),
        Route("/api/timers", list_timers, methods=["GET"]),
        Route("/api/timers", create_timer, methods=["POST"]),
        Route("/api/timers/{item_id}", delete_timer, methods=["DELETE"]),
        Route("/api/sessions", list_sessions, methods=["GET"]),
        Route("/api/sessions/new", new_session, methods=["POST"]),
        Route("/api/attachments", upload_attachments, methods=["POST"]),
        Route("/api/attachments/{att_id}", delete_attachment, methods=["DELETE"]),
        Route("/api/music/generated", list_generated_music, methods=["GET"]),
        Route("/api/music/search", search_music_api, methods=["GET"]),
        Route("/api/kokoro/catalog", kokoro_catalog_api, methods=["GET"]),
        Route("/api/kokoro/themes/{id_mal:int}", kokoro_themes_api, methods=["GET", "OPTIONS"]),
        Route("/api/music/generate", generate_music_api, methods=["POST"]),
        Route("/api/music/generated/{track_id}", stream_generated_music, methods=["GET"]),
        Route("/api/music/generated/{track_id}", delete_generated_music, methods=["DELETE"]),
        Route("/api/push/vapid-public-key", push_vapid_public_key, methods=["GET"]),
        Route("/api/push/subscribe", push_subscribe, methods=["POST"]),
        Route("/api/push/subscribe", push_unsubscribe, methods=["DELETE"]),
        Route("/api/push/test", push_test, methods=["POST"]),
        Route("/api/companion/status", companion_status, methods=["GET"]),
        Route("/api/companion/pair", companion_pair, methods=["POST"]),
        Route("/api/companion/pair", companion_revoke, methods=["DELETE"]),
        Route("/api/voice/tts", voice_tts, methods=["POST"]),
        Route("/api/voice/stt", voice_stt, methods=["POST"]),
        WebSocketRoute("/ws", ws_endpoint),
        WebSocketRoute("/ws/live", ws_live_endpoint),
        WebSocketRoute("/ws/companion", ws_companion_endpoint),
        Mount("/static", app=_RevalidatingStaticFiles(directory=str(WEB_DIR)), name="static"),
    ]

    app = Starlette(
        debug=False,
        routes=routes,
        middleware=[Middleware(_SecurityHeadersMiddleware)],
        lifespan=lifespan,
        exception_handlers={_SessionCapacityError: _handle_capacity_error},
    )
    app.state.jarvis_hub = default_hub
    app.state.jarvis_agent = default_agent
    return app
