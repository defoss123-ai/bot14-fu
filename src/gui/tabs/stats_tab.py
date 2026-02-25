from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.storage.repository import Repository


class StatsTab(QWidget):
    def __init__(self, repository: Repository) -> None:
        super().__init__()
        self.repository = repository

        self.mode_filter = QComboBox(self)
        self.mode_filter.addItems(["ALL", "PAPER", "LIVE"])
        self.export_btn = QPushButton("Экспорт в CSV", self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Фильтр режима"))
        top.addWidget(self.mode_filter)
        top.addWidget(self.export_btn)
        top.addStretch()

        self.total_pnl = QLabel("0.00")
        self.winrate = QLabel("0.00")
        self.avg_profit = QLabel("0.00")
        self.avg_loss = QLabel("0.00")
        self.profit_factor = QLabel("0.00")
        self.max_drawdown = QLabel("0.00")
        self.trades_count = QLabel("0")

        common_form = QFormLayout()
        common_form.addRow("Общая прибыль USDT", self.total_pnl)
        common_form.addRow("Winrate %", self.winrate)
        common_form.addRow("Средняя прибыль", self.avg_profit)
        common_form.addRow("Средний убыток", self.avg_loss)
        common_form.addRow("Profit factor", self.profit_factor)
        common_form.addRow("Max drawdown", self.max_drawdown)
        common_form.addRow("Количество сделок", self.trades_count)
        common_box = QGroupBox("Общая статистика")
        common_box.setLayout(common_form)

        self.paper_pnl = QLabel("0.00")
        self.paper_wr = QLabel("0.00")
        self.live_pnl = QLabel("0.00")
        self.live_wr = QLabel("0.00")
        mode_form = QFormLayout()
        mode_form.addRow("PAPER PnL", self.paper_pnl)
        mode_form.addRow("PAPER Winrate", self.paper_wr)
        mode_form.addRow("LIVE PnL", self.live_pnl)
        mode_form.addRow("LIVE Winrate", self.live_wr)
        mode_box = QGroupBox("По режимам")
        mode_box.setLayout(mode_form)

        self.daily_table = QTableWidget(self)
        self.daily_table.setColumnCount(4)
        self.daily_table.setHorizontalHeaderLabels(["Дата", "Сделок", "Прибыль USDT", "Winrate"])
        daily_box = QGroupBox("По дням")
        daily_layout = QVBoxLayout(daily_box)
        daily_layout.addWidget(self.daily_table)

        self.pair_table = QTableWidget(self)
        self.pair_table.setColumnCount(4)
        self.pair_table.setHorizontalHeaderLabels(["Symbol", "Сделок", "PnL", "Winrate"])
        pair_box = QGroupBox("По парам")
        pair_layout = QVBoxLayout(pair_box)
        pair_layout.addWidget(self.pair_table)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(common_box)
        layout.addWidget(mode_box)
        layout.addWidget(daily_box)
        layout.addWidget(pair_box)

        self.mode_filter.currentTextChanged.connect(lambda _: self.refresh())
        self.export_btn.clicked.connect(self.export_csv)

        self._timer = QTimer(self)
        self._timer.setInterval(10000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def refresh(self) -> None:
        mode = self.mode_filter.currentText()
        stats = self.repository.get_trade_stats(mode)
        self.total_pnl.setText(f"{stats['total_pnl_usdt']:.2f}")
        self.winrate.setText(f"{stats['winrate_pct']:.2f}")
        self.avg_profit.setText(f"{stats['avg_profit']:.2f}")
        self.avg_loss.setText(f"{stats['avg_loss']:.2f}")
        self.profit_factor.setText(f"{stats['profit_factor']:.2f}")
        self.max_drawdown.setText(f"{stats['max_drawdown']:.2f}")
        self.trades_count.setText(str(int(stats['trades_count'])))

        mode_stats = self.repository.get_mode_stats()
        self.paper_pnl.setText(f"{mode_stats['PAPER']['total_pnl_usdt']:.2f}")
        self.paper_wr.setText(f"{mode_stats['PAPER']['winrate_pct']:.2f}")
        self.live_pnl.setText(f"{mode_stats['LIVE']['total_pnl_usdt']:.2f}")
        self.live_wr.setText(f"{mode_stats['LIVE']['winrate_pct']:.2f}")

        daily = self.repository.get_daily_stats_table()
        self.daily_table.setRowCount(len(daily))
        for r, row in enumerate(daily):
            self.daily_table.setItem(r, 0, QTableWidgetItem(row["date"]))
            self.daily_table.setItem(r, 1, QTableWidgetItem(str(row["trades_count"])))
            self.daily_table.setItem(r, 2, QTableWidgetItem(f"{row['pnl_usdt']:.2f}"))
            self.daily_table.setItem(r, 3, QTableWidgetItem(f"{row['winrate']:.2f}"))

        per_pair = self.repository.get_pair_stats_table(mode)
        self.pair_table.setRowCount(len(per_pair))
        for r, row in enumerate(per_pair):
            self.pair_table.setItem(r, 0, QTableWidgetItem(row["symbol"]))
            self.pair_table.setItem(r, 1, QTableWidgetItem(str(row["trades_count"])))
            self.pair_table.setItem(r, 2, QTableWidgetItem(f"{row['pnl_usdt']:.2f}"))
            self.pair_table.setItem(r, 3, QTableWidgetItem(f"{row['winrate']:.2f}"))

    def export_csv(self) -> None:
        try:
            path = self.repository.export_trades_csv()
            QMessageBox.information(self, "Информация", f"Экспорт завершён: {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка", f"Не удалось экспортировать CSV: {exc}")
