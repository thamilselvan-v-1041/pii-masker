"""Generate realistic SAMPLE business files with fake Indian PII (Faker en_IN, fixed seed).

    python -m tools.make_samples [--out samples] [--seed 7]

Writes:
  samples/Business_Samples.zip
      Client_Business_Report_FY24.xlsx      client details + revenue
      Resumes.zip                           2 resume PDFs
      Company_Profile_and_Liabilities.docx  company info + liabilities
  samples/ground_truth.json                 every planted PII value (for checking the masker)
All people, companies, numbers and IDs are fictitious.
"""

from __future__ import annotations

import argparse
import io
import json
import random
import zipfile
from pathlib import Path

import fitz
from docx import Document
from docx.shared import Pt
from faker import Faker
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from eval.evaluate import aadhaar, account, company, gstin, pan, phone

TRUTH: dict[str, list[str]] = {}


def note(kind: str, *values: str) -> None:
    TRUTH.setdefault(kind, []).extend(v for v in values if v)


def ifsc(r):
    return r.choice(["SBIN", "HDFC", "ICIC", "UTIB", "KKBK", "IOBA", "CNRB"]) + "0" + "".join(r.choice("0123456789") for _ in range(6))


def email_for(name: str, r) -> str:
    parts = name.lower().replace(".", "").split()
    return f"{parts[0]}.{parts[-1]}{r.randint(1, 99)}@{r.choice(['gmail.com', 'yahoo.co.in', 'outlook.com', 'rediffmail.com'])}"


# ---------------------------------------------------------------------------- sheet
def make_sheet(f: Faker, r: random.Random) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Clients"
    head = ["Client ID", "Client Name", "Contact Person", "Designation", "Mobile", "Email", "City", "GSTIN", "PAN",
            "Bank Account No", "IFSC", "FY23 Revenue (Rs)", "FY24 Revenue (Rs)", "Outstanding (Rs)", "Account Manager"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    managers = [f.name() for _ in range(3)]
    note("PER", *managers)
    cities = ["Chennai", "Bengaluru", "Mumbai", "Pune", "Hyderabad", "Coimbatore", "Kochi", "Ahmedabad", "Delhi", "Kolkata"]
    for i in range(1, 26):
        org, person = company(f, r), f.name()
        mob, mail, g, p, acc = phone(r), email_for(person, r), gstin(r), pan(r), account(r)
        fy23 = r.randint(8, 400) * 100000
        fy24 = int(fy23 * r.uniform(0.8, 1.45))
        ws.append([f"CL-{1000 + i}", org, person, r.choice(["Director", "CFO", "Purchase Head", "Proprietor", "Accounts Manager"]),
                   mob, mail, r.choice(cities), g, p, acc, ifsc(r), fy23, fy24, int(fy24 * r.uniform(0, 0.3)), r.choice(managers)])
        note("ORG", org); note("PER", person); note("PHN", mob); note("EML", mail); note("IDN", g, p); note("ACC", acc)
    n = ws.max_row
    ws.append(["", "TOTAL", "", "", "", "", "", "", "", "", "", f"=SUM(L2:L{n})", f"=SUM(M2:M{n})", f"=SUM(N2:N{n})", ""])
    for col, w in zip("ABCDEFGHIJKLMNO", [10, 32, 22, 16, 18, 30, 12, 18, 12, 18, 13, 16, 16, 16, 20]):
        ws.column_dimensions[col].width = w

    s = wb.create_sheet("Summary")
    s.append(["Metric", "Value"])
    s.append(["Total clients", f"=COUNTA(Clients!A2:A{n})"])
    s.append(["FY23 revenue", f"=Clients!L{n + 1}"])
    s.append(["FY24 revenue", f"=Clients!M{n + 1}"])
    s.append(["YoY growth %", "=ROUND((B4-B3)/B3*100,2)"])
    s.append(["Total outstanding", f"=Clients!N{n + 1}"])

    notes = wb.create_sheet("Notes")
    top, cfo = f.name(), f.name()
    cfo_mob = phone(r)
    note("PER", top, cfo); note("PHN", cfo_mob)
    notes["A1"] = (f"Prepared by {top} for the FY24 board review. Queries to the CFO, {cfo}, on {cfo_mob}. "
                   "Outstanding above Rs 10 lakh to be followed up before 31 March.")
    notes.column_dimensions["A"].width = 120
    wb.properties.creator = top
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


# ---------------------------------------------------------------------------- resumes
def resume_pdf(f: Faker, r: random.Random, role: str, skills: str) -> tuple[str, bytes]:
    name = f.name()
    mob, mail = phone(r), email_for(name, r)
    dob = f.date_of_birth(minimum_age=24, maximum_age=40).strftime("%d/%m/%Y")
    addr = f"{r.randint(1, 250)}, {f.street_name()}, {r.choice(['Anna Nagar', 'Indiranagar', 'Andheri East', 'Kothrud', 'Madhapur'])}, " \
           f"{r.choice(['Chennai', 'Bengaluru', 'Mumbai', 'Pune', 'Hyderabad'])} - {r.randint(400001, 600120)}"
    slug = name.lower().replace(" ", "-").replace(".", "")
    linkedin, github = f"linkedin.com/in/{slug}-{r.randint(10, 99)}", f"github.com/{slug.replace('-', '')}"
    adh, pn = aadhaar(r), pan(r)
    emp = [company(f, r) for _ in range(2)]
    ref_name, ref_mob = f.name(), phone(r)
    note("PER", name, ref_name); note("PHN", mob, ref_mob); note("EML", mail); note("DOB", dob); note("ADR", addr)
    note("URL", linkedin, github); note("IDN", adh, pn); note("ORG", *emp)

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 60

    def line(text, size=10.5, bold=False, gap=6):
        nonlocal y
        font = "hebo" if bold else "helv"
        rect = fitz.Rect(56, y, 540, y + 400)
        left = page.insert_textbox(rect, text, fontsize=size, fontname=font)
        used = 400 - left if left >= 0 else 400
        y += used + gap

    line(name, 20, True, 2)
    line(role, 12, False, 8)
    line(f"Mobile: {mob}   |   Email: {mail}")
    line(f"Address: {addr}")
    line(f"LinkedIn: {linkedin}   |   GitHub: {github}")
    line(f"Date of Birth: {dob}   |   PAN: {pn}   |   Aadhaar: {adh}", gap=14)
    line("PROFESSIONAL SUMMARY", 12, True)
    line(f"{r.randint(4, 12)} years of experience in {role.lower()}. Delivered projects that cut monthly reporting time by "
         f"{r.randint(20, 60)}% and grew client revenue by Rs {r.randint(2, 30)} Cr.", gap=14)
    line("EXPERIENCE", 12, True)
    line(f"{emp[0]}  -  Senior {role}  (2020 - Present)", bold=True, gap=2)
    line("- Led a team of 6; owned quarterly forecasting and variance analysis.\n- Built dashboards used by the leadership team.")
    line(f"{emp[1]}  -  {role}  (2016 - 2020)", bold=True, gap=2)
    line("- Managed month-end close for 40+ client accounts.\n- Automated reconciliations, saving 30 hours a month.", gap=14)
    line("EDUCATION", 12, True)
    line(f"{r.choice(['B.Com', 'B.Tech', 'BBA'])}, {r.choice(['Anna University', 'University of Mumbai', 'Osmania University'])}, "
         f"{r.randint(2008, 2016)}  -  {r.randint(68, 92)}%", gap=14)
    line("SKILLS", 12, True)
    line(skills, gap=14)
    line("REFERENCES", 12, True)
    line(f"{ref_name}, Manager at {emp[0]}  -  {ref_mob}")
    doc.set_metadata({"author": name, "title": f"Resume - {name}"})
    return name, doc.tobytes()


def make_resumes(f: Faker, r: random.Random) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for role, skills in [("Financial Analyst", "Excel, Power BI, SQL, Tally ERP, IND-AS, financial modelling"),
                             ("Data Engineer", "Python, Spark, Airflow, PostgreSQL, AWS, dbt")]:
            name, pdf = resume_pdf(f, r, role, skills)
            z.writestr(f"Resume_{name.replace(' ', '_').replace('.', '')}.pdf", pdf)
    return out.getvalue()


# ---------------------------------------------------------------------------- company docx
def make_docx(f: Faker, r: random.Random) -> bytes:
    org = company(f, r)
    cin = f"U{r.randint(10000, 99999)}TN{r.randint(2005, 2018)}PTC{r.randint(100000, 999999)}"
    g, p = gstin(r), pan(r)
    addr = f"No. {r.randint(1, 120)}, {f.street_name()}, Guindy Industrial Estate, Chennai - 6000{r.randint(10, 99)}"
    directors = [(f.name(), str(r.randint(10000000, 99999999)), phone(r)) for _ in range(3)]
    cs_name, cs_mail = f.name(), None
    cs_mail = email_for(cs_name, r)
    note("ORG", org); note("IDN", cin, g, p); note("ADR", addr); note("PER", cs_name); note("EML", cs_mail)

    d = Document()
    d.styles["Normal"].font.size = Pt(10.5)
    d.add_heading(f"{org} - Company Profile and Statement of Liabilities", 1)
    d.add_paragraph("Financial year ending 31 March 2024. Confidential.")
    d.add_heading("1. Company information", 2)
    t = d.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for k, v in [("Company name", org), ("CIN", cin), ("GSTIN", g), ("PAN", p), ("Registered office", addr),
                 ("Company Secretary", cs_name), ("Email", cs_mail), ("Incorporated", "2011"), ("Employees", str(r.randint(80, 600))),
                 ("FY24 turnover", f"Rs {r.randint(40, 300)} Cr")]:
        row = t.add_row().cells
        row[0].text, row[1].text = k, v
    d.add_heading("2. Board of directors", 2)
    t = d.add_table(rows=1, cols=4)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ["Name", "DIN", "Designation", "Mobile"]):
        c.text = h
    for (n, din, mob), des in zip(directors, ["Managing Director", "Whole-time Director", "Independent Director"]):
        row = t.add_row().cells
        row[0].text, row[1].text, row[2].text, row[3].text = n, din, des, mob
        note("PER", n); note("IDN", din); note("PHN", mob)

    d.add_heading("3. Secured and unsecured liabilities", 2)
    t = d.add_table(rows=1, cols=6)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ["Lender", "Loan account no", "Facility", "Outstanding (Rs Cr)", "Rate", "Personal guarantor"]):
        c.text = h
    total = 0.0
    for lender, fac in [("State Bank of India", "Term loan"), ("HDFC Bank", "Cash credit"), ("ICICI Bank", "Equipment loan"),
                        ("Bajaj Finance", "Unsecured business loan")]:
        acc, amt, gtr = account(r), round(r.uniform(2, 45), 2), directors[r.randrange(3)][0]
        total += amt
        row = t.add_row().cells
        for c, v in zip(row, [lender, acc, fac, f"{amt:.2f}", f"{r.uniform(8.5, 14):.2f}%", gtr]):
            c.text = v
        note("ACC", acc)
    row = t.add_row().cells
    row[0].text, row[3].text = "Total", f"{total:.2f}"

    creditor, cmob = company(f, r), phone(r)
    note("ORG", creditor); note("PHN", cmob)
    d.add_heading("4. Contingent liabilities", 2)
    d.add_paragraph(f"a) Bank guarantee of Rs 3.5 Cr issued in favour of {creditor}, valid until December 2025.")
    d.add_paragraph(f"b) A claim of Rs 1.2 Cr by a former distributor is pending before the Madras High Court. "
                    f"{directors[0][0]} has been authorised to represent the company.")
    d.add_paragraph("c) Disputed GST demand of Rs 46 lakh for FY21 under appeal.")
    d.add_heading("5. Contact", 2)
    d.add_paragraph(f"For queries contact {cs_name} ({cs_mail}) or the trade creditor desk at {cmob}.")
    d.core_properties.author = cs_name
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="samples")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    f = Faker("en_IN")
    Faker.seed(a.seed)
    r = random.Random(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    files = {"Client_Business_Report_FY24.xlsx": make_sheet(f, r), "Resumes.zip": make_resumes(f, r),
             "Company_Profile_and_Liabilities.docx": make_docx(f, r)}
    with zipfile.ZipFile(out / "Business_Samples.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    truth = {k: sorted(set(v)) for k, v in TRUTH.items()}
    (out / "ground_truth.json").write_text(json.dumps(truth, indent=2, ensure_ascii=False))
    print(out / "Business_Samples.zip", {k: len(v) for k, v in truth.items()})


if __name__ == "__main__":
    main()
