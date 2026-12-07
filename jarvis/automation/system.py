"""System monitoring: CPU, memory, disk, battery, GPU and uptime.

Uses ``psutil`` for cross-platform metrics and ``nvidia-smi`` when present, so
the numbers shown in the UI are real readings from the host.
"""
from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

from ..security.permissions import ToolSpec

try:  # psutil is a hard dependency but stay defensive for odd installs
    import psutil
except Exception:  # pragma: no cover
    psutil = None  # type: ignore


def _gpu_info() -> List[Dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run(
            [
                exe,
                "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
        )
        gpus: List[Dict[str, Any]] = []
        for line in (out.stdout or "").strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 4:
                continue
            gpus.append(
                {
                    "name": parts[0],
                    "vram_total_mb": _int(parts[1]),
                    "vram_used_mb": _int(parts[2]),
                    "utilization_percent": _int(parts[3]),
                    "temperature_c": _int(parts[4]) if len(parts) > 4 else None,
                }
            )
        return gpus
    except Exception:
        return []


def _int(value: str) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def snapshot() -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "hostname": platform.node(),
    }
    if psutil is None:  # pragma: no cover
        data["error"] = "psutil is not installed"
        return data
    data["cpu_percent"] = psutil.cpu_percent(interval=0.15)
    data["cpu_count"] = psutil.cpu_count(logical=True)
    data["cpu_freq_mhz"] = round(psutil.cpu_freq().current) if psutil.cpu_freq() else None
    vm = psutil.virtual_memory()
    data["memory"] = {
        "total_gb": round(vm.total / 1024 ** 3, 2),
        "used_gb": round(vm.used / 1024 ** 3, 2),
        "available_gb": round(vm.available / 1024 ** 3, 2),
        "percent": vm.percent,
    }
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        disks.append(
            {
                "device": part.device,
                "mount": part.mountpoint,
                "total_gb": round(usage.total / 1024 ** 3, 2),
                "used_gb": round(usage.used / 1024 ** 3, 2),
                "free_gb": round(usage.free / 1024 ** 3, 2),
                "percent": usage.percent,
            }
        )
    data["disks"] = disks
    battery: Optional[Dict[str, Any]] = None
    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            battery = {
                "percent": round(bat.percent),
                "plugged": bool(bat.power_plugged),
                "seconds_left": bat.secsleft if bat.secsleft and bat.secsleft > 0 else None,
            }
    except Exception:
        battery = None
    data["battery"] = battery
    data["gpus"] = _gpu_info()
    data["boot_time"] = psutil.boot_time()
    data["uptime_hours"] = round((time.time() - psutil.boot_time()) / 3600, 1)
    return data


def internet_online(timeout: float = 1.5) -> bool:
    """Cheap reachability probe used by the dashboard and the AI router."""
    import socket as _socket

    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with _socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def collect_stats() -> Dict[str, Any]:
    """Snapshot used by ``/api/status`` and ``/api/system``."""
    data = snapshot()
    data["internet"] = internet_online()
    return data


def _summary(data: Dict[str, Any]) -> str:
    parts = [f"CPU at {data.get('cpu_percent', 0)}%"]
    mem = data.get("memory") or {}
    if mem:
        parts.append(f"memory {mem.get('percent')}% used ({mem.get('used_gb')} GB of {mem.get('total_gb')} GB)")
    disks = data.get("disks") or []
    if disks:
        primary = disks[0]
        parts.append(f"disk {primary['mount']} {primary['percent']}% used ({primary['free_gb']} GB free)")
    battery = data.get("battery")
    if battery:
        state = "charging" if battery.get("plugged") else "on battery"
        parts.append(f"battery {battery.get('percent')}% ({state})")
    gpus = data.get("gpus") or []
    if gpus:
        gpu = gpus[0]
        parts.append(f"{gpu['name']} at {gpu.get('utilization_percent')}% with {gpu.get('vram_used_mb')} MB VRAM in use")
    return ", ".join(parts) + "."


def tool_system_stats(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    data = snapshot()
    return {"summary": _summary(data), "data": data}


def tool_battery(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    data = snapshot()
    battery = data.get("battery")
    if not battery:
        return {
            "summary": "This machine does not report a battery, so there is nothing to read.",
            "data": {"battery": None},
            "status": "ok",
        }
    state = "charging" if battery.get("plugged") else "discharging"
    return {
        "summary": f"Battery is at {battery['percent']}% and {state}.",
        "data": {"battery": battery},
    }


def tool_storage(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    data = snapshot()
    disks = data.get("disks") or []
    if not disks:
        return {"summary": "No mounted disks were reported.", "data": {"disks": []}}
    pieces = [f"{d['mount']} has {d['free_gb']} GB free of {d['total_gb']} GB" for d in disks]
    return {"summary": "Storage: " + "; ".join(pieces) + ".", "data": {"disks": disks}}


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="system_stats",
            description="Read live CPU, RAM, disk, battery and GPU usage of this computer.",
            handler=tool_system_stats,
            params={},
            category="system",
            read_only=True,
        ),
        ToolSpec(
            name="battery_status",
            description="Read battery percentage and charging state.",
            handler=tool_battery,
            params={},
            category="system",
            read_only=True,
        ),
        ToolSpec(
            name="storage_status",
            description="Read free and total space for every mounted disk.",
            handler=tool_storage,
            params={},
            category="system",
            read_only=True,
        ),
    ]
