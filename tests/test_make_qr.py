"""Making QR codes: what goes in, that every code scans, and the window."""
from __future__ import annotations

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from shiftwheel import qrmake as M
from shiftwheel import qrwin, report
from shiftwheel.qr import read_qr
from shiftwheel.util import CONFIG, UserError
from test_everyday_wheel import Host, store  # noqa: F401 - fixture

app = QApplication.instance() or QApplication([])


@pytest.mark.parametrize("data", ["9876543210", "https://example.com/a?b=1&c=ü", "नमस्ते दुनिया 👋", "word " * 80 + "end",
                                  "Lorem, ipsum " * 130], ids=["number", "link", "hindi", "long", "longest"])
@pytest.mark.parametrize("caption", ["", "Scan me & pay <now>"])
def test_every_code_scans(tmp_path, data, caption):
    data = data.strip()
    p = tmp_path / "c.png"
    assert M.image(M.matrix(data), caption).save(str(p))
    assert read_qr(p) == [data]
    with Image.open(p) as im:
        assert im.width >= 1024 and (im.height > im.width) == bool(caption)


def test_svg_scans(tmp_path):
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    r = QSvgRenderer(M.svg(M.matrix("https://example.com"), "A & B").encode())
    assert r.isValid()
    im = QImage(800, int(800 * r.defaultSize().height() / r.defaultSize().width()), QImage.Format_RGB32)
    p = QPainter(im)
    r.render(p)
    p.end()
    im.save(str(tmp_path / "s.png"))
    assert read_qr(tmp_path / "s.png") == ["https://example.com"]


def test_too_much_text_says_so():
    with pytest.raises(UserError, match="too much"):
        M.matrix("x" * 1801)


def test_contents():
    assert M.text(" www.example.com ") == "https://www.example.com" and M.text("notes.txt") == "notes.txt"
    assert M.wifi("Home; 5G", 'pa:ss"w\\d') == 'WIFI:T:WPA;S:Home\\; 5G;P:pa\\:ss\\"w\\\\d;;'
    assert M.wifi("Cafe", "", True) == "WIFI:T:nopass;S:Cafe;H:true;;"
    assert M.upi("shop.1@okbank", "Ravi & Sons", 120.5, "Bill 7") == \
        "upi://pay?pa=shop.1@okbank&pn=Ravi%20%26%20Sons&am=120.50&cu=INR&tn=Bill%207"
    assert M.whatsapp("+91 98765-43210", "Hi there") == "https://wa.me/919876543210?text=Hi%20there"
    assert "N:Lovelace;Ada" in M.contact("Ada Lovelace", "+44 1") and "EMAIL" not in M.contact("Ada")
    for bad in (lambda: M.wifi("x", "short"), lambda: M.upi("someone@gmail.com"), lambda: M.upi("no-at"),
                lambda: M.whatsapp("98765 43210")):
        with pytest.raises(UserError):
            bad()
    assert not (M.wifi("", "") or M.upi("") or M.whatsapp("") or M.contact(""))


def test_files(tmp_path):
    link = tmp_path / "Site.url"
    link.write_text("[InternetShortcut]\nIDList=\nURL=https://example.com/x\n")
    assert M.from_file(link) == "https://example.com/x"
    mac = tmp_path / "Site.webloc"
    import plistlib
    mac.write_bytes(plistlib.dumps({"URL": "https://example.com/y"}))
    assert M.from_file(mac) == "https://example.com/y"
    note = tmp_path / "n.txt"
    note.write_bytes("héllo\r\nthere".encode("utf-16"))
    assert M.from_file(note) == "héllo\nthere"
    link.write_text("[InternetShortcut]\n")
    with pytest.raises(UserError):
        M.from_file(link)


def test_slice_only_where_it_fits(store, tmp_path, portrait):  # noqa: F811
    def slice_for(*paths):
        return "Make QR" in [i.label for i in host.build_rings([str(p) for p in paths]).get("Tools", [])]
    host = Host(store)
    made = {}
    for name, body in (("a.txt", "hello"), ("big.txt", "x" * 5000), ("empty.txt", ""), ("Site.url", "URL=https://a.b"),
                       ("me.vcf", "BEGIN:VCARD"), ("data.json", "{}"), ("thing.xyz", "x")):
        made[name] = tmp_path / name
        made[name].write_text(body)
    assert [n for n, p in made.items() if slice_for(p)] == ["a.txt", "Site.url", "me.vcf"]
    assert not slice_for(portrait) and not slice_for(made["a.txt"], made["Site.url"])
    host.notify = lambda *a: None
    item = next(i for i in host.build_rings([str(made["Site.url"])])["Tools"] if i.label == "Make QR")
    host.run_item(item, [str(made["Site.url"])])
    assert host.shown[-1].text.toPlainText() == "https://a.b"
    host.shown[-1].close()
    host.menu.deleteLater()


def test_window_from_the_tray(tmp_path, monkeypatch):
    monkeypatch.setitem(CONFIG, "on_conflict", "keep")
    monkeypatch.setattr(qrwin.QStandardPaths, "writableLocation", lambda _l: str(tmp_path))
    got = []
    w = qrwin.MakeQrWindow([], lambda *a: got.append(a))
    assert not w.primary_btn.isEnabled() and not w.subtitle.isVisibleTo(w)
    w.show()
    QTest.keyClicks(w.text, "one")
    QTest.keyClick(w.text, Qt.Key_Return)                       # a new line, not Save
    QTest.keyClicks(w.text, "two")
    w.render()
    assert w.text.toPlainText() == "one\ntwo" and w.primary_btn.isEnabled() and not got
    w.kind.button(1).click()
    assert not w.primary_btn.isEnabled()
    w.ssid.setText("Home")
    w.password.setText("short")
    w.render()
    assert "8 characters" in w.preview.text() and not w.primary_btn.isEnabled()
    w.password.setText("long enough")
    w.copy()
    assert not QGuiApplication.clipboard().image().isNull()
    w.caption.setText("Guest Wi-Fi")
    w.primary_btn.setEnabled(True)
    w.primary_btn.click()
    out = got[0][2][0]
    assert out == tmp_path / "QR code.png" and read_qr(out) == ["WIFI:T:WPA;S:Home;P:long enough;;"]
    assert "long enough" not in repr(got)
    r = report.summarize(*got[0])
    assert r.title == "QR code ready"


def test_window_svg_from_a_file(tmp_path):
    f = tmp_path / "Site.url"
    f.write_text("URL=https://example.com")
    got = []
    w = qrwin.MakeQrWindow([str(f)], lambda *a: got.append(a))
    w.svg_btn.click()
    assert got[0][2][0].name == "Site QR.svg" and got[0][2][0].read_text(encoding="utf-8").startswith("<svg")
    assert f.exists()
