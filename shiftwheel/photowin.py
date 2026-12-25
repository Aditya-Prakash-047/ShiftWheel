"""Windows for Remove background and Exam photo."""
from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QSpinBox, QWidget)

from . import background, cutout, exam
from .convert import atomic_save, open_image, open_preview, save_image
from .glass import qimage_from_pil
from .tools import CropView, ToolWindow, section, toggle_row
from .util import UserError, human_size, sibling
from .window import ImageView

_open = 0           # windows using the cut-out models; the last one frees them


class _UsesModels:
    """Counts windows, so the models leave memory with the last one."""

    def hold_models(self):
        global _open
        _open += 1
        self._holding = True

    def closeEvent(self, e):
        global _open
        super().closeEvent(e)
        if getattr(self, "_holding", False):
            self._holding = False
            _open -= 1
            if _open == 0:
                cutout.forget()


class CheckerView(ImageView):
    """Transparent parts show as a checkerboard."""

    def paintEvent(self, e):
        p = QPainter(self)
        t = self.target_rect()
        n = 9
        p.setClipRect(t)
        p.fillRect(t, QColor(255, 255, 255))
        for y in range(int(t.height() // n) + 1):
            for x in range(y % 2, int(t.width() // n) + 1, 2):
                p.fillRect(QRectF(t.left() + x * n, t.top() + y * n, n, n), QColor(222, 222, 226))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(t, self.pix, QRectF(self.pix.rect()))


# ================================================================ REMOVE BACKGROUND
class RemoveBgWindow(_UsesModels, ToolWindow):
    batch = True
    tool_name = "Remove BG"
    COLORS = [("Transparent", None), ("White", "#ffffff"), ("Black", "#000000"), ("Blue", "#4a90d9")]

    def __init__(self, paths, notify):
        super().__init__("Remove background", paths, notify, size=(880, 740))
        self.hold_models()
        self.small = open_preview(self.path, 1024)
        self.mask: Image.Image | None = None
        self.color: str | None = None
        self.cancelled = False
        self.view = CheckerView(qimage_from_pil(self.small))
        self.body.addWidget(self.view, 1)
        self.status = QLabel()
        self.status.setObjectName("dim")
        self.status.setAlignment(Qt.AlignCenter)
        self.body.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.hide()
        self.body.addWidget(self.bar)

        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.addWidget(section("Behind it"), 0, 0)
        row, self.bg = toggle_row([n for n, _ in self.COLORS] + ["Colour…"])
        self.bg.idClicked.connect(self._pick)
        g.addLayout(row, 0, 1)
        g.addWidget(section("Quality"), 1, 0)
        row, self.quality = toggle_row(["Quick", "Best"])
        self.best_btn = self.quality.button(1)
        self.quality.idClicked.connect(self._quality)
        self.note = QLabel()
        self.note.setObjectName("dim")
        row.insertWidget(2, self.note)
        g.addLayout(row, 1, 1)
        self.body.addLayout(g)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setToolTip("Copy the result to the clipboard")
        self.copy_btn.clicked.connect(self.copy)
        self.body.addLayout(self.footer("Save", self.save, extra_buttons=[self.copy_btn]))
        if cutout.has_best() and QSettings("ShiftWheel", "ShiftWheel").value("cutout_best", "1") != "0":
            self.best_btn.setChecked(True)
        self._label()
        self.find()

    def best(self) -> bool:
        return self.quality.checkedId() == 1

    def _label(self):
        self.note.setText("" if cutout.has_best() else "Best handles hair, hands and busy pictures: "
                          "a one-time 179 MB download")

    # ---- finding the subject
    def _busy(self, text: str):
        self.status.setText(text)
        self.primary_btn.setEnabled(False)
        self.copy_btn.setEnabled(False)

    def find(self):
        self._busy("Finding the subject on this computer… nothing is uploaded.")
        im, best = self.small, self.best()
        background.start(lambda: cutout.subject_mask(im, best), self._found, self._failed)

    def _found(self, mask):
        self.mask = mask
        self.primary_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        self.render()

    def _failed(self, msg: str):
        self.bar.hide()
        self.status.setText(msg)
        self.primary_btn.setEnabled(self.mask is not None)
        self.copy_btn.setEnabled(self.mask is not None)

    def render(self):
        if self.mask is None:
            return
        self.view.set_image(qimage_from_pil(cutout.compose(self.small, self.mask, self.color)))
        self.status.setText("PNG with a transparent background" if self.color is None else "JPG")

    def _pick(self, i: int):
        if i < len(self.COLORS):
            self.color = self.COLORS[i][1]
        else:
            c = QColorDialog.getColor(QColor(self.color or "#ffffff"), self, "Background colour")
            if c.isValid():
                self.color = c.name()
        self.render()

    # ---- the better model
    def _quality(self, i: int):
        if i == 1 and not cutout.has_best():
            self.quality.button(0).setChecked(True)
            self.ask_download()
            return
        QSettings("ShiftWheel", "ShiftWheel").setValue("cutout_best", str(i))
        self.find()

    def ask_download(self):
        """The click that starts it says what it is and how big."""
        self.note.setText("")
        self.dl = QPushButton(f"Download {round(cutout.BEST_SIZE / 1e6)} MB from GitHub")
        self.dl.clicked.connect(self._download)
        self.best_btn.setEnabled(False)
        self.quality_row().insertWidget(2, self.dl)

    def quality_row(self):
        return self.body.itemAt(self.body.count() - 2).layout().itemAtPosition(1, 1).layout()

    def _download(self):
        self.dl.setEnabled(False)
        self.dl.setText("Downloading…")
        self.bar.setValue(0)
        self.bar.show()
        background.start(lambda progress=None: cutout.download_best(progress, lambda: self.cancelled),
                         self._downloaded, self._download_failed, self._progress)

    def _progress(self, f: float):
        self.bar.setValue(int(f * 100))

    def _downloaded(self, _path):
        self.bar.hide()
        self.dl.hide()
        self.best_btn.setEnabled(True)
        self.best_btn.setChecked(True)
        self._quality(1)

    def _download_failed(self, msg: str):
        self.bar.hide()
        self.dl.setEnabled(True)
        self.dl.setText("Try the download again")
        self.status.setText(msg)

    def closeEvent(self, e):
        self.cancelled = True
        super().closeEvent(e)

    # ---- output
    def copy(self):
        im = open_image(self.path)              # full size, not the preview
        QGuiApplication.clipboard().setImage(qimage_from_pil(cutout.compose(im, self.mask, self.color)))
        self.copy_btn.setText("Copied ✓")
        QTimer.singleShot(1400, self._copy_label)

    def _copy_label(self):
        self.copy_btn.setText("Copy")

    def save(self):
        targets, color, best, first, mask = self.targets(), self.color, self.best(), self.path, self.mask

        def work(progress=None):
            outs = []
            for i, p in enumerate(targets):
                im = open_image(p)
                m = mask if p == first else cutout.subject_mask(im, best)
                out = sibling(p, "No Background" if color is None else "New Background", ".png" if color is None else ".jpg")
                save_image(cutout.compose(im, m, color), out, "PNG" if color is None else "JPG")
                outs.append(out)
                if progress:
                    progress((i + 1) / len(targets))
            return outs
        self.run(work, "Removing background…")


# ================================================================ EXAM PHOTO
class ExamPhotoWindow(_UsesModels, ToolWindow):
    tool_name = "Exam photo"

    def __init__(self, path, notify):
        super().__init__("Exam photo or signature", path, notify, size=(960, 720))
        self.full = open_image(self.path)
        self.cleaned: Image.Image | None = None     # white background / clean paper, once asked for
        row = QHBoxLayout()
        row.setSpacing(14)
        self.view = self._crop_view(self.full)
        self.left = QHBoxLayout()
        self.left.addWidget(self.view)
        row.addLayout(self.left, 1)

        g = QGridLayout()
        g.setVerticalSpacing(8)
        g.setContentsMargins(0, 0, 0, 0)
        g.addWidget(section("For"), 0, 0, 1, 4)
        self.preset = QComboBox()
        self.preset.addItems([p.name for p in exam.PRESETS] + ["Custom photo", "Custom signature"])
        g.addWidget(self.preset, 1, 0, 1, 4)
        g.addWidget(section("Limits (check your notice)"), 2, 0, 1, 4)

        def spin(lo, hi, suffix):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setSuffix(suffix)
            return s
        self.w, self.h = spin(20, 4000, " px"), spin(20, 4000, " px")
        self.lo, self.hi = spin(0, 5000, " KB"), spin(2, 10000, " KB")
        for r, (name, a, b) in enumerate((("Width × height", self.w, self.h), ("File size", self.lo, self.hi)), 3):
            g.addWidget(QLabel(name), r, 0)
            g.addWidget(a, r, 1)
            g.addWidget(QLabel("×" if r == 3 else "to"), r, 2)
            g.addWidget(b, r, 3)
        self.clean = QCheckBox()
        g.addWidget(self.clean, 5, 0, 1, 4)
        g.addWidget(section("Result"), 6, 0, 1, 4)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(190)
        g.addWidget(self.preview, 7, 0, 1, 4)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("dim")
        g.addWidget(self.status, 8, 0, 1, 4)
        g.setRowStretch(9, 1)
        side = QWidget()
        side.setLayout(g)
        side.setFixedWidth(330)
        row.addWidget(side)
        self.body.addLayout(row, 1)
        self.body.addLayout(self.footer("Save JPG", self.save))

        self._timer = QTimer(self, singleShot=True, interval=120, timeout=self.render)
        self.data = b""
        last = str(QSettings("ShiftWheel", "ShiftWheel").value("exam_preset", ""))
        i = max(0, self.preset.findText(last))
        self.preset.setCurrentIndex(i)
        self.preset.currentIndexChanged.connect(self._preset)
        for s in (self.w, self.h):
            s.valueChanged.connect(self._ratio)
        for s in (self.lo, self.hi):
            s.valueChanged.connect(lambda _v: self._timer.start())
        self.clean.toggled.connect(self._clean)
        self._preset(i)

    def _crop_view(self, im: Image.Image) -> CropView:
        small = im.copy()
        small.thumbnail((1200, 1200), Image.LANCZOS)
        v = CropView(qimage_from_pil(small), im.width / small.width)
        v.changed.connect(lambda: self._timer.start() if hasattr(self, "_timer") else None)
        return v

    def signature(self) -> bool:
        return self.preset.currentText().endswith("signature")

    def _preset(self, i: int):
        sig = self.signature()
        self.clean.setText("Clean the paper to pure white" if sig else "White background")
        self.clean.setToolTip("Keeps only the ink" if sig else "Cuts you out and puts white behind you, on this computer")
        if i < len(exam.PRESETS):
            p = exam.PRESETS[i]
            for s, v in ((self.w, p.w), (self.h, p.h), (self.lo, p.min_kb), (self.hi, p.max_kb)):
                s.blockSignals(True)
                s.setValue(v)
                s.blockSignals(False)
        self.cleaned = None
        self.clean.blockSignals(True)
        self.clean.setChecked(sig)              # signatures nearly always need it
        self.clean.blockSignals(False)
        self._ratio()
        if sig:
            self._clean(True)

    def _ratio(self, _v=None):
        # photos are cropped to the shape asked for; signatures keep everything, on white
        self.view.set_ratio(None if self.signature() else self.w.value() / self.h.value())
        if self.signature():
            self.view.reset_sel()
        self._timer.start()

    def _clean(self, on: bool):
        if not on or self.cleaned is not None:
            self._timer.start()
            return
        self.primary_btn.setEnabled(False)
        self.status.setText("Working…")
        im = self.full
        if self.signature():
            background.start(lambda: exam.clean_paper(im), self._cleaned_sig, self._clean_failed)
        else:
            self.hold_models_once()
            background.start(lambda: cutout.compose(im, cutout.subject_mask(im, cutout.has_best()), "#ffffff"),
                             self._cleaned_photo, self._clean_failed)

    def hold_models_once(self):
        if not getattr(self, "_holding", False):
            self.hold_models()

    def _cleaned_sig(self, im):
        if self.signature():
            self.cleaned = im
            self._timer.start()

    def _cleaned_photo(self, im):
        if not self.signature():
            self.cleaned = im
            self._timer.start()

    def _clean_failed(self, msg: str):
        self.clean.blockSignals(True)
        self.clean.setChecked(False)
        self.clean.blockSignals(False)
        self.render()
        self.status.setText(msg)

    def picture(self) -> Image.Image:
        """What goes into the file, before it's scaled."""
        clean = self.clean.isChecked() and self.cleaned is not None
        if self.signature():
            src = self.cleaned if clean else self._selected(self.full)
            return exam.fit_on_white(src, self.w.value(), self.h.value())
        return self._selected(self.cleaned if clean else self.full)

    def _selected(self, im: Image.Image) -> Image.Image:
        s, k = self.view.sel, self.view.k
        return im.crop((round(s.left() * k), round(s.top() * k), round(s.right() * k), round(s.bottom() * k)))

    def render(self):
        if self.clean.isChecked() and self.cleaned is None:
            return                              # still working; it renders when it's done
        try:
            pic = self.picture()
            self.data, padded = exam.make_jpeg(pic, self.w.value(), self.h.value(), self.lo.value(), self.hi.value())
        except UserError as e:
            self.data = b""
            self.status.setText(str(e))
            self.primary_btn.setEnabled(False)
            return
        pm = QPixmap()
        pm.loadFromData(self.data)
        self.preview.setPixmap(pm.scaled(300, 210, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        text = f"{self.w.value()} × {self.h.value()} px  ·  {human_size(len(self.data))}  ·  JPG"
        if not self.signature() and min(pic.size) and pic.width < self.w.value() * 0.7:
            text += "\nThe photo is smaller than asked for, so it will look soft."
        if padded:
            text += "\nFilled up to reach the smallest size allowed; the picture isn't changed."
        self.status.setText(text)
        self.primary_btn.setEnabled(True)

    def save(self):
        self.render()                           # a change made a moment ago counts
        if not self.data:
            return
        QSettings("ShiftWheel", "ShiftWheel").setValue("exam_preset", self.preset.currentText())
        data, path, label = self.data, self.path, "Signature" if self.signature() else "Photo"

        def work():
            out = sibling(path, label, ".jpg")
            atomic_save(lambda dst: dst.write_bytes(data), out)
            return [out]
        self.run(work, "Saving…", f"{self.w.value()}×{self.h.value()} px")
