"""Pattern recognisers (language independent) with checksum validation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

# ---------------------------------------------------------------- validators
_VD = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VP = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_ok(num: str) -> bool:
    c = 0
    for i, d in enumerate(reversed(num)):
        c = _VD[c][_VP[i % 8][int(d)]]
    return c == 0


def luhn_ok(num: str) -> bool:
    total, alt = 0, False
    for d in reversed(num):
        n = int(d)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


_GST_CH = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_ok(g: str) -> bool:
    g = g.upper()
    total = 0
    for i, ch in enumerate(g[:14]):
        p = _GST_CH.index(ch) * (1 if i % 2 == 0 else 2)
        total += p // 36 + p % 36
    return _GST_CH[(36 - total % 36) % 36] == g[14]


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


# ---------------------------------------------------------------- recognisers
@dataclass
class Recognizer:
    name: str
    etype: str
    regex: re.Pattern
    validate: Callable[[str], bool] | None = None
    context: tuple[str, ...] = ()
    context_required: bool = False
    group: int = 0
    score: float = 0.95


def _r(p: str, flags=0) -> re.Pattern:
    return re.compile(p, flags)


ND = r"(?<![0-9A-Za-z])"  # no alnum before
NA = r"(?![0-9A-Za-z])"  # no alnum after

RECOGNIZERS: list[Recognizer] = [
    Recognizer("email", "EML", _r(r"(?<![\w.+-])[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}(?![\w-])")),
    Recognizer("upi", "UPI", _r(r"(?<![\w.+-])[A-Za-z0-9._-]{2,64}@(?:ok)?[A-Za-z]{2,20}(?![\w@-])(?!\.[A-Za-z0-9])"),
               validate=lambda s: "." not in s.split("@")[1]),
    Recognizer("pan", "IDN", _r(ND + r"[A-Z]{3}[PCHFATBLJG][A-Z][0-9]{4}[A-Z]" + NA)),
    # GSTIN format is distinctive enough to mask even when the check digit is wrong (typos must not leak)
    Recognizer("gstin", "IDN", _r(ND + r"[0-3][0-9][A-Z]{5}[0-9]{4}[A-Z][1-9A-Z][Zz][0-9A-Z]" + NA)),
    Recognizer("aadhaar", "IDN", _r(ND + r"[2-9][0-9]{3}[ \-]?[0-9]{4}[ \-]?[0-9]{4}" + NA),
               validate=lambda s: verhoeff_ok(_digits(s))),
    Recognizer("aadhaar_ctx", "IDN", _r(ND + r"[0-9]{4}[ \-]?[0-9]{4}[ \-]?[0-9]{4}" + NA),
               context=("aadhaar", "aadhar", "uid", "uidai"), context_required=True),
    Recognizer("aadhaar_masked", "IDN", _r(ND + r"(?:[Xx*]{4}[ \-]?){2}[0-9]{4}" + NA),
               context=("aadhaar", "aadhar", "uid"), context_required=True),
    Recognizer("card", "CRD", _r(ND + r"[0-9]{4}(?:[ \-]?[0-9]{4}){2}[ \-]?[0-9]{1,7}" + NA),
               validate=lambda s: 13 <= len(_digits(s)) <= 19 and luhn_ok(_digits(s))),
    Recognizer("phone_in", "PHN", _r(r"(?<![0-9A-Za-z+])(?:(?:\+|00)?91[ \-]?|0)?[6-9][0-9]{4}[ \-]?[0-9]{5}" + NA)),
    Recognizer("phone_in_fmt", "PHN", _r(r"(?<![0-9A-Za-z+])(?:\+?91[ \-]?)?[6-9][0-9]{2}[ \-][0-9]{3}[ \-][0-9]{4}" + NA)),
    Recognizer("landline_in", "PHN", _r(ND + r"0[1-9][0-9]{1,3}[ \-](?:[0-9]{6,8}|[0-9]{3,4}[ \-][0-9]{4})" + NA),
               context=("ph", "phone", "tel", "landline", "contact", "fax", "off", "res", "call", "dial", "reach"), context_required=True),
    Recognizer("phone_intl", "PHN", _r(r"(?<![0-9A-Za-z])\+(?!91)[1-9][0-9]{0,2}[ \-.]?\(?[0-9]{1,4}\)?(?:[ \-.]?[0-9]{2,5}){2,4}" + NA),
               validate=lambda s: 8 <= len(_digits(s)) <= 15),
    Recognizer("phone_ctx", "PHN", _r(ND + r"\(?[0-9]{2,5}\)?[ \-.]?[0-9]{3,4}[ \-.]?[0-9]{3,5}" + NA),
               validate=lambda s: 8 <= len(_digits(s)) <= 13,
               context=("phone", "mobile", "mob", "tel", "cell", "contact no", "contact number", "whatsapp", "ph:", "ph."),
               context_required=True, score=0.85),
    # Company / LLP identification numbers (MCA)
    Recognizer("cin", "IDN", _r(ND + r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}(?:PLC|PTC|OPC|NPL|GOI|SGC|FLC|FTC|GAP|ULL|ULT)[0-9]{6}" + NA)),
    Recognizer("llpin", "IDN", _r(ND + r"[A-Z]{3}-[0-9]{4}" + NA), context=("llpin", "llp identification"), context_required=True),
    Recognizer("din", "IDN", _r(ND + r"[0-9]{8}" + NA), context=("din", "director identification"), context_required=True),
    Recognizer("ifsc", "ACC", _r(ND + r"[A-Z]{4}0[A-Z0-9]{6}" + NA), context=("ifsc",), context_required=True, score=0.7),
    Recognizer("bank_account", "ACC", _r(ND + r"[0-9]{9,18}" + NA),
               context=("a/c", "acc no", "account no", "account number", "acct", "bank account", "a/c no", "account:", "ac no", "savings", "current account"),
               context_required=True),
    Recognizer("iban", "ACC", _r(ND + r"[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,4})?" + NA),
               validate=lambda s: 15 <= len(s.replace(" ", "")) <= 34 and any(c.isdigit() for c in s[4:]), context=("iban",),
               context_required=True),
    Recognizer("passport_in", "IDN", _r(ND + r"[A-PR-WYa-pr-wy][1-9][0-9]{6}" + NA), context=("passport",), context_required=True),
    Recognizer("voter_id", "IDN", _r(ND + r"[A-Z]{3}[0-9]{7}" + NA), context=("voter", "epic", "election"), context_required=True),
    Recognizer("driving_licence", "IDN", _r(ND + r"[A-Z]{2}[ \-]?[0-9]{2}[ \-]?(?:19|20)[0-9]{2}[0-9]{7}" + NA)),
    Recognizer("uan", "IDN", _r(ND + r"[0-9]{12}" + NA), context=("uan", "pf no", "epf", "esic", "esi no"), context_required=True),
    Recognizer("ssn", "IDN", _r(ND + r"[0-9]{3}-[0-9]{2}-[0-9]{4}" + NA)),
    Recognizer("generic_id", "IDN", _r(ND + r"[A-Z0-9][A-Z0-9\-/]{4,20}[0-9]" + NA),
               validate=lambda s: any(c.isdigit() for c in s),
               context=("customer id", "cust id", "client id", "employee id", "emp id", "emp no", "member id", "policy no",
                        "policy number", "license no", "licence no", "dl no", "roll no", "registration no", "reg no", "patient id",
                        "mrn", "pan:", "pan no", "aadhaar", "aadhar", "passport", "national id", "tin", "ssn", "nin"),
               context_required=True, score=0.8),
    Recognizer("social_url", "URL", _r(r"(?:https?://)?(?:www\.)?(?:linkedin\.com/(?:in|pub)/|github\.com/|facebook\.com/|fb\.com/|"
                                       r"instagram\.com/|twitter\.com/|x\.com/|t\.me/|wa\.me/)[A-Za-z0-9_.\-/%]+", re.I)),
    Recognizer("ipv4", "IPA", _r(ND + r"(?:(?:25[0-5]|2[0-4][0-9]|1?[0-9]?[0-9])\.){3}(?:25[0-5]|2[0-4][0-9]|1?[0-9]?[0-9])" + NA)),
    Recognizer("dob", "DOB", _r(ND + r"(?:[0-3]?[0-9][/\-. ](?:[01]?[0-9]|[A-Za-z]{3,9})[/\-. ](?:19|20)?[0-9]{2}|"
                                r"(?:19|20)[0-9]{2}[/\-.][01]?[0-9][/\-.][0-3]?[0-9]|"
                                r"[A-Za-z]{3,9} [0-3]?[0-9],? (?:19|20)[0-9]{2})" + NA),
               context=("dob", "d.o.b", "date of birth", "birth", "born"), context_required=True),
    Recognizer("pincode", "ADR", _r(ND + r"[1-9][0-9]{2} ?[0-9]{3}" + NA),
               context=("pin", "pincode", "pin code", "postal", "zip", "address", "nagar", "road", "street", "district", "dist", "taluk"),
               context_required=True, score=0.75),
]


_CTX_CACHE: dict[tuple[str, ...], re.Pattern] = {}


def _ctx_re(words: tuple[str, ...]) -> re.Pattern:
    p = _CTX_CACHE.get(words)
    if p is None:
        alts = []
        for w in words:
            tail = r"(?![a-z])" if w[-1].isalpha() else ""
            alts.append(r"(?<![a-z0-9])" + re.escape(w) + tail)
        p = _CTX_CACHE[words] = re.compile("|".join(alts))
    return p


def context_hit(text: str, start: int, words: tuple[str, ...], window: int = 40) -> bool:
    before = text[max(0, start - window): start].casefold()
    return bool(_ctx_re(words).search(before))


def find_patterns(text: str) -> list[tuple[int, int, str, float, str]]:
    out = []
    for r in RECOGNIZERS:
        for m in r.regex.finditer(text):
            s, e = m.span(r.group)
            val = text[s:e]
            if r.validate and not r.validate(val):
                continue
            if r.context_required and not context_hit(text, s, r.context):
                continue
            out.append((s, e, r.etype, r.score, r.name))
    return out
