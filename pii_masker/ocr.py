"""Local OCR for scanned PDFs and images. Nothing leaves this computer.

Engines, best first:
  * Apple Vision (macOS, on-device, "accurate" level with language correction)
  * RapidOCR (PP-OCR models bundled in the wheel, runs on ONNX Runtime; any OS)

Each page is rendered at 300 DPI (the usual scanning resolution) and read line by line.
Every line comes back with its box in page coordinates (points) and a confidence 0..1.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

import fitz

DPI = 300


@dataclass
class Line:
    text: str
    rect: fitz.Rect  # page coordinates, points
    conf: float


class OCRUnavailable(RuntimeError):
    pass


def _vision_lines(png: bytes, w_pt: float, h_pt: float) -> list[Line]:
    import Quartz
    import Vision
    from Foundation import NSData

    src = Quartz.CGImageSourceCreateWithData(NSData.dataWithBytes_length_(png, len(png)), None)
    img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(True)
    try:
        req.setAutomaticallyDetectsLanguage_(True)
    except AttributeError:  # older macOS
        pass
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"Vision OCR failed: {err}")
    out = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        c = cands[0]
        (x, y), (w, h) = obs.boundingBox()  # normalised, origin bottom-left
        r = fitz.Rect(x * w_pt, (1 - y - h) * h_pt, (x + w) * w_pt, (1 - y) * h_pt)
        out.append(Line(str(c.string()), r, float(c.confidence())))
    return out


_rapid = None


def _rapid_lines(png: bytes, w_pt: float, h_pt: float, px_w: int, px_h: int) -> list[Line]:
    global _rapid
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR

    if _rapid is None:
        _rapid = RapidOCR()
    import cv2

    arr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    res, _ = _rapid(arr)
    sx, sy = w_pt / px_w, h_pt / px_h
    out = []
    for box, text, conf in res or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append(Line(text, fitz.Rect(min(xs) * sx, min(ys) * sy, max(xs) * sx, max(ys) * sy), float(conf)))
    return out


def engine() -> str:
    if sys.platform == "darwin":
        try:
            import Vision  # noqa: F401

            return "apple-vision"
        except ImportError:
            pass
    try:
        import rapidocr_onnxruntime  # noqa: F401

        return "rapidocr"
    except ImportError:
        raise OCRUnavailable("No OCR engine installed. Run: pip install -r requirements.txt")


def ocr_page(page: fitz.Page, eng: str | None = None) -> list[Line]:
    eng = eng or engine()
    pix = page.get_pixmap(dpi=DPI, colorspace=fitz.csGRAY)
    png = pix.tobytes("png")
    w, h = page.rect.width, page.rect.height
    lines = _vision_lines(png, w, h) if eng == "apple-vision" else _rapid_lines(png, w, h, pix.width, pix.height)
    lines = [ln for ln in lines if ln.text.strip()]
    # reading order: top to bottom, then left to right (lines on the same row stay together)
    lines.sort(key=lambda ln: (ln.rect.y0 + ln.rect.y1) / 2)
    rows: list[list[Line]] = []
    for ln in lines:
        cy = (ln.rect.y0 + ln.rect.y1) / 2
        if rows:
            last = rows[-1][0]
            if abs(cy - (last.rect.y0 + last.rect.y1) / 2) < 0.5 * min(ln.rect.height, last.rect.height):
                rows[-1].append(ln)
                continue
        rows.append([ln])
    return [ln for row in rows for ln in sorted(row, key=lambda x: x.rect.x0)]


def ocr_pdf(doc: fitz.Document, eng: str | None = None) -> tuple[str, list[list[Line]]]:
    eng = eng or engine()
    return eng, [ocr_page(p, eng) for p in doc]
