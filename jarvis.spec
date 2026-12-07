# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the JARVIS Windows desktop application.

Build with::

    pyinstaller --noconfirm jarvis.spec

Produces ``dist/JARVIS/JARVIS.exe`` (one-folder build, which starts fast and
lets PySide6/Qt load its plugins reliably) plus the bundled web interface.
``scripts/build_windows.ps1`` wraps this and then compiles the installer.
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()

# The holographic interface must ship as data; it is served by the API at /.
datas = [
    (str(ROOT / "jarvis" / "ui"), "jarvis/ui"),
    (str(ROOT / ".env.example"), "."),
]
datas += collect_data_files("certifi")

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "jarvis.server.app",
    "jarvis.server.api",
    "jarvis.server.ws",
    "jarvis.desktop.window",
]
hiddenimports += collect_submodules("jarvis.ai")
hiddenimports += collect_submodules("jarvis.automation")
hiddenimports += collect_submodules("jarvis.devices")
hiddenimports += collect_submodules("jarvis.voice")

# Optional GUI / OS integration modules are imported lazily and may be absent.
excludes = ["tkinter", "matplotlib", "pandas", "scipy", "tests"]

a = Analysis(
    [str(ROOT / "jarvis" / "desktop" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="JARVIS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="JARVIS",
)
