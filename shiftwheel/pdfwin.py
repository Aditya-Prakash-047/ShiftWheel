"""Windows for the PDF jobs in pdftools: Unlock, Sign and Number."""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from . import pdftools as T
from .convert import open_image, open_pdf
from .glass import pil_from_qimage, qimage_from_pil
from .tools import ToolWindow, section
from .util import UserError
from .window import ImageView


# ================================================================ UNLOCK
class UnlockWindow(ToolWindow):
    tool_name = "Unlock"

    def __init__(self, paths, notify):
        super().__init__("Unlock PDF", paths, notify, size=(520, 260))
        row = QHBoxLayout()
        row.addWidget(QLabel("Password"))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        row.addWidget(self.pw, 1)
        show = QCheckBox("Show")
        show.toggled.connect(lambda on: self.pw.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        row.addWidget(show)
        self.body.addLayout(row)
        self.hint = ("Type the password that opens it. You get a copy that opens without one; the original stays "
                     "locked. The password isn't saved.")
        self.msg = QLabel(self.hint)
        self.msg.setObjectName("dim")
        self.msg.setWordWrap(True)
        self.body.addWidget(self.msg)
        self.body.addStretch(1)
        self.body.addLayout(self.footer("Save unlocked copy", self.save))
        self.primary_btn.setEnabled(False)
        self.pw.textChanged.connect(self._typed)
        QTimer.singleShot(0, self.pw.setFocus)

    def _typed(self, text):
        self.primary_btn.setEnabled(bool(text))
        self.msg.setText(self.hint)

    def save(self):
        pw = self.pw.text()
        wrong = [p.name for p in self.paths if not T.password_opens(p, pw)]
        if wrong:
            self.msg.setText("That password doesn't open " + (wrong[0] if len(wrong) == 1 else f"{len(wrong)} of these files")
                             + ". Check capitals and spaces.")
            self.pw.selectAll()
            self.pw.setFocus()
            return
        paths = list(self.paths)
        self.run(lambda: [T.unlock_pdf(p, pw) for p in paths], "Unlocking…")


# ================================================================ SIGN
def saved_signature() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "ShiftWheel" / "signature.png"


class SignaturePad(QWidget):
    """Draw with the mouse, a pen or a finger; strokes are smoothed."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 130)
        self.setCursor(Qt.CrossCursor)
        self.strokes: list[list[QPointF]] = []
        self.color = QColor("#14213d")
        self._down = False

    def clear(self):
        self.strokes = []
        self.update()
        self.changed.emit()

    def mousePressEvent(self, e):
        self._down = True
        self.strokes.append([e.position()])
        self.update()

    def mouseMoveEvent(self, e):
        if self._down and (e.position() - self.strokes[-1][-1]).manhattanLength() >= 2:
            self.strokes[-1].append(e.position())
            self.update()

    def mouseReleaseEvent(self, e):
        self._down = False
        self.changed.emit()

    def _paint(self, p: QPainter):
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(self.color, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) == 1:
                p.drawPoint(s[0])
                continue
            path = QPainterPath(s[0])
            for a, b in zip(s[1:-1], s[2:]):
                path.quadTo(a, (a + b) / 2)
            path.lineTo(s[-1])
            p.drawPath(path)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(0, 0, 0, 50), 1))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(r, 10, 10)
        y = r.bottom() - 28
        p.setPen(QPen(QColor(0, 0, 0, 45), 1, Qt.DashLine))
        p.drawLine(QPointF(r.left() + 18, y), QPointF(r.right() - 18, y))
        if not self.strokes:
            p.setPen(QColor(0, 0, 0, 110))
            p.drawText(r, Qt.AlignCenter, "Sign here")
        self._paint(p)

    def image(self) -> Image.Image | None:
        if not self.strokes:
            return None
        k = 4                                   # sharp when printed
        im = QImage(self.width() * k, self.height() * k, QImage.Format_ARGB32)
        im.fill(Qt.transparent)
        p = QPainter(im)
        p.scale(k, k)
        self._paint(p)
        p.end()
        return T.trim(pil_from_qimage(im).convert("RGBA"))


class PlaceView(ImageView):
    """A page with the signature on it: drag to move, drag the corner to resize."""

    def __init__(self, image: QImage):
        super().__init__(image)
        self.sig: QPixmap | None = None
        self.box = QRectF()                     # in page-image pixels
        self._mode = ""

    def set_signature(self, im: Image.Image | None):
        old, self.sig = self.sig, QPixmap.fromImage(qimage_from_pil(im)) if im is not None else None
        if self.sig is not None:
            W, H = self.image.width(), self.image.height()
            ratio = self.sig.height() / max(1, self.sig.width())
            w = self.box.width() if old is not None and self.box.width() else W * 0.28
            w = min(w, W * 0.9, H * 0.9 / ratio)
            c = self.box.center() if old is not None else QPointF(W * 0.72, H * 0.84)
            self.box = QRectF(0, 0, w, w * ratio)
            self.box.moveCenter(c)
            self._keep_inside()
        self.update()
        self.changed.emit()

    def set_page(self, image: QImage):
        fx, fy = image.width() / self.image.width(), image.height() / self.image.height()
        c = QPointF(self.box.center().x() * fx, self.box.center().y() * fy)
        self.set_image(image)
        self.box.moveCenter(c)
        self._keep_inside()

    def _keep_inside(self):
        W, H, b = self.image.width(), self.image.height(), self.box
        k = min(1.0, W / max(1, b.width()), H / max(1, b.height()))
        b.setSize(b.size() * k)
        b.moveLeft(min(max(b.left(), 0), W - b.width()))
        b.moveTop(min(max(b.top(), 0), H - b.height()))

    def fractions(self) -> tuple[float, float, float, float]:
        W, H, b = self.image.width(), self.image.height(), self.box
        return b.left() / W, b.top() / H, b.right() / W, b.bottom() / H

    def _hit(self, pos: QPointF) -> str:
        if self.sig is None:
            return ""
        r = self.rect_to_widget(self.box)
        if (r.bottomRight() - pos).manhattanLength() < 20:
            return "size"
        return "move" if r.adjusted(-6, -6, 6, 6).contains(pos) else ""

    def mousePressEvent(self, e):
        self._mode = self._hit(e.position())
        self._start, self._orig = self.to_image(e.position()), QRectF(self.box)
        if not self._mode and self.sig is not None and self.target_rect().contains(e.position()):
            self.box.moveCenter(self._start)    # a click elsewhere puts it there
            self._keep_inside()
            self._mode, self._orig = "move", QRectF(self.box)
            self.update()

    def mouseMoveEvent(self, e):
        if not self._mode:
            self.setCursor({"size": Qt.SizeFDiagCursor, "move": Qt.SizeAllCursor}.get(self._hit(e.position()),
                                                                                       Qt.ArrowCursor))
            return
        d = self.to_image(e.position()) - self._start
        b = QRectF(self._orig)
        if self._mode == "move":
            b.translate(d)
        else:
            ratio = b.height() / max(1e-6, b.width())
            w = max(self.image.width() * 0.04, b.width() + max(d.x(), d.y() / ratio))
            w = min(w, self.image.width() - b.left(), (self.image.height() - b.top()) / ratio)
            b.setSize(QRectF(0, 0, w, w * ratio).size())
        self.box = b
        self._keep_inside()
        self.update()

    def mouseReleaseEvent(self, _e):
        self._mode = ""

    def paint_overlay(self, p: QPainter, _t: QRectF):
        if self.sig is None:
            return
        r = self.rect_to_widget(self.box)
        p.drawPixmap(r, self.sig, QRectF(self.sig.rect()))
        accent = QColor("#ff6a4d")
        p.setPen(QPen(accent, 1.4, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        p.drawEllipse(r.bottomRight(), 6, 6)


class SignWindow(ToolWindow):
    tool_name = "Sign"

    def __init__(self, path, notify):
        super().__init__("Sign PDF", path, notify, size=(980, 740))
        self.signature: Image.Image | None = None
        with open_pdf(self.path) as doc:
            self.count = doc.page_count
        self.index = self.count - 1             # forms are signed at the end
        row = QHBoxLayout()
        row.setSpacing(14)
        self.view = PlaceView(self._page())
        row.addWidget(self.view, 1)
        side = QVBoxLayout()
        side.addWidget(section("Your signature"))
        self.pad = SignaturePad()
        self.pad.changed.connect(self._drawn)
        side.addWidget(self.pad)
        b = QHBoxLayout()
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear)
        photo = QPushButton("From a photo…")
        photo.setToolTip("A photo or scan of your signature on paper: the paper is removed")
        photo.clicked.connect(self._pick)
        b.addWidget(clear)
        b.addWidget(photo)
        b.addStretch(1)
        side.addLayout(b)
        self.remember = QCheckBox("Keep this signature on this PC")
        self.remember.setToolTip("Ready next time. Untick and save to delete it.")
        side.addWidget(self.remember)
        side.addSpacing(8)
        side.addWidget(section("Where"))
        g = QGridLayout()
        g.addWidget(QLabel("Page"), 0, 0)
        self.page = QSpinBox()
        self.page.setRange(1, self.count)
        self.page.setValue(self.index + 1)
        self.page.setSuffix(f" of {self.count}")
        self.page.valueChanged.connect(self._turn)
        g.addWidget(self.page, 0, 1)
        side.addLayout(g)
        self.every = QCheckBox("Same place on every page")
        self.every.setEnabled(self.count > 1)
        side.addWidget(self.every)
        side.addSpacing(8)
        self.msg = QLabel("Drag the signature to move it, or its corner to resize. This adds a picture of your signature; "
                          "it isn't a certificate-based digital signature.")
        self.msg.setObjectName("dim")
        self.msg.setWordWrap(True)
        side.addWidget(self.msg)
        side.addStretch(1)
        holder = QWidget()
        holder.setLayout(side)
        holder.setFixedWidth(330)
        side.setContentsMargins(0, 0, 0, 0)
        row.addWidget(holder)
        self.body.addLayout(row, 1)
        self.body.addLayout(self.footer("Save signed PDF", self.save))
        self.primary_btn.setEnabled(False)
        kept = saved_signature()
        if kept.is_file():
            try:
                with Image.open(kept) as im:
                    self._use(im.convert("RGBA"))
                self.remember.setChecked(True)
            except OSError:
                pass

    def _page(self) -> QImage:
        with open_pdf(self.path) as doc:
            return qimage_from_pil(T.page_image(doc[self.index]))

    def _turn(self, n: int):
        self.index = n - 1
        self.view.set_page(self._page())

    def _use(self, im: Image.Image | None):
        self.signature = im
        self.view.set_signature(im)
        self.primary_btn.setEnabled(im is not None)

    def _drawn(self):
        self._use(self.pad.image())

    def _clear(self):
        self.pad.clear()

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose a picture of your signature", str(self.path.parent),
                                           "Pictures (*.png *.jpg *.jpeg *.webp *.heic *.bmp *.tif *.tiff)")
        if f:
            self.load_photo(f)

    def load_photo(self, f):
        try:
            im = T.ink_from_photo(open_image(f))
        except (UserError, OSError) as e:
            self.msg.setText(str(e))
            return
        self.pad.strokes = []
        self.pad.update()
        self._use(im)

    def save(self):
        kept = saved_signature()
        try:
            if self.remember.isChecked():
                kept.parent.mkdir(parents=True, exist_ok=True)
                self.signature.save(kept)
            else:
                kept.unlink(missing_ok=True)
        except OSError:
            pass                                # signing matters more than remembering
        path, sig, i, box, every = self.path, self.signature, self.index, self.view.fractions(), self.every.isChecked()
        self.run(lambda: [T.sign_pdf(path, sig, i, box, every)], "Signing…",
                 "every page" if every else f"page {i + 1}")


# ================================================================ PAGE NUMBERS
class NumberWindow(ToolWindow):
    batch = True
    tool_name = "Number"

    def __init__(self, paths, notify):
        super().__init__("Page numbers", paths, notify, size=(860, 680))
        with open_pdf(self.path) as doc:
            self.count = doc.page_count
        row = QHBoxLayout()
        row.setSpacing(14)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(320, 400)
        row.addWidget(self.view, 1)
        side = QVBoxLayout()
        side.addWidget(section("Look"))
        g = QGridLayout()
        g.setVerticalSpacing(8)
        self.place = QComboBox()
        self.place.addItems(T.PLACES)
        self.style_ = QComboBox()
        for key, name in T.STYLES:
            self.style_.addItem(name, key)
        self.size_ = QDoubleSpinBox()
        self.size_.setRange(6, 36)
        self.size_.setDecimals(0)
        self.size_.setValue(11)
        self.size_.setSuffix(" pt")
        self.start = QSpinBox()
        self.start.setRange(1, 99999)
        self.skip = QSpinBox()
        self.skip.setRange(0, max(0, self.count - 1))
        self.skip.setToolTip("Pages at the front that get no number, like a cover")
        for r, (name, w) in enumerate((("Place", self.place), ("Style", self.style_), ("Size", self.size_),
                                       ("Start at", self.start), ("Skip first pages", self.skip))):
            g.addWidget(QLabel(name), r, 0)
            g.addWidget(w, r, 1)
        side.addLayout(g)
        side.addStretch(1)
        holder = QWidget()
        holder.setLayout(side)
        holder.setFixedWidth(280)
        side.setContentsMargins(0, 0, 0, 0)
        row.addWidget(holder)
        self.body.addLayout(row, 1)
        self.body.addLayout(self.footer("Add page numbers", self.save))
        self._timer = QTimer(self, singleShot=True, interval=60, timeout=self.render)
        for sig in (self.place.currentIndexChanged, self.style_.currentIndexChanged, self.size_.valueChanged,
                    self.start.valueChanged, self.skip.valueChanged):
            sig.connect(lambda _=None: self._timer.start())
        self.render()

    def params(self) -> tuple:
        return (self.place.currentText(), self.style_.currentData(), self.start.value(), self.skip.value(),
                self.size_.value())

    def render(self):
        pm = QPixmap.fromImage(qimage_from_pil(T.number_preview(self.path, *self.params())))
        self.view.setPixmap(pm.scaled(self.view.size() - QSize(8, 8), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "_timer"):
            self._timer.start()

    def save(self):
        targets, args = self.targets(), self.params()
        self.run(lambda: [T.number_pdf(p, *args) for p in targets], "Numbering pages…")
