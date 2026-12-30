"""Photograph analysis.

Real pixel measurements, not decoration: a skin-tone segmentation finds the
subject, and from that region we measure skin/hair colour, face width-to-height
ratio, jaw and forehead proportions and the lighting of the shot. Those values
drive the parametric 3D avatar (skin, hair, eye colour, face proportions) and
are stored as appearance evidence with confidence.

Limitation, stated plainly: this is colour and proportion analysis of a 2D
photograph. It is not photogrammetry and cannot reconstruct a person's true
geometry. If OpenCV is installed we use its Haar cascade for a stronger face
box; otherwise we fall back to a documented YCbCr skin-segmentation heuristic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

try:  # optional
    import cv2  # type: ignore

    _CV2 = True
    _CASCADE = cv2.CascadeClassifier(
        str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    )
except Exception:  # pragma: no cover
    _CV2 = False
    _CASCADE = None


@dataclass
class ImageAnalysis:
    width: int = 0
    height: int = 0
    face_found: bool = False
    face_box: list[int] = field(default_factory=list)
    face_source: str = ""
    face_width_ratio: float = 0.0
    face_aspect: float = 0.0
    eye_row: int = 0
    jaw_ratio: float = 0.0
    forehead_ratio: float = 0.0
    skin_hex: str = ""
    hair_hex: str = ""
    eye_hex: str = ""
    lip_hex: str = ""
    brightness: float = 0.0
    contrast: float = 0.0
    warmth: float = 0.0
    background_hex: str = ""
    crop_path: str | None = None
    warnings: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "faceFound": self.face_found,
            "faceBox": self.face_box,
            "faceSource": self.face_source,
            "faceWidthRatio": round(self.face_width_ratio, 4),
            "faceAspect": round(self.face_aspect, 4),
            "eyeRow": self.eye_row,
            "jawRatio": round(self.jaw_ratio, 4),
            "foreheadRatio": round(self.forehead_ratio, 4),
            "skinHex": self.skin_hex,
            "hairHex": self.hair_hex,
            "eyeHex": self.eye_hex,
            "lipHex": self.lip_hex,
            "brightness": round(self.brightness, 4),
            "contrast": round(self.contrast, 4),
            "warmth": round(self.warmth, 4),
            "backgroundHex": self.background_hex,
            "cropPath": self.crop_path,
            "warnings": self.warnings,
            "confidence": round(self.confidence, 3),
        }


def _hex(rgb: np.ndarray | tuple[float, float, float]) -> str:
    values = np.clip(np.asarray(rgb, dtype=float), 0, 255).astype(int)
    return "#{:02x}{:02x}{:02x}".format(int(values[0]), int(values[1]), int(values[2]))


def _median_color(pixels: np.ndarray) -> str:
    if pixels.size == 0:
        return ""
    return _hex(np.median(pixels.reshape(-1, 3), axis=0))


def _largest_component(mask: np.ndarray) -> tuple[int, int, int, int, int]:
    """Iterative flood fill over a small boolean mask (no SciPy needed)."""
    height, width = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    best = (0, 0, 0, 0, 0)
    ys, xs = np.nonzero(mask)
    for start_y, start_x in zip(ys, xs):
        if visited[start_y, start_x]:
            continue
        stack = [(int(start_y), int(start_x))]
        visited[start_y, start_x] = True
        count = 0
        min_y = max_y = int(start_y)
        min_x = max_x = int(start_x)
        while stack:
            y, x = stack.pop()
            count += 1
            if y < min_y:
                min_y = y
            elif y > max_y:
                max_y = y
            if x < min_x:
                min_x = x
            elif x > max_x:
                max_x = x
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    stack.append((ny, nx))
        if count > best[4]:
            best = (min_x, min_y, max_x, max_y, count)
    return best


def _skin_mask(rgb: np.ndarray) -> np.ndarray:
    """Classic YCbCr skin-range segmentation with extra guard bands."""
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b
    mask = (
        (cb >= 77) & (cb <= 135)
        & (cr >= 133) & (cr <= 178)
        & (y >= 40)
        & (r > g)
        & (r > 20)
    )
    # Remove thin noise: require most of a 3x3 neighbourhood to be skin.
    padded = np.pad(mask.astype(np.uint8), 1)
    total = sum(
        padded[1 + dy:padded.shape[0] - 1 + dy, 1 + dx:padded.shape[1] - 1 + dx]
        for dy in (-1, 0, 1)
        for dx in (-1, 0, 1)
    )
    return total >= 5


def _cv_face_box(rgb: np.ndarray) -> tuple[int, int, int, int] | None:
    if not _CV2 or _CASCADE is None or _CASCADE.empty():
        return None
    gray = cv2.cvtColor(rgb[:, :, ::-1].astype(np.uint8), cv2.COLOR_BGR2GRAY)
    faces = _CASCADE.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(48, 48))
    if len(faces) == 0:
        return None
    x, y, w, h = max(faces, key=lambda box: int(box[2]) * int(box[3]))
    return int(x), int(y), int(w), int(h)


def analyze_image(path: Path, crop_dir: Path | None = None, tag: str = "photo") -> ImageAnalysis:
    analysis = ImageAnalysis()
    try:
        with Image.open(path) as handle:
            image = ImageOps.exif_transpose(handle).convert("RGB")
    except Exception as exc:
        analysis.warnings.append(f"Image could not be opened: {exc}")
        return analysis

    analysis.width, analysis.height = image.size
    if max(image.size) > 1024:
        image.thumbnail((1024, 1024), Image.LANCZOS)
    work = np.asarray(image)
    if work.ndim != 3 or work.shape[2] < 3:
        analysis.warnings.append("Unsupported colour layout.")
        return analysis
    work = work.astype(np.float32)
    height, width = work.shape[:2]

    luminance = 0.299 * work[:, :, 0] + 0.587 * work[:, :, 1] + 0.114 * work[:, :, 2]
    analysis.brightness = float(luminance.mean() / 255.0)
    analysis.contrast = float(luminance.std() / 255.0)
    analysis.warmth = float((work[:, :, 0].mean() - work[:, :, 2].mean()) / 255.0)

    face_box = _cv_face_box(work)
    if face_box:
        analysis.face_source = "opencv-haar"
    else:
        mask = _skin_mask(work)
        if mask.sum() < (height * width) * 0.008:
            analysis.warnings.append(
                "No face-like skin region found; using global colour statistics only."
            )
            analysis.background_hex = _median_color(work[::4, ::4])
            analysis.skin_hex = analysis.background_hex
            analysis.confidence = 0.2
            return analysis
        small = mask[::4, ::4]
        x0, y0, x1, y1, _ = _largest_component(small)
        if x1 <= x0 or y1 <= y0:
            analysis.warnings.append("Face segmentation produced an empty region.")
            return analysis
        face_box = (x0 * 4, y0 * 4, (x1 - x0 + 1) * 4, (y1 - y0 + 1) * 4)
        analysis.face_source = "ycbcr-skin-segmentation"

    x, y, w, h = face_box
    x = max(0, min(x, width - 1))
    y = max(0, min(y, height - 1))
    w = max(8, min(w, width - x))
    h = max(8, min(h, height - y))
    analysis.face_found = True
    analysis.face_box = [int(x), int(y), int(w), int(h)]
    analysis.face_width_ratio = float(w / width)
    analysis.face_aspect = float(w / h)

    face = work[y:y + h, x:x + w]
    face_mask = _skin_mask(face)
    face_pixels = face[face_mask] if face_mask.sum() > 40 else face.reshape(-1, 3)
    analysis.skin_hex = _median_color(face_pixels)

    # Hair: the band just above the face box (and its dark pixels inside the top 12%).
    top = max(0, y - int(h * 0.55))
    hair_band = work[top:y + int(h * 0.12), x:x + w]
    if hair_band.size:
        hair_luma = 0.299 * hair_band[:, :, 0] + 0.587 * hair_band[:, :, 1] + 0.114 * hair_band[:, :, 2]
        dark = hair_band[hair_luma < np.percentile(hair_luma, 35)]
        analysis.hair_hex = _median_color(dark) if dark.size > 20 else ""
    if not analysis.hair_hex:
        analysis.hair_hex = "#1b1714"

    # Eye colour: the pupils/iris sit in the upper part of the face box and are
    # markedly darker than the surrounding skin. We only accept the estimate when
    # that darkness test passes, otherwise we leave it unknown instead of
    # reporting skin colour as an eye colour.
    skin_luma = float(np.median(
        0.299 * face_pixels[:, 0] + 0.587 * face_pixels[:, 1] + 0.114 * face_pixels[:, 2]
    )) if face_pixels.size else 0.0
    upper_band = face[int(h * 0.05):int(h * 0.58), int(w * 0.12):int(w * 0.88)]
    if upper_band.size and skin_luma > 0:
        upper_luma = 0.299 * upper_band[:, :, 0] + 0.587 * upper_band[:, :, 1] + 0.114 * upper_band[:, :, 2]
        dark_pixels = upper_band[upper_luma < np.percentile(upper_luma, 12)]
        if dark_pixels.size > 24:
            dark_luma = float(np.median(
                0.299 * dark_pixels[:, 0] + 0.587 * dark_pixels[:, 1] + 0.114 * dark_pixels[:, 2]
            ))
            if dark_luma < 0.62 * skin_luma:
                analysis.eye_hex = _median_color(dark_pixels)
                analysis.eye_row = int(h * 0.3)

    # Lips: red-shifted, darker than skin, in the mid band of the face box.
    mid = face[int(h * 0.32):int(h * 0.85), int(w * 0.18):int(w * 0.82)]
    if mid.size and skin_luma > 0:
        redness = mid[:, :, 0] - (mid[:, :, 1] + mid[:, :, 2]) / 2.0
        mid_luma = 0.299 * mid[:, :, 0] + 0.587 * mid[:, :, 1] + 0.114 * mid[:, :, 2]
        candidates = mid[(redness >= np.percentile(redness, 97)) & (mid_luma < 0.86 * skin_luma)]
        if candidates.size > 24:
            analysis.lip_hex = _median_color(candidates)

    # Proportions: split the face into thirds using the skin mask's width profile.
    rows = np.nonzero(face_mask.any(axis=1))[0]
    if rows.size > 10:
        widths = face_mask.sum(axis=1).astype(float)
        band = max(1, rows.size // 3)
        upper = rows[:band]
        lower_band = rows[-band:]
        jaw_width = float(widths[lower_band].mean()) if lower_band.size else 0.0
        forehead_width = float(widths[upper].mean()) if upper.size else 0.0
        # Chin/jaw: walk down from the widest row until the silhouette narrows
        # sharply. For skin-segmentation boxes (which often include the neck) this
        # stops at the actual jaw instead of averaging in the neck or shoulders.
        peak_row = int(np.argmax(widths))
        peak_width = float(widths[peak_row]) or 1.0
        chin_row = rows[-1]
        for row in rows[peak_row:]:
            if widths[row] < peak_width * 0.55:
                chin_row = int(row)
                break
        if chin_row > peak_row + 4:
            sample_rows = rows[(rows >= peak_row) & (rows <= chin_row)]
            if sample_rows.size >= 4:
                tail = sample_rows[-max(3, sample_rows.size // 4):]
                jaw_width = float(widths[tail].mean())
                forehead_width = float(widths[upper].mean())
        peak = float(widths.max()) or 1.0
        analysis.jaw_ratio = float(np.clip(jaw_width / peak, 0.2, 1.2))
        analysis.forehead_ratio = float(np.clip(forehead_width / peak, 0.2, 1.2))

    # Background colour: corners of the frame.
    patch = max(8, min(width, height) // 12)
    corners = np.concatenate([
        work[:patch, :patch].reshape(-1, 3),
        work[:patch, -patch:].reshape(-1, 3),
        work[-patch:, :patch].reshape(-1, 3),
        work[-patch:, -patch:].reshape(-1, 3),
    ])
    analysis.background_hex = _median_color(corners)

    analysis.confidence = 0.82 if analysis.face_source == "opencv-haar" else 0.6
    if analysis.face_width_ratio < 0.08 or analysis.face_width_ratio > 0.95:
        analysis.warnings.append("Face occupies an unusual amount of the frame; check the crop.")

    if crop_dir is not None:
        crop_dir.mkdir(parents=True, exist_ok=True)
        pad = int(min(w, h) * 0.18)
        left = max(0, x - pad)
        upper = max(0, y - pad)
        right = min(width, x + w + pad)
        bottom = min(height, y + h + pad)
        try:
            crop = image.crop((left, upper, right, bottom))
            crop = crop.resize((320, 320), Image.LANCZOS)
            crop_path = crop_dir / f"{tag}_face.jpg"
            crop.save(crop_path, quality=88)
            analysis.crop_path = str(crop_path)
        except Exception as exc:
            analysis.warnings.append(f"Could not write face crop: {exc}")

    if analysis.brightness < 0.14:
        analysis.warnings.append("Photo is very dark; colour estimates may be unreliable.")
    if analysis.contrast < 0.06:
        analysis.warnings.append("Photo is low contrast; colour estimates may be unreliable.")

    return analysis


def aggregate_appearance(analyses: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge several photo analyses into one appearance profile (medians + spread)."""
    valid = [a for a in analyses if a.get("faceFound")]
    if not valid:
        return {
            "available": False,
            "reason": "No usable face was found in the uploaded photographs.",
            "photos": len(analyses),
        }

    def med(key: str, fallback: float) -> float:
        values = [float(a[key]) for a in valid if a.get(key)]
        return float(np.median(values)) if values else fallback

    def colour(key: str) -> str:
        values = [a[key] for a in valid if a.get(key)]
        if not values:
            return ""
        parsed = np.array([
            [int(v[1:3], 16), int(v[3:5], 16), int(v[5:7], 16)] for v in values
        ], dtype=float)
        return _hex(np.median(parsed, axis=0))

    aspect_values = [float(a["faceAspect"]) for a in valid if a.get("faceAspect")]
    return {
        "available": True,
        "photos": len(analyses),
        "usablePhotos": len(valid),
        "faceSource": valid[0].get("faceSource"),
        "skin": colour("skinHex"),
        "hair": colour("hairHex"),
        "eye": colour("eyeHex"),
        "lip": colour("lipHex"),
        "background": colour("backgroundHex"),
        "faceAspect": round(med("faceAspect", 0.78), 4),
        "faceAspectSpread": round(float(np.std(aspect_values)), 4) if aspect_values else 0.0,
        "jawRatio": round(med("jawRatio", 0.82), 4),
        "foreheadRatio": round(med("foreheadRatio", 0.92), 4),
        "averageBrightness": round(med("brightness", 0.5), 4),
        "averageWarmth": round(med("warmth", 0.0), 4),
        "confidence": round(float(np.mean([a.get("confidence", 0.5) for a in valid])), 3),
        "measurementNote": (
            "Colour and proportion measurements taken from the uploaded photographs. "
            "Not a geometric reconstruction; the 3D avatar is a stylised human built "
            "from these values unless a captured or imported model is supplied."
        ),
        "crops": [a.get("cropPath") for a in valid if a.get("cropPath")],
        "warnings": sorted({w for a in valid for w in a.get("warnings", [])}),
    }
