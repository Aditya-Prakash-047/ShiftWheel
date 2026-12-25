"""Turns 'what just happened' into a short, useful summary for the notification:
sizes saved, new dimensions, pages, fields removed…"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .util import category, file_size, human_size


@dataclass
class Result:
    title: str
    detail: str
    outs: list[Path]
    srcs: list[Path] = field(default_factory=list)
    good: str = ""     # highlighted figure, e.g. "−75%"
    undoable: bool = True   # False when the "outputs" are the user's own files (Move)
    undo: Callable[[], int] | None = None   # another way back than the Recycle Bin (Move, Rename)

    @property
    def thumb(self) -> Path | None:
        for o in self.outs:
            if category(o) == "image":
                return o
        return None


def dims(path: Path) -> tuple[int, int] | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def pages(path: Path) -> int | None:
    try:
        from .convert import fitz
        with fitz.open(path) as d:
            return d.page_count
    except Exception:
        return None


def size_change(before: int, after: int) -> tuple[str, str]:
    """('2.4 MB → 610 KB', '75% smaller') — second part empty if no meaningful change."""
    text = f"{human_size(before)} → {human_size(after)}"
    if before <= 0:
        return text, ""
    pct = (1 - after / before) * 100
    if pct >= 1:
        return text, f"{pct:.0f}% smaller"
    if pct <= -1:
        return text, f"{-pct:.0f}% larger"
    return text, "same size"


def _dim_str(d) -> str:
    return f"{d[0]}×{d[1]}" if d else ""


def summarize(action: str, srcs: list, outs: list, extra: str = "") -> Result:
    srcs = [Path(s) for s in srcs]
    outs = [Path(o) for o in outs if o]
    if not outs:
        title = action.partition(":")[2] or action
        return Result(f"{title} sent" if extra.startswith("Sent") else title, extra or "Nothing was written", [], srcs)
    src = srcs[0] if srcs else outs[0]
    before = sum(file_size(s) for s in srcs if s.is_file())
    after = sum(file_size(o) for o in outs if o.is_file())
    kind, _, name = action.partition(":")
    o0 = outs[0]
    good = ""

    if kind == "convert":
        fmt = name
        if len(srcs) > 1 and len(outs) == 1:
            title = f"{len(srcs)} files → 1 {fmt}"
        elif len(outs) > 1 and len(srcs) == 1:
            n = pages(src)
            title = f"{n or len(outs)} pages → {len(outs)} {fmt}s"
        elif len(outs) > 1:
            title = f"{len(outs)} files → {fmt}"
        else:
            title = f"{src.suffix.lstrip('.').upper()} → {fmt}"
        bits = [o0.name if len(outs) == 1 else f"{o0.parent.name}/{o0.name} …"]
        d = dims(o0) if category(o0) == "image" else None
        if d:
            bits.append(_dim_str(d))
        if o0.suffix.lower() == ".pdf":
            n = pages(o0)
            if n:
                bits.append(f"{n} page{'s' if n != 1 else ''}")
        bits.append(human_size(after))
        return Result(title, " · ".join(bits), outs, srcs)

    if name == "Compress":
        sizes, verdict = size_change(before, after)
        title = f"Compressed {len(srcs)} files" if len(srcs) > 1 else "Compressed"
        if verdict.endswith("larger") or verdict == "same size":
            verdict = "already well compressed"
        return Result(title, sizes + (f" · {extra}" if extra else ""), outs, srcs, good=verdict)

    if name in ("Crop", "Resize", "Edit"):
        d0, d1 = dims(src), dims(o0)
        verb = {"Crop": "Cropped", "Resize": "Resized", "Edit": "Edited"}[name]
        if len(outs) > 1:
            return Result(f"{verb} {len(outs)} images", f"{human_size(before)} → {human_size(after)}", outs, srcs)
        detail = f"{_dim_str(d0)} → {_dim_str(d1)}" if d0 and d1 and d0 != d1 else _dim_str(d1)
        if extra:
            detail += f" · {extra}"
        return Result(verb, f"{detail} · {o0.name}", outs, srcs)

    if name == "Add BG":
        return Result("Background added", f"{_dim_str(dims(o0))} PNG · {human_size(after)} · {o0.name}", outs, srcs)

    if name == "Annotate":
        return Result("Annotated", f"{extra} · {o0.name}" if extra else o0.name, outs, srcs)

    if name == "Redact":
        return Result("Redacted", f"{extra} · {o0.name}" if extra else o0.name, outs, srcs,
                      good="burned into pixels")

    if name == "Metadata":
        return Result("Metadata removed", f"{extra} · {o0.name}" if extra else o0.name, outs, srcs,
                      good="private copy")

    if name == "Split":
        kind = "PDFs" if o0.suffix.lower() == ".pdf" else "pieces"
        where = f"{o0.parent.name}/" if o0.suffix.lower() != ".pdf" else f"{o0.name} …"
        return Result(f"Split into {len(outs)} {kind}", where, outs, srcs)

    if name == "Merge" and o0.suffix.lower() != ".pdf":
        return Result(f"Joined {len(srcs)} clips", f"{o0.name} · {human_size(after)}", outs, srcs)

    if name == "Merge":
        n = pages(o0)
        return Result(f"Merged {len(srcs)} PDFs", f"{n} pages · {human_size(after)} · {o0.name}", outs, srcs)

    if name == "Rotate":
        n = pages(o0)
        return Result("Rotated 90°", f"{n} page{'s' if n != 1 else ''} · {o0.name}", outs, srcs)

    if name == "Protect":
        return Result("Password protected", f"AES-256 · {o0.name}", outs, srcs, good="encrypted")

    if name == "Extract":
        return Result(f"Extracted {len(outs)} image{'s' if len(outs) != 1 else ''}",
                      f"{o0.parent.name}/ · {human_size(after)}", outs, srcs)

    # ---- ShiftWheel additions
    if name == "Unpack":
        n = sum(1 for o in outs for f in o.rglob("*") if f.is_file()) if o0.is_dir() else len(outs)
        return Result("Unpacked", f"{n} file{'s' if n != 1 else ''} → {o0.name}/", outs, srcs)
    if name == "Move":
        return Result(f"Moved {len(outs)} item{'s' if len(outs) != 1 else ''}", extra or o0.parent.name, outs, srcs,
                      undoable=False, undo=_put_back(srcs, outs))
    if name == "Rename":
        from . import rename

        def undo() -> int:
            return len(rename.apply(list(zip(outs, srcs))))
        title = f"Renamed {len(outs)} items" if len(outs) > 1 else "Renamed"
        return Result(title, f"{src.name} → {o0.name}" + (" …" if len(outs) > 1 else ""), outs, srcs,
                      undoable=False, undo=undo)
    if name == "Make QR":
        return Result("QR code ready", f"{extra} · {o0.name}", outs, srcs, good="scan checked")
    if name == "Unlock":
        return Result("Password removed", f"{o0.name} · {human_size(after)}", outs, srcs, good="unlocked copy")
    if name == "Exam photo":
        return Result("Ready to upload", f"{extra} · {o0.name}", outs, srcs, good=human_size(after))
    if name == "Duplicate":
        return Result("Duplicated", f"{o0.name}" + (f" · {len(outs)} items" if len(outs) > 1 else ""), outs, srcs)
    if name == "Zip":
        sizes, verdict = size_change(sum(_tree_size(s) for s in srcs), after)
        return Result("Compressed into an archive", f"{o0.name} · {sizes}", outs, srcs, good=verdict)
    if name in ("ID Card", "Passport", "Scan", "Print"):
        title = {"ID Card": "ID card sheet ready", "Passport": "Passport photo sheet ready",
                 "Scan": "Scanned to PDF", "Print": "Print layout saved"}[name]
        good = "true size" if name in ("ID Card", "Passport") else ""
        bits = [b for b in (extra, o0.name, human_size(after)) if b]
        return Result(title, " · ".join(bits), outs, srcs, good=good)
    if name in ("Trim", "GIF", "Speed", "Mute", "Rotate", "Normalize", "Snapshot", "Text", "OCR", "Collage",
                "Organize", "Channels", "Bleep", "Visualize", "Silence", "Sign", "Number", "Remove BG"):
        title = {"Trim": "Trimmed", "GIF": "GIF made", "Speed": "Speed changed", "Mute": "Sound removed",
                 "Rotate": "Rotated 90°", "Normalize": "Loudness evened out", "Snapshot": "Frame saved",
                 "Text": "Text saved", "OCR": "Now searchable", "Collage": "Collage made",
                 "Organize": "Pages organized", "Channels": "Channels converted", "Bleep": "Bleeped",
                 "Visualize": "Video made", "Silence": "Silence trimmed", "Sign": "Signed",
                 "Number": "Page numbers added", "Remove BG": "Background removed"}[name]
        bits = [b for b in (extra, o0.name, human_size(after)) if b]
        return Result(title, " · ".join(bits), outs, srcs)

    # generic
    return Result(name or action, f"{o0.name} · {human_size(after)}", outs, srcs)


def _put_back(srcs: list[Path], outs: list[Path]) -> Callable[[], int] | None:
    """Undo for Move. Not across drives: that copies, which can take minutes."""
    from .fileops import put_back
    if len(srcs) != len(outs) or srcs == outs or any(a.drive.lower() != b.drive.lower() for a, b in zip(srcs, outs)):
        return None
    return lambda: put_back(outs, srcs)


def _tree_size(p: Path) -> int:
    p = Path(p)
    if p.is_dir():
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return file_size(p)
