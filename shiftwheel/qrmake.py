"""Making QR codes (OpenCV, offline): what goes in them, the code itself, and PNG / SVG.

Every code is read back with the app's own reader before it's used, so one that wouldn't scan is
never saved. A QR code holds text only, about a page at most: files need a link."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from .util import UserError

MAX_BYTES = 1800            # denser than this and phones struggle
LINK_EXTS = {".url", ".webloc"}
TEXT_EXTS = {".txt", ".md", ".vcf"}
QUIET = 4                   # white modules around the code, from the standard


# ---------------------------------------------------------------- what goes in
def fits(path: str | Path) -> bool:
    """Could this file's contents be a QR code? Decided without opening it: the wheel asks."""
    p = Path(path)
    if p.suffix.lower() in LINK_EXTS:
        return True
    try:
        return p.suffix.lower() in TEXT_EXTS and 0 < p.stat().st_size <= MAX_BYTES
    except OSError:
        return False


def from_file(path: str | Path) -> str:
    p = Path(path)
    raw = p.read_bytes()[:200_000]
    if p.suffix.lower() == ".webloc":
        import plistlib
        try:
            return str(plistlib.loads(raw)["URL"])
        except Exception as e:  # noqa: BLE001 - damaged plist
            raise UserError("There's no link in this file.") from e
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
    if p.suffix.lower() == ".url":
        m = re.search(r"^URL=(\S.*)$", text, re.MULTILINE | re.IGNORECASE)
        if not m:
            raise UserError("There's no link in this file.")
        return m[1].strip()
    return text.replace("\r\n", "\n").strip()


def text(value: str) -> str:
    value = value.strip()
    return "https://" + value if re.fullmatch(r"www\.\S+\.\S+", value, re.IGNORECASE) else value


def wifi(name: str, password: str, hidden: bool = False) -> str:
    def esc(s):
        return re.sub(r'([\\;,:"])', r"\\\1", s)
    if not name:
        return ""
    if password and len(password) < 8:
        raise UserError("Wi-Fi passwords have at least 8 characters.")
    kind = f"T:WPA;S:{esc(name)};P:{esc(password)};" if password else f"T:nopass;S:{esc(name)};"
    return f"WIFI:{kind}{'H:true;' if hidden else ''};"


def upi(vpa: str, name: str = "", amount: float = 0, note: str = "") -> str:
    vpa = vpa.strip()
    if not vpa:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._-]{2,}@[A-Za-z][A-Za-z0-9]+", vpa):
        raise UserError("A UPI ID looks like name@bank.")
    out = f"upi://pay?pa={vpa}"
    if name.strip():
        out += "&pn=" + quote(name.strip())
    if amount:
        out += f"&am={amount:.2f}"
    out += "&cu=INR"
    return out + ("&tn=" + quote(note.strip()) if note.strip() else "")


def whatsapp(number: str, message: str = "") -> str:
    if not number.strip():
        return ""
    digits = re.sub(r"\D", "", number).lstrip("0")
    if not 11 <= len(digits) <= 15:
        raise UserError("Start the number with its country code, like +91 for India.")
    return f"https://wa.me/{digits}" + ("?text=" + quote(message.strip()) if message.strip() else "")


def contact(name: str, phone: str = "", email: str = "", company: str = "") -> str:
    def esc(s):
        return re.sub(r"([\\;,])", r"\\\1", s.strip())
    if not name.strip():
        return ""
    first, _, last = name.strip().rpartition(" ")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{esc(last)};{esc(first)}" if first else f"N:;{esc(last)}",
             f"FN:{esc(name)}"]
    lines += [f"{k}:{esc(v)}" for k, v in (("ORG", company), ("TEL;TYPE=CELL", phone), ("EMAIL", email)) if v.strip()]
    return "\n".join([*lines, "END:VCARD"])


# ---------------------------------------------------------------- the code
def matrix(data: str):
    """Square bool array, True = dark, without margin. Tested by reading it back."""
    import cv2
    import numpy as np
    from . import qr
    size = len(data.encode("utf-8"))
    if size > MAX_BYTES:
        raise UserError(f"That's too much for a QR code: {size:,} of {MAX_BYTES:,} characters at most. "
                        "Put it online and use the link instead.")
    # M survives some dirt and folds; long texts stay easier to scan with L
    low, mid, good = (cv2.QRCodeEncoder_CORRECT_LEVEL_L, cv2.QRCodeEncoder_CORRECT_LEVEL_M,
                      cv2.QRCodeEncoder_CORRECT_LEVEL_Q)
    levels = [mid, good, low] if size <= 300 else [low, mid]
    for level in levels:
        prm = cv2.QRCodeEncoder_Params()
        prm.correction_level = level
        if not data.isascii():
            prm.mode = cv2.QRCodeEncoder_MODE_BYTE
        try:
            dark = cv2.QRCodeEncoder.create(prm).encode(data) < 128
        except cv2.error:
            continue
        ys, xs = np.where(dark)
        dark = dark[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        big = np.kron(np.pad(dark, QUIET), np.ones((6, 6), bool))
        if qr.codes_in(np.where(big, 0, 255).astype(np.uint8)) == [data]:
            return dark
    raise UserError("Couldn't make a QR code that scans from this text. Try making it a little shorter.")


def image(dark, caption: str = "", side: int = 1024):
    """QImage: crisp squares on white, with `caption` underneath."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
    from .util import ui_family
    n = dark.shape[0] + 2 * QUIET
    k = max(4, -(-side // n))
    w = n * k
    flags = int(Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap)
    f = QFont(ui_family(True))
    f.setPixelSize(max(12, w // 18))
    f.setWeight(QFont.DemiBold)
    room = QRect(QUIET * k, 0, w - 2 * QUIET * k, w)
    extra = QFontMetrics(f).boundingRect(room, flags, caption).height() + QUIET * k if caption else 0
    im = QImage(w, w + extra, QImage.Format_RGB32)
    im.fill(QColor("white"))
    p = QPainter(im)
    for y, x in zip(*dark.nonzero()):
        p.fillRect((int(x) + QUIET) * k, (int(y) + QUIET) * k, k, k, QColor("black"))
    if caption:
        p.setFont(f)
        p.setPen(QColor("black"))
        p.drawText(room.translated(0, w - k), flags, caption)
    p.end()
    return im


def svg(dark, caption: str = "") -> str:
    """For posters and visiting cards: sharp at any size."""
    n = dark.shape[0] + 2 * QUIET
    path = "".join(f"M{int(x) + QUIET} {int(y) + QUIET}h1v1h-1z" for y, x in zip(*dark.nonzero()))
    h = n + (4 if caption else 0)
    label = (f'<text x="{n / 2}" y="{n + 0.6}" font-family="Segoe UI, Arial, sans-serif" font-weight="600" '
             f'font-size="{min(2.0, 1.5 * (n - 6) / max(1, len(caption))):.2f}" text-anchor="middle">'
             f"{escape(caption)}</text>") if caption else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {h}" width="{n * 10}" height="{h * 10}">'
            f'<rect width="{n}" height="{h}" fill="#fff"/>'
            f'<path d="{path}" shape-rendering="crispEdges"/>{label}</svg>')
