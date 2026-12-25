"""Photos and signatures for application forms: exact pixels, and a JPG between two KB limits.

IBPS, UPSC and NTA figures are from their own instructions (read December 2026); SSC's are the
ones usually asked for. Notices change, so the window keeps every number editable."""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass

from PIL import Image

from .convert import flatten
from .util import UserError


@dataclass(frozen=True)
class Preset:
    name: str
    signature: bool
    w: int
    h: int
    min_kb: int
    max_kb: int


PRESETS = [
    Preset("IBPS / bank exams · photo", False, 200, 230, 20, 50),
    Preset("IBPS / bank exams · signature", True, 140, 60, 10, 20),
    Preset("SSC · photo", False, 413, 531, 20, 50),
    Preset("SSC · signature", True, 472, 236, 10, 20),
    Preset("UPSC · photo", False, 700, 900, 20, 200),
    Preset("UPSC · signature", True, 500, 500, 20, 100),
    Preset("NTA (NEET, JEE, UGC-NET) · photo", False, 413, 531, 10, 200),
    Preset("NTA (NEET, JEE, UGC-NET) · signature", True, 472, 236, 4, 30),
]


def _jpeg(im: Image.Image, q: int) -> bytes:
    buf = io.BytesIO()
    # Pillow's optimizer runs out of buffer on detailed pictures at the top qualities
    im.save(buf, "JPEG", quality=q, subsampling=0 if q >= 90 else 2, optimize=q < 90, dpi=(300, 300))
    return buf.getvalue()


def _pad(data: bytes, size: int) -> bytes:
    """Grow a JPEG with a comment block. The picture is untouched; upload forms that insist on a
    minimum size accept it."""
    out = data
    while len(out) < size:
        n = max(0, min(65533, size - len(out) - 4))
        out = out[:2] + b"\xff\xfe" + struct.pack(">H", n + 2) + b" " * n + out[2:]
    return out


def make_jpeg(im: Image.Image, w: int, h: int, min_kb: int, max_kb: int) -> tuple[bytes, bool]:
    """(JPG bytes, padded?): exactly w×h, best quality whose size is within the limits. Sites
    count a KB as 1000 or 1024 bytes, so the result fits both ways."""
    if max_kb * 1000 < min_kb * 1024:
        raise UserError("The largest size has to be bigger than the smallest.")
    im = flatten(im).resize((w, h), Image.LANCZOS)
    top, best = max_kb * 1000, None
    lo, hi = 20, 100
    while lo <= hi:
        q = (lo + hi) // 2
        data = _jpeg(im, q)
        if len(data) <= top:
            best, lo = data, q + 1
        else:
            hi = q - 1
    if best is None:
        raise UserError(f"{w}×{h} pixels can't fit in {max_kb} KB. Use fewer pixels or a higher limit.")
    if len(best) < min_kb * 1024:
        return _pad(best, min_kb * 1024), True
    return best, False


def clean_paper(im: Image.Image) -> Image.Image:
    """A signature photographed on paper, on pure white."""
    from .pdftools import ink_from_photo
    ink = ink_from_photo(im)
    m = max(4, round(max(ink.size) * 0.05))
    base = Image.new("RGB", (ink.width + 2 * m, ink.height + 2 * m), "white")
    base.paste(ink, (m, m), ink)
    return base


def fit_on_white(im: Image.Image, w: int, h: int) -> Image.Image:
    """The whole picture inside a w:h white frame (signatures: nothing gets cut off)."""
    im = flatten(im)
    if im.width / im.height > w / h:
        W, H = im.width, max(1, round(im.width * h / w))
    else:
        W, H = max(1, round(im.height * w / h)), im.height
    base = Image.new("RGB", (max(W, im.width), max(H, im.height)), "white")
    base.paste(im, ((base.width - im.width) // 2, (base.height - im.height) // 2))
    return base
