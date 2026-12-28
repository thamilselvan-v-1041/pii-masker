"""Lab reports: test names, methods and units stay readable; the patient's name and full address are masked.
All names, addresses and numbers here are made up."""

import io
import os

import pytest
from cryptography.fernet import Fernet

os.environ["PII_MASKER_KEYSTORE"] = "file"

from pii_masker.detect import Detector, Settings  # noqa: E402
from pii_masker.detect.medical import is_lab_term  # noqa: E402
from pii_masker.formats import handler_for  # noqa: E402
from pii_masker.pipeline import mask_file  # noqa: E402
from pii_masker.vault import Vault  # noqa: E402

LAB_LINES = ["HDL CHOLESTEROL - DIRECT", "LDL / HDL RATIO", "NON-HDL CHOLESTEROL", "EOSINOPHILS", "Serum Creatinine",
             "Erythrocyte Sedimentation Rate", "Red Cell Distribution Width", "Mean Corpuscular Volume (MCV)", "Ferritin",
             "CHOL - CHOD-PAP enzymatic photometric test", "HDLC - Direct measurement by PVS/PEGME",
             "LDL - Direct measurement by Selective Inhibition", "COMPLETE HEMOGRAM", "UNITS", "PHOTOMETRY",
             "Sample Collected on (SCT) : 14 Dec 2026 08:30", "SGPT / ALT"]


@pytest.fixture()
def vault(tmp_path):
    return Vault(tmp_path / "v.bin", Fernet.generate_key())


@pytest.mark.parametrize("text", ["HDL CHOLESTEROL - DIRECT", "Serum Creatinine", "PVS/PEGME", "Sample Collected",
                                  "25-OH VITAMIN D (TOTAL)", "Red Cell Distribution Width"])
def test_lab_terms(text):
    assert is_lab_term(text)


@pytest.mark.parametrize("text", ["Arun Prakash", "Meena Sundar", "Selvam Diagnostics", "Kavya", "Ravi Serum"])
def test_names_are_not_lab_terms(text):
    assert not is_lab_term(text)


def test_lab_words_are_not_masked():
    found = Detector().detect_batch(LAB_LINES)
    assert {line: [s.text for s in spans] for line, spans in zip(LAB_LINES, found) if spans} == {}


def test_people_in_a_lab_report_are_still_masked():
    lines = ["Patient Name : Arun Prakash (38Y/M)", "Dr. Meena Sundar, MD Pathology"]
    found = [[s.text for s in spans] for spans in Detector().detect_batch(lines)]
    assert found == [["Arun Prakash"], ["Meena Sundar"]]


def test_address_takes_the_next_line_ending_with_a_pin_code():
    t = "Address : 12 Lake View Street, Velachery, Chennai\nNear Bus Stand - 600042\nSample Type : SERUM"
    adr = [s.text for s in Detector().detect_batch([t])[0] if s.etype == "ADR"]
    assert adr == ["12 Lake View Street, Velachery, Chennai\nNear Bus Stand - 600042"]


def test_address_does_not_take_a_next_line_without_a_pin_code():
    t = "Address : 12 Lake View Street, Chennai\nSample Type : SERUM"
    adr = [s.text for s in Detector().detect_batch([t])[0] if s.etype == "ADR"]
    assert adr == ["12 Lake View Street, Chennai"]


def _lab_pdf() -> bytes:
    import fitz
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    rows = [("Patient Name", "ARUN PRAKASH (38Y/M)"), ("Address", "12 LAKE VIEW STREET, VELACHERY, CHENNAI"),
            ("", "CONTACT 9876543210 - 600042")]
    y = 60
    for k, v in rows:
        if k:
            p.insert_text((40, y), k, fontsize=10)
            p.insert_text((140, y), ":", fontsize=9)
        p.insert_text((150, y), v, fontsize=9)
        y += 14
    y += 20
    for name, method, val in [("HDL CHOLESTEROL - DIRECT", "PHOTOMETRY", "44.2"), ("EOSINOPHILS", "FLOW CYTOMETRY", "4.0"),
                              ("25-OH VITAMIN D (TOTAL)", "C.L.I.A", "31.0")]:
        for x, s in ((40, name), (250, method), (360, val)):
            p.insert_text((x, y), s, fontsize=9)
        y += 15
    p.insert_text((40, y + 20), "Dr. Meena Sundar, MD Pathology", fontsize=9)
    return doc.tobytes()


def test_lab_report_pdf(vault):
    out, rep = mask_file(_lab_pdf(), "Lab_Report.pdf", vault, Settings())
    text = handler_for("x.pdf").all_text(out)
    assert rep["leak_check"]["passed"]
    for gone in ("ARUN", "PRAKASH", "LAKE VIEW", "VELACHERY", "9876543210", "600042", "Meena", "Sundar"):
        assert gone not in text
    for kept in ("HDL CHOLESTEROL - DIRECT", "EOSINOPHILS", "25-OH VITAMIN D (TOTAL)", "PHOTOMETRY", "44.2", "MD Pathology"):
        assert kept in text


def test_label_and_value_in_separate_table_cells(vault):
    from docx import Document
    d = Document()
    t = d.add_table(rows=3, cols=2)
    for r, (k, v) in enumerate([("Patient Name", "Arun Prakash"), ("Address", "12 Lake View Street, Velachery"),
                                ("Test", "Serum Creatinine")]):
        t.cell(r, 0).text, t.cell(r, 1).text = k, v
    buf = io.BytesIO()
    d.save(buf)
    out, rep = mask_file(buf.getvalue(), "report.docx", vault, Settings())
    text = handler_for("x.docx").extract_text(out)
    assert rep["leak_check"]["passed"]
    assert "Arun" not in text and "Lake View" not in text and "Velachery" not in text
    assert "Serum Creatinine" in text and "Patient Name" in text and "Address" in text


def test_names_glued_to_punctuation_are_placed_on_the_pdf(vault):
    import fitz
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((40, 60), "Patient Name : ARUN PRAKASH(38Y/M)", fontsize=12)
    p.insert_text((40, 90), "Referred by Dr. Meena Sundar:- SELF", fontsize=9)
    p.insert_text((40, 120), "HOMA-IR SCRE Creatinine Enzymatic Method TOTAL 0.9", fontsize=9)
    out, rep = mask_file(doc.tobytes(), "report.pdf", vault, Settings())
    text = handler_for("x.pdf").all_text(out)
    assert rep["leak_check"]["passed"] and not rep["warnings"]
    assert "ARUN" not in text and "Meena" not in text and "(38Y/M)" in text
    assert "SCRE Creatinine Enzymatic Method" in text


@pytest.mark.parametrize("text", ["SCRE Creatinine Enzymatic Method", "Homeostatic Model Assessment for Insulin Resistance",
                                  "Beta Thalassemia Trait", "RDW SD", "Tests Outside Reference Range"])
def test_package_report_terms(text):
    assert is_lab_term(text)


@pytest.mark.parametrize("text", ["RAVI KUMAR", "RAVI", "Arun Prakash"])
def test_capital_names_alone_are_not_codes(text):
    assert not is_lab_term(text)


@pytest.mark.parametrize("text,lab", [("IDA", True), ("BTT", True), ("RDWI", True), ("HF & EI", True), ("Ida", False),
                                      ("Ida Thomas", False)])
def test_short_codes_only_in_capitals(text, lab):
    assert is_lab_term(text) is lab
