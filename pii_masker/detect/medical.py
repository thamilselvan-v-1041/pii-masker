"""Words of medical lab reports: test names, methods, units and report labels. The name model often reads them
as people or companies ("HDL CHOLESTEROL - DIRECT", "EOSINOPHILS", "Serum Creatinine"); masking them leaves a
report nobody can read. They identify no one, so text made only of these words is never masked."""

import re

# Words that only make sense in a lab report (test names, analytes, methods, units, report labels).
LAB_WORDS = set("""
cholesterol hdl ldl vldl idl hdlc ldlc non-hdl triglycerides triglyceride trig tc chol lipid lipids lipoprotein apolipoprotein
apo lp(a) hemogram haemogram hemoglobin haemoglobin hb hgb hct haematocrit hematocrit pcv rbc wbc tlc dlc platelet platelets plt
mcv mch mchc rdw rdw-cv rdw-sd mpv pdw pct esr neutrophils neutrophil lymphocytes lymphocyte monocytes monocyte eosinophils
eosinophil basophils basophil granulocytes leucocytes leukocytes erythrocyte erythrocytes reticulocyte reticulocytes corpuscular
sedimentation glucose sugar fbs ppbs rbs hba1c a1c fructosamine insulin c-peptide creatinine urea bun uric electrolytes sodium
potassium chloride bicarbonate calcium phosphorus phosphate magnesium iron ferritin tibc uibc transferrin bilirubin sgot sgpt ast
alt alp ggt ggtp albumin globulin a/g protein proteins amylase lipase ldh cpk ck-mb troponin crp hs-crp procalcitonin d-dimer
fibrinogen pt inr aptt tsh t3 t4 ft3 ft4 thyroxine triiodothyronine thyroid anti-tpo vitamin b12 b-12 b9 folate folic 25-oh
d oh cobalamin cholecalciferol psa cea afp ca-125 ca125 ca19-9 hcg beta-hcg prolactin cortisol testosterone estradiol lh fsh amh
progesterone dhea-s homocysteine urine urinalysis microalbumin acr egfr gfr ketones nitrite leukocyte esterase specific gravity
pus casts crystals epithelial bacteria hbsag hcv hiv vdrl widal dengue ns1 igg igm iga ige rheumatoid ra aso ana rf
photometry photometric spectrophotometry turbidimetry immunoturbidimetry nephelometry colorimetric enzymatic chod-pap chod pap
gpo-pap gpo pvs pegme clia eclia cmia elisa elfa hplc ise impedance cytometry flow microscopy microscopic automated analyser
analyzer calculated derived direct indirect inhibition selective homogeneous kinetic uricase hexokinase biuret bromocresol
jaffe ifcc nabl cap labcode specimen serum plasma edta citrate fluoride whole blood sct srt rrt
pathology haematology hematology biochemistry microbiology serology immunology histopathology cytology pathologist
mg/dl g/dl ng/ml pg/ml miu/ml uiu/ml iu/l u/l iu/ml mmol/l µmol/l umol/l meq/l fl pg % ratio cells/cumm /cumm x10³ 10³ 10^3
""".split())

# Ordinary words that appear in lab test names and labels; on their own they are not lab words.
LAB_FILLER = set("""
total free absolute count differential complete blood test tests profile panel fasting random post prandial mean width volume
cell cells distribution rate sedimentation red white level levels ratio index sample samples type collected received released
report reports method methods measurement by of and with on in at the a an to for - / ( ) value values units unit interval
reference ref bio range observed result results technology name test-name ultra sensitive high low normal fraction estimated
please correlate clinical conditions note serum plasma activity antibody antigen screening qualitative quantitative
md mbbs dnb dcp consultant department dept laboratory lab
""".split())

_TOKEN = re.compile(r"[A-Za-z0-9µ³^][A-Za-z0-9µ³^/\-().]*")


def is_lab_term(text: str) -> bool:
    """True for text made only of lab-report words: "HDL CHOLESTEROL - DIRECT", "Serum Creatinine",
    "Sample Collected", "Red Cell Distribution Width", "PVS/PEGME". False for "Arun Prakash" or "Selvam Diagnostics"."""
    if re.search(r"[^\W\d_A-Za-zµ]", text or ""):
        return False  # letters of another script (Tamil, Hindi): names and places, never these English lab words
    words = []
    for tok in _TOKEN.findall(text):
        t = tok.casefold().strip("().-")
        if not t:
            continue
        if t in LAB_WORDS or t in LAB_FILLER:
            words.append(t)
            continue
        parts = [p for p in re.split(r"[/\-]", t) if p]   # "pvs/pegme", "chod-pap", "non-hdl"
        if parts and all(p in LAB_WORDS or p in LAB_FILLER or p.isdigit() for p in parts):
            words.extend(p for p in parts if not p.isdigit())
            continue
        return False
    return bool(words)   # only lab words and everyday report words: nothing here can name a person
