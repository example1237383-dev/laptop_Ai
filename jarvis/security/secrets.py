"""Secure storage for API keys and pairing secrets.

On Windows the OS credential vault (Windows Credential Manager) is used through
``keyring``. If no OS keyring backend is available (Linux containers, minimal
installs) we fall back to an AES/Fernet-encrypted file inside the user data
directory with ``0600`` permissions.

Secrets are never written to the SQLite database, to logs, to the settings JSON
file or to API responses - :meth:`SecretStore.masked` only reports whether a
value exists and its last four characters.
"""
from __future__ import annotations

import json
import logging
import os
import stat
import threading
from pathlib import Path
from typing import Dict, Optional

log = logging.getLogger(__name__)

SERVICE_NAME = "jarvis-desktop"


class SecretStore:
    """Small abstraction over the OS keyring with an encrypted-file fallback."""

    def __init__(self, directory: Optional[Path] = None) -> None:
        from ..paths import config_dir

        self._dir = Path(directory) if directory else config_dir()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._file = self._dir / "secrets.enc"
        self._key_file = self._dir / "secrets.key"
        self._backend = "file"
        try:  # pragma: no cover - depends on host keyring availability
            import keyring
            from keyring.backends.fail import Keyring as FailKeyring

            backend = keyring.get_keyring()
            if not isinstance(backend, FailKeyring):
                self._backend = "keyring"
        except Exception:  # pragma: no cover - keyring optional at runtime
            log.info("OS keyring unavailable, using encrypted secret file")

    # ------------------------------------------------------------------ public
    @property
    def backend(self) -> str:
        return self._backend

    def get(self, name: str) -> Optional[str]:
        name = name.lower()
        if self._backend == "keyring":
            try:  # pragma: no cover
                import keyring

                value = keyring.get_password(SERVICE_NAME, name)
                if value:
                    return value
            except Exception:
                log.warning("keyring read failed for %s", name)
        return self._read_file().get(name)

    def set(self, name: str, value: str) -> None:
        name = name.lower()
        value = (value or "").strip()
        if self._backend == "keyring":
            try:  # pragma: no cover
                import keyring

                keyring.set_password(SERVICE_NAME, name, value)
                self._remove_from_file(name)
                return
            except Exception:
                log.warning("keyring write failed for %s, falling back to file", name)
        data = self._read_file()
        data[name] = value
        self._write_file(data)

    def delete(self, name: str) -> None:
        name = name.lower()
        if self._backend == "keyring":
            try:  # pragma: no cover
                import keyring

                keyring.delete_password(SERVICE_NAME, name)
            except Exception:
                pass
        self._remove_from_file(name)

    def has(self, name: str) -> bool:
        return bool(self.get(name))

    def masked(self, name: str) -> Dict[str, object]:
        value = self.get(name) or ""
        return {
            "name": name,
            "configured": bool(value),
            "hint": ("*" * 8 + value[-4:]) if len(value) > 4 else "",
        }

    # ----------------------------------------------------------------- private
    def _read_file(self) -> Dict[str, str]:
        if not self._file.exists():
            return {}
        try:
            raw = self._file.read_bytes()
            return json.loads(self._fernet().decrypt(raw).decode("utf-8"))
        except Exception:
            log.warning("could not decrypt secret file %s", self._file)
            return {}

    def _write_file(self, data: Dict[str, str]) -> None:
        with self._lock:
            payload = json.dumps(data).encode("utf-8")
            tmp = self._file.with_suffix(".tmp")
            tmp.write_bytes(self._fernet().encrypt(payload))
            _chmod_600(tmp)
            os.replace(tmp, self._file)

    def _remove_from_file(self, name: str) -> None:
        data = self._read_file()
        if name in data:
            data.pop(name)
            self._write_file(data)

    def _fernet(self):
        from cryptography.fernet import Fernet

        key: bytes
        if self._key_file.exists():
            key = self._key_file.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            self._key_file.write_bytes(key)
            _chmod_600(self._key_file)
        return Fernet(key)


def _chmod_600(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:  # pragma: no cover - Windows ACLs
        pass


_store: Optional[SecretStore] = None


def get_secret_store() -> SecretStore:
    global _store
    if _store is None:
        _store = SecretStore()
    return _store
