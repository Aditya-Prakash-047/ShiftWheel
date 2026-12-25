"""Which slices each wheel can show, and the user's own order and hidden slices (Settings → Wheel).

Stored as {"image/Tools": {"order": [labels], "hidden": [labels]}, …}. A slice added by an update
isn't in a saved order yet: it appears where it would by default, so nothing new goes missing."""
from __future__ import annotations

# clockwise from 12 o'clock, core actions first, then ShiftWheel's extras
IMAGE_TOOLS = ["Compress", "Metadata", "Edit", "Annotate", "Remove BG", "Add BG", "Crop", "Redact", "Resize", "Text"]
PDF_TOOLS = ["Compress", "Split", "Rotate", "Organize", "Sign", "Protect", "Extract", "Number", "Metadata", "OCR"]
VIDEO_TOOLS = ["Compress", "Trim", "Crop", "Split", "Snapshot", "Speed", "Mute", "Redact", "Rotate", "Metadata"]
AUDIO_TOOLS = ["Trim", "Compress", "Normalize", "Speed", "Channels", "Bleep", "Visualize", "Silence", "Metadata"]
IMAGE_PRINT = ["ID Card", "Passport", "Exam photo", "Scan", "Print"]
PDF_PRINT = ["Print", "ID Card", "Scan"]
# The Actions wheel: Share and the core file actions, plus ShiftWheel's extras
FILE_ACTIONS = ["Share", "Float", "Copy", "Move", "Rename", "Copy path", "Terminal", "Show", "SHA-256", "Duplicate"]
# shown only when they fit what was dropped
WHEN = {"QR code": "when the picture has one", "Collage": "for several images",
        "Merge": "for several files"}

# the wheels Settings offers: (key, name)
WHEELS = [("image/Tools", "Images · Tools"), ("image/Convert", "Images · Convert"), ("image/Print", "Images · Print"),
          ("pdf/Tools", "PDFs · Tools"), ("pdf/Convert", "PDFs · Convert"), ("pdf/Print", "PDFs · Print"),
          ("video/Tools", "Videos · Tools"), ("video/Convert", "Videos · Convert"),
          ("audio/Tools", "Audio · Tools"), ("audio/Convert", "Audio · Convert"),
          ("any/Actions", "Every file · Actions")]


def key_for(cat: str | None, ring: str) -> str:
    return "any/Actions" if ring == "Actions" else f"{cat}/{ring}"


def catalog(key: str) -> list[str]:
    """Every slice this wheel can show, in the default order."""
    if key.endswith("/Convert"):
        from . import convert, media
        return list({"image": convert.IMAGE_TARGETS, "pdf": convert.PDF_TARGETS, "video": media.VIDEO_TARGETS,
                     "audio": media.AUDIO_TARGETS}[key.split("/")[0]])
    return list({"image/Tools": IMAGE_TOOLS + ["Collage", "QR code"], "image/Print": IMAGE_PRINT,
                 "pdf/Tools": PDF_TOOLS[:3] + ["Merge"] + PDF_TOOLS[3:], "pdf/Print": PDF_PRINT,
                 "video/Tools": VIDEO_TOOLS + ["Merge"], "audio/Tools": AUDIO_TOOLS + ["Merge"],
                 "any/Actions": FILE_ACTIONS}[key])


def _entry(prefs: dict, key: str) -> tuple[list[str], set[str]]:
    e = prefs.get(key) if isinstance(prefs, dict) else None
    if not isinstance(e, dict):
        return [], set()

    def names(field):
        v = e.get(field)
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
    return names("order"), set(names("hidden"))


def ordered(labels: list[str], order: list[str]) -> list[str]:
    """`labels` (in default order) sorted the user's way; ones `order` doesn't know follow the
    slice they follow by default."""
    out = [x for x in order if x in labels]
    for i, x in enumerate(labels):
        if x not in out:
            prev = next((y for y in reversed(labels[:i]) if y in out), None)
            out.insert(out.index(prev) + 1 if prev is not None else 0, x)
    return out


def layout(prefs: dict, key: str) -> list[tuple[str, bool]]:
    """[(slice, shown)] for Settings: the whole wheel in the user's order."""
    order, hidden = _entry(prefs, key)
    return [(x, x not in hidden) for x in ordered(catalog(key), order)]


def arrange(prefs: dict, cat: str | None, rings: dict[str, list]) -> dict[str, list]:
    """The rings with the user's order and without the slices they hid. A ring with everything
    hidden is left out; if that would leave no wheel at all, nothing is hidden."""
    if not prefs:
        return rings
    out = {}
    for ring, items in rings.items():
        order, hidden = _entry(prefs, key_for(cat, ring))
        by = {i.label: i for i in items}
        out[ring] = [by[x] for x in ordered(list(by), order) if x not in hidden]
    return out if any(out.values()) else rings
