from __future__ import annotations

from pathlib import Path

from .base import Handler, Result
from .ooxml import OOXMLHandler
from .pdf import PDFHandler
from .text import CSVHandler, JSONHandler, TextHandler

HANDLERS: list[Handler] = [OOXMLHandler(), PDFHandler(), CSVHandler(), JSONHandler(), TextHandler()]


def handler_for(filename: str) -> Handler:
    ext = Path(filename).suffix.lower()
    for h in HANDLERS:
        if ext in h.exts:
            return h
    raise ValueError(f"Unsupported file type '{ext}'. Supported: " + ", ".join(e for h in HANDLERS for e in h.exts))


SUPPORTED = [e for h in HANDLERS for e in h.exts]

__all__ = ["handler_for", "HANDLERS", "SUPPORTED", "Result", "Handler"]
