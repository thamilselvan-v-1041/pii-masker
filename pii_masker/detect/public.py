"""Public institutions and common products: not customer PII, kept so the AI can analyse them.

Only applied to *detected* entities (NER / rules). Values forced by a column header (e.g. a "Client Name"
column) or by the project's always-mask list are still masked.
"""

import re

PUBLIC_ORGS = {
    # banks & NBFCs
    "state bank of india", "sbi", "hdfc bank", "hdfc", "icici bank", "icici", "axis bank", "kotak mahindra bank", "kotak",
    "punjab national bank", "pnb", "bank of baroda", "canara bank", "union bank of india", "indian bank", "indian overseas bank",
    "bank of india", "central bank of india", "uco bank", "idbi bank", "yes bank", "indusind bank", "federal bank",
    "south indian bank", "karur vysya bank", "city union bank", "tamilnad mercantile bank", "rbl bank", "bandhan bank",
    "idfc first bank", "au small finance bank", "bajaj finance", "bajaj finserv", "tata capital", "mahindra finance",
    "shriram finance", "muthoot finance", "manappuram finance", "lic", "life insurance corporation of india", "sidbi",
    "nabard", "exim bank", "standard chartered", "hsbc", "citibank", "dbs bank", "deutsche bank",
    # regulators / government
    "reserve bank of india", "securities and exchange board of india", "ministry of corporate affairs",
    "income tax department", "gst council", "cbic", "cbdt", "nclt", "nclat", "epfo", "esic", "government of india",
    "government of tamil nadu", "registrar of companies", "national stock exchange", "bombay stock exchange",
    # universities / institutes
    "anna university", "university of mumbai", "osmania university", "university of delhi", "delhi university",
    "jawaharlal nehru university", "bits pilani", "vit", "srm university", "amity university", "christ university",
    "manipal university", "iit madras", "iit bombay", "iit delhi", "iit kanpur", "iit kharagpur", "iim ahmedabad",
    "iim bangalore", "iim calcutta", "icai", "icsi", "icwai",
    # common software / products / platforms
    "power bi", "tableau", "tally", "tally erp", "tally prime", "sap", "oracle", "microsoft", "excel", "google", "aws",
    "amazon web services", "azure", "microsoft azure", "gcp", "google cloud", "salesforce", "zoho", "spark", "apache spark",
    "airflow", "apache airflow", "postgresql", "mysql", "mongodb", "snowflake", "databricks", "dbt", "python", "java",
    "kubernetes", "docker", "jira", "github", "gitlab", "slack", "linkedin", "quickbooks", "ind-as", "ind as", "ifrs",
}

# Software brands. "<Brand> <product words>" (e.g. "Zoho Cliq", "Microsoft Teams", "Google Meet") is a product.
BRANDS = {"zoho", "microsoft", "ms", "google", "apple", "adobe", "atlassian", "salesforce", "oracle", "sap", "ibm", "aws",
          "amazon", "meta", "cisco", "freshworks", "tally", "manageengine", "site24x7", "dropbox", "slack", "zoom"}
# Product names and product words. Words that are also common first names ("Zia", "Vani") are NOT listed alone:
# they only count after a brand ("Zoho Zia"), so a person called Zia is still masked.
PRODUCT_WORDS = {
    # Zoho
    "workplace", "cliq", "show", "writer", "sheet", "sheets", "mail", "workdrive", "connect", "creator", "desk", "crm",
    "books", "invoice", "expense", "people", "recruit", "projects", "sprints", "analytics", "survey", "forms", "sign",
    "meeting", "meetings", "webinar", "notebook", "lens", "assist", "bookings", "bigin", "catalyst", "flow", "learn",
    "vault", "social", "campaigns", "marketing", "commerce", "inventory", "billing", "payroll", "checkout", "sites",
    "pagesense", "salesiq", "salesinbox", "backstage", "thrive", "apptics", "ulaa", "arattai", "one", "office", "suite",
    "tables", "planner", "calendar", "contacts", "notes", "tasks", "docs", "drive", "transmail", "zeptomail", "orchestly",
    "qengine", "workerly", "shifts", "lens", "routeiq", "fsm", "tools", "apps", "app", "ai", "agent", "agents", "studio",
    "zia", "vani", "trident", "workflow", "workflows", "secure", "pass", "directory", "mdm", "intelligence",
    # Microsoft / Google / others
    "teams", "outlook", "sharepoint", "onedrive", "word", "powerpoint", "excel", "onenote", "copilot", "365", "dynamics",
    "power", "automate", "apps", "bi", "gmail", "meet", "chat", "workspace", "keep", "gemini", "classroom", "slides",
    "acrobat", "photoshop", "illustrator", "express", "confluence", "jira", "trello", "bitbucket", "webex", "whatsapp",
    "business", "enterprise", "cloud", "platform", "portal", "plus", "pro", "premium", "standard", "lite", "x",
}
# Product names that are safe on their own: distinctive words, not people's names.
PRODUCTS = {
    "cliq", "workdrive", "zoho cliq", "zoho show", "zoho writer", "zoho sheet", "zoho mail", "zoho connect", "zoho creator",
    "zoho workplace", "zoho one", "zoho zia", "zoho vani", "zoho desk", "zoho crm", "zoho books", "zoho people",
    "zoho analytics", "zoho survey", "zoho forms", "zoho sign", "zoho meeting", "zoho projects", "zoho catalyst",
    "salesiq", "pagesense", "zeptomail", "transmail", "bigin", "ulaa", "arattai", "apptics", "orchestly", "workerly",
    "microsoft teams", "ms teams", "teams", "outlook", "sharepoint", "onedrive", "powerpoint", "onenote", "copilot",
    "microsoft 365", "office 365", "google meet", "google drive", "google docs", "google sheets", "google workspace",
    "gmail", "whatsapp", "webex", "zoom", "trello", "confluence", "notion", "asana", "dropbox", "telegram", "signal",
    # ordinary English words that are also product names ("Live Edit in Show"): never people's names
    "show", "writer", "sheet", "sheets", "mail", "connect", "creator", "desk", "workplace", "tools", "apps", "forms",
    "survey", "surveys", "analytics", "projects", "sprints", "meeting", "notebook", "bookings", "catalyst", "tables",
    "docs", "drive", "townhall", "workflows",
}


def is_product(text: str) -> bool:
    words = [w.strip(" .,;:()'\u2019").casefold() for w in text.split()]
    words = [w[:-2] if w.endswith(("'s", "\u2019s")) else w for w in words if w]
    if not words:
        return False
    if " ".join(words) in PRODUCTS or (len(words) == 1 and words[0] in BRANDS):
        return True
    return len(words) >= 2 and words[0] in BRANDS and all(w in PRODUCT_WORDS for w in words[1:])


_PUBLIC_RE = re.compile(
    r"(?i)^(?:the\s+)?(?:[A-Z][\w.&'-]*\s+){0,5}(?:"
    r"bank(?:\s+of\s+[A-Z][\w]+)?|high\s+court(?:\s+of\s+[\w ]+)?|supreme\s+court(?:\s+of\s+india)?|district\s+court|"
    r"tribunal|university|ministry\s+of\s+[\w ]+|department\s+of\s+[\w ]+|municipal\s+corporation|"
    r"institute\s+of\s+technology|institute\s+of\s+management|police|stock\s+exchange|commission)$"
)
# also "Madras High Court", "Reserve Bank of India", "National Company Law Tribunal"
_MONEY_RE = re.compile(r"(?i)(?:\b(?:rs|inr|usd)\.?|₹|\$)\s*[0-9]|^[\d.,]+\s*(?:cr|crore|crores|lakh|lakhs|mn|bn|k)$")


def is_public(text: str) -> bool:
    s = " ".join(text.split()).strip(" .,;:()")
    return s.casefold() in PUBLIC_ORGS or bool(_PUBLIC_RE.match(s)) or is_product(s)


def is_money(text: str) -> bool:
    return bool(_MONEY_RE.search(text.strip()))


# Job titles, degrees and skills are not identities. "Senior Financial Analyst", "BBA", "SQL".
ROLE_NOUNS = {
    "analyst", "engineer", "developer", "manager", "consultant", "director", "officer", "executive", "lead", "head",
    "intern", "trainee", "architect", "accountant", "specialist", "designer", "administrator", "scientist", "associate",
    "assistant", "coordinator", "supervisor", "technician", "programmer", "tester", "auditor", "controller", "secretary",
    "president", "chairman", "chairperson", "founder", "partner", "advisor", "adviser", "representative", "agent",
    "clerk", "operator", "strategist", "researcher", "lecturer", "professor", "teacher", "trainer", "recruiter", "owner",
    "proprietor", "cfo", "ceo", "coo", "cto", "cio", "vp", "avp", "svp", "gm", "agm", "dgm", "hod",
}
DEGREES_SKILLS = {
    "bba", "b.b.a", "bcom", "b.com", "mcom", "m.com", "mba", "bca", "mca", "btech", "b.tech", "mtech", "m.tech", "be", "b.e",
    "me", "m.e", "bsc", "b.sc", "msc", "m.sc", "ba", "b.a", "ma", "m.a", "phd", "ph.d", "ca", "cfa", "cpa", "acca", "cma",
    "pgdm", "llb", "ll.b", "sql", "etl", "bi", "erp", "crm", "api", "ml", "ai", "nlp", "kpi", "mis", "gst", "tds", "excel",
    "html", "css", "javascript", "react", "node", "pandas", "numpy", "sap fico", "sap mm", "ms office", "vba", "r", "sas", "spss",
}


def is_role_or_skill(text: str) -> bool:
    s = " ".join(text.split()).strip(" .,;:()")
    low = s.casefold()
    if low in DEGREES_SKILLS or low.replace(".", "") in DEGREES_SKILLS:
        return True
    if "," in low:  # "Ravi Kumar, Manager" still contains a name
        return False
    words = low.split()
    return bool(words) and words[-1] in ROLE_NOUNS
