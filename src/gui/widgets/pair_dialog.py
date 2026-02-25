from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)


class PairDialog(QDialog):
    EXCHANGES = ["BINANCE", "BYBIT", "MEXC", "HTX"]

    def __init__(self, credentials_checker: Callable[[str], bool], parent=None) -> None:
        super().__init__(parent)
        self._credentials_checker = credentials_checker
        self.setWindowTitle("Добавить пару")

        self.exchange_box = QComboBox(self)
        self.exchange_box.addItems(self.EXCHANGES)
        self.exchange_box.currentTextChanged.connect(self._update_warning)

        self.symbol_edit = QLineEdit(self)
        self.symbol_edit.setPlaceholderText("BTC/USDT")

        self.warning_label = QLabel(self)

        form_layout = QFormLayout()
        form_layout.addRow("Биржа", self.exchange_box)
        form_layout.addRow("Пара", self.symbol_edit)

        self.save_button = QPushButton("Сохранить", self)
        self.cancel_button = QPushButton("Отмена", self)

        self.save_button.clicked.connect(self._on_save)
        self.cancel_button.clicked.connect(self.reject)

        buttons_layout = QHBoxLayout()
        buttons_layout.addStretch()
        buttons_layout.addWidget(self.save_button)
        buttons_layout.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addLayout(form_layout)
        layout.addWidget(self.warning_label)
        layout.addLayout(buttons_layout)

        self._update_warning(self.exchange_box.currentText())

    def _update_warning(self, exchange: str) -> None:
        if self._credentials_checker(exchange):
            self.warning_label.setText("✅ API ключи сохранены")
        else:
            self.warning_label.setText("⚠ Нет API ключей для этой биржи")

    def _on_save(self) -> None:
        if not self.symbol.strip():
            QMessageBox.warning(self, "Ошибка", "Поле 'Пара' не должно быть пустым.")
            return
        self.accept()

    @property
    def exchange(self) -> str:
        return self.exchange_box.currentText()

    @property
    def symbol(self) -> str:
        return self.symbol_edit.text().strip().upper()
