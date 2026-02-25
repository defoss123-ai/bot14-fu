from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)


class PairSettingsDialog(QDialog):
    def __init__(self, base_config: dict, current_config: dict | None, autostart: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки пары")
        cfg = dict(base_config)
        if current_config:
            cfg.update(current_config)

        self.entry_tf = QComboBox(self)
        self.entry_tf.addItems(["1m", "3m", "5m"])
        self.context_tf = QComboBox(self)
        self.context_tf.addItems(["15m", "1h"])
        self.strategy = QComboBox(self)
        self.strategy.addItems(["Trend Pullback", "Range BB+RSI"])
        self.direction = QComboBox(self)
        self.direction.addItems(["LONG", "SHORT", "BOTH"])

        self.leverage = QSpinBox(self)
        self.leverage.setRange(1, 125)
        self.margin_usdt = QDoubleSpinBox(self)
        self.margin_usdt.setRange(1, 100000)
        self.margin_usdt.setDecimals(2)
        self.tp_margin = QDoubleSpinBox(self)
        self.tp_margin.setRange(0.1, 100)
        self.tp_margin.setDecimals(2)
        self.sl_margin = QDoubleSpinBox(self)
        self.sl_margin.setRange(0.1, 100)
        self.sl_margin.setDecimals(2)
        self.be_enabled = QCheckBox("Включить", self)
        self.be_trigger = QDoubleSpinBox(self)
        self.be_trigger.setRange(0.1, 100)
        self.be_trigger.setDecimals(2)

        self.max_spread = QDoubleSpinBox(self)
        self.max_spread.setRange(0, 100)
        self.max_spread.setDecimals(3)
        self.min_atr = QDoubleSpinBox(self)
        self.min_atr.setRange(0, 100)
        self.min_atr.setDecimals(3)
        self.max_atr = QDoubleSpinBox(self)
        self.max_atr.setRange(0, 100)
        self.max_atr.setDecimals(3)
        self.min_vol = QDoubleSpinBox(self)
        self.min_vol.setRange(0, 1_000_000_000)
        self.min_vol.setDecimals(2)

        self.entry_order_type = QComboBox(self)
        self.entry_order_type.addItems(["market", "limit"])
        self.tp_order_type = QComboBox(self)
        self.tp_order_type.addItems(["limit", "market"])
        self.mode = QComboBox(self)
        self.mode.addItems(["DEFAULT", "PAPER", "LIVE"])
        self.autostart = QCheckBox("Автозапуск для пары", self)

        form = QFormLayout()
        form.addRow("Таймфрейм входа", self.entry_tf)
        form.addRow("Контекстный ТФ", self.context_tf)
        form.addRow("Стратегия", self.strategy)
        form.addRow("Направление", self.direction)
        form.addRow("Плечо", self.leverage)
        form.addRow("Маржа USDT", self.margin_usdt)
        form.addRow("TP от маржи (%)", self.tp_margin)
        form.addRow("SL от маржи (%)", self.sl_margin)
        form.addRow("Break-even", self.be_enabled)
        form.addRow("Break-even при прибыли (%)", self.be_trigger)
        form.addRow("Максимальный спред (%)", self.max_spread)
        form.addRow("Минимальный ATR %", self.min_atr)
        form.addRow("Максимальный ATR %", self.max_atr)
        form.addRow("Минимальный объём свечи", self.min_vol)
        form.addRow("Тип входа", self.entry_order_type)
        form.addRow("Тип TP", self.tp_order_type)
        form.addRow("Режим пары", self.mode)
        form.addRow("Автозапуск", self.autostart)

        save_btn = QPushButton("Сохранить", self)
        cancel_btn = QPushButton("Отмена", self)
        reset_btn = QPushButton("Сбросить к общим", self)
        save_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        reset_btn.clicked.connect(self._reset_requested)

        btns = QHBoxLayout()
        btns.addWidget(reset_btn)
        btns.addStretch()
        btns.addWidget(save_btn)
        btns.addWidget(cancel_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(btns)

        self._reset_to_global = False
        self._load(cfg, autostart)

    def _load(self, cfg: dict, autostart: bool) -> None:
        self.entry_tf.setCurrentText(str(cfg.get("timeframe_entry", "1m")))
        self.context_tf.setCurrentText(str(cfg.get("timeframe_context", "15m")))
        self.strategy.setCurrentText(str(cfg.get("strategy", "Trend Pullback")))
        self.direction.setCurrentText(str(cfg.get("direction", "BOTH")))
        self.leverage.setValue(int(cfg.get("leverage", 10)))
        self.margin_usdt.setValue(float(cfg.get("margin_usdt", 10)))
        self.tp_margin.setValue(float(cfg.get("tp_margin_pct", 5)))
        self.sl_margin.setValue(float(cfg.get("sl_margin_pct", 3)))
        self.be_enabled.setChecked(bool(cfg.get("break_even_enabled", True)))
        self.be_trigger.setValue(float(cfg.get("break_even_margin_pct", 2)))
        filters = cfg.get("filters", {})
        self.max_spread.setValue(float(filters.get("max_spread_pct", 0) or 0))
        self.min_atr.setValue(float(filters.get("min_atr_pct", 0) or 0))
        self.max_atr.setValue(float(filters.get("max_atr_pct", 0) or 0))
        self.min_vol.setValue(float(filters.get("min_candle_volume", 0) or 0))
        self.entry_order_type.setCurrentText(str(cfg.get("entry_order_type", "market")))
        self.tp_order_type.setCurrentText(str(cfg.get("tp_order_type", "limit")))
        self.mode.setCurrentText(str(cfg.get("paper_live_mode", "DEFAULT")))
        self.autostart.setChecked(autostart)

    def _reset_requested(self) -> None:
        self._reset_to_global = True
        QMessageBox.information(self, "Информация", "При сохранении будут очищены индивидуальные настройки пары.")

    def to_result(self) -> tuple[str | None, bool]:
        if self._reset_to_global:
            return None, self.autostart.isChecked()
        payload = {
            "timeframe_entry": self.entry_tf.currentText(),
            "timeframe_context": self.context_tf.currentText(),
            "strategy": self.strategy.currentText(),
            "direction": self.direction.currentText(),
            "leverage": self.leverage.value(),
            "margin_usdt": float(self.margin_usdt.value()),
            "tp_margin_pct": float(self.tp_margin.value()),
            "sl_margin_pct": float(self.sl_margin.value()),
            "break_even_enabled": self.be_enabled.isChecked(),
            "break_even_margin_pct": float(self.be_trigger.value()),
            "filters": {
                "max_spread_pct": float(self.max_spread.value()) if self.max_spread.value() > 0 else None,
                "min_atr_pct": float(self.min_atr.value()) if self.min_atr.value() > 0 else None,
                "max_atr_pct": float(self.max_atr.value()) if self.max_atr.value() > 0 else None,
                "min_candle_volume": float(self.min_vol.value()) if self.min_vol.value() > 0 else None,
            },
            "entry_order_type": self.entry_order_type.currentText(),
            "tp_order_type": self.tp_order_type.currentText(),
            "paper_live_mode": self.mode.currentText(),
        }
        return json.dumps(payload, ensure_ascii=False), self.autostart.isChecked()
