"""Cryptographic helpers for device pairing and the encrypted device channel.

* AES-256-GCM for payload confidentiality + integrity
* HKDF-SHA256 for key derivation
* SHA-256 for stored secret digests, ``hmac.compare_digest`` for comparisons
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any, Dict, Optional, Union

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

CHANNEL_INFO = b"jarvis-device-channel-v1"
PAIRING_INFO = b"jarvis-pairing-v1"


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64d(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def random_key(size: int = 32) -> bytes:
    return os.urandom(size)


def derive_key(secret: Union[str, bytes], info: bytes = CHANNEL_INFO, salt: bytes = b"jarvis") -> bytes:
    raw = b64d(secret) if isinstance(secret, str) else secret
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(raw)


def sha256_hex(text: Union[str, bytes]) -> str:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(raw).hexdigest()


def digest_matches(expected_hex: str, provided: str) -> bool:
    return hmac.compare_digest(expected_hex, sha256_hex(provided))


def encrypt(key: bytes, plaintext: bytes, aad: bytes = b"") -> Dict[str, str]:
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    return {"nonce": b64e(nonce), "ciphertext": b64e(ciphertext)}


def decrypt(key: bytes, payload: Dict[str, str], aad: bytes = b"") -> bytes:
    nonce = b64d(payload["nonce"])
    ciphertext = b64d(payload["ciphertext"])
    return AESGCM(key).decrypt(nonce, ciphertext, aad)


def encrypt_json(key: bytes, obj: Any, aad: bytes = b"") -> Dict[str, str]:
    return encrypt(key, json.dumps(obj).encode("utf-8"), aad)


def decrypt_json(key: bytes, payload: Dict[str, str], aad: bytes = b"") -> Any:
    return json.loads(decrypt(key, payload, aad).decode("utf-8"))


def sign(secret: str, message: str) -> str:
    key = b64d(secret) if _looks_b64(secret) else secret.encode("utf-8")
    return base64.urlsafe_b64encode(hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")


def verify(secret: str, message: str, signature: str) -> bool:
    return hmac.compare_digest(sign(secret, message), signature)


def _looks_b64(text: str) -> bool:
    try:
        b64d(text)
        return len(text) % 4 in (0, 2, 3) and len(text) >= 16
    except Exception:
        return False


def fingerprint(key: str) -> str:
    """Short human-checkable code shown on both devices after pairing."""
    raw = sha256_hex(key)
    return " ".join(raw[i : i + 4].upper() for i in range(0, 16, 4))
