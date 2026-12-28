"""Layered PII detection: patterns -> dictionary -> label/title/company rules -> NER.

Everything runs locally. When unsure, mask (recall over precision).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field

from .indic import INDIC_RE, header_type, indic_spans
from .patterns import find_patterns
from .places import KNOWN_PLACES
from .public import is_money, is_public, is_role_or_skill
from .medical import is_lab_term

log = logging.getLogger(__name__)

# Indic / Arabic-Indic digits -> ASCII (one char to one char, so offsets stay valid).
_INDIC_ZERO = [0x0966, 0x09E6, 0x0A66, 0x0AE6, 0x0B66, 0x0BE6, 0x0C66, 0x0CE6, 0x0D66, 0x0660, 0x06F0]
DIGITS = {z + i: str(i) for z in _INDIC_ZERO for i in range(10)}


@dataclass
class Span:
    start: int
    end: int
    etype: str
    score: float
    source: str
    text: str = ""


@dataclass
class Settings:
    mask_locations: bool = False  # cities / states (LOC). Off: needed for analysis, not personal on their own.
    use_ner: bool = True
    ner_model: str = field(default_factory=lambda: os.environ.get("PII_MASKER_NER_MODEL", "en_core_web_md"))
    strip_images: bool = True


# ---------------------------------------------------------------- header / label classification
_STRONG = [
    ("EML", r"e-?mail|mail id"),
    ("PHN", r"phone|mobile|mob no|mob\.|contact no|contact number|cell no|cell|whatsapp|telephone|tel no|tel\.|landline|fax"),
    ("DOB", r"dob|d\.o\.b|date of birth|birth date|birthdate|birthday"),
    ("CRD", r"card no|card number|credit card|debit card"),
    ("ACC", r"account no|account number|a/c|acct no|acct number|bank account|bank a/c|iban|ac no"),
    ("UPI", r"upi"),
    ("URL", r"linkedin|github|profile url|profile link|portfolio|website"),
    ("IDN", r"aadhaar|aadhar|pan|pan no|gstin|gst no|gst number|gst id|passport|voter|epic|driving licen[cs]e|dl no|uan|pf no|"
            r"esic|ssn|national id|customer id|cust id|client id|vendor id|employee id|emp id|emp no|emp code|employee code|"
            r"employee no|staff id|member id|policy no|policy number|patient id|mrn|roll no|registration no|reg no|tax id|"
            r"tin no|cin|din|license no|licence no|kyc"),
    ("ADR", r"address|addr|street|house no|flat no|door no|residence|pincode|pin code|zip|zip code|postal code|locality|landmark"),
]
_EXCLUDE = (r"product|item|sku|scheme|plan|project|branch|category|department|dept|region|zone|country|state|designation|"
            r"status|type|description|particulars|ledger|model|brand|service|course|subject|file|sheet|bank name|"
            r"amount|revenue|total|value|price|cost|sales|qty|quantity|balance|salary|count|rate|percent|%|tax|"
            r"date|year|month|period|fy|quarter|currency|unit|segment|metric|kpi|score|rank|grade|channel|source|stage")
_ORG = r"customer|client|vendor|supplier|company|firm|party|account name|business name|buyer|seller|distributor|dealer|organi[sz]ation|employer|debtor|creditor|payee|payer|consignee|shipper"
_PER = (r"name|employee|candidate|applicant|contact person|contact name|father|mother|spouse|husband|wife|nominee|guardian|owner|"
        r"proprietor|signatory|beneficiary|patient|student|member|holder|person|salesperson|sales rep|agent|manager name|referee|reference|attendee|guest|tenant|landlord|borrower|insured|director")


def _wre(alts: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z0-9])(?:{alts})(?![a-z])")


_STRONG_RE = [(t, _wre(a)) for t, a in _STRONG]
_EXCLUDE_RE = _wre(_EXCLUDE)
_ORG_RE = _wre(_ORG)
_PER_RE = _wre(_PER)
# Values in these column types are numbers that are themselves PII (phone / account / ID numbers).
NUMERIC_PII_TYPES = {"PHN", "ACC", "CRD", "IDN", "DOB", "UPI"}


def classify_header(h: str) -> str | None:
    s = re.sub(r"[_\s]+", " ", str(h)).strip().casefold()
    if not s or len(s) > 60:
        return None
    if INDIC_RE.search(s):
        return header_type(s)  # Tamil / Hindi column header
    for t, r in _STRONG_RE:
        if r.search(s):
            return t
    if _EXCLUDE_RE.search(s):
        return None
    if _ORG_RE.search(s):
        return "ORG"
    if _PER_RE.search(s):
        return "PER"
    return None


PLACEHOLDER_VALUES = {"", "-", "--", "na", "n/a", "nil", "none", "null", "tbd", "total", "grand total", "sub total", "subtotal",
                      "unknown", "not available", "self", "same", "yes", "no", "true", "false", "0"}

# ---------------------------------------------------------------- rules
_LABEL_WORDS = (r"name|full name|customer name|customer|client name|client|vendor|supplier|company|contact person|contact name|"
                r"father'?s name|mother'?s name|spouse name|husband'?s name|nominee|guardian|employee name|candidate name|"
                r"applicant|beneficiary|account holder|holder name|proprietor|owner|patient name|address|residential address|"
                r"permanent address|present address|communication address|office address|billing address|shipping address|"
                r"dob|d\.o\.b|date of birth|aadhaar(?: no| number)?|aadhar(?: no| number)?|pan(?: no| number)?|"
                r"passport(?: no| number)?|account holder name|bank account(?: no| number)?|a/c no|account no|account number|"
                r"employee id|emp id|customer id|client id|signature|signed by|prepared by|attention|attn|to|from|contact|"
                r"ship to|bill to|deliver to|delivery address|shipping to|sold to|consignee|buyer|seller|party name|party")
_LABEL_TYPES = {"ship to": "ADR", "bill to": "ADR", "deliver to": "ADR", "delivery address": "ADR", "shipping to": "ADR",
                "sold to": "ADR", "consignee": "ADR", "contact": "PER", "party": "ORG", "party name": "ORG"}
_LABEL_RE = re.compile(rf"(?im)(?<![A-Za-z])({_LABEL_WORDS})\s*[:=]\s*")
_PIN_END_RE = re.compile(r"(?:^|[-,\s])[1-9][0-9]{2}\s?[0-9]{3}\s*\.?\s*$")
def _address_next_line(text: str, s: int, e: int) -> tuple[int, int]:
    """An address goes on to the next line when that line ends with a PIN code ("CONTACT ... - 600042")."""
    rest = text[e:]
    m = re.match(r"[ \t,]*\n", rest)
    if not m:
        return s, e
    start = e + m.end()
    end = text.find("\n", start)
    end = len(text) if end < 0 else end
    nxt = text[start:end]
    if 0 < len(nxt.strip()) <= 100 and ":" not in nxt and _PIN_END_RE.search(nxt):
        return s, start + len(nxt.rstrip())
    return s, e


# A line with a street word that ends, on that line or the next, with a PIN code ("12 LAKE VIEW ROAD, VELACHERY,
# CONTACT ... -" then "600042"). Address labels are not always next to it when PDF columns are read out of order.
_STREET_PIN_RE = re.compile(
    r"(?im)^[ \t]*((?=[^\n:]*(?<![A-Za-z])(?:road|rd|street|st|salai|nagar|colony|layout|avenue|lane|marg|main road|cross|"
    r"sector|block|apartments?|apts|towers?|residency|enclave|extension|puram|pettai|palayam|halli|gardens?|vihar|"
    r"village|taluk|post|highway|bypass)\.?(?![A-Za-z]))[^\n:]{3,120}?(?:[-,\s]|\n[ \t]*)[1-9][0-9]{2}\s?[0-9]{3})[ \t.]*$")


_LABEL_ALONE_RE = re.compile(rf"(?i)\s*({_LABEL_WORDS})\s*[:=]?\s*")


def standalone_label(text: str) -> str | None:
    """The entity type a label stands for when the label is a piece of text on its own ("Address", "Patient Name :"),
    as in PDFs and tables where the value sits in the next column. None for anything else."""
    m = _LABEL_ALONE_RE.fullmatch(text or "")
    if not m:
        return None
    label = re.sub(r"\s+", " ", m.group(1).casefold())
    et = _LABEL_TYPES.get(label) or classify_header(label)
    return et if et in ("PER", "ORG", "ADR", "IDN", "DOB", "ACC") else None


_LABEL_STOP = re.compile(r"\n|\s\|\s|;|\t|(?:,\s*|\s{2,})(?=[A-Z][A-Za-z .'/]{1,30}\s*[:=])")

_NAME_RUN = re.compile(
    r"[ \t]*(?:(?:Mr|Mrs|Ms|Miss|Dr|Prof|Shri|Smt|Sri|Thiru|Tmt|M/s|M/S)\.?[ \t]+)?"
    r"((?:[A-Z][A-Za-z0-9.'&\-]*|[A-Z]\.)(?:[ \t]+(?:[A-Z][A-Za-z0-9.'&\-]*|[A-Z]\.|&|and|of|de|bin|binti|van|von|da))*)"
)
_TITLE_RE = re.compile(
    r"(?<![A-Za-z])(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Shri|Smt|Sri|Thiru|Tmt|Selvi|Kumari|Kum|Adv|Er)\.?[ \t]+"
    r"((?:[A-Z]\.[ \t]?){0,3}[A-Z][a-zA-Z'\-]+(?:[ \t]+(?:[A-Z]\.[ \t]?)?[A-Z][a-zA-Z'\-]+){0,3})"
)
_INITIALS_RE = re.compile(r"(?<![A-Za-z.])((?:[A-Z]\.[ \t]?){1,3}[A-Z][a-z]{1,}(?:[ \t][A-Z][a-z]{2,})?)(?![A-Za-z])")
_NM = r"(?:[A-Z][a-z]*['’\-][A-Z][A-Za-z]+|[A-Z][a-z]+(?:['’\-][A-Za-z]+)?|[A-Z]\.)"
_CUE_BEFORE_RE = re.compile(
    r"(?:(?<![A-Za-z])(?:Hi|Dear|Hello|Hey|Attn|Attention|CC|Cc|Regards|Thanks|escalate to|reach out to|contact|call|called|"
    r"meet|met|with|by|and|candidate|manager|owner|employee|assigned to|handled by|approved by|reported by|shared by|"
    r"sent by|signed by|from)[,:]?[ \t]+)"
    rf"({_NM}(?:[ \t]+{_NM}){{0,2}})"
)
_WEAK_CUES = {"and", "with", "by", "from", "meet", "met", "call", "called", "contact"}
_CUE_AFTER_RE = re.compile(
    rf"(?<![A-Za-z])({_NM}(?:[ \t]+{_NM}){{1,2}})(?=[ \t]+(?:from|of|called|said|says|wrote|will|has|had|is|was|joined|"
    r"reported|requested|confirmed|mentioned|and|approved|signed|visited|emailed|phoned)\b|[ \t]*\()"
)
_ORG_SUFFIX = (r"Private Limited|Pvt\.?\s*Ltd\.?|Pvt\.?|Limited|Ltd\.?|LLP|LLC|Inc\.?|Corp\.?|Corporation|Company|Co\.|Traders|"
               r"Trading Co\.?|Trading|Enterprises|Industries|Agencies|Associates|Solutions|Technologies|Technology|Systems|"
               r"Exports|Imports|Textiles|Stores|Mills|Group|Holdings|Ventures|Logistics|Pharma|Pharmaceuticals|Motors|"
               r"Builders|Constructions|Foods|Hospitals?|Clinic|Infotech|Infra|Consultants|Consultancy|Bros\.?|& Co\.?|& Sons|Sons")
_ORG_WORD_RE = re.compile(rf"(?i)(?<![A-Za-z])(?:{_ORG_SUFFIX}|Bank|Labs?|Services|Consulting|Studios?|Media|Networks|"
                          r"Capital|Finance|Insurance|Partners|Institute|University|College|School|Academy|Foundation|"
                          r"Trust|Society|Council|Board|Agency|Hotels?|Resorts?|Restaurants?|Cafe|Electricals|Electronics|"
                          r"Software|Digital|Global|International|India|Indian|Chemicals|Steels?|Cements?|Plastics|Paper|"
                          r"Printers|Packaging|Automobiles|Auto|Garments|Jewellers|Silks|Sweets|Bakery|Medicals?|Labs?)(?![A-Za-z])")


def _looks_like_person(text: str) -> bool:
    words = text.split()
    return 2 <= len(words) <= 3 and all(re.fullmatch(r"[A-Z][a-z]+(?:['’\-][A-Za-z]+)?", w) for w in words) \
        and not _ORG_WORD_RE.search(text) and not any(w.casefold() in STOP_ENTITIES for w in words)


_ORG_RE_RULE = re.compile(
    rf"(?<![A-Za-z])((?:[A-Z][A-Za-z0-9&.'\-]*[ \t]+){{1,6}}(?:{_ORG_SUFFIX}))(?![A-Za-z])"
)
_LEAD_STOP = {"in", "the", "for", "with", "from", "to", "by", "of", "and", "our", "its", "at", "on", "as", "dear", "a", "an",
              "this", "that", "these", "those", "we", "our", "all", "each", "per", "via", "between", "under", "over", "during",
              # document-type words that prefix names in titles: "Resume - Ravi Kumar", "Profile of ..."
              "resume", "cv", "biodata", "profile", "statement", "report", "invoice", "letter", "offer", "appointment",
              "certificate", "receipt", "application", "candidate", "portfolio",
              # question / instruction words that start a sentence: "Can Priya Ramesh sign ...", "Call Meena Iyer on ..."
              "can", "could", "would", "should", "shall", "must", "does", "did", "do", "is", "are", "was",
              "were", "has", "have", "had", "who", "what", "when", "where", "why", "how", "which", "whom", "whose", "if",
              "call", "ask", "email", "mail", "contact", "meet", "tell", "inform", "please", "kindly", "let", "send", "check"}
_ADDR_RE = re.compile(
    r"(?<![A-Za-z0-9])((?:H\.?\s?No\.?\s*|House No\.?\s*|No\.?\s*|Door No\.?\s*|Flat No\.?\s*|Plot No\.?\s*|#\s*)?\d+[A-Za-z]?(?:[/\-]\d+[A-Za-z]?)?(?:,\s*|[ \t]+)"
    r"(?:[A-Z0-9][A-Za-z0-9.'\-]*(?:,\s*|[ \t]+)){0,5}"
    r"(?:Street|St\.|Road|Rd\.?|Salai|Nagar|Colony|Layout|Avenue|Ave\.?|Lane|Marg|Cross|Main Road|Main|Sector|Block|Phase|"
    r"Apartments?|Apts?\.?|Towers?|Residency|Enclave|Extension|Extn\.?|Puram|Pettai|Palayam|Halli|Pet|Gali|Chowk|Bazaar|Bazar|"
    r"Path|Circle|Ganj|Gardens?|Park|Vihar|Heights|Mohalla|Peth|Wadi|Galli|Bagh|Kunj|Pally|Para|Zila|Marg|Highway|Bypass|Village|Taluk|Post)(?![A-Za-z])"
    r"(?:(?:,\s*|[ \t]+)[A-Z][A-Za-z.'\-]*){0,4}(?:(?:,\s*|[ \t\-]+)[1-9][0-9]{2}\s?[0-9]{3})?)"
)

STOP_ENTITIES = {
    "revenue", "ebitda", "ebit", "pat", "pbt", "gst", "inr", "usd", "rs", "board", "the board", "company", "the company",
    "management", "ceo", "cfo", "coo", "cto", "md", "director", "directors", "total", "net", "gross", "profit", "loss",
    "balance sheet", "cash flow", "sales", "segment", "ytd", "mtd", "yoy", "qoq", "crore", "crores", "lakh", "lakhs",
    "million", "billion", "q1", "q2", "q3", "q4", "h1", "h2", "fy", "eps", "roe", "roce", "capex", "opex", "cagr", "kpi",
    "kpis", "sebi", "rbi", "nse", "bse", "ind as", "ifrs", "gaap", "mca", "roc", "tds", "itr", "llp", "pvt ltd", "ltd",
    "annual report", "auditor", "auditors", "statutory auditors", "notes", "schedule", "india", "chairman", "shareholders",
    "excel", "word", "pdf", "sheet1", "sheet2", "summary", "report", "id", "email", "phone", "mobile", "address", "name",
    "account", "accounts", "owner", "customer", "customers", "client", "clients", "vendor", "vendors", "team", "marketing",
    "finance", "operations", "hr", "admin", "office", "branch", "region", "south", "north", "east", "west", "central",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "dear", "regards", "thanks", "hello",
    "key account", "head office", "corporate office", "registered office", "invoice", "order", "orders", "payment",
    "confidential", "internal", "draft", "annexure", "appendix", "table", "figure", "page", "total revenue", "net profit",
    "upi", "pan", "gstin", "gst no", "aadhaar", "aadhar", "kyc", "dob", "uan", "ifsc", "neft", "rtgs", "imps", "linkedin",
    "github", "whatsapp", "gmail", "yahoo", "a/c", "inv", "ref", "ship to", "bill to", "receipt", "refund",
}
_STOP_RE = re.compile(r"^(?:FY|Q[1-4]|H[12])\s?'?\d{2,4}(?:-\d{2,4})?$|^\W*$|^\d[\d,.\s%]*$", re.I)


def _clean_entity(text: str, s: int, e: int) -> tuple[int, int] | None:
    nl = text.find("\n", s, e)
    if nl != -1:  # names / organisations do not continue onto the next line
        e = nl
    frag = text[s:e]
    # strip possessive and surrounding punctuation
    while frag and frag[-1] in " .,;:)]}\"'([{-–":
        frag, e = frag[:-1], e - 1
    if frag.endswith("'s") or frag.endswith("’s"):
        frag, e = frag[:-2], e - 2
    while frag and frag[0] in " ,;:([{\"'":
        frag, s = frag[1:], s + 1
    words = frag.split(" ")
    while len(words) > 1 and words[0].casefold() in _LEAD_STOP:
        s += len(words[0]) + 1
        words = words[1:]
    frag = text[s:e]
    while frag and frag[0] in " -–—|:,;":  # "Resume - Ravi Kumar" -> "Ravi Kumar"
        frag, s = frag[1:], s + 1
    if len(frag) < 2 or frag.casefold() in STOP_ENTITIES or _STOP_RE.match(frag) or not re.search(r"[^\W\d_]", frag):
        return None
    return s, e


_CAP_WORD = re.compile(r"[A-Z][a-z]*(?:['’\-][A-Za-z]+)+|[A-Z][a-z]+|[A-Z]\.")


def _extend_name(text: str, s: int, e: int) -> tuple[int, int]:
    """NER often catches one word of an Indian name ("Nathaniel" of "Nathaniel More"): grow over adjacent capitalised words."""
    for _ in range(2):
        m = re.match(r"[ \t]+(" + _CAP_WORD.pattern + r")", text[e:])
        if not m or m.group(1).casefold().strip(".") in STOP_ENTITIES or m.group(1).casefold() in _LEAD_STOP:
            break
        e += m.end()
    for _ in range(2):
        m = re.search(r"(" + _CAP_WORD.pattern + r")[ \t]+$", text[max(0, s - 30): s])
        if not m or m.group(1).casefold().strip(".") in STOP_ENTITIES or m.group(1).casefold() in _LEAD_STOP or \
                m.group(1).casefold().strip(".") in _TITLE_WORDS:
            break
        s -= len(m.group(0))
    return s, e


try:
    from spacy.lang.en.stop_words import STOP_WORDS as _SW
except Exception:  # pragma: no cover
    _SW = set()
_COMMON = set(_SW) | {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                      "november", "december", "please", "kindly", "team", "sir", "madam", "board", "meeting", "office",
                      "company", "limited", "ltd", "pvt", "private", "group", "bank", "branch", "department", "division",
                      "unit", "plant", "factory", "warehouse", "store", "shop", "the", "report", "annual", "quarterly",
                      "statement", "invoice", "order", "project", "product", "service", "services", "sales", "purchase",
                      "accounts", "finance", "audit", "tax", "legal", "hr", "it", "support", "operations", "marketing"}
_TITLE_WORDS = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "shri", "smt", "sri", "thiru", "tmt", "selvi", "kumari", "hi", "dear",
                "hello", "candidate", "contact", "customer", "meeting", "with", "from"}


_TIER = {"pattern": 0, "dictionary": 1, "known": 1, "header": 1, "label": 2, "rule": 3, "ner": 4, "cue": 5}


def _name_candidate(text: str, s: int, e: int) -> tuple[int, int] | None:
    """Accept a capitalised word run as a person name unless it is a common/business word or a known place."""
    words = text[s:e].split()
    while words and (words[0].casefold().strip(".") in _TITLE_WORDS or words[0].casefold() in _LEAD_STOP):
        s += text[s:e].index(words[0]) + len(words[0])
        while s < e and text[s] in " \t":
            s += 1
        words = words[1:]
    if not words:
        return None
    frag = " ".join(words)
    if frag.casefold() in KNOWN_PLACES or frag.casefold() in STOP_ENTITIES:
        return None
    for w in words:
        lw = w.casefold().strip(".")
        if lw in STOP_ENTITIES or lw in _COMMON or (len(lw) > 1 and lw in KNOWN_PLACES):
            return None
    if len(words) == 1 and len(words[0]) < 3:
        return None
    return s, e


_CONTAINERS = {"label", "header", "dictionary", "known", "rule"}


def merge_spans(spans: list[Span]) -> list[Span]:
    """Resolve overlaps: precise patterns first, but a label/rule/known span that fully
    contains smaller spans (e.g. a whole address containing a PIN code) replaces them."""
    spans = sorted(spans, key=lambda x: (_TIER.get(x.source, 9), -(x.end - x.start), -x.score))
    taken: list[Span] = []
    for sp in spans:
        if sp.end <= sp.start:
            continue
        over = [t for t in taken if sp.start < t.end and t.start < sp.end]
        if not over:
            taken.append(sp)
        elif (sp.source in _CONTAINERS or all(t.source == "known" for t in over)) \
                and all(sp.start <= t.start and t.end <= sp.end for t in over) \
                and (sp.end - sp.start) > max(t.end - t.start for t in over):
            for t in over:
                taken.remove(t)
            taken.append(sp)
    return sorted(taken, key=lambda x: x.start)


# ---------------------------------------------------------------- NER
_NLP = None
_NLP_FAILED = False


def get_nlp(model: str):
    global _NLP, _NLP_FAILED
    if _NLP is not None or _NLP_FAILED:
        return _NLP
    try:
        import spacy

        for name in (model, "en_core_web_md", "en_core_web_lg", "en_core_web_sm"):
            try:
                _NLP = spacy.load(name, exclude=["parser", "lemmatizer", "tagger", "attribute_ruler", "senter"])
                log.info("NER model loaded: %s", name)
                break
            except OSError:
                continue
        if _NLP is None:
            _NLP_FAILED = True
            log.warning("No spaCy model installed; NER disabled (pattern + rule detection only).")
    except ImportError:
        _NLP_FAILED = True
    return _NLP


_NER_MAP = {"PERSON": "PER", "ORG": "ORG", "GPE": "LOC", "LOC": "LOC", "FAC": "ADR", "NORP": None}


class Detector:
    def __init__(self, settings: Settings | None = None, deny: list[tuple[str, str]] | None = None, allow: set[str] | None = None):
        self.settings = settings or Settings()
        self.allow = {a.casefold().strip() for a in (allow or set()) if a.strip()}
        self.deny = [(t.strip(), (ty or "CUS").upper()) for t, ty in (deny or []) if t.strip()]
        self._deny_re = None
        if self.deny:
            # a term matches across any run of spaces or line breaks ("12 Lake View Road" over two lines)
            alts = sorted({r"\s+".join(map(re.escape, t.split())) for t, _ in self.deny}, key=len, reverse=True)
            self._deny_re = re.compile(r"(?<![\w])(" + "|".join(alts) + r")(?![\w])", re.I)
            self._deny_type = {" ".join(t.split()).casefold(): ty for t, ty in self.deny}

    # ----- single-text detectors (no NER)
    def _rule_spans(self, text: str) -> list[Span]:
        out: list[Span] = []
        for s, e, t, score, name in find_patterns(text):
            out.append(Span(s, e, t, score, "pattern"))
        if self._deny_re:
            for m in self._deny_re.finditer(text):
                out.append(Span(m.start(), m.end(), self._deny_type.get(" ".join(m.group(1).split()).casefold(), "CUS"), 1.0, "dictionary"))
        for m in _LABEL_RE.finditer(text):
            label = m.group(1).casefold()
            vs = m.end()
            stop = _LABEL_STOP.search(text, vs)
            ve = stop.start() if stop else len(text)
            etype = _LABEL_TYPES.get(label) or classify_header(label) or ("PER" if label in ("to", "from", "attn", "attention", "signed by", "prepared by", "signature", "contact") else None)
            if not etype or etype in ("EML", "PHN", "UPI", "URL", "CRD"):
                continue  # those have precise patterns
            if re.match(r"[^\n]*\n?[ \t]*[:=]", text[vs:ve + 40]) and re.match(r"[ \t]*\n?[ \t]*[:=]", text[ve:ve + 40]):
                continue  # the "value" is the next label ("Address :" then "Referred By :"): columns read out of order
            if etype in ("PER", "ORG"):
                # a name is the run of capitalised words after the label ("Owner: Mr. Ravi Kumar handles ..." -> "Ravi Kumar")
                nm = _NAME_RUN.match(text, vs, ve)
                if not nm or not nm.group(1):
                    continue
                vs, ve = nm.span(1)
            limit = 160 if etype == "ADR" else 80
            if ve - vs > limit:
                if etype != "ADR":
                    continue
                ve = vs + limit
            cl = _clean_entity(text, vs, ve)
            if cl and etype == "ADR":
                cl = _address_next_line(text, *cl)
            if cl and (etype != "PER" or re.match(r"[A-Z(]", text[cl[0]:cl[1]]) or label not in ("to", "from")):
                out.append(Span(cl[0], cl[1], etype, 0.9, "label"))
        for m in _ORG_RE_RULE.finditer(text):
            cl = _clean_entity(text, *m.span(1))
            if cl and " " in text[cl[0]:cl[1]].strip():
                out.append(Span(cl[0], cl[1], "ORG", 0.8, "rule"))
        for m in _TITLE_RE.finditer(text):
            cl = _clean_entity(text, *m.span(1))
            if cl:
                out.append(Span(cl[0], cl[1], "PER", 0.85, "rule"))
        for m in _INITIALS_RE.finditer(text):
            cl = _clean_entity(text, *m.span(1))
            if cl:
                out.append(Span(cl[0], cl[1], "PER", 0.7, "rule"))
        for m in _STREET_PIN_RE.finditer(text):
            out.append(Span(m.start(1), m.end(1), "ADR", 0.8, "rule"))
        for m in _ADDR_RE.finditer(text):
            out.append(Span(m.start(1), m.end(1), "ADR", 0.8, "rule"))
        if INDIC_RE.search(text):
            out.extend(Span(*x) for x in indic_spans(text))
        for rx in (_CUE_BEFORE_RE, _CUE_AFTER_RE):
            for m in rx.finditer(text):
                cue = text[m.start(): m.start(1)].strip(" \t,:").casefold()
                if rx is _CUE_BEFORE_RE and cue in _WEAK_CUES and not re.search(r"[ \t]", m.group(1).strip()):
                    continue  # "Profile and Liabilities": a single word after a weak cue is rarely a name
                sp = _name_candidate(text, *m.span(1))
                if sp:
                    out.append(Span(sp[0], sp[1], "PER", 0.6, "cue"))
        return out

    def detect_batch(self, texts: list[str]) -> list[list[Span]]:
        norm = [t.translate(DIGITS) if t else "" for t in texts]
        results = [self._rule_spans(t) if t else [] for t in norm]
        if self.settings.use_ner:
            nlp = get_nlp(self.settings.ner_model)
            if nlp is not None:
                idx = [i for i, t in enumerate(norm) if t and re.search(r"[A-Za-z]{2}", t)]
                uniq: dict[str, list[int]] = {}
                for i in idx:
                    uniq.setdefault(norm[i], []).append(i)
                keys = list(uniq)
                chunks: list[tuple[str, int, int]] = []  # (text, key index, offset)
                for k_i, k in enumerate(keys):
                    step = 50000
                    for off in range(0, len(k), step):
                        chunks.append((k[off: off + step], k_i, off))
                ner_by_key: dict[int, list[Span]] = {}
                for (chunk, k_i, off), doc in zip(chunks, nlp.pipe((c[0] for c in chunks), batch_size=128)):
                    for ent in doc.ents:
                        et = _NER_MAP.get(ent.label_)
                        if et == "LOC" and not self.settings.mask_locations:
                            if ent.text.strip().casefold() in KNOWN_PLACES:
                                continue  # real, well-known place: keep for analysis
                            et = "PER" if re.fullmatch(_NM + r"(?:[ \t]+" + _NM + r"){0,2}", ent.text.strip()) else "LOC"
                        if et is None and ent.label_ in ("WORK_OF_ART", "PRODUCT", "EVENT", "NORP", "LAW", "LANGUAGE"):
                            if re.fullmatch(_NM + r"(?:[ \t]+" + _NM + r"){1,2}", ent.text.strip()) and \
                                    _name_candidate(chunk, ent.start_char, ent.end_char):
                                et = "PER"
                        if not et or INDIC_RE.search(ent.text):
                            continue  # the English model cannot read Tamil / Hindi: those come from the label rules
                        cl = _clean_entity(chunk, ent.start_char, ent.end_char)
                        if not cl:
                            continue
                        if et == "PER":
                            cl = _extend_name(chunk, *cl)
                        ner_by_key.setdefault(k_i, []).append(Span(cl[0] + off, cl[1] + off, et, 0.75, "ner"))
                for k_i, k in enumerate(keys):
                    for i in uniq[k]:
                        results[i].extend(Span(s.start, s.end, s.etype, s.score, s.source) for s in ner_by_key.get(k_i, []))
        final = []
        for t, spans in zip(texts, results):
            merged = merge_spans(spans)
            keep = []
            for sp in merged:
                sp.text = t[sp.start: sp.end]
                if sp.text.casefold().strip() in self.allow:
                    continue
                if sp.source in ("ner", "cue", "rule", "label") and sp.etype in ("ORG", "PER", "LOC", "ADR") and \
                        is_lab_term(sp.text):
                    continue  # lab report words: "HDL CHOLESTEROL - DIRECT", "Serum Creatinine", "Sample Collected"
                if sp.source in ("ner", "cue") and sp.etype in ("ORG", "PER", "LOC") and is_role_or_skill(sp.text):
                    continue  # job titles, degrees, skills: "Senior Financial Analyst", "BBA", "SQL"
                if sp.source == "ner" and sp.etype == "ORG" and _looks_like_person(sp.text):
                    sp.etype = "PER"  # "Upma Hegde": two or three name-like words and nothing that marks a company
                if sp.source in ("ner", "rule", "cue") and sp.etype in ("ORG", "PER", "LOC") and \
                        (is_public(sp.text) or is_money(sp.text)):
                    continue  # banks, courts, universities, products, amounts: not customer PII
                if sp.source == "ner" and not self.settings.mask_locations and sp.text.strip().casefold() in KNOWN_PLACES:
                    continue  # well-known city the model mislabelled as an organisation
                if sp.source == "ner" and ((sp.etype == "PER" and re.search(r"[0-9]", sp.text)) or
                                           re.fullmatch(r"[A-Z0-9]*[0-9]{3}[A-Z0-9]*", sp.text.strip())):
                    continue  # codes like IFSC "CNRB0712768" are not names
                keep.append(sp)
            final.append(keep)
        return final
