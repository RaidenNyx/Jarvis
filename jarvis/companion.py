"""Local Desktop Companion Agent & server-side relay bridge for Jarvis.

Server usage (automatic inside jarvis.server):
    CompanionBridge manages pairing tokens (SHA-256 hashed at rest in JarvisStore),
    tracks the outbound WebSocket connection from the user's PC, and relays safe
    allowlisted RPC commands (open_app, open_url, media_control, system_info,
    clipboard_read, list_files, screenshot).

PC/Mac/Linux client usage:
    python -m jarvis.companion --server https://jarvis-hud.cloud.run --token <TOKEN>
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import time
from typing import Any
from urllib.parse import urlparse
import webbrowser

from starlette.websockets import WebSocket, WebSocketDisconnect

from .store import JarvisStore

_log = logging.getLogger("jarvis.companion")
_KV_TOKEN_HASH = "companion_token_hash"
_MAX_SCREENSHOT_BYTES = 4 * 1024 * 1024
_BLOCKED_DIR_NAMES = frozenset({".ssh", ".aws", ".gnupg", ".kube", ".docker", ".config"})
ALLOWED_COMPANION_ACTIONS = frozenset(
    {
        "open_app",
        "open_url",
        "media_control",
        "system_info",
        "clipboard_read",
        "list_files",
        "screenshot",
    },
)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class CompanionBridge:
    """Per-session server-side bridge to an authenticated desktop companion daemon."""

    def __init__(self, store: JarvisStore) -> None:
        self.store = store
        self._ws: WebSocket | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.info: dict[str, Any] = {}
        self.connected_at: float = 0.0

    def is_connected(self) -> bool:
        return self._ws is not None

    def has_pairing_token(self) -> bool:
        return bool(self.store.get_kv(_KV_TOKEN_HASH))

    def generate_pairing_token(self) -> str:
        raw = f"jvc_{secrets.token_urlsafe(24)}"
        self.store.set_kv(_KV_TOKEN_HASH, _hash_token(raw))
        return raw

    def revoke_pairing_token(self) -> None:
        self.store.delete_kv(_KV_TOKEN_HASH)
        ws = self._ws
        self._ws = None
        self.info = {}
        self.connected_at = 0.0
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(RuntimeError("Companion token revoked."))
        self._pending.clear()
        if ws is not None:
            with contextlib.suppress(RuntimeError):
                asyncio.create_task(ws.close(code=4001, reason="Token revoked"))

    def verify_token(self, raw_token: str) -> bool:
        stored_hash = self.store.get_kv(_KV_TOKEN_HASH) or ""
        if not stored_hash or not raw_token:
            return False
        return hmac.compare_digest(stored_hash, _hash_token(raw_token.strip()))

    def status_dict(self) -> dict[str, Any]:
        return {
            "paired": self.has_pairing_token(),
            "connected": self.is_connected(),
            "hostname": self.info.get("hostname", ""),
            "os": self.info.get("os", ""),
            "capabilities": list(self.info.get("capabilities", [])),
            "connected_seconds": int(time.time() - self.connected_at) if self.connected_at else 0,
        }

    async def handle_ws(self, websocket: WebSocket) -> None:
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close(code=1000, reason="Replaced by new companion connection")
        self._ws = websocket
        self.connected_at = time.time()
        self.info = {"capabilities": sorted(ALLOWED_COMPANION_ACTIONS)}
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                mtype = str(msg.get("type") or "")
                if mtype == "hello":
                    self.info = {
                        "hostname": str(msg.get("hostname") or "")[:80],
                        "os": str(msg.get("os") or "")[:80],
                        "capabilities": [
                            str(c) for c in (msg.get("capabilities") or []) if str(c) in ALLOWED_COMPANION_ACTIONS
                        ],
                    }
                    await websocket.send_text(json.dumps({"type": "hello_ack", "ok": True}))
                elif mtype == "ping":
                    await websocket.send_text(json.dumps({"type": "pong", "ts": time.time()}))
                elif mtype == "result":
                    req_id = str(msg.get("req_id") or "")
                    fut = self._pending.pop(req_id, None)
                    if fut and not fut.done():
                        fut.set_result(msg)
        except WebSocketDisconnect:
            pass
        finally:
            if self._ws is websocket:
                self._ws = None
                self.info = {}
                self.connected_at = 0.0
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("Desktop companion disconnected."))
            self._pending.clear()

    async def call(self, action: str, params: dict[str, Any] | None = None, *, timeout: float = 8.0) -> dict[str, Any]:
        if action not in ALLOWED_COMPANION_ACTIONS:
            raise ValueError(f"Unsupported companion action '{action}'.")
        ws = self._ws
        if ws is None:
            raise RuntimeError("No desktop companion is currently connected.")
        req_id = secrets.token_hex(8)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        try:
            await ws.send_text(
                json.dumps(
                    {
                        "type": "rpc",
                        "req_id": req_id,
                        "action": action,
                        "params": params or {},
                    },
                ),
            )
            res = await asyncio.wait_for(fut, timeout=timeout)
            if not res.get("ok"):
                raise RuntimeError(str(res.get("error") or f"Companion action '{action}' failed."))
            return dict(res.get("data") or {})
        finally:
            self._pending.pop(req_id, None)


# ---------------------------------------------------------------------------
# Client-side safe action executors (run locally on the user's PC/Mac/Linux)
# ---------------------------------------------------------------------------
def _exec_open_app(app_name: str) -> dict[str, Any]:
    from .tools import lookup_app_entry

    found = lookup_app_entry(app_name)
    if not found:
        return {"launched": False, "error": f"'{app_name}' is not in the allowlisted app launchers."}
    _, entry = found
    label = str(entry["label"])
    launched = False
    if sys.platform == "darwin" and entry.get("darwin"):
        subprocess.Popen(["open", "-a", str(entry["darwin"])])
        launched = True
    elif sys.platform.startswith("win") and entry.get("win32"):
        cmd = list(entry["win32"])
        if cmd[0].endswith(":"):
            try:
                os.startfile(cmd[0])  # type: ignore[attr-defined]
                launched = True
            except OSError:
                launched = False
        else:
            exe = shutil.which(cmd[0]) or cmd[0]
            try:
                subprocess.Popen(
                    [exe, *cmd[1:]],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                launched = True
            except OSError:
                launched = False
    elif sys.platform.startswith("linux"):
        for exe in entry.get("linux") or []:
            path = shutil.which(exe)
            if path:
                try:
                    subprocess.Popen(
                        [path],
                        start_new_session=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    launched = True
                    break
                except OSError:
                    continue
    return {"launched": launched, "app": label}


def _exec_open_url(url: str) -> dict[str, Any]:
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Only http/https URLs are allowed.")
    ok = webbrowser.open(url)
    return {"opened": bool(ok), "url": url}


def _exec_media_control(command: str) -> dict[str, Any]:
    cmd = (command or "").strip().lower()
    if cmd not in ("play_pause", "play", "pause", "next", "prev", "mute", "vol_up", "vol_down"):
        raise ValueError(f"Unsupported media command '{cmd}'.")
    if sys.platform.startswith("linux"):
        if shutil.which("playerctl"):
            mapping = {
                "play_pause": "play-pause",
                "play": "play",
                "pause": "pause",
                "next": "next",
                "prev": "previous",
            }
            if cmd in mapping:
                subprocess.run(["playerctl", mapping[cmd]], check=False, timeout=4)
                return {"ok": True, "command": cmd}
        key_map = {
            "play_pause": "XF86AudioPlay",
            "play": "XF86AudioPlay",
            "pause": "XF86AudioPause",
            "next": "XF86AudioNext",
            "prev": "XF86AudioPrev",
            "mute": "XF86AudioMute",
            "vol_up": "XF86AudioRaiseVolume",
            "vol_down": "XF86AudioLowerVolume",
        }
        if shutil.which("xdotool"):
            subprocess.run(["xdotool", "key", key_map[cmd]], check=False, timeout=4)
            return {"ok": True, "command": cmd}
    elif sys.platform == "darwin":
        scripts = {
            "mute": "set volume output muted (not (output muted of (get volume settings)))",
            "vol_up": "set volume output volume ((output volume of (get volume settings)) + 8)",
            "vol_down": "set volume output volume ((output volume of (get volume settings)) - 8)",
            "play_pause": 'tell application "Music" to playpause',
            "play": 'tell application "Music" to play',
            "pause": 'tell application "Music" to pause',
            "next": 'tell application "Music" to next track',
            "prev": 'tell application "Music" to previous track',
        }
        subprocess.run(["osascript", "-e", scripts[cmd]], check=False, timeout=4)
        return {"ok": True, "command": cmd}
    elif sys.platform.startswith("win"):
        vk_map = {
            "play_pause": "0xB3",
            "play": "0xB3",
            "pause": "0xB3",
            "next": "0xB0",
            "prev": "0xB1",
            "mute": "0xAD",
            "vol_up": "0xAF",
            "vol_down": "0xAE",
        }
        ps = f"(New-Object -ComObject WScript.Shell).SendKeys([char]{vk_map[cmd]})"
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False, timeout=5)
        return {"ok": True, "command": cmd}
    raise RuntimeError("No supported media control backend found on this OS.")


def _exec_system_info() -> dict[str, Any]:
    from .telemetry import collect_system_telemetry

    return collect_system_telemetry()


def _exec_clipboard_read() -> dict[str, Any]:
    candidates: list[list[str]] = []
    if sys.platform == "darwin":
        candidates.append(["pbpaste"])
    elif sys.platform.startswith("win"):
        candidates.append(["powershell", "-NoProfile", "-Command", "Get-Clipboard"])
    else:
        if shutil.which("wl-paste"):
            candidates.append(["wl-paste", "--no-newline"])
        if shutil.which("xclip"):
            candidates.append(["xclip", "-selection", "clipboard", "-o"])
        if shutil.which("xsel"):
            candidates.append(["xsel", "--clipboard", "--output"])
    for cmd in candidates:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=4, check=False)
        if res.returncode == 0:
            return {"text": res.stdout[:4000]}
    raise RuntimeError("No clipboard utility found (wl-paste, xclip, pbpaste, or PowerShell).")


def _exec_list_files(subdir: str = "") -> dict[str, Any]:
    home = Path.home().resolve()
    rel = (subdir or "").strip().lstrip("/\\")
    target = (home / rel).resolve()
    if target != home and home not in target.parents:
        raise ValueError("Path escapes user home directory.")
    if any(part in _BLOCKED_DIR_NAMES for part in target.parts):
        raise ValueError("Access to sensitive configuration directory is blocked.")
    if not target.is_dir():
        raise ValueError("Directory not found.")
    entries = []
    for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:60]:
        if entry.name in _BLOCKED_DIR_NAMES:
            continue
        entries.append({"name": entry.name, "is_dir": entry.is_dir()})
    return {"path": str(target), "entries": entries}


def _exec_screenshot() -> dict[str, Any]:
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        out_path = Path(tf.name)
    try:
        ok = False
        if sys.platform == "darwin" and shutil.which("screencapture"):
            ok = subprocess.run(["screencapture", "-x", str(out_path)], timeout=8, check=False).returncode == 0
        elif sys.platform.startswith("linux"):
            for cmd in (
                ["grim", str(out_path)],
                ["scrot", str(out_path)],
                ["import", "-window", "root", str(out_path)],
            ):
                if shutil.which(cmd[0]):
                    ok = subprocess.run(cmd, timeout=8, check=False).returncode == 0
                    if ok:
                        break
        elif sys.platform.startswith("win"):
            ps_path = str(out_path).replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
                "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
                "$g=[System.Drawing.Graphics]::FromImage($bmp);"
                "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
                f"$bmp.Save('{ps_path}',[System.Drawing.Imaging.ImageFormat]::Png)"
            )
            ok = subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=10, check=False).returncode == 0
        if not ok or not out_path.is_file():
            raise RuntimeError("Screenshot tool unavailable on this OS.")
        raw = out_path.read_bytes()
        if len(raw) > _MAX_SCREENSHOT_BYTES:
            raise RuntimeError("Screenshot exceeded 4 MB size limit.")
        return {"mime_type": "image/png", "data_b64": base64.b64encode(raw).decode("ascii"), "size": len(raw)}
    finally:
        out_path.unlink(missing_ok=True)


def execute_companion_action(action: str, params: dict[str, Any]) -> dict[str, Any]:
    if action == "open_app":
        return _exec_open_app(str(params.get("app_name") or ""))
    if action == "open_url":
        return _exec_open_url(str(params.get("url") or ""))
    if action == "media_control":
        return _exec_media_control(str(params.get("command") or ""))
    if action == "system_info":
        return _exec_system_info()
    if action == "clipboard_read":
        return _exec_clipboard_read()
    if action == "list_files":
        return _exec_list_files(str(params.get("subdir") or ""))
    if action == "screenshot":
        return _exec_screenshot()
    raise ValueError(f"Unsupported companion action '{action}'.")


async def run_companion_client(server_url: str, token: str) -> None:
    """Connect outbound to Jarvis server /ws/companion with auto-reconnect."""
    from urllib.parse import quote
    import websockets

    parsed = urlparse(server_url.strip().rstrip("/"))
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Server URL must be an http:// or https:// URL.")
    scheme = "wss" if parsed.scheme.lower() == "https" else "ws"
    ws_url = f"{scheme}://{parsed.netloc}/ws/companion?token={quote(token.strip(), safe='')}"
    delay = 2.0

    while True:
        try:
            async with websockets.connect(ws_url, ping_interval=25, ping_timeout=15) as ws:
                delay = 2.0
                await ws.send(
                    json.dumps(
                        {
                            "type": "hello",
                            "hostname": platform.node(),
                            "os": f"{platform.system()} {platform.release()}",
                            "capabilities": sorted(ALLOWED_COMPANION_ACTIONS),
                        },
                    ),
                )
                print(f"[Jarvis Companion] Connected to {parsed.netloc} as {platform.node()}")
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("type") != "rpc":
                        continue
                    req_id = str(msg.get("req_id") or "")
                    action = str(msg.get("action") or "")
                    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                    try:
                        data = await asyncio.to_thread(execute_companion_action, action, params)
                        await ws.send(json.dumps({"type": "result", "req_id": req_id, "ok": True, "data": data}))
                    except Exception as exc:
                        await ws.send(json.dumps({"type": "result", "req_id": req_id, "ok": False, "error": str(exc)}))
        except Exception as exc:
            print(f"[Jarvis Companion] Disconnected ({exc}); retrying in {delay:.0f}s...")
            await asyncio.sleep(delay)
            delay = min(30.0, delay * 1.8)


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis Local Desktop Companion Agent")
    parser.add_argument("--server", required=True, help="Jarvis HUD URL, e.g. https://jarvis-hud.cloud.run")
    parser.add_argument("--token", default=os.getenv("JARVIS_COMPANION_TOKEN", ""), help="Pairing token from HUD Settings")
    args = parser.parse_args()
    if not args.token.strip():
        raise SystemExit("Error: pass --token or set JARVIS_COMPANION_TOKEN.")
    asyncio.run(run_companion_client(args.server, args.token))


if __name__ == "__main__":
    main()
