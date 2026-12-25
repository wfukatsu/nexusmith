"""An editable scale model and silent rotating comparison of like quantities."""

import json
import math
import shutil
from fractions import Fraction
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from .brief import require

FACES = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def scene(spec, report):
    items = []
    for key in spec["metrics"]:
        row = report["rows"][key]
        items.append(
            {"id": key, "label": row["label"], "unit": row["unit"], "value": row["exact"], "text": row["display"]}
        )
    for item in items:
        peak = max(abs(Fraction(v["value"])) for v in items if v["unit"] == item["unit"])
        item["height"] = 3 * float(Fraction(item["value"]) / (peak or 1))
    return {
        "scale": "For each unit, the largest absolute value has a height of 3. Negative values extend downward.",
        "metrics": items,
        "fps": 24,
        "shots": [{"frames": 72, "start": -24, "end": 22}, {"frames": 72, "start": 22, "end": 0}],
    }


def geometry(items):
    for i, item in enumerate(items):
        x = 2.4 * (i - (len(items) - 1) / 2)
        yield [
            (x + dx, y, z)
            for y in sorted((0, item["height"]))
            for dx, z in [(-0.72, 0.72), (0.72, 0.72), (0.72, -0.72), (-0.72, -0.72)]
        ]


def model(data):
    lines = ["# nexusmith / y up / units and scale in scene.json"]
    for i, vertices in enumerate(geometry(data["metrics"])):
        lines.append("o " + data["metrics"][i]["id"])
        lines.extend(f"v {x:.7f} {y:.7f} {z:.7f}" for x, y, z in vertices)
        lines.extend("f " + " ".join(str(8 * i + j + 1) for j in face) for face in FACES)
    return ("\n".join(lines) + "\n").encode()


def frame(data, angle):
    items = data["metrics"]
    im = Image.new("RGB", (1280, 720), "#0F2538")
    draw = ImageDraw.Draw(im)
    title = ImageFont.load_default(size=34)
    body = ImageFont.load_default(size=23)
    draw.text((64, 42), "NEXUSMITH     /     SCENARIO METRICS", font=title, fill="#CBF7E9")
    draw.text(
        (64, 94),
        "Relative scale per unit    /    See scene.json for labels and units",
        font=body,
        fill="#B1CBD4",
    )
    c, s = math.cos(angle), math.sin(angle)
    bottom = min([i["height"] for i in items] + [0])
    top = max([i["height"] for i in items] + [0])
    zoom = min(112, 350 / max(1, top - bottom))

    def project(x, y, z):
        depth = x * s + z * c
        return (
            640 + zoom * (x * c - z * s),
            360 + zoom * (0.32 * depth - 0.94 * (y - (top + bottom) / 2)),
            depth + 0.32 * y,
        )

    draw.line([project(x, 0, 0)[:2] for x in (-4, 4)], fill="#648297", width=2)
    polygons = []
    for item, vertices in zip(items, geometry(items)):
        points = [project(*v) for v in vertices]
        colors = (
            ("#47CCAD", "#277F7D", "#92E7CD") if item["height"] >= 0 else ("#E98559", "#A45043", "#FFC6A0")
        )
        for i, face in enumerate(FACES):
            polygon = [points[j] for j in face]
            polygons.append(
                (sum(v[2] for v in polygon), [v[:2] for v in polygon], colors[2 if i < 2 else i % 2])
            )
    for _, polygon, color in sorted(polygons):
        draw.polygon(polygon, fill=color)
    for i, item in enumerate(items):
        label = item["id"] + "    " + item["text"].split(" ")[0]
        draw.text(
            (640 + (i - (len(items) - 1) / 2) * 370, 648), label, font=body, fill="white", anchor="mm"
        )
    return im.tobytes()


def visualize(spec, report):
    ffmpeg = shutil.which("ffmpeg")
    require(ffmpeg, "MISSING_FFMPEG", "comparison.mp4", "unsupported")
    data = scene(spec, report)
    with TemporaryDirectory() as tmp:
        target = Path(tmp) / "comparison.mp4"
        with Popen(
            [
                ffmpeg,
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                "1280x720",
                "-r",
                str(data["fps"]),
                "-i",
                "-",
                "-an",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(target),
            ],
            stdin=PIPE,
            stderr=DEVNULL,
        ) as encoder:
            for shot in data["shots"]:
                for i in range(shot["frames"]):
                    t = (1 - math.cos(math.pi * i / (shot["frames"] - 1))) / 2
                    encoder.stdin.write(
                        frame(data, math.radians(shot["start"] * (1 - t) + shot["end"] * t))
                    )
            encoder.stdin.close()
            require(encoder.wait(timeout=60) == 0, "ENCODER_FAILED", status="failed")
        return {
            "scene.json": json.dumps(data, ensure_ascii=False, indent=2).encode(),
            "model.obj": model(data),
            "comparison.mp4": target.read_bytes(),
        }
