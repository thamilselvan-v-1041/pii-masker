"""Turn a stored file into a structured, full-file preview (sheets, document blocks, slides, PDF pages).

The browser draws it and highlights placeholders / real values. Nothing here leaves the computer.
"""

from __future__ import annotations

import base64
import csv
import io

from .formats import handler_for
from .formats.text import decode
from . import tokens as tk

MAX_ROWS, MAX_COLS, MAX_PAGES = 5000, 80, 60


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def render(data: bytes, filename: str, highlight_values: list[tuple[str, str]] | None = None, tokens=frozenset()) -> dict:
    """highlight_values: (value, token) pairs to box on PDF pages when showing real values.
    tokens: the project's current-format placeholders (found by lookup, they have no fixed shape)."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    out = {"format": ext, "blocks": [], "truncated": False}
    b = out["blocks"]
    if ext in ("xlsx", "xlsm"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), data_only=False)
        for ws in wb.worksheets:
            rows = []
            for r in ws.iter_rows(max_col=min(ws.max_column, MAX_COLS), values_only=True):
                if len(rows) >= MAX_ROWS:
                    out["truncated"] = True
                    break
                rows.append([_cell(v) for v in r])
            while rows and not any(rows[-1]):
                rows.pop()
            b.append({"type": "sheet", "name": ws.title, "rows": rows})
    elif ext in ("docx", "docm"):
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        d = Document(io.BytesIO(data))
        for sec in d.sections[:1]:
            ht = "\n".join(p.text for p in sec.header.paragraphs if p.text.strip())
            if ht:
                b.append({"type": "p", "style": "header", "text": ht})
        for el in d.element.body.iterchildren():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "p":
                p = Paragraph(el, d)
                style = (p.style.name if p.style is not None else "") or ""
                lvl = "h1" if style in ("Title", "Heading 1") else "h2" if style.startswith("Heading") else "p"
                b.append({"type": "p", "style": lvl, "text": p.text})
            elif tag == "tbl":
                t = Table(el, d)
                b.append({"type": "table", "rows": [[c.text for c in r.cells] for r in t.rows]})
        for sec in d.sections[:1]:
            ft = "\n".join(p.text for p in sec.footer.paragraphs if p.text.strip())
            if ft:
                b.append({"type": "p", "style": "footer", "text": ft})
    elif ext in ("pptx", "pptm"):
        from pptx import Presentation

        prs = Presentation(io.BytesIO(data))
        for i, slide in enumerate(prs.slides, 1):
            items = []
            for sh in slide.shapes:
                if sh.has_text_frame and sh.text_frame.text.strip():
                    items.append({"type": "p", "style": "p", "text": sh.text_frame.text})
                if getattr(sh, "has_table", False) and sh.has_table:
                    items.append({"type": "table", "rows": [[c.text for c in r.cells] for r in sh.table.rows]})
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
                items.append({"type": "p", "style": "notes", "text": slide.notes_slide.notes_text_frame.text})
            b.append({"type": "slide", "no": i, "items": items})
    elif ext == "pdf":
        import fitz

        doc = fitz.open(stream=data, filetype="pdf")
        for pno, page in enumerate(doc):
            if pno >= MAX_PAGES:
                out["truncated"] = True
                break
            pix = page.get_pixmap(dpi=110)
            text = page.get_text("text")
            boxes = []
            for m in tk.find_all(text, tokens):
                for r in page.search_for(m):
                    boxes.append({"x0": r.x0, "y0": r.y0, "x1": r.x1, "y1": r.y1, "token": m})
            low = text.casefold()
            for value, token in highlight_values or []:
                if len(value) >= 3 and value.casefold() in low:
                    for r in page.search_for(value):
                        boxes.append({"x0": r.x0, "y0": r.y0, "x1": r.x1, "y1": r.y1, "token": token, "value": value})
            b.append({"type": "page", "no": pno + 1, "w": page.rect.width, "h": page.rect.height,
                      "image": "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode(), "boxes": boxes,
                      "text": text})
    elif ext in ("csv", "tsv"):
        text = decode(data)
        try:
            dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if ext == "tsv" else csv.excel
        rows = []
        for r in csv.reader(io.StringIO(text), dialect):
            if len(rows) >= MAX_ROWS:
                out["truncated"] = True
                break
            rows.append(r[:MAX_COLS])
        b.append({"type": "sheet", "name": filename, "rows": rows})
    else:
        b.append({"type": "text", "text": handler_for(filename).extract_text(data)})
    return out


def entities_in(blob: str, entities: list[dict]) -> list[dict]:
    """Project vault entries whose token or value occurs in this text (for the side panel)."""
    known = {e["token"] for e in entities if not tk.is_legacy(e["token"])}
    toks = {t.upper() if tk.is_legacy(t) else t for t in tk.find_all(blob, known)} if blob else set()
    low = blob.casefold()
    out = []
    for e in entities:
        if e["token"] in toks or (not e.get("part") and not e.get("retired") and len(e["value"]) >= 3 and e["value"].casefold() in low):
            out.append(e)
    return out


def flatten(r: dict) -> str:
    parts = []
    for blk in r["blocks"]:
        if blk["type"] in ("sheet", "table"):
            parts.extend("\t".join(row) for row in blk["rows"])
        elif blk["type"] in ("p", "text"):
            parts.append(blk["text"])
        elif blk["type"] == "slide":
            parts.append(flatten({"blocks": blk["items"]}))
        elif blk["type"] == "page":
            parts.append(blk["text"])
    return "\n".join(parts)

