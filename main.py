"""Entry point: python main.py"""
import logging
import sys

from PySide6.QtWidgets import QApplication

from config.settings import LOG_DIR
from gui.main_window import MainWindow
from gui.theme import APP_STYLESHEET


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(LOG_DIR / "workstation.log", encoding="utf-8"), logging.StreamHandler()],
    )


def main() -> int:
    setup_logging()
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_STYLESHEET)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
