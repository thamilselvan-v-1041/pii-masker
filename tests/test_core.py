import os

import pytest
from cryptography.fernet import Fernet

os.environ["PII_MASKER_KEYSTORE"] = "file"

from fixtures import ALL, MUST_HIDE  # noqa: E402

from pii_masker import tokens as tk  # noqa: E402
from pii_masker.detect import Settings  # noqa: E402
from pii_masker.detect.patterns import gstin_ok, luhn_ok, verhoeff_ok  # noqa: E402
from pii_masker.formats import handler_for  # noqa: E402
from pii_masker.masker import UnmaskTransformer, Unit  # noqa: E402
from pii_masker.pipeline import mask_file, unmask_file  # noqa: E402
from pii_masker.vault import Vault  # noqa: E402


@pytest.fixture()
def vault(tmp_path):
    return Vault(tmp_path / "v.bin", Fernet.generate_key())


def test_token_format_and_checksum():
    seen = set()
    for _ in range(2000):
        t = tk.new_token("PER")
        assert tk.is_valid(t) and t not in seen
        seen.add(t)
        body = t.split("_")[1]
        assert any(c.isdigit() for c in body) and any(c.isalpha() for c in body)
    t = tk.new_token("PHN")
    # every single-character change is detected by the checksum
    body = t.split("_")[1]
    for i in range(len(body)):
        for c in tk.ALPHABET:
            if c != body[i]:
                assert tk.canonical("PHN", body[:i] + c + body[i + 1:]) is None or c in "0Z" and body[i] in "0Z"


def test_validators():
    assert verhoeff_ok("234567890124")
    assert not verhoeff_ok("234567890123")
    assert luhn_ok("4111111111111111")
    assert gstin_ok("33ABCPK1234F1ZC")


@pytest.mark.parametrize("name", list(ALL))
def test_roundtrip_every_format(name, vault):
    data = ALL[name]()
    masked, rep = mask_file(data, name, vault, Settings())
    assert rep["leak_check"]["passed"], rep["leak_check"]
    blob = handler_for(name).all_text(masked).lower()
    leaked = [v for v in MUST_HIDE if v.lower() in blob]
    assert not leaked, leaked
    back, r2 = unmask_file(masked, name, vault, Settings())
    assert r2["unknown_count"] == 0 and r2["found"] > 0 and r2["accuracy"] == 100.0
    h = handler_for(name)
    if name.endswith(".pdf"):
        norm = lambda s: " ".join(s.split())  # noqa: E731
        assert norm(h.extract_text(back)) == norm(h.extract_text(data))
    else:
        assert h.extract_text(back) == h.extract_text(data)


def test_same_value_same_token_across_files(vault):
    a, _ = mask_file(b"Contact Ravi Kumar at 9876543210.", "a.txt", vault, Settings())
    b, _ = mask_file(b"Ravi Kumar called again from +91 98765 43210", "b.txt", vault, Settings())
    ta = set(tk.TOKEN_RE.findall(a.decode()))
    tb = set(tk.TOKEN_RE.findall(b.decode()))
    assert ta and ta == tb


def test_unmask_repairs_altered_tokens_and_flags_unknown(vault):
    masked, _ = mask_file(b"Owner: Ravi Kumar", "a.txt", vault, Settings())
    token = tk.TOKEN_RE.search(masked.decode()).group(0)
    altered = token.lower()  # AI changed case
    typo = token[:-3] + ("A" if token[-3] != "A" else "B") + token[-2:]  # one changed character
    fake = tk.new_token("PER")  # AI invented a placeholder
    tr = UnmaskTransformer(vault)
    text = f"{altered} / {typo} / {token[:7]} {token[7:]} / {fake}"
    reps = tr.replacements([Unit(text)])[0]
    st = tr.stats.as_dict()
    assert st["resolved"] == 3 and st["unknown_count"] == 1
    assert all(r[2] == "Ravi Kumar" for r in reps)


def test_excel_numbers_restored_as_numbers(vault, tmp_path):
    from io import BytesIO

    from openpyxl import load_workbook

    data = ALL["sample.xlsx"]()
    masked, _ = mask_file(data, "s.xlsx", vault, Settings())
    back, _ = unmask_file(masked, "s.xlsx", vault, Settings())
    ws = load_workbook(BytesIO(back))["Customers"]
    assert ws["D2"].value == 9876543210 and ws["F2"].value == 42000000
    wsm = load_workbook(BytesIO(masked))["Customers"]
    assert isinstance(wsm["D2"].value, str) and wsm["D2"].value.startswith("PHN_")
    assert wsm["F2"].value == 42000000  # business numbers untouched


def test_amounts_and_business_terms_not_masked(vault):
    text = b"Revenue grew 12% to Rs 4,20,00,000 in FY24. EBITDA margin was 18.5%. The Board approved a dividend."
    out, rep = mask_file(text, "a.txt", vault, Settings())
    assert out == text, out


def test_name_part_stays_case_sensitive_after_second_pass(tmp_path):
    from cryptography.fernet import Fernet

    from pii_masker.detect import Detector, Settings
    from pii_masker.masker import MaskTransformer, Unit, leak_scan
    from pii_masker.vault import Vault

    vault = Vault(tmp_path / "v.bin", Fernet.generate_key())
    tr = MaskTransformer(vault, Detector(Settings()))
    text = "Please contact Ravi Connect today.\nConnect with Connect later, and connect the cable."
    (reps,) = tr.replacements([Unit(text)])
    out = text
    for s, e, new in sorted(reps, key=lambda r: -r[0]):
        out = out[:s] + new + out[e:]
    assert "Ravi" not in out and "connect the cable" in out
    assert not leak_scan(vault, out)  # the common word is not reported as a leak


def test_product_names_are_not_people_but_real_names_still_are(tmp_path):
    from cryptography.fernet import Fernet

    from pii_masker.detect import Detector, Settings
    from pii_masker.masker import MaskTransformer, Unit
    from pii_masker.vault import Vault

    vault = Vault(tmp_path / "v.bin", Fernet.generate_key())
    tr = MaskTransformer(vault, Detector(Settings()))
    text = ("Live Edit in Zoho Show. Mandatory Read in Zoho Connect. Work in Zoho Writer with Microsoft Teams.\n"
            "Zoho's productivity suite and Zoho Workplace. Integrate with Zoho Cliq.\n"
            "Please contact Ravi Kumar Subramanian or call Zia Rahman about the Zoho Creator rollout.")
    (reps,) = tr.replacements([Unit(text)])
    out = text
    for s, e, new in sorted(reps, key=lambda r: -r[0]):
        out = out[:s] + new + out[e:]
    for product in ("Zoho Show", "Zoho Connect", "Zoho Writer", "Microsoft Teams", "Zoho's", "Zoho Workplace",
                    "Zoho Cliq", "Zoho Creator"):
        assert product in out, (product, out)
    for real in ("Ravi", "Subramanian", "Zia Rahman"):
        assert real not in out, (real, out)


def test_pdf_unmask_keeps_style_and_background(tmp_path):
    """A value restored in an AI-made PDF keeps the colour, size and baseline of its placeholder, and the background."""
    import base64
    import re
    import fitz
    from pii_masker.pipeline import mask_file, unmask_file
    from pii_masker.vault import Vault
    from pii_masker.detect import Settings

    vault, st = Vault(tmp_path / "v.bin", base64.urlsafe_b64encode(os.urandom(32))), Settings(use_ner=False)
    d = fitz.open(); d.new_page().insert_text((72, 72), "Mail rahul.menon@example-mail.com today.", fontsize=11)
    masked, _ = mask_file(d.tobytes(), "a.pdf", vault, st)
    token = re.search(r"EML_[A-Z0-9]{9}", fitz.open(stream=masked)[0].get_text()).group(0)
    d = fitz.open(); p = d.new_page()
    p.draw_rect(fitz.Rect(60, 60, 540, 140), color=(0.1, 0.3, 0.6), fill=(0.9, 0.93, 0.97))
    p.insert_text((72, 100), "Email: " + token, fontsize=14, color=(0.12, 0.3, 0.6))
    real, rep = unmask_file(d.tobytes(), "b.pdf", vault, st)
    page = fitz.open(stream=real)[0]
    assert rep["resolved"] == 1 and len(page.get_drawings()) == 1  # no white patch over the background
    span = next(s for b in page.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"] if "rahul" in s["text"])
    assert round(span["size"]) == 14 and span["color"] != 0 and abs(span["origin"][1] - 100) < 0.5


def test_pdf_longer_value_moves_rest_of_line(tmp_path):
    """A restored value longer than its placeholder pushes the rest of the line along: no text is printed over."""
    import base64
    import re
    import fitz
    from pii_masker.pipeline import mask_file, unmask_file
    from pii_masker.vault import Vault
    from pii_masker.detect import Settings

    vault, st = Vault(tmp_path / "v.bin", base64.urlsafe_b64encode(os.urandom(32))), Settings(use_ner=False)
    email = "kavya.raghunathan.longname@mailbox-example.in"
    d = fitz.open(); d.new_page().insert_text((72, 72), f"Please email {email} today.", fontsize=11)
    masked, _ = mask_file(d.tobytes(), "a.pdf", vault, st)
    token = re.search(r"EML_[A-Z0-9]{9}", fitz.open(stream=masked)[0].get_text()).group(0)
    d = fitz.open(); d.new_page().insert_text((72, 90), f"Please email {token} today about the renewal.", fontsize=11)
    real, rep = unmask_file(d.tobytes(), "b.pdf", vault, st)
    page = fitz.open(stream=real)[0]
    words = page.get_text("words")
    assert rep["resolved"] == 1
    assert " ".join(w[4] for w in words) == f"Please email {email} today about the renewal."
    rects = [fitz.Rect(w[:4]) for w in words]
    assert not any((rects[i] & rects[j]).get_area() > 0.5 for i in range(len(rects)) for j in range(i + 1, len(rects)))
    assert max(w[2] for w in words) <= page.rect.width
