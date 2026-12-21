"""Names with no label or title: a resume's title line, and the person's name in the file name. All names are made up."""

import io
import os

import pytest
from cryptography.fernet import Fernet

os.environ["PII_MASKER_KEYSTORE"] = "file"

from pii_masker.detect import Settings  # noqa: E402
from pii_masker.detect.names import confirmed_hints, file_name_hints, hint_spans, title_name  # noqa: E402
from pii_masker.formats import handler_for  # noqa: E402
from pii_masker.pipeline import mask_file  # noqa: E402
from pii_masker.vault import Vault  # noqa: E402


@pytest.fixture()
def vault(tmp_path):
    return Vault(tmp_path / "v.bin", Fernet.generate_key())


def _docx(lines):
    from docx import Document

    d = Document()
    for line in lines:
        d.add_paragraph(line)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


RESUME = ["Kavya Raghunathan", "Senior Financial Analyst", "PROFILE",
          "Financial analyst with 6 years of experience in budgeting and reporting.",
          "Kavya led the move to automated dashboards.", "EXPERIENCE", "Senior Financial Analyst, Coimbatore"]


@pytest.mark.parametrize("line", ["Kavya Raghunathan", "KAVYA RAGHUNATHAN", "K. Ravi Kumar", "Tharani Selvakumar Iyer"])
def test_title_line_names(line):
    assert title_name(line) == (0, len(line))


@pytest.mark.parametrize("line", ["Senior Financial Analyst", "Work Experience", "PROFILE", "Annual Report", "New Delhi Branch",
                                  "Sales Summary 2024", "Thank You", "Curriculum Vitae", "Coimbatore Plant",
                                  "Financial analyst with 6 years of experience", "K. R."])
def test_title_line_non_names(line):
    assert title_name(line) is None


def test_file_name_hints():
    assert file_name_hints("Sample_Resume_Kavya_Raghunathan.docx") == ["Kavya", "Raghunathan"]
    assert file_name_hints("CV-KavyaRaghunathan-final.pdf") == ["Kavya", "Raghunathan"]
    assert file_name_hints("Resume_Kavya_Raghunathan_masked_a1bf658d9fc2.docx") == ["Kavya", "Raghunathan"]
    assert file_name_hints("Sales_Report_Chennai.xlsx") == []  # not a file about one person
    assert file_name_hints("Offer_Letter_Chennai_Office.docx") == []
    t = "Kavya Raghunathan joined in 2019. kavya is a word here; KAVYA signed."
    assert [t[s:e] for s, e in hint_spans(t, ["Kavya", "Raghunathan"])] == ["Kavya Raghunathan", "KAVYA"]


def test_resume_title_name_is_masked_everywhere(vault):
    out, rep = mask_file(_docx(RESUME), "Sample_Resume_Kavya_Raghunathan.docx", vault, Settings())
    text = handler_for("x.docx").all_text(out)
    assert "Kavya" not in text and "Raghunathan" not in text, text
    assert rep["leak_check"]["passed"]
    # headings and roles stay
    assert "Senior Financial Analyst" in text and "PROFILE" in text and "Coimbatore" in text


def test_title_name_masked_without_a_telling_file_name(vault):
    out, rep = mask_file(_docx(RESUME), "document.docx", vault, Settings())
    text = handler_for("x.docx").all_text(out)
    assert "Kavya Raghunathan" not in text and rep["leak_check"]["passed"]


def test_name_from_file_name_in_body_text(vault):
    doc = _docx(["Curriculum Vitae", "Objective", "Raghunathan Kavya is looking for a finance role.", "Contact: Kavya"])
    out, rep = mask_file(doc, "CV_Kavya_Raghunathan.docx", vault, Settings())
    text = handler_for("x.docx").all_text(out)
    assert "Kavya" not in text and "Raghunathan" not in text and rep["leak_check"]["passed"]


def test_leak_check_fails_when_the_file_names_person_is_still_named(vault):
    # a lowercase mention is not masked as a name, so the check must catch it
    doc = _docx(["Kavya Raghunathan", "Objective", "a finance role for kavya in 2025."])
    _, rep = mask_file(doc, "Resume_Kavya_Raghunathan.docx", vault, Settings())
    assert not rep["leak_check"]["passed"] and "Kavya" in rep["leak_check"]["values_found"]


def test_plain_documents_unchanged(vault):
    doc = _docx(["Quarterly Sales Report", "Revenue grew 12% in the Coimbatore plant.", "Prepared by the finance team."])
    out, rep = mask_file(doc, "Sales_Report_Q3.docx", vault, Settings())
    text = handler_for("x.docx").all_text(out)
    assert "Quarterly Sales Report" in text and rep["total"] == 0 and rep["leak_check"]["passed"]


def test_file_name_words_need_the_full_name_in_the_document():
    assert confirmed_hints(["Kavya Raghunathan", "Profile"], ["Kavya", "Raghunathan"]) == ["Kavya", "Raghunathan"]
    assert confirmed_hints(["Kavya joined in 2020."], ["Kavya", "Raghunathan"]) == []
    assert confirmed_hints(["Lotus Fabrication supplies the parts."], ["Lotus"]) == []
    assert file_name_hints("Vendor_Contract_Review.docx") == []   # everyday words are never name hints


@pytest.mark.parametrize("name,lines", [
    ("Vendor_Contract_Review.docx", ["Vendor contract review", "The vendor delivers parts each month."]),
    ("Lotus_Supply_Agreement.docx", ["Supply agreement", "Lotus Fabrication supplies the castings."]),
])
def test_ordinary_file_name_words_stay(vault, name, lines):
    out, rep = mask_file(_docx(lines), name, vault, Settings())
    text = handler_for("x.docx").all_text(out)
    assert lines[0] in text and rep["leak_check"]["passed"], text
