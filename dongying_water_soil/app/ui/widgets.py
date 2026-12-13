from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)


def button(text: str, primary: bool = False, danger: bool = False) -> QPushButton:
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("Primary")
    if danger:
        widget.setObjectName("Danger")
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def label(text: str, role: str = "") -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setObjectName(role)
    widget.setWordWrap(True)
    return widget


def hbox(*widgets: QWidget, spacing: int = 8) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    for widget in widgets:
        layout.addWidget(widget)
    return layout


class Card(QFrame):
    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(18, 16, 18, 18)
        self.layout.setSpacing(12)
        if title:
            self.layout.addWidget(label(title, "SectionTitle"))


class StatCard(QFrame):
    def __init__(self, title: str, value: str = "0", hint: str = ""):
        super().__init__()
        self.setObjectName("StatCard")
        self.setMinimumHeight(112)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addWidget(label(title, "StatLabel"))
        self.value = label(value, "StatValue")
        layout.addWidget(self.value)
        layout.addWidget(label(hint, "Muted"))

    def set_value(self, value: Any) -> None:
        self.value.setText(str(value))


class Table(QTableWidget):
    def __init__(self, headers: list[str], stretch: int | None = None):
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(38)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        target = stretch if stretch is not None else len(headers) - 1
        if 0 <= target < len(headers):
            self.horizontalHeader().setSectionResizeMode(target, QHeaderView.ResizeMode.Stretch)
        self.setMinimumHeight(190)
        self._ids: list[str] = []

    def set_rows(self, rows: Iterable[Iterable[Any]], ids: Iterable[str] = ()) -> None:
        values = [list(row) for row in rows]
        self.setRowCount(len(values))
        self._ids = list(ids)
        for row_index, row in enumerate(values):
            for column, value in enumerate(row):
                item = QTableWidgetItem("—" if value is None or value == "" else str(value))
                item.setToolTip(item.text())
                self.setItem(row_index, column, item)

    def selected_id(self) -> str | None:
        row = self.currentRow()
        return self._ids[row] if 0 <= row < len(self._ids) else None


class Page(QWidget):
    def __init__(self, context, title: str, subtitle: str):
        super().__init__()
        self.context = context
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.layout = QVBoxLayout(content)
        self.layout.setContentsMargins(28, 22, 28, 26)
        self.layout.setSpacing(16)
        self.layout.addWidget(label(title, "PageTitle"))
        self.layout.addWidget(label(subtitle, "PageSubtitle"))
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def refresh(self) -> None:
        pass

    def error(self, exc: Exception | str) -> None:
        QMessageBox.warning(self, "操作未完成", str(exc))

    def info(self, text: str) -> None:
        QMessageBox.information(self, "操作完成", text)


def open_path(path: str) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def fill_form(grid: QGridLayout, fields: list[tuple[str, QWidget]], columns: int = 2, start_row: int = 0) -> None:
    for index, (title, widget) in enumerate(fields):
        row = start_row + index // columns
        pair = index % columns
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(label(title, "Muted"))
        layout.addWidget(widget)
        grid.addWidget(container, row, pair * 2, 1, 2)
