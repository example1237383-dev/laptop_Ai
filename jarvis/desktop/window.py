"""Native Windows desktop window for JARVIS.

The window is a frameless dark shell that hosts the holographic interface in a
``QWebEngineView``. It provides what a browser tab cannot:

* a real application window / taskbar identity (packaged by PyInstaller),
* a system-tray menu with show/hide, mute and emergency stop,
* global-ish shortcuts (``Ctrl+Shift+J`` to toggle, ``Esc`` to hide, ``F11``
  for full screen),
* clean shutdown of the embedded server thread.

If PySide6 or Qt WebEngine is not installed the function falls back to the
default browser so the assistant is never unusable.
"""
from __future__ import annotations

import json
import sys
import threading
import urllib.request
from typing import Callable, Optional

WINDOW_TITLE = "J.A.R.V.I.S"
ACCENT = "#3fd0ff"


def shell_available() -> bool:
    """True when the PySide6 shell (including Qt WebEngine) can be imported."""
    try:
        import PySide6  # noqa: F401
        from PySide6 import QtWebEngineWidgets  # noqa: F401
    except Exception:
        return False
    return True


def _post(base_url: str, path: str, payload: dict | None = None) -> dict:
    """Small helper so tray actions do not need a second HTTP dependency."""
    data = json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except Exception as exc:  # pragma: no cover - depends on live server
        return {"error": str(exc)}


def _make_icon():
    """Draw the arc-reactor style icon in code (no external asset needed)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(ACCENT), 3))
    painter.drawEllipse(QRectF(10, 10, 44, 44))
    painter.setPen(QPen(QColor(ACCENT).darker(115), 2))
    painter.drawEllipse(QRectF(20, 20, 24, 24))
    painter.setBrush(QColor(ACCENT))
    painter.drawEllipse(QPointF(32, 32), 5, 5)
    painter.end()
    return QIcon(pixmap)


def launch(url: str = "http://127.0.0.1:8000", on_close: Optional[callable] = None) -> int:
    """Open the JARVIS window and block until it is closed.

    ``on_close`` runs when the window closes (used by ``python -m jarvis
    --desktop`` to stop the embedded server).
    """
    if not shell_available():
        print("PySide6/QtWebEngine not installed - opening the browser interface instead.")
        import webbrowser

        webbrowser.open(url)
        return 0

    from PySide6.QtCore import QSize, QTimer, Qt, QUrl
    from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence, QShortcut
    from PySide6.QtWebEngineCore import QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QSystemTrayIcon

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(WINDOW_TITLE)
    app.setApplicationDisplayName(WINDOW_TITLE)
    app.setQuitOnLastWindowClosed(True)

    profile = QWebEngineProfile.defaultProfile()
    profile.setHttpCacheType(QWebEngineProfile.NoCache)
    profile.setPersistentCookiesPolicy(QWebEngineProfile.NoPersistentCookies)

    class JarvisWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(WINDOW_TITLE)
            self.setMinimumSize(QSize(1024, 700))
            self.resize(1280, 820)
            self.setStyleSheet("QMainWindow{background:#04070f;}")

            self.view = QWebEngineView(self)
            self.view.setUrl(QUrl(url))
            self.view.setStyleSheet("background:#04070f;")
            self.setCentralWidget(self.view)

            self._build_tray()
            self._build_shortcuts()
            self._centre()

        # ------------------------------------------------------------ layout
        def _centre(self) -> None:
            screen = QGuiApplication.primaryScreen()
            if not screen:
                return
            geometry = screen.availableGeometry()
            frame = self.frameGeometry()
            frame.moveCenter(geometry.center())
            self.move(frame.topLeft())

        def _build_shortcuts(self) -> None:
            QShortcut(QKeySequence("Esc"), self, activated=self.hide)
            QShortcut(QKeySequence("F11"), self, activated=self._toggle_full)
            QShortcut(QKeySequence("Ctrl+Shift+J"), self, activated=self._toggle)

        def _toggle_full(self) -> None:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()

        def _toggle(self) -> None:
            self.hide() if self.isVisible() else (self.show(), self.raise_(), self.activateWindow())

        # -------------------------------------------------------------- tray
        def _build_tray(self) -> None:
            self.tray = QSystemTrayIcon(_make_icon(), self)
            self.tray.setToolTip(f"{WINDOW_TITLE} - online assistant")
            menu = QMenu()

            show = QAction("Show JARVIS", self)
            show.triggered.connect(lambda: (self.show(), self.raise_(), self.activateWindow()))
            menu.addAction(show)

            mute = QAction("Mute microphone", self)
            mute.triggered.connect(lambda: _post(url, "/api/voice/mute", {"muted": True}))
            menu.addAction(mute)

            stop_voice = QAction("Stop speaking", self)
            stop_voice.triggered.connect(lambda: _post(url, "/api/voice/stop"))
            menu.addAction(stop_voice)

            menu.addSeparator()

            estop = QAction("EMERGENCY STOP", self)
            estop.triggered.connect(lambda: _post(url, "/api/emergency-stop", {"enabled": True}))
            menu.addAction(estop)

            menu.addSeparator()

            quit_action = QAction("Quit", self)
            quit_action.triggered.connect(self.close)
            menu.addAction(quit_action)

            self.tray.setContextMenu(menu)
            self.tray.activated.connect(
                lambda reason: self._toggle()
                if reason == QSystemTrayIcon.Trigger
                else None
            )
            self.tray.show()

        # ------------------------------------------------------------ events
        def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
            try:
                self.tray.hide()
            except Exception:
                pass
            super().closeEvent(event)
            if on_close:
                on_close()

    window = JarvisWindow()
    window.show()

    # Close the splash-free startup by focusing the chat input once loaded.
    QTimer.singleShot(1500, lambda: window.view.page().runJavaScript(
        "document.querySelector('textarea,input[type=text]')?.focus?.()"
    ))
    return int(app.exec())


def run_in_thread(url: str) -> threading.Thread:
    """Start the shell in a daemon thread (used by headless-friendly launchers)."""
    thread = threading.Thread(target=launch, args=(url,), daemon=True, name="jarvis-shell")
    thread.start()
    return thread
