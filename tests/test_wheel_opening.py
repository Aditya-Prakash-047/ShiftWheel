"""Opening the wheel while dragging: it appears once, complete, and never as an empty disc."""
from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QImage
from PySide6.QtWidgets import QApplication

from shiftwheel.radial import SIZE, WAIT_MS, Item, RadialMenu

app = QApplication.instance() or QApplication([])
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="the wait is for Windows' drag and drop")


def make_menu():
    m = RadialMenu(lambda ps: {"Convert": [Item("PNG"), Item("PDF"), Item("JPG")]}, lambda ps: "1 MB")
    m.seen = []
    m.revealed.connect(lambda: m.seen.append("revealed"))
    return m


def drag_over(m, urls):
    md = QMimeData()
    md.setUrls(urls)
    m.dragEnterEvent(QDragEnterEvent(QPoint(200, 200), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))


def strongest_pixel(m) -> int:
    img = QImage(m.size(), QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    m.render(img)
    return max(img.pixelColor(x, y).alpha() for x in range(0, SIZE, 20) for y in range(0, SIZE, 20))


@windows_only
def test_nothing_is_drawn_until_the_files_are_known(tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"x")
    m = make_menu()
    m.popup(QPoint(300, 300))
    assert m.isVisible() and m.waiting
    assert 1 <= strongest_pixel(m) <= 2         # unseen, but not clear: Windows must find it under the drag
    assert m.seen == []
    drag_over(m, [QUrl.fromLocalFile(str(f))])
    assert not m.waiting and len(m.items) == 3 and m.seen == ["revealed"]
    m.anim.setCurrentTime(m.anim.duration())
    assert strongest_pixel(m) > 60
    m.close_menu()


@windows_only
def test_a_drag_without_files_never_shows_a_wheel():
    m = make_menu()
    m.popup(QPoint(300, 300))
    drag_over(m, [QUrl("https://example.com")])
    app.processEvents()
    assert not m.isVisible() and m.seen == []
    m.popup(QPoint(300, 300))                   # no drag reaches the window at all
    assert m.wait_timer.isActive() and m.wait_timer.interval() == WAIT_MS
    m._give_up()
    assert not m.isVisible() and m.seen == []


def test_opened_with_files_it_shows_at_once(tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"x")
    m = make_menu()
    m.popup(QPoint(300, 300), [str(f)])
    assert not m.waiting and len(m.items) == 3
    m.close_menu()


def test_the_wheel_gets_ready_when_a_file_drag_starts(monkeypatch):
    import shiftwheel.trigger as T
    monkeypatch.setattr(T, "drag_image_visible", lambda: image[0])
    image = [False]
    w = T.ShiftWheelWatcher(lambda: False, lambda: False)
    w.only_in = None
    started, shown = [], []
    w.drag_started.connect(lambda: started.append(1))
    w.show_menu.connect(lambda *_: shown.append(1))
    monkeypatch.setattr(T, "foreground_exe", lambda: "explorer.exe")
    key = [False]
    w._state = lambda: (True, False, {"Convert": (key[0], False)})
    w._down_at = QPoint(-1000, -1000)
    w._tick()
    assert started == []                        # a selection rectangle, not a file drag
    image[0] = True
    w._tick()
    w._tick()
    assert started == [1] and shown == []       # told once per drag, before any key
    key[0] = True
    w._tick()
    assert shown == [1]


def test_warm_up_draws_nothing_on_screen():
    m = make_menu()
    m.warm_up(["photo.jpg"])
    assert not m.isVisible() and m.paths == [] and m.rings == {}
