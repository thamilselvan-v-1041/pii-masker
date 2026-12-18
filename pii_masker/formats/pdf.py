"""PDF handler (text-based PDFs) using PyMuPDF.

Each detected value is covered with a redaction (which really deletes the text
underneath) and the token / real value is written in its place. Metadata,
annotations, form fields, bookmarks and embedded files are handled too.
"""

from __future__ import annotations

import re

import fitz

from ..masker import Unit, apply_replacements
from .base import Handler, Result

FONT = "helv"


def _fit(rect: fitz.Rect, text: str, size: float | None = None, fontname: str = FONT) -> float:
    """Original font size, shrunk to fit the old width, but never below 70% (readability)."""
    try:
        w1 = fitz.get_text_length(text, fontname=fontname, fontsize=1) or 1
    except Exception:  # noqa: BLE001
        w1 = fitz.get_text_length(text, fontname=FONT, fontsize=1) or 1
    orig = size or rect.height * 0.78
    return max(3.0, min(orig, max((rect.width + 2) / w1, orig * 0.7)))


# Base-14 fonts by family and style, so a replaced value keeps the look of the text it replaces.
_BASE14 = {("sans", False, False): "helv", ("sans", True, False): "hebo", ("sans", False, True): "heit", ("sans", True, True): "hebi",
           ("serif", False, False): "tiro", ("serif", True, False): "tibo", ("serif", False, True): "tiit", ("serif", True, True): "tibi",
           ("mono", False, False): "cour", ("mono", True, False): "cobo", ("mono", False, True): "coit", ("mono", True, True): "cobi"}


def _style_at(spans: list[dict], rect: fitz.Rect) -> dict:
    """Size, colour, font and baseline of the text under `rect` (taken before it is redacted)."""
    best, area = None, 0.0
    for sp in spans:
        a = (fitz.Rect(sp["bbox"]) & rect).get_area()
        if a > area:
            best, area = sp, a
    if best is None:
        return {}
    name, flags = best.get("font", "").lower(), best.get("flags", 0)
    family = "mono" if flags & 8 or any(k in name for k in ("courier", "mono", "consol")) else \
             "serif" if flags & 4 or any(k in name for k in ("times", "serif", "georgia", "garamond", "cambria")) and "sans" not in name else "sans"
    bold = bool(flags & 16) or any(k in name for k in ("bold", "black", "heavy", "semibold"))
    italic = bool(flags & 2) or "italic" in name or "oblique" in name
    c = best.get("color", 0)
    return {"size": best.get("size"), "color": ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255),
            "fontname": _BASE14[(family, bold, italic)], "baseline": best.get("origin", (0, None))[1]}


_ASCII_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"',
                              "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2022": "*", "\u25cf": "*", "\u25aa": "*",
                              "\u2026": "...", "\u00a0": " ", "\u2009": " ", "\ufb01": "fi", "\ufb02": "fl"})
_UNICODE_FONTS = ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
                  "C:/Windows/Fonts/arialuni.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def _unicode_font() -> str | None:
    import os

    return next((f for f in _UNICODE_FONTS if os.path.exists(f)), None)


def _latin(text: str) -> bool:
    try:
        text.encode("latin-1")
        return True
    except UnicodeEncodeError:
        return False


def _apply_by_line(lines: list[str], reps) -> list[str]:
    """Apply replacements made on "\n".join(lines) back onto each line, keeping the line count.

    A value wrapped over lines gets its placeholder on the first line; the rest of it is removed.
    """
    starts, o = [], 0
    for t in lines:
        starts.append(o)
        o += len(t) + 1
    edits: list[list[tuple[int, int, str]]] = [[] for _ in lines]
    for s, e, new in reps:
        for i, t in enumerate(lines):
            a, b = starts[i], starts[i] + len(t)
            lo, hi = max(s, a), min(e, b)
            if lo > hi or (lo == hi and not (s == e == lo)):
                continue
            edits[i].append((lo - a, hi - a, new if a <= s <= b else ""))
    out = []
    for t, ed in zip(lines, edits):
        for s, e, new in sorted(ed, key=lambda x: -x[0]):
            t = t[:s] + new + t[e:]
        out.append(t)
    return out


def _whole_words(page: fitz.Page, rect: fitz.Rect, words) -> bool:
    """True when a search hit covers whole words, not a piece inside a longer word ("al" in "total").

    For every word the hit overlaps, the hit must reach from the word's first letter to its
    last letter (leading/trailing punctuation such as "(" or "," may be left out).
    """
    tol = 1.0
    for w in words:
        wr = fitz.Rect(w[:4])
        if min(wr.y1, rect.y1) - max(wr.y0, rect.y0) < 0.5 * min(wr.height, rect.height):
            continue  # another line
        if min(wr.x1, rect.x1) - max(wr.x0, rect.x0) < tol:
            continue  # neighbour, only touching
        text = w[4]
        lead = len(text) - len(text.lstrip("([{\"'"))
        trail = len(text) - len(text.rstrip(".,;:!?)]}\"'"))
        cw = wr.width / max(len(text), 1)
        if rect.x0 > wr.x0 + lead * cw + tol or rect.x1 < wr.x1 - trail * cw - tol:
            return False
    return True


class PDFHandler(Handler):
    exts = (".pdf",)
    label = "PDF"

    def process(self, data: bytes, tr, settings) -> Result:
        warnings: list[str] = []
        doc = fitz.open(stream=data, filetype="pdf")
        if doc.needs_pass:
            raise ValueError("PDF is password protected. Remove the password first.")
        pages_text = [p.get_text("text") for p in doc]
        if tr.mode == "mask" and sum(len(t.strip()) for t in pages_text) < 20 and len(doc) > 0:
            rebuilt, ocr_warnings = self._from_scan(doc, tr)
            doc.close()
            return Result(rebuilt, ocr_warnings)
        # extra text locations
        extras: list[tuple[str, object]] = []
        for p in doc:
            for a in p.annots() or []:
                info = a.info
                for k in ("content", "title", "subject"):
                    if info.get(k):
                        extras.append((info[k], ("annot", p.number, a.xref, k)))
            for wdg in p.widgets() or []:
                if isinstance(wdg.field_value, str) and wdg.field_value:
                    extras.append((wdg.field_value, ("widget", p.number, wdg.xref)))
        toc = doc.get_toc(simple=False)
        for i, entry in enumerate(toc):
            extras.append((entry[1], ("toc", i)))
        meta = doc.metadata or {}
        units = [Unit(t, where=f"page {i + 1}") for i, t in enumerate(pages_text)] + [Unit(t) for t, _ in extras]
        units += [Unit(meta.get(k) or "") for k in ("title", "subject", "keywords")]
        reps = tr.replacements(units)
        page_reps, extra_reps, meta_reps = reps[: len(doc)], reps[len(doc): len(doc) + len(extras)], reps[len(doc) + len(extras):]

        not_found = 0
        for page, text, rlist in zip(doc, pages_text, page_reps):
            todo: dict[str, str] = {}
            for s, e, new in rlist:
                segs = [x.strip() for x in text[s:e].split("\n") if x.strip()]
                for k, seg in enumerate(segs):
                    # a value wrapped over several lines: token on the first line, the rest is blanked
                    if k == 0 or seg not in todo:
                        todo[seg] = new if k == 0 else todo.get(seg, "")
            if not todo:
                continue
            placements = []
            words = page.get_text("words")
            for old, new in sorted(todo.items(), key=lambda kv: -len(kv[0])):
                rects = [r for r in page.search_for(old) if _whole_words(page, r, words)]
                if not rects:
                    not_found += 1
                    continue
                for r in rects:
                    if any(r.intersects(p[0]) and (r & p[0]).get_area() > 0.6 * r.get_area() for p in placements):
                        continue
                    placements.append((r, new))
            spans = [sp for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for sp in ln["spans"]]
            styles = [_style_at(spans, r) for r, _ in placements]
            for (r, _), st in zip(placements, styles):
                # room on the line: up to the next word on the right, else the page margin
                nxt = [w[0] for w in words if w[0] >= r.x1 - 0.5 and min(w[3], r.y1) - max(w[1], r.y0) > 0.5 * r.height]
                st["room"] = fitz.Rect(r.x0, r.y0, max(r.x1, (min(nxt) - 3) if nxt else page.rect.x1 - 36), r.y1)
            for r, _ in placements:
                shrink = fitz.Rect(r.x0 + 0.4, r.y0 + r.height * 0.15, r.x1 - 0.4, r.y1 - r.height * 0.15)
                page.add_redact_annot(shrink, fill=False)  # no fill: backgrounds, shading and boxes stay as they were
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
            for (r, new), st in zip(placements, styles):
                ufile = None if _latin(new) else _unicode_font()
                font = st.get("fontname", FONT) if _latin(new) else None
                kw = {"fontname": "uni", "fontfile": ufile} if ufile else {"fontname": font or "china-s"}
                fs = _fit(st.get("room", r), new, st.get("size"), font or FONT)
                y = st.get("baseline") or r.y1 - r.height * 0.22
                page.insert_text(fitz.Point(r.x0, y), new, fontsize=fs, color=st.get("color", (0, 0, 0)), **kw)
        if not_found:
            warnings.append(f"{not_found} value(s) could not be located on the page layout; the leak check below confirms the result.")

        for (text, loc), r in zip(extras, extra_reps):
            if not r:
                continue
            new = apply_replacements(text, r)
            if loc[0] == "annot":
                page = doc[loc[1]]
                for a in page.annots() or []:
                    if a.xref == loc[2]:
                        a.set_info(**{loc[3]: new})
                        a.update()
            elif loc[0] == "widget":
                page = doc[loc[1]]
                for wdg in page.widgets() or []:
                    if wdg.xref == loc[2]:
                        wdg.field_value = new
                        wdg.update()
            elif loc[0] == "toc":
                toc[loc[1]][1] = new
        if any(extra_reps[i] for i, (_, loc) in enumerate(extras) if loc[0] == "toc"):
            doc.set_toc(toc)

        new_meta = dict(meta)
        for k, r in zip(("title", "subject", "keywords"), meta_reps):
            if r:
                new_meta[k] = apply_replacements(meta.get(k) or "", r)
        if tr.mode == "mask":
            for k in ("author", "creator", "producer"):
                new_meta[k] = ""
            doc.del_xml_metadata()
            for name in list(doc.embfile_names()):
                doc.embfile_del(name)
                warnings.append(f"Embedded file '{name}' removed.")
            if settings.strip_images:
                removed = 0
                for page in doc:
                    for img in page.get_images(full=True):
                        for rect in page.get_image_rects(img[0]):
                            page.add_redact_annot(rect, fill=(0.92, 0.92, 0.92))
                            removed += 1
                    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                                          text=fitz.PDF_REDACT_TEXT_NONE)
                if removed:
                    warnings.append(f"{removed} image(s) removed (images can contain PII such as photos or signatures).")
        doc.set_metadata({k: v for k, v in new_meta.items() if k in ("title", "author", "subject", "keywords", "creator", "producer")})
        out = doc.tobytes(garbage=4, deflate=True, clean=True)
        doc.close()
        return Result(out, warnings)

    @staticmethod
    def _from_scan(doc: fitz.Document, tr=None) -> tuple[bytes, list[str]]:
        """Scanned PDF: read it with local OCR and rebuild it as a text-only PDF.

        The page images are NOT carried over: a picture of a name or signature cannot be
        masked reliably, so the masked copy holds only the recognised text, placed where it
        was on the page. With a transformer, the placeholders are put into the recognised
        text before the PDF is built, so every token lands exactly where its value was.
        """
        from .. import ocr

        eng, pages = ocr.ocr_pdf(doc)
        lines = [ln for p in pages for ln in p]
        if sum(len(ln.text.strip()) for ln in lines) < 20:
            raise ValueError("This PDF is a scan and OCR found no readable text in it, so nothing was masked.")
        mean = sum(ln.conf * len(ln.text) for ln in lines) / sum(len(ln.text) for ln in lines)
        if mean < 0.6:
            raise ValueError(f"OCR could not read this scan reliably (confidence {mean:.0%}). "
                             "Scan it again at 300 DPI or use the original document.")
        texts = [[ln.text.translate(_ASCII_PUNCT) for ln in plines] for plines in pages]
        if tr is not None:
            units = [Unit("\n".join(t), where=f"page {i + 1}") for i, t in enumerate(texts)]
            texts = [_apply_by_line(t, r) for t, r in zip(texts, tr.replacements(units))]
        out = fitz.open()
        ufile = _unicode_font()
        for src, plines, ptexts in zip(doc, pages, texts):
            page = out.new_page(width=src.rect.width, height=src.rect.height)
            for ln, text in zip(plines, ptexts):
                if not text.strip():
                    continue
                if _latin(text):
                    kw = {"fontname": FONT}
                    w1 = fitz.get_text_length(text, fontname=FONT, fontsize=1) or 1
                elif ufile:
                    kw = {"fontname": "uni", "fontfile": ufile}
                    w1 = fitz.Font(fontfile=ufile).text_length(text, fontsize=1) or 1
                else:
                    raise ValueError("The scan contains characters this computer has no font for, so nothing was masked.")
                fs = max(3.0, min(ln.rect.height * 0.85, ln.rect.width / w1))
                page.insert_text(fitz.Point(ln.rect.x0, ln.rect.y1 - ln.rect.height * 0.2), text, fontsize=fs, **kw)
        data = out.tobytes(garbage=4, deflate=True)
        out.close()
        low = sum(1 for ln in lines if ln.conf < 0.5)
        name = {"apple-vision": "Apple Vision", "rapidocr": "RapidOCR"}.get(eng, eng)
        warnings = [f"Scanned PDF: text was read on this computer with {name} OCR "
                    f"({len(lines)} lines, average confidence {mean:.0%}). Page images were left out of the masked copy."]
        if eng != "apple-vision":
            warnings.append("RapidOCR is less accurate than Apple Vision; check the masked text before relying on it.")
        if low:
            warnings.append(f"{low} line(s) were read with low confidence; values on them may be misspelled.")
        return data, warnings

    def extract_text(self, data: bytes) -> str:
        doc = fitz.open(stream=data, filetype="pdf")
        parts = []
        for i, p in enumerate(doc):
            parts.append(f"## Page {i + 1}")
            parts.append(p.get_text("text", sort=True))
        doc.close()
        return "\n".join(parts)

    def all_text(self, data: bytes) -> str:
        doc = fitz.open(stream=data, filetype="pdf")
        parts = [re.sub(r"\s+", " ", p.get_text("text")) + "\n" + p.get_text("text") for p in doc]
        for p in doc:
            for a in p.annots() or []:
                parts.extend(str(v) for v in a.info.values() if v)
            for w in p.widgets() or []:
                if w.field_value:
                    parts.append(str(w.field_value))
        parts.extend(str(v) for v in (doc.metadata or {}).values() if v)
        parts.extend(e[1] for e in doc.get_toc())
        doc.close()
        return "\n".join(parts)
