"""Google Gemini Lyria 4 / 3.5 / 3 Clip music generation & multi-turn editing studio."""

from __future__ import annotations

import base64
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

FLOW_MUSIC_URL = "https://flowmusic.google/"
LYRIA_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

VALID_LYRIA_MODELS = (
    "lyria-4",
    "lyria-3.5",
    "lyria-3-clip-preview",
)

LYRIA_MODEL_CATALOG: list[dict[str, str]] = [
    {
        "id": "lyria-4",
        "label": "Lyria 4 · Full song (~45s–5m, 48 kHz, edits & stems, $0.10/req paid)",
    },
    {
        "id": "lyria-3.5",
        "label": "Lyria 3.5 · Full song (up to ~3m, 44.1 kHz, text/image, $0.08/song)",
    },
    {
        "id": "lyria-3-clip-preview",
        "label": "Lyria 3 Clip · Quick 30s loop (44.1 kHz MP3, text/image)",
    },
]

MAX_SESSION_GENERATED_TRACKS = 12
MAX_SESSION_GENERATED_BYTES = 60 * 1024 * 1024
GENERATED_TRACK_TTL_SECONDS = 2 * 60 * 60

_BLOCK_CODES = {
    "prohibited_content",
    "recitation",
    "safety",
    "blocklist",
    "content_blocked",
}


@dataclass
class GeneratedTrack:
    """In-memory Lyria-generated track stored per isolated session."""

    id: str
    title: str
    prompt: str
    model: str
    mime_type: str
    ext: str
    audio_bytes: bytes
    lyrics: str = ""
    interaction_id: str = ""
    parent_track_id: str = ""
    created_at: float = field(default_factory=time.time)

    @property
    def size(self) -> int:
        return len(self.audio_bytes)

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "prompt": self.prompt,
            "model": self.model,
            "mime_type": self.mime_type,
            "ext": self.ext,
            "size": self.size,
            "lyrics": self.lyrics,
            "interaction_id": self.interaction_id,
            "parent_track_id": self.parent_track_id,
            "can_edit": self.model == "lyria-4" and bool(self.interaction_id),
            "stream_url": f"/api/music/generated/{self.id}",
            "download_url": f"/api/music/generated/{self.id}?download=1",
            "flow_music_url": FLOW_MUSIC_URL,
            "created_at": int(self.created_at),
        }


def sanitize_track_filename(title: str, ext: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", (title or "jarvis-track").strip()).strip("-_")
    slug = (slug[:64] or "jarvis-track").lower()
    safe_ext = "wav" if ext.lower() == "wav" else "mp3"
    return f"{slug}.{safe_ext}"


def derive_track_title(prompt: str, lyrics: str = "") -> str:
    clean = re.sub(r"\s+", " ", (prompt or "").strip())
    clean = re.sub(
        r"^(?:create|generate|make|compose|produce|write)\s+(?:me\s+)?(?:a\s+|an\s+)?",
        "",
        clean,
        flags=re.I,
    ).strip()
    clean = clean.rstrip("?.!。？！")
    if len(clean) > 54:
        clean = clean[:51].rstrip(" ,;:-") + "…"
    if clean:
        return clean[0].upper() + clean[1:]
    if lyrics:
        first_line = next(
            (
                ln.strip(" #")
                for ln in lyrics.splitlines()
                if ln.strip() and not re.fullmatch(r"\[[^\]]+\]", ln.strip())
            ),
            "",
        )
        if first_line:
            return first_line[:54]
    return "Untitled Lyria Track"


def record_public_dict(rec: dict[str, Any]) -> dict[str, Any]:
    """Format a persisted music_tracks row/record for the HUD API."""
    track_id = str(rec.get("id") or "")
    model = str(rec.get("model") or "lyria-4")
    inter_id = str(rec.get("interaction_id") or "")
    ext = "wav" if str(rec.get("ext") or "mp3").lower() == "wav" else "mp3"
    return {
        "id": track_id,
        "title": str(rec.get("title") or "Untitled Lyria Track"),
        "prompt": str(rec.get("prompt") or ""),
        "model": model,
        "mime_type": str(rec.get("mime_type") or ("audio/wav" if ext == "wav" else "audio/mpeg")),
        "ext": ext,
        "size": int(rec.get("size") or 0),
        "lyrics": str(rec.get("lyrics") or ""),
        "interaction_id": inter_id,
        "parent_track_id": str(rec.get("parent_track_id") or ""),
        "can_edit": model == "lyria-4" and bool(inter_id),
        "stream_url": f"/api/music/generated/{track_id}",
        "download_url": f"/api/music/generated/{track_id}?download=1",
        "flow_music_url": FLOW_MUSIC_URL,
        "created_at": int(float(rec.get("created_at") or time.time())),
        "persisted": True,
        "gcs_object": str(rec.get("gcs_object") or ""),
    }


def prune_generated_tracks(store: dict[str, GeneratedTrack]) -> None:
    """Evict expired or oversized generated tracks to bound session RAM."""
    now = time.time()
    expired = [tid for tid, tr in store.items() if (now - tr.created_at) > GENERATED_TRACK_TTL_SECONDS]
    for tid in expired:
        store.pop(tid, None)
    while len(store) > MAX_SESSION_GENERATED_TRACKS:
        oldest = min(store.keys(), key=lambda k: store[k].created_at)
        store.pop(oldest, None)
    while store and sum(tr.size for tr in store.values()) > MAX_SESSION_GENERATED_BYTES:
        oldest = min(store.keys(), key=lambda k: store[k].created_at)
        store.pop(oldest, None)


class GcsMusicBackend:
    """Optional Cloud Storage audio persistence activated by JARVIS_MUSIC_GCS_BUCKET."""

    def __init__(self, bucket: str = "", prefix: str = "jarvis-music") -> None:
        import os

        self.bucket = (bucket or os.getenv("JARVIS_MUSIC_GCS_BUCKET") or "").strip()
        self.prefix = (prefix or os.getenv("JARVIS_MUSIC_GCS_PREFIX") or "jarvis-music").strip().strip("/")
        self._token = ""
        self._token_exp = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.bucket)

    async def _access_token(self) -> str:
        if self._token and time.time() < self._token_exp:
            return self._token
        async with httpx.AsyncClient(timeout=4.0) as client:
            res = await client.get(
                "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                headers={"Metadata-Flavor": "Google"},
            )
            res.raise_for_status()
            data = res.json()
            self._token = str(data["access_token"])
            self._token_exp = time.time() + max(60, int(data.get("expires_in", 300)) - 60)
            return self._token

    def object_name(self, track_id: str, ext: str, scope: str = "default") -> str:
        safe_scope = re.sub(r"[^A-Za-z0-9_-]+", "", scope)[:32] or "default"
        safe_ext = "wav" if ext.lower() == "wav" else "mp3"
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "", track_id)
        return f"{self.prefix}/{safe_scope}/{safe_id}.{safe_ext}"

    async def upload(self, obj_name: str, audio_bytes: bytes, mime_type: str) -> bool:
        if not self.enabled:
            return False
        from urllib.parse import quote

        try:
            token = await self._access_token()
            url = (
                f"https://storage.googleapis.com/upload/storage/v1/b/{quote(self.bucket, safe='')}/o"
                f"?uploadType=media&name={quote(obj_name, safe='')}"
            )
            async with httpx.AsyncClient(timeout=30.0) as client:
                res = await client.post(
                    url,
                    content=audio_bytes,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": mime_type},
                )
            return 200 <= res.status_code < 300
        except Exception:
            return False

    async def download(self, obj_name: str) -> bytes | None:
        if not self.enabled or not obj_name:
            return None
        from urllib.parse import quote

        try:
            token = await self._access_token()
            url = f"https://storage.googleapis.com/storage/v1/b/{quote(self.bucket, safe='')}/o/{quote(obj_name, safe='')}?alt=media"
            async with httpx.AsyncClient(timeout=30.0) as client:
                res = await client.get(url, headers={"Authorization": f"Bearer {token}"})
            if res.status_code == 200:
                return res.content
        except Exception:
            return None
        return None

    async def delete(self, obj_name: str) -> bool:
        if not self.enabled or not obj_name:
            return False
        from urllib.parse import quote

        try:
            token = await self._access_token()
            url = f"https://storage.googleapis.com/storage/v1/b/{quote(self.bucket, safe='')}/o/{quote(obj_name, safe='')}"
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.delete(url, headers={"Authorization": f"Bearer {token}"})
            return res.status_code in (200, 204, 404)
        except Exception:
            return False


def parse_interactions_response(payload: dict[str, Any]) -> tuple[str, bytes, str, str]:
    """Extract `(interaction_id, audio_bytes, mime_type, lyrics_text)` from a Lyria Interactions response."""
    interaction_id = str(payload.get("id") or "").strip()
    errors = payload.get("errors") or []
    if errors and isinstance(errors, list):
        first = errors[0] if isinstance(errors[0], dict) else {"message": str(errors[0])}
        code = str(first.get("code") or "").lower()
        msg = str(first.get("message") or "Lyria generation failed.")
        raise ValueError(_format_lyria_error_message(code, msg))

    audio_b64 = ""
    audio_mime = ""
    lyrics_parts: list[str] = []

    steps = payload.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            stype = str(step.get("type") or "").lower()
            if stype and stype != "model_output":
                continue
            content = step.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = str(block.get("type") or "").lower()
                if btype == "audio" and block.get("data"):
                    audio_b64 = str(block["data"])
                    audio_mime = str(block.get("mime_type") or block.get("media_type") or "audio/mpeg")
                elif btype == "text" and block.get("text") and not block.get("thought") and not block.get("internal"):
                    lyrics_parts.append(str(block["text"]).strip())

    # Fallback for responses that place output blocks under top-level `outputs`
    outputs = payload.get("outputs")
    if (not audio_b64 or not lyrics_parts) and isinstance(outputs, list):
        for block in outputs:
            if not isinstance(block, dict):
                continue
            btype = str(block.get("type") or "").lower()
            if not audio_b64 and btype == "audio" and block.get("data"):
                audio_b64 = str(block["data"])
                audio_mime = str(block.get("mime_type") or block.get("media_type") or "audio/mpeg")
            elif btype == "text" and block.get("text") and not block.get("thought") and not block.get("internal"):
                lyrics_parts.append(str(block["text"]).strip())

    # Fallback convenience fields if a future revision returns top-level output_audio / output_text
    if not audio_b64 and isinstance(payload.get("output_audio"), dict):
        oa = payload["output_audio"]
        if oa.get("data"):
            audio_b64 = str(oa["data"])
            audio_mime = str(oa.get("mime_type") or oa.get("media_type") or "audio/mpeg")
    if not lyrics_parts and isinstance(payload.get("output_text"), str) and payload["output_text"].strip():
        lyrics_parts.append(payload["output_text"].strip())

    if not audio_b64:
        raise ValueError("Lyria returned no audio data for this prompt. Try describing the genre, mood, tempo, and instruments more specifically.")

    try:
        audio_bytes = base64.b64decode(audio_b64)
    except Exception as exc:
        raise ValueError(f"Failed to decode Lyria audio output: {exc}") from exc

    norm_mime = (audio_mime or "audio/mpeg").split(";", 1)[0].strip().lower()
    if norm_mime not in ("audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav"):
        norm_mime = "audio/wav" if audio_bytes.startswith(b"RIFF") else "audio/mpeg"
    elif norm_mime == "audio/mp3":
        norm_mime = "audio/mpeg"
    elif norm_mime == "audio/x-wav":
        norm_mime = "audio/wav"

    return interaction_id, audio_bytes, norm_mime, "\n".join(p for p in lyrics_parts if p).strip()


def _format_lyria_error_message(code: str, message: str, status_code: int = 0) -> str:
    low_code = (code or "").lower()
    low_msg = (message or "").lower()
    if low_code in _BLOCK_CODES or any(c in low_msg for c in ("prohibited_content", "recitation", "copyrighted")):
        return (
            "Lyria blocked this request due to content/copyright safety filters. "
            "Describe the genre, tempo, mood, and instruments instead of naming specific artists or copyrighted lyrics, "
            "and make sure uploaded audio references are purely instrumental."
        )
    if status_code in (402, 403) or "paid tier" in low_msg or "billing" in low_msg or "not enabled" in low_msg:
        return (
            f"Lyria 4 direct generation requires a paid-tier Gemini API key with billing enabled ({message or f'HTTP {status_code}'}). "
            "Check your Gemini API key in Settings."
        )
    if status_code == 429 or "quota" in low_msg or "rate" in low_msg:
        return f"Gemini Lyria rate limit / quota reached ({message or 'HTTP 429'}). Please retry shortly."
    if status_code == 404:
        return f"Lyria model not found on v1beta endpoint ({message or 'HTTP 404'}). Check that your Gemini key has access to Lyria models."
    return f"Lyria generation error: {message or f'HTTP {status_code}'}"


async def generate_lyria_track(
    *,
    api_key: str,
    prompt: str,
    model: str = "lyria-4",
    output_format: str = "mp3",
    previous_interaction_id: str = "",
    parent_track_id: str = "",
    reference_blocks: list[dict[str, Any]] | None = None,
    title_hint: str = "",
    timeout_seconds: float = 300.0,
) -> GeneratedTrack:
    """Call Gemini v1beta Interactions API to generate or iteratively edit a song with Lyria."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError(
            "A paid-tier Gemini API key is required for direct Lyria 4 music generation. "
            "Add your Gemini API key in Settings and try again."
        )
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("Please describe the song or edit you want to create.")

    explicit_model = (model or "").strip().lower()
    chosen_model = explicit_model if explicit_model in VALID_LYRIA_MODELS else "lyria-4"
    if previous_interaction_id:
        if explicit_model and explicit_model != "lyria-4":
            raise ValueError(
                f"Multi-turn editing requires lyria-4 (not {explicit_model}). Switch model to Lyria 4 to edit tracks."
            )
        chosen_model = "lyria-4"

    fmt = "wav" if str(output_format or "mp3").strip().lower() == "wav" else "mp3"
    refs = list(reference_blocks or [])
    if chosen_model == "lyria-4" and any(isinstance(b, dict) and str(b.get("type") or "").lower() == "image" for b in refs):
        raise ValueError(
            "Lyria 4 accepts audio references only, not images. Switch to Lyria 3.5 or Lyria 3 Clip for image-to-music."
        )
    if refs:
        input_payload: Any = [{"type": "text", "text": clean_prompt}, *refs]
    else:
        input_payload = clean_prompt

    body: dict[str, Any] = {
        "model": chosen_model,
        "input": input_payload,
    }
    if previous_interaction_id:
        body["previous_interaction_id"] = previous_interaction_id
    if fmt == "wav" and chosen_model == "lyria-4":
        body["response_format"] = {"type": "audio", "mime_type": "audio/wav"}

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": key,
    }
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        try:
            res = await client.post(LYRIA_INTERACTIONS_URL, json=body, headers=headers)
        except httpx.TimeoutException as exc:
            raise ValueError("Lyria generation timed out before completing. Try a shorter song prompt or retry.") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Could not reach Gemini Lyria API: {exc}") from exc

    if res.status_code >= 400:
        err_code = ""
        err_msg = ""
        try:
            err_json = res.json()
            err_obj = err_json.get("error") if isinstance(err_json, dict) else None
            if isinstance(err_obj, dict):
                err_code = str(err_obj.get("code") or err_obj.get("status") or "")
                err_msg = str(err_obj.get("message") or "")
            else:
                err_msg = str(err_json)
        except Exception:
            err_msg = res.text[:300]
        raise ValueError(_format_lyria_error_message(err_code, err_msg, status_code=res.status_code))

    try:
        payload = res.json()
    except Exception as exc:
        raise ValueError(f"Invalid JSON returned by Gemini Lyria API: {exc}") from exc

    interaction_id, audio_bytes, mime_type, lyrics = parse_interactions_response(payload)
    ext = "wav" if mime_type == "audio/wav" else "mp3"
    title = (title_hint or "").strip() or derive_track_title(clean_prompt, lyrics)
    return GeneratedTrack(
        id=f"trk-{secrets.token_urlsafe(8)}",
        title=title,
        prompt=clean_prompt,
        model=chosen_model,
        mime_type=mime_type,
        ext=ext,
        audio_bytes=audio_bytes,
        lyrics=lyrics,
        interaction_id=interaction_id,
        parent_track_id=parent_track_id,
    )
