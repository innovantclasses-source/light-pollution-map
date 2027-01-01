"""Checks a night-sky photo and measures a few simple things with OpenCV.
This is rule-based computer vision. It is NOT a trained AI model and NOT a calibrated light meter."""
import hashlib
import io
import math
from datetime import datetime

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_BYTES = 15 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 60_000_000


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) and v > 0 else None
    except Exception:
        return None


def read_exif(img):
    out = {"taken": None, "exposure": None, "iso": None, "fnumber": None}
    try:
        exif = img.getexif()
        sub = exif.get_ifd(0x8769)
        stamp = sub.get(36867) or exif.get(306)
        if stamp:
            out["taken"] = datetime.strptime(str(stamp)[:19], "%Y:%m:%d %H:%M:%S")
        out["exposure"] = _num(sub.get(33434))
        iso = sub.get(34855)
        out["iso"] = _num(iso[0] if isinstance(iso, tuple) else iso)
        out["fnumber"] = _num(sub.get(33437))
    except Exception:
        pass
    return out


def open_photo(data):
    """Returns (upright RGB image without metadata, exif dict). Raises ValueError if unusable."""
    if len(data) > MAX_BYTES:
        raise ValueError("The file is larger than 15 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ("JPEG", "PNG", "MPO"):
            raise ValueError("Please upload a JPG or PNG. iPhone HEIC files must be converted first.")
        exif = read_exif(img)
        img = ImageOps.exif_transpose(img).convert("RGB")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("This file could not be read as a photo.") from exc
    if min(img.size) < 600:
        raise ValueError("The photo is too small. Upload the original, not a thumbnail or screenshot.")
    return img, exif


def fingerprint(img):
    return hashlib.sha256(img.tobytes()).hexdigest()


def clean_jpeg(img):
    """Re-encode so that GPS position and all other metadata are removed."""
    copy = img.copy()
    copy.thumbnail((1600, 1600))
    buf = io.BytesIO()
    copy.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def measure(img, exif):
    work = img.copy()
    work.thumbnail((2400, 2400))
    gray = cv2.cvtColor(np.asarray(work), cv2.COLOR_RGB2GRAY)
    median = float(np.median(gray))

    # Bright parts (lamps, buildings, lit cloud edges) are masked out before counting stars.
    glare = cv2.GaussianBlur(gray, (0, 0), 8) > min(210.0, median + 60)
    sky = ~glare

    tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    values = tophat[sky] if sky.any() else tophat.ravel()
    threshold = max(22.0, float(values.mean() + 6 * values.std()))
    mask = ((tophat > threshold) & sky).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    stars = 0
    for i in range(1, n):
        _, _, w, h, area = stats[i]
        if 2 <= area <= 60 and max(w, h) <= 2.5 * min(w, h):   # small and roughly round
            stars += 1

    bg_index = None
    if exif["exposure"] and exif["iso"] and exif["fnumber"] and sky.any():
        linear = (float(np.median(gray[sky])) / 255.0) ** 2.2
        bg_index = round(math.log10(max(linear, 1e-5) * exif["fnumber"] ** 2 / (exif["exposure"] * exif["iso"])), 2)

    return {"stars": stars, "median": round(median, 1), "sky_fraction": round(float(sky.mean()), 2),
            "bg_index": bg_index}


def problems(kind, result, observed_at, cloud, moon, now):
    """Reasons a photo cannot count towards the map. An empty list means it can."""
    out = []
    if observed_at > now:
        out.append("The date and time are in the future.")
    if 6 <= observed_at.hour < 19:
        out.append("The time is in daytime or twilight. Observe after 7 pm and before 6 am.")
    if result["median"] > 150:
        out.append("The picture is too bright. It looks like daylight or an over-exposed shot.")
    if kind == "sky":
        if result["sky_fraction"] < 0.6:
            out.append("Lamps or buildings fill too much of the frame. Point straight up.")
        if cloud != "Clear (0 to 25%)":
            out.append("It was too cloudy for a comparable reading.")
        if moon:
            out.append("The Moon was up. Try again on a night without it.")
    return out
