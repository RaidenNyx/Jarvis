"""RFC 8291 (aes128gcm) & RFC 8292 (VAPID) Web Push sender using cryptography + httpx."""

from __future__ import annotations

import base64
import json
import logging
import os
import struct
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .store import JarvisStore
from .tools import validate_public_url

_log = logging.getLogger("jarvis.web_push")

_DEFAULT_VAPID_SUBJECT = "mailto:admin@jarvis-hud.cloud.run"
_KV_PRIV_KEY = "vapid_private_key_b64u"
_KV_PUB_KEY = "vapid_public_key_b64u"


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    clean = (text or "").strip()
    pad = "=" * ((4 - len(clean) % 4) % 4)
    return base64.urlsafe_b64decode(clean + pad)


def _private_key_from_raw(raw_b64u: str) -> ec.EllipticCurvePrivateKey:
    raw = _b64u_decode(raw_b64u)
    if len(raw) == 32:
        return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    return serialization.load_der_private_key(raw, password=None)  # type: ignore[return-value]


def _public_key_uncompressed(priv: ec.EllipticCurvePrivateKey) -> bytes:
    return priv.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )


def get_or_create_vapid_keys(store: JarvisStore) -> tuple[ec.EllipticCurvePrivateKey, str]:
    """Load VAPID keys from env or store, generating and persisting a P-256 pair if absent."""
    env_priv = (os.getenv("JARVIS_VAPID_PRIVATE_KEY") or "").strip()
    if env_priv:
        priv = _private_key_from_raw(env_priv)
        pub_b64u = (os.getenv("JARVIS_VAPID_PUBLIC_KEY") or "").strip() or _b64u_encode(_public_key_uncompressed(priv))
        return priv, pub_b64u

    saved_priv = store.get_kv(_KV_PRIV_KEY)
    if saved_priv:
        try:
            priv = _private_key_from_raw(saved_priv)
            pub_b64u = _b64u_encode(_public_key_uncompressed(priv))
            return priv, pub_b64u
        except Exception as exc:
            _log.warning("Invalid stored VAPID private key, regenerating: %s", exc)

    priv = ec.generate_private_key(ec.SECP256R1())
    priv_num = priv.private_numbers().private_value.to_bytes(32, "big")
    pub_b64u = _b64u_encode(_public_key_uncompressed(priv))
    store.set_kv(_KV_PRIV_KEY, _b64u_encode(priv_num))
    store.set_kv(_KV_PUB_KEY, pub_b64u)
    return priv, pub_b64u


def build_vapid_auth_header(
    endpoint: str,
    priv_key: ec.EllipticCurvePrivateKey,
    pub_b64u: str,
    *,
    subject: str | None = None,
    ttl_seconds: int = 12 * 3600,
) -> str:
    """Create an RFC 8292 ES256 VAPID Authorization header for a push endpoint."""
    parsed = urlparse(endpoint)
    audience = f"{parsed.scheme}://{parsed.netloc}"
    sub = (subject or os.getenv("JARVIS_VAPID_SUBJECT") or _DEFAULT_VAPID_SUBJECT).strip()
    header = _b64u_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64u_encode(
        json.dumps(
            {
                "aud": audience,
                "exp": int(time.time()) + ttl_seconds,
                "sub": sub,
            },
            separators=(",", ":"),
        ).encode("utf-8"),
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    der_sig = priv_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    jwt = f"{header}.{payload}.{_b64u_encode(raw_sig)}"
    return f"vapid t={jwt}, k={pub_b64u}"


def encrypt_webpush_payload(
    plaintext: bytes,
    ua_p256dh_b64u: str,
    ua_auth_b64u: str,
    *,
    salt: bytes | None = None,
    as_private_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """Encrypt a push payload per RFC 8291 (aes128gcm content encoding)."""
    ua_pub_bytes = _b64u_decode(ua_p256dh_b64u)
    auth_secret = _b64u_decode(ua_auth_b64u)
    if len(ua_pub_bytes) != 65 or ua_pub_bytes[0] != 0x04:
        raise ValueError("Invalid client p256dh public key.")
    if len(auth_secret) < 16:
        raise ValueError("Invalid client auth secret.")

    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)
    as_priv = as_private_key or ec.generate_private_key(ec.SECP256R1())
    as_pub_bytes = _public_key_uncompressed(as_priv)
    ecdh_secret = as_priv.exchange(ec.ECDH(), ua_pub)

    # RFC 8291 Section 3.3: Derive IKM from ECDH shared secret and client auth secret.
    key_info = b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes
    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_secret,
        info=key_info,
    ).derive(ecdh_secret)

    msg_salt = salt if salt is not None else os.urandom(16)
    cek = HKDF(
        algorithm=hashes.SHA256(),
        length=16,
        salt=msg_salt,
        info=b"Content-Encoding: aes128gcm\x00",
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(),
        length=12,
        salt=msg_salt,
        info=b"Content-Encoding: nonce\x00",
    ).derive(ikm)

    # Single final record delimiter (0x02) with no trailing padding zeros.
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", b"")
    header = msg_salt + struct.pack(">I", 4096) + bytes([len(as_pub_bytes)]) + as_pub_bytes
    return header + ciphertext


async def send_web_push(
    store: JarvisStore,
    subscription: dict[str, Any],
    payload: dict[str, Any],
    *,
    ttl: int = 3600,
    timeout: float = 10.0,
) -> tuple[bool, int]:
    """Send one encrypted Web Push notification. Prunes 404/410 subscriptions."""
    endpoint = str(subscription.get("endpoint") or "").strip()
    if not endpoint.startswith("https://"):
        return False, 400
    try:
        validate_public_url(endpoint)
    except ValueError as exc:
        _log.warning("Blocked unsafe push endpoint %s: %s", endpoint, exc)
        store.delete_push_subscription(endpoint)
        return False, 400

    priv_key, pub_b64u = get_or_create_vapid_keys(store)
    raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    try:
        body = encrypt_webpush_payload(
            raw_json,
            str(subscription.get("p256dh") or ""),
            str(subscription.get("auth") or ""),
        )
    except Exception as exc:
        _log.warning("Pruning malformed push subscription %s: %s", endpoint[:80], exc)
        store.delete_push_subscription(endpoint)
        return False, 400
    auth_header = build_vapid_auth_header(endpoint, priv_key, pub_b64u)
    headers = {
        "Authorization": auth_header,
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(max(60, int(ttl))),
        "Urgency": "normal",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(endpoint, content=body, headers=headers)
        if resp.status_code in (404, 410):
            store.delete_push_subscription(endpoint)
            return False, resp.status_code
        ok = 200 <= resp.status_code < 300
        if not ok:
            _log.warning("Web Push returned HTTP %s for %s", resp.status_code, endpoint[:80])
        return ok, resp.status_code
    except Exception as exc:
        _log.warning("Web Push delivery failed: %s", exc)
        return False, 0


async def broadcast_web_push(
    store: JarvisStore,
    payload: dict[str, Any],
    *,
    ttl: int = 3600,
) -> dict[str, int]:
    """Deliver a push notification to all stored subscriptions for a store."""
    subs = store.list_push_subscriptions()
    if not subs:
        return {"sent": 0, "failed": 0, "total": 0}
    sent = 0
    failed = 0
    for sub in subs:
        try:
            ok, _ = await send_web_push(store, sub, payload, ttl=ttl)
        except Exception as exc:
            _log.warning("Web Push broadcast item failed: %s", exc)
            ok = False
        if ok:
            sent += 1
        else:
            failed += 1
    return {"sent": sent, "failed": failed, "total": len(subs)}
