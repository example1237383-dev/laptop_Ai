"""QR-code device pairing with expiring tokens and encrypted secret handover.

Flow
----
1. Desktop asks for a pairing session. The server creates a one-time token that
   expires in 3 minutes plus a random 32-byte *pairing key*.
2. The QR code encodes the base URL, the token and the pairing key. It is shown
   on screen only - nothing is written to disk.
3. The phone posts the token. The server creates a device with its own random
   32-byte secret, stores only its SHA-256 digest for authentication, keeps the
   secret in the OS credential vault for channel-key derivation, and returns it
   **AES-GCM encrypted with the pairing key**, so only the QR holder can read it.
4. Reconnects use the stored device secret - no repeated pairing.
"""
from __future__ import annotations

import logging
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from ..memory.db import Device, PairToken, utcnow
from ..security.secrets import get_secret_store
from . import crypto

log = logging.getLogger(__name__)

PAIR_TOKEN_TTL_SECONDS = 180
DEVICE_SECRET_PREFIX = "device-secret:"


def local_ip_addresses() -> List[str]:
    """Best-effort LAN addresses so the phone can reach this machine."""
    addresses: List[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.settimeout(0.3)
        probe.connect(("8.8.8.8", 80))
        addresses.append(probe.getsockname()[0])
        probe.close()
    except Exception:
        pass
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            addr = info[4][0]
            if addr not in addresses and not addr.startswith("127."):
                addresses.append(addr)
    except Exception:
        pass
    return addresses


class PairingManager:
    def __init__(self, database, settings_manager, audit=None) -> None:
        self.db = database
        self.settings_manager = settings_manager
        self.audit = audit
        self.secrets = get_secret_store()
        self._pairing_keys: Dict[str, str] = {}

    # ------------------------------------------------------------- sessions
    def create_session(self, label: str = "") -> Dict[str, Any]:
        settings = self.settings_manager.get()
        token = crypto.b64e(crypto.random_key(24))
        pairing_key = crypto.b64e(crypto.random_key(32))
        expires = utcnow() + timedelta(seconds=PAIR_TOKEN_TTL_SECONDS)
        token_hash = crypto.sha256_hex(token)
        with self.db.session() as session:
            session.add(PairToken(token_hash=token_hash, label=label[:120], used=False, expires_at=expires))
            # prune expired tokens
            session.query(PairToken).filter(PairToken.expires_at < utcnow()).delete(synchronize_session=False)
        self._pairing_keys[token_hash] = pairing_key
        port = settings.advertise_port or settings.port
        hosts = local_ip_addresses() or ["127.0.0.1"]
        urls = [f"http://{ip}:{port}" for ip in hosts]
        payload = {
            "v": 1,
            "app": "jarvis-pair",
            "url": urls[0],
            "urls": urls,
            "token": token,
            "key": pairing_key,
            "expires_at": expires.replace(tzinfo=timezone.utc).isoformat(),
        }
        return {
            "token": token,
            "pairing_key": pairing_key,
            "expires_at": payload["expires_at"],
            "ttl_seconds": PAIR_TOKEN_TTL_SECONDS,
            "urls": urls,
            "qr_payload": payload,
        }

    # ---------------------------------------------------------------- claim
    def claim(self, token: str, device_name: str = "Android phone", platform: str = "android") -> Dict[str, Any]:
        token_hash = crypto.sha256_hex(token)
        with self.db.session() as session:
            row = session.get(PairToken, token_hash)
            if row is None:
                raise PermissionError("This pairing code is not recognised. Generate a new QR code.")
            if row.used:
                raise PermissionError("This pairing code was already used. Generate a new QR code.")
            if row.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
                raise PermissionError("This pairing code has expired. Generate a new QR code.")
            pairing_key = self._pairing_keys.pop(token_hash, None)
            if pairing_key is None:
                raise PermissionError("Pairing session is no longer active on the desktop. Generate a new QR code.")
            row.used = True

            device_id = str(uuid.uuid4())
            device_secret = crypto.b64e(crypto.random_key(32))
            device = Device(
                id=device_id,
                name=(device_name or "Android phone")[:120],
                platform=(platform or "android")[:60],
                key_hash=crypto.sha256_hex(device_secret),
                trusted=True,
                connected=False,
                last_seen=utcnow(),
            )
            session.add(device)
        self.secrets.set(f"{DEVICE_SECRET_PREFIX}{device_id}", device_secret)
        if self.audit:
            self.audit.log("device_paired", actor="desktop", detail={"device_id": device_id, "name": device_name})
        handover = {
            "device_id": device_id,
            "device_secret": device_secret,
            "device_name": device_name,
            "channel_fingerprint": crypto.fingerprint(device_secret),
        }
        return {
            "device_id": device_id,
            "device_name": device_name,
            "fingerprint": handover["channel_fingerprint"],
            "encrypted": crypto.encrypt_json(crypto.b64d(pairing_key), handover, aad=b"pair"),
        }

    # ---------------------------------------------------------------- lookup
    def _row(self, device_id: str) -> Optional[Dict[str, Any]]:
        with self.db.session() as session:
            row = session.get(Device, device_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "name": row.name,
                "platform": row.platform,
                "trusted": bool(row.trusted),
                "connected": bool(row.connected),
                "last_seen": row.last_seen.replace(tzinfo=timezone.utc).isoformat(),
                "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat(),
            }

    def authenticate(self, device_id: str, device_secret: str) -> Optional[Dict[str, Any]]:
        with self.db.session() as session:
            row = session.get(Device, device_id)
            if row is None or not row.trusted:
                return None
            if not crypto.digest_matches(row.key_hash, device_secret):
                return None
            row.last_seen = utcnow()
            return {
                "id": row.id,
                "name": row.name,
                "platform": row.platform,
                "trusted": bool(row.trusted),
                "connected": bool(row.connected),
                "last_seen": utcnow().isoformat(),
            }

    def channel_key(self, device_id: str) -> Optional[bytes]:
        secret = self.secrets.get(f"{DEVICE_SECRET_PREFIX}{device_id}")
        if not secret:
            return None
        return crypto.derive_key(secret)

    def list_devices(self) -> List[Dict[str, Any]]:
        with self.db.session() as session:
            rows = session.query(Device).order_by(Device.created_at.desc()).all()
            return [
                {
                    "id": r.id,
                    "name": r.name,
                    "platform": r.platform,
                    "trusted": bool(r.trusted),
                    "connected": bool(r.connected),
                    "last_seen": r.last_seen.replace(tzinfo=timezone.utc).isoformat(),
                    "created_at": r.created_at.replace(tzinfo=timezone.utc).isoformat(),
                }
                for r in rows
            ]

    def set_connected(self, device_id: str, connected: bool) -> None:
        with self.db.session() as session:
            row = session.get(Device, device_id)
            if row is not None:
                row.connected = connected
                row.last_seen = utcnow()

    def touch(self, device_id: str) -> None:
        with self.db.session() as session:
            row = session.get(Device, device_id)
            if row is not None:
                row.last_seen = utcnow()

    def revoke(self, device_id: str) -> bool:
        with self.db.session() as session:
            row = session.get(Device, device_id)
            if row is None:
                return False
            session.delete(row)
        self.secrets.delete(f"{DEVICE_SECRET_PREFIX}{device_id}")
        if self.audit:
            self.audit.log("device_revoked", actor="desktop", detail={"device_id": device_id})
        return True
