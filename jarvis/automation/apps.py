"""Application, website and folder launching.

Windows uses ``os.startfile`` / ``cmd /c start`` with a strict alias table so the
model can never inject arbitrary command lines. Other platforms fall back to
``xdg-open``/``open`` when available and report honestly when they cannot.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from ..security.permissions import ToolPermissionError, ToolSpec

WINDOWS_APPS: Dict[str, str] = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe",
    "brave": "brave.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "code": "code",
    "pycharm": "pycharm64.exe",
    "intellij": "idea64.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "paint": "mspaint.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "spotify": "spotify.exe",
    "discord": "discord.exe",
    "steam": "steam.exe",
    "whatsapp": "whatsapp.exe",
    "telegram": "telegram.exe",
    "vlc": "vlc.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
}

LINUX_APPS: Dict[str, str] = {
    "chrome": "google-chrome",
    "google chrome": "google-chrome",
    "firefox": "firefox",
    "edge": "microsoft-edge",
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "terminal": "x-terminal-emulator",
    "calculator": "gnome-calculator",
    "files": "nautilus",
    "file explorer": "nautilus",
    "text editor": "gedit",
}

URL_SCHEMES = {"http", "https"}


def resolve_app(name: str) -> Optional[str]:
    key = (name or "").strip().lower()
    if os.name == "nt":
        return WINDOWS_APPS.get(key, key if key.endswith(".exe") else None)
    return LINUX_APPS.get(key)


def _spawn(argv: List[str]) -> None:
    kwargs: Dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(argv, **kwargs)


def _open_windows_target(target: str) -> bool:
    if not hasattr(os, "startfile"):  # pragma: no cover - non Windows
        return False
    try:
        os.startfile(target)  # type: ignore[attr-defined]
        return True
    except OSError:
        try:
            _spawn(["cmd", "/c", "start", "", target])
            return True
        except Exception:
            return False


def launch_app(name: str) -> Dict[str, Any]:
    display = (name or "").strip()
    if not display:
        raise ToolPermissionError("Which application should I open?")
    target = resolve_app(display)
    if target is None:
        return {
            "status": "error",
            "summary": (
                f"I don't have '{display}' in my approved application list. "
                "Add it to jarvis/automation/apps.py (WINDOWS_APPS) or launch it manually once."
            ),
            "data": {"app": display, "resolved": None},
        }
    if os.name == "nt":
        ok = _open_windows_target(target)
        if not ok:
            raise ToolPermissionError(f"Windows refused to start '{display}'.")
    else:
        exe = shutil.which(target)
        if exe is None:
            return {
                "status": "error",
                "summary": (
                    f"'{display}' is not installed on this {sys.platform} host, so I cannot open it. "
                    "Application launching is fully supported on Windows 11."
                ),
                "data": {"app": display, "resolved": target},
            }
        _spawn([exe])
    pretty = display.title()
    return {
        "summary": f"Opening {pretty}.",
        "data": {"app": display, "resolved": target},
    }


def tool_open_app(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    return launch_app(str(args.get("app") or args.get("name") or ""))


def tool_close_app(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    name = str(args.get("app") or args.get("name") or "").strip().lower()
    if not name:
        raise ToolPermissionError("Which application should I close?")
    target = resolve_app(name) or name
    base = os.path.basename(target).lower()
    if not base.endswith(".exe") and os.name == "nt":
        base = f"{base}.exe"
    closed: List[str] = []
    try:
        import psutil
    except Exception:  # pragma: no cover
        raise ToolPermissionError("psutil is required to close applications.")
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if pname and (pname == base or pname == name or pname == f"{name}.exe"):
                proc.terminate()
                closed.append(f"{pname} (pid {proc.info.get('pid')})")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if not closed:
        return {"summary": f"{name.title()} does not appear to be running.", "data": {"closed": []}}
    return {"summary": f"Closed {name.title()}.", "data": {"closed": closed}}


def tool_open_url(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    raw = str(args.get("url") or "").strip()
    if not raw:
        raise ToolPermissionError("A URL is required.")
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if parsed.scheme not in URL_SCHEMES:
        raise ToolPermissionError("Only http and https links can be opened.")
    if not parsed.netloc:
        raise ToolPermissionError("That does not look like a valid web address.")
    webbrowser.open(raw)
    return {"summary": f"Opening {parsed.netloc} in your browser.", "data": {"url": raw}}


def tool_open_folder(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    raw = str(args.get("path") or "").strip()
    path = ctx.permissions.resolve_path(raw, mode="read", must_exist=True)
    if not path.is_dir():
        raise ToolPermissionError(f"'{path}' is not a folder.")
    if os.name == "nt":
        _spawn(["explorer", str(path)])
    elif shutil.which("xdg-open"):
        _spawn(["xdg-open", str(path)])
    elif shutil.which("open"):
        _spawn(["open", str(path)])
    else:  # pragma: no cover
        raise ToolPermissionError("No file manager launcher is available on this host.")
    return {"summary": f"Opening the folder {path.name}.", "data": {"path": str(path)}}


DEV_ENVS = {
    "vscode": "vscode",
    "vs code": "vscode",
    "code": "vscode",
    "pycharm": "pycharm",
    "terminal": "terminal",
    "powershell": "powershell",
    "cmd": "cmd",
    "jupyter": "terminal",
}


def tool_launch_dev_env(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    which = str(args.get("env") or args.get("name") or "vscode").strip().lower()
    mapped = DEV_ENVS.get(which, which)
    return launch_app(mapped)


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="open_app",
            description="Open an installed desktop application by name (chrome, notepad, vscode, calculator, ...).",
            handler=tool_open_app,
            params={"app": "string"},
            category="apps",
            read_only=False,
        ),
        ToolSpec(
            name="close_app",
            description="Close a running desktop application.",
            handler=tool_close_app,
            params={"app": "string"},
            category="apps",
            read_only=False,
            dangerous=True,
            confirm_reason="Closing an application can discard unsaved work.",
        ),
        ToolSpec(
            name="open_url",
            description="Open a website in the default browser.",
            handler=tool_open_url,
            params={"url": "string"},
            category="apps",
            read_only=False,
        ),
        ToolSpec(
            name="open_folder",
            description="Open a folder in File Explorer (must be inside an authorised root).",
            handler=tool_open_folder,
            params={"path": "string"},
            category="apps",
            read_only=False,
        ),
        ToolSpec(
            name="launch_dev_env",
            description="Launch a development environment such as VS Code, PyCharm or a terminal.",
            handler=tool_launch_dev_env,
            params={"env": "string"},
            category="apps",
            read_only=False,
        ),
    ]
