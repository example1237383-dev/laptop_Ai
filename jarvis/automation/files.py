"""File management tools.

Every path is resolved through :class:`PermissionManager`, so JARVIS can only
touch folders the user authorised. Destructive operations are marked dangerous
and therefore require confirmation.
"""
from __future__ import annotations

import fnmatch
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..security.permissions import ToolPermissionError, ToolSpec

SKIP_DIRS = {
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
    "$RECYCLE.BIN",
    "System Volume Information",
    "AppData",
}
MAX_SCAN_RESULTS = 200


def _human_size(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} TB"


def tool_find_files(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    query = str(args.get("query") or args.get("name") or "").strip()
    if not query:
        raise ToolPermissionError("What should I look for? Give me a file name or pattern.")
    limit = max(1, min(int(args.get("limit") or 25), 100))
    root = ctx.permissions.resolve_path(str(args.get("root") or ctx.permissions.authorised_roots()[0]), mode="read")
    if not root.exists():
        raise ToolPermissionError(f"Search folder does not exist: {root}")

    pattern = query if any(ch in query for ch in "*?[]") else f"*{query}*"
    needle = query.lower()
    matches: List[Dict[str, Any]] = []
    scanned = 0
    for path in root.rglob("*"):
        scanned += 1
        if scanned > 60000:  # keep the desktop responsive on huge trees
            break
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        name = path.name
        if fnmatch.fnmatch(name.lower(), pattern.lower()) or needle in name.lower():
            try:
                stat = path.stat()
            except OSError:
                continue
            matches.append(
                {
                    "name": name,
                    "path": str(path),
                    "size": stat.st_size,
                    "size_human": _human_size(stat.st_size),
                    "modified": stat.st_mtime,
                    "is_project": (path.parent / "requirements.txt").exists()
                    or (path.parent / "package.json").exists()
                    or (path.parent / "pyproject.toml").exists(),
                }
            )
            if len(matches) >= limit:
                break
    if not matches:
        return {
            "summary": f"I found no files matching '{query}' under {root}.",
            "data": {"query": query, "root": str(root), "matches": []},
        }
    listing = "; ".join(f"{m['name']} ({m['size_human']})" for m in matches[:8])
    more = "" if len(matches) <= 8 else f" and {len(matches) - 8} more"
    return {
        "summary": f"I found {len(matches)} match(es) in {root.name}: {listing}{more}.",
        "data": {"query": query, "root": str(root), "matches": matches},
    }


def tool_list_dir(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or "."), mode="read", must_exist=True)
    if not path.is_dir():
        raise ToolPermissionError(f"'{path}' is not a folder.")
    entries: List[Dict[str, Any]] = []
    with_errors = 0
    for child in sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        try:
            is_dir = child.is_dir()
            size = 0 if is_dir else child.stat().st_size
        except OSError:
            with_errors += 1
            continue
        entries.append({"name": child.name, "path": str(child), "is_dir": is_dir, "size": size})
        if len(entries) >= 200:
            break
    return {
        "summary": f"{path.name} contains {len(entries)} item(s).",
        "data": {"path": str(path), "entries": entries, "errors": with_errors},
    }


def tool_create_folder(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or args.get("name") or ""), mode="write")
    if path.exists():
        return {"summary": f"The folder {path.name} already exists.", "data": {"path": str(path), "created": False}}
    path.mkdir(parents=True, exist_ok=False)
    return {"summary": f"Created the folder {path.name}.", "data": {"path": str(path), "created": True}}


def tool_rename_file(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    src = ctx.permissions.resolve_path(str(args.get("path") or args.get("source") or ""), mode="write", must_exist=True)
    new_name = str(args.get("new_name") or args.get("target") or "").strip()
    if not new_name:
        raise ToolPermissionError("What should the new name be?")
    if any(sep in new_name for sep in ("/", "\\")):
        raise ToolPermissionError("Give me just the new file name, not a path.")
    dst = src.with_name(new_name)
    ctx.permissions.resolve_path(str(dst), mode="write")
    if dst.exists():
        raise ToolPermissionError(f"'{new_name}' already exists in that folder.")
    src.rename(dst)
    return {"summary": f"Renamed {src.name} to {new_name}.", "data": {"from": str(src), "to": str(dst)}}


def tool_move_file(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    src = ctx.permissions.resolve_path(str(args.get("path") or args.get("source") or ""), mode="write", must_exist=True)
    dst_raw = str(args.get("destination") or args.get("target") or "").strip()
    if not dst_raw:
        raise ToolPermissionError("Where should I move it?")
    dst = ctx.permissions.resolve_path(dst_raw, mode="write")
    if dst.is_dir():
        dst = dst / src.name
    ctx.permissions.resolve_path(str(dst), mode="write")
    if dst.exists():
        raise ToolPermissionError(f"'{dst.name}' already exists at the destination.")
    shutil.move(str(src), str(dst))
    return {"summary": f"Moved {src.name} to {dst.parent}.", "data": {"from": str(src), "to": str(dst)}}


def tool_delete_file(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or ""), mode="write", must_exist=True)
    if path.is_dir():
        if not bool(args.get("recursive")):
            raise ToolPermissionError("That is a folder. Ask me again with recursive=true to remove it entirely.")
        shutil.rmtree(path)
        return {"summary": f"Deleted the folder {path.name} and everything inside it.", "data": {"path": str(path)}}
    path.unlink()
    return {"summary": f"Deleted {path.name}.", "data": {"path": str(path)}}


def tool_read_text_file(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or ""), mode="read", must_exist=True)
    if not path.is_file():
        raise ToolPermissionError(f"'{path.name}' is not a file.")
    max_chars = max(500, min(int(args.get("max_chars") or 8000), 40000))
    text = path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    return {
        "summary": f"Read {path.name} ({len(text)} characters).",
        "data": {"path": str(path), "text": text},
    }


def tool_read_pdf(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or ""), mode="read", must_exist=True)
    if path.suffix.lower() != ".pdf":
        raise ToolPermissionError("That file is not a PDF.")
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ToolPermissionError("Install pypdf to read PDFs: pip install pypdf") from exc
    reader = PdfReader(str(path))
    max_chars = max(1000, min(int(args.get("max_chars") or 12000), 60000))
    chunks: List[str] = []
    total = 0
    for page in reader.pages:
        try:
            page_text = page.extract_text() or ""
        except Exception:
            continue
        chunks.append(page_text)
        total += len(page_text)
        if total >= max_chars:
            break
    text = "\n".join(chunks)[:max_chars].strip()
    if not text:
        return {
            "status": "error",
            "summary": f"{path.name} has {len(reader.pages)} page(s) but no extractable text - it is probably a scanned image PDF.",
            "data": {"path": str(path), "pages": len(reader.pages), "text": ""},
        }
    return {
        "summary": f"Extracted {len(text)} characters from {path.name} ({len(reader.pages)} pages).",
        "data": {"path": str(path), "pages": len(reader.pages), "text": text},
    }


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="find_files",
            description="Search authorised folders for files by name or glob pattern.",
            handler=tool_find_files,
            params={"query": "string", "root": "string?", "limit": "int?"},
            category="files",
            read_only=True,
        ),
        ToolSpec(
            name="list_directory",
            description="List the contents of an authorised folder.",
            handler=tool_list_dir,
            params={"path": "string"},
            category="files",
            read_only=True,
        ),
        ToolSpec(
            name="create_folder",
            description="Create a new folder inside an authorised root.",
            handler=tool_create_folder,
            params={"path": "string"},
            category="files",
            read_only=False,
        ),
        ToolSpec(
            name="rename_file",
            description="Rename a file inside an authorised root.",
            handler=tool_rename_file,
            params={"path": "string", "new_name": "string"},
            category="files",
            read_only=False,
            dangerous=True,
            confirm_reason="Renaming changes a real file on disk.",
        ),
        ToolSpec(
            name="move_file",
            description="Move a file or folder to another authorised location.",
            handler=tool_move_file,
            params={"path": "string", "destination": "string"},
            category="files",
            read_only=False,
            dangerous=True,
            confirm_reason="Moving changes a real file on disk.",
        ),
        ToolSpec(
            name="delete_file",
            description="Delete a file (or a folder with recursive=true). Always asks first.",
            handler=tool_delete_file,
            params={"path": "string", "recursive": "bool?"},
            category="files",
            read_only=False,
            dangerous=True,
            confirm_reason="Deleting is permanent and cannot be undone.",
        ),
        ToolSpec(
            name="read_text_file",
            description="Read the text content of a file inside an authorised root.",
            handler=tool_read_text_file,
            params={"path": "string", "max_chars": "int?"},
            category="files",
            read_only=True,
        ),
        ToolSpec(
            name="read_pdf",
            description="Extract the text of a PDF document.",
            handler=tool_read_pdf,
            params={"path": "string", "max_chars": "int?"},
            category="documents",
            read_only=True,
        ),
    ]
