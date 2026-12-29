"""Safe file & image attachment parsing and AgentScope multimodal block conversion."""

from __future__ import annotations

import base64
import io
import mimetypes
import re
import secrets
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agentscope.message import Base64Source, DataBlock, TextBlock

MAX_FILES_PER_MESSAGE = 5
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_BATCH_BYTES = 15 * 1024 * 1024
MAX_EXTRACTED_CHARS = 24_000
MAX_DOCX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024
MAX_PDF_STREAM_BYTES = 5 * 1024 * 1024
ATTACHMENT_TTL_SECONDS = 30 * 60
MAX_SESSION_ATTACHMENTS = 20

_BLOCKED_EXTENSIONS = {
    ".exe",
    ".dll",
    ".bat",
    ".cmd",
    ".msi",
    ".com",
    ".scr",
    ".pif",
    ".so",
    ".dylib",
    ".app",
    ".apk",
    ".deb",
    ".rpm",
}

_IMAGE_MIMES = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/gif",
}

_AUDIO_MIMES = {
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/ogg",
    "audio/webm",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/aac",
    "audio/flac",
}

_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".rst",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".xml",
    ".svg",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".log",
    ".py",
    ".pyi",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".java",
    ".kt",
    ".kts",
    ".go",
    ".rs",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cc",
    ".cs",
    ".php",
    ".rb",
    ".sh",
    ".bash",
    ".zsh",
    ".ps1",
    ".sql",
    ".r",
    ".swift",
    ".lua",
    ".dart",
    ".gradle",
    ".properties",
    ".graphql",
    ".proto",
    ".tf",
    ".env.example",
}

_TEXT_BASENAMES = {
    "makefile",
    "dockerfile",
    "readme",
    "license",
    "procfile",
    ".gitignore",
    ".gcloudignore",
    ".python-version",
}

_PROVIDER_MEDIA_SUPPORT: dict[str, set[str]] = {
    "gemini": {"image", "audio"},
    "openai": {"image", "audio"},
    "dashscope": {"image", "audio"},
    "anthropic": {"image"},
    "ollama": {"image"},
    "deepseek": set(),
}


@dataclass
class ParsedAttachment:
    """In-memory session attachment parsed for safe LLM or Local Mode consumption."""

    id: str
    name: str
    kind: str  # "image" | "audio" | "document" | "text"
    media_type: str
    size: int
    raw_b64: str = ""
    extracted_text: str = ""
    truncated: bool = False
    summary: str = ""
    created_at: float = field(default_factory=time.time)

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "media_type": self.media_type,
            "size": self.size,
            "truncated": self.truncated,
            "summary": self.summary,
        }


def sanitize_filename(name: str) -> str:
    clean = Path(str(name or "file").replace("\\", "/")).name.strip()
    clean = re.sub(r"[\x00-\x1f\x7f]+", "", clean)
    return (clean[:120] or "file")


def _sniff_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _normalize_mime(filename: str, content_type: str, data: bytes) -> str:
    sniffed = _sniff_image_mime(data)
    if sniffed:
        return sniffed
    raw_ct = (content_type or "").split(";", 1)[0].strip().lower()
    if raw_ct in ("image/jpg",):
        return "image/jpeg"
    if raw_ct in ("audio/mp3",):
        return "audio/mpeg"
    if raw_ct in ("audio/x-wav",):
        return "audio/wav"
    if raw_ct in ("audio/m4a", "audio/x-m4a"):
        return "audio/mp4"
    if raw_ct and raw_ct != "application/octet-stream":
        return raw_ct
    guessed, _ = mimetypes.guess_type(filename)
    return (guessed or "application/octet-stream").lower()


def _truncate_text(text: str, limit: int = MAX_EXTRACTED_CHARS) -> tuple[str, bool]:
    cleaned = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    if len(cleaned) > limit:
        return cleaned[:limit], True
    return cleaned, False


def _extract_docx_text(data: bytes) -> tuple[str, bool]:
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        total_uncompressed = sum(info.file_size for info in zf.infolist())
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise ValueError("DOCX file exceeds the 10 MB uncompressed safety limit.")
        try:
            with zf.open("word/document.xml", "r") as doc_fh:
                xml_bytes = doc_fh.read(MAX_DOCX_UNCOMPRESSED_BYTES + 1)
        except KeyError as exc:
            raise ValueError("Invalid DOCX file: missing word/document.xml.") from exc
        if len(xml_bytes) > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise ValueError("DOCX file exceeds the 10 MB uncompressed safety limit.")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for elem in root.iter():
        tag = elem.tag.split("}", 1)[-1]
        if tag == "p":
            parts: list[str] = []
            for sub in elem.iter():
                stag = sub.tag.split("}", 1)[-1]
                if stag == "t" and sub.text:
                    parts.append(sub.text)
                elif stag == "tab":
                    parts.append("\t")
                elif stag == "br":
                    parts.append("\n")
            line = "".join(parts).strip()
            if line:
                paragraphs.append(line)
    return _truncate_text("\n".join(paragraphs))


def _decode_pdf_literal(raw: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    escapes = {
        ord("n"): ord("\n"),
        ord("r"): ord("\r"),
        ord("t"): ord("\t"),
        ord("b"): ord("\b"),
        ord("f"): ord("\f"),
        ord("("): ord("("),
        ord(")"): ord(")"),
        ord("\\"): ord("\\"),
    }
    while i < n:
        ch = raw[i]
        if ch == ord("\\") and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if 48 <= nxt <= 55:
                oct_digits = bytes([nxt])
                j = i + 2
                while j < min(n, i + 4) and 48 <= raw[j] <= 55:
                    oct_digits += bytes([raw[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
                continue
            if nxt in (ord("\r"), ord("\n")):
                i += 2
                if nxt == ord("\r") and i < n and raw[i] == ord("\n"):
                    i += 1
                continue
        out.append(ch)
        i += 1
    if out.startswith(b"\xfe\xff"):
        return out[2:].decode("utf-16-be", errors="replace")
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return out.decode("latin-1", errors="replace")


def _extract_pdf_text(data: bytes) -> tuple[str, bool]:
    """Pure-Python bounded text extractor for standard text-based PDFs."""
    chunks: list[str] = []
    total_chars = 0
    total_inflated = 0
    stream_re = re.compile(rb"stream[ \t]*\r?\n(.*?)\r?\nendstream", re.S)
    text_tok_re = re.compile(rb"\(((?:\\.|[^\\()])*)\)\s*Tj|\[((?:.|\n)*?)\]\s*TJ", re.S)
    arr_str_re = re.compile(rb"\(((?:\\.|[^\\()])*)\)|<([0-9A-Fa-f\s]+)>")

    def _collect_from_bytes(buf: bytes) -> None:
        nonlocal total_chars
        for block_m in re.finditer(rb"BT\b(.*?)\bET", buf, re.S):
            body = block_m.group(1)
            line_parts: list[str] = []
            for tm in text_tok_re.finditer(body):
                if tm.group(1) is not None:
                    line_parts.append(_decode_pdf_literal(tm.group(1)))
                elif tm.group(2) is not None:
                    for am in arr_str_re.finditer(tm.group(2)):
                        if am.group(1) is not None:
                            line_parts.append(_decode_pdf_literal(am.group(1)))
                        elif am.group(2) is not None:
                            hex_clean = re.sub(rb"\s+", b"", am.group(2))
                            if len(hex_clean) % 2 == 1:
                                hex_clean += b"0"
                            try:
                                raw_h = bytes.fromhex(hex_clean.decode("ascii"))
                                if raw_h.startswith(b"\xfe\xff"):
                                    line_parts.append(raw_h[2:].decode("utf-16-be", errors="replace"))
                                else:
                                    line_parts.append(raw_h.decode("latin-1", errors="replace"))
                            except ValueError:
                                pass
            if line_parts:
                joined = "".join(line_parts).strip()
                if joined:
                    chunks.append(joined)
                    total_chars += len(joined) + 1
                    if total_chars >= MAX_EXTRACTED_CHARS + 500:
                        return

    for sm in stream_re.finditer(data):
        if total_chars >= MAX_EXTRACTED_CHARS + 500:
            break
        raw_stream = sm.group(1)
        if b"BT" in raw_stream and b"ET" in raw_stream:
            _collect_from_bytes(raw_stream)
            continue
        if total_inflated >= MAX_PDF_STREAM_BYTES:
            continue
        remaining = MAX_PDF_STREAM_BYTES - total_inflated
        try:
            d = zlib.decompressobj()
            inflated = d.decompress(raw_stream, max_length=remaining)
            total_inflated += len(inflated)
        except zlib.error:
            continue
        if b"BT" in inflated and b"ET" in inflated:
            _collect_from_bytes(inflated)

    text = "\n".join(chunks)
    # Strip excessive non-printable noise from binary-encoded font streams
    text = re.sub(r"[^\x09\x0a\x20-\x7e\u00a0-\uffff]", "", text).strip()
    return _truncate_text(text)


def _format_size(num: int) -> str:
    if num >= 1024 * 1024:
        return f"{num / (1024 * 1024):.1f} MB"
    if num >= 1024:
        return f"{num / 1024:.1f} KB"
    return f"{num} B"


def _is_likely_text(data: bytes) -> bool:
    if not data:
        return True
    sample = data[:4096]
    if b"\x00" in sample:
        return False
    try:
        import codecs

        codecs.getincrementaldecoder("utf-8")().decode(sample, final=len(data) <= 4096)
        return True
    except UnicodeDecodeError:
        return False


def parse_uploaded_attachment(
    *,
    filename: str,
    content_type: str,
    data: bytes,
) -> ParsedAttachment:
    """Validate and parse a single uploaded file into a session-ready `ParsedAttachment`."""
    clean_name = sanitize_filename(filename)
    size = len(data)
    if size <= 0:
        raise ValueError(f"'{clean_name}' is empty.")
    if size > MAX_FILE_BYTES:
        raise ValueError(f"'{clean_name}' exceeds the 8 MB per-file limit ({_format_size(size)}).")

    ext = Path(clean_name).suffix.lower()
    if ext in _BLOCKED_EXTENSIONS:
        raise ValueError(f"Executable file type '{ext}' is not allowed.")

    mime = _normalize_mime(clean_name, content_type, data)
    att_id = f"att-{secrets.token_urlsafe(9)}"

    if mime in _IMAGE_MIMES:
        norm_mime = "image/jpeg" if mime == "image/jpg" else mime
        return ParsedAttachment(
            id=att_id,
            name=clean_name,
            kind="image",
            media_type=norm_mime,
            size=size,
            raw_b64=base64.b64encode(data).decode("ascii"),
            summary=f"Image · {_format_size(size)}",
        )

    if mime in _AUDIO_MIMES:
        return ParsedAttachment(
            id=att_id,
            name=clean_name,
            kind="audio",
            media_type=mime,
            size=size,
            raw_b64=base64.b64encode(data).decode("ascii"),
            summary=f"Audio · {_format_size(size)}",
        )

    if ext == ".docx" or mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        text, truncated = _extract_docx_text(data)
        words = len(text.split())
        summary = f"DOCX · {words} words" + (" (truncated)" if truncated else "")
        return ParsedAttachment(
            id=att_id,
            name=clean_name,
            kind="document",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            size=size,
            extracted_text=text,
            truncated=truncated,
            summary=summary,
        )

    if ext == ".pdf" or mime == "application/pdf" or data.startswith(b"%PDF-"):
        text, truncated = _extract_pdf_text(data)
        pages_est = max(1, len(re.findall(rb"/Type\s*/Page(?!s)\b", data)))
        if text:
            words = len(text.split())
            summary = f"PDF · ~{pages_est}p · {words} words" + (" (truncated)" if truncated else "")
        else:
            summary = f"PDF · ~{pages_est}p (no embedded text detected)"
        return ParsedAttachment(
            id=att_id,
            name=clean_name,
            kind="document",
            media_type="application/pdf",
            size=size,
            extracted_text=text,
            truncated=truncated,
            summary=summary,
        )

    is_text = (
        mime.startswith("text/")
        or mime in ("application/json", "application/xml", "application/javascript", "application/x-yaml", "application/csv")
        or ext in _TEXT_EXTENSIONS
        or clean_name.lower() in _TEXT_BASENAMES
        or _is_likely_text(data)
    )
    if is_text:
        try:
            decoded = data.decode("utf-8")
        except UnicodeDecodeError:
            decoded = data.decode("latin-1", errors="replace")
        text, truncated = _truncate_text(decoded)
        lines = text.count("\n") + (1 if text else 0)
        summary = f"Text · {lines} lines · {_format_size(size)}" + (" (truncated)" if truncated else "")
        return ParsedAttachment(
            id=att_id,
            name=clean_name,
            kind="text",
            media_type=mime if mime.startswith("text/") or mime == "application/json" else "text/plain",
            size=size,
            extracted_text=text,
            truncated=truncated,
            summary=summary,
        )

    raise ValueError(
        f"Unsupported file type '{clean_name}' ({mime}). Supported: images, audio, PDF, DOCX, code, and text files.",
    )


def prune_attachments(store: dict[str, ParsedAttachment]) -> None:
    """Drop expired attachments and enforce per-session capacity cap."""
    now = time.time()
    expired = [aid for aid, att in store.items() if (now - att.created_at) > ATTACHMENT_TTL_SECONDS]
    for aid in expired:
        store.pop(aid, None)
    while len(store) > MAX_SESSION_ATTACHMENTS:
        oldest = min(store.keys(), key=lambda k: store[k].created_at)
        store.pop(oldest, None)


def build_user_content_blocks(
    text: str,
    attachments: list[ParsedAttachment],
    provider: str | None = None,
) -> list[Any]:
    """Build AgentScope `TextBlock`/`DataBlock` list safely tailored to the active LLM provider."""
    clean_text = (text or "").strip()
    if not clean_text and attachments:
        clean_text = "Please analyze the attached file(s)."
    if not attachments:
        return [TextBlock(text=clean_text)]

    supported_media = _PROVIDER_MEDIA_SUPPORT.get((provider or "").lower(), set())
    context_sections: list[str] = []
    media_blocks: list[DataBlock] = []

    for att in attachments:
        if att.kind in ("image", "audio"):
            if att.kind in supported_media and att.raw_b64:
                media_blocks.append(
                    DataBlock(
                        name=att.name,
                        source=Base64Source(media_type=att.media_type, data=att.raw_b64),
                    ),
                )
                context_sections.append(f"[Attached {att.kind}: {att.name} ({att.media_type}, {_format_size(att.size)})]")
            else:
                context_sections.append(
                    f"[Attached {att.kind}: {att.name} ({att.media_type}, {_format_size(att.size)}) — "
                    f"active provider '{provider or 'unknown'}' does not support inline {att.kind} input. "
                    f"Switch to Gemini or OpenAI (or DashScope/Anthropic for images) to inspect it.]",
                )
        elif att.extracted_text:
            note = " (truncated to first 24,000 chars)" if att.truncated else ""
            context_sections.append(
                f"--- Attached file: {att.name} ({att.summary}){note} ---\n"
                f"```\n{att.extracted_text}\n```\n--- End of {att.name} ---",
            )
        else:
            context_sections.append(
                f"[Attached {att.kind}: {att.name} ({att.summary}) — no readable text could be extracted. "
                f"If this is a scanned PDF, export it as images or OCR text and attach again.]",
            )

    full_text = f"{clean_text}\n\n" + "\n\n".join(context_sections)
    return [TextBlock(text=full_text), *media_blocks]


def summarize_attachments_local(attachments: list[ParsedAttachment]) -> str:
    """Build a helpful reply summarizing uploaded files when running in Local Command Mode."""
    if not attachments:
        return ""
    lines: list[str] = [f"Received {len(attachments)} attachment(s):"]
    for att in attachments:
        if att.extracted_text:
            preview = " ".join(att.extracted_text.split())[:220]
            lines.append(f"• {att.name} ({att.summary}) — Preview: {preview}{'…' if len(att.extracted_text) > 220 else ''}")
        else:
            lines.append(f"• {att.name} ({att.summary})")
    lines.append("Add an LLM API key in Settings (Gemini, OpenAI, Anthropic, DashScope, DeepSeek, or Ollama) to analyze images, PDFs, or documents deeply.")
    return "\n".join(lines)
