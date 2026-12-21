"""Person names that have no context: a document's title line, and names in a file name.

A resume, letter or payslip usually starts with the person's name on a line of its own ("Kavya Raghunathan"),
with no label ("Name:") or title ("Mr.") before it. The language model misses many such names, Indian names
especially. These rules catch them; the known-values sweep then masks every other occurrence in the file and in
its file name.
"""

from __future__ import annotations

import re
from pathlib import Path

# Words that make a short title-case line a heading, a role or a place rather than a person.
HEADING_WORDS = {
    # document and section headings
    "resume", "résumé", "curriculum", "vitae", "cv", "biodata", "bio", "profile", "summary", "objective", "experience",
    "education", "skills", "projects", "project", "references", "reference", "contact", "details", "personal",
    "declaration", "achievements", "certifications", "languages", "hobbies", "interests", "overview", "introduction",
    "report", "annual", "quarterly", "monthly", "statement", "invoice", "receipt", "letter", "memo", "minutes",
    "agenda", "proposal", "agreement", "contract", "policy", "notice", "form", "application", "certificate",
    "payslip", "salary", "slip", "offer", "appointment", "relieving", "experience", "table", "contents", "chapter",
    "section", "page", "appendix", "draft", "final", "confidential", "internal", "private", "public", "sample",
    "template", "test", "document", "file", "copy", "version", "updated", "new", "old", "dear", "sincerely",
    "regards", "thanks", "thank", "welcome", "hello", "subject", "re", "fwd", "attention",
    # roles and job words
    "senior", "junior", "lead", "head", "chief", "officer", "manager", "director", "president", "vice", "analyst",
    "engineer", "developer", "consultant", "executive", "associate", "assistant", "intern", "trainee", "specialist",
    "coordinator", "administrator", "accountant", "auditor", "architect", "designer", "teacher", "professor",
    "student", "doctor", "nurse", "clerk", "supervisor", "technician", "operator", "partner", "founder", "owner",
    "financial", "finance", "accounts", "sales", "marketing", "operations", "human", "resources", "hr", "it",
    "technology", "software", "data", "business", "project", "product", "quality", "production", "planning",
    "procurement", "purchase", "legal", "admin", "support", "customer", "service", "services", "team", "staff",
    # organisations and places
    "ltd", "limited", "pvt", "private", "inc", "llc", "llp", "corp", "corporation", "company", "co", "group",
    "industries", "enterprises", "solutions", "systems", "technologies", "bank", "college", "university", "school",
    "institute", "academy", "hospital", "clinic", "trust", "foundation", "society", "association", "department",
    "ministry", "government", "office", "branch", "division", "unit", "plant", "factory", "store", "shop",
    "street", "road", "nagar", "colony", "city", "district", "state", "india", "nadu", "pradesh",
    "chennai", "coimbatore", "madurai", "trichy", "salem", "bangalore", "bengaluru", "mumbai", "delhi", "hyderabad",
    "kolkata", "pune", "kochi", "ahmedabad", "jaipur", "noida", "gurgaon", "gurugram",
}

# File names that are about one person: their name in the file name is worth looking for in the text.
PERSON_FILE_WORDS = {
    "resume", "résumé", "cv", "biodata", "bio", "profile", "curriculum", "vitae", "payslip", "salary", "offer",
    "appointment", "relieving", "experience", "letter", "certificate", "id", "aadhaar", "aadhar", "pan", "passport",
    "kyc", "application", "form", "appraisal", "review", "contract", "agreement", "candidate", "employee", "patient",
}
# Words in such file names that are not the person's name.
FILE_FILLER = HEADING_WORDS | PERSON_FILE_WORDS | {
    "masked", "unmasked", "copy", "scan", "scanned", "signed", "doc", "docx", "pdf", "v", "rev", "edit", "edited",
    # Everyday business words that sit next to a person word in file names ("Vendor_Contract_Review").
    "vendor", "supplier", "client", "customer", "partner", "project", "sales", "report", "summary", "board", "final",
    "draft", "budget", "invoice", "policy", "plan", "team", "company", "quarterly", "monthly", "annual", "weekly",
    "sample", "template", "new", "old", "updated", "revised", "latest", "version", "service", "services", "lease",
    "rental", "purchase", "order", "quote", "quotation", "proposal", "notes", "meeting", "minutes", "legal", "terms",
}

_WORD = r"[A-Z][A-Za-z'\-]*\.?|[A-Z]\."  # "Kavya", "O'Neil", "K."


def _is_name_word(w: str) -> bool:
    core = w.strip(".'-")
    if not core or not core.replace("'", "").replace("-", "").isalpha():
        return False
    if core.casefold() in HEADING_WORDS:
        return False
    # Title case ("Kavya") or all capitals ("KAVYA", a common resume style); single letters only as initials
    return (core[0].isupper() and (core[1:].islower() or core.isupper())) and (len(core) > 1 or w.endswith("."))


def title_name(text: str) -> tuple[int, int] | None:
    """(start, end) of a person's name standing alone on a line ("Kavya Raghunathan", "K. Ravi Kumar",
    "KAVYA RAGHUNATHAN"), or None. Only for a document's first lines, where a name usually is."""
    line = text.strip()
    if not line or len(line) > 40 or "\n" in line:
        return None
    words = line.split()
    if not 2 <= len(words) <= 4:
        return None
    if not all(_is_name_word(w) for w in words):
        return None
    if sum(len(w.strip(".")) > 1 for w in words) < 2:  # at least two real words, not "K. R."
        return None
    start = text.index(line)
    return start, start + len(line)


def file_name_hints(filename: str) -> list[str]:
    """Probable name words in a file name about one person ("Sample_Resume_Kavya_Raghunathan.docx" -> Kavya,
    Raghunathan). Empty for other file names ("Sales_Report_Chennai.xlsx")."""
    stem = Path(filename).stem
    stem = re.sub(r"_(?:un)?masked(?:_[0-9a-f]{12})?$", "", stem)
    stem = re.sub(r"([a-z])([A-Z])", r"\1 \2", stem)  # KavyaRaghunathan -> Kavya Raghunathan
    words = [w for w in re.split(r"[\s_\-.()\[\],]+", stem) if w]
    if not any(w.casefold() in PERSON_FILE_WORDS for w in words):
        return []
    return [w for w in words if w.isalpha() and len(w) >= 3 and w.casefold() not in FILE_FILLER]


def confirmed_hints(texts: list[str], hints: list[str]) -> list[str]:
    """The file-name name words, but only when the document itself writes them together as a full name
    ("Kavya Raghunathan" in the text of "Resume_Kavya_Raghunathan.docx"). A lone word from the file name
    ("Vendor" in "Vendor_Contract_Review.docx") is too often an ordinary word to mask on its own."""
    if len({h.casefold() for h in hints}) < 2:
        return []
    alt = "|".join(re.escape(h) for h in sorted(set(hints), key=len, reverse=True))
    full = re.compile(rf"(?<![A-Za-z])(?:{alt})(?:[\s.]+(?:{alt}))+(?![A-Za-z])", re.I)
    for t in texts:
        for m in full.finditer(t or ""):
            if len({w.casefold() for w in re.findall(r"[A-Za-z]+", m.group(0))}) >= 2:
                return hints
    return []


def hint_spans(text: str, hints: list[str]) -> list[tuple[int, int]]:
    """Where the file-name name words appear in the text, as (start, end) ranges: the full name first ("Kavya
    Raghunathan", "Raghunathan Kavya", "KAVYA RAGHUNATHAN"), then a single name word written as a name
    ("Kavya", "RAGHUNATHAN"; not a lowercase word inside a sentence)."""
    if not hints:
        return []
    alt = "|".join(re.escape(h) for h in sorted(set(hints), key=len, reverse=True))
    out: list[tuple[int, int]] = []
    if len(set(h.casefold() for h in hints)) >= 2:
        for m in re.finditer(rf"(?<![A-Za-z])(?:{alt})(?:[\s.]+(?:{alt}))+(?![A-Za-z])", text, re.I):
            if len({w.casefold() for w in re.findall(r"[A-Za-z]+", m.group(0))}) >= 2:
                out.append((m.start(), m.end()))
    for m in re.finditer(rf"(?<![A-Za-z])(?:{alt})(?![A-Za-z])", text, re.I):
        if m.group(0)[0].isupper() and not any(s <= m.start() < e for s, e in out):
            out.append((m.start(), m.end()))
    return sorted(out)


def hint_leaks(text: str, hints: list[str]) -> list[str]:
    """File-name name words still in the masked text: a sign the person's name was missed."""
    found = set()
    for h in hints:
        if re.search(rf"(?<![A-Za-z]){re.escape(h)}(?![A-Za-z])", text, re.I):
            found.add(h)
    return sorted(found)
