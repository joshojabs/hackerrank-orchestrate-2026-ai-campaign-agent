from pathlib import Path
from PIL import Image
from io import BytesIO
import subprocess, os, re
from functools import lru_cache

DATA = (Path(__file__).resolve().parents[1] / "dataset").resolve()

ocr_count = 0


# Keep only recent lossless frames so OCR and CLIP can share a decode.


def decode_frame(f, ms):
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-ss",
            str(ms / 1000),
            "-i",
            str(f),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "ppm",
            "-",
        ],
        timeout=15,
    )
    return raw


# Only the opening frame is read by both consumers.
frame_bytes = lru_cache(maxsize=3)(decode_frame)


@lru_cache(None)
def inspect_media(path, ms=0):
    if not path:
        return ""
    if len(path.splitlines()) > 1:
        return " | ".join(inspect_media(p, ms) for p in path.splitlines())
    f = (DATA / path).resolve()
    if not f.is_relative_to(DATA / "media"):
        raise ValueError(path)
    video = f.suffix == ".mp4"
    if video:
        raw = frame_bytes(f, ms)
        if not raw:
            return "Frame unavailable"
        im = Image.open(BytesIO(raw))
    else:
        im = Image.open(f)
    im = im.convert("RGB")
    im.thumbnail((900, 900))
    b = BytesIO()
    im.save(b, "PPM")
    global ocr_count
    ocr_count += 1
    words = subprocess.check_output(
        ["tesseract", "stdin", "stdout", "--psm", "11", "tsv"],
        input=b.getvalue(),
        stderr=subprocess.DEVNULL,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        timeout=20,
    ).decode()
    # Keep only high-confidence OCR words as review hints.
    hints = []
    for line in words.splitlines()[1:]:
        parts = line.split("\t", 11)
        if (
            len(parts) == 12
            and float(parts[10]) >= 90
            and any(c.isalpha() for c in parts[11])
        ):
            hints.append(parts[11])
    label = f"Sampled at {ms/1000:g}s" if video else "Still image"
    return label + (
        " · unverified OCR hint: " + " ".join(hints[:12]) if len(hints) >= 3 else ""
    )
