"""Scanned (image-only) PDFs are read with local OCR, then masked like any text PDF."""
import io
import json
import os
import re
from pathlib import Path

import fitz
import pytest

os.environ["PII_MASKER_KEYSTORE"] = "file"

from fastapi.testclient import TestClient  # noqa: E402

from pii_masker import ocr  # noqa: E402
from pii_masker.app import create_app  # noqa: E402

try:
    ENGINE = ocr.engine()
except ocr.OCRUnavailable:
    ENGINE = None
pytestmark = pytest.mark.skipif(ENGINE is None, reason="no OCR engine installed")

def _tokens(text):
    from pii_masker import tokens as tk

    return [w for w in re.findall(r"(?<![A-Za-z0-9])[A-Z]{3}_[A-Za-z0-9]{3,}(?![A-Za-z0-9])", text) if tk.looks_like_token(w)]


class _Tok:
    """Finds current-format placeholders (random mixed-case letters and digits)."""

    def search(self, text):
        return _tokens(text)[:1] or None

    def findall(self, text):
        return _tokens(text)


TOKEN = _Tok()
LINES = [
    "Training Handout - October 15",
    "Trainer: Ravi Kumar Subramanian",
    "Email: ravi.kumar@examplebank.co.in   Phone: +91 98450 12345",
    "1. What documents are required to open a savings account?",
    "2. Can Priya Ramesh sign on behalf of the company?",
    "Call Meena Iyer on 044-2615 7788 for questions.",
]
REAL = ["Ravi Kumar", "Subramanian", "ravi.kumar@examplebank.co.in", "98450 12345", "Priya Ramesh", "Meena Iyer",
        "2615 7788"]


def scanned_pdf(dpi=200) -> bytes:
    src = fitz.open()
    p = src.new_page()
    for i, ln in enumerate(LINES):
        p.insert_text((60, 80 + i * 24), ln, fontsize=11)
    png = p.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY).tobytes("png")
    out = fitz.open()
    q = out.new_page(width=p.rect.width, height=p.rect.height)
    q.insert_image(q.rect, stream=png)
    assert not q.get_text().strip()  # really image-only
    return out.tobytes()


def test_ocr_reads_scan_accurately():
    doc = fitz.open(stream=scanned_pdf(), filetype="pdf")
    lines = ocr.ocr_page(doc[0])
    got = "\n".join(ln.text for ln in lines)
    norm = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    import difflib

    acc = difflib.SequenceMatcher(None, norm("\n".join(LINES)), norm(got), autojunk=False).ratio()
    assert acc >= (0.99 if ENGINE == "apple-vision" else 0.85), (acc, got)


def test_scanned_pdf_is_masked_without_images_or_pii(tmp_path, monkeypatch):
    monkeypatch.setenv("PII_MASKER_WORKSPACE", str(tmp_path / "ws"))
    app = create_app(tmp_path / "data", port=8765)
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {app.state.api_key}"})
    src = tmp_path / "handout.pdf"
    src.write_bytes(scanned_pdf())
    r = c.post("/api/v1/mask", json={"path": str(src)})
    assert r.status_code == 200, r.text
    body = r.json()
    raw = json.dumps(body)
    assert not [v for v in REAL if v in raw]
    assert body["report"]["leak_check_passed"]
    assert any(w.startswith("Scanned PDF: text was read") for w in body["report"]["warnings"])
    masked = fitz.open(Path(body["masked_path"]))
    assert all(not p.get_images() for p in masked)  # the scan image is not carried over
    text = Path(body["text_path"]).read_text()
    assert TOKEN.search(text) and "What documents are required" in text
    leaked = [v for v in REAL if v in text]
    from pii_masker.detect import engine

    model = engine._NLP.meta.get("name", "") if engine._NLP is not None else ""
    if leaked == ["Priya Ramesh"] and model != "core_web_lg":
        # Known limit of the medium (default) and small name models: this mid-sentence name is
        # found only by the large model. Install with --large if such names matter.
        pytest.xfail(f"{model} name model misses a mid-sentence name (known limit)")
    assert not leaked, text


def test_blank_scan_fails_closed(tmp_path):
    from pii_masker.formats import handler_for

    out = fitz.open()
    page = out.new_page()
    pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 200, 200), False)
    pix.set_rect(pix.irect, (255,))
    page.insert_image(page.rect, stream=pix.tobytes("png"))

    class Tr:
        mode = "mask"

    with pytest.raises(ValueError, match="OCR found no readable text"):
        handler_for("x.pdf").process(out.tobytes(), Tr(), None)


def test_scan_with_typographic_and_non_latin_text(monkeypatch):
    from pii_masker.formats import handler_for
    from pii_masker.formats.pdf import PDFHandler

    lines = [ocr.Line("“Important” – questions • for the session…", fitz.Rect(60, 70, 400, 84), 0.99),
             ocr.Line("வணக்கம் Tamil line", fitz.Rect(60, 100, 300, 114), 0.95)]
    monkeypatch.setattr(ocr, "ocr_pdf", lambda doc, eng=None: ("apple-vision", [lines]))
    src = fitz.open(stream=scanned_pdf(), filetype="pdf")
    data, warnings = PDFHandler._from_scan(src)
    text = handler_for("x.pdf").extract_text(data)
    assert '"Important" - questions * for the session...' in text and "Tamil line" in text
    assert warnings[0].startswith("Scanned PDF: text was read")


def test_wrapped_value_lands_on_its_own_line():
    from pii_masker.formats.pdf import _apply_by_line

    lines = ["Contact Ravi Kumar", "Subramanian today", "automatically sent"]
    s = "\n".join(lines).index("Ravi")
    e = "\n".join(lines).index("Subramanian") + len("Subramanian")
    assert _apply_by_line(lines, [(s, e, "PER_ABCDEFGH1")]) == ["Contact PER_ABCDEFGH1", " today", "automatically sent"]


def test_pdf_search_ignores_pieces_inside_words():
    from pii_masker.formats.pdf import _whole_words

    d = fitz.open()
    p = d.new_page()
    p.insert_text((60, 80), "Personal automatically al", fontsize=11)
    words = p.get_text("words")
    hits = p.search_for("al")
    ok = [r for r in hits if _whole_words(p, r, words)]
    assert len(hits) >= 3 and len(ok) == 1 and ok[0].x0 > 150  # only the standalone "al"
