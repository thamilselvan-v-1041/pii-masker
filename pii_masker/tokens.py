"""Token format: <TYPE>_<8 random Crockford base32 chars><1 check char>.

Tokens are random (never derived from the PII value), always contain both
letters and digits (so they can never look like a real phone number, ID or
name), and carry a checksum so a token the AI altered is detected instead of
being unmasked to the wrong value.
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


def new_token(prefix: str, exists=lambda t: False) -> str:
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
    m = TOKEN_RE.fullmatch(token)
    return bool(m) and canonical(m.group(1), m.group(2)) == token
