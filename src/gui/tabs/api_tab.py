from __future__ import annotations

import logging
from dataclasses import dataclass

import ccxt
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.core.security import CredentialCipher, DecryptionError, SecretKeyError
from src.storage.repository import Repository

LOGGER = logging.getLogger(__name__)
EXCHANGES = ["BINANCE", "BYBIT", "MEXC", "HTX"]


@dataclass
class ExchangeCredentials:
    api_key: str
    api_secret: str
    password: str


class ConnectionWorkerSignals(QObject):
    success = Signal(str, str)
    error = Signal(str, str)


class ConnectionWorker(QRunnable):
    def __init__(self, exchange: str, credentials: ExchangeCredentials) -> None:
        super().__init__()
        self.exchange = exchange
        self.credentials = credentials
        self.signals = ConnectionWorkerSignals()

    def run(self) -> None:
        try:
            result = self._test_connection()
            self.signals.success.emit(self.exchange, result)
        except Exception as exc:
            self.signals.error.emit(self.exchange, f"Ошибка подключения: {exc}")

    def _test_connection(self) -> str:
        exchange_name = self.exchange.lower()
        exchange_class = getattr(ccxt, exchange_name)

        config: dict[str, object] = {
            "apiKey": self.credentials.api_key,
            "secret": self.credentials.api_secret,
            "enableRateLimit": True,
        }
        if self.credentials.password:
            config["password"] = self.credentials.password

        method = "fetch_balance"
        if self.exchange == "BINANCE":
            config["options"] = {"defaultType": "future"}
            method = "fetch_balance(defaultType=future)"
        elif self.exchange == "BYBIT":
            config["options"] = {"defaultType": "swap"}
            method = "fetch_balance(defaultType=swap)"

        client = exchange_class(config)
        LOGGER.info("Проверка API-подключения для %s методом %s", self.exchange, method)

        balance = client.fetch_balance()
        usdt = None
        total = balance.get("total") if isinstance(balance, dict) else None
        if isinstance(total, dict):
            usdt = total.get("USDT")

        if usdt is not None:
            return f"Подключение успешно. Баланс USDT: {usdt}"
        if self.exchange in {"MEXC", "HTX"}:
            return "Подключение успешно. Выполнена spot-проверка fetch_balance()."
        return "Подключение успешно. Баланс получен."


class ExchangeApiPanel(QWidget):
    test_requested = Signal(str, object)

    def __init__(self, exchange: str) -> None:
        super().__init__()
        self.exchange = exchange
        self._stored_credentials = ExchangeCredentials(api_key="", api_secret="", password="")

        self.api_key_edit = QLineEdit(self)
        self.api_secret_edit = QLineEdit(self)
        self.password_edit = QLineEdit(self)
        self.response_view = QTextEdit(self)
        self.status_label = QLabel("Статус: Не проверено", self)

        self.api_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("если требуется")
        self.response_view.setReadOnly(True)

        form = QFormLayout()
        form.addRow("API Key", self.api_key_edit)
        form.addRow("API Secret", self.api_secret_edit)
        form.addRow("Пароль/UID", self.password_edit)

        self.save_button = QPushButton("Сохранить", self)
        self.clear_button = QPushButton("Очистить", self)
        self.test_button = QPushButton("Проверить подключение", self)

        buttons = QHBoxLayout()
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.clear_button)
        buttons.addWidget(self.test_button)
        buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.status_label)
        layout.addWidget(self.response_view)

    def set_credentials(self, creds: ExchangeCredentials) -> None:
        self._stored_credentials = creds
        self.api_key_edit.setText(creds.api_key)
        self.api_secret_edit.setText(creds.api_secret)
        self.password_edit.setText(creds.password)

    def get_credentials(self) -> ExchangeCredentials:
        return ExchangeCredentials(
            api_key=self.api_key_edit.text().strip(),
            api_secret=self.api_secret_edit.text().strip(),
            password=self.password_edit.text().strip(),
        )

    def set_status(self, text: str) -> None:
        self.status_label.setText(f"Статус: {text}")

    def set_message(self, text: str) -> None:
        self.response_view.setPlainText(text)


class ApiTab(QWidget):
    def __init__(self, repository: Repository) -> None:
        super().__init__()
        self.repository = repository
        self.thread_pool = QThreadPool.globalInstance()
        self.panels: dict[str, ExchangeApiPanel] = {}

        try:
            self.cipher = CredentialCipher()
            self._cipher_error: str | None = None
        except SecretKeyError as exc:
            self.cipher = None
            self._cipher_error = str(exc)
            LOGGER.exception("Ошибка инициализации ключа шифрования")

        self.tabs = QTabWidget(self)
        for exchange in EXCHANGES:
            panel = ExchangeApiPanel(exchange)
            panel.save_button.clicked.connect(lambda checked=False, ex=exchange: self.save_credentials(ex))
            panel.clear_button.clicked.connect(lambda checked=False, ex=exchange: self.clear_credentials(ex))
            panel.test_button.clicked.connect(lambda checked=False, ex=exchange: self.test_connection(ex))
            self.panels[exchange] = panel
            self.tabs.addTab(panel, exchange.title())

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)

        if self._cipher_error:
            QMessageBox.critical(self, "Ошибка шифрования", self._cipher_error)
            for panel in self.panels.values():
                panel.set_status("Ошибка")
                panel.set_message("Проблема с файлом data/secret.key. Сохраните ключи заново после исправления.")
                panel.save_button.setEnabled(False)
                panel.test_button.setEnabled(False)
                panel.clear_button.setEnabled(False)
            return

        self.load_credentials()

    def load_credentials(self) -> None:
        if self.cipher is None:
            return

        for exchange, panel in self.panels.items():
            cred = self.repository.get_api_credentials(exchange)
            if cred is None:
                panel.set_credentials(ExchangeCredentials(api_key="", api_secret="", password=""))
                continue
            try:
                panel.set_credentials(
                    ExchangeCredentials(
                        api_key=self.cipher.decrypt(cred.api_key_enc),
                        api_secret=self.cipher.decrypt(cred.api_secret_enc),
                        password=self.cipher.decrypt(cred.password_enc) if cred.password_enc else "",
                    )
                )
            except DecryptionError as exc:
                panel.set_credentials(ExchangeCredentials(api_key="", api_secret="", password=""))
                panel.set_status("Ошибка")
                panel.set_message(str(exc))
                LOGGER.error("Ошибка расшифровки API данных для %s: %s", exchange, exc)

    def save_credentials(self, exchange: str) -> None:
        if self.cipher is None:
            QMessageBox.critical(self, "Ошибка", "Шифрование недоступно из-за ошибки ключа.")
            return

        panel = self.panels[exchange]
        creds = panel.get_credentials()
        if not creds.api_key or not creds.api_secret:
            QMessageBox.warning(self, "Ошибка", "API Key и API Secret обязательны для сохранения.")
            return

        self.repository.save_api_credentials(
            exchange=exchange,
            api_key_enc=self.cipher.encrypt(creds.api_key),
            api_secret_enc=self.cipher.encrypt(creds.api_secret),
            password_enc=self.cipher.encrypt(creds.password) if creds.password else None,
        )
        panel.set_status("Не проверено")
        panel.set_message("Ключи сохранены.")
        LOGGER.info("Сохранены API-ключи для биржи %s", exchange)
        QMessageBox.information(self, "Информация", "Сохранено")

    def clear_credentials(self, exchange: str) -> None:
        panel = self.panels[exchange]
        answer = QMessageBox.question(
            self,
            "Подтверждение",
            f"Удалить сохраненные API-ключи для {exchange}?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self.repository.delete_api_credentials(exchange)
        panel.set_credentials(ExchangeCredentials(api_key="", api_secret="", password=""))
        panel.set_status("Не проверено")
        panel.set_message("Ключи удалены.")
        LOGGER.info("Удалены API-ключи для биржи %s", exchange)

    def test_connection(self, exchange: str) -> None:
        panel = self.panels[exchange]
        creds = panel.get_credentials()
        if not creds.api_key or not creds.api_secret:
            QMessageBox.warning(self, "Ошибка", "Введите API Key и API Secret для проверки.")
            return

        panel.set_status("Проверка...")
        panel.set_message("Выполняется проверка подключения...")

        worker = ConnectionWorker(exchange, creds)
        worker.signals.success.connect(self.on_test_success)
        worker.signals.error.connect(self.on_test_error)
        self.thread_pool.start(worker)

    def on_test_success(self, exchange: str, message: str) -> None:
        panel = self.panels[exchange]
        panel.set_status("OK")
        panel.set_message(message)
        self.repository.mark_api_test_success(exchange)
        LOGGER.info("Проверка API успешна для %s: %s", exchange, message)

    def on_test_error(self, exchange: str, message: str) -> None:
        panel = self.panels[exchange]
        panel.set_status("Ошибка")
        panel.set_message(f"Ошибка: {message}")
        LOGGER.error("Проверка API завершилась ошибкой для %s: %s", exchange, message)
