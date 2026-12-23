"""Unit tests for SQLite persistence in JarvisStore."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarvis.store import JarvisStore


def test_memory_crud(tmp_path: Path) -> None:
    store = JarvisStore(tmp_path)
    created = store.add_memory("Prefers concise answers", category="preference")
    assert created["fact"] == "Prefers concise answers"
    assert store.list_memories(query="concise")[0]["id"] == created["id"]
    assert store.delete_memory(created["id"]) is True
    assert store.list_memories() == []


def test_notes_crud(tmp_path: Path) -> None:
    store = JarvisStore(tmp_path)
    note = store.add_note("Ideas", "Build voice HUD orb")
    assert store.list_notes(query="orb")[0]["id"] == note["id"]
    assert store.delete_note(note["id"]) is True
    assert store.list_notes() == []


def test_reminders_and_due_pop(tmp_path: Path) -> None:
    store = JarvisStore(tmp_path)
    past = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()

    r_due = store.add_reminder("Stand up and stretch", due_at=past)
    r_later = store.add_reminder("Review PRs", due_at=future)

    popped = store.pop_due_reminders()
    assert [r["id"] for r in popped] == [r_due["id"]]
    # Second pop does not repeat already notified reminders
    assert store.pop_due_reminders() == []

    assert store.complete_reminder(r_later["id"]) is True
    assert store.list_reminders(include_completed=False) == [r_due | {"notified": True}]
    assert store.counts()["reminders"] == 1


def test_session_round_trip(tmp_path: Path) -> None:
    store = JarvisStore(tmp_path)
    store.save_session("sess-1", {"session_id": "sess-1", "state": {"context": [1, 2]}})
    loaded = store.load_session("sess-1")
    assert loaded is not None
    assert loaded["session_id"] == "sess-1"
    sessions = store.list_sessions()
    assert sessions[0]["session_id"] == "sess-1"
    assert sessions[0]["message_count"] == 2
