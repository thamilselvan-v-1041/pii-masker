"""Tiny blank images used to replace pictures (photos, signatures) in masked files."""

from __future__ import annotations

import functools


@functools.lru_cache(maxsize=None)
def _blank(fmt: str) -> bytes:
    import fitz

    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), False)
    pix.set_rect(pix.irect, (235, 235, 235))
    return pix.tobytes(fmt)


_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="#ebebeb"/></svg>'


def placeholder_for(name: str) -> bytes:
    low = name.lower()
    if low.endswith((".jpg", ".jpeg")):
        return _blank("jpg")
    if low.endswith(".svg"):
        return _SVG
    return _blank("png")
