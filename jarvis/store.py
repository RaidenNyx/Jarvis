"""Persistent storage for Jarvis memories, notes, reminders, and AgentState sessions.

Uses SQLite locally when `sqlite3` / `libsqlite3` is available, and falls back
gracefully to a thread-safe JSON store in minimal container runtimes (such as
Cloud Run's `python313` base image, where durable user data lives in Firestore).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_log = logging.getLogger("jarvis.store")

try:
    import sqlite3
except ImportError:
    sqlite3 = None  # type: ignore[assignment]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _escape_like(text: str) -> str:
    """Escape SQLite LIKE wildcards so searches match literally like JSON fallback."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class JarvisStore:
    """Thread-safe local store backed by SQLite (or JSON fallback without libsqlite3)."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir = self.data_dir / "sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.music_dir = self.data_dir / "music_library"
        self.music_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "jarvis.db"
        self.json_path = self.data_dir / "jarvis_store.json"
        self._lock = threading.RLock()
        self._use_sqlite = sqlite3 is not None
        if self._use_sqlite:
            self._init_schema()
        else:
            self._mem: dict[str, Any] = self._load_json()

    def _load_json(self) -> dict[str, Any]:
        if self.json_path.is_file():
            try:
                raw = json.loads(self.json_path.read_text(encoding="utf-8"))
                kv_raw = raw.get("kv", {})
                return {
                    "memories": list(raw.get("memories", [])),
                    "notes": list(raw.get("notes", [])),
                    "reminders": list(raw.get("reminders", [])),
                    "music_tracks": list(raw.get("music_tracks", [])),
                    "push_subscriptions": list(raw.get("push_subscriptions", [])),
                    "kv": dict(kv_raw) if isinstance(kv_raw, dict) else {},
                }
            except (OSError, json.JSONDecodeError) as exc:
                _log.warning("Failed to load JSON store %s: %s", self.json_path, exc)
        return {
            "memories": [],
            "notes": [],
            "reminders": [],
            "music_tracks": [],
            "push_subscriptions": [],
            "kv": {},
        }

    def _save_json(self) -> None:
        try:
            tmp = self.json_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._mem, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.json_path)
        except OSError as exc:
            _log.warning("Failed to persist JSON store %s: %s", self.json_path, exc)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[Any]:
        assert sqlite3 is not None
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    fact TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'general',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notes (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reminders (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    due_at TEXT,
                    completed INTEGER NOT NULL DEFAULT 0,
                    notified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS music_tracks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    model TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    size INTEGER NOT NULL DEFAULT 0,
                    lyrics TEXT NOT NULL DEFAULT '',
                    interaction_id TEXT NOT NULL DEFAULT '',
                    parent_track_id TEXT NOT NULL DEFAULT '',
                    gcs_object TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS push_subscriptions (
                    endpoint TEXT PRIMARY KEY,
                    p256dh TEXT NOT NULL,
                    auth TEXT NOT NULL,
                    user_agent TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kv_store (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """,
            )

    # ------------------------------------------------------------------
    # Memories
    # ------------------------------------------------------------------
    def add_memory(self, fact: str, category: str = "general") -> dict[str, Any]:
        item = {
            "id": uuid.uuid4().hex[:10],
            "fact": fact.strip(),
            "category": (category or "general").strip().lower(),
            "created_at": _utc_now_iso(),
        }
        if not item["fact"]:
            raise ValueError("Memory fact cannot be empty.")
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO memories (id, fact, category, created_at) VALUES (?, ?, ?, ?)",
                        (item["id"], item["fact"], item["category"], item["created_at"]),
                    )
            else:
                self._mem["memories"].insert(0, item)
                self._save_json()
        return item

    def list_memories(self, query: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    if query and query.strip():
                        like = f"%{_escape_like(query.strip())}%"
                        rows = conn.execute(
                            "SELECT * FROM memories WHERE fact LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\' "
                            "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                            (like, like, limit),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT * FROM memories ORDER BY created_at DESC, rowid DESC LIMIT ?",
                            (limit,),
                        ).fetchall()
                return [dict(r) for r in rows]

            items = self._mem["memories"]
            if query and query.strip():
                q = query.strip().lower()
                items = [
                    m for m in items
                    if q in m["fact"].lower() or q in m["category"].lower()
                ]
            return [dict(m) for m in items[:limit]]

    def delete_memory(self, memory_id: str) -> bool:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
                    return cur.rowcount > 0
            before = len(self._mem["memories"])
            self._mem["memories"] = [m for m in self._mem["memories"] if m["id"] != memory_id]
            changed = len(self._mem["memories"]) < before
            if changed:
                self._save_json()
            return changed

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------
    def add_note(self, title: str, content: str) -> dict[str, Any]:
        now = _utc_now_iso()
        clean_title = (title or "Quick Note").strip()
        clean_content = (content or "").strip()
        if not clean_content:
            raise ValueError("Note content cannot be empty.")
        item = {
            "id": uuid.uuid4().hex[:10],
            "title": clean_title,
            "content": clean_content,
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO notes (id, title, content, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (item["id"], item["title"], item["content"], item["created_at"], item["updated_at"]),
                    )
            else:
                self._mem["notes"].insert(0, item)
                self._save_json()
        return item

    def list_notes(self, query: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    if query and query.strip():
                        like = f"%{_escape_like(query.strip())}%"
                        rows = conn.execute(
                            "SELECT * FROM notes WHERE title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\' "
                            "ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                            (like, like, limit),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT * FROM notes ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                            (limit,),
                        ).fetchall()
                return [dict(r) for r in rows]

            items = self._mem["notes"]
            if query and query.strip():
                q = query.strip().lower()
                items = [
                    n for n in items
                    if q in n["title"].lower() or q in n["content"].lower()
                ]
            return [dict(n) for n in items[:limit]]

    def delete_note(self, note_id: str) -> bool:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
                    return cur.rowcount > 0
            before = len(self._mem["notes"])
            self._mem["notes"] = [n for n in self._mem["notes"] if n["id"] != note_id]
            changed = len(self._mem["notes"]) < before
            if changed:
                self._save_json()
            return changed

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------
    def add_reminder(self, text: str, due_at: str | None = None) -> dict[str, Any]:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Reminder text cannot be empty.")
        clean_due = due_at.strip() if isinstance(due_at, str) and due_at.strip() else None
        item = {
            "id": uuid.uuid4().hex[:10],
            "text": clean_text,
            "due_at": clean_due,
            "completed": 0,
            "notified": 0,
            "created_at": _utc_now_iso(),
        }
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO reminders (id, text, due_at, completed, notified, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            item["id"],
                            item["text"],
                            item["due_at"],
                            item["completed"],
                            item["notified"],
                            item["created_at"],
                        ),
                    )
            else:
                self._mem["reminders"].insert(0, item)
                self._save_json()
        return self._format_reminder(item)

    @staticmethod
    def _format_reminder(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "text": row["text"],
            "due_at": row["due_at"],
            "completed": bool(row["completed"]),
            "notified": bool(row["notified"]),
            "created_at": row["created_at"],
        }

    def list_reminders(self, include_completed: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    if include_completed:
                        rows = conn.execute(
                            "SELECT * FROM reminders ORDER BY completed ASC, "
                            "CASE WHEN due_at IS NULL THEN 1 ELSE 0 END, due_at ASC, created_at DESC, rowid DESC",
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT * FROM reminders WHERE completed = 0 ORDER BY "
                            "CASE WHEN due_at IS NULL THEN 1 ELSE 0 END, due_at ASC, created_at DESC, rowid DESC",
                        ).fetchall()
                return [self._format_reminder(dict(r)) for r in rows]

            items = [
                r for r in self._mem["reminders"]
                if include_completed or not bool(r["completed"])
            ]
            items.sort(
                key=lambda r: (
                    bool(r["completed"]),
                    1 if r["due_at"] is None else 0,
                    r["due_at"] or "",
                ),
            )
            return [self._format_reminder(r) for r in items]

    def complete_reminder(self, reminder_id: str) -> bool:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute(
                        "UPDATE reminders SET completed = 1, notified = 1 WHERE id = ?",
                        (reminder_id,),
                    )
                    return cur.rowcount > 0
            for r in self._mem["reminders"]:
                if r["id"] == reminder_id:
                    r["completed"] = 1
                    r["notified"] = 1
                    self._save_json()
                    return True
            return False

    def delete_reminder(self, reminder_id: str) -> bool:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
                    return cur.rowcount > 0
            before = len(self._mem["reminders"])
            self._mem["reminders"] = [r for r in self._mem["reminders"] if r["id"] != reminder_id]
            changed = len(self._mem["reminders"]) < before
            if changed:
                self._save_json()
            return changed

    def pop_due_reminders(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Mark and return pending reminders whose `due_at` timestamp has passed."""
        current = now or datetime.now(timezone.utc)
        due_items: list[dict[str, Any]] = []
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    rows = conn.execute(
                        "SELECT * FROM reminders WHERE completed = 0 AND notified = 0 AND due_at IS NOT NULL",
                    ).fetchall()
                    for r in rows:
                        due_raw = r["due_at"]
                        try:
                            parsed = datetime.fromisoformat(due_raw.replace("Z", "+00:00"))
                            if parsed.tzinfo is None:
                                parsed = parsed.replace(tzinfo=current.tzinfo or timezone.utc)
                        except ValueError:
                            continue
                        if parsed <= current:
                            conn.execute(
                                "UPDATE reminders SET notified = 1 WHERE id = ?",
                                (r["id"],),
                            )
                            due_dict = dict(r)
                            due_dict["notified"] = 1
                            due_items.append(self._format_reminder(due_dict))
                return due_items

            changed = False
            for r in self._mem["reminders"]:
                if r["completed"] or r["notified"] or not r["due_at"]:
                    continue
                try:
                    parsed = datetime.fromisoformat(str(r["due_at"]).replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=current.tzinfo or timezone.utc)
                except ValueError:
                    continue
                if parsed <= current:
                    r["notified"] = 1
                    changed = True
                    due_items.append(self._format_reminder(r))
            if changed:
                self._save_json()
            return due_items

    def counts(self) -> dict[str, int]:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    mem_c = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
                    note_c = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
                    rem_c = conn.execute(
                        "SELECT COUNT(*) FROM reminders WHERE completed = 0",
                    ).fetchone()[0]
                return {"memories": mem_c, "notes": note_c, "reminders": rem_c}
            return {
                "memories": len(self._mem["memories"]),
                "notes": len(self._mem["notes"]),
                "reminders": sum(1 for r in self._mem["reminders"] if not bool(r["completed"])),
            }

    # ------------------------------------------------------------------
    # Session persistence (AgentScope AgentState JSON snapshots)
    # ------------------------------------------------------------------
    def _safe_session_path(self, session_id: str) -> Path:
        safe = "".join(ch for ch in session_id if ch.isalnum() or ch in ("-", "_"))
        if not safe:
            raise ValueError("Invalid session_id.")
        return self.sessions_dir / f"{safe}.json"

    def _collect_session_files(self) -> list[tuple[int, Path]]:
        entries: list[tuple[int, Path]] = []
        for p in self.sessions_dir.glob("*.json"):
            try:
                entries.append((p.stat().st_mtime_ns, p))
            except OSError:
                continue
        entries.sort(key=lambda item: item[0], reverse=True)
        return entries

    def save_session(self, session_id: str, payload: dict[str, Any], *, max_sessions: int = 20) -> None:
        path = self._safe_session_path(session_id)
        data = json.dumps(payload, indent=2, ensure_ascii=False)
        with self._lock:
            tmp_path: str | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self.sessions_dir,
                    prefix=f".{path.stem}.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_path = tmp_file.name
                    tmp_file.write(data)
                os.replace(tmp_path, path)
                tmp_path = None
                self._prune_sessions(max_sessions=max_sessions)
            except OSError as exc:
                _log.warning("Failed to save session %s: %s", session_id, exc)
            finally:
                if tmp_path is not None:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    def _prune_sessions(self, *, max_sessions: int = 20) -> None:
        try:
            files = self._collect_session_files()
            for _, stale in files[max(1, max_sessions):]:
                stale.unlink(missing_ok=True)
        except OSError as exc:
            _log.warning("Failed to prune stale sessions: %s", exc)

    def load_session(self, session_id: str) -> dict[str, Any] | None:
        path = self._safe_session_path(session_id)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        results = []
        for mtime_ns, f in self._collect_session_files()[:limit]:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                results.append(
                    {
                        "session_id": f.stem,
                        "updated_at": datetime.fromtimestamp(
                            mtime_ns / 1_000_000_000,
                            tz=timezone.utc,
                        ).isoformat(),
                        "message_count": len(data.get("state", {}).get("context", [])),
                    },
                )
            except (OSError, json.JSONDecodeError):
                continue
        return results

    # ------------------------------------------------------------------
    # Key-value settings (VAPID keys, hashed companion token, etc.)
    # ------------------------------------------------------------------
    def get_kv(self, key: str) -> str | None:
        clean_key = (key or "").strip()
        if not clean_key:
            return None
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    row = conn.execute("SELECT value FROM kv_store WHERE key = ?", (clean_key,)).fetchone()
                return str(row["value"]) if row else None
            val = self._mem.setdefault("kv", {}).get(clean_key)
            return str(val) if val is not None else None

    def set_kv(self, key: str, value: str) -> None:
        clean_key = (key or "").strip()
        if not clean_key:
            raise ValueError("KV key cannot be empty.")
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO kv_store (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (clean_key, str(value)),
                    )
                return
            self._mem.setdefault("kv", {})[clean_key] = str(value)
            self._save_json()

    def delete_kv(self, key: str) -> bool:
        clean_key = (key or "").strip()
        if not clean_key:
            return False
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute("DELETE FROM kv_store WHERE key = ?", (clean_key,))
                    return cur.rowcount > 0
            existed = clean_key in self._mem.setdefault("kv", {})
            if existed:
                self._mem["kv"].pop(clean_key, None)
                self._save_json()
            return existed

    # ------------------------------------------------------------------
    # Web Push subscriptions
    # ------------------------------------------------------------------
    def add_push_subscription(
        self,
        endpoint: str,
        p256dh: str,
        auth: str,
        user_agent: str = "",
        *,
        max_subs: int = 25,
    ) -> dict[str, Any]:
        item = {
            "endpoint": endpoint.strip(),
            "p256dh": p256dh.strip(),
            "auth": auth.strip(),
            "user_agent": (user_agent or "").strip()[:240],
            "created_at": _utc_now_iso(),
        }
        if not item["endpoint"] or not item["p256dh"] or not item["auth"]:
            raise ValueError("Push subscription requires endpoint, p256dh, and auth.")
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO push_subscriptions (endpoint, p256dh, auth, user_agent, created_at) "
                        "VALUES (?, ?, ?, ?, ?) "
                        "ON CONFLICT(endpoint) DO UPDATE SET "
                        "p256dh = excluded.p256dh, auth = excluded.auth, "
                        "user_agent = excluded.user_agent, created_at = excluded.created_at",
                        (item["endpoint"], item["p256dh"], item["auth"], item["user_agent"], item["created_at"]),
                    )
                    rows = conn.execute(
                        "SELECT endpoint FROM push_subscriptions ORDER BY created_at DESC, rowid DESC",
                    ).fetchall()
                    for stale in rows[max_subs:]:
                        conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (stale["endpoint"],))
                return item
            subs = [s for s in self._mem.setdefault("push_subscriptions", []) if s.get("endpoint") != item["endpoint"]]
            subs.insert(0, item)
            self._mem["push_subscriptions"] = subs[:max_subs]
            self._save_json()
            return item

    def list_push_subscriptions(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    rows = conn.execute(
                        "SELECT * FROM push_subscriptions ORDER BY created_at DESC, rowid DESC",
                    ).fetchall()
                return [dict(r) for r in rows]
            return list(self._mem.setdefault("push_subscriptions", []))

    def delete_push_subscription(self, endpoint: str) -> bool:
        clean = (endpoint or "").strip()
        if not clean:
            return False
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (clean,))
                    return cur.rowcount > 0
            subs = self._mem.setdefault("push_subscriptions", [])
            before = len(subs)
            self._mem["push_subscriptions"] = [s for s in subs if s.get("endpoint") != clean]
            changed = len(self._mem["push_subscriptions"]) < before
            if changed:
                self._save_json()
            return changed

    # ------------------------------------------------------------------
    # Persistent generated music library (disk + optional GCS object ref)
    # ------------------------------------------------------------------
    def _safe_music_path(self, track_id: str, ext: str) -> Path:
        safe_id = "".join(ch for ch in str(track_id) if ch.isalnum() or ch in ("-", "_"))
        if not safe_id or safe_id != str(track_id):
            raise ValueError("Invalid track id.")
        safe_ext = "wav" if str(ext).lower() == "wav" else "mp3"
        target = (self.music_dir / f"{safe_id}.{safe_ext}").resolve()
        if target.parent != self.music_dir.resolve():
            raise ValueError("Invalid track path.")
        return target

    def save_music_track(
        self,
        meta: dict[str, Any],
        audio_bytes: bytes | None = None,
        *,
        max_tracks: int = 40,
        max_total_bytes: int = 200 * 1024 * 1024,
    ) -> dict[str, Any]:
        import time as _time

        track_id = str(meta.get("id") or "").strip()
        ext = "wav" if str(meta.get("ext") or "mp3").lower() == "wav" else "mp3"
        path = self._safe_music_path(track_id, ext)
        size = int(meta.get("size") or (len(audio_bytes) if audio_bytes is not None else 0))
        record = {
            "id": track_id,
            "title": str(meta.get("title") or "Untitled Lyria Track")[:120],
            "prompt": str(meta.get("prompt") or "")[:1200],
            "model": str(meta.get("model") or "lyria-4")[:60],
            "mime_type": str(meta.get("mime_type") or ("audio/wav" if ext == "wav" else "audio/mpeg"))[:60],
            "ext": ext,
            "size": size,
            "lyrics": str(meta.get("lyrics") or "")[:8000],
            "interaction_id": str(meta.get("interaction_id") or "")[:160],
            "parent_track_id": str(meta.get("parent_track_id") or "")[:64],
            "gcs_object": str(meta.get("gcs_object") or "")[:240],
            "created_at": float(meta.get("created_at") or _time.time()),
        }
        with self._lock:
            if audio_bytes is not None:
                tmp_path: str | None = None
                try:
                    with tempfile.NamedTemporaryFile(dir=self.music_dir, prefix=f".{track_id}.", suffix=".tmp", delete=False) as tf:
                        tmp_path = tf.name
                        tf.write(audio_bytes)
                    os.replace(tmp_path, path)
                    tmp_path = None
                except OSError as exc:
                    _log.warning("Failed to write music track %s: %s", track_id, exc)
                    raise
                finally:
                    if tmp_path is not None:
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass
                # Clean up stale alternate-format file if this track ID switched mp3 <-> wav.
                alt_ext = "mp3" if ext == "wav" else "wav"
                try:
                    self._safe_music_path(track_id, alt_ext).unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass
            if self._use_sqlite:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO music_tracks "
                        "(id, title, prompt, model, mime_type, ext, size, lyrics, interaction_id, parent_track_id, gcs_object, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(id) DO UPDATE SET "
                        "title=excluded.title, prompt=excluded.prompt, model=excluded.model, mime_type=excluded.mime_type, "
                        "ext=excluded.ext, size=excluded.size, lyrics=excluded.lyrics, interaction_id=excluded.interaction_id, "
                        "parent_track_id=excluded.parent_track_id, gcs_object=excluded.gcs_object, created_at=excluded.created_at",
                        (
                            record["id"],
                            record["title"],
                            record["prompt"],
                            record["model"],
                            record["mime_type"],
                            record["ext"],
                            record["size"],
                            record["lyrics"],
                            record["interaction_id"],
                            record["parent_track_id"],
                            record["gcs_object"],
                            record["created_at"],
                        ),
                    )
            else:
                tracks = [t for t in self._mem.setdefault("music_tracks", []) if t.get("id") != track_id]
                tracks.insert(0, record)
                self._mem["music_tracks"] = tracks
                self._save_json()
            self._prune_music_tracks(max_tracks=max_tracks, max_total_bytes=max_total_bytes)
        return record

    def _prune_music_tracks(self, *, max_tracks: int = 40, max_total_bytes: int = 200 * 1024 * 1024) -> None:
        items = self.list_music_tracks(limit=200)
        to_remove: list[dict[str, Any]] = []
        if len(items) > max_tracks:
            to_remove.extend(items[max_tracks:])
            items = items[:max_tracks]
        total_bytes = sum(int(i.get("size") or 0) for i in items)
        while items and total_bytes > max_total_bytes:
            oldest = items.pop()
            total_bytes -= int(oldest.get("size") or 0)
            to_remove.append(oldest)
        for stale in to_remove:
            self.delete_music_track(str(stale.get("id") or ""))

    def list_music_tracks(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    rows = conn.execute(
                        "SELECT * FROM music_tracks ORDER BY created_at DESC LIMIT ?",
                        (max(1, limit),),
                    ).fetchall()
                return [dict(r) for r in rows]
            tracks = list(self._mem.setdefault("music_tracks", []))
            tracks.sort(key=lambda t: float(t.get("created_at") or 0), reverse=True)
            return tracks[:max(1, limit)]

    def get_music_track_record(self, track_id: str) -> dict[str, Any] | None:
        with self._lock:
            if self._use_sqlite:
                with self._connect() as conn:
                    row = conn.execute("SELECT * FROM music_tracks WHERE id = ?", (track_id,)).fetchone()
                return dict(row) if row else None
            for t in self._mem.setdefault("music_tracks", []):
                if t.get("id") == track_id:
                    return dict(t)
            return None

    def read_music_audio(self, track_id: str, ext: str) -> bytes | None:
        try:
            path = self._safe_music_path(track_id, ext)
            if path.is_file():
                return path.read_bytes()
        except (OSError, ValueError) as exc:
            _log.warning("Failed to read music track %s: %s", track_id, exc)
        return None

    def delete_music_track(self, track_id: str) -> bool:
        with self._lock:
            rec = self.get_music_track_record(track_id)
            if rec:
                try:
                    self._safe_music_path(track_id, str(rec.get("ext") or "mp3")).unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass
            if self._use_sqlite:
                with self._connect() as conn:
                    cur = conn.execute("DELETE FROM music_tracks WHERE id = ?", (track_id,))
                    return cur.rowcount > 0
            tracks = self._mem.setdefault("music_tracks", [])
            before = len(tracks)
            self._mem["music_tracks"] = [t for t in tracks if t.get("id") != track_id]
            changed = len(self._mem["music_tracks"]) < before
            if changed:
                self._save_json()
            return changed
