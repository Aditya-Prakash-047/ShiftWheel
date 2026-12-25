"""Rename window: rules on the left, every old → new name on the right before anything happens."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QSpinBox, QTableWidget, QTableWidgetItem, QWidget)

from . import rename as R
from .tools import ToolWindow, section


def _combo(options) -> QComboBox:
    c = QComboBox()
    for key, label in options:
        c.addItem(label, key)
    return c


class RenameWindow(ToolWindow):
    tool_name = "Rename"

    def __init__(self, paths, notify):
        super().__init__("Rename", paths, notify, size=(920, 620))
        many = len(self.paths) > 1
        row = QHBoxLayout()
        row.setSpacing(14)
        g = QGridLayout()
        g.setContentsMargins(0, 0, 0, 0)
        g.setVerticalSpacing(8)
        self.base = QLineEdit()
        self.base.setPlaceholderText("Keep each name" if many else "New name")
        if not many:
            self.base.setText(R.split(self.paths[0])[0])
        self.find = QLineEdit()
        self.find.setPlaceholderText("Text to replace")
        self.replace = QLineEdit()
        self.replace.setPlaceholderText("Nothing (removes it)")
        self.add = _combo([("none", "Nothing"), ("number", "Number"), ("date", "Date taken / changed")])
        self.where = _combo([(False, "After the name"), (True, "Before the name")])
        self.start = QSpinBox()
        self.start.setRange(0, 999999)
        self.start.setValue(1)
        self.digits = _combo([(1, "1, 2, 3"), (2, "01, 02, 03"), (3, "001, 002, 003"), (4, "0001, 0002")])
        self.case = _combo([("keep", "As it is"), ("lower", "all lower case"), ("upper", "ALL CAPITALS"),
                            ("title", "Each Word Capital")])
        self.order = _combo([("name", "Name"), ("date", "Date taken / changed"), ("dropped", "As dropped")])
        if many:
            self.add.setCurrentIndex(1)
            self.digits.setCurrentIndex(1 if len(self.paths) < 100 else 2)
        r = 0
        for title, rows in (("Name", (("New name", self.base), ("Find", self.find), ("Replace with", self.replace),
                                      ("Capitals", self.case))),
                            ("Add", (("Add", self.add), ("Place", self.where), ("Start at", self.start),
                                     ("Digits", self.digits), ("Count in order of", self.order)))):
            g.addWidget(section(title), r, 0, 1, 2)
            r += 1
            for label, w in rows:
                g.addWidget(QLabel(label), r, 0)
                g.addWidget(w, r, 1)
                r += 1
        g.setRowStretch(r, 1)
        side = QWidget()
        side.setLayout(g)
        side.setFixedWidth(330)
        row.addWidget(side)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Now", "New name"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        row.addWidget(self.table, 1)
        self.body.addLayout(row, 1)
        self.status = QLabel()
        self.status.setObjectName("dim")
        self.body.addWidget(self.status)
        self.body.addLayout(self.footer("Rename", self.save))
        self._timer = QTimer(self, singleShot=True, interval=40, timeout=self.render)
        for e in (self.base, self.find, self.replace):
            e.textChanged.connect(lambda _t: self._timer.start())
        for c in (self.add, self.where, self.digits, self.case, self.order):
            c.currentIndexChanged.connect(lambda _i: self._timer.start())
        self.start.valueChanged.connect(lambda _v: self._timer.start())
        self.render()
        QTimer.singleShot(0, self._focus)

    def _focus(self):
        self.base.setFocus()
        self.base.selectAll()

    def rules(self) -> R.Rules:
        return R.Rules(base=self.base.text(), find=self.find.text(), replace=self.replace.text(),
                       add=self.add.currentData(), before=self.where.currentData(), start=self.start.value(),
                       digits=self.digits.currentData(), case=self.case.currentData(), order=self.order.currentData())

    def render(self):
        numbered = self.add.currentData() == "number"
        self.start.setEnabled(numbered)
        self.digits.setEnabled(numbered)
        self.where.setEnabled(self.add.currentData() != "none")
        self.moves = R.plan(self.paths, self.rules())
        bad = R.problems(self.moves)
        self.table.setRowCount(len(self.moves))
        for i, (old, new) in enumerate(self.moves):
            a, b = QTableWidgetItem(old.name), QTableWidgetItem(new.name)
            a.setToolTip(old.name)
            b.setToolTip(new.name)
            if old in bad:
                b.setText(f"{new.name}   ({bad[old]})")
                b.setForeground(QColor("#e5484d"))
            elif old.name == new.name:
                b.setForeground(a.foreground())
            self.table.setItem(i, 0, a)
            self.table.setItem(i, 1, b)
        n = sum(1 for a, b in self.moves if a.name != b.name)
        if bad:
            self.status.setText(f"{len(bad)} name{'s' if len(bad) != 1 else ''} can't be used: change a rule above.")
        else:
            self.status.setText(f"{n} of {len(self.moves)} will be renamed. Only names change, and Undo puts them back."
                                if n else "Nothing changes yet.")
        self.primary_btn.setEnabled(bool(n) and not bad)

    def save(self):
        self.render()                           # typed a moment ago
        if not self.primary_btn.isEnabled():
            return
        moves = [(a, b) for a, b in self.moves if a.name != b.name]
        self.paths = [a for a, _ in moves]      # the summary (and Undo) pair old names with new ones
        self.run(lambda: R.apply(moves), "Renaming…")
