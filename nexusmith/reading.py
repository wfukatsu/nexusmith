"""Local text and OCR extraction. Image-derived numbers always need review."""

import csv
import os
import re
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from PIL import Image

from .brief import Problem, require


def tool(name, args, data, limit=8_000_000):
    exe = shutil.which(name)
    require(exe, "READER_UNAVAILABLE", name, "unsupported")
    with TemporaryFile() as output:
        try:
            proc = subprocess.run(
                [exe, *args],
                check=False,
                input=data,
                stdout=output,
                stderr=subprocess.DEVNULL,
                timeout=45,
                env={"PATH": os.defpath, "LANG": "C", "OMP_THREAD_LIMIT": "1"},
            )
        except subprocess.TimeoutExpired:
            raise Problem("READER_TIMEOUT", name) from None
        require(proc.returncode == 0 and output.tell() <= limit, "UNREADABLE_FILE", name)
        output.seek(0)
        return output.read()


def recognize(data, page, language):
    require(re.fullmatch(r"[A-Za-z0-9_+]{1,40}", language), "INVALID_LANGUAGE")
    try:
        with Image.open(BytesIO(data)) as image:
            require(
                image.width * image.height <= 25_000_000 and getattr(image, "n_frames", 1) == 1,
                "IMAGE_TOO_LARGE",
            )
            image.verify()
    except (ValueError, OSError, Image.DecompressionBombError):
        raise Problem("UNREADABLE_FILE") from None
    raw = tool("tesseract", ["stdin", "stdout", "-l", language, "--psm", "6", "tsv"], data)
    groups = {}
    for word in csv.DictReader(raw.decode().splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE):
        if word["level"] == "5" and word["text"].strip():
            key = (word["block_num"], word["par_num"], word["line_num"])
            groups.setdefault(key, []).append(word)
    require(groups, "OCR_EMPTY", str(page))
    for i, group in enumerate(groups.values(), 1):
        left = min(int(w["left"]) for w in group)
        top = min(int(w["top"]) for w in group)
        right = max(int(w["left"]) + int(w["width"]) for w in group)
        bottom = max(int(w["top"]) + int(w["height"]) for w in group)
        score = int(min(float(w["conf"]) for w in group))
        yield (
            f"page-{page}/ocr-{i}/box-{left},{top},{right},{bottom}/confidence-{score}",
            " ".join(w["text"] for w in group),
        )


def read_pages(data, ext, language="eng"):
    if ext != ".pdf":
        yield from recognize(data, 1, language)
        return
    info = tool("pdfinfo", ["-"], data).decode(errors="replace")
    count = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
    require(count and 0 < int(count[1]) <= 100, "INVALID_PAGE_COUNT")
    raw = tool("pdftotext", ["-layout", "-enc", "UTF-8", "-", "-"], data).decode()
    pages = raw.split("\f")
    for page in range(1, int(count[1]) + 1):
        text = pages[page - 1] if page <= len(pages) else ""
        if not text.strip():
            with TemporaryDirectory() as folder:
                prefix = Path(folder) / "page"
                tool(
                    "pdftoppm",
                    [
                        "-scale-to",
                        "2200",
                        "-singlefile",
                        "-png",
                        "-f",
                        str(page),
                        "-l",
                        str(page),
                        "-",
                        str(prefix),
                    ],
                    data,
                )
                yield from recognize(prefix.with_suffix(".png").read_bytes(), page, language)
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            if line.strip():
                yield f"page-{page}/line-{line_no}", line.strip()
