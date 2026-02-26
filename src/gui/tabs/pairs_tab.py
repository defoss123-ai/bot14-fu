from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from src.gui.widgets.pair_dialog import PairDialog
from src.gui.widgets.pair_settings_dialog import PairSettingsDialog
from src.storage.repository import DuplicatePairError, Repository

LOGGER = logging.getLogger(__name__)


class PairsTab(QWidget):
    HEADERS = ["Пара", "Статус", "Цикл", "PnL_USDT", "PnL_%", "Закрытых сделок"]

    def __init__(
        self,
        repository: Repository,
        close_position_cb: Callable[[int], tuple[bool, str]],
        restart_engine_cb: Callable[[], None],
    ) -> None:
        super().__init__()
        self.repository = repository
        self.close_position_cb = close_position_cb
        self.restart_engine_cb = restart_engine_cb

        self.table = QTableWidget(self)
        self.table.setColumnCount(len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.add_button = QPushButton("Добавить пару", self)
        self.delete_button = QPushButton("Удалить", self)
        self.start_button = QPushButton("Запустить", self)
        self.stop_button = QPushButton("Остановить", self)
        self.start_all_button = QPushButton("Запустить все", self)
        self.stop_all_button = QPushButton("Остановить все", self)
        self.close_position_button = QPushButton("Закрыть позицию", self)
        self.pair_settings_button = QPushButton("Настройки пары", self)
        self.reset_error_button = QPushButton("Сбросить ошибку", self)
        self.restart_engine_button = QPushButton("Перезапустить движок", self)

        self.add_button.clicked.connect(self.add_pair)
        self.delete_button.clicked.connect(self.delete_selected_pair)
        self.start_button.clicked.connect(self.start_selected_pair)
        self.stop_button.clicked.connect(self.stop_selected_pair)
        self.start_all_button.clicked.connect(self.start_all_pairs)
        self.stop_all_button.clicked.connect(self.stop_all_pairs)
        self.close_position_button.clicked.connect(self.close_selected_position)
        self.pair_settings_button.clicked.connect(self.open_pair_settings)
        self.reset_error_button.clicked.connect(self.reset_selected_error)
        self.restart_engine_button.clicked.connect(self.restart_engine)

        buttons_layout = QHBoxLayout()
        for b in [
            self.add_button,
            self.delete_button,
            self.start_button,
            self.stop_button,
            self.start_all_button,
            self.stop_all_button,
            self.close_position_button,
            self.pair_settings_button,
            self.reset_error_button,
            self.restart_engine_button,
        ]:
            buttons_layout.addWidget(b)
        buttons_layout.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addLayout(buttons_layout)

        self.refresh_pairs_table()

    def refresh_pairs_table(self, select_pair_id: int | None = None) -> None:
        pairs = self.repository.get_all_pairs()
        self.table.setRowCount(len(pairs))
        for row, pair in enumerate(pairs):
            item = QTableWidgetItem(pair.symbol)
            item.setData(Qt.ItemDataRole.UserRole, pair.id)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(pair.status))
            self.table.setItem(row, 2, QTableWidgetItem(str(pair.cycle)))
            self.table.setItem(row, 3, QTableWidgetItem(f"{pair.pnl_usdt:.2f}"))
            self.table.setItem(row, 4, QTableWidgetItem(f"{pair.pnl_pct:.2f}"))
            self.table.setItem(row, 5, QTableWidgetItem(str(pair.closed_trades)))
        self.table.resizeColumnsToContents()
        if select_pair_id is not None:
            self._select_pair_row(select_pair_id)

    def load_pairs(self) -> None:
        self.refresh_pairs_table()

    def _selected_pair_id(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select_pair_row(self, pair_id: int) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == pair_id:
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                return

    def add_pair(self) -> None:
        dialog = PairDialog(self.repository.has_api_credentials, self)
        if dialog.exec() != PairDialog.DialogCode.Accepted:
            return
        try:
            pair = self.repository.add_pair(dialog.exchange, dialog.symbol)
            LOGGER.info("Добавлена пара: %s %s", pair.exchange, pair.symbol)
            self.refresh_pairs_table(select_pair_id=pair.id)
        except DuplicatePairError:
            QMessageBox.warning(self, "Ошибка", "Такая пара для выбранной биржи уже существует.")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить пару: {exc}")

    def delete_selected_pair(self) -> None:
        pair_id = self._selected_pair_id()
        if pair_id is None:
            QMessageBox.information(self, "Внимание", "Выберите пару для удаления.")
            return
        self.repository.delete_pair(pair_id)
        self.refresh_pairs_table()

    def start_selected_pair(self) -> None:
        self._change_selected_status("RUNNING", "запущена")

    def stop_selected_pair(self) -> None:
        self._change_selected_status("STOPPED", "остановлена")

    def _change_selected_status(self, status: str, action_word: str) -> None:
        pair_id = self._selected_pair_id()
        if pair_id is None:
            QMessageBox.information(self, "Внимание", "Выберите пару.")
            return
        pair = self.repository.get_pair_by_id(pair_id)
        self.repository.update_pair_status(pair_id, status)
        if pair:
            LOGGER.info("Пара %s %s: %s", pair.exchange, pair.symbol, action_word)
        self.refresh_pairs_table()

    def stop_all_pairs(self) -> None:
        self.repository.stop_all_pairs()
        self.refresh_pairs_table()

    def close_selected_position(self) -> None:
        pair_id = self._selected_pair_id()
        if pair_id is None:
            QMessageBox.information(self, "Внимание", "Выберите пару.")
            return
        ok, message = self.close_position_cb(pair_id)
        if ok:
            QMessageBox.information(self, "Информация", message)
        else:
            QMessageBox.warning(self, "Ошибка", message)
        self.refresh_pairs_table()

    def start_all_pairs(self) -> None:
        for pair in self.repository.get_all_pairs():
            if pair.status == "STOPPED":
                self.repository.update_pair_status(pair.id, "RUNNING")
        self.refresh_pairs_table()

    def open_pair_settings(self) -> None:
        pair_id = self._selected_pair_id()
        if pair_id is None:
            QMessageBox.information(self, "Внимание", "Выберите пару.")
            return
        pair = self.repository.get_pair(pair_id)
        if pair is None:
            QMessageBox.warning(self, "Ошибка", "Пара не найдена.")
            return

        dialog = PairSettingsDialog(
            base_config=self.repository.get_global_defaults(),
            current_config=self.repository.get_pair_config_dict(pair_id),
            autostart=bool(pair.autostart),
            parent=self,
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        config_json, autostart = dialog.to_result()
        self.repository.set_pair_config(pair_id, config_json, autostart)
        LOGGER.info("Настройки пары сохранены: %s %s", pair.exchange, pair.symbol)
        self.refresh_pairs_table()

    def reset_selected_error(self) -> None:
        pair_id = self._selected_pair_id()
        if pair_id is None:
            QMessageBox.information(self, "Внимание", "Выберите пару.")
            return
        if self.repository.reset_pair_error(pair_id):
            QMessageBox.information(self, "Информация", "Ошибка сброшена. Статус установлен в STOPPED.")
        else:
            QMessageBox.warning(self, "Внимание", "У выбранной пары нет статуса ERROR.")
        self.refresh_pairs_table()

    def restart_engine(self) -> None:
        self.restart_engine_cb()
        QMessageBox.information(self, "Информация", "Движок перезапущен.")
