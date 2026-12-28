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
saturation binding capacity unsaturated transferrin mentzer apolipoprotein apo-a1 apo-b apoa1 apob a1 homa homa-ir
ir homeostatic insulin resistance thalassemia thalassaemia anemia anaemia deficiency nucleated nrbc ig immature granulocyte
granulocytes p-lcr plcr lcr pdw mpv pct plateletcrit hematology glycated glycosylated abg eag average
estimated eaG mean corp microcytic macrocytic normocytic hypochromic normochromic polycythemia leucocytosis leukocytosis leukopenia leucopenia
thrombocytopenia thrombocytosis eosinophilia neutropenia neutrophilia lymphocytosis lymphopenia monocytosis basophilia hypothyroidism hyperthyroidism euthyroid hyperchloremia hypochloremia
hyponatremia hypernatremia hypokalemia hyperkalemia hypocalcemia hypercalcemia hyperuricemia hyperbilirubinemia dyslipidemia hypercholesterolemia hypertriglyceridemia prediabetes prediabetic diabetes
diabetic nephropathy hepatic renal kidney liver cardiac lipid thyroid pancreatic pancreas electrolyte vitamins vitamin
hormone hormones toxic fully automated analyser analyzer hydrodynamic focusing fluorescence cumulative pulse height detection
sls sls-hemoglobin homogenous homogeneous enzymatic colorimetric kinetic peroxidase uricase diazonium salt bromocresol bcg bcp
biuret arsenazo ferrozine immunoturbidimetry immunoturbidimetric turbidimetric chemiluminescence electrochemiluminescence chemiluminescent h.p.l.c c.l.i.a e.c.l.i.a i.s.e ise
cmia ecl elfa icp-ms icp ms lc-ms/ms lc-ms spectrometry chromatography immunoassay competitive sandwich nephelometric
glucose oxidase god-pod pod gpo hexokinase urease glutamate dehydrogenase gldh jaffe's modified ifcc dcbs
nitroprusside dipstick reflectance sysmex beckman roche abbott siemens cobas architect assay kit reagent calibrator
calibration validation validated precision accuracy sensitivity specificity b/c bun/creatinine bun/sr.creatinine sr sr. s. ur
creat alb glob a/g agr ggt ggtp sgot/sgpt ast/alt tri triiodothyronine thyroxine thyrotropin tsh3
usTSH t-uptake tbg anti-tg tpo lp-pla2 lp(a) lipoprotein(a) hs-crp hscrp homocysteine apo b/a1 cardio
markers marker risk haemoglobin hemoglobin hb% hb erythrocytes rbcs wbcs platelets crit count differential
absolute dl ul µl ml l fl pg mg ng iu µiu µg mcg
mmol µmol meq g/l mg/l µg/dl mcg/dl µiu/ml miu/l nmol/l pmol/l ng/dl pg/dl x10^3/µl
x10^6/µl x10³/µl x10⁶/µl 10^3/µl 10^6/µl lakhs/cumm mill/cumm million/cumm /hpf
alkp alp bilt bild bili bilid bil prot tprot segb sglb alb a/gr agr chol hcho
hdl ldl trig tc/h tri/h ldl/ hd/ld nhdl ldlc vldl scre screa b/cr bcr uric urea
calc ca phos mg na k cl fe tsat %tsat uibc ferr fbs rbs ppbs hba
hba1 hba1c abg eag homa insfa insulin vitdc vitd vd3 vb12 b12 fol fola amyl lase
hscrp apoa apob abrat lpa homo esr crp cpk ldh ggtp sgo sgp leuc neut lymph
mono eos baso igra nrbc rbc wbc plt hgb hct mcv mch mchc rdwsd rdwcv rdw-sd
rdw-cv sd cv plcr p-lcr pct pdw mpv tsh3 tt3 tt4 ft3 ft4 ut4 t3u egfr
acr ucr malb pus epi qr scan code model assessment large trait index ratio
beta alpha trait carrier non endpoint end-point bichromatic monochromatic rate fixed-time two-point microparticle enzyme linked immunometric heterogeneous electro photometric spectrophotometric reflectometry impedance laser optical scatter flowcytometry cyanide-free cyanmethemoglobin oxyhemoglobin calculation formula friedewald martin-hopkins ckd-epi mdrd cockcroft-gault
""".split())

# Ordinary words that appear in lab test names and labels; on their own they are not lab words.
LAB_FILLER = set("""
total free absolute count differential complete blood test tests profile panel fasting random post prandial mean width volume
cell cells distribution rate sedimentation red white level levels ratio index sample samples type collected received released
report reports method methods measurement by of and with on in at the a an to for - / ( ) value values units unit interval
reference ref bio range observed result results technology name test-name ultra sensitive high low normal fraction estimated
please correlate clinical conditions note serum plasma activity antibody antigen screening qualitative quantitative
referred ref. md mbbs dnb dcp consultant department dept laboratory lab
is are as per or not than if be may this that from use
used using based kindly should result interpretation interpretations remark remarks comment comments parameter parameters
status pattern patterns suggested suggest suggests recommended follow up repeat non-fasting hours hrs days
age years adult adults male female children child pregnancy trimester first second third guidelines
guideline ada icmr ncep atp iii esc kdigo nkf aace ata who optimal borderline
desirable very good fair poor control controlled uncontrolled deficient insufficient sufficient toxicity insufficiency excess
reference biological range ranges outside inside within above below increased decreased elevated raised reduced
summary availability detection percentage inter intra limit limits detectable undetectable linearity derived computed risk
average moderate mild severe marked slightly significant insignificant clinically clinical correlation correlated interpret interpreted
further investigation investigations evaluation advised advice consult physician doctor's healthy unhealthy fit unfit category
categories grade grades level stage stages method's analyte analytes specimen specimens received collected processed
tested testing reported report released authenticated authorised authorized verified page pages end ** *
# note notes nil present absent trace positive negative reactive non-reactive increase decrease low
high higher lower lowest highest less more both either neither all any each other
others
""".split())

# Short codes that are also first names or words ("Ida", "Fc"): lab codes only when written in capitals.
CAPS_ONLY = set("ida btt rdwi fpg hf ei fc cph cr ur ur/cr bun/cr mi tsat".split())
LAB_WORDS |= CAPS_ONLY | set("conc conc. concentration jendrassik grof jendrassik-grof doumas compititive competetive compitetive competative".split())

_CODE = re.compile(r"[A-Z][A-Z0-9%/]{1,4}")  # all capitals, 2-5 characters
_TOKEN = re.compile(r"[A-Za-z0-9µ³^][A-Za-z0-9µ³^/\-().]*")


def is_lab_term(text: str) -> bool:
    """True for text made only of lab-report words: "HDL CHOLESTEROL - DIRECT", "Serum Creatinine",
    "Sample Collected", "Red Cell Distribution Width", "PVS/PEGME". False for "Arun Prakash" or "Selvam Diagnostics"."""
    if re.search(r"[^\W\d_A-Za-zµ]", text or ""):
        return False  # letters of another script (Tamil, Hindi): names and places, never these English lab words
    words = []
    codes = 0
    for tok in _TOKEN.findall(text):
        t = tok.casefold().strip("().-")
        if not t:
            continue
        if t in CAPS_ONLY and not tok.strip("().-").isupper():
            return False  # "Ida" is a name; "IDA" (iron deficiency anaemia) is a lab code
        if t in LAB_WORDS or t in LAB_FILLER:
            words.append(t)
            continue
        parts = [p for p in re.split(r"[/\-]", t) if p]   # "pvs/pegme", "chod-pap", "non-hdl"
        if parts and all(p in LAB_WORDS or p in LAB_FILLER or p.isdigit() for p in parts):
            words.extend(p for p in parts if not p.isdigit())
            continue
        if _CODE.fullmatch(tok.strip("().-")):
            codes += 1  # "SCRE", "VITDC": a lab's own short test code, counted only next to a real lab word
            continue
        return False
    return bool(words) and (not codes or any(w in LAB_WORDS for w in words))   # only lab words and everyday report words: nothing here can name a person
