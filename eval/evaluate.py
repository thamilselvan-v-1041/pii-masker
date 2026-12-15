"""Measure detection quality on a synthetic, labelled Indian business corpus.

Recall (per PII type) = share of planted PII values that no longer appear in the
masked output. This is the number that matters for "PII never reaches the AI".
Precision is estimated from masked spans that do not overlap any planted value.

Usage:  python -m eval.evaluate [--docs 400] [--seed 7]

Note: synthetic data only. Real-world accuracy must be confirmed on a labelled
sample of your own documents (see README).
"""

from __future__ import annotations

import argparse
import random
import string
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from cryptography.fernet import Fernet
from faker import Faker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pii_masker.detect import Detector, Settings  # noqa: E402
from pii_masker.detect.patterns import _GST_CH, _VD, _VP  # noqa: E402
from pii_masker.masker import MaskTransformer, Unit, apply_replacements  # noqa: E402
from pii_masker.vault import Vault  # noqa: E402

# ---------------------------------------------------------------- generators


def verhoeff_digit(num: str) -> str:
    inv = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]
    c = 0
    for i, d in enumerate(reversed(num)):
        c = _VD[c][_VP[(i + 1) % 8][int(d)]]
    return str(inv[c])


def aadhaar(r):
    base = str(r.randint(2, 9)) + "".join(r.choice(string.digits) for _ in range(10))
    a = base + verhoeff_digit(base)
    return r.choice([a, f"{a[:4]} {a[4:8]} {a[8:]}", f"{a[:4]}-{a[4:8]}-{a[8:]}"])


def pan(r):
    return "".join(r.choice(string.ascii_uppercase) for _ in range(3)) + r.choice("PCHFATBLJG") + r.choice(string.ascii_uppercase) + \
        "".join(r.choice(string.digits) for _ in range(4)) + r.choice(string.ascii_uppercase)


def gstin(r):
    p = pan(r)
    body = f"{r.randint(1, 37):02d}{p}{r.choice('123456789')}Z"
    total = 0
    for i, ch in enumerate(body):
        v = _GST_CH.index(ch) * (1 if i % 2 == 0 else 2)
        total += v // 36 + v % 36
    return body + _GST_CH[(36 - total % 36) % 36]


def phone(r):
    n = str(r.choice("6789")) + "".join(r.choice(string.digits) for _ in range(9))
    return r.choice([n, f"+91 {n[:5]} {n[5:]}", f"+91-{n}", f"{n[:5]} {n[5:]}", f"0{n}", f"+91{n}", f"{n[:3]}-{n[3:6]}-{n[6:]}"])


def card(r):
    d = [r.randint(0, 9) for _ in range(15)]
    d[0] = r.choice([4, 5])
    s = 0
    for i, x in enumerate(reversed(d)):
        x = x * 2 if i % 2 == 0 else x
        s += x - 9 if x > 9 else x
    d.append((10 - s % 10) % 10)
    n = "".join(map(str, d))
    return r.choice([n, " ".join(n[i:i + 4] for i in range(0, 16, 4))])


SUFFIXES = ["Pvt Ltd", "Private Limited", "Ltd", "Traders", "Enterprises", "Industries", "Textiles", "Agencies", "LLP",
            "Technologies", "Exports", "Associates", "& Sons", "Motors", "Foods", "Logistics", "Pharma"]


def company(f, r):
    stem = r.choice([f.last_name(), f.first_name() + " " + f.last_name(), "Sri " + f.first_name(), f.last_name() + " Brothers",
                     r.choice(["Kaveri", "Ganga", "Sapthagiri", "Annapurna", "Vasavi", "Shakthi", "Murugan", "Balaji"])])
    return f"{stem} {r.choice(SUFFIXES)}"


def person(f, r):
    return r.choice([f"{f.first_name()} {f.last_name()}", f"{f.first_name()} {f.last_name()}",
                     f"{r.choice(string.ascii_uppercase)}. {f.first_name()}", f"{f.first_name()} {f.first_name()} {f.last_name()}"])


def account(r):
    return "".join(r.choice(string.digits) for _ in range(r.randint(11, 16)))


def dob(f, r):
    d = f.date_of_birth(minimum_age=20, maximum_age=70)
    return r.choice([d.strftime("%d/%m/%Y"), d.strftime("%d-%m-%Y"), d.strftime("%d %b %Y"), d.strftime("%Y-%m-%d")])


PROSE = [
    "Dear {title} {PER}, thank you for choosing {ORG}. Your registered mobile is {PHN} and email {EML}.",
    "{ORG} (GSTIN {GST}) raised invoice INV-{n} for Rs {amt}. Contact person: {PER}, phone {PHN}.",
    "Customer: {ORG}\nContact: {PER}\nMobile: {PHN}\nEmail: {EML}\nPAN: {PAN}",
    "Name: {PER}\nDate of Birth: {DOB}\nAadhaar: {AAD}\nAddress: {ADR}",
    "Please transfer the refund to A/c No {ACC} held by {PER} with {ORG}.",
    "{PER} from {ORG} called on {PHN} regarding the delayed shipment of {qty} units.",
    "Payment of Rs {amt} received from {ORG} via UPI {UPI}. Receipt sent to {EML}.",
    "The board noted that {ORG} remained the largest customer, contributing {pct}% of revenue in FY24.",
    "Candidate {PER} ({EML}, {PHN}) has 7 years of experience in Java and Spring at {ORG}.",
    "Card ending details: {CRD} belongs to {PER}. Please do not store this number.",
    "Ship to: {PER}, {ADR}. Phone: {PHN}",
    "Meeting with {title} {PER} and {PER2} of {ORG} is fixed for Monday at our Chennai office.",
    "KYC documents for {PER}: PAN {PAN}, Aadhaar {AAD}, DOB {DOB}.",
    "Outstanding from {ORG} is Rs {amt}; escalate to {PER} ({EML}) if unpaid by 30 days.",
    "Hi {PER}, your LinkedIn profile linkedin.com/in/{slug} was shared by {PER2}.",
]
GOLD_KEYS = {"PER": "PER", "PER2": "PER", "ORG": "ORG", "PHN": "PHN", "EML": "EML", "PAN": "IDN", "AAD": "IDN", "GST": "IDN",
             "ADR": "ADR", "ACC": "ACC", "DOB": "DOB", "UPI": "UPI", "CRD": "CRD", "URL": "URL"}


def make_prose(f, r):
    t = r.choice(PROSE)
    first = f.first_name().lower()
    vals = {
        "PER": person(f, r), "PER2": person(f, r), "ORG": company(f, r), "PHN": phone(r), "EML": f.email(), "PAN": pan(r),
        "AAD": aadhaar(r), "GST": gstin(r), "ADR": f.address().replace("\n", ", "), "ACC": account(r), "DOB": dob(f, r),
        "UPI": f"{first}{r.randint(1, 99)}@ok{r.choice(['axis', 'sbi', 'hdfcbank', 'icici'])}", "CRD": card(r),
        "title": r.choice(["Mr.", "Ms.", "Mrs.", "Dr.", "Shri", "Smt."]), "n": r.randint(1000, 9999),
        "amt": f"{r.randint(1, 99)},{r.randint(10, 99)},{r.randint(100, 999)}", "qty": r.randint(10, 900), "pct": r.randint(5, 40),
        "slug": f"{first}-{r.randint(100, 999)}",
    }
    text = t.format(**vals)
    gold = [(vals[k], GOLD_KEYS[k]) for k in GOLD_KEYS if "{" + k + "}" in t]
    if "{slug}" in t:
        gold.append((f"linkedin.com/in/{vals['slug']}", "URL"))
    return text, gold


TABLE_HEADERS = [("Customer Name", "ORG"), ("Contact Person", "PER"), ("Mobile No", "PHN"), ("Email ID", "EML"), ("PAN", "IDN"),
                 ("Account Number", "ACC"), ("Address", "ADR"), ("DOB", "DOB"), ("Employee Name", "PER"), ("Aadhaar No", "IDN")]


def make_table_rows(f, r, n):
    cols = r.sample(TABLE_HEADERS, 5)
    rows, gold = [], []
    for _ in range(n):
        row = []
        for h, t in cols:
            v = {"ORG": company(f, r), "PER": person(f, r), "PHN": phone(r), "EML": f.email(), "IDN": pan(r) if h == "PAN" else aadhaar(r),
                 "ACC": account(r), "ADR": f.address().replace("\n", ", "), "DOB": dob(f, r)}[t]
            row.append(v)
            gold.append((v, t))
        rows.append(row)
    return [h for h, _ in cols], rows, gold


# ---------------------------------------------------------------- evaluation
def run(n_docs: int, seed: int) -> dict:
    r = random.Random(seed)
    f = Faker("en_IN")
    Faker.seed(seed)
    tmp = Path(tempfile.mkdtemp())
    vault = Vault(tmp / "v.bin", Fernet.generate_key())
    tr = MaskTransformer(vault, Detector(Settings()))
    units, golds = [], []
    for _ in range(n_docs):
        text, gold = make_prose(f, r)
        units.append(Unit(text))
        golds.append(gold)
    table_gold = []
    for _ in range(max(1, n_docs // 20)):
        headers, rows, gold = make_table_rows(f, r, 10)
        types = {i: __import__("pii_masker.detect", fromlist=["classify_header"]).classify_header(h) for i, h in enumerate(headers)}
        for row in rows:
            for i, v in enumerate(row):
                units.append(Unit(v, col_type=types[i]))
                golds.append([(v, TABLE_HEADERS[[h for h, _ in TABLE_HEADERS].index(headers[i])][1])])
        table_gold.extend(gold)
    t0 = time.time()
    reps = tr.replacements(units)
    secs = time.time() - t0
    found = Counter()
    total = Counter()
    misses = defaultdict(list)
    fp = 0
    masked_spans = 0
    for u, rp, gold in zip(units, reps, golds):
        out = apply_replacements(u.text, rp)
        gold_ranges = []
        for v, t in gold:
            total[t] += 1
            s = u.text.find(v)
            if s >= 0:
                gold_ranges.append((s, s + len(v)))
            # a value counts as protected when no 4+ char piece of it survives in the output
            leaked = v in out or any(len(w) >= 4 and w in out for w in [x.strip(",.") for x in v.replace("-", " ").split()]
                                     if any(ch.isdigit() for ch in w) or (w[:1].isupper() and t in ("PER", "ORG")))
            if t == "ADR":
                leaked = v in out or sum(1 for w in v.split() if len(w) > 3 and w in out) > len(v.split()) // 2
            if leaked:
                misses[t].append((v, out[:160]))
            else:
                found[t] += 1
        for s, e, _ in rp:
            masked_spans += 1
            if not any(s < ge and gs < e for gs, ge in gold_ranges):
                fp += 1
    report = {
        "units": len(units), "seconds": round(secs, 2),
        "recall_by_type": {t: round(100 * found[t] / total[t], 2) for t in sorted(total)},
        "counts": dict(total),
        "overall_recall": round(100 * sum(found.values()) / sum(total.values()), 2),
        "precision_estimate": round(100 * (masked_spans - fp) / masked_spans, 2) if masked_spans else 100.0,
        "sample_misses": {t: m[:5] for t, m in misses.items()},
    }
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", type=int, default=400)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    import json

    print(json.dumps(run(a.docs, a.seed), indent=2, ensure_ascii=False))
