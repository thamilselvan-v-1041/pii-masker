"""Tamil and Hindi detection (all names, numbers and addresses are fictitious)."""

import io
import os

import pytest
from cryptography.fernet import Fernet

os.environ["PII_MASKER_KEYSTORE"] = "file"

from pii_masker.detect import Settings  # noqa: E402
from pii_masker.detect.engine import Detector, classify_header  # noqa: E402
from pii_masker.pipeline import mask_file, unmask_file  # noqa: E402
from pii_masker.vault import Vault  # noqa: E402

TAMIL = """அன்புள்ள திரு. ராஜேஷ் குமார் அவர்களுக்கு,
வாடிக்கையாளர் பெயர்: கவியா ரகுநாதன்
த/பெ: முருகன் சுப்பிரமணியம்
முகவரி: 12, காந்தி தெரு, மயிலாப்பூர், சென்னை - 600004
தொலைபேசி: 044 2345 6789
வங்கி கணக்கு எண்: 50100234567891
குடும்ப அட்டை எண்: 33 G 0045 1278
நிறுவனத்தின் பெயர்: நீலகிரி டெக்ஸ்டைல்ஸ் பிரைவேட் லிமிடெட்
பிறந்த தேதி: 14-03-1991
சாட்சி: செல்வி அனிதா ராமன்
கதவு எண் 45, நேரு சாலை, கோவை 641001 இல் உள்ள அலுவலகம்."""

HINDI = """प्रिय श्री राजेश कुमार जी,
ग्राहक का नाम: अनुष्का शर्मा
पिता का नाम: मोहन लाल शर्मा
पता: 221, गांधी मार्ग, लाजपत नगर, नई दिल्ली - 110024
खाता संख्या: 50100234567891
जन्म तिथि: 14/03/1991
कंपनी का नाम: शर्मा ट्रेडर्स प्राइवेट लिमिटेड
सुनीता पुत्री श्री हरि प्रसाद ने आवेदन किया।"""


@pytest.fixture(scope="module")
def det():
    return Detector(Settings())


def _found(det, text):
    return {(s.etype, s.text) for s in det.detect_batch([text])[0]}


def test_tamil_labels_titles_company_address(det):
    f = _found(det, TAMIL)
    for item in [("PER", "ராஜேஷ் குமார்"), ("PER", "கவியா ரகுநாதன்"), ("PER", "முருகன் சுப்பிரமணியம்"),
                 ("ADR", "12, காந்தி தெரு, மயிலாப்பூர், சென்னை - 600004"), ("PHN", "044 2345 6789"),
                 ("ACC", "50100234567891"), ("IDN", "33 G 0045 1278"), ("ORG", "நீலகிரி டெக்ஸ்டைல்ஸ் பிரைவேட் லிமிடெட்"),
                 ("DOB", "14-03-1991"), ("PER", "அனிதா ராமன்"), ("ADR", "45, நேரு சாலை, கோவை 641001")]:
        assert item in f
    # label words themselves are never masked
    assert not any(t in ("பெயர்", "முகவரி") or t.startswith("முகவரி") for _, t in f)


def test_hindi_labels_titles_relations(det):
    f = _found(det, HINDI)
    for item in [("PER", "राजेश कुमार"), ("PER", "अनुष्का शर्मा"), ("PER", "मोहन लाल शर्मा"),
                 ("ADR", "221, गांधी मार्ग, लाजपत नगर, नई दिल्ली - 110024"), ("ACC", "50100234567891"),
                 ("DOB", "14/03/1991"), ("ORG", "शर्मा ट्रेडर्स प्राइवेट लिमिटेड"), ("PER", "सुनीता"), ("PER", "हरि प्रसाद")]:
        assert item in f


def test_tamil_values_after_english_cues(det):
    f = _found(det, "Name: கவியா ரகுநாதன்\nDear Mr. ராஜேஷ் குமார்,\nOur customer அனிதா ராமன் called today.")
    assert {("PER", "கவியா ரகுநாதன்"), ("PER", "ராஜேஷ் குமார்"), ("PER", "அனிதா ராமன்")} <= f


def test_plain_tamil_and_hindi_text_is_left_alone(det):
    assert _found(det, "இந்த ஆண்டு விற்பனை 12% உயர்ந்தது. சென்னை கிளை சிறப்பாக செயல்பட்டது.") == set()
    assert _found(det, "इस वर्ष बिक्री 12% बढ़ी। दिल्ली शाखा ने अच्छा प्रदर्शन किया।") == set()


def test_tamil_hindi_headers():
    assert classify_header("வாடிக்கையாளர் பெயர்") == "PER"
    assert classify_header("கைபேசி எண்") == "PHN"
    assert classify_header("मोबाइल नंबर") == "PHN"
    assert classify_header("खाता संख्या") == "ACC"
    assert classify_header("विक्रय राशि") is None and classify_header("விற்பனை தொகை") is None


def test_xlsx_with_tamil_and_hindi_headers_round_trip(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["பெயர்", "கைபேசி எண்", "ग्राहक का नाम", "विक्रय राशि"])
    ws.append(["கவியா ரகுநாதன்", "9845031276", "अनुष्का शर्मा", 1200])
    ws.append(["ராஜேஷ் குமார்", "9840012345", "मोहन लाल", 900])
    buf = io.BytesIO()
    wb.save(buf)
    vault = Vault(tmp_path / "v.bin", Fernet.generate_key())
    masked, rep = mask_file(buf.getvalue(), "t.xlsx", vault, Settings(use_ner=False))
    assert rep["leak_check"]["passed"]
    rows = list(openpyxl.load_workbook(io.BytesIO(masked)).active.values)
    assert rows[0] == ("பெயர்", "கைபேசி எண்", "ग्राहक का नाम", "विक्रय राशि")  # headers kept
    assert all(str(v).startswith(p) for v, p in zip(rows[1][:3], ("PER_", "PHN_", "PER_")))
    assert rows[1][3] == 1200
    real, _ = unmask_file(masked, "t.xlsx", vault, Settings(use_ner=False))
    back = list(openpyxl.load_workbook(io.BytesIO(real)).active.values)
    assert back[1] == ("கவியா ரகுநாதன்", "9845031276", "अनुष्का शर्मा", 1200)
