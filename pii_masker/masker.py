"""Mask / unmask transformers used by every file-format handler.

A handler collects *units* of text (a paragraph, a cell, a comment ...), asks the
transformer for replacements (start, end, new_text) per unit, and writes them
back in place so the file keeps its format.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import tokens as tk
from .detect import NUMERIC_PII_TYPES, PLACEHOLDER_VALUES, Detector, Span
from .detect.engine import STOP_ENTITIES, merge_spans
from .detect.engine import standalone_label
from .detect.medical import is_lab_term
from .detect.names import confirmed_hints, hint_spans, title_name
from .detect.public import BRANDS, PRODUCTS

_NAMELIKE_PRODUCTS = {"zoom", "signal"}  # also surnames / words in names: keep them as name parts
from .vault import Vault

Replacement = tuple[int, int, str]

_TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "shri", "smt", "sri", "thiru", "tmt", "selvi", "kumari", "kum", "adv", "er"}
try:
    from spacy.lang.en.stop_words import STOP_WORDS as _SPACY_STOP
except Exception:  # pragma: no cover
    _SPACY_STOP = set()


@dataclass
class Unit:
    text: str
    col_type: str | None = None  # entity type forced by a column header / JSON key
    numeric: bool = False  # the original cell / value was a number
    is_header: bool = False
    where: str = ""  # human readable location, for reports


@dataclass
class MaskStats:
    entities: dict[str, dict] = field(default_factory=dict)  # token -> {type, value, count, sources}
    by_type: Counter = field(default_factory=Counter)

    def add(self, token: str, etype: str, value: str, source: str):
        e = self.entities.setdefault(token, {"token": token, "type": etype, "value": value, "count": 0, "sources": set()})
        e["count"] += 1
        e["sources"].add(source)
        self.by_type[etype] += 1

    def as_dict(self) -> dict:
        ents = sorted(self.entities.values(), key=lambda x: (x["type"], -x["count"]))
        return {
            "total": sum(self.by_type.values()),
            "unique": len(self.entities),
            "by_type": dict(self.by_type),
            "entities": [{**e, "sources": sorted(e["sources"])} for e in ents],
        }


def _flex(value: str) -> str:
    """Regex for a known value: case/whitespace tolerant; digit values tolerate separators."""
    digits = re.sub(r"\D", "", value)
    core = re.sub(r"[\s\-+().]", "", value)
    if len(digits) >= 6 and len(digits) >= 0.7 * len(core) and not re.search(r"[A-Za-z]", value):
        return r"(?<![0-9])" + r"[ \-.]?".join(digits) + r"(?![0-9])"
    words = [re.escape(w) for w in value.split()]
    return r"(?<![\w@.])" + r"\s+".join(words) + r"(?![\w@])"


_WORD = re.compile(r"\w+")
_DIGIT_RUN = re.compile(r"(?<![0-9A-Za-z])\+?[0-9](?:[ \-.]?[0-9]){5,22}(?![0-9])")


def _is_digit_value(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    core = re.sub(r"[\s\-+().]", "", value)
    return len(digits) >= 6 and len(digits) >= 0.7 * len(core) and not re.search(r"[A-Za-z]", value)


def _not_personal(v: str) -> bool:
    from .detect.engine import standalone_label
    from .detect.medical import is_lab_term
    return is_lab_term(v) or bool(standalone_label(v))


class KnownMatcher:
    """Finds every known vault value in a text (the 'known values sweep').

    Indexed by first word (text values) and by digit sequence (phones, IDs,
    accounts), so cost grows with the text, not with the size of the vault.
    """

    def __init__(self, vault: Vault):
        self._words: dict[str, list[tuple[int, re.Pattern, str]]] = {}
        self._parts: dict[str, str] = {}
        self._digits: dict[str, str] = {}
        self._dlens: set[int] = set()
        for token, e in vault.active():
            v = e["v"].strip()
            if len(v) < 3:
                continue
            if _not_personal(v):
                continue  # an older mistake in the vault (a lab test, a label): never matched again
            if token in vault.parts:
                self._parts[v] = token
                self._parts[v.upper()] = token
                continue
            if _is_digit_value(v):
                d = re.sub(r"\D", "", v)
                self._digits[d] = token
                self._dlens.add(len(d))
                continue
            first = _WORD.search(v)
            if not first:
                continue
            rx = re.compile(_flex(v), re.IGNORECASE)
            self._words.setdefault(first.group(0).casefold(), []).append((len(v), rx, token))
        for k in self._words:
            self._words[k].sort(key=lambda x: -x[0])

    def find(self, text: str) -> list[Span]:
        out: list[Span] = []
        if self._words or self._parts:
            for m in _WORD.finditer(text):
                w = m.group(0)
                cands = self._words.get(w.casefold())
                if cands:
                    # the value may start just before the word (e.g. a leading '+' or quote) - try at the word start
                    for _, rx, token in cands:
                        mm = rx.match(text, m.start())
                        if mm:
                            out.append(Span(mm.start(), mm.end(), token, 1.0, "known", mm.group(0)))
                            break
                pt = self._parts.get(w)
                if pt:
                    out.append(Span(m.start(), m.end(), pt, 1.0, "known", w))
        if self._digits:
            for m in _DIGIT_RUN.finditer(text):
                raw = m.group(0)
                pos = [i for i, ch in enumerate(raw) if ch.isdigit()]
                d = "".join(raw[i] for i in pos)
                best = None
                for ln_ in sorted(self._dlens, reverse=True):
                    if ln_ > len(d):
                        continue
                    for st in range(0, len(d) - ln_ + 1):
                        tok = self._digits.get(d[st: st + ln_])
                        if tok:
                            best = (st, ln_, tok)
                            break
                    if best:
                        break
                if best:
                    st, ln_, tok = best
                    s0 = m.start() + pos[st]
                    e0 = m.start() + pos[st + ln_ - 1] + 1
                    out.append(Span(s0, e0, tok, 1.0, "known", text[s0:e0]))
        return out


class MaskTransformer:
    mode = "mask"

    def __init__(self, vault: Vault, detector: Detector):
        self.vault = vault
        self.detector = detector
        self.stats = MaskStats()
        self._known: KnownMatcher | None = None
        self.filename_hints: list[str] = []  # name words from a person's file name (detect.names.file_name_hints)

    # ---- helpers
    def _is_part(self, value: str) -> bool:
        from .vault import value_key

        return self.vault.index.get(value_key(value)) in self.vault.parts

    def _register_parts(self, value: str):
        words = re.split(r"[\s,]+", value)
        if len(words) < 2:
            return
        for w in words:
            w = w.strip(".'-")
            lw = w.casefold()
            if len(w) < 3 or not w.isalpha() or not w[0].isupper() or lw in _TITLES or lw in _SPACY_STOP or lw in STOP_ENTITIES \
                    or lw in BRANDS or (lw in PRODUCTS and lw not in _NAMELIKE_PRODUCTS):
                continue
            self.vault.token_for("PER", w, part=True)

    def _forced_span(self, u: Unit) -> Span | None:
        raw = u.text
        val = raw.strip()
        if val.casefold() in PLACEHOLDER_VALUES or val.casefold() in self.detector.allow:
            return None  # the never-mask list applies to typed columns too
        if u.numeric and u.col_type not in NUMERIC_PII_TYPES:
            return None
        if u.col_type in ("PER", "ORG", "ADR", "LOC") and is_lab_term(val):
            return None  # "Serum Creatinine" under a column read as names: a lab test, not a person
        if not u.numeric and u.col_type in NUMERIC_PII_TYPES and not re.search(r"[0-9]", val) and u.col_type != "UPI":
            return None  # e.g. "Not provided" in a phone column
        s = raw.index(val) if val else 0
        return Span(s, s + len(val), u.col_type, 1.0, "header", val)

    def _context_names(self, units: list[Unit], pass1: list[list[Span]]) -> None:
        """Names with no label or title: a name alone on one of the first lines ("Kavya Raghunathan" heading a
        resume), and the person's name from the file name ("Resume_Kavya_Raghunathan.docx")."""
        def free(i: int, s: int, e: int) -> bool:
            return not any(sp.start < e and s < sp.end for sp in pass1[i])

        def add(i: int, s: int, e: int, source: str) -> None:
            val = units[i].text[s:e]
            if val.strip().casefold() in self.detector.allow or val.strip() in self.vault.tokens or not free(i, s, e):
                return
            pass1[i].append(Span(s, e, "PER", 0.9, source, val))

        prose = [i for i, u in enumerate(units) if u.text and u.text.strip() and not u.is_header and not u.col_type
                 and not u.numeric]
        for i in prose[:3]:
            r = title_name(units[i].text)
            if r and not standalone_label(units[i].text) and not is_lab_term(units[i].text):
                add(i, r[0], r[1], "title")
        self._label_values(units, pass1)
        # Kept only when the full name is in the document; the pipeline's leak check then uses the same words.
        self.filename_hints = confirmed_hints([u.text for u in units], self.filename_hints)
        if self.filename_hints:
            for i, u in enumerate(units):
                if u.text and not (u.numeric and not u.col_type):
                    for s, e in hint_spans(u.text, self.filename_hints):
                        add(i, s, e, "file name")

    _PIN_END = re.compile(r"[-,\s][1-9][0-9]{2}\s?[0-9]{3}\s*\.?\s*$")

    def _label_values(self, units: list[Unit], pass1: list[list[Span]]) -> None:
        """A label on its own ("Address", "Patient Name") with its value in the next piece of text, as PDFs and
        tables lay them out: the whole value is masked, and for an address also its next line when that line
        ends with a PIN code ("CONTACT ... - 600042")."""
        def take(j: int, s: int, e: int, etype: str, source: str) -> None:
            val = units[j].text[s:e]
            if not val.strip() or val.strip().casefold() in self.detector.allow or val.strip() in self.vault.tokens:
                return
            pass1[j][:] = [sp for sp in pass1[j] if sp.end <= s or sp.start >= e]   # the whole value replaces parts of it
            pass1[j].append(Span(s, e, etype, 0.9, source, val))

        n = len(units)
        for i, u in enumerate(units):
            etype = standalone_label(u.text) if u.text and not u.numeric else None
            if not etype:
                continue
            j = i + 1
            while j < n and j <= i + 3 and (units[j].text or "").strip() in ("", ":", "-", "=", ":-"):
                j += 1
            if j >= n or not units[j].text or standalone_label(units[j].text):
                continue
            text = units[j].text
            s = len(text) - len(text.lstrip(" \t:=-"))
            e = len(text.rstrip())
            if e - s < 2 or e - s > 160:
                continue
            if etype in ("PER", "ORG"):
                from .detect.engine import _NAME_RUN
                nm = _NAME_RUN.match(text, s, e)
                if not nm or not nm.group(1):
                    continue
                s, e = nm.span(1)
                e = s + len(text[s:e].rstrip(" ,.-"))
            take(j, s, e, etype, "label")
            if etype == "ADR" and j + 1 < n:
                nxt = units[j + 1].text or ""
                if 0 < len(nxt.strip()) <= 100 and ":" not in nxt and self._PIN_END.search(nxt):
                    a = len(nxt) - len(nxt.lstrip())
                    take(j + 1, a, len(nxt.rstrip()), "ADR", "label")

    # ---- main api
    def replacements(self, units: list[Unit]) -> list[list[Replacement]]:
        pass1: list[list[Span]] = [[] for _ in units]
        to_detect: list[int] = []
        for i, u in enumerate(units):
            if not u.text or u.is_header:
                if u.is_header and u.text:
                    to_detect.append(i)  # headers can still contain PII ("Ravi's sales")
                continue
            if u.col_type and u.col_type not in ("EML", "PHN", "URL", "UPI"):
                sp = self._forced_span(u)
                if sp:
                    pass1[i].append(sp)
                continue
            if u.numeric and not u.col_type:
                continue  # plain numbers (amounts) are not PII unless their column says so
            to_detect.append(i)
        detected = self.detector.detect_batch([units[i].text for i in to_detect])
        # a placeholder already in the text (e.g. an AI result masked again) is never personal data
        detected = [[sp for sp in spans if units[i].text[sp.start: sp.end].strip() not in self.vault.tokens]
                    for i, spans in zip(to_detect, detected)]
        for i, spans in zip(to_detect, detected):
            u = units[i]
            if u.col_type and not spans:
                sp = self._forced_span(u)
                if sp:
                    spans = [sp]
            pass1[i] = spans
        self._context_names(units, pass1)
        # register
        for i, spans in enumerate(pass1):
            for sp in spans:
                whole = units[i].numeric and sp.start == 0 and sp.end == len(units[i].text)
                self.vault.token_for(sp.etype, sp.text, numeric=whole)
                if sp.etype == "PER":
                    self._register_parts(sp.text)
        # pass 2: sweep every unit for every known value (consistency + recall)
        self._known = KnownMatcher(self.vault)
        out: list[list[Replacement]] = []
        for i, u in enumerate(units):
            if not u.text:
                out.append([])
                continue
            spans = [Span(s.start, s.end, s.etype, s.score, s.source, s.text) for s in pass1[i]]
            if not (u.numeric and not u.col_type):
                for k in self._known.find(u.text):
                    k.etype = self.vault.lookup(k.etype)["t"]  # KnownMatcher stores token in etype slot
                    spans.append(Span(k.start, k.end, k.etype, 1.0, "known", k.text))
            reps = []
            for sp in merge_spans(spans):
                val = u.text[sp.start: sp.end]
                # a re-found name part stays a part (matched case-sensitively), so "Connect" in a name
                # does not turn the word "connect" everywhere into PII
                token = self.vault.token_for(sp.etype, val, part=sp.source == "known" and self._is_part(val))
                entry = self.vault.lookup(token)
                self.stats.add(token, entry["t"], entry["v"], sp.source)
                reps.append((sp.start, sp.end, token))
            out.append(reps)
        return out

    def sweep(self, text: str) -> list[Replacement]:
        """Cheap pass for parts of a file without structure (metadata, chart caches ...)."""
        if self._known is None:
            self._known = KnownMatcher(self.vault)
        reps = []
        spans = []
        for k in self._known.find(text):
            spans.append(Span(k.start, k.end, k.etype, 1.0, "known", k.text))
        for sp in merge_spans(spans):
            token = sp.etype  # token stored in etype slot by KnownMatcher
            entry = self.vault.lookup(token)
            # known match may be a formatting variant of the value; map through the vault index
            val = text[sp.start: sp.end]
            token = self.vault.token_for(entry["t"], val, part=self._is_part(val))
            self.stats.add(token, entry["t"], entry["v"], "known")
            reps.append((sp.start, sp.end, token))
        return reps


@dataclass
class UnmaskStats:
    found: int = 0
    resolved: int = 0
    repaired: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    by_type: Counter = field(default_factory=Counter)

    def as_dict(self):
        return {
            "found": self.found,
            "resolved": self.resolved,
            "repaired": self.repaired[:200],
            "unknown": sorted(set(self.unknown))[:200],
            "unknown_count": len(self.unknown),
            "by_type": dict(self.by_type),
            "accuracy": round(100.0 * self.resolved / self.found, 2) if self.found else 100.0,
        }


def _near(a: str, b: str) -> bool:
    """Hamming distance <= 1 or one adjacent transposition."""
    if len(a) != len(b):
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diff) <= 1:
        return True
    return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


class UnmaskTransformer:
    mode = "unmask"

    def __init__(self, vault: Vault, both: bool = False):
        self.vault = vault
        # both: write "real value [placeholder]" (the preview's "Masked + real values"), for the user's own copy
        self.both = both
        self.stats = UnmaskStats()
        self._by_prefix: dict[str, list[str]] = {}
        for t in vault.tokens:
            if tk.is_legacy(t):
                self._by_prefix.setdefault(t.split("_")[0], []).append(t)
        self._known = {t for t in vault.tokens if not tk.is_legacy(t)}
        self._lower = tk.lower_map(self._known)
        self._by_len: dict[int, list[str]] = {}
        for t in self._known:
            self._by_len.setdefault(len(t), []).append(t)

    def resolve(self, prefix: str, raw_body: str) -> tuple[str | None, str]:
        prefix = prefix.upper()
        c = tk.canonical(prefix, raw_body)
        if c and c in self.vault.tokens:
            return c, "exact"
        body = tk.normalize_body(raw_body)
        cands = [t for t in self._by_prefix.get(prefix, []) if _near(t.split("_", 1)[1], body)]
        if len(cands) == 1:
            return cands[0], "repaired"
        return None, "unknown"

    def find(self, text: str) -> list[tuple[int, int, str, str, str]]:
        """-> list of (start, end, raw, token|None, how)"""
        hits = []
        taken: list[tuple[int, int]] = []

        def free(s, e):
            return not any(s < te and ts < e for ts, te in taken)

        # current placeholders first (by vault lookup): one with 9 characters after the type looks like a legacy one
        for s, e, raw, token, how in tk.find_new(text, self._known, self._lower):
            if free(s, e):
                taken.append((s, e))
                hits.append((s, e, raw, token, how))
        # one mistyped / swapped character: restored only when exactly one placeholder is that close
        for m in tk.WORD_RE.finditer(text):
            s, e, w = m.start(), m.end(), m.group(0)
            if not free(s, e) or not tk.looks_like_token(w):
                continue
            cands = [t for t in self._by_len.get(len(w), ()) if _near(t, w)]
            if len(cands) == 1:
                taken.append((s, e))
                hits.append((s, e, w, cands[0], "repaired"))
        # legacy PER_XXXXXXXXX placeholders, by shape and checksum
        for rx in (tk.TOKEN_RE, tk.LOOSE_TOKEN_RE):
            for m in rx.finditer(text):
                s, e = m.span()
                if not free(s, e):
                    continue
                token, how = self.resolve(m.group(1), m.group(2))
                if token is None and (rx is tk.LOOSE_TOKEN_RE or tk.looks_like_token(m.group(0))):
                    continue  # loose matches only count when they resolve; a current-format word is not a legacy one
                taken.append((s, e))
                hits.append((s, e, m.group(0), token, how))
        return sorted(hits)

    def _reps(self, text: str) -> list[Replacement]:
        reps = []
        for s, e, raw, token, how in self.find(text):
            self.stats.found += 1
            if token is None:
                self.stats.unknown.append(raw)
                continue
            entry = self.vault.lookup(token)
            self.stats.resolved += 1
            self.stats.by_type[entry["t"]] += 1
            if how == "repaired":
                self.stats.repaired.append({"seen": raw, "token": token})
            reps.append((s, e, f"{entry['v']} [{token}]" if self.both else entry["v"]))
        return reps

    def replacements(self, units: list[Unit]) -> list[list[Replacement]]:
        return [self._reps(u.text) if u.text else [] for u in units]

    def sweep(self, text: str) -> list[Replacement]:
        return self._reps(text)

    def numeric_value_for(self, text: str):
        """If text is exactly one token for a value that was a number, return that number."""
        if self.both:
            return None  # "value [placeholder]" stays text
        hits = self.find(text.strip())
        if len(hits) == 1 and hits[0][0] == 0 and hits[0][1] == len(text.strip()) and hits[0][3]:
            e = self.vault.lookup(hits[0][3])
            if e.get("n"):
                v = e["v"]
                try:
                    return int(v) if re.fullmatch(r"-?\d+", v) else float(v)
                except ValueError:
                    return None
        return None


def apply_replacements(text: str, reps: list[Replacement]) -> str:
    for s, e, new in sorted(reps, key=lambda r: -r[0]):
        text = text[:s] + new + text[e:]
    return text


def leak_scan(vault: Vault, text: str, limit: int = 50) -> list[str]:
    """Return real values still present in text (should be empty after masking)."""
    km = KnownMatcher(vault)
    hits = []
    for sp in km.find(text):
        hits.append(sp.text)
        if len(hits) >= limit:
            break
    return sorted(set(hits))
