from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from src.core.engine import TradingEngine
from src.core.services import init_storage
from src.gui.main_window import MainWindow
from src.utils.logger import setup_logging

LOGGER = logging.getLogger(__name__)


def main() -> int:
    app = QApplication(sys.argv)

    qt_log_handler = setup_logging()
    repository = init_storage()
    engine = TradingEngine(repository)

    window = MainWindow(repository, engine, qt_log_handler)
    window.show()

    def _shutdown() -> None:
        engine.stop()
        LOGGER.info("Приложение корректно завершено")

    engine.start()
    app.aboutToQuit.connect(_shutdown)
    LOGGER.info("Приложение запущено")
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
