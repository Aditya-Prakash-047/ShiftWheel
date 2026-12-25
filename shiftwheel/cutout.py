"""Cutting the subject out of a photo, on this computer (ONNX Runtime, already here for OCR).

Two models: a small one that ships with the app (U²-Net-p, 4.6 MB, under a second) and a better
one (IS-Net, 179 MB, a few seconds) that is only downloaded if the user asks for it."""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from PIL import Image

from .util import UserError

SMALL = Path(__file__).with_name("assets") / "cutout-small.onnx"
BEST_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
BEST_SIZE = 178_648_008
BEST_SHA256 = "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a"

_sessions: dict[str, object] = {}
_lock = threading.Lock()


def best_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "ShiftWheel" / "models" / "isnet-general-use.onnx"


def has_best() -> bool:
    p = best_path()
    return p.is_file() and p.stat().st_size == BEST_SIZE


def download_best(progress=None, cancelled=lambda: False) -> Path:
    """Fetch the better model once, checking its SHA-256 before it's ever loaded."""
    from .updater import _get
    out = best_path()
    if has_best():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    digest, done = hashlib.sha256(), 0
    try:
        with _get(BEST_URL, timeout=30, accept="application/octet-stream") as r, open(tmp, "wb") as f:
            while block := r.read(1 << 18):
                if cancelled():
                    raise UserError("Download cancelled.")
                f.write(block)
                digest.update(block)
                done += len(block)
                if done > BEST_SIZE:
                    break
                if progress:
                    progress(done / BEST_SIZE)
        if done != BEST_SIZE or digest.hexdigest() != BEST_SHA256:
            raise UserError("The download was damaged. Please try again.")
        os.replace(tmp, out)
    except OSError as e:
        raise UserError("Couldn't download it. Check the internet connection and try again.") from e
    finally:
        tmp.unlink(missing_ok=True)
    return out


def forget() -> None:
    """Free the models (the large one holds a few hundred MB) once no window needs them."""
    with _lock:
        _sessions.clear()


def _run(name: str, data):
    with _lock:                                 # one at a time: each run already uses several cores
        s = _sessions.get(name)
        if s is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = max(1, min(6, (os.cpu_count() or 4) // 2))
            o.log_severity_level = 3
            path = best_path() if name == "best" else SMALL
            s = _sessions[name] = ort.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])
        return s.run(None, {s.get_inputs()[0].name: data})[0][0, 0]


def subject_mask(im: Image.Image, best: bool = False) -> Image.Image:
    """Greyscale mask the size of `im`: white = subject."""
    import numpy as np
    side, mean, std = (1024, (0.5, 0.5, 0.5), (1.0, 1.0, 1.0)) if best else \
        (320, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225))
    a = np.asarray(im.convert("RGB").resize((side, side), Image.LANCZOS), np.float32)
    a = (a / max(float(a.max()), 1.0) - np.float32(mean)) / np.float32(std)
    m = _run("best" if best else "small", a.transpose(2, 0, 1)[None].astype(np.float32))
    lo, hi = float(m.min()), float(m.max())
    if hi - lo < 1e-4:
        raise UserError("Couldn't find a subject in this picture.")
    m = np.clip(((m - lo) / (hi - lo) - 0.06) / 0.88, 0, 1)      # drop the faint haze both leave
    return Image.fromarray((m * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS)


def compose(im: Image.Image, mask: Image.Image, color: str | None = None) -> Image.Image:
    """`im` with everything outside `mask` transparent, or painted `color`."""
    from PIL import ImageChops
    rgba = im.convert("RGBA")
    if mask.size != im.size:
        mask = mask.resize(im.size, Image.LANCZOS)
    rgba.putalpha(ImageChops.multiply(rgba.getchannel("A"), mask))      # keep what was already clear
    if color is None:
        return rgba
    base = Image.new("RGBA", im.size, color)
    base.alpha_composite(rgba)
    return base.convert("RGB")
