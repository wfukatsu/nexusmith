"""Choose an installed face that actually draws every glyph. Font files stay on the host."""

import os
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from .brief import Problem


@lru_cache(maxsize=1)
def local_faces():
    """Prefer Japanese faces. Fontconfig is optional and receives no project text."""
    paths = [
        Path.home() / "Library/Fonts/NotoSansJP-Regular.ttf",
        Path("/Library/Fonts/NotoSansJP-Regular.ttf"),
        Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansJP-Regular.ttf"),
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/YuGothM.ttc",
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/meiryo.ttc",
    ]
    system = Path("/System/Library/Fonts")
    if system.is_dir():
        paths[2:2] = sorted(system.glob("* W3.ttc"))
    faces = [(str(path), 0) for path in paths if path.is_absolute() and path.is_file()]
    try:
        raw = subprocess.run(
            ["fc-match", "-s", "-f", "%{file}\t%{index}\n", "sans-serif:lang=ja"],
            check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
        ).stdout.decode(errors="replace")
    except (OSError, subprocess.SubprocessError):
        raw = ""
    for line in raw.splitlines()[:40]:
        path, _, index = line.rpartition("\t")
        if index.isdigit() and Path(path).is_absolute() and Path(path).is_file():
            faces.append((path, int(index)))
    return tuple(dict.fromkeys(faces))


@lru_cache(maxsize=32)
def load_face(path, index, size):
    return ImageFont.truetype(path, size=size, index=index)


@lru_cache(maxsize=4096)
def supports(font, char):
    if char.isspace():
        return True
    # FreeType renders unavailable code points as the font's .notdef glyph. A
    # positive width, bounding rectangle or non-empty mask alone proves nothing.
    mask = font.getmask(char)
    missing = font.getmask("\U0010ffff")
    return bool(mask.getbbox()) and (mask.size != missing.size or bytes(mask) != bytes(missing))


def font_for(text, default, target):
    if text.isascii():
        return default
    required = set(text)
    if all(supports(default, char) for char in required):
        return default
    for path, index in local_faces():
        try:
            face = load_face(path, index, default.size)
            if all(supports(face, char) for char in required):
                return face
        except (OSError, ValueError, OverflowError):
            continue
    raise Problem("MISSING_GLYPH", target)
