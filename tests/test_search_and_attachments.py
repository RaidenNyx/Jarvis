"""Tests for upgraded web search, file/image attachments, and Japanese search triggers."""

from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from jarvis.attachments import (
    MAX_FILE_BYTES,
    build_user_content_blocks,
    parse_uploaded_attachment,
)
from jarvis.config import JarvisConfig
from jarvis.local_fallback import handle_local_command
from jarvis.server import create_app
from jarvis.store import JarvisStore
from jarvis.tools import AssistantServices, TimerManager


def _make_tiny_png() -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
        b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def _make_tiny_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def _make_tiny_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    comp = zlib.compress(stream)
    return (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
        b"2 0 obj << /Type /Page >> endobj\n"
        b"3 0 obj << /Filter /FlateDecode /Length "
        + str(len(comp)).encode()
        + b" >> stream\n"
        + comp
        + b"\nendstream endobj\n%%EOF\n"
    )


def test_attachment_parsing_and_multimodal_blocks() -> None:
    # PNG image -> DataBlock for vision providers, text notice for text-only providers
    img = parse_uploaded_attachment(filename="shot.png", content_type="image/png", data=_make_tiny_png())
    assert img.kind == "image" and img.media_type == "image/png"
    gem_blocks = build_user_content_blocks("What is this?", [img], provider="gemini")
    assert len(gem_blocks) == 2 and gem_blocks[1].type == "data"
    ds_blocks = build_user_content_blocks("What is this?", [img], provider="deepseek")
    assert len(ds_blocks) == 1 and "does not support inline image input" in ds_blocks[0].text

    # Code/text file
    py_att = parse_uploaded_attachment(filename="app.py", content_type="text/plain", data=b"print('hi')\n")
    assert py_att.kind == "text" and "print('hi')" in py_att.extracted_text

    # DOCX extraction
    docx_att = parse_uploaded_attachment(
        filename="notes.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        data=_make_tiny_docx("Hello from DOCX"),
    )
    assert docx_att.kind == "document" and "Hello from DOCX" in docx_att.extracted_text

    # PDF FlateDecode extraction
    pdf_att = parse_uploaded_attachment(
        filename="report.pdf",
        content_type="application/pdf",
        data=_make_tiny_pdf("Quarterly Revenue 2026"),
    )
    assert pdf_att.kind == "document" and "Quarterly Revenue 2026" in pdf_att.extracted_text

    # Reject dangerous executable, empty file, and oversize file
    with pytest.raises(ValueError, match="not allowed"):
        parse_uploaded_attachment(filename="run.exe", content_type="application/octet-stream", data=b"MZ")
    with pytest.raises(ValueError, match="empty"):
        parse_uploaded_attachment(filename="empty.txt", content_type="text/plain", data=b"")
    with pytest.raises(ValueError, match="8 MB"):
        parse_uploaded_attachment(filename="huge.txt", content_type="text/plain", data=b"a" * (MAX_FILE_BYTES + 1))


def test_attachment_rest_upload_delete_and_ws_turn(tmp_path: Path) -> None:
    cfg = JarvisConfig(data_dir=tmp_path, env_file_path=tmp_path / ".env", mode="local")
    with TestClient(create_app(cfg, multi_user=True)) as client:
        # Reject blocked executable
        bad = client.post("/api/attachments", files=[("files", ("bad.exe", b"MZ", "application/octet-stream"))])
        assert bad.status_code == 400

        # Upload image + text file
        up = client.post(
            "/api/attachments",
            files=[
                ("files", ("pic.png", _make_tiny_png(), "image/png")),
                ("files", ("todo.txt", b"buy milk\ncall mom\n", "text/plain")),
            ],
        )
        assert up.status_code == 200
        atts = up.json()["attachments"]
        assert len(atts) == 2
        assert {a["name"] for a in atts} == {"pic.png", "todo.txt"}

        # Delete first, send second via WS with empty prompt
        del_res = client.delete(f"/api/attachments/{atts[0]['id']}")
        assert del_res.status_code == 200 and del_res.json()["ok"] is True

        with client.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "state_snapshot"
            ws.send_json({"type": "message", "text": "", "source": "text", "attachment_ids": [atts[1]["id"]]})
            seen_user = False
            seen_reply = ""
            for _ in range(15):
                pkt = ws.receive_json()
                if pkt["type"] == "user_message":
                    seen_user = True
                    assert pkt["attachments"][0]["name"] == "todo.txt"
                elif pkt["type"] == "agent_event":
                    ev = pkt["event"]
                    if ev.get("type") == "TEXT_BLOCK_DELTA":
                        seen_reply += ev.get("delta", "")
                    elif ev.get("type") == "REPLY_END":
                        break
            assert seen_user
            assert "todo.txt" in seen_reply and "buy milk" in seen_reply


def test_search_cleaning_and_intent_detection() -> None:
    assert AssistantServices._clean_search_query("Please search for latest AI news?") == "latest AI news"
    assert AssistantServices._detect_search_intent("latest Python 3.13 release 2026")["is_fresh"] is True
    assert AssistantServices._detect_search_intent("latest Python 3.13 release 2026")["is_tech"] is True
    assert AssistantServices._detect_search_intent("TypeError asyncio timeout how to fix")["is_code_q"] is True
    assert AssistantServices._detect_search_intent("東京 天気 最新")["wiki_lang"] == "ja"
    assert AssistantServices._detect_search_intent("東京 天気 最新")["is_fresh"] is True


async def test_local_fallback_jp_search_and_multi_source_format(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc = AssistantServices(JarvisStore(tmp_path), TimerManager())

    async def fake_search(q: str):
        return {
            "query": q,
            "provider": "tavily",
            "answer": "Summary answer here.",
            "results": [
                {"title": "Result A", "snippet": "First snippet", "url": "https://example.com/a", "source": "example.com"},
                {"title": "Result B", "snippet": "Second snippet", "url": "https://example.com/b", "source": "example.org"},
            ],
        }

    monkeypatch.setattr(svc, "web_search", fake_search)
    res_jp = await handle_local_command("東京を調べて", svc)
    assert res_jp is not None and res_jp.tool_name == "web_search"
    assert res_jp.tool_args["query"] == "東京"
    assert "Summary answer here." in res_jp.reply and "Result A" in res_jp.reply

    res_en = await handle_local_command("find info on Python asyncio", svc)
    assert res_en is not None and res_en.tool_name == "web_search"
    assert res_en.tool_args["query"] == "Python asyncio"
