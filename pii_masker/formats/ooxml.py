"""DOCX / XLSX / PPTX handler working directly on the Office Open XML parts.

Editing XML in place (instead of re-saving through a high-level library) keeps
charts, pivots, styles, formulas, images and layout exactly as they were.
"""

from __future__ import annotations

import io
import re
import zipfile

from lxml import etree

from ..detect import NUMERIC_PII_TYPES, classify_header
from ..masker import Unit
from .base import Group, Handler, Ref, Result, distribute
from .placeholders import placeholder_for

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

_PARSER = etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True, remove_blank_text=False)
_NUMLIKE = re.compile(r"^[\s\d.,+\-E%()]*$")
_MEDIA = re.compile(r"(^|/)media/[^/]+\.(png|jpe?g|gif|bmp|tiff?|emf|wmf|svg|webp)$", re.I)
_COL = re.compile(r"^([A-Z]+)(\d+)$")


def ln(el) -> str:
    t = el.tag
    return t.rsplit("}", 1)[-1] if isinstance(t, str) else ""


def _nearest(el, names: set[str]):
    p = el.getparent()
    while p is not None and ln(p) not in names:
        p = p.getparent()
    return p


def col_index(ref: str) -> tuple[int, int]:
    m = _COL.match(ref or "")
    if not m:
        return 0, 0
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n, int(m.group(2))



def _header_like(texts) -> bool:
    """Header cells are short labels: no e-mail addresses, no long digit runs."""
    return all(len(t) <= 60 and "@" not in t and not re.search(r"[0-9]{5}", t) for t in texts)


def _label_like(t: str) -> bool:
    t = t.strip()
    return 0 < len(t) <= 40 and len(t.split()) <= 5 and not re.search(r"[0-9]{3}|@", t)

class OOXMLHandler(Handler):
    exts = (".docx", ".xlsx", ".pptx", ".xlsm", ".docm", ".pptm")
    label = "Office (Word / Excel / PowerPoint)"

    # ------------------------------------------------------------------ public
    def process(self, data: bytes, tr, settings) -> Result:
        ctx = _Ctx(data, tr, settings)
        ctx.run()
        return Result(ctx.build(), ctx.warnings)

    def extract_text(self, data: bytes) -> str:
        return preview_text(data)

    def all_text(self, data: bytes) -> str:
        out = []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.endswith((".xml", ".rels")):
                    try:
                        root = etree.fromstring(z.read(n), _PARSER)
                    except etree.XMLSyntaxError:
                        continue
                    for el in root.iter():
                        if not isinstance(el.tag, str):
                            continue
                        if el.text and el.text.strip():
                            out.append(el.text)
                        for v in el.attrib.values():
                            if len(v) > 2:
                                out.append(v)
                elif n.lower().endswith((".xlsx", ".docx", ".pptx")):
                    out.append(self.all_text(z.read(n)))
        return "\n".join(out)


class _Ctx:
    def __init__(self, data: bytes, tr, settings):
        self.tr = tr
        self.mode = tr.mode
        self.settings = settings
        self.warnings: list[str] = []
        self.z = zipfile.ZipFile(io.BytesIO(data))
        self.infos = self.z.infolist()
        self.raw: dict[str, bytes] = {i.filename: self.z.read(i.filename) for i in self.infos}
        self.trees: dict[str, etree._Element] = {}
        self.dirty: set[str] = set()
        self.groups: list[Group] = []
        self.post: list = []
        names = set(self.raw)
        self.kind = "docx" if "word/document.xml" in names else "xlsx" if "xl/workbook.xml" in names else "pptx" if "ppt/presentation.xml" in names else "ooxml"

    def tree(self, name: str):
        if name not in self.trees:
            try:
                self.trees[name] = etree.fromstring(self.raw[name], _PARSER)
            except etree.XMLSyntaxError:
                self.trees[name] = None
        return self.trees[name]

    def add(self, part: str, refs: list[Ref], unit: Unit, on_done=None):
        if not refs:
            return
        unit.text = "".join(r.get() for r in refs)
        if not unit.text.strip():
            return
        unit.where = unit.where or part
        self.groups.append(Group(refs, unit, on_done))
        self.dirty.add(part)

    # ------------------------------------------------------------------ collection
    def run(self):
        xml_parts = sorted(n for n in self.raw if n.endswith((".xml", ".rels")))
        if self.kind == "xlsx":
            self._collect_xlsx()
        for name in xml_parts:
            if name.startswith("xl/worksheets/") or name == "xl/sharedStrings.xml":
                continue
            root = self.tree(name)
            if root is None:
                continue
            self._collect_paragraphs(name, root)
            self._collect_misc(name, root)
        reps = self.tr.replacements([g.unit for g in self.groups])
        for g, r in zip(self.groups, reps):
            distribute(g.refs, r)
            if g.on_done:
                g.on_done(g, r)
        for fn in self.post:
            fn()
        self._universal_sweep(xml_parts)
        if self.mode == "mask":
            self._scrub()
        self._embeddings()

    def _collect_paragraphs(self, name: str, root):
        table_types = self._table_types(root)
        for ns in (W, A):
            for p in root.iter(ns + "p"):
                ctype, is_header = table_types.get(p, (None, False))
                for tag in ("t", "delText", "instrText"):
                    refs = [Ref(t, preserve_ns=XML_SPACE) for t in p.iter(ns + tag) if _nearest(t, {"p"}) is p]
                    self.add(name, refs, Unit("", col_type=ctype if tag == "t" else None, is_header=is_header))

    def _table_types(self, root) -> dict:
        out = {}
        for ns in (W, A):
            for tbl in root.iter(ns + "tbl"):
                rows = [r for r in tbl if ln(r) == "tr"]
                if len(rows) < 2:
                    continue

                def cells(row):
                    return [c for c in row if ln(c) == "tc"]

                def ptxt(cell):
                    return "".join(t.text or "" for t in cell.iter(ns + "t") if _nearest(t, {"tbl"}) is tbl)

                first = [ptxt(c) for c in cells(rows[0])]
                # vertical "label | value" table: each row's first cell labels the cells after it
                labels = [ptxt(cells(r)[0]) if cells(r) else "" for r in rows]
                if len(cells(rows[0])) <= 3 and sum(1 for t in labels if _label_like(t)) >= max(2, int(len(rows) * 0.7)) \
                        and not (_header_like(first) and sum(1 for t in first if classify_header(t)) >= 2):
                    for r in rows:
                        cs = cells(r)
                        if not cs:
                            continue
                        rtype = classify_header(ptxt(cs[0]))
                        for p in cs[0].iter(ns + "p"):
                            out[p] = (None, True)
                        for c in cs[1:]:
                            for p in c.iter(ns + "p"):
                                if _nearest(p, {"tc"}) is c:
                                    out[p] = (rtype, False)
                    continue
                head = [classify_header(t) for t in first]
                if not any(head) or not _header_like(first):
                    continue
                for c in cells(rows[0]):
                    for p in c.iter(ns + "p"):
                        out[p] = (None, True)
                for r in rows[1:]:
                    for i, c in enumerate(cells(r)):
                        if i < len(head) and head[i]:
                            for p in c.iter(ns + "p"):
                                if _nearest(p, {"tc"}) is c:
                                    out[p] = (head[i], False)
        return out

    def _collect_misc(self, name: str, root):
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            l = ln(el)
            # authors of comments / tracked changes / people
            for attr in list(el.attrib):
                al = attr.rsplit("}", 1)[-1]
                if al in ("author", "initials") or (l in ("cmAuthor", "author", "person") and al in ("name", "displayName")):
                    self.add(name, [Ref(el, attr)], Unit("", col_type="PER"))
                elif al == "userId" and l in ("presenceInfo", "person", "author"):
                    self.add(name, [Ref(el, attr)], Unit("", col_type="EML"))
            if l == "Relationship" and el.get("TargetMode") == "External":
                self.add(name, [Ref(el, "Target")], Unit(""))
            elif name == "docProps/core.xml" and l in ("title", "subject", "description", "keywords", "category"):
                self.add(name, [Ref(el)], Unit(""))
            elif name == "docProps/custom.xml" and l in ("lpwstr", "lpstr", "bstr"):
                self.add(name, [Ref(el)], Unit(""))
            elif l == "v" and _nearest(el, {"strCache", "multiLvlStrCache"}) is not None:
                self.add(name, [Ref(el)], Unit(""))  # chart category / series labels
            elif l == "text" and ln(el.getparent() if el.getparent() is not None else el) in ("cm", "threadedComment") and len(el) == 0:
                self.add(name, [Ref(el)], Unit(""))
            elif l in ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"):
                self.add(name, [Ref(el)], Unit(""))
            elif name.startswith("xl/comments") and l == "text":
                refs = [Ref(t, preserve_ns=XML_SPACE) for t in el.iter() if ln(t) == "t" and _nearest(t, {"rPh"}) is None]
                self.add(name, refs, Unit(""))
            elif name.startswith("xl/comments") and l == "author":
                self.add(name, [Ref(el)], Unit("", col_type="PER"))
            elif name.startswith("xl/pivotCache/pivotCacheDefinition") and l == "cacheField":
                ctype = classify_header(el.get("name", ""))
                for s in el.iter():
                    if ln(s) == "s" and s.get("v"):
                        self.add(name, [Ref(s, "v")], Unit("", col_type=ctype))

    # ------------------------------------------------------------------ xlsx cells
    def _collect_xlsx(self):
        sst_root = self.tree("xl/sharedStrings.xml") if "xl/sharedStrings.xml" in self.raw else None
        sst_items = [si for si in sst_root if ln(si) == "si"] if sst_root is not None else []

        def si_text(si):
            return "".join(t.text or "" for t in si.iter() if ln(t) == "t" and _nearest(t, {"rPh"}) is None)

        sst_text = [si_text(si) for si in sst_items]
        sst_ctx: dict[int, tuple[str | None, bool]] = {}
        numeric_restore = []  # (cell, ns, original_text) for unmask mode

        for name in sorted(n for n in self.raw if n.startswith("xl/worksheets/") and n.endswith(".xml")):
            root = self.tree(name)
            if root is None:
                continue
            ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
            rows: dict[int, list] = {}
            for c in root.iter(ns + "c"):
                col, rown = col_index(c.get("r", ""))
                t = c.get("t")
                v = c.find(ns + "v")
                f = c.find(ns + "f")
                if t == "s" and v is not None and v.text and v.text.strip().isdigit():
                    idx = int(v.text)
                    text, kind = (sst_text[idx] if idx < len(sst_text) else ""), "s"
                elif t == "inlineStr":
                    is_ = c.find(ns + "is")
                    text = "".join(x.text or "" for x in is_.iter() if ln(x) == "t") if is_ is not None else ""
                    kind = "inline"
                elif t == "str":
                    text, kind = (v.text or "") if v is not None else "", "str"
                elif t in (None, "n") and v is not None:
                    text, kind = v.text or "", "num"
                else:
                    continue
                rows.setdefault(rown, []).append((col, c, kind, text, f is not None, v))
            col_types: dict[int, str | None] = {}
            for rown in sorted(rows):
                cells = rows[rown]
                strs = [x for x in cells if x[2] != "num" and x[3].strip()]
                nums = [x for x in cells if x[2] == "num"]
                classified = {x[0]: classify_header(x[3]) for x in strs}
                n_cls = sum(1 for v in classified.values() if v)
                is_header = len(strs) >= 2 and n_cls >= 1 and len(nums) <= len(strs) // 3 and _header_like([x[3] for x in strs]) \
                    and (not col_types or n_cls >= max(2, len(strs) // 2))
                if is_header:
                    col_types = classified
                for col, c, kind, text, has_f, v in cells:
                    ctype = None if is_header else col_types.get(col)
                    if kind == "s":
                        idx = int(v.text)
                        prev = sst_ctx.get(idx)
                        if prev is None or (prev[0] is None and ctype) or (prev[1] and not is_header):
                            sst_ctx[idx] = (ctype or (prev[0] if prev else None), is_header and (prev is None or prev[1]))
                    elif kind == "inline":
                        is_ = c.find(ns + "is")
                        if is_ is None:
                            continue
                        refs = [Ref(x, preserve_ns=XML_SPACE) for x in is_.iter() if ln(x) == "t"]
                        self.add(name, refs, Unit("", col_type=ctype, is_header=is_header, where=f"{name}!{c.get('r')}"))
                    elif kind == "str":
                        self.add(name, [Ref(v)], Unit("", col_type=ctype, where=f"{name}!{c.get('r')}"))
                    elif kind == "num" and self.mode == "mask" and ctype in NUMERIC_PII_TYPES and not has_f:
                        self.add(name, [Ref(v)], Unit("", col_type=ctype, numeric=True, where=f"{name}!{c.get('r')}"),
                                 on_done=self._to_inline(c, ns))
                    if self.mode == "unmask" and kind in ("s", "inline", "str") and not has_f:
                        numeric_restore.append((name, c, ns, text))

        if self.mode == "unmask":
            # decide numeric restoration from the *original* (masked) texts before they are rewritten
            for name, c, ns, text in numeric_restore:
                num = self.tr.numeric_value_for(text)
                if num is not None:
                    self.post.append(self._to_number(name, c, ns, num))
        for i, si in enumerate(sst_items):
            ctype, is_header = sst_ctx.get(i, (None, False))
            refs = [Ref(t, preserve_ns=XML_SPACE) for t in si.iter() if ln(t) == "t" and _nearest(t, {"rPh"}) is None]
            self.add("xl/sharedStrings.xml", refs, Unit("", col_type=ctype, is_header=is_header, where=f"shared string {i}"))

    def _to_inline(self, c, ns):
        def done(group, reps):
            if not reps:
                return
            v = c.find(ns + "v")
            text = v.text if v is not None else ""
            if v is not None:
                c.remove(v)
            c.set("t", "inlineStr")
            is_ = etree.SubElement(c, ns + "is")
            t = etree.SubElement(is_, ns + "t")
            t.text = text
        return done

    def _to_number(self, name, c, ns, num):
        def fn():
            for child in list(c):
                if ln(child) in ("v", "is"):
                    c.remove(child)
            if "t" in c.attrib:
                del c.attrib["t"]
            v = etree.SubElement(c, ns + "v")
            v.text = str(num)
            self.dirty.add(name)
        return fn

    # ------------------------------------------------------------------ sweep / scrub
    def _universal_sweep(self, xml_parts):
        """Second net: catch known values / tokens anywhere else in any XML part."""
        skip_attr = {"r", "s", "t", "id", "Id", "rId", "uri", "val", "type", "style", "styleId", "spans", "ref", "sqref"}
        for name in xml_parts:
            if name == "[Content_Types].xml":
                continue
            root = self.tree(name)
            if root is None:
                continue
            in_sheet = name.startswith("xl/worksheets/")
            changed = False
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                l = ln(el)
                if el.text and not (in_sheet and l in ("v", "f")) and not _NUMLIKE.match(el.text):
                    reps = self.tr.sweep(el.text)
                    if reps:
                        distribute([Ref(el)], reps)
                        changed = True
                for k, val in list(el.attrib.items()):
                    if k.rsplit("}", 1)[-1] in skip_attr or len(val) < 3 or _NUMLIKE.match(val):
                        continue
                    reps = self.tr.sweep(val)
                    if reps:
                        distribute([Ref(el, k)], reps)
                        changed = True
            if changed:
                self.dirty.add(name)

    def _scrub(self):
        """Mask mode only: remove metadata that identifies people, images and thumbnails."""
        core = "docProps/core.xml"
        if core in self.raw and self.tree(core) is not None:
            for el in self.tree(core).iter():
                if isinstance(el.tag, str) and ln(el) in ("creator", "lastModifiedBy") and el.text:
                    el.text = ""
                    self.dirty.add(core)
        app = "docProps/app.xml"
        if app in self.raw and self.tree(app) is not None:
            for el in self.tree(app).iter():
                if isinstance(el.tag, str) and ln(el) in ("Company", "Manager") and el.text:
                    el.text = ""
                    self.dirty.add(app)
        stripped = 0
        for name in list(self.raw):
            if name.startswith("docProps/thumbnail"):
                self.raw[name] = placeholder_for(name)
            elif self.settings.strip_images and _MEDIA.search(name):
                self.raw[name] = placeholder_for(name)
                stripped += 1
        if stripped:
            self.warnings.append(f"{stripped} image(s) replaced with blank placeholders (images can contain PII such as photos or signatures).")

    def _embeddings(self):
        for name in list(self.raw):
            if "/embeddings/" not in name:
                continue
            low = name.lower()
            if low.endswith((".xlsx", ".docx", ".pptx", ".xlsm")):
                try:
                    sub = OOXMLHandler().process(self.raw[name], self.tr, self.settings)
                    self.raw[name] = sub.data
                except Exception as e:  # noqa: BLE001
                    if self.mode == "mask":
                        self.raw[name] = b""
                        self.warnings.append(f"Embedded file {name} could not be processed and was removed ({e}).")
            elif self.mode == "mask":
                self.raw[name] = b""
                self.warnings.append(f"Embedded object {name} removed (cannot be checked for PII).")

    # ------------------------------------------------------------------ write
    def build(self) -> bytes:
        for name in self.dirty:
            root = self.trees.get(name)
            if root is not None:
                self.raw[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
            for info in self.infos:
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = info.compress_type
                zi.external_attr = info.external_attr
                zo.writestr(zi, self.raw[info.filename])
        return out.getvalue()


# ---------------------------------------------------------------------- preview
def preview_text(data: bytes, max_chars: int = 400_000) -> str:
    out: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if "xl/workbook.xml" in names:
            sst = []
            if "xl/sharedStrings.xml" in names:
                root = etree.fromstring(z.read("xl/sharedStrings.xml"), _PARSER)
                for si in root:
                    if ln(si) == "si":
                        sst.append("".join(t.text or "" for t in si.iter() if ln(t) == "t" and _nearest(t, {"rPh"}) is None))
            wb = etree.fromstring(z.read("xl/workbook.xml"), _PARSER)
            rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"), _PARSER) if "xl/_rels/workbook.xml.rels" in names else None
            rid_target = {r.get("Id"): r.get("Target") for r in rels} if rels is not None else {}
            for sh in wb.iter():
                if ln(sh) != "sheet":
                    continue
                rid = next((v for k, v in sh.attrib.items() if k.endswith("}id")), None)
                target = rid_target.get(rid, "")
                path = target.lstrip("/") if target.startswith("/") else "xl/" + target
                if path not in names:
                    continue
                out.append(f"## Sheet: {sh.get('name')}")
                root = etree.fromstring(z.read(path), _PARSER)
                ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
                for row in root.iter(ns + "row"):
                    vals = []
                    for c in row:
                        if ln(c) != "c":
                            continue
                        t, v = c.get("t"), c.find(ns + "v")
                        if t == "s" and v is not None and v.text and v.text.isdigit():
                            i = int(v.text)
                            vals.append(sst[i] if i < len(sst) else "")
                        elif t == "inlineStr":
                            vals.append("".join(x.text or "" for x in c.iter() if ln(x) == "t"))
                        elif v is not None:
                            vals.append(v.text or "")
                        else:
                            vals.append("")
                    if any(x.strip() for x in vals):
                        out.append("\t".join(vals))
                    if sum(len(x) for x in out) > max_chars:
                        out.append("… (truncated)")
                        return "\n".join(out)
        else:
            parts = [n for n in names if re.match(r"(word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml|ppt/slides/slide\d+\.xml|ppt/notesSlides/notesSlide\d+\.xml)$", n)]
            parts.sort(key=lambda n: (not n.startswith("word/document"), int(re.sub(r"\D", "", n) or 0), n))
            for n in parts:
                root = etree.fromstring(z.read(n), _PARSER)
                if n.startswith("ppt/"):
                    out.append(f"## {n.split('/')[-1].replace('.xml', '')}")
                for ns in (W, A):
                    for p in root.iter(ns + "p"):
                        txt = "".join(t.text or "" for t in p.iter(ns + "t") if _nearest(t, {"p"}) is p)
                        if txt.strip():
                            out.append(txt)
                if sum(len(x) for x in out) > max_chars:
                    out.append("… (truncated)")
                    break
    return "\n".join(out)
