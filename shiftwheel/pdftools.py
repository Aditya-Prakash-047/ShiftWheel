"""PDF jobs: remove a known password, reach a size limit, sign, and number pages."""
from __future__ import annotations

import io
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageOps

from .convert import atomic_save, fitz, open_pdf
from .util import UserError, file_size, human_size, sibling


# ---------------------------------------------------------------- unlock
def password_opens(src, password: str) -> bool:
    with fitz.open(src) as doc:
        return not doc.needs_pass or bool(doc.authenticate(password))


def unlock_pdf(src, password: str) -> Path:
    """A copy without the password. Needs the right one: nothing is cracked or guessed."""
    out = sibling(src, "Unlocked", ".pdf")
    with fitz.open(src) as doc:
        if doc.needs_pass and not doc.authenticate(password):
            raise UserError(f"That password doesn't open {Path(src).name}.")
        atomic_save(lambda dst: doc.save(dst, encryption=fitz.PDF_ENCRYPT_NONE, garbage=3, deflate=True), out)
    return out


# ---------------------------------------------------------------- under a size
# from "looks the same" to "still readable": (picture dpi or None = lossless, JPEG quality)
STEPS = [(None, 0), (200, 80), (150, 70), (130, 62), (110, 55), (96, 48), (84, 42), (72, 36), (60, 30), (50, 24)]


def compress_pdf_to(src, max_bytes: int, progress=None) -> Path:
    """The best-looking version of at most `max_bytes`. Raises UserError, and writes nothing, when
    even the strongest step is bigger."""
    from .imaging import _compress_doc
    made: dict[int, bytes] = {}

    def size(i: int) -> int:
        if i not in made:
            buf = io.BytesIO()
            with open_pdf(src) as doc:          # reopened each time: compressing changes it
                _compress_doc(doc, *STEPS[i], buf)
            made[i] = buf.getvalue()
            if progress:
                progress(min(0.95, len(made) / 5))
        return len(made[i])

    if size(0) <= max_bytes:
        best = 0
    else:
        last = len(STEPS) - 1
        if size(last) > max_bytes:
            smallest = min(made, key=lambda i: len(made[i]))
            raise UserError(f"{Path(src).name} can't get under {human_size(max_bytes)}: the smallest that stays "
                            f"readable is {human_size(len(made[smallest]))}. Try fewer pages (Split or Organize).")
        lo, best = 1, last                      # the first step that fits
        while lo < best:
            mid = (lo + best) // 2
            if size(mid) <= max_bytes:
                best = mid
            else:
                lo = mid + 1
    out = sibling(src, "Compressed", ".pdf")
    if file_size(src) <= min(max_bytes, len(made[best])):
        data = Path(src).read_bytes()           # already small enough, and this wouldn't help
    else:
        data = made[best]
    atomic_save(lambda dst: Path(dst).write_bytes(data), out)
    return out


def _unturned(pg, x: float, y: float):
    """A point on the page as it's shown → the same point with the page's rotation taken off."""
    W, H = pg.rect.width, pg.rect.height
    return fitz.Point({90: (y, W - x), 180: (W - x, H - y), 270: (H - y, x)}.get(pg.rotation, (x, y)))


@contextmanager
def _upright(pg):
    """Take the page's rotation off while drawing: PyMuPDF misplaces things on pages that are
    both rotated and cropped."""
    rotation = pg.rotation
    pg.wrap_contents()                          # earlier drawing commands can't move or scale ours
    pg.set_rotation(0)
    try:
        yield
    finally:
        pg.set_rotation(rotation)


# ---------------------------------------------------------------- sign
def ink_from_photo(im: Image.Image) -> Image.Image:
    """A signature photographed on paper → just the ink, on a transparent background."""
    import cv2
    import numpy as np
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "PA", "P"):
        rgba = im.convert("RGBA")
        if rgba.getchannel("A").getextrema()[0] < 200:      # already cut out
            return trim(rgba)
        im = rgba
    im = im.convert("RGB")
    im.thumbnail((1600, 1600), Image.LANCZOS)
    rgb = np.asarray(im).astype(np.float32)
    gray = rgb.mean(axis=2)
    k = max(31, (min(gray.shape) // 5) | 1)
    paper = cv2.GaussianBlur(cv2.dilate(gray, np.ones((15, 15), np.uint8)), (k, k), 0)      # light and shadows
    dark = 1 - gray / np.maximum(paper, 1)
    alpha = np.clip((dark - 0.16) / 0.26, 0, 1)
    if (alpha > 0.5).mean() < 0.0005:
        raise UserError("No signature found in that picture. Use dark ink on plain paper.")
    # one ink colour, taken from the darkest strokes: no paper tint left at the edges
    ink = np.median(rgb[dark >= np.quantile(dark[alpha > 0.5], 0.5)], axis=0) * 0.85
    out = np.dstack([np.broadcast_to(ink, rgb.shape), alpha * 255]).astype(np.uint8)
    return trim(Image.fromarray(out, "RGBA"))


def trim(im: Image.Image) -> Image.Image:
    box = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    return im.crop(box) if box else im


def sign_pdf(src, signature: Image.Image, page: int, box: tuple[float, float, float, float],
             every_page: bool = False) -> Path:
    """Put `signature` (RGBA) on the page. `box` is (x0, y0, x1, y1) as fractions of the page the
    way it's shown on screen, so rotated pages and different sizes come out right."""
    out = sibling(src, "Signed", ".pdf")
    turned: dict[int, bytes] = {}

    def png(rotation: int) -> bytes:
        if rotation not in turned:
            buf = io.BytesIO()
            signature.rotate(rotation, expand=True).save(buf, "PNG")
            turned[rotation] = buf.getvalue()
        return turned[rotation]
    with open_pdf(src) as doc:
        for i in range(doc.page_count) if every_page else [page]:
            pg = doc[i]
            W, H = pg.rect.width, pg.rect.height
            r = fitz.Rect(_unturned(pg, box[0] * W, box[1] * H), _unturned(pg, box[2] * W, box[3] * H)).normalize()
            image = png(pg.rotation)
            with _upright(pg):
                pg.insert_image(r, stream=image, keep_proportion=False)
        atomic_save(lambda dst: doc.save(dst, garbage=3, deflate=True), out)
    return out


# ---------------------------------------------------------------- page numbers
PLACES = ["Bottom centre", "Bottom right", "Bottom left", "Top centre", "Top right", "Top left"]
STYLES = [("n", "1"), ("page", "Page 1"), ("of", "1 / 9"), ("pageof", "Page 1 of 9")]


def number_text(style: str, n: int, total: int) -> str:
    return {"n": f"{n}", "page": f"Page {n}", "of": f"{n} / {total}", "pageof": f"Page {n} of {total}"}[style]


def _number(doc, i: int, place: str, style: str, start: int, skip: int, size: float) -> None:
    if i < skip:
        return
    pg = doc[i]
    text = number_text(style, start + i - skip, start + doc.page_count - skip - 1)
    W, H = pg.rect.width, pg.rect.height
    w = fitz.get_text_length(text, "helv", size)
    m = max(24.0, min(W, H) * 0.045)
    x = m if place.endswith("left") else W - m - w if place.endswith("right") else (W - w) / 2
    y = m + size * 0.35 if place.startswith("Top") else H - m + size * 0.35
    at, turn = _unturned(pg, x, y), pg.rotation
    with _upright(pg):
        pg.insert_text(at, text, fontsize=size, fontname="helv", rotate=turn, color=(0.15, 0.15, 0.15))


def number_pdf(src, place: str = "Bottom centre", style: str = "n", start: int = 1, skip: int = 0,
               size: float = 11) -> Path:
    """Page numbers on every page after the first `skip`, counting from `start`."""
    out = sibling(src, "Numbered", ".pdf")
    with open_pdf(src) as doc:
        if skip >= doc.page_count:
            raise UserError(f"{Path(src).name} has only {doc.page_count} pages.")
        for i in range(doc.page_count):
            _number(doc, i, place, style, start, skip, size)
        atomic_save(lambda dst: doc.save(dst, garbage=3, deflate=True), out)
    return out


def number_preview(src, place: str, style: str, start: int, skip: int, size: float) -> Image.Image:
    """The first page that gets a number, with it on."""
    with open_pdf(src) as doc:
        i = min(skip, doc.page_count - 1)
        _number(doc, i, place, style, start, skip, size)
        return page_image(doc[i], 900)


def page_image(page, side: int = 1200) -> Image.Image:
    k = side / max(page.rect.width, page.rect.height, 1)
    pix = page.get_pixmap(matrix=fitz.Matrix(k, k), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
