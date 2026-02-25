from __future__ import annotations

from collections import deque

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTextEdit, QVBoxLayout, QWidget


class LogsTab(QWidget):
    def __init__(self, max_lines: int = 2000) -> None:
        super().__init__()
        self._max_lines = max_lines
        self._lines: deque[str] = deque(maxlen=max_lines)

        self.log_view = QTextEdit(self)
        self.log_view.setReadOnly(True)

        self.clear_button = QPushButton("Очистить", self)
        self.clear_button.clicked.connect(self.clear_view)

        buttons_layout = QHBoxLayout()
        buttons_layout.addStretch()
        buttons_layout.addWidget(self.clear_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.log_view)
        layout.addLayout(buttons_layout)

    def append_log(self, line: str) -> None:
        self._lines.append(line)
        self.log_view.setPlainText("\n".join(self._lines))
        cursor = self.log_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.log_view.setTextCursor(cursor)

    def clear_view(self) -> None:
        self._lines.clear()
        self.log_view.clear()
