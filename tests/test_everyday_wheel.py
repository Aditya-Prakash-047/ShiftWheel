"""The wheel shows what fits: the QR slice only with a code, Unlock only on locked PDFs, and the
user's own order and hidden slices. Plus the windows behind the new slices."""
from __future__ import annotations

import time

import cv2
import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtWidgets import QApplication

from shiftwheel import app as A
from shiftwheel import exam, imaging, pdfwin, photowin, radial, renamewin, report, slices
from shiftwheel import qr as Q
from shiftwheel import settings as S
from shiftwheel.convert import fitz
from shiftwheel.util import category

app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    """What the windows remember goes to a file here, not to the real settings."""
    from shiftwheel import compresswin
    for mod in (photowin, compresswin):
        monkeypatch.setattr(mod, "QSettings", lambda *_a: QSettings(str(tmp_path / "w.ini"), QSettings.IniFormat))


def spin(until, seconds=20):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    assert until(), "timed out"


def qr_image(text="https://example.com/pay", px=8):
    a = cv2.QRCodeEncoder.create().encode(text)
    return Image.fromarray(cv2.resize(a, None, fx=px, fy=px, interpolation=cv2.INTER_NEAREST)).convert("RGB")


@pytest.fixture
def store(tmp_path):
    return S.Settings(QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))


class Host(A.ShiftWheelApp):
    """The real ring building and QR look, without tray, watcher or windows."""

    def __init__(self, store):
        from PySide6.QtCore import QObject, QThreadPool
        QObject.__init__(self)
        self.settings, self.pool = store, QThreadPool.globalInstance()
        self.menu = radial.RadialMenu(self.build_rings, lambda ps: "")
        self.menu.loaded.connect(self._look_for_qr)
        self.done, self.shown = [], []

    def submit(self, action, srcs, fn, working="", extra="", on_done=None):
        self.done.append((action, report.summarize(action, srcs, fn(), extra)))

    def open_window(self, w):
        self.shown.append(w)


@pytest.fixture
def host(store):
    A.QR_SEEN.clear()
    h = Host(store)
    yield h
    h.menu.close_menu()
    h.menu.deleteLater()


def tools(menu):
    return [i.label for i in menu.rings["Tools"]]


# ---------------------------------------------------------------- QR
def test_qr_slice_appears_only_when_there_is_a_code(host, tmp_path, portrait):
    with_code = tmp_path / "ticket.png"
    page = Image.new("RGB", (1200, 900), "white")
    page.paste(qr_image(), (500, 300))
    page.save(with_code)
    host.menu.popup(paths=[str(with_code)])
    assert "QR code" not in tools(host.menu)                    # the wheel didn't wait
    spin(lambda: "QR code" in tools(host.menu))
    host.menu.close_menu()
    host.menu.popup(paths=[str(with_code)])
    assert "QR code" in tools(host.menu)                        # known now: there from the start
    host.menu.close_menu()
    host.menu.popup(paths=[str(portrait)])
    spin(lambda: A._stamp(str(portrait)) in A.QR_SEEN)
    app.processEvents()
    assert "QR code" not in tools(host.menu)


def test_no_slice_moves_under_the_pointer(host, tmp_path):
    p = tmp_path / "a.png"
    qr_image().save(p)
    m = host.menu
    m.popup(paths=[str(p)])
    m.set_ring("Tools")
    m._set_hover(3)
    A.QR_SEEN[A._stamp(str(p))] = True
    m.update_rings(m.paths, host.build_rings(m.paths))
    assert "QR code" not in tools(m) and m.hover == 3           # waits while a slice is lit
    m._set_hover(-2, QPointF(200, 200))
    assert "QR code" in tools(m) and len(m.spring) == len(m.items)
    m.close_menu()


def test_late_result_for_other_files_is_ignored(host, tmp_path, portrait):
    host.menu.popup(paths=[str(portrait)])
    before = tools(host.menu)
    host.menu.update_rings(["somewhere else.png"], {"Tools": [radial.Item("QR code")]})
    assert tools(host.menu) == before


@pytest.mark.parametrize("kind", ["plain", "dark mode", "tight", "tight dark"])
def test_reads_codes_that_used_to_fail(tmp_path, kind):
    from PIL import ImageOps
    im = qr_image("upi://pay?pa=shop@bank&am=120.00")
    if "tight" in kind:
        im = im.crop(ImageOps.invert(im.convert("L")).getbbox())
    if "dark" in kind:
        im = ImageOps.invert(im)
    p = tmp_path / "c.png"
    im.save(p)
    assert Q.has_qr(p) and Q.read_qr(p) == ["upi://pay?pa=shop@bank&am=120.00"]


def test_unreadable_files_have_no_code(tmp_path):
    p = tmp_path / "x.png"
    p.write_bytes(b"nope")
    assert Q.has_qr(p) is False


# ---------------------------------------------------------------- locked PDFs
@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "form.pdf"
    doc = fitz.open()
    for i in range(3):
        doc.new_page(width=400, height=560).insert_text((50, 80), f"Page body {i}")
    doc.save(p)
    doc.close()
    return p


def test_unlock_only_on_locked_pdfs(host, pdf):
    assert "Unlock" not in [i.label for i in host.build_rings([str(pdf)])["Tools"]]
    locked = str(imaging.protect_pdf(pdf, "open sesame"))
    rings = host.build_rings([locked])
    assert [i.label for i in rings["Tools"]] == ["Unlock", "Zip"] and "Convert" not in rings
    both = [i.label for i in host.build_rings([str(pdf), locked])["Tools"]]
    assert both[0] == "Unlock" and "Merge" in both


def test_unlock_window(pdf):
    locked = imaging.protect_pdf(pdf, "open sesame")
    got = []
    w = pdfwin.UnlockWindow([str(locked)], lambda *a: got.append(a))
    assert not w.primary_btn.isEnabled()
    w.pw.setText("wrong")
    w.save()
    assert not got and "doesn't open" in w.msg.text()
    w.pw.setText("open sesame")
    w.save()
    assert got[0][2][0].name == "form Protected Unlocked.pdf"
    assert "sesame" not in repr(got)                            # the password goes nowhere


# ---------------------------------------------------------------- order and hidden slices
def test_arrange(store, host, portrait):
    default = [i.label for i in host.build_rings([str(portrait)])["Tools"]]
    assert default == slices.IMAGE_TOOLS
    store.set_json("wheel_slices", {"image/Tools": {"order": ["Crop", "Resize", "Compress"], "hidden": ["Redact"]},
                                    "image/Print": {"order": [], "hidden": slices.IMAGE_PRINT}})
    rings = host.build_rings([str(portrait)])
    now = [i.label for i in rings["Tools"]]
    assert "Print" not in rings or not rings["Print"]
    assert now.index("Crop") < now.index("Compress") and "Redact" not in now
    assert set(now) == set(default) - {"Redact"}                # nothing else goes missing
    assert list(rings)[-1] == "Actions"


def test_new_slices_show_up_in_a_saved_order():
    assert slices.ordered(["A", "New", "B", "C"], ["C", "B", "A"]) == ["C", "B", "A", "New"]
    assert slices.ordered(["New", "A"], ["A"]) == ["New", "A"]


def test_a_wheel_can_never_be_empty(store, host, pdf):
    everything = {k: {"hidden": slices.catalog(k)} for k, _ in slices.WHEELS}
    store.set_json("wheel_slices", everything)
    assert all(host.build_rings([str(pdf)]).values())
    for junk in ("[]", "nonsense", '{"pdf/Tools": 5}', '{"pdf/Tools": {"order": 3, "hidden": [1, null]}}'):
        store.set("wheel_slices", junk)
        assert [i.label for i in host.build_rings([str(pdf)])["Tools"]] == slices.PDF_TOOLS


def test_catalogue_covers_every_slice(host, portrait, pdf):
    for p in (portrait, pdf):
        for ring, items in host.build_rings([str(p), str(p)]).items():
            known = slices.catalog(slices.key_for(category(p), ring))
            assert {i.label for i in items} <= set(known), ring


def test_settings_page(store, monkeypatch):
    for f in ("autostart_enabled", "context_menu_enabled"):
        monkeypatch.setattr(S, f, lambda: False)
    w = S.SettingsWindow(store)
    lw = w.slice_list
    assert [lw.item(i).data(Qt.UserRole) for i in range(lw.count())] == slices.catalog("image/Tools")
    lw.item(0).setCheckState(Qt.Unchecked)
    lw.setCurrentRow(1)
    w._shift_slice(1)
    d = store.get_json("wheel_slices")["image/Tools"]
    assert d["hidden"] == ["Compress"] and d["order"][:3] == ["Compress", "Edit", "Metadata"]
    w.wheel_pick.setCurrentIndex(w.wheel_pick.findData("any/Actions"))
    assert lw.item(0).data(Qt.UserRole) == "Share" and lw.item(0).checkState() == Qt.Checked
    assert "any/Actions" not in store.get_json("wheel_slices")  # looking changes nothing
    w.wheel_pick.setCurrentIndex(0)
    assert lw.item(0).checkState() == Qt.Unchecked              # remembered
    w._reset_slices()
    assert store.get_json("wheel_slices") == {}
    lw.item(2).setCheckState(Qt.Unchecked)
    w.close()                                                   # Cancel
    assert store.get_json("wheel_slices") == {}


# ---------------------------------------------------------------- windows
def test_every_new_slice_opens(host, portrait, pdf, monkeypatch, tmp_path):
    host.notify = lambda *a: None
    monkeypatch.setattr(pdfwin, "saved_signature", lambda: tmp_path / "sig.png")
    for key, path, cls in (("tool:Remove BG", portrait, photowin.RemoveBgWindow),
                           ("print:Exam photo", portrait, photowin.ExamPhotoWindow),
                           ("tool:Sign", pdf, pdfwin.SignWindow), ("tool:Number", pdf, pdfwin.NumberWindow),
                           ("file:Rename", pdf, renamewin.RenameWindow)):
        host._run_item(radial.Item(key.split(":")[1], key=key), [str(path)])
        assert isinstance(host.shown[-1], cls), key
        host.shown[-1].close()


def test_remove_background_window(portrait):
    got = []
    w = photowin.RemoveBgWindow([str(portrait)], lambda *a: got.append(a))
    w.quality.button(0).setChecked(True)
    spin(lambda: w.mask is not None)
    w.save()
    out = got[0][2][0]
    assert out.name == "portrait No Background.png"
    with Image.open(out) as im:
        assert im.mode == "RGBA" and im.size == (900, 1200) and im.getchannel("A").getextrema()[0] < 20
    assert report.summarize(*got[0]).title == "Background removed"


def test_best_model_is_never_downloaded_without_a_click(portrait, monkeypatch):
    calls = []
    monkeypatch.setattr(photowin.cutout, "has_best", lambda: False)
    monkeypatch.setattr(photowin.cutout, "download_best", lambda *a, **k: calls.append(1))
    w = photowin.RemoveBgWindow([str(portrait)], lambda *a: None)
    w._quality(1)
    app.processEvents()
    assert not calls and "179 MB" in w.dl.text() and w.quality.checkedId() == 0
    w.close()


@pytest.mark.parametrize("i", [0, 1, 4, 7])
def test_exam_window(tmp_path, portrait, i):
    p = exam.PRESETS[i]
    src = portrait
    if p.signature:
        im = Image.new("RGB", (900, 500), (200, 195, 180))
        ImageDraw.Draw(im).line([(150, 300), (400, 180), (750, 280)], fill=(20, 20, 80), width=9)
        src = tmp_path / "sign.jpg"
        im.save(src)
    got = []
    w = photowin.ExamPhotoWindow(str(src), lambda *a: got.append(a))
    w.preset.setCurrentIndex(i)
    spin(lambda: bool(w.data) and w.primary_btn.isEnabled())
    w.save()
    out = got[0][2][0]
    with Image.open(out) as im:
        assert im.size == (p.w, p.h) and im.format == "JPEG"
    assert p.min_kb * 1000 <= out.stat().st_size <= p.max_kb * 1000


def test_exam_white_background(portrait):
    w = photowin.ExamPhotoWindow(str(portrait), lambda *a: None)
    w.preset.setCurrentIndex(0)
    w.clean.setChecked(True)
    spin(lambda: w.cleaned is not None)
    assert min(w.cleaned.getpixel((30, 30))) > 245
    w.close()


def test_sign_window(pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(pdfwin, "saved_signature", lambda: tmp_path / "keep" / "sig.png")
    got = []
    w = pdfwin.SignWindow(str(pdf), lambda *a: got.append(a))
    assert w.index == 2 and not w.primary_btn.isEnabled()
    w.pad.strokes = [[QPointF(40, 60), QPointF(90, 30), QPointF(160, 80), QPointF(240, 50)]]
    w.pad.changed.emit()
    assert w.primary_btn.isEnabled()
    w.page.setValue(1)
    w.remember.setChecked(True)
    w.save()
    with fitz.open(got[0][2][0]) as doc:
        assert doc[0].get_images() and not doc[2].get_images()
    again = pdfwin.SignWindow(str(pdf), lambda *a: None)        # ready next time
    assert again.primary_btn.isEnabled() and again.remember.isChecked()
    again.remember.setChecked(False)
    again.save()
    assert not (tmp_path / "keep" / "sig.png").exists()         # and gone when unticked


def test_number_window(pdf):
    got = []
    w = pdfwin.NumberWindow([str(pdf)], lambda *a: got.append(a))
    w.style_.setCurrentIndex(3)
    w.skip.setValue(1)
    w.save()
    with fitz.open(got[0][2][0]) as doc:
        assert "Page 2 of 2" in doc[2].get_text() and "of 2" not in doc[0].get_text()


def test_size_limit_card(pdf):
    from shiftwheel import compresswin
    got = []
    w = compresswin.pdf_window([str(pdf)], lambda *a: got.append(a))
    w.group.button(len(w.keys)).setChecked(True)
    w.limit.setCurrentIndex(0)
    assert w.level() == "under"
    w.save()
    assert got[0][2][0].stat().st_size <= 100_000 and got[0][3] == "under 100 KB"


# ---------------------------------------------------------------- names, Move and Undo
def test_rename_window_and_undo(tmp_path):
    fs = [tmp_path / f"scan{i}.txt" for i in (10, 2, 1)]
    for f in fs:
        f.write_text(f.name)
    got = []
    w = renamewin.RenameWindow([str(f) for f in fs], lambda *a: got.append(a))
    w.base.setText("Bill")
    w.save()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Bill 01.txt", "Bill 02.txt", "Bill 03.txt"]
    assert (tmp_path / "Bill 03.txt").read_text() == "scan10.txt"
    r = report.summarize(*got[0])
    assert r.title == "Renamed 3 items" and not r.undoable
    assert r.undo() == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == ["scan1.txt", "scan10.txt", "scan2.txt"]


def test_undo_never_bins_the_users_own_files(tmp_path, monkeypatch):
    from shiftwheel import toasts
    monkeypatch.setattr(toasts, "trash", lambda _p: pytest.fail("binned the user's file"))
    f = tmp_path / "a.txt"
    f.write_text("mine")
    dest = tmp_path / "dest"
    dest.mkdir()
    from shiftwheel import fileops
    r = report.summarize("tool:Move", [f], fileops.move_to([f], dest))
    card = toasts.ToastStack().new()
    card.done(r)
    card._act("Undo")
    assert f.read_text() == "mine" and not list(dest.iterdir())
    card.dismiss()


def test_move_remembers_folders(host, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    f = tmp_path / "x.txt"
    f.write_text("x")
    host._move_to([str(f)], str(a))
    host._move_to([str(a / "x.txt")], str(b))
    assert (b / "x.txt").exists()
    assert host._recent_folders([str(f)]) == [str(b), str(a)]
    assert host._recent_folders([str(b / "x.txt")]) == [str(a)]     # not the folder it's already in
    a.rmdir()
    assert host._recent_folders([str(f)]) == [str(b)]               # nor one that's gone


def test_a_quick_progress_report_leaves_no_card_spinning(store, tmp_path):
    """Progress within the first 150 ms used to make a second card, and the first span forever."""
    from PySide6.QtCore import QObject, QThreadPool, QTimer
    from shiftwheel import toasts

    class App(A.ShiftWheelApp):
        def __init__(self):
            QObject.__init__(self)
            self.settings, self.pool = store, QThreadPool.globalInstance()
            self.toasts, self._trim_timer = toasts.ToastStack(), QTimer(self)
            self.sounds = type("Quiet", (), {"play": lambda *a: None})()

    out = tmp_path / "out.txt"
    out.write_text("x")
    made = []

    def job(progress=None):
        progress(0.5)
        time.sleep(0.5)
        return [out]
    a = App()
    new = a.toasts.new
    a.toasts.new = lambda: made.append(new()) or made[-1]
    a.submit("convert:TXT", [str(out)], job)
    spin(lambda: made and made[0].state == "done")
    assert len(made) == 1
    made[0].dismiss()
