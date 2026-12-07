"""Media playback, system volume and screenshots.

Windows uses Core Audio (pycaw) and virtual media keys; screenshots use
Pillow's ImageGrab. Every function reports a clear dependency message when the
optional library or the platform API is missing instead of pretending it worked.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import datetime
from typing import Any, Dict, List

from ..paths import screenshots_dir
from ..security.permissions import ToolPermissionError, ToolSpec

VK_MEDIA = {
    "play_pause": 0xB3,
    "play": 0xB3,
    "pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "prev": 0xB1,
    "stop": 0xB2,
    "mute": 0xAD,
    "volume_up": 0xAF,
    "volume_down": 0xAE,
}


def _press_media_key(vk: int, times: int = 1) -> None:
    import ctypes

    for _ in range(max(1, times)):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.03)


def tool_media_control(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    action = str(args.get("action") or "play_pause").strip().lower().replace(" ", "_")
    if action not in VK_MEDIA:
        raise ToolPermissionError(f"Unsupported media action '{action}'.")
    if os.name != "nt":
        return {
            "status": "error",
            "summary": "Media key control needs Windows 11; this host is " + os.name + ".",
            "data": {"action": action},
        }
    _press_media_key(VK_MEDIA[action])
    pretty = action.replace("_", " ")
    return {"summary": f"Media {pretty} sent to the active player.", "data": {"action": action}}


def tool_set_volume(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    level = args.get("level")
    if level is None:
        raise ToolPermissionError("Give me a volume level between 0 and 100.")
    try:
        level = max(0, min(int(float(level)), 100))
    except (TypeError, ValueError):
        raise ToolPermissionError("Volume must be a number between 0 and 100.")
    if os.name != "nt":
        return {
            "status": "error",
            "summary": "Setting the master volume uses the Windows Core Audio API; this host is " + os.name + ".",
            "data": {"level": level},
        }
    try:
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    except ImportError:
        return {
            "status": "error",
            "summary": (
                "Volume control needs pycaw and comtypes. Run: pip install -r requirements-desktop.txt "
                "(or: pip install pycaw comtypes)."
            ),
            "data": {"level": level},
        }
    devices = AudioUtilities.GetSpeakers()
    interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    volume = cast(interface, POINTER(IAudioEndpointVolume))
    volume.SetMasterVolumeLevelScalar(level / 100.0, None)
    return {"summary": f"System volume set to {level}%.", "data": {"level": level}}


def tool_screenshot(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = screenshots_dir() / f"jarvis-{stamp}.png"
    captured = False
    method = ""
    try:
        from PIL import ImageGrab

        image = ImageGrab.grab()
        image.save(target)
        captured, method = True, "Pillow ImageGrab"
    except Exception:
        captured = False
    if not captured and shutil.which("gnome-screenshot"):
        subprocess.run(["gnome-screenshot", "-f", str(target)], check=False, timeout=15)
        captured, method = target.exists(), "gnome-screenshot"
    if not captured and shutil.which("scrot"):
        subprocess.run(["scrot", str(target)], check=False, timeout=15)
        captured, method = target.exists(), "scrot"
    if not captured:
        return {
            "status": "error",
            "summary": (
                "I could not capture the screen. On Windows install Pillow (pip install pillow); "
                "on Linux a screenshot helper such as scrot or gnome-screenshot is required."
            ),
            "data": {},
        }
    return {
        "summary": f"Screenshot saved as {target.name}.",
        "data": {"path": str(target), "method": method, "bytes": target.stat().st_size},
    }


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="media_control",
            description="Control media playback: play_pause, next, previous, stop, mute, volume_up, volume_down.",
            handler=tool_media_control,
            params={"action": "string"},
            category="media",
            read_only=False,
        ),
        ToolSpec(
            name="set_volume",
            description="Set the system master volume to a percentage (0-100).",
            handler=tool_set_volume,
            params={"level": "int"},
            category="media",
            read_only=False,
        ),
        ToolSpec(
            name="screenshot",
            description="Capture the screen and save it locally (asks for permission first).",
            handler=tool_screenshot,
            params={},
            category="media",
            read_only=False,
            dangerous=True,
            confirm_reason="A screenshot captures everything visible on your screen.",
        ),
    ]
