from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.storage.repository import Repository


class StrategyTab(QWidget):
    settings_changed = Signal()
    live_mode_requested = Signal()
    live_autostart_requested = Signal()

    def __init__(self, repository: Repository) -> None:
        super().__init__()
        self.repository = repository

        self.paper_radio = QRadioButton("Paper")
        self.live_radio = QRadioButton("Live")

        mode_group = QGroupBox("Режим")
        mode_layout = QHBoxLayout(mode_group)
        mode_layout.addWidget(self.paper_radio)
        mode_layout.addWidget(self.live_radio)

        self.entry_tf = QComboBox(self)
        self.entry_tf.addItems(["1m", "3m", "5m"])
        self.context_tf = QComboBox(self)
        self.context_tf.addItems(["15m", "1h"])
        self.max_positions = QSpinBox(self)
        self.max_positions.setRange(1, 20)
        self.paper_enabled = QCheckBox("Включить", self)
        self.autostart_paper = QCheckBox("Разрешить автозапуск (PAPER)", self)
        self.autostart_live = QCheckBox("Разрешить автозапуск (LIVE)", self)
        self.leverage = QSpinBox(self)
        self.leverage.setRange(1, 125)
        self.margin_usdt = QDoubleSpinBox(self)
        self.margin_usdt.setRange(1, 100000)
        self.margin_usdt.setDecimals(2)
        self.tp_margin_pct = QDoubleSpinBox(self)
        self.tp_margin_pct.setRange(0.1, 100)
        self.tp_margin_pct.setDecimals(2)
        self.sl_margin_pct = QDoubleSpinBox(self)
        self.sl_margin_pct.setRange(0.1, 100)
        self.sl_margin_pct.setDecimals(2)
        self.break_even_enabled = QCheckBox("Включить", self)
        self.break_even_trigger = QDoubleSpinBox(self)
        self.break_even_trigger.setRange(0.1, 100)
        self.break_even_trigger.setDecimals(2)
        self.direction = QComboBox(self)
        self.direction.addItems(["LONG only", "SHORT only", "BOTH"])
        self.strategy_name = QComboBox(self)
        self.strategy_name.addItems(["Trend Pullback", "Range BB+RSI"])

        form = QFormLayout()
        form.addRow("Таймфрейм входа", self.entry_tf)
        form.addRow("Контекстный ТФ", self.context_tf)
        form.addRow("Максимум позиций одновременно", self.max_positions)
        form.addRow("Режим paper trading", self.paper_enabled)
        form.addRow("Автозапуск PAPER", self.autostart_paper)
        form.addRow("Автозапуск LIVE", self.autostart_live)
        form.addRow("Плечо", self.leverage)
        form.addRow("Размер маржи USDT", self.margin_usdt)
        form.addRow("TP от маржи (%)", self.tp_margin_pct)
        form.addRow("SL от маржи (%)", self.sl_margin_pct)
        form.addRow("Break-even включить", self.break_even_enabled)
        form.addRow("Break-even при прибыли (%)", self.break_even_trigger)
        form.addRow("Направление", self.direction)
        form.addRow("Выбор стратегии", self.strategy_name)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Настройки стратегии и риск-параметры"))
        layout.addWidget(mode_group)
        layout.addLayout(form)
        layout.addStretch()

        self._load_values()
        self._bind_events()

    def _load_values(self) -> None:
        mode = self.repository.get_setting("trading_mode") or "PAPER"
        self.paper_radio.setChecked(mode != "LIVE")
        self.live_radio.setChecked(mode == "LIVE")
        self.entry_tf.setCurrentText(self.repository.get_setting("entry_timeframe") or "1m")
        self.context_tf.setCurrentText(self.repository.get_setting("context_timeframe") or "15m")
        self.max_positions.setValue(self.repository.get_setting_int("max_concurrent_positions", 2))
        self.paper_enabled.setChecked(self.repository.get_setting_bool("paper_trading_enabled", True))
        self.autostart_paper.setChecked(self.repository.get_setting_bool("autostart_paper_enabled", False))
        self.autostart_live.setChecked(self.repository.get_setting_bool("autostart_live_enabled", False))
        self.leverage.setValue(self.repository.get_setting_int("leverage", 10))
        self.margin_usdt.setValue(self.repository.get_setting_float("margin_usdt", 10))
        self.tp_margin_pct.setValue(self.repository.get_setting_float("tp_margin_pct", 5))
        self.sl_margin_pct.setValue(self.repository.get_setting_float("sl_margin_pct", 3))
        self.break_even_enabled.setChecked(self.repository.get_setting_bool("break_even_enabled", True))
        self.break_even_trigger.setValue(self.repository.get_setting_float("break_even_trigger_pct", 2))
        direction = self.repository.get_setting("direction") or "BOTH"
        self.direction.setCurrentText({"LONG_ONLY": "LONG only", "SHORT_ONLY": "SHORT only"}.get(direction, "BOTH"))
        self.strategy_name.setCurrentText(self.repository.get_setting("strategy_name") or "Trend Pullback")

    def _bind_events(self) -> None:
        self.paper_radio.toggled.connect(self._on_mode_changed)
        self.live_radio.toggled.connect(self._on_mode_changed)
        self.entry_tf.currentTextChanged.connect(lambda v: self._save("entry_timeframe", v))
        self.context_tf.currentTextChanged.connect(lambda v: self._save("context_timeframe", v))
        self.max_positions.valueChanged.connect(lambda v: self._save("max_concurrent_positions", str(v)))
        self.paper_enabled.toggled.connect(lambda v: self._save("paper_trading_enabled", "true" if v else "false"))
        self.autostart_paper.toggled.connect(lambda v: self._save("autostart_paper_enabled", "true" if v else "false"))
        self.autostart_live.toggled.connect(self._on_live_autostart_toggled)
        self.leverage.valueChanged.connect(lambda v: self._save("leverage", str(v)))
        self.margin_usdt.valueChanged.connect(lambda v: self._save("margin_usdt", f"{v:.2f}"))
        self.tp_margin_pct.valueChanged.connect(lambda v: self._save("tp_margin_pct", f"{v:.2f}"))
        self.sl_margin_pct.valueChanged.connect(lambda v: self._save("sl_margin_pct", f"{v:.2f}"))
        self.break_even_enabled.toggled.connect(lambda v: self._save("break_even_enabled", "true" if v else "false"))
        self.break_even_trigger.valueChanged.connect(lambda v: self._save("break_even_trigger_pct", f"{v:.2f}"))
        self.direction.currentTextChanged.connect(self._save_direction)
        self.strategy_name.currentTextChanged.connect(lambda v: self._save("strategy_name", v))

    def _on_mode_changed(self) -> None:
        if self.live_radio.isChecked():
            self.live_mode_requested.emit()
        else:
            self._save("trading_mode", "PAPER")

    def force_paper_mode(self) -> None:
        self.paper_radio.setChecked(True)
        self._save("trading_mode", "PAPER")

    def set_live_mode_confirmed(self) -> None:
        self.live_radio.setChecked(True)
        self._save("trading_mode", "LIVE")

    def _save_direction(self, value: str) -> None:
        mapping = {"LONG only": "LONG_ONLY", "SHORT only": "SHORT_ONLY", "BOTH": "BOTH"}
        self._save("direction", mapping[value])


    def _on_live_autostart_toggled(self, enabled: bool) -> None:
        if enabled:
            self.live_autostart_requested.emit()
        else:
            self._save("autostart_live_enabled", "false")

    def set_live_autostart_confirmed(self) -> None:
        self.autostart_live.setChecked(True)
        self._save("autostart_live_enabled", "true")

    def force_live_autostart_off(self) -> None:
        self.autostart_live.setChecked(False)
        self._save("autostart_live_enabled", "false")
    def _save(self, key: str, value: str) -> None:
        try:
            self.repository.set_setting(key, value)
            self.settings_changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить настройки: {exc}")
