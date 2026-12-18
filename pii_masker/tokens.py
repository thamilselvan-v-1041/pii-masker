"""Placeholders (tokens).

Current format: random letters and digits, upper and lower case mixed, as long as the value they replace
(at least MIN_LEN), e.g. "Pxdtk7Wmzfrnbqahc" for a 17-character name. A placeholder fills about the same space
as its value, so documents keep their layout when masked and unmasked. Every placeholder has a capital, a small
letter and a digit, so it can never be a real name, phone number or ID, and is never derived from the value.
Placeholders are found again by looking words up in the vault (find_new), not by their shape.

Legacy format, still unmasked: <TYPE>_<8 random Crockford base32 chars><1 check char>, e.g. PER_7K3QX9MZ4.
"""

from __future__ import annotations

import re
import secrets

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


MIN_LEN = 4
# No look-alikes (I/l/1, O/0) so a placeholder survives being read or retyped.
NEW_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER = "abcdefghijkmnpqrstuvwxyz"
_DIGIT = "23456789"
# A placeholder is one run of letters/digits; only runs with a digit can be one.
WORD_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{%d,}(?![A-Za-z0-9])" % MIN_LEN)


def token_length(value: str) -> int:
    return max(MIN_LEN, len(value.strip()))


def _pick(c: str) -> str:
    """A random character of roughly the same width as c: capital for capital, small letter for small letter,
    digit or small letter for a digit (so digit values never turn into other digit values), small letter otherwise."""
    if c.isupper():
        return secrets.choice(_UPPER)
    if c.isdigit():
        return secrets.choice(_DIGIT + _LOWER)
    return secrets.choice(_LOWER)


def new_token(prefix: str, exists=lambda t: False, length: int | None = None, like: str | None = None) -> str:
    """A new placeholder for a value of type `prefix` (PER, EML, ...).

    With `like` (the value), it has the value's length and follows its shape (capitals where the value has capitals,
    small letters elsewhere), so it takes about the same width on the page. Otherwise `length` random characters."""
    prefix = prefix.upper()
    if prefix not in TYPES:
        raise ValueError(f"unknown token type {prefix}")
    shape = (like or "").strip()
    n = max(MIN_LEN, len(shape) if shape else (length or 9))
    shape = shape + "a" * (n - len(shape)) if shape else ""
    while True:
        chars = [_pick(c) for c in shape] if shape else [secrets.choice(NEW_ALPHABET) for _ in range(n)]
        if not chars[0].isalpha():
            chars[0] = secrets.choice(_LOWER)  # starts with a letter: never read as a number or date by Excel
        # at least one capital, one small letter and one digit, each put where it changes the width least
        for group, has, take_from in ((_DIGIT, str.isdigit, (str.islower, str.isupper)),
                                      (_UPPER, str.isupper, (str.islower, str.isdigit)),
                                      (_LOWER, str.islower, (str.isdigit, str.isupper))):
            if any(has(c) for c in chars):
                continue
            for kind in take_from:
                spots = [k for k in range(1, n) if kind(chars[k])] if sum(kind(c) for c in chars) > 1 else []
                if spots:
                    chars[secrets.choice(spots)] = secrets.choice(group)
                    break
        if not (any(c in _UPPER for c in chars) and any(c in _LOWER for c in chars) and any(c in _DIGIT for c in chars)):
            continue
        token = "".join(chars)
        if not exists(token) and not TOKEN_RE.fullmatch(token):
            return token


def is_legacy(token: str) -> bool:
    return bool(TOKEN_RE.fullmatch(token))


def find_new(text: str, known, lower: dict | None = None):
    """Yield (start, end, raw, token, how) for current-format placeholders of `known` (a set) in text.
    how = "exact", or "repaired" when only the letter case differs (e.g. an AI wrote a heading in capitals)."""
    for m in WORD_RE.finditer(text):
        w = m.group(0)
        if not any(c.isdigit() for c in w):
            continue
        if w in known:
            yield m.start(), m.end(), w, w, "exact"
        elif lower is not None and (t := lower.get(w.lower())):
            yield m.start(), m.end(), w, t, "repaired"


def looks_like_token(w: str) -> bool:
    """Shape of a current placeholder: starts with a letter, has a capital, a small letter and a digit."""
    return w[:1].isalpha() and any(c.isupper() for c in w) and any(c.islower() for c in w) and any(c.isdigit() for c in w)


def lower_map(tokens) -> dict:
    """lower-case -> placeholder, for current-format placeholders that stay unique without case."""
    out: dict = {}
    for t in tokens:
        if not is_legacy(t):
            k = t.lower()
            out[k] = None if k in out else t
    return {k: v for k, v in out.items() if v}


def find_all(text: str, known) -> list[str]:
    """Every placeholder in text: legacy ones by shape, current ones that are in `known`."""
    found = [m.group(0) for m in TOKEN_RE.finditer(text)]
    found += [t for _, _, _, t, _ in find_new(text, known)]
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
