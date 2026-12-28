"""Placeholders (tokens).

Current format: <TYPE>_<random part>, e.g. PER_kv7dmwRpqfnaz for "Kavya Raghunathan". The type prefix tells the AI
it is masked data and what kind (person, email, ...). The whole placeholder is exactly as long as the value it
replaces (values shorter than MIN_LEN get MIN_LEN), and the random part follows the shape of the rest of the value
(capitals where it has capitals, small letters elsewhere), so it takes about the same space and documents keep their
layout when masked and unmasked. The random part always has a small letter and a digit and starts with a letter, so
a placeholder can never be a real name, phone number or ID; it is never derived from the value. Placeholders are
found again by looking them up in the vault (find_new).

Legacy format, still unmasked: <TYPE>_<8 random Crockford base32 capitals/digits><1 check char>, e.g. PER_7K3QX9MZ4.
"""

from __future__ import annotations

import re
import secrets
import unicodedata

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U
_VAL = {c: i for i, c in enumerate(ALPHABET)}
_ALIASES = {"I": "1", "L": "1", "O": "0", "U": "V"}
BODY_LEN = 8
_MOD = 31

TYPES: dict[str, str] = {
    "PER": "Person name",
    "ORG": "Organisation / customer",
    "EML": "Email",
    "PHN": "Phone",
    "ADR": "Address",
    "IDN": "Government / customer ID",
    "ACC": "Bank account",
    "CRD": "Card number",
    "UPI": "UPI ID",
    "URL": "Personal URL",
    "IPA": "IP address",
    "DOB": "Date of birth",
    "LOC": "Location",
    "CUS": "Custom term",
    "DOC": "Document",
}

_TYPE_ALT = "|".join(TYPES)
# Strict form, as we write it.
TOKEN_RE = re.compile(rf"(?<![A-Za-z0-9])({_TYPE_ALT})_([0-9A-Za-z]{{9}})(?![A-Za-z0-9])", re.IGNORECASE)
# Loose form: the AI may insert a space / hyphen / line break inside a token.
LOOSE_TOKEN_RE = re.compile(
    rf"(?<![A-Za-z0-9])({_TYPE_ALT})[ \t]?[_\-][ \t]?((?:[0-9A-Za-z][ \t \-\n]?){{8}}[0-9A-Za-z])(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def _checksum(prefix: str, body: str) -> str:
    s = sum((i + 1) * ord(c) for i, c in enumerate(prefix))
    s += sum((i + 7) * _VAL[c] for i, c in enumerate(body))  # weights 7..14, all non-zero mod 31
    return ALPHABET[s % _MOD]


PREFIX_LEN = 4  # "PER_"
MIN_BODY = 3
MIN_LEN = PREFIX_LEN + MIN_BODY
# No look-alikes (I/l/1, O/0) so a placeholder survives being read or retyped.
NEW_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER = "abcdefghijkmnpqrstuvwxyz"
_DIGIT = "23456789"
# Where a current placeholder can be: TYPE_ and letters/digits (it may sit next to an underscore, e.g. in a file name).
WORD_RE = re.compile(rf"(?<![A-Za-z0-9])(?:{_TYPE_ALT})_[A-Za-z0-9]{{{MIN_BODY},}}(?![A-Za-z0-9])", re.IGNORECASE)
_CURRENT_RE = re.compile(rf"({_TYPE_ALT})_([A-Za-z0-9]{{{MIN_BODY},}})", re.IGNORECASE)


def _char_width(c: str) -> float:
    """Width of one character in Latin small letters (measured with Tamil Sangam MN, Kohinoor, Arial Unicode)."""
    cat = unicodedata.category(c)
    if cat in ("Mn", "Me", "Cf"):
        return 0.0  # vowel signs / marks drawn on another letter, joiners
    o = ord(c)
    if 0x0B80 <= o <= 0x0BFF:
        return 1.3  # Tamil
    if 0x0900 <= o <= 0x097F:
        return 1.05  # Devanagari (Hindi, Marathi, ...)
    if 0x0980 <= o <= 0x0DFF:
        return 1.2  # Bengali, Gurmukhi, Gujarati, Odia, Telugu, Kannada, Malayalam, Sinhala
    if unicodedata.east_asian_width(c) in ("W", "F"):
        return 1.8
    return 1.0


_W: dict[str, float] = {}


def _w(c: str) -> float:
    """Width of a character in em, Helvetica metrics (a typical sans-serif); other scripts by measured ratios."""
    if c not in _W:
        if ord(c) <= 0xFF and unicodedata.category(c) not in ("Mn", "Me", "Cf"):
            try:
                import fitz

                _W[c] = fitz.get_text_length(c, fontname="helv", fontsize=1)
            except Exception:  # noqa: BLE001
                _W[c] = 0.67 if c.isupper() else 0.5
        else:
            _W[c] = _char_width(c) * 0.5
    return _W[c]


def width(text: str) -> float:
    """Printed width of text in em (Helvetica-like proportions)."""
    return sum(_w(c) for c in text)


def display_len(value: str) -> int:
    """How many Latin characters a value is as wide as. For Latin text this is simply its length."""
    v = value.strip()
    return round(sum(_char_width(c) for c in v)) if any(ord(c) > 0x24F for c in v) else len(v)


def token_length(value: str) -> int:
    return max(MIN_LEN, display_len(value))


def _pick(c: str) -> str:
    """A random character of roughly the same width as c: capital for capital, small letter for small letter,
    digit or small letter for a digit (so digit values never turn into other digit values), small letter otherwise."""
    if c.isupper():
        return secrets.choice(_UPPER)
    if c.isdigit():
        return secrets.choice(_DIGIT + _LOWER)
    return secrets.choice(_LOWER)


def new_token(prefix: str, exists=lambda t: False, length: int | None = None, like: str | None = None) -> str:
    """A new placeholder <prefix>_<random> for a value of type `prefix` (PER, EML, ...).

    With `like` (the value), the whole placeholder has the value's length and its random part follows the shape of
    the value after the first PREFIX_LEN characters, so it takes about the same width on the page."""
    prefix = prefix.upper()
    if prefix not in TYPES:
        raise ValueError(f"unknown token type {prefix}")
    value = (like or "").strip()
    if "\n" in value:  # a value over several lines is written on one: as wide as its longest line
        value = max((ln.strip() for ln in value.splitlines()), key=width)
    tries = 0
    while True:
        tries += 1
        if value:
            body = _fit_body(prefix, value)
            # short values have few placeholders of their width: if they are taken, allow extra characters
            body += [secrets.choice(_LOWER) for _ in range(tries // 40)]
        else:
            n = max(MIN_LEN, length or 13) - PREFIX_LEN
            body = [secrets.choice(_LOWER)] + [secrets.choice(NEW_ALPHABET) for _ in range(n - 1)]
            if not any(c.isdigit() for c in body):
                body[secrets.randbelow(n - 1) + 1] = secrets.choice(_DIGIT)
        token = f"{prefix}_{''.join(body)}"
        if any(c.islower() for c in body) and any(c.isdigit() for c in body) and not exists(token) and not is_legacy(token):
            return token


def _fit_body(prefix: str, value: str) -> list[str]:
    """Random part for `value`: PREFIX_ + it is never wider than the value (unless the value is narrower than the
    shortest placeholder), and at most about one small letter narrower. For Latin values it follows the shape of the
    value after the prefix (capitals where it has capitals), so it looks like the value's length too."""
    target = width(value)
    head = width(prefix + "_")
    latin = not any(ord(c) > 0x24F for c in value)
    body = [_pick(c) for c in value[PREFIX_LEN:]] if latin else []
    # first a small letter (never a legacy all-capital placeholder), then a digit; neither is trimmed away
    body = ([secrets.choice(_LOWER), secrets.choice(_DIGIT)] + body[2:]) if len(body) >= 2 else \
           [secrets.choice(_LOWER), secrets.choice(_DIGIT)]
    while len(body) > MIN_BODY and head + width("".join(body)) > target:
        body.pop(max(range(2, len(body)), key=lambda k: (_w(body[k]), k)))  # drop the widest character first
    while len(body) < MIN_BODY:
        body.append(secrets.choice(_LOWER))
    while True:  # fill the remaining room with small letters that still fit
        fits = [c for c in _LOWER if head + width("".join(body)) + _w(c) <= target]
        if not fits:
            return body
        body.append(secrets.choice(fits))


def is_legacy(token: str) -> bool:
    """The old fixed format: all capitals, 9 characters after the type, valid checksum."""
    m = TOKEN_RE.fullmatch(token)
    return bool(m) and canonical(m.group(1), m.group(2)) == token


def looks_like_token(w: str) -> bool:
    """Shape of a current placeholder: TYPE_ and a random part with a small letter and a digit."""
    m = _CURRENT_RE.fullmatch(w)
    return bool(m) and any(c.islower() for c in m.group(2)) and any(c.isdigit() for c in m.group(2))


def find_new(text: str, known, lower: dict | None = None):
    """Yield (start, end, raw, token, how) for current-format placeholders of `known` (a set) in text.
    how = "exact", or "repaired" when only the letter case differs (e.g. an AI wrote a heading in capitals)."""
    for m in WORD_RE.finditer(text):
        w = m.group(0)
        if w in known:
            yield m.start(), m.end(), w, w, "exact"
        elif lower is not None and (t := lower.get(w.lower())):
            yield m.start(), m.end(), w, t, "repaired"


def lower_map(tokens) -> dict:
    """lower-case -> placeholder, for current-format placeholders that stay unique without case."""
    out: dict = {}
    for t in tokens:
        if not is_legacy(t):
            k = t.lower()
            out[k] = None if k in out else t
    return {k: v for k, v in out.items() if v}


def find_all(text: str, known) -> list[str]:
    """Every placeholder in text: current ones that are in `known`, and legacy ones by their shape."""
    found = [t for _, _, _, t, _ in find_new(text, known)]
    found += [m.group(0) for m in TOKEN_RE.finditer(text) if m.group(0) not in known]
    return list(dict.fromkeys(found))


def legacy_new_token(prefix: str, exists=lambda t: False) -> str:
    """The old PER_XXXXXXXXX format (kept for tests and old vaults)."""
    prefix = prefix.upper()
    if prefix not in TYPES:
        raise ValueError(f"unknown token type {prefix}")
    while True:
        body = "".join(secrets.choice(ALPHABET) for _ in range(BODY_LEN))
        if not (any(c.isdigit() for c in body) and any(c.isalpha() for c in body)):
            continue
        token = f"{prefix}_{body}{_checksum(prefix, body)}"
        if not exists(token):
            return token


def normalize_body(raw: str) -> str:
    out = []
    for ch in raw.upper():
        if ch in " \t -\n":
            continue
        out.append(_ALIASES.get(ch, ch))
    return "".join(out)


def canonical(prefix: str, raw_body: str) -> str | None:
    """Return the canonical token if the checksum is valid, else None."""
    prefix = prefix.upper()
    body = normalize_body(raw_body)
    if len(body) != BODY_LEN + 1 or any(c not in _VAL for c in body):
        return None
    if _checksum(prefix, body[:BODY_LEN]) != body[BODY_LEN]:
        return None
    return f"{prefix}_{body}"


def is_valid(token: str) -> bool:
    """Legacy placeholders only: format and checksum."""
    m = TOKEN_RE.fullmatch(token)
    return bool(m) and canonical(m.group(1), m.group(2)) == token
