from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QLabel, QMessageBox, QVBoxLayout, QWidget

from src.storage.repository import Repository


class FiltersTab(QWidget):
    settings_changed = Signal()

    def __init__(self, repository: Repository) -> None:
        super().__init__()
        self.repository = repository

        self.max_spread = QDoubleSpinBox(self)
        self.max_spread.setRange(0.01, 100)
        self.max_spread.setDecimals(2)

        self.min_atr = QDoubleSpinBox(self)
        self.min_atr.setRange(0.0, 100)
        self.min_atr.setDecimals(3)

        self.max_atr = QDoubleSpinBox(self)
        self.max_atr.setRange(0.0, 100)
        self.max_atr.setDecimals(3)

        self.min_volume = QDoubleSpinBox(self)
        self.min_volume.setRange(0.0, 1_000_000_000)
        self.min_volume.setDecimals(2)

        form = QFormLayout()
        form.addRow("Максимальный спред (%)", self.max_spread)
        form.addRow("Минимальный ATR %", self.min_atr)
        form.addRow("Максимальный ATR %", self.max_atr)
        form.addRow("Минимальный объём свечи", self.min_volume)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Фильтры входа в позицию"))
        layout.addLayout(form)
        layout.addStretch()

        self._load_values()
        self._bind()

    def _load_values(self) -> None:
        self.max_spread.setValue(float(self.repository.get_setting("max_spread_pct") or 1.0))
        self.min_atr.setValue(float(self.repository.get_setting("min_atr_pct") or 0.05))
        self.max_atr.setValue(float(self.repository.get_setting("max_atr_pct") or 5.0))
        self.min_volume.setValue(float(self.repository.get_setting("min_candle_volume") or 0))

    def _bind(self) -> None:
        self.max_spread.valueChanged.connect(lambda v: self._save("max_spread_pct", f"{v:.2f}"))
        self.min_atr.valueChanged.connect(lambda v: self._save("min_atr_pct", f"{v:.3f}"))
        self.max_atr.valueChanged.connect(lambda v: self._save("max_atr_pct", f"{v:.3f}"))
        self.min_volume.valueChanged.connect(lambda v: self._save("min_candle_volume", f"{v:.2f}"))

    def _save(self, key: str, value: str) -> None:
        try:
            self.repository.set_setting(key, value)
            self.settings_changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить фильтр: {exc}")
