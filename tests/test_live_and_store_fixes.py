"""Regression tests for store atomic music writes and live_voice frame/status guards."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.live_voice import _bridge_live_session
from jarvis.store import JarvisStore


def test_save_music_track_does_not_orphan_db_row_or_old_ext(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = JarvisStore(tmp_path / "data")

    # 1. Disk replace failure must raise and leave DB empty (no orphan record).
    def _boom_replace(_src: Any, _dst: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _boom_replace)
    with pytest.raises(OSError, match="disk full"):
        store.save_music_track(
            {"id": "trk-fail", "title": "Fail", "ext": "mp3", "model": "lyria-4"},
            b"ID3bytes",
        )
    assert store.get_music_track_record("trk-fail") is None
    assert list(store.music_dir.glob("trk-fail*")) == []

    # 2. Replacing same track ID with a new format removes the stale old-format file.
    monkeypatch.undo()
    store.save_music_track(
        {"id": "trk-swap", "title": "Swap", "ext": "mp3", "model": "lyria-4"},
        b"ID3old",
    )
    assert (store.music_dir / "trk-swap.mp3").is_file()
    store.save_music_track(
        {"id": "trk-swap", "title": "Swap WAV", "ext": "wav", "model": "lyria-4"},
        b"RIFFnew",
    )
    assert not (store.music_dir / "trk-swap.mp3").exists()
    assert (store.music_dir / "trk-swap.wav").read_bytes() == b"RIFFnew"


def test_bridge_live_session_guards_frames_and_forwards_interaction_status() -> None:
    client_msgs = iter([
        json.dumps({"type": "audio", "data": "A" * 400_000, "sample_rate": 16000}),  # oversized, ignored
        json.dumps({"type": "audio", "data": "AAAA", "sample_rate": "bad-rate"}),   # falls back to 16000
        json.dumps(["not-a-dict"]),                                                  # ignored
        json.dumps({"type": "stop"}),
    ])
    sent_to_client: list[dict[str, Any]] = []
    sent_to_gemini: list[dict[str, Any]] = []

    class _FakeWS:
        async def receive_text(self) -> str:
            try:
                return next(client_msgs)
            except StopIteration:
                await asyncio.sleep(0.05)
                return json.dumps({"type": "stop"})

        async def send_text(self, txt: str) -> None:
            sent_to_client.append(json.loads(txt))

    class _FakeLiveSess:
        async def send_realtime_input(self, **kwargs: Any) -> None:
            sent_to_gemini.append(kwargs)

        async def receive(self) -> Any:
            yield SimpleNamespace(
                go_away=None,
                server_content=SimpleNamespace(
                    interrupted=False,
                    input_transcription=None,
                    output_transcription=None,
                    model_turn=None,
                    interaction_status="IN_PROGRESS",
                    turn_complete=False,
                ),
            )
            await asyncio.sleep(0.1)

    class _FakeTypes:
        @staticmethod
        def Blob(data: bytes, mime_type: str) -> dict[str, Any]:
            return {"data": data, "mime_type": mime_type}

    asyncio.run(
        _bridge_live_session(
            _FakeWS(),  # type: ignore[arg-type]
            _FakeLiveSess(),
            _FakeTypes,
            "gemini-live-1",
            "Charon",
            "jarvis",
        ),
    )

    assert len(sent_to_gemini) == 1
    assert sent_to_gemini[0]["audio"]["mime_type"] == "audio/pcm;rate=16000"
    assert any(
        m.get("type") == "interaction_status" and m.get("interaction_status") == "IN_PROGRESS"
        for m in sent_to_client
    )
