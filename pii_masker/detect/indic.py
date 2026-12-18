"""Tamil and Hindi rules: labels ("பெயர்:", "नाम:"), titles ("திரு.", "श्री"), company words ("பிரைவேட் லிமிடெட்",
"प्राइवेट लिमिटेड"), street addresses, and Tamil/Hindi names after English labels and titles ("Name: கவியா ரகுநாதன்").

The English name model cannot read these scripts, so names here are found from these cues. A name in running text with
no cue ("கவியா நேற்று அழைத்தார்") is not found: add it to the project's always-mask list.
"""

from __future__ import annotations

import re

# letters and vowel signs of the Indian scripts, plus the joiners used inside words (not the danda "।" or digits)
_L = r"ऀ-ॣॱ-ॿঀ-৥ৰ-੥ੰ-૥૰-୥୰-௥௰-౥" \
     r"౰-೥೰-൥൰-෿‌‍"
INDIC_RE = re.compile(f"[{_L}]")
_W = f"[{_L}]+"
_NOT_L = rf"(?<![{_L}A-Za-z])"
_END = rf"(?![{_L}A-Za-z])"

# label -> type. Longer labels first, so "வாடிக்கையாளர் பெயர்" wins over "பெயர்".
LABELS: dict[str, str] = {
    # Tamil
    "பெயர்": "PER", "முழு பெயர்": "PER", "வாடிக்கையாளர் பெயர்": "PER", "வாடிக்கையாளர்": "PER", "தந்தை பெயர்": "PER",
    "தாய் பெயர்": "PER", "கணவர் பெயர்": "PER", "மனைவி பெயர்": "PER", "வேட்பாளர் பெயர்": "PER", "ஊழியர் பெயர்": "PER",
    "நாமினி": "PER", "பாதுகாவலர்": "PER", "விண்ணப்பதாரர்": "PER", "உரிமையாளர்": "PER", "தொடர்பு நபர்": "PER",
    "நிறுவனம்": "ORG", "நிறுவனத்தின் பெயர்": "ORG", "நிறுவன பெயர்": "ORG", "கம்பெனி": "ORG",
    "முகவரி": "ADR", "நிரந்தர முகவரி": "ADR", "தற்போதைய முகவரி": "ADR", "அலுவலக முகவரி": "ADR", "வீட்டு முகவரி": "ADR",
    "கைபேசி": "PHN", "கைபேசி எண்": "PHN", "அலைபேசி": "PHN", "அலைபேசி எண்": "PHN", "தொலைபேசி": "PHN",
    "தொலைபேசி எண்": "PHN", "தொடர்பு எண்": "PHN", "மின்னஞ்சல்": "EML",
    "வங்கி கணக்கு எண்": "ACC", "கணக்கு எண்": "ACC", "வங்கி கணக்கு": "ACC",
    "பிறந்த தேதி": "DOB", "பிறந்த நாள்": "DOB", "ஆதார் எண்": "IDN", "ஆதார்": "IDN", "பான் எண்": "IDN",
    "வாடிக்கையாளர் எண்": "IDN", "ஊழியர் எண்": "IDN", "பணியாளர் எண்": "IDN", "கடவுச்சீட்டு எண்": "IDN",
    "வாக்காளர் அட்டை எண்": "IDN", "ஓட்டுநர் உரிமம் எண்": "IDN",
    # Hindi
    "नाम": "PER", "पूरा नाम": "PER", "ग्राहक का नाम": "PER", "ग्राहक": "PER", "पिता का नाम": "PER", "माता का नाम": "PER",
    "पति का नाम": "PER", "पत्नी का नाम": "PER", "आवेदक": "PER", "आवेदक का नाम": "PER", "कर्मचारी का नाम": "PER",
    "नामांकित": "PER", "अभिभावक": "PER", "मालिक": "PER", "संपर्क व्यक्ति": "PER", "खाताधारक": "PER",
    "कंपनी": "ORG", "कंपनी का नाम": "ORG", "फर्म": "ORG", "फर्म का नाम": "ORG", "संस्था": "ORG", "संस्था का नाम": "ORG",
    "पता": "ADR", "स्थायी पता": "ADR", "वर्तमान पता": "ADR", "कार्यालय का पता": "ADR", "घर का पता": "ADR",
    "मोबाइल": "PHN", "मोबाइल नंबर": "PHN", "मोबाइल नं": "PHN", "फ़ोन": "PHN", "फोन": "PHN", "फ़ोन नंबर": "PHN",
    "फोन नंबर": "PHN", "दूरभाष": "PHN", "संपर्क नंबर": "PHN", "ईमेल": "EML", "ई-मेल": "EML",
    "खाता संख्या": "ACC", "खाता नंबर": "ACC", "खाता सं": "ACC", "बैंक खाता": "ACC", "बैंक खाता संख्या": "ACC",
    "जन्म तिथि": "DOB", "जन्मतिथि": "DOB", "जन्म की तारीख": "DOB", "आधार": "IDN", "आधार संख्या": "IDN",
    "आधार नंबर": "IDN", "पैन": "IDN", "पैन नंबर": "IDN", "पैन संख्या": "IDN", "ग्राहक आईडी": "IDN",
    "कर्मचारी आईडी": "IDN", "पासपोर्ट नंबर": "IDN", "मतदाता पहचान पत्र": "IDN",
}
# ---- combinations: "<role>", "<role> பெயர்" / "<role> का नाम"; "<id kind> எண்" / "<id kind> नंबर|संख्या|नं.|क्रमांक"
_TA_ROLES = ["வாடிக்கையாளர்", "நுகர்வோர்", "ஊழியர்", "பணியாளர்", "தொழிலாளர்", "மாணவர்", "மாணவி", "நோயாளி",
             "விண்ணப்பதாரர்", "வேட்பாளர்", "உறுப்பினர்", "பயனாளி", "கடன்தாரர்", "வாடகைதாரர்", "உரிமையாளர்",
             "நில உரிமையாளர்", "முதலாளி", "மேலாளர்", "சாட்சி", "ஜாமீன்தாரர்", "நியமனதாரர்", "பாதுகாவலர்", "தந்தை",
             "தாய்", "கணவர்", "மனைவி", "மகன்", "மகள்", "பெற்றோர்", "குழந்தை", "தொடர்பு நபர்", "முகவர்", "விற்பனையாளர்",
             "வாங்குபவர்", "கணக்கு வைத்திருப்பவர்", "பாலிசிதாரர்", "காப்பீட்டாளர்", "குத்தகைதாரர்", "ஒப்பந்ததாரர்"]
_HI_ROLES = ["ग्राहक", "उपभोक्ता", "कर्मचारी", "कामगार", "छात्र", "छात्रा", "विद्यार्थी", "मरीज़", "मरीज", "रोगी", "आवेदक",
             "उम्मीदवार", "सदस्य", "लाभार्थी", "उधारकर्ता", "कर्जदार", "किरायेदार", "मकान मालिक", "मालिक", "नियोक्ता", "प्रबंधक",
             "गवाह", "जमानतदार", "नामिती", "नामांकित व्यक्ति", "अभिभावक", "पिता", "माता", "पति", "पत्नी", "पुत्र", "पुत्री",
             "बेटा", "बेटी", "संपर्क व्यक्ति", "एजेंट", "विक्रेता", "खरीदार", "खाताधारक", "पॉलिसीधारक", "बीमाधारक",
             "पट्टेदार", "ठेकेदार", "प्राप्तकर्ता", "प्रेषक", "हस्ताक्षरकर्ता"]
_TA_IDS = {"ஆதார்": "IDN", "பான்": "IDN", "பான் அட்டை": "IDN", "கடவுச்சீட்டு": "IDN", "பாஸ்போர்ட்": "IDN",
           "வாக்காளர் அட்டை": "IDN", "வாக்காளர் அடையாள அட்டை": "IDN", "ஓட்டுநர் உரிமம்": "IDN", "குடும்ப அட்டை": "IDN",
           "ரேஷன் அட்டை": "IDN", "வாடிக்கையாளர்": "IDN", "ஊழியர்": "IDN", "பணியாளர்": "IDN", "உறுப்பினர்": "IDN",
           "பதிவு": "IDN", "பாலிசி": "IDN", "காப்பீட்டு பாலிசி": "IDN", "ஜிஎஸ்டி": "IDN", "ஜி.எஸ்.டி": "IDN",
           "பிஎஃப்": "IDN", "யுஏஎன்": "IDN", "இஎஸ்ஐ": "IDN", "மாணவர்": "IDN", "சேர்க்கை": "IDN", "நோயாளி": "IDN",
           "வங்கி கணக்கு": "ACC", "கணக்கு": "ACC", "சேமிப்பு கணக்கு": "ACC", "கடன் கணக்கு": "ACC", "கடன்": "ACC",
           "ஐஎஃப்எஸ்சி": "ACC", "யுபிஐ": "ACC", "அட்டை": "CRD", "கிரெடிட் கார்டு": "CRD", "டெபிட் கார்டு": "CRD",
           "கைபேசி": "PHN", "அலைபேசி": "PHN", "தொலைபேசி": "PHN", "தொடர்பு": "PHN", "வாட்ஸ்அப்": "PHN",
           "கதவு": "ADR", "வீட்டு": "ADR", "மனை": "ADR", "அஞ்சல் குறியீட்டு": "ADR"}
_HI_IDS = {"आधार": "IDN", "आधार कार्ड": "IDN", "पैन": "IDN", "पैन कार्ड": "IDN", "पासपोर्ट": "IDN", "मतदाता पहचान पत्र": "IDN",
           "वोटर आईडी": "IDN", "ड्राइविंग लाइसेंस": "IDN", "राशन कार्ड": "IDN", "ग्राहक": "IDN", "कर्मचारी": "IDN",
           "सदस्य": "IDN", "सदस्यता": "IDN", "पंजीकरण": "IDN", "रजिस्ट्रेशन": "IDN", "पॉलिसी": "IDN", "बीमा पॉलिसी": "IDN",
           "जीएसटी": "IDN", "जी.एस.टी.": "IDN", "पीएफ": "IDN", "यूएएन": "IDN", "ईएसआई": "IDN", "रोल": "IDN",
           "अनुक्रमांक": "IDN", "नामांकन": "IDN", "मरीज़": "IDN", "छात्र": "IDN",
           "खाता": "ACC", "बैंक खाता": "ACC", "बचत खाता": "ACC", "ऋण खाता": "ACC", "लोन खाता": "ACC", "लोन": "ACC",
           "आईएफएससी": "ACC", "यूपीआई": "ACC", "कार्ड": "CRD", "क्रेडिट कार्ड": "CRD", "डेबिट कार्ड": "CRD",
           "मोबाइल": "PHN", "फ़ोन": "PHN", "फोन": "PHN", "टेलीफोन": "PHN", "संपर्क": "PHN", "व्हाट्सएप": "PHN",
           "मकान": "ADR", "प्लॉट": "ADR", "फ्लैट": "ADR", "पिन": "ADR"}
for _r in _TA_ROLES:
    LABELS.setdefault(_r, "PER")
    LABELS[_r + " பெயர்"] = "PER"
    LABELS[_r + "ின் பெயர்"] = "PER"
for _r in _HI_ROLES:
    LABELS.setdefault(_r, "PER")
    for _suf in (" का नाम", " के नाम", " की नाम", " नाम"):
        LABELS[_r + _suf] = "PER"
for _k, _t in _TA_IDS.items():
    for _suf in (" எண்", " எண்.", " இலக்கம்", " குறியீடு", " ஐடி"):
        LABELS.setdefault(_k + _suf, _t)
for _k, _t in _HI_IDS.items():
    for _suf in (" नंबर", " नं", " नं.", " संख्या", " सं.", " क्रमांक", " आईडी", " कोड", " का नंबर", " की संख्या"):
        LABELS.setdefault(_k + _suf, _t)
LABELS.update({
    "பெயர் மற்றும் முகவரி": "ADR", "முழுப் பெயர்": "PER", "இயற்பெயர்": "PER", "புனைப்பெயர்": "PER", "கையொப்பம்": "PER",
    "கையொப்பமிட்டவர்": "PER", "அனுப்புநர்": "PER", "பெறுநர்": "PER", "தயாரித்தவர்": "PER", "சரிபார்த்தவர்": "PER",
    "அங்கீகரித்தவர்": "PER", "த/பெ": "PER", "க/பெ": "PER", "வணிக பெயர்": "ORG", "கடை பெயர்": "ORG",
    "நிறுவனம் பெயர்": "ORG", "பணிபுரியும் நிறுவனம்": "ORG", "முதலாளி நிறுவனம்": "ORG", "விநியோகஸ்தர்": "ORG",
    "சப்ளையர்": "ORG", "முகவரி விவரம்": "ADR", "தொடர்பு முகவரி": "ADR", "அஞ்சல் முகவரி": "ADR", "வசிப்பிட முகவரி": "ADR",
    "சொந்த முகவரி": "ADR", "கடித முகவரி": "ADR", "விநியோக முகவரி": "ADR", "பில் முகவரி": "ADR", "அஞ்சல் குறியீடு": "ADR",
    "பின்கோடு": "ADR", "பின் கோடு": "ADR", "மின்னஞ்சல் முகவரி": "EML", "இமெயில்": "EML", "மொபைல்": "PHN",
    "மொபைல் எண்": "PHN", "போன்": "PHN", "போன் எண்": "PHN", "செல் எண்": "PHN", "பிறப்பு தேதி": "DOB",
    "பிறந்ததேதி": "DOB", "ஜனன தேதி": "DOB",
    "नाम व पता": "ADR", "नाम और पता": "ADR", "पूर्ण नाम": "PER", "उपनाम": "PER", "हस्ताक्षर": "PER", "प्रेषक का नाम": "PER",
    "द्वारा तैयार": "PER", "द्वारा सत्यापित": "PER", "द्वारा अनुमोदित": "PER", "पुत्र/पुत्री": "PER",
    "पुत्र/पुत्री/पत्नी": "PER", "पिता/पति का नाम": "PER", "व्यवसाय का नाम": "ORG", "दुकान का नाम": "ORG", "संगठन": "ORG",
    "संगठन का नाम": "ORG", "नियोक्ता का नाम": "ORG", "वितरक": "ORG", "आपूर्तिकर्ता": "ORG", "डीलर": "ORG",
    "पता विवरण": "ADR", "पत्राचार का पता": "ADR", "डाक पता": "ADR", "निवास का पता": "ADR", "आवासीय पता": "ADR",
    "स्थानीय पता": "ADR", "डिलीवरी पता": "ADR", "बिलिंग पता": "ADR", "पिन कोड": "ADR", "पिनकोड": "ADR", "डाक कोड": "ADR",
    "ईमेल पता": "EML", "ई-मेल पता": "EML", "ईमेल आईडी": "EML", "ई-मेल आईडी": "EML", "मोबाइल न.": "PHN", "फ़ोन न.": "PHN",
    "दूरभाष संख्या": "PHN", "जन्म दिनांक": "DOB", "जन्म तारीख": "DOB", "जन्म की तिथि": "DOB",
})
_LABEL_RE = re.compile(
    _NOT_L + "(" + "|".join(sorted(map(re.escape, LABELS), key=len, reverse=True)) + r")\s*(?:எண்\s*)?[:：=\-–]\s*")

# titles and greetings that come before a name
_TITLES = ["த/பெ", "க/பெ", "पुत्र", "पुत्री", "सुपुत्र", "सुपुत्री", "धर्मपत्नी", "पत्नी",
           "திருவாளர்", "திருநிறைச்செல்வன்", "திருநிறைச்செல்வி", "மருத்துவர்", "பேராசிரியர்", "வழக்கறிஞர்", "பொறியாளர்",
           "அன்புடைய", "அன்பிற்குரிய", "மாண்புமிகு", "प्रो", "प्रोफेसर", "वकील", "इंजीनियर", "माननीय", "श्रीमान", "मान्यवर",
           "திரு", "திருமதி", "செல்வி", "செல்வன்", "டாக்டர்", "முனைவர்", "அன்புள்ள", "மதிப்பிற்குரிய",
           "श्री", "श्रीमती", "सुश्री", "कुमारी", "डॉ", "डॉक्टर", "प्रिय", "आदरणीय", "स्व"]
_TITLE_RE = re.compile(_NOT_L + "(?:" + "|".join(sorted(map(re.escape, _TITLES), key=len, reverse=True)) + r")\.?[ \t]+")
# English labels / titles followed by a Tamil or Hindi name: "Name: கவியா ரகுநாதன்", "Mr. ராஜேஷ் குமார்"
_EN_TITLE_RE = re.compile(r"(?<![A-Za-z])(?:Mr|Mrs|Ms|Miss|Dr|Prof|Shri|Smt|Sri|Thiru|Tmt|Selvi|Kumari|Dear)\.?[ \t]+(?=[" + _L + "])")

# words that end a name: "திரு. ராஜேஷ் குமார் அவர்களுக்கு", "श्री राजेश कुमार ने"
_NAME_STOP = {"அவர்களுக்கு", "அவர்கள்", "அவர்களே", "அவர்", "அவருக்கு", "அவரது", "மற்றும்", "உடன்", "ஆகியோர்", "என்பவர்",
              "ஜி", "जी", "को", "ने", "का", "की", "के", "से", "और", "एवं", "तथा", "द्वारा", "हैं", "है", "था", "थे", "थी"}

_ORG_WORDS = ("பிரைவேட் லிமிடெட்", "பிரைவேட் லிமிடெட்", "பி லிமிடெட்", "லிமிடெட்", "டிரேடர்ஸ்", "எண்டர்பிரைசஸ்",
              "இண்டஸ்ட்ரீஸ்", "டெக்ஸ்டைல்ஸ்", "டெக்னாலஜிஸ்", "சொல்யூஷன்ஸ்", "ஏஜென்சீஸ்", "ஸ்டோர்ஸ்", "மில்ஸ்",
              "प्राइवेट लिमिटेड", "प्रा. लि.", "प्रा लि", "लिमिटेड", "लि.", "एंटरप्राइजेज", "एंटरप्राइज़ेज़", "ट्रेडर्स",
              "इंडस्ट्रीज", "टेक्नोलॉजीज", "सॉल्यूशंस", "एजेंसीज", "टेक्सटाइल्स", "स्टोर्स", "मिल्स", "एंड संस")
_ORG_RE = re.compile(rf"{_NOT_L}((?:{_W}[ \t]+){{1,5}}(?:{'|'.join(sorted(map(re.escape, set(_ORG_WORDS)), key=len, reverse=True))}))(?![{_L}])")

_STREET = ("தெரு", "சாலை", "வீதி", "நகர்", "குடியிருப்பு", "அவென்யூ", "காலனி", "மெயின் ரோடு", "ரோடு",
           "मार्ग", "रोड", "नगर", "गली", "कॉलोनी", "मोहल्ला", "विहार", "सेक्टर", "चौक", "बाजार", "बाज़ार")
_ADDR_RE = re.compile(
    rf"(?<![0-9A-Za-z{_L}])((?:[0-9]+[A-Za-z]?(?:[/\-][0-9]+[A-Za-z]?)?,?[ \t]+)(?:{_W},?[ \t]+){{0,4}}"
    rf"(?:{'|'.join(map(re.escape, _STREET))})(?![{_L}])(?:[ \t]*,[ \t]*{_W}(?:[ \t]+{_W})?){{0,3}}(?:[ \t,\-–]+[1-9][0-9]{{2}}[ \t]?[0-9]{{3}})?)")

_STOP = re.compile(r"\n|\t|\s\|\s|;|।")
# relation markers between two names: "ராஜேஷ் த/பெ முருகன்", "अनुष्का पुत्री श्री मोहन लाल"
_RELATION_RE = re.compile(rf"((?:{_W}[ \t]+){{1,3}})(?:த/பெ|க/பெ|पुत्र|पुत्री|सुपुत्र|सुपुत्री|पत्नी|धर्मपत्नी|s/o|d/o|w/o|S/o|D/o|W/o)\.?[ \t]")
# English cue words before a Tamil / Hindi name: "Our customer கவியா ரகுநாதன் called"
_EN_CUE_RE = re.compile(r"(?i)(?<![A-Za-z])(?:customer|client|candidate|employee|applicant|borrower|tenant|patient|student|"
                        r"owner|contact person|nominee|guarantor|witness|Hi|Hello|Dear|Regards|Thanks|Attn|signed by|"
                        r"approved by|prepared by|handled by|assigned to|spoke to|spoke with|met with|called)[,:]?[ \t]+(?=[" + _L + "])")


def _name_run(text: str, s: int, e: int) -> tuple[int, int] | None:
    """Up to four Tamil/Hindi words (or capitalised English words) starting at s, ending before a stop word."""
    m = re.compile(rf"[ \t]*({_W}|[A-Z][A-Za-z'\-]*)((?:[ \t]+(?:{_W}|[A-Z][A-Za-z'\-]*|[A-Z]\.)){{0,3}})").match(text, s, e)
    if not m:
        return None
    start = m.start(1)
    words = re.findall(r"\S+", text[start:m.end()])
    keep, pos, end = [], start, start
    for w in words:
        if w.rstrip(".,") in _NAME_STOP or w.rstrip(".,") in LABELS or w in _TITLES:
            break
        pos = text.index(w, pos)
        end = pos + len(w.rstrip(".,"))
        pos = end
        keep.append(w)
    return (start, end) if keep and end > start else None


def indic_spans(text: str) -> list[tuple[int, int, str, float, str]]:
    """-> (start, end, type, score, source) for Tamil/Hindi cues. Call only when the text has Tamil/Hindi letters."""
    out: list[tuple[int, int, str, float, str]] = []
    for m in _LABEL_RE.finditer(text):
        etype = LABELS[m.group(1)]
        vs = m.end()
        stop = _STOP.search(text, vs)
        ve = stop.start() if stop else len(text)
        if etype in ("PER", "ORG"):
            r = _name_run(text, vs, ve)
            if r and etype == "ORG":
                r = (r[0], min(ve, r[0] + 80))  # company names can be longer: up to the end of the line
                r = (r[0], len(text[:r[1]].rstrip(" ,.")))
            if r:
                out.append((r[0], r[1], etype, 0.9, "label"))
        elif etype == "ADR":
            v = text[vs:min(ve, vs + 160)].rstrip(" ,.")
            if len(v.strip()) >= 3:
                out.append((vs, vs + len(v), "ADR", 0.9, "label"))
        elif etype == "EML":
            continue  # the e-mail pattern finds it
        else:  # numbers and codes: phone, account, ID, date of birth
            v = re.compile(r"[+(]?[0-9A-Za-z][0-9A-Za-z ()/.\-]{2,34}").match(text, vs, ve)
            if v and re.search(r"[0-9]", v.group(0)):
                val = v.group(0).rstrip(" ./-(")
                out.append((v.start(), v.start() + len(val), etype, 0.9, "label"))
            elif etype == "DOB" and re.search(r"[0-9]", text[vs:ve]):  # "14 மார்ச் 1991"
                val = text[vs:min(ve, vs + 30)].rstrip(" ,.")
                out.append((vs, vs + len(val), "DOB", 0.9, "label"))
    for m in _RELATION_RE.finditer(text):
        words = m.group(1).split()
        while words and (words[0] in _TITLES or words[0] in LABELS or words[0] in _NAME_STOP):
            words = words[1:]  # "श्रीमती अनुष्का पुत्री ..." -> "अनुष्का"
        if words:
            st = m.start(1) + m.group(1).index(words[0])
            out.append((st, m.start(1) + len(m.group(1).rstrip()), "PER", 0.8, "rule"))
    for rx in (_TITLE_RE, _EN_TITLE_RE, _EN_CUE_RE):
        for m in rx.finditer(text):
            stop = _STOP.search(text, m.end())
            r = _name_run(text, m.end(), stop.start() if stop else len(text))
            if r:
                out.append((r[0], r[1], "PER", 0.85, "rule"))
    # English label with a Tamil/Hindi value: "Name: கவியா ரகுநாதன்", "Company: நீலகிரி டெக்ஸ்டைல்ஸ்"
    for m in re.finditer(r"(?im)(?<![A-Za-z])(name|full name|customer name|customer|client name|client|contact person|"
                         r"father'?s name|mother'?s name|spouse name|nominee|guardian|employee name|candidate name|applicant|"
                         r"beneficiary|account holder|holder name|proprietor|owner|company|vendor|supplier|party name|"
                         r"address|residential address|permanent address|present address|office address|billing address|"
                         r"shipping address|ship to|bill to|deliver to)\s*[:=]\s*(?=[" + _L + "])", text):
        label = m.group(1).casefold()
        stop = _STOP.search(text, m.end())
        ve = stop.start() if stop else len(text)
        if "address" in label or label in ("ship to", "bill to", "deliver to"):
            v = text[m.end():min(ve, m.end() + 160)].rstrip(" ,.")
            out.append((m.end(), m.end() + len(v), "ADR", 0.9, "label"))
            continue
        r = _name_run(text, m.end(), ve)
        if r:
            etype = "ORG" if label in ("company", "vendor", "supplier", "party name") else "PER"
            out.append((r[0], r[1], etype, 0.9, "label"))
    for m in _ORG_RE.finditer(text):
        out.append((m.start(1), m.end(1), "ORG", 0.8, "rule"))
    for m in _ADDR_RE.finditer(text):
        out.append((m.start(1), m.end(1), "ADR", 0.8, "rule"))
    return out


def header_type(h: str) -> str | None:
    """Type of a Tamil/Hindi column header ("பெயர்", "मोबाइल नंबर")."""
    s = re.sub(r"\s+", " ", str(h)).strip(" :：-–")
    if s in LABELS:
        return LABELS[s]
    for label in sorted(LABELS, key=len, reverse=True):
        if re.search(_NOT_L + re.escape(label) + _END, s):
            return LABELS[label]
    return None
