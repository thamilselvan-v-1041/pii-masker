from __future__ import annotations

from dataclasses import dataclass, field

from ..masker import Unit


class Ref:
    """A writable text location inside a parsed document (element text or attribute)."""

    __slots__ = ("el", "attr", "preserve_ns")

    def __init__(self, el, attr: str | None = None, preserve_ns: str | None = None):
        self.el = el
        self.attr = attr
        self.preserve_ns = preserve_ns

    def get(self) -> str:
        return (self.el.get(self.attr) if self.attr else self.el.text) or ""

    def set(self, v: str) -> None:
        if self.attr:
            self.el.set(self.attr, v)
            return
        self.el.text = v
        if self.preserve_ns and v and (v[0].isspace() or v[-1].isspace()):
            self.el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


@dataclass
class Group:
    """One logical text unit spread over one or more Refs (e.g. a paragraph split into runs)."""

    refs: list[Ref]
    unit: Unit
    on_done: object = None  # optional callback(group, new_text, reps)

    @property
    def text(self) -> str:
        return "".join(r.get() for r in self.refs)


def distribute(refs: list[Ref], reps) -> None:
    """Apply replacements over text split across several nodes, keeping each node's formatting."""
    if not reps:
        return
    texts = [r.get() for r in refs]
    orig = list(texts)
    offs, o = [], 0
    for t in texts:
        offs.append(o)
        o += len(t)
    total = o

    def node_at(pos: int, is_end: bool) -> int:
        for k in range(len(texts)):
            ln = len(orig[k])
            if ln == 0:
                continue
            if (offs[k] <= pos < offs[k] + ln) or (is_end and offs[k] < pos <= offs[k] + ln):
                return k
        return len(texts) - 1

    for s, e, new in sorted(reps, key=lambda r: -r[0]):
        if s >= total and total > 0:
            s = e = total
        i = node_at(s, False)
        j = node_at(e, True) if e > s else i
        if i == j:
            texts[i] = texts[i][: s - offs[i]] + new + texts[i][e - offs[i]:]
        else:
            texts[i] = texts[i][: s - offs[i]] + new
            for k in range(i + 1, j):
                texts[k] = ""
            texts[j] = texts[j][e - offs[j]:]
    for r, t, ot in zip(refs, texts, orig):
        if t != ot:
            r.set(t)


@dataclass
class Result:
    data: bytes
    warnings: list[str] = field(default_factory=list)


class Handler:
    exts: tuple[str, ...] = ()
    label = ""

    def process(self, data: bytes, tr, settings) -> Result:  # pragma: no cover - interface
        raise NotImplementedError

    def extract_text(self, data: bytes) -> str:  # pragma: no cover - interface
        raise NotImplementedError
