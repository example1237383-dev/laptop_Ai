"""File transfer between the desktop and paired phones.

Uploads land in ``<data>/transfers`` with sanitised names and a hard size cap.
Downloads are restricted to folders the user authorised for JARVIS.
"""
from __future__ import annotations

import base64
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
CHUNK_SIZE = 256 * 1024
SAFE_NAME = re.compile(r"[^A-Za-z0-9._\- ()]+")


class TransferError(RuntimeError):
    pass


class FileTransferManager:
    def __init__(self, transfers_dir: Path, permissions=None) -> None:
        self.dir = Path(transfers_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.permissions = permissions

    # -------------------------------------------------------------- receiving
    def save_upload(self, filename: str, data: bytes, device_id: str = "", note: str = "") -> Dict[str, Any]:
        if len(data) > MAX_UPLOAD_BYTES:
            raise TransferError(
                f"File is {len(data) / 1048576:.1f} MB; the limit is {MAX_UPLOAD_BYTES // 1048576} MB."
            )
        clean = SAFE_NAME.sub("_", Path(filename or "upload.bin").name)[:120] or "upload.bin"
        stored = f"{uuid.uuid4().hex[:8]}-{clean}"
        target = self.dir / stored
        target.write_bytes(data)
        return {
            "id": stored,
            "name": clean,
            "size": len(data),
            "path": str(target),
            "from_device": device_id,
            "note": note[:200],
        }

    def save_upload_b64(self, filename: str, data_b64: str, device_id: str = "", note: str = "") -> Dict[str, Any]:
        try:
            raw = base64.b64decode(data_b64, validate=True)
        except Exception as exc:
            raise TransferError(f"Invalid base64 payload: {exc}") from exc
        return self.save_upload(filename, raw, device_id=device_id, note=note)

    def list_transfers(self, limit: int = 100) -> List[Dict[str, Any]]:
        items = []
        for path in sorted(self.dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            if path.is_file():
                items.append({"id": path.name, "name": path.name.split("-", 1)[-1], "size": path.stat().st_size, "path": str(path)})
        return items

    def delete(self, transfer_id: str) -> bool:
        target = (self.dir / Path(transfer_id).name).resolve()
        if target.parent != self.dir.resolve() or not target.is_file():
            return False
        target.unlink()
        return True

    # --------------------------------------------------------------- sending
    def read_for_send(self, path: str) -> Dict[str, Any]:
        if self.permissions is None:
            raise TransferError("Transfers are not configured for sending.")
        resolved = self.permissions.resolve_path(path, mode="read", must_exist=True)
        if not resolved.is_file():
            raise TransferError("That path is not a file.")
        size = resolved.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            raise TransferError(f"File is {size / 1048576:.1f} MB; the limit is {MAX_UPLOAD_BYTES // 1048576} MB.")
        raw = resolved.read_bytes()
        return {"name": resolved.name, "size": size, "data_b64": base64.b64encode(raw).decode("ascii")}

    @staticmethod
    def chunk(data: bytes, size: int = CHUNK_SIZE) -> List[bytes]:
        return [data[i : i + size] for i in range(0, len(data), size)]
