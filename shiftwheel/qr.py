"""Reading QR codes in photos and screenshots (OpenCV, offline).

`has_qr` is the quick look the wheel takes to decide whether to offer the QR slice at all;
`read_qr` is the thorough one behind the slice."""
from __future__ import annotations

from PIL import Image, ImageOps

QUICK_SIDE = 1600       # enough for a small code in a 12 MP photo or a desktop screenshot


def _load(src, side: int | None) -> Image.Image:
    if side and str(src).lower().endswith((".jpg", ".jpeg")):
        with Image.open(src) as im:
            im.draft("L", (side, side))             # JPEGs decode several times faster at 1/2 or 1/4
            im = ImageOps.exif_transpose(im).convert("L")
    else:
        from .convert import flatten, open_image
        im = flatten(open_image(src)).convert("L")
    if side and max(im.size) > side:
        im.thumbnail((side, side), Image.BOX)
    return im


def _codes(det, img) -> list[str]:
    import cv2
    try:
        ok, texts, _, _ = det.detectAndDecodeMulti(img)
    except cv2.error:                               # a damaged code can trip OpenCV's decoder
        return []
    return [t for t in dict.fromkeys(texts) if t] if ok else []


def _look(det, gray) -> list[str]:
    """Codes in a greyscale array: as it is, then light-on-dark (dark mode). A white margin is
    added first, because a tight crop leaves the detector no quiet zone to work with."""
    import cv2
    m = max(16, min(gray.shape[:2]) // 12)
    for img in (gray, 255 - gray):
        found = _codes(det, cv2.copyMakeBorder(img, m, m, m, m, cv2.BORDER_CONSTANT, value=255))
        if found:
            return found
    return []


def codes_in(gray) -> list[str]:
    """Codes in a greyscale array (how qrmake checks what it made)."""
    import cv2
    return _look(cv2.QRCodeDetectorAruco(), gray) or _look(cv2.QRCodeDetector(), gray)


def has_qr(src) -> bool:
    """Is there a QR code that can be read? One quick pass; False for files that can't be opened."""
    import cv2
    import numpy as np
    try:
        return bool(_look(cv2.QRCodeDetectorAruco(), np.asarray(_load(src, QUICK_SIDE))))
    except Exception:  # noqa: BLE001 - no slice is the right answer for anything unreadable
        return False


def read_qr(src) -> list[str]:
    """Text of every QR code in the picture: the quick pass, then full size and enlarged."""
    import cv2
    import numpy as np
    full = _load(src, None)
    small = full.copy()
    small.thumbnail((QUICK_SIDE, QUICK_SIDE), Image.BOX)
    fast = cv2.QRCodeDetectorAruco()
    found = _look(fast, np.asarray(small))
    if not found and small.size != full.size:
        found = _look(fast, np.asarray(full))
    if not found:
        slow = cv2.QRCodeDetector()                 # a second opinion, better on soft photos
        found = _look(slow, np.asarray(small))
        if not found and max(full.size) <= 2000:
            found = _look(slow, np.asarray(full.resize((full.width * 2, full.height * 2), Image.BICUBIC)))
    return found
