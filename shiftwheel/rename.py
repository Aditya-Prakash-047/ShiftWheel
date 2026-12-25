"""Renaming many files at once: work out the new names first (the window shows them), then rename
in two steps so that swapping names (a → b, b → a) works, and undo is possible."""
from __future__ import annotations

import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .saveas import clean_name
from .util import UserError


@dataclass
class Rules:
    base: str = ""            # "" keeps each file's own name
    find: str = ""
    replace: str = ""
    add: str = "none"         # none / number / date
    before: bool = False      # the number or date goes in front
    start: int = 1
    digits: int = 1           # at least this many (1 → 01)
    case: str = "keep"        # keep / lower / upper / title
    order: str = "name"       # name / date / dropped


def natural(name: str) -> list:
    """img2 before img10."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", name.lower()) if x]


def taken(path: Path) -> float:
    """When a photo was taken, else when the file was last changed."""
    if path.suffix.lower() in (".jpg", ".jpeg", ".heic", ".tif", ".tiff", ".png", ".webp"):
        try:
            from PIL import Image
            with Image.open(path) as im:
                ex = im.getexif()
                v = ex.get_ifd(0x8769).get(0x9003) or ex.get(0x0132)
            return time.mktime(time.strptime(str(v)[:19], "%Y:%m:%d %H:%M:%S"))
        except Exception:  # noqa: BLE001 - no date inside
            pass
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def ordered(paths, order: str) -> list[Path]:
    paths = [Path(p) for p in paths]
    if order == "name":
        return sorted(paths, key=lambda p: natural(p.name))
    if order == "date":
        return sorted(paths, key=lambda p: (taken(p), natural(p.name)))
    return paths


def split(p: Path) -> tuple[str, str]:
    """(name, extension): folders have no extension."""
    return (p.name, "") if p.is_dir() else (p.stem, p.suffix)


def plan(paths, r: Rules) -> list[tuple[Path, Path]]:
    """[(file, its new path)] in numbering order. Extensions never change."""
    files = ordered(paths, r.order)
    width = max(r.digits, len(str(r.start + len(files) - 1)) if r.digits > 1 else 1)
    out = []
    for i, p in enumerate(files):
        stem, ext = split(p)
        name = r.base.strip() or stem
        if r.find:
            name = re.sub(re.escape(r.find), lambda _m: r.replace, name, flags=re.IGNORECASE)
        if r.case != "keep":
            name = {"lower": str.lower, "upper": str.upper, "title": _title}[r.case](name)
        extra = {"number": f"{r.start + i:0{width}d}",
                 "date": time.strftime("%Y-%m-%d", time.localtime(taken(p))) if r.add == "date" else ""}.get(r.add, "")
        if extra:
            name = f"{extra} {name}" if r.before else f"{name} {extra}"
        out.append((p, p.with_name(clean_name(re.sub(r"\s+", " ", name)) + ext)))
    # a new name shared by several (a custom name with only a date…): number the later ones
    if r.base.strip() or r.add != "none" or r.find or r.case != "keep":
        used: set[str] = set()
        for k, (p, new) in enumerate(out):
            stem, ext = split(new) if not p.is_dir() else (new.name, "")
            n, cand = 2, new
            while _key(cand) in used:
                cand = new.with_name(f"{stem} ({n}){ext}")
                n += 1
            used.add(_key(cand))
            out[k] = (p, cand)
    return out


def _title(s: str) -> str:
    return re.sub(r"[^\W\d_]+('[^\W\d_]+)?", lambda m: m[0][0].upper() + m[0][1:].lower(), s)


def _key(p: Path) -> str:
    """Names that differ only in capitals are one file on Windows and Macs."""
    return os.path.normcase(str(p)).casefold()


def problems(moves: list[tuple[Path, Path]]) -> dict[Path, str]:
    """{file: why it can't have that name}."""
    going = {_key(p) for p, _ in moves}
    bad = {}
    for p, new in moves:
        if not split(new)[0].strip(". ") or new.name.startswith(".") and not p.name.startswith("."):
            bad[p] = "no name left"
        elif _key(new) not in going and new.exists():
            bad[p] = "that name is taken"
    return bad


def apply(moves: list[tuple[Path, Path]]) -> list[Path]:
    """Rename them all, or none: if one fails (open in another program…), the rest are put back."""
    todo = [(p, new) for p, new in moves if p.name != new.name]
    if problems(moves):
        raise UserError("Some of the new names are already taken.")
    tag = uuid.uuid4().hex[:8]
    done: list[tuple[Path, Path]] = []          # (where it is now, where it was)
    try:
        middle = []
        for i, (p, new) in enumerate(todo):
            tmp = p.with_name(f"~{tag}-{i}")
            os.rename(p, tmp)
            done.append((tmp, p))
            middle.append((tmp, new, p))
        for k, (tmp, new, p) in enumerate(middle):
            if new.exists():
                raise FileExistsError(new.name)
            os.rename(tmp, new)
            done[k] = (new, p)
    except OSError as e:
        stuck = []
        for now, was in reversed(done):
            try:
                os.rename(now, was)
            except OSError:
                stuck.append(f"{was.name} is now {now.name}")
        if stuck:
            raise UserError("Stopped part way: " + "; ".join(stuck[:3])) from e
        raise UserError(f"Nothing was renamed. {Path(getattr(e, 'filename', None) or str(e)).name} may be open in "
                        "another program.") from e
    return [new for _, new in moves]
