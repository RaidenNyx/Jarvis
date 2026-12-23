"""Live system telemetry via psutil and countdown timer manager for the Jarvis HUD."""

from __future__ import annotations

import os
import platform
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import psutil


def collect_system_telemetry() -> dict[str, Any]:
    """Gather lightweight real-time host telemetry metrics."""
    cpu_percent = psutil.cpu_percent(interval=None)
    cpu_count = psutil.cpu_count(logical=True) or 1
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(os.path.abspath(os.sep))
    boot_ts = psutil.boot_time()
    uptime_s = max(0, int(time.time() - boot_ts))

    battery_info: dict[str, Any] | None = None
    try:
        batt = psutil.sensors_battery()
        if batt is not None:
            battery_info = {
                "percent": round(batt.percent, 1),
                "plugged": bool(batt.power_plugged),
            }
    except (AttributeError, NotImplementedError, OSError):
        battery_info = None

    try:
        load_avg = [round(x, 2) for x in os.getloadavg()]
    except (AttributeError, OSError):
        load_avg = []

    return {
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "cpu_percent": round(cpu_percent, 1),
        "cpu_cores": cpu_count,
        "load_avg": load_avg,
        "memory_percent": round(mem.percent, 1),
        "memory_used_gb": round(mem.used / (1024**3), 2),
        "memory_total_gb": round(mem.total / (1024**3), 2),
        "disk_percent": round(disk.percent, 1),
        "disk_used_gb": round(disk.used / (1024**3), 1),
        "disk_total_gb": round(disk.total / (1024**3), 1),
        "uptime_seconds": uptime_s,
        "process_count": len(psutil.pids()),
        "battery": battery_info,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def format_uptime(seconds: int) -> str:
    """Format seconds into a compact human-readable uptime string."""
    days, rem = divmod(max(0, seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {minutes}m"
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class TimerManager:
    """Thread-safe in-memory countdown timer registry synced to the HUD."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._timers: dict[str, dict[str, Any]] = {}

    def start(self, duration_seconds: int, label: str = "Timer") -> dict[str, Any]:
        if duration_seconds <= 0:
            raise ValueError("Timer duration must be greater than zero seconds.")
        if duration_seconds > 86400 * 7:
            raise ValueError("Timer duration cannot exceed 7 days.")
        now = time.time()
        timer_id = uuid.uuid4().hex[:8]
        entry = {
            "id": timer_id,
            "label": (label or "Timer").strip()[:80],
            "duration_seconds": int(duration_seconds),
            "started_at": now,
            "ends_at": now + int(duration_seconds),
        }
        with self._lock:
            self._timers[timer_id] = entry
        return self._serialize(entry, now)

    def cancel(self, timer_id: str) -> bool:
        with self._lock:
            return self._timers.pop(timer_id, None) is not None

    def list_active(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            return sorted(
                (self._serialize(entry, now) for entry in self._timers.values()),
                key=lambda item: item["remaining_seconds"],
            )

    def pop_completed(self) -> list[dict[str, Any]]:
        now = time.time()
        done: list[dict[str, Any]] = []
        with self._lock:
            expired_ids = [
                tid for tid, entry in self._timers.items() if entry["ends_at"] <= now
            ]
            for tid in expired_ids:
                entry = self._timers.pop(tid)
                done.append(self._serialize(entry, now))
        return done

    @staticmethod
    def _serialize(entry: dict[str, Any], now: float) -> dict[str, Any]:
        remaining = max(0.0, entry["ends_at"] - now)
        return {
            "id": entry["id"],
            "label": entry["label"],
            "duration_seconds": entry["duration_seconds"],
            "remaining_seconds": round(remaining, 1),
            "ends_at_ms": int(entry["ends_at"] * 1000),
            "started_at_ms": int(entry["started_at"] * 1000),
        }
