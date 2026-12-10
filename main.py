"""LocForge — professional game localization environment.

Entry point: creates the Qt application, the WebEngine window and the
QWebChannel bridge. All application logic lives in ``core``; all UI in
``ui``; this file only wires them together.
"""

import os
import sys

# --- Rendering stability + performance (MUST be set before Qt imports) ---
# On some Windows GPU drivers DirectComposition makes the QtWebEngine view
# flicker / go blank. We disable DirectComposition (the flicker source) while
# KEEPING GPU acceleration so the UI stays fast; big gradients/shadows remain
# cheap and scrolling stays smooth.
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    # DirectComposition is the flicker source on some Windows GPU drivers;
    # disabling it keeps GPU acceleration (fast) while staying stable.
    # CalculateNativeWinOcclusion can blank the page when the window is covered.
    "--disable-direct-composition --disable-features=CalculateNativeWinOcclusion",
)

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QIcon, QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from bridge.ui_bridge import LocForgeBridge
from core.utils.logger import get_logger, setup_logging
from core.utils.paths import project_root

logger = get_logger("locforge.main")

APP_TITLE = "LocForge | محیط حرفه‌ای بومی‌سازی بازی"


class LocForgeWindow(QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1280, 820)
        self.setMinimumSize(980, 640)

        # LF-BUG-017: ui/icon.svg never existed, so the window silently had
        # no icon. Use the first icon asset that actually ships.
        for candidate in (
            project_root() / "ui" / "icon.svg",
            project_root() / "ui" / "assets" / "icon.ico",
            project_root() / "ui" / "assets" / "logo.png",
        ):
            if candidate.exists():
                self.setWindowIcon(QIcon(str(candidate)))
                break

        self.browser = QWebEngineView()
        self.setCentralWidget(self.browser)

        # Local file access + persistent storage flags.
        settings = self.browser.settings()
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        # Direct (non-animated) scrolling feels more stable and prevents
        # repaint storms inside long lists.
        settings.setAttribute(QWebEngineSettings.ScrollAnimatorEnabled, False)

        self.channel = QWebChannel()
        self.bridge = LocForgeBridge(self)
        self.channel.registerObject("bridge", self.bridge)
        self.browser.page().setWebChannel(self.channel)

        html_path = project_root() / "ui" / "index.html"
        self.browser.load(QUrl.fromLocalFile(str(html_path.resolve())))

        self._build_menu()

    def _build_menu(self):
        menu = self.menuBar().addMenu("&File")
        save_project = QAction("ذخیره پروژه", self)
        save_project.setShortcut(QKeySequence.Save)
        save_project.triggered.connect(lambda: self._menu_save())
        menu.addAction(save_project)

        open_project = QAction("باز کردن پروژه...", self)
        open_project.setShortcut(QKeySequence.Open)
        open_project.triggered.connect(lambda: self._menu_open())
        menu.addAction(open_project)

        menu.addSeparator()
        exit_action = QAction("خروج", self)
        exit_action.setShortcut(QKeySequence.Quit)
        exit_action.triggered.connect(self.close)
        menu.addAction(exit_action)

    def _menu_save(self):
        """Menu «ذخیره پروژه» — routes to the workspace when one is open."""
        try:
            if self.bridge.app.ws_path:
                result = self.bridge.ws_save()
                if result and '"success": false' in result:
                    logger.error(f"Native menu save failed: {result}")
            else:
                result = self.bridge.save_project_current()
                if result and '"success": false' in result:
                    logger.error(f"Native menu save failed: {result}")
        except Exception as error:  # noqa: BLE001
            # §7.5: silent failures hide data-loss risk; at least log them.
            logger.error(f"Native menu save failed: {error}")

    def _menu_open(self):
        """Menu «باز کردن پروژه» — native dialog, then open as workspace.

        LF-BUG-029: the bridge now emits ``workspaceChanged`` with the full
        state payload, and the JS side applies it — so the UI, JS state and
        the core always agree on which project/file is open.
        """
        try:
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getOpenFileName(
                self,
                "باز کردن پروژه LocForge",
                "",
                "LocForge Project (project.json *.locforge.json);;All Files (*)",
            )
            if not path:
                return
            result = self.bridge.ws_open_project(path)
            if result and '"success": false' in result:
                logger.error(f"Native menu open failed: {result}")
        except Exception as error:  # noqa: BLE001
            logger.error(f"Native menu open failed: {error}")

    def closeEvent(self, event):
        try:
            self.bridge.shutdown()
        except Exception:  # noqa: BLE001
            pass
        super().closeEvent(event)


def main():
    setup_logging()
    logger.info("LocForge starting...")

    # QtWebEngine needs these before QApplication on some setups.
    sys.argv += ["--disable-gpu-sandbox"] if "--disable-gpu-sandbox" not in sys.argv else []

    QApplication.setApplicationName("LocForge")
    QApplication.setOrganizationName("LocForge")
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft)

    window = LocForgeWindow()
    window.show()

    logger.info("LocForge window shown.")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
