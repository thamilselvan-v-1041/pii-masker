"""Plain text, Markdown, CSV / TSV and JSON handlers."""

from __future__ import annotations

import csv
import io
import json
import re

from ..detect import NUMERIC_PII_TYPES, classify_header
from ..masker import Unit, apply_replacements
from .base import Handler, Result


def decode(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            if enc == "utf-16" and not data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            if enc == "utf-8-sig" and not data.startswith(b"\xef\xbb\xbf"):
                enc = "utf-8"
            return text, enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace"), "utf-8"


class TextHandler(Handler):
    exts = (".txt", ".md", ".markdown", ".log", ".text", ".rtf", ".html", ".htm", ".xml", ".eml")
    label = "Text / Markdown"

    def process(self, data: bytes, tr, settings) -> Result:
        text, enc = decode(data)
        # Split into paragraphs (keeping separators) so detection runs on readable chunks.
        pieces = re.split(r"(\n\s*\n)", text)
        units = [Unit(p) if i % 2 == 0 else Unit("") for i, p in enumerate(pieces)]
        reps = tr.replacements(units)
        out = "".join(apply_replacements(p, r) if i % 2 == 0 else p for i, (p, r) in enumerate(zip(pieces, reps)))
        return Result(out.encode(enc if enc != "utf-16" else "utf-16"))

    def extract_text(self, data: bytes) -> str:
        return decode(data)[0]

    all_text = extract_text


class CSVHandler(Handler):
    exts = (".csv", ".tsv")
    label = "CSV / TSV"

    def process(self, data: bytes, tr, settings) -> Result:
        text, enc = decode(data)
        try:
            dialect = csv.Sniffer().sniff(text[:20000], delimiters=",\t;|")
        except csv.Error:
            dialect = csv.excel_tab if "\t" in text[:2000] else csv.excel
        rows = list(csv.reader(io.StringIO(text), dialect))
        if not rows:
            return Result(data)
        header_types = [classify_header(h) for h in rows[0]]
        has_header = any(header_types) or all(not re.fullmatch(r"[\d.,\-\s]*", h) for h in rows[0] if h)
        units, pos = [], []
        for r_i, row in enumerate(rows):
            for c_i, val in enumerate(row):
                is_header = has_header and r_i == 0
                ctype = None if is_header else (header_types[c_i] if c_i < len(header_types) and has_header else None)
                numeric = bool(re.fullmatch(r"[+\-]?\d[\d,]*(\.\d+)?", val.strip()))
                units.append(Unit(val, col_type=ctype, numeric=numeric, is_header=is_header, where=f"row {r_i + 1} col {c_i + 1}"))
                pos.append((r_i, c_i))
        reps = tr.replacements(units)
        for (r_i, c_i), u, r in zip(pos, units, reps):
            if r:
                rows[r_i][c_i] = apply_replacements(u.text, r)
        out = io.StringIO()
        w = csv.writer(out, dialect, lineterminator="\r\n" if "\r\n" in text[:5000] else "\n")
        w.writerows(rows)
        return Result(out.getvalue().encode(enc))

    def extract_text(self, data: bytes) -> str:
        return decode(data)[0]

    all_text = extract_text


class JSONHandler(Handler):
    exts = (".json",)
    label = "JSON"

    def process(self, data: bytes, tr, settings) -> Result:
        text, enc = decode(data)
        obj = json.loads(text)
        slots = []  # (container, key, unit)

        def walk(node, key_type):
            if isinstance(node, dict):
                for k in list(node):
                    kt = classify_header(k) if isinstance(k, str) else None
                    v = node[k]
                    if isinstance(v, (dict, list)):
                        walk(v, kt)
                    elif isinstance(v, str):
                        slots.append((node, k, Unit(v, col_type=kt, where=str(k))))
                    elif isinstance(v, (int, float)) and not isinstance(v, bool) and kt in NUMERIC_PII_TYPES and tr.mode == "mask":
                        slots.append((node, k, Unit(str(v), col_type=kt, numeric=True, where=str(k))))
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    if isinstance(v, (dict, list)):
                        walk(v, key_type)
                    elif isinstance(v, str):
                        slots.append((node, i, Unit(v, col_type=key_type)))

        walk(obj, None)
        # keys can be PII too (e.g. {"Ravi Kumar": {...}}) -> handled by text sweep on the dumped output
        reps = tr.replacements([s[2] for s in slots])
        for (container, key, u), r in zip(slots, reps):
            if r:
                new = apply_replacements(u.text, r)
                if tr.mode == "unmask":
                    num = tr.numeric_value_for(u.text)
                    container[key] = num if num is not None else new
                else:
                    container[key] = new
        indent = 2 if "\n" in text.strip()[:200] else None
        out = json.dumps(obj, ensure_ascii=False, indent=indent)
        sweep = tr.sweep(out)
        if sweep:
            out = apply_replacements(out, sweep)
        return Result(out.encode("utf-8" if enc.startswith("utf-16") else enc))

    def extract_text(self, data: bytes) -> str:
        return decode(data)[0]

    all_text = extract_text
