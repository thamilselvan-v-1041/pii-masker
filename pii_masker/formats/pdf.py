"""PDF handler (text-based PDFs) using PyMuPDF.

Each detected value is covered with a redaction (which really deletes the text
underneath) and the token / real value is written in its place. Metadata,
annotations, form fields, bookmarks and embedded files are handled too.
"""

from __future__ import annotations

import os
import re

import fitz

from ..masker import Unit, apply_replacements
from .base import Handler, Result

FONT = "helv"


def _fit(rect: fitz.Rect, text: str, size: float | None = None, fontname: str = FONT) -> float:
    """Original font size, shrunk to fit the old width, but never below 70% (readability)."""
    if _COMPLEX.search(text):
        w1 = (_shaped_width(text, 10, fontname) / 10) or 1
    else:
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
    return _style(best) if best is not None else {}


def _style(best: dict) -> dict:
    """Size, colour, closest base-14 font and baseline of a text span."""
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
        # search boxes of joined scripts (Tamil, Hindi) can stop short of a final vowel sign
        tol = max(1.0, 0.25 * wr.height) if _COMPLEX.search(text) else 1.0
        lead = len(text) - len(text.lstrip("([{\"'"))
        trail = len(text) - len(text.rstrip(".,;:!?)]}\"'"))
        cw = wr.width / max(len(text), 1)
        if (rect.x0 > wr.x0 + lead * cw + tol or rect.x1 < wr.x1 - trail * cw - tol) and \
                not _breaks_at_punctuation(page, rect, wr):
            return False
    return True


def _page_chars(page: fitz.Page) -> list:
    """(box, character) of every character on the page, read once per page."""
    key = (id(page.parent), page.number)
    if _CHARS.get("key") != key:
        out = []
        for b in page.get_text("rawdict")["blocks"]:
            for ln in b.get("lines", []):
                for sp in ln["spans"]:
                    out.extend((fitz.Rect(ch["bbox"]), ch["c"]) for ch in sp["chars"])
        _CHARS.update(key=key, chars=out)
    return _CHARS["chars"]


_CHARS: dict = {}


def _breaks_at_punctuation(page: fitz.Page, rect: fitz.Rect, wr: fitz.Rect) -> bool:
    """A hit covering part of a word is still whole when the word breaks there at punctuation:
    "Ravi" in "Ravi(41Y/M)", "Ravi:-" or "*RAVI"; never "al" in "total"."""
    chars = [(r, c) for r, c in _page_chars(page)
             if wr.x0 - 0.5 <= (r.x0 + r.x1) / 2 <= wr.x1 + 0.5 and min(r.y1, wr.y1) - max(r.y0, wr.y0) > 0.3 * wr.height]
    chars.sort(key=lambda rc: rc[0].x0)
    inside = [i for i, (r, _) in enumerate(chars) if rect.x0 - 0.5 <= (r.x0 + r.x1) / 2 <= rect.x1 + 0.5]
    if not inside:
        return False
    a, b = inside[0], inside[-1]
    txt = [c for _, c in chars]
    if a > 0 and txt[a - 1].isalnum() and txt[a].isalnum():
        return False
    if b < len(txt) - 1 and txt[b].isalnum() and txt[b + 1].isalnum():
        return False
    return True


def _cover(rect: fitz.Rect, words) -> fitz.Rect:
    """Widen a Tamil/Hindi search hit to the whole words it covers (its box can miss a final vowel sign)."""
    out = fitz.Rect(rect)
    for w in words:
        wr = fitz.Rect(w[:4])
        if _vertical_overlap(wr, rect) > 0.5 * min(wr.height, rect.height) and min(wr.x1, rect.x1) - max(wr.x0, rect.x0) > 1:
            out |= wr
    return out


def _merge_hits(rects: list) -> list:
    """One search hit can come back in several adjacent pieces (Tamil, Hindi and other joined scripts): merge
    pieces that touch on the same line, so each occurrence gets one placeholder."""
    out: list[fitz.Rect] = []
    for r in sorted(rects, key=lambda r: (round(r.y0), r.x0)):
        last = out[-1] if out else None
        if last is not None and _vertical_overlap(last, r) > 0.5 * min(last.height, r.height) and r.x0 - last.x1 < 0.8 * r.height:
            out[-1] = last | r
        else:
            out.append(fitz.Rect(r))
    return out


def _band(x0: float, x1: float, baseline: float | None, size: float, box: fitz.Rect, tall: bool = False) -> fitz.Rect:
    """Area to erase: a band just above the baseline, so letters of the lines above and below are never touched
    (Tamil and Hindi letters have tall boxes that reach into the neighbouring lines)."""
    if baseline is None or not box.y0 - size < baseline < box.y1 + size:
        h = box.height
        return fitz.Rect(x0, box.y0 + h * 0.15, x1, box.y1 - h * 0.15)
    if tall:  # Tamil / Hindi: marks above the letters (Hindi's reph, vowel signs) have boxes of their own
        return fitz.Rect(x0, baseline - size * 0.95, x1, baseline + size * 0.05)
    return fitz.Rect(x0, baseline - size * 0.5, x1, baseline - size * 0.12)


def _vertical_overlap(a: fitz.Rect, b: fitz.Rect) -> float:
    return min(a.y1, b.y1) - max(a.y0, b.y0)


def _char_in(cb: fitz.Rect, r: fitz.Rect) -> bool:
    cx, cy = (cb.x0 + cb.x1) / 2, (cb.y0 + cb.y1) / 2
    return r.x0 - 0.5 <= cx <= r.x1 + 0.5 and r.y0 - 0.5 <= cy <= r.y1 + 0.5


def _line_limit(page: fitz.Page, lb: fitz.Rect, words, drawings) -> float:
    """Right edge a rewritten line may reach: the next text, rule or box edge on its right, else the page margin."""
    cands = [page.rect.x1 - 18]
    for w in words:
        if w[0] >= lb.x1 - 0.5 and _vertical_overlap(fitz.Rect(w[:4]), lb) > 0.5 * lb.height:
            cands.append(w[0] - 3)
    for d in drawings:
        r = d["rect"]
        if _vertical_overlap(r, lb) <= 0 and not (r.height < 0.5 and r.y0 <= lb.y1 and r.y1 >= lb.y0):
            continue
        if r.x0 >= lb.x1 - 0.5:
            cands.append(r.x0 - 2)  # a column rule or box to the right
        elif r.x0 <= lb.x0 + 0.5 and r.x1 >= lb.x1 - 0.5 and r.width < page.rect.width * 0.95 and r.height >= lb.height * 0.8:
            cands.append(r.x1 - 3)  # the cell / panel the line sits in
    return max(lb.x1, min(cands))


def _rewrite_lines(page: fitz.Page, placements: list) -> list:
    """Replace values by rewriting the rest of each affected line, so text after a longer or shorter value moves
    along instead of being overprinted or left with a gap. Every piece keeps its own size, colour and font style;
    if the line no longer fits before the next column / box edge / margin, its rewritten part is scaled down (to 70%
    at most). Returns the placements that are not on a normal text line (handled one by one by the caller)."""
    raw = page.get_text("rawdict")
    words = page.get_text("words")
    drawings = None
    left = list(placements)
    jobs = []
    for b in raw["blocks"]:
        for ln in b.get("lines", []):
            if ln.get("dir", (1, 0)) != (1, 0):
                continue  # rotated text: one by one
            chars = [(c["c"], fitz.Rect(c["bbox"]), sp) for sp in ln["spans"] for c in sp.get("chars", [])]
            mine = [p for p in left if any(_char_in(cb, p[0]) for _, cb, _ in chars)]
            if not mine:
                continue
            left = [p for p in left if p not in mine]
            mine.sort(key=lambda p: p[0].x0)
            start = mine[0][0].x0
            tail = [c for c in chars if (c[1].x0 + c[1].x1) / 2 >= start - 0.5]
            # pieces: [text, span, original x, width of the value it replaces (None for ordinary text)]
            runs, done, prev = [], set(), None
            for ch, cb, sp in tail:
                hit = next((k for k, (r, _) in enumerate(mine) if _char_in(cb, r)), None)
                if hit is not None:
                    if hit not in done:
                        done.add(hit)
                        r = mine[hit][0]
                        runs.append([mine[hit][1], sp, r.x0, r.width])
                    prev = None
                    continue
                gap = prev is not None and cb.x0 - prev.x1 > 0.25 * (sp.get("size") or 10)
                if runs and runs[-1][1] is sp and runs[-1][3] is None and not gap:
                    runs[-1][0] += ch
                else:
                    runs.append([ch, sp, cb.x0, None])
                prev = cb
            missed = [p for k, p in enumerate(mine) if k not in done]
            # Tamil, Hindi, ... text around the values: its stored letter order is the drawn order, so redrawing it
            # would garble it. Keep it as it is and replace only the values (a placeholder is never wider).
            if missed or any(r[3] is None and _COMPLEX.search(r[0]) for r in runs):  # overlapping text confused the line: replace this line's values one by one instead
                left += mine
                continue
            area = fitz.Rect(start, min(c[1].y0 for c in tail), max(c[1].x1 for c in tail), max(c[1].y1 for c in tail))
            if drawings is None:
                drawings = page.get_drawings()
            jobs.append((area, runs, _line_limit(page, fitz.Rect(ln["bbox"]), words, drawings)))
            size = max((c[2].get("size") or 10) for c in tail)
            band = _band(area.x0 + 0.2, area.x1 + 0.2, tail[0][2].get("origin", (0, None))[1], size, area)
            page.add_redact_annot(band, fill=False)
    return jobs, left


# Scripts whose letters must be joined ("shaped") when drawn: Indian scripts, Thai/Lao, Myanmar, Hebrew/Arabic.
_COMPLEX = re.compile(r"[\u0590-\u08FF\u0900-\u0DFF\u0E00-\u0EFF\u1000-\u109F]")


def _html(text: str, size: float, color, fontname: str) -> str:
    import html

    rgb = "#%02x%02x%02x" % tuple(round(c * 255) for c in color)
    bold = fontname in ("hebo", "hebi", "tibo", "tibi", "cobo", "cobi")
    italic = fontname in ("heit", "hebi", "tiit", "tibi", "coit", "cobi")
    family = "serif" if fontname.startswith("ti") else "monospace" if fontname.startswith("co") else "sans-serif"
    return (f'<span style="font-size:{size:.2f}px;color:{rgb};font-family:{family};font-weight:{"bold" if bold else "normal"};'
            f'font-style:{"italic" if italic else "normal"};white-space:pre">{html.escape(text)}</span>')


_SHAPED: dict = {}


def _shaped_width(text: str, size: float, fontname: str) -> float:
    """Real width of complex-script text as the HTML engine draws it (measured on a scratch page)."""
    key = (text, round(size, 2), fontname)
    if key not in _SHAPED:
        d = fitz.open()
        p = d.new_page(width=max(200, size * (len(text) + 4) * 2), height=size * 4)
        p.insert_htmlbox(fitz.Rect(0, 0, p.rect.width, p.rect.height), _html(text, size, (0, 0, 0), fontname), css="*{margin:0;padding:0}")
        # measured from the drawn pixels: the text boxes PDFs report for these scripts are not reliable
        zoom = 4
        pix = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, colorspace=fitz.csGRAY)
        w, h, buf = pix.width, pix.height, pix.samples
        ink = [x for x in range(w) if min(buf[x::w]) < 200] if text.strip() else []
        right = (ink[-1] + 1) / zoom if ink else 0.0
        # the advance includes trailing spaces; the start is the box edge (x = 0)
        trail = len(text) - len(text.rstrip())
        _SHAPED[key] = right + trail * size * 0.28
        d.close()
    return _SHAPED[key]


def _put(page: fitz.Page, x: float, baseline: float, text: str, size: float, color, fontname: str, kw: dict) -> None:
    """Draw text at a baseline. Tamil, Hindi and other complex scripts go through the HTML layout engine, which
    joins their letters correctly (plain text drawing would show broken vowel signs and conjuncts)."""
    if not _COMPLEX.search(text):
        page.insert_text(fitz.Point(x, baseline), text, fontsize=size, color=color, **kw)
        return
    top = baseline - size * 0.97
    rect = fitz.Rect(x, top, x + size * (len(text) + 4) * 2, top + size * 1.6)
    page.insert_htmlbox(rect, _html(text, size, color, fontname), css="*{margin:0;padding:0}")


def _font_kw(text: str, fontname: str) -> dict:
    if _latin(text):
        return {"fontname": fontname}
    ufile = _unicode_font()
    return {"fontname": "uni", "fontfile": ufile} if ufile else {"fontname": "china-s"}


def _text_width(text: str, kw: dict, size: float, fontname: str = FONT) -> float:
    if _COMPLEX.search(text):
        return _shaped_width(text, size, fontname)  # the unshaped font advance would be wrong
    try:
        if "fontfile" in kw:
            return fitz.Font(fontfile=kw["fontfile"]).text_length(text, fontsize=size)
        return fitz.get_text_length(text, fontname=kw["fontname"], fontsize=size)
    except Exception:  # noqa: BLE001
        return fitz.get_text_length(text, fontname=FONT, fontsize=size)


def _draw_lines(page: fitz.Page, jobs: list) -> None:
    for area, runs, limit in jobs:
        # each piece keeps its original position, moved by how much wider/narrower the values before it became
        pieces, delta = [], 0.0
        for text, sp, x, old in runs:
            st = _style(sp)
            kw = _font_kw(text, st["fontname"])
            w = _text_width(text, kw, st["size"], st["fontname"])
            pieces.append((text, st, kw, x + delta, w))
            if old is not None:
                delta += w - old
        start = area.x0
        right = max((x + w for _, _, _, x, w in pieces), default=start)
        scale = 1.0 if right <= limit or right <= start else max(0.7, (limit - start) / (right - start))
        for text, st, kw, x, w in pieces:
            if text.strip():
                _put(page, start + (x - start) * scale, st["baseline"], text, st["size"] * scale, st["color"], st["fontname"], kw)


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
                rects = [_cover(r, words) if _COMPLEX.search(old) else r
                         for r in _merge_hits(page.search_for(old)) if _whole_words(page, r, words)]
                if not rects:
                    not_found += 1
                    continue
                for r in rects:
                    if any(r.intersects(p[0]) and (r & p[0]).get_area() > 0.6 * r.get_area() for p in placements):
                        continue
                    placements.append((r, new))
            jobs, placements = _rewrite_lines(page, placements)
            spans = [sp for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for sp in ln["spans"]]
            styles = [_style_at(spans, r) for r, _ in placements]
            for (r, _), st in zip(placements, styles):
                # room on the line: up to the next word on the right, else the page margin
                nxt = [w[0] for w in words if w[0] >= r.x1 - 0.5 and min(w[3], r.y1) - max(w[1], r.y0) > 0.5 * r.height]
                st["room"] = fitz.Rect(r.x0, r.y0, max(r.x1, (min(nxt) - 3) if nxt else page.rect.x1 - 36), r.y1)
            for (r, old), st in zip(placements, styles):
                tall = bool(_COMPLEX.search(page.get_textbox(r) or ""))
                # joined scripts: the last letters can sit at the very end of the box (zero-width marks)
                shrink = _band(r.x0 + 0.4, r.x1 + (0.2 if tall else -0.4), st.get("baseline"),
                               st.get("size") or r.height * 0.78, r)
                page.add_redact_annot(shrink, fill=False)  # no fill: backgrounds, shading and boxes stay as they were
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
            _draw_lines(page, jobs)
            for (r, new), st in zip(placements, styles):
                ufile = None if _latin(new) else _unicode_font()
                font = st.get("fontname", FONT) if _latin(new) else None
                kw = {"fontname": "uni", "fontfile": ufile} if ufile else {"fontname": font or "china-s"}
                fs = _fit(st.get("room", r), new, st.get("size"), font or FONT)
                y = st.get("baseline") or r.y1 - r.height * 0.22
                _put(page, r.x0, y, new, fs, st.get("color", (0, 0, 0)), font or FONT, kw)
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
