"""Unlock, size limit, sign and page numbers, checked on the pages they produce."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from shiftwheel import imaging
from shiftwheel import pdftools as T
from shiftwheel.convert import fitz
from shiftwheel.util import UserError, pdf_locked


def make_pdf(path, pages=3, rotation=0, picture=None, crop=False):
    doc = fitz.open()
    for i in range(pages):
        pg = doc.new_page(width=400, height=600)
        pg.insert_text((60, 100), f"Body text {i + 1}", fontsize=14)
        if picture:
            pg.insert_image(fitz.Rect(40, 150, 360, 500), filename=str(picture))
        if crop:
            pg.set_cropbox(fitz.Rect(20, 30, 380, 560))
        pg.set_rotation(rotation)
    doc.save(path)
    doc.close()
    return path


def ink_box(im, color, tol=60):
    """Bounding box (as fractions) of the pixels close to `color`."""
    a = np.asarray(im.convert("RGB")).astype(int)
    ys, xs = np.nonzero((np.abs(a - np.array(color)) < tol).all(axis=2))
    return xs.min() / im.width, ys.min() / im.height, xs.max() / im.width, ys.max() / im.height


def test_unlock_needs_the_right_password(tmp_path):
    src = make_pdf(tmp_path / "bill.pdf")
    assert not pdf_locked(src)
    locked = imaging.protect_pdf(src, "secret 1")
    assert pdf_locked(locked)
    with pytest.raises(UserError, match="doesn't open"):
        T.unlock_pdf(locked, "nope")
    assert not list(tmp_path.glob("*Unlocked*"))
    out = T.unlock_pdf(locked, "secret 1")
    assert not pdf_locked(out)
    with fitz.open(out) as d:
        assert not d.is_encrypted and "Body text 3" in d[2].get_text()
    assert pdf_locked(locked)                                   # the original keeps its password


def test_locked_check_on_files_that_are_not_quite_pdfs(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"not a pdf /Encrypt")
    assert pdf_locked(p) is False and pdf_locked(tmp_path / "missing.pdf") is False


def test_size_limit(tmp_path):
    rng = np.random.default_rng(3)
    small = rng.integers(0, 255, (60, 45, 3), dtype=np.uint8)
    Image.fromarray(small).resize((1800, 2400), Image.BICUBIC).save(tmp_path / "photo.jpg", quality=95)
    src = make_pdf(tmp_path / "scan.pdf", picture=tmp_path / "photo.jpg")
    before = src.stat().st_size
    assert before > 200_000
    sizes = []
    for limit in (200 * 1024, 60 * 1024):
        out = T.compress_pdf_to(src, limit)
        assert out.stat().st_size <= limit
        with fitz.open(out) as d:
            assert d.page_count == 3 and "Body text 1" in d[0].get_text()
        sizes.append(out.stat().st_size)
    assert sizes[0] > sizes[1]                                  # the bigger limit keeps more quality
    n = len(list(tmp_path.iterdir()))
    with pytest.raises(UserError, match="can't get under"):
        T.compress_pdf_to(src, 2000)
    assert len(list(tmp_path.iterdir())) == n and src.stat().st_size == before      # nothing written


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [False, True])
def test_signature_lands_where_it_was_put(tmp_path, rotation, crop):
    src = make_pdf(tmp_path / "form.pdf", rotation=rotation, crop=crop)
    sig = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    d = ImageDraw.Draw(sig)
    d.rectangle([0, 0, 149, 99], fill=(255, 0, 0, 255))         # red left, blue right: shows a turn or flip
    d.rectangle([150, 0, 299, 99], fill=(0, 0, 255, 255))
    out = T.sign_pdf(src, sig, 1, (0.5, 0.7, 0.8, 0.8))
    with fitz.open(out) as doc:
        assert not doc[0].get_images() and not doc[2].get_images()
        im = T.page_image(doc[1])
    assert ink_box(im, (255, 0, 0)) == pytest.approx((0.5, 0.7, 0.65, 0.8), abs=0.01)
    assert ink_box(im, (0, 0, 255)) == pytest.approx((0.65, 0.7, 0.8, 0.8), abs=0.01)
    every = T.sign_pdf(src, sig, 0, (0.5, 0.7, 0.8, 0.8), every_page=True)
    with fitz.open(every) as doc:
        assert all(p.get_images() for p in doc)


def test_signature_from_a_photo_of_paper():
    im = Image.new("RGB", (900, 500), (205, 198, 180))
    shade = np.asarray(im).astype(float) * np.linspace(1.0, 0.6, 900)[None, :, None]     # shadow to the right
    im = Image.fromarray(shade.astype(np.uint8))
    ImageDraw.Draw(im).line([(200, 250), (350, 180), (450, 320), (700, 230)], fill=(20, 25, 90), width=9)
    out = T.ink_from_photo(im)
    assert out.mode == "RGBA"
    assert abs(out.width - 505) < 25 and abs(out.height - 145) < 25                      # trimmed to the ink
    a = np.asarray(out)[..., 3]
    assert 0.02 < (a > 128).mean() < 0.25                                               # strokes, not a block
    with pytest.raises(UserError):
        T.ink_from_photo(Image.new("RGB", (600, 300), "white"))


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_page_numbers(tmp_path, rotation):
    src = make_pdf(tmp_path / "report.pdf", pages=4, rotation=rotation)
    out = T.number_pdf(src, "Bottom right", "pageof", start=1, skip=1, size=12)
    with fitz.open(out) as doc:
        assert "Page" not in doc[0].get_text()
        assert "Page 1 of 3" in doc[1].get_text() and "Page 3 of 3" in doc[3].get_text()
        pg = doc[1]
        r = pg.search_for("Page 1 of 3")[0] * pg.rotation_matrix            # as shown on screen
        r.normalize()
        W, H = pg.rect.width, pg.rect.height
        assert r.width > r.height * 2                                      # reads left to right
        assert W * 0.6 < r.x0 and W * 0.9 < r.x1 < W and r.y0 > H * 0.9 and r.y1 < H
    assert T.number_preview(src, "Top left", "n", 5, 0, 12).size[0] > 100
    with pytest.raises(UserError):
        T.number_pdf(src, skip=4)
