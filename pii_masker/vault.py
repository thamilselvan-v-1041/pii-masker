"""Encrypted, project-wide token <-> value map.

The same real value always maps to the same token inside a project, so the AI
can still group / count / join, and follow-up files reuse the same tokens.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from cryptography.fernet import Fernet

from . import tokens as tk

_WS = re.compile(r"\s+")


def value_key(value: str) -> str:
    v = _WS.sub(" ", value.strip()).casefold()
    digits = re.sub(r"\D", "", v)
    # Digit-dominant values (phones, accounts, IDs): compare by digits only.
    if len(digits) >= 6 and len(digits) >= 0.7 * len(re.sub(r"[\s\-+().]", "", v)):
        if len(digits) > 10 and digits.startswith("91") and len(digits) == 12 and not re.search(r"[a-z]", v):
            # +91 98765 43210 and 9876543210 are the same phone; Aadhaar has no +91 prefix form
            if v.lstrip().startswith("+") or v.startswith("91 ") or v.startswith("91-"):
                digits = digits[2:]
        return "#" + digits
    return v.strip(" .,;:'\"()[]{}")


class Vault:
    def __init__(self, path: Path, key: bytes):
        self.path = Path(path)
        self._f = Fernet(key)
        self._lock = threading.RLock()
        self.tokens: dict[str, dict] = {}
        self.index: dict[str, str] = {}
        self.parts: set[str] = set()  # tokens that are name parts (matched case-sensitively)
        self._load()

    # ---------- persistence ----------
    def _load(self) -> None:
        if self.path.exists():
            data = json.loads(self._f.decrypt(self.path.read_bytes()))
            self.tokens = data.get("tokens", {})
            self.index = data.get("index", {})
            self.parts = set(data.get("parts", []))

    def save(self) -> None:
        with self._lock:
            blob = self._f.encrypt(
                json.dumps({"tokens": self.tokens, "index": self.index, "parts": sorted(self.parts)}).encode()
            )
            tmp = self.path.with_suffix(".tmp")
            tmp.write_bytes(blob)
            os.replace(tmp, self.path)

    # ---------- api ----------
    def token_for(self, etype: str, value: str, numeric: bool = False, part: bool = False) -> str:
        key = value_key(value)
        with self._lock:
            t = self.index.get(key)
            if t and not tk.looks_like_token(t):  # older format (PER_7K3QX9MZ4)
                # Move this value to a current-format placeholder; the old one stays, so results that
                # already contain it can still be unmasked.
                old = t
                t = tk.new_token(etype, exists=lambda x: x in self.tokens, like=value)
                self.tokens[t] = {**self.tokens[old], "c": int(time.time())}
                self.tokens[old]["m"] = t  # moved: unmasks still, no longer listed or matched
                self.index[key] = t
                if old in self.parts:
                    self.parts.add(t)
            if t:
                if numeric and not self.tokens[t].get("n"):
                    self.tokens[t]["n"] = True
                if not part and t in self.parts:
                    self.parts.discard(t)  # seen as a full value too
                return t
            t = tk.new_token(etype, exists=lambda x: x in self.tokens, like=value)
            self.tokens[t] = {"v": value.strip(), "t": etype, "n": numeric, "c": int(time.time())}
            self.index[key] = t
            if part:
                self.parts.add(t)
            return t

    def lookup(self, token: str) -> dict | None:
        return self.tokens.get(token)

    def has_value(self, value: str) -> bool:
        return value_key(value) in self.index

    def entries(self):
        return self.tokens.items()

    def retire(self, token: str) -> None:
        """Stop masking a value (e.g. a product name that was taken for a person) but keep its token,
        so AI results that already contain the placeholder can still be unmasked."""
        with self._lock:
            e = self.tokens.get(token)
            if not e or e.get("x"):
                return
            e["x"] = True
            key = value_key(e["v"])
            if self.index.get(key) == token:
                self.index.pop(key)
            self.parts.discard(token)

    def unretire(self, value: str, part: bool = False) -> str | None:
        """Mask a value again with the placeholder it had before it was retired (AI results that contain it,
        and those made later, unmask the same). The newest retired placeholder of the value wins."""
        key = value_key(value)
        with self._lock:
            if key in self.index:
                return self.index[key]
            cands = [(e.get("c", 0), t) for t, e in self.tokens.items()
                     if e.get("x") and not e.get("m") and value_key(e["v"]) == key]
            if not cands:
                return None
            t = max(cands)[1]
            self.tokens[t].pop("x", None)
            self.index[key] = t
            if part:
                self.parts.add(t)
            return t

    def active(self):
        """Entries that are still masked (not retired)."""
        return ((t, e) for t, e in self.tokens.items() if not e.get("x") and not e.get("m"))

    def remove_value(self, value: str) -> None:
        with self._lock:
            t = self.index.pop(value_key(value), None)
            if t:
                self.tokens.pop(t, None)
                self.parts.discard(t)
