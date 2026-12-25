"""Make a QR code: from a dropped link or text file, or from scratch (tray menu)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from . import qrmake as M
from .convert import atomic_save
from .tools import ToolWindow, section, toggle_row
from .util import UserError, sibling


class MakeQrWindow(ToolWindow):
    tool_name = "Make QR"
    KINDS = ["Link or text", "Wi-Fi", "UPI payment", "WhatsApp", "Contact"]
    NOTES = ["Holds text or a link. For a photo or PDF, upload it (Drive, for example) and paste its link.",
             "Scanning it joins the network. Anyone who scans it can also see the password.",
             "Scan it yourself once and check the name before you print or share it.",
             "Scanning it opens a chat with this number.",
             "Scanning it offers to save the contact."]

    def __init__(self, paths, notify):
        self.from_file = bool(paths)
        pictures = Path(QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or Path.home())
        super().__init__("Make a QR code", paths or [pictures / "QR code.png"], notify, size=(860, 600))
        self.subtitle.setVisible(self.from_file)
        self.dark = None
        kinds, self.kind = toggle_row(self.KINDS)
        self.body.addLayout(kinds)
        row = QHBoxLayout()
        row.setSpacing(18)
        left = QVBoxLayout()
        self.pages = QStackedWidget()
        left.addWidget(self.pages, 1)

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("https://…, or any text")
        self.text.setTabChangesFocus(True)
        self.pages.addWidget(self.text)
        self.ssid, self.password, self.hidden = self._line("As it shows on phones"), self._line("Empty for an open network"), \
            QCheckBox("Hidden network")
        self._form(("Network name", self.ssid), ("Password", self.password), ("", self.hidden))
        self.vpa, self.payee, self.note = self._line("name@bank"), self._line("Who gets paid"), self._line("Optional")
        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 100_000)
        self.amount.setPrefix("₹ ")
        self.amount.setSpecialValueText("Payer types it")
        self._form(("UPI ID", self.vpa), ("Name", self.payee), ("Amount", self.amount), ("Note", self.note))
        self.phone, self.message = self._line("+91 98765 43210"), self._line("Optional first message")
        self._form(("Number", self.phone), ("Message", self.message))
        self.name, self.tel, self.email, self.company = (self._line(t) for t in ("Full name", "Optional", "Optional", "Optional"))
        self._form(("Name", self.name), ("Phone", self.tel), ("Email", self.email), ("Company", self.company))

        left.addWidget(section("Text under the code"))
        self.caption = self._line("Optional, like “Scan to pay”")
        self.caption.setMaxLength(60)
        left.addWidget(self.caption)
        self.hint = QLabel()
        self.hint.setObjectName("dim")
        self.hint.setWordWrap(True)
        left.addWidget(self.hint)
        row.addLayout(left, 1)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedWidth(340)
        self.preview.setWordWrap(True)
        row.addWidget(self.preview)
        self.body.addLayout(row, 1)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self.copy)
        self.svg_btn = QPushButton("Save SVG")
        self.svg_btn.setToolTip("For posters and cards: sharp at any size")
        self.svg_btn.clicked.connect(lambda: self.save(".svg"))
        self.body.addLayout(self.footer("Save PNG", self.save, extra_buttons=[self.copy_btn, self.svg_btn]))

        self._timer = QTimer(self, singleShot=True, interval=120, timeout=self.render)
        self.kind.idClicked.connect(self._page)
        self.text.textChanged.connect(self._timer.start)
        self.hidden.toggled.connect(lambda _: self._timer.start())
        self.amount.valueChanged.connect(lambda _: self._timer.start())
        for e in self.findChildren(QLineEdit):
            e.textChanged.connect(lambda _: self._timer.start())
        if self.from_file:
            self.text.setPlainText(M.from_file(self.path))
        self._page(0)
        QTimer.singleShot(0, self.text.setFocus)

    @staticmethod
    def _line(placeholder: str) -> QLineEdit:
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        return e

    def _form(self, *rows):
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 4, 0, 0)
        f.setVerticalSpacing(8)
        for label, field in rows:
            f.addRow(label, field)
        self.pages.addWidget(w)

    def _page(self, i: int):
        self.pages.setCurrentIndex(i)
        self.hint.setText(self.NOTES[i])
        self.render()

    def data(self) -> str:
        i = self.kind.checkedId()
        if i == 1:
            return M.wifi(self.ssid.text(), self.password.text(), self.hidden.isChecked())
        if i == 2:
            return M.upi(self.vpa.text(), self.payee.text(), self.amount.value(), self.note.text())
        if i == 3:
            return M.whatsapp(self.phone.text(), self.message.text())
        if i == 4:
            return M.contact(self.name.text(), self.tel.text(), self.email.text(), self.company.text())
        return M.text(self.text.toPlainText())

    def render(self):
        self._timer.stop()
        self.dark, msg = None, "Your QR code shows here"
        try:
            data = self.data()
            if data:
                self.dark = M.matrix(data)
        except UserError as e:
            msg = str(e)
        ok = self.dark is not None
        for b in (self.primary_btn, self.copy_btn, self.svg_btn):
            b.setEnabled(ok)
        if not ok:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(msg)
            return
        pm = QPixmap.fromImage(M.image(self.dark, self.caption.text().strip()))
        self.preview.setPixmap(pm.scaled(330, 400, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def copy(self):
        self.render()                           # typed a moment ago
        if self.dark is not None:
            QGuiApplication.clipboard().setImage(M.image(self.dark, self.caption.text().strip()))
            self.copy_btn.setText("Copied ✓")
            QTimer.singleShot(1400, self._copy_label)

    def _copy_label(self):
        self.copy_btn.setText("Copy")

    def save(self, ext: str = ".png"):
        self.render()
        if self.dark is None:
            return
        ext = ext or ".png"                     # clicked() passes False
        caption, path = self.caption.text().strip(), self.path
        im = M.image(self.dark, caption) if ext == ".png" else None
        svg = M.svg(self.dark, caption)
        label = "QR" if self.from_file else ""

        def work():
            out = sibling(path, label, ext)

            def write(dst):
                if im is None:
                    dst.write_text(svg, encoding="utf-8")
                elif not im.save(str(dst), "PNG"):
                    raise UserError("Couldn't save the picture there.")
            atomic_save(write, out)
            return [out]
        self.run(work, "Saving…", self.KINDS[self.kind.checkedId()])
