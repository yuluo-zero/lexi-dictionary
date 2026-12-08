# -*- coding: utf-8 -*-
"""Entry point for 划词词典."""
from __future__ import annotations

import ctypes
import hashlib
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QLocale, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from app import config


def setup_logging():
    config.ensure_dirs()
    handlers = [
        RotatingFileHandler(
            os.path.join(config.LOG_DIR, "app.log"),
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def excepthook(exc_type, exc, tb):
    logging.error("uncaught", exc_info=(exc_type, exc, tb))
    sys.__excepthook__(exc_type, exc, tb)


def main() -> int:
    setup_logging()
    sys.excepthook = excepthook
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lexi.Dict.1")
    except Exception:
        pass

    QApplication.setApplicationName("划词词典")
    QApplication.setOrganizationName("Lexi")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(app.font())

    icon_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "app", "assets", "app.ico"
    )
    if os.path.exists(icon_path):
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(icon_path))

    # single instance -------------------------------------------------------
    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    user = os.environ.get("USERNAME", "user")
    name = "LexiDict-" + hashlib.md5(user.encode("utf-8")).hexdigest()[:10]
    probe = QLocalSocket()
    probe.connectToServer(name)
    if probe.waitForConnected(250):
        payload = b"show"
        if "--search" in sys.argv:
            try:
                query = sys.argv[sys.argv.index("--search") + 1]
                if query.strip():
                    payload = b"search:" + query.encode("utf-8")
            except (IndexError, ValueError):
                pass
        probe.write(payload)
        probe.waitForBytesWritten(250)
        probe.disconnectFromServer()
        return 0

    server = QLocalServer()
    QLocalServer.removeServer(name)
    if not server.listen(name):
        logging.warning("local server listen failed: %s", server.errorString())

    from app.application import Application

    autostart = "--autostart" in sys.argv
    startup_settings = config.load_settings()
    mode = startup_settings.get("autostart_mode")
    if not mode:
        mode = "window" if startup_settings.get("autostart_show_window", False) else "ball"
    start_hidden = autostart and mode != "window"
    application = Application(app, start_hidden=start_hidden)

    def _on_ipc_connection():
        sock = server.nextPendingConnection()
        if not sock:
            return
        if not sock.bytesAvailable():
            sock.waitForReadyRead(100)
        raw = bytes(sock.readAll()).decode("utf-8", "replace").strip()
        sock.disconnectFromServer()
        sock.deleteLater()
        if raw.startswith("search:"):
            application.lookup_word(raw[7:])
        else:
            application.show_window()

    server.newConnection.connect(_on_ipc_connection)

    if "--search" in sys.argv:
        try:
            query = sys.argv[sys.argv.index("--search") + 1]
            QTimer.singleShot(500, lambda: application.lookup_word(query))
        except (IndexError, ValueError):
            pass

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
