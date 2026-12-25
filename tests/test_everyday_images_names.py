"""Cut-outs, exam photos and batch rename: the engines."""
from __future__ import annotations

import io
import os

import numpy as np
import pytest
from PIL import Image, ImageDraw

from shiftwheel import cutout, exam, rename
from shiftwheel.util import UserError


def test_cut_out_keeps_the_subject(portrait):
    im = Image.open(portrait).convert("RGB")
    out = cutout.compose(im, cutout.subject_mask(im))
    assert out.mode == "RGBA" and out.size == im.size
    a = np.asarray(out)[..., 3]
    assert a[900, 450] > 200 and a[60, 60] < 40                     # body stays, corner goes
    white = cutout.compose(im, cutout.subject_mask(im), "#ffffff")
    assert white.mode == "RGB" and min(white.getpixel((60, 60))) > 245
    cutout.forget()


def test_a_damaged_model_is_never_kept(tmp_path, monkeypatch):
    from shiftwheel import updater
    monkeypatch.setattr(cutout, "best_path", lambda: tmp_path / "m" / "best.onnx")
    monkeypatch.setattr(cutout, "BEST_SIZE", 9)
    monkeypatch.setattr(updater, "_get", lambda *a, **k: io.BytesIO(b"tampered!"))
    with pytest.raises(UserError, match="damaged"):
        cutout.download_best()
    assert not cutout.has_best() and not list((tmp_path / "m").iterdir())


@pytest.mark.parametrize("p", exam.PRESETS, ids=lambda p: p.name)
def test_every_preset_meets_its_own_limits(p):
    rng = np.random.default_rng(1)
    detailed = Image.fromarray(rng.integers(0, 255, (400, 350, 3), dtype=np.uint8)).resize((1400, 1600))
    for im in (detailed, Image.new("RGB", (900, 700), "white")):        # hard to shrink / nothing in it
        data, _ = exam.make_jpeg(im, p.w, p.h, p.min_kb, p.max_kb)
        assert p.min_kb * 1024 <= len(data) <= p.max_kb * 1000
        with Image.open(io.BytesIO(data)) as out:
            out.load()
            assert out.format == "JPEG" and out.size == (p.w, p.h)


def test_impossible_limits_are_refused():
    rng = np.random.default_rng(1)
    noise = Image.fromarray(rng.integers(0, 255, (900, 900, 3), dtype=np.uint8))
    with pytest.raises(UserError, match="can't fit"):
        exam.make_jpeg(noise, 1000, 1000, 1, 10)
    with pytest.raises(UserError):
        exam.make_jpeg(noise, 100, 100, 50, 20)


def test_signature_is_never_cropped():
    im = Image.new("RGB", (800, 500), (190, 185, 170))
    ImageDraw.Draw(im).line([(60, 250), (740, 260)], fill=(10, 10, 60), width=10)
    out = exam.fit_on_white(exam.clean_paper(im), 140, 60)
    assert out.width / out.height == pytest.approx(140 / 60, rel=0.02)
    assert out.getpixel((2, 2)) == (255, 255, 255) and min(np.asarray(out).min(axis=(0, 1))) < 90


def _files(d, *names):
    out = []
    for n in names:
        (d / n).write_text(n)
        out.append(d / n)
    return out


def names(moves):
    return [new.name for _, new in moves]


def test_rename_rules(tmp_path):
    fs = _files(tmp_path, "img10.jpg", "img2.jpg", "img1.JPG")
    R = rename.Rules
    assert names(rename.plan(fs, R(base="Goa trip", add="number", digits=2))) == \
        ["Goa trip 01.JPG", "Goa trip 02.jpg", "Goa trip 03.jpg"]
    assert names(rename.plan(fs, R(find="IMG", replace="Photo "))) == ["Photo 1.JPG", "Photo 2.jpg", "Photo 10.jpg"]
    assert names(rename.plan(fs, R(add="number", before=True, start=9, digits=2)))[1] == "10 img2.jpg"
    assert names(rename.plan(fs, R(base="Same"))) == ["Same.JPG", "Same (2).jpg", "Same (3).jpg"]
    assert names(rename.plan(fs, R(base='a/b:c?', order="dropped")))[0] == "a_b_c_.jpg"
    assert names(rename.plan(fs[:1], R(base="it's a TEST", case="title"))) == ["It's A Test.jpg"]
    os.utime(fs[0], (1_700_000_000, 1_700_000_000))
    assert "2023-11-1" in names(rename.plan(fs[:1], R(add="date")))[0]


def test_rename_swaps_and_undoes(tmp_path):
    a, b = _files(tmp_path, "a.txt", "b.txt")
    moves = [(a, b), (b, a)]
    assert not rename.problems(moves)
    assert rename.apply(moves) == [b, a]
    assert a.read_text() == "b.txt" and b.read_text() == "a.txt"
    rename.apply([(new, old) for old, new in moves])
    assert a.read_text() == "a.txt" and b.read_text() == "b.txt"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.txt", "b.txt"]


def test_rename_never_overwrites(tmp_path):
    a, b, c = _files(tmp_path, "a.txt", "b.txt", "taken.txt")
    moves = rename.plan([a], rename.Rules(base="taken"))
    assert rename.problems(moves) == {a: "that name is taken"}
    with pytest.raises(UserError):
        rename.apply(moves)
    assert c.read_text() == "taken.txt" and a.exists()


def test_rename_is_all_or_nothing(tmp_path, monkeypatch):
    fs = _files(tmp_path, "a.txt", "b.txt", "c.txt")
    real, n = os.rename, [0]

    def flaky(x, y):
        n[0] += 1
        if n[0] == 5:
            raise PermissionError(13, "in use", str(x))
        real(x, y)
    monkeypatch.setattr(rename.os, "rename", flaky)
    with pytest.raises(UserError, match="Nothing was renamed"):
        rename.apply(rename.plan(fs, rename.Rules(add="number")))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.txt", "b.txt", "c.txt"]
