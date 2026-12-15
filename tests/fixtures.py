"""Builds sample business files (with known PII) in every supported format."""

from __future__ import annotations

import io
import json

PII = {
    "people": ["Ravi Kumar", "Priya Sharma", "Arjun Mehta", "Lakshmi Narayanan"],
    "orgs": ["Sri Lakshmi Traders Pvt Ltd", "Kaveri Textiles Ltd", "Bharat Steel Industries"],
    "emails": ["ravi.kumar@gmail.com", "priya.s@kaveritex.in", "arjun.mehta@yahoo.co.in"],
    "phones": ["9876543210", "+91 98450 12345", "8123456780"],
    "pan": "ABCPK1234F",
    "aadhaar": "2345 6789 0124",
    "gstin": "33ABCPK1234F1ZC",
}

ROWS = [
    ("Ravi Kumar", "Sri Lakshmi Traders Pvt Ltd", "ravi.kumar@gmail.com", 9876543210, "South", 42000000),
    ("Priya Sharma", "Kaveri Textiles Ltd", "priya.s@kaveritex.in", "+91 98450 12345", "West", 31500000),
    ("Arjun Mehta", "Bharat Steel Industries", "arjun.mehta@yahoo.co.in", 8123456780, "North", 27800000),
]
HEADERS = ("Contact Name", "Customer", "Email", "Mobile", "Region", "FY24 Revenue")

PARA = ("Dear Mr. Ravi Kumar, thank you for your order. Sri Lakshmi Traders Pvt Ltd has been our top customer. "
        "Please call Priya Sharma on 9876543210 or write to ravi.kumar@gmail.com. PAN ABCPK1234F, "
        "Aadhaar 2345 6789 0124, GSTIN 33ABCPK1234F1ZC. Revenue grew 12% to Rs 4.2 Cr.")


def make_xlsx() -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.comments import Comment

    wb = Workbook()
    ws = wb.active
    ws.title = "Customers"
    ws.append(HEADERS)
    for r in ROWS:
        ws.append(r)
    ws.append(("Total", "", "", "", "", "=SUM(F2:F4)"))
    ws["A2"].comment = Comment("Key account. Call Ravi Kumar before Friday.", "Arjun Mehta")
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=6, min_row=1, max_row=4), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=2, min_row=2, max_row=4))
    ws.add_chart(ch, "H2")
    ws2 = wb.create_sheet("Notes")
    ws2["A1"] = PARA
    wb.properties.creator = "Priya Sharma"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def make_docx() -> bytes:
    from docx import Document

    d = Document()
    d.core_properties.author = "Arjun Mehta"
    d.add_heading("Customer review", 1)
    p = d.add_paragraph()
    # name split across runs with different formatting
    p.add_run("Account owner: Mr. ")
    r = p.add_run("Ravi ")
    r.bold = True
    p.add_run("Kumar")
    p.add_run(" handles the account.")
    d.add_paragraph(PARA)
    t = d.add_table(rows=1, cols=3)
    for i, h in enumerate(("Name", "Phone", "Revenue")):
        t.rows[0].cells[i].text = h
    for name, _, _, phone, _, rev in ROWS:
        row = t.add_row().cells
        row[0].text, row[1].text, row[2].text = name, str(phone), str(rev)
    d.sections[0].header.paragraphs[0].text = "Confidential - prepared for Kaveri Textiles Ltd"
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def make_pptx() -> bytes:
    from pptx import Presentation

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Top customer: Sri Lakshmi Traders Pvt Ltd"
    s.placeholders[1].text = "Owner: Ravi Kumar (ravi.kumar@gmail.com)\nBackup: Priya Sharma, 9876543210"
    s.notes_slide.notes_text_frame.text = "Mention Arjun Mehta's escalation."
    b = io.BytesIO()
    prs.save(b)
    return b.getvalue()


def make_pdf() -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in ["Customer statement", "Customer: Sri Lakshmi Traders Pvt Ltd", "Contact: Mr. Ravi Kumar",
                 "Email: ravi.kumar@gmail.com   Mobile: 9876543210", "PAN: ABCPK1234F", "Outstanding: Rs 1,25,000",
                 "Relationship manager: Priya Sharma"]:
        page.insert_text((72, y), line, fontsize=11)
        y += 20
    doc.set_metadata({"author": "Arjun Mehta", "title": "Statement for Ravi Kumar"})
    return doc.tobytes()


def make_csv() -> bytes:
    lines = [",".join(HEADERS)]
    for r in ROWS:
        lines.append(",".join(f'"{x}"' if isinstance(x, str) and "," in x else str(x) for x in r))
    return ("\n".join(lines) + "\n").encode()


def make_json() -> bytes:
    data = {"customers": [{"name": r[0], "company": r[1], "email": r[2], "mobile": r[3], "revenue": r[5]} for r in ROWS],
            "note": PARA}
    return json.dumps(data, indent=2).encode()


def make_txt() -> bytes:
    return (PARA + "\n\nRegards,\nArjun Mehta\n").encode()


ALL = {
    "sample.xlsx": make_xlsx,
    "sample.docx": make_docx,
    "sample.pptx": make_pptx,
    "sample.pdf": make_pdf,
    "sample.csv": make_csv,
    "sample.json": make_json,
    "sample.txt": make_txt,
}

MUST_HIDE = (PII["people"][:3] + PII["orgs"] + PII["emails"] + ["9876543210", "98450 12345", "8123456780", PII["pan"],
             PII["aadhaar"], PII["gstin"]])
