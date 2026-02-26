from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QMainWindow, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from src.core.engine import TradingEngine
from src.gui.tabs.api_tab import ApiTab
from src.gui.tabs.filters_tab import FiltersTab
from src.gui.tabs.logs_tab import LogsTab
from src.gui.tabs.pairs_tab import PairsTab
from src.gui.tabs.stats_tab import StatsTab
from src.gui.tabs.strategy_tab import StrategyTab
from src.storage.repository import Repository
from src.utils.qt_log_handler import QtLogHandler


class MainWindow(QMainWindow):
    def __init__(self, repository: Repository, engine: TradingEngine, qt_log_handler: QtLogHandler) -> None:
        super().__init__()
        self.repository = repository
        self.engine = engine

        self.setWindowTitle("Фьючерсный Скальп-Бот")
        self.resize(1260, 820)

        root = QWidget(self)
        root_layout = QVBoxLayout(root)

        self.mode_label = QLabel()
        self.health_label = QLabel()
        root_layout.addWidget(self.mode_label)
        root_layout.addWidget(self.health_label)

        tabs = QTabWidget(self)
        root_layout.addWidget(tabs)
        self.setCentralWidget(root)

        self.api_tab = ApiTab(repository)
        self.pairs_tab = PairsTab(repository, self.engine.close_position_manual, self.engine.restart)
        self.strategy_tab = StrategyTab(repository)
        self.filters_tab = FiltersTab(repository)
        self.stats_tab = StatsTab(repository)
        self.logs_tab = LogsTab()

        tabs.addTab(self.api_tab, "API")
        tabs.addTab(self.pairs_tab, "Пары")
        tabs.addTab(self.strategy_tab, "Настройки стратегии")
        tabs.addTab(self.filters_tab, "Фильтры")
        tabs.addTab(self.stats_tab, "Статистика")
        tabs.addTab(self.logs_tab, "Логи")

        self.strategy_tab.settings_changed.connect(self.pairs_tab.refresh_pairs_table)
        self.strategy_tab.settings_changed.connect(lambda: self._set_mode_label(self.repository.get_setting("trading_mode") or "PAPER"))
        self.filters_tab.settings_changed.connect(self.pairs_tab.refresh_pairs_table)
        self.strategy_tab.live_mode_requested.connect(self._confirm_live_mode)
        self.strategy_tab.live_autostart_requested.connect(self._confirm_live_autostart_enable)
        engine.pairs_updated.connect(self.pairs_tab.refresh_pairs_table)
        engine.stats_updated.connect(self.stats_tab.refresh)
        engine.mode_changed.connect(self._set_mode_label)
        qt_log_handler.emitter.log_signal.connect(self.logs_tab.append_log)

        self._set_mode_label(self.repository.get_setting("trading_mode") or "PAPER")
        QTimer.singleShot(400, self._startup_autostart)

        self._health_timer = QTimer(self)
        self._health_timer.setInterval(10000)
        self._health_timer.timeout.connect(self._update_health)
        self._health_timer.start()
        self._update_health()

    def _set_mode_label(self, mode: str) -> None:
        if mode == "LIVE":
            self.mode_label.setText("Режим: LIVE")
            self.mode_label.setStyleSheet("color:#b00020;font-weight:700;font-size:16px;")
        else:
            self.mode_label.setText("Режим: PAPER")
            self.mode_label.setStyleSheet("color:#1b8f3a;font-weight:700;font-size:16px;")

    def _update_health(self) -> None:
        health = self.engine.get_health_snapshot()
        exch = health["exchange_health"]
        last = health["last_update"].strftime("%Y-%m-%d %H:%M:%S") if health["last_update"] else "—"

        parts = [
            f"Активных пар: {health['active_pairs']}",
            f"В позиции: {health['in_position']}",
            f"BINANCE: {exch.get('BINANCE', 'WARN')}",
            f"BYBIT: {exch.get('BYBIT', 'WARN')}",
            f"MEXC: {exch.get('MEXC', 'WARN')}",
            f"HTX: {exch.get('HTX', 'WARN')}",
            f"Последнее обновление данных: {last}",
        ]
        self.health_label.setText(" | ".join(parts))

        if "ERROR" in exch.values():
            self.health_label.setStyleSheet("color:#b00020;font-weight:600;")
        elif "WARN" in exch.values():
            self.health_label.setStyleSheet("color:#b36b00;font-weight:600;")
        else:
            self.health_label.setStyleSheet("color:#1b8f3a;font-weight:600;")

    def _confirm_live_mode(self) -> None:
        answer = QMessageBox.question(
            self,
            "Подтверждение LIVE режима",
            "Вы включаете LIVE торговлю. Бот будет выставлять реальные ордера на бирже. Продолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.strategy_tab.set_live_mode_confirmed()
            self.engine.mode_changed.emit("LIVE")
        else:
            self.strategy_tab.force_paper_mode()
            self.engine.mode_changed.emit("PAPER")

    def _confirm_live_autostart_enable(self) -> None:
        answer = QMessageBox.question(
            self,
            "Подтверждение",
            "Разрешить автозапуск в LIVE режиме? Это может привести к автоматической реальной торговле.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.strategy_tab.set_live_autostart_confirmed()
        else:
            self.strategy_tab.force_live_autostart_off()

    def _startup_autostart(self) -> None:
        pairs = self.repository.list_autostart_pairs()
        if not pairs:
            return

        mode = self.repository.get_setting("trading_mode") or "PAPER"
        if mode == "LIVE":
            if not self.repository.get_setting_bool("autostart_live_enabled", False):
                return
            confirm = QMessageBox.question(
                self,
                "Автозапуск LIVE",
                "Включён автозапуск в LIVE режиме. Запустить пары автоматически?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return
        else:
            if not self.repository.get_setting_bool("autostart_paper_enabled", False):
                return

        for pair in pairs:
            self.repository.update_pair_status(pair.id, "RUNNING")
        self.pairs_tab.refresh_pairs_table()
