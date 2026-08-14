"""One-time migration of the legacy data/*.json flat files into the new
Postgres schema.

Philosophy (per the explicit rewrite requirement): NOTHING is silently
dropped, guessed, or "fixed" without a flag. Every one of the ~155 source
files is accounted for in migration_report.md as either (a) migrated
cleanly, (b) migrated with an explicit, logged caveat, (c) excluded with a
stated reason, or (d) migrated as status=incomplete because its full dosing
logic lives in bespoke Python the JSON alone doesn't capture.

Investigation summary (see migration_report.md "Methodology" section for
the full writeup):
  - The vast majority of data/*.json files are fully self-contained
    (Chemo[]/Day1/NC[+_source/_revision/Evidence]) and migrate generically.
  - ~17 files are combined at *runtime* with a cisplatin (chemo_utils.ChemoDDP)
    or carboplatin/Calvert (chemo_utils.ChemoCBDCA) dose that is NOT present
    in the JSON itself. Since ChemoDDP/ChemoCBDCA are simple, deterministic,
    shared functions (BSA*ddp_dose+vial-split, or Calvert formula), this
    combination is mechanical and safe to reproduce — done in CBDCA_COMBO /
    DDP_COMBO below, each entry flagged in the report as programmatically
    synthesized.
  - 7 files (see MANUAL_INCOMPLETE_NOTES) are combined with genuinely bespoke
    Python logic (schedule-dependent dosing, HER2 loading/maintenance
    trastuzumab switches, non-standard platinum schedules) that isn't safe
    to auto-synthesize. These migrate with status=incomplete and an explicit
    note of exactly what's missing and where to find it in the legacy source.
  - DHAP, R-DHAP, DA-EPOCH and DA-EPOCH-R have NO backing JSON file at all —
    they're fully hardcoded in ChemoThonHem.py. Hand-seeded directly from
    that source (see build_hardcoded_hem_regimens).
  - Immunotherapy.json uses a completely different schema and is parsed
    separately.
  - Excluded entirely: null.json / the stray extensionless "json" file
    (blank templates), and the 6 adc_*.json stub templates (empty doses,
    "TEMPLATE-nevyplnené", TODO citations) per explicit decision — not
    migrated as placeholder rows, just flagged as "needs real content."
  - Out of scope, not touched at all: SurvivoThon/, MDM*/, NOUThon/ (separate
    products in the same repo), and dead/orphaned Python files (ChemoThon.py,
    Crc.py, GC_NOU.py, extensionless ChemoThonHan/ChemoThonSne).

Usage (from backend/):
    python scripts/migrate_legacy_json.py
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Base, make_engine  # noqa: E402
from app.domain.models import (  # noqa: E402
    Domain,
    Drug,
    DoseModificationAction,
    DoseUnitType,
    Regimen,
    RegimenCitation,
    RegimenDoseModification,
    RegimenDrug,
    RegimenEvidenceNote,
    RegimenPremedication,
    RegimenStatus,
)

# ---------------------------------------------------------------------------
# Domains
# ---------------------------------------------------------------------------
DOMAINS = [
    ("BRS", "Prsník", "Breast"),
    ("CRC", "Kolorektálny karcinóm", "Colorectal"),
    ("GIT", "Gastrointestinálne nádory (mimo CRC)", "Gastrointestinal (excl. CRC)"),
    ("GYN", "Gynekologická onkológia", "Gynecologic oncology"),
    ("HAN", "Hlava a krk", "Head and neck"),
    ("HEM", "Hematoonkológia", "Haematology"),
    ("LNG", "Pľúca", "Lung"),
    ("SNE", "Sarkómy, CNS a NET", "Sarcoma, CNS and NET"),
    ("URG", "Urogenitálne nádory", "Urogenital"),
    ("IMM", "Naprieč diagnózami - imunoterapia", "Cross-cutting immunotherapy"),
    ("UNK", "Nezaradené", "Unclassified (data file not referenced by any known module — needs manual domain assignment)"),
]

MODULE_TO_DOMAIN = {
    "ChemoThonBrs": "BRS",
    "ChemoThonCrc": "CRC",
    "ChemoThonGit": "GIT",
    "ChemoThonGyn": "GYN",
    "ChemoThonHan": "HAN",
    "ChemoThonHem": "HEM",
    "ChemoThonLng": "LNG",
    "ChemoThonSne": "SNE",
    "ChemoThonUrg": "URG",
}

EXCLUDED_FILES = {
    "null.json": "Blank template skeleton (empty Name/Dosage/Inst) — not real clinical content.",
    "json": "Stray extensionless file — accidental editor-save artifact, not referenced by any module.",
    "adc_bv.json": "Unfinished ADC template (null doses, 'TEMPLATE-nevyplnené', TODO citation) — excluded per "
    "explicit decision; needs real content before migration.",
    "adc_ev.json": "Unfinished ADC template — excluded per explicit decision; needs real content before migration.",
    "adc_tdxd.json": "Unfinished ADC template — excluded per explicit decision; needs real content before migration.",
    "adc_sacgov.json": "Unfinished ADC template — excluded per explicit decision; needs real content before migration.",
    "adc_datdxd.json": "Unfinished ADC template — excluded per explicit decision; needs real content before migration.",
    "adc_patdxd.json": "Unfinished ADC template — excluded per explicit decision; needs real content before migration.",
    "DHAP.json": "Dead/unused data file — the live app's DHAP() function (ChemoThonHem.py) is fully hardcoded "
    "and never reads this JSON. This file is also incomplete relative to that live logic (missing cisplatin "
    "entirely, and duplicates the ARA-C entry twice) — looks like an abandoned earlier draft. The hand-seeded "
    "'dhap' regimen below reflects the actual live behaviour instead; this stale file is not migrated.",
}

# Hand-mirrored English JSON files: used only for a best-effort name_en /
# instruction_en enrichment pass, never as sources of new regimens.
AGGREGATE_ENG_FILES = {
    "chemotherapyBRSENG.json",
    "chemotherapyCRCENG.json",
    "chemotherapyGITENG.json",
    "chemotherapyGYNENG.json",
    "chemotherapyHANENG.json",
    "chemotherapyUGENG.json",
}

IMMUNOTHERAPY_FILES = {"Immunotherapy.json", "ImmunotherapyEng.json"}

# (filename, domain_code, new regimen code) — carboplatin (Calvert formula,
# dose_value=None so the caller must supply target_auc at /calculate time)
# is combined with this file's content at runtime via chemo_utils.ChemoCBDCA
# in the legacy app but is not itself present in the JSON.
CBDCA_COMBO = [
    ("paclitaxel3weekly.json", "GYN", "cbdca-paclitaxel3weekly-gyn"),
    ("paclitaxel3weekly.json", "LNG", "cbdca-paclitaxel3weekly-lng"),
    ("paclitaxel3weekly.json", "SNE", "cbdca-paclitaxel3weekly-sne"),
    ("paclitaxelweekly.json", "GYN", "cbdca-paclitaxelweekly-gyn"),
    ("PEGdoxo30.json", "GYN", "cbdca-pegdoxo30-gyn"),
    ("gemcitabinCBDCA.json", "GYN", "cbdca-gemcitabin-gyn"),
    ("gemcitabinCBDCA.json", "LNG", "cbdca-gemcitabin-lng"),
    ("pembrolizumab_carboplatin_paclitaxel_gyn.json", "GYN", "cbdca-pembro-paclitaxel-gyn"),
    ("pemetrexed.json", "LNG", "cbdca-pemetrexed-lng"),
    ("pembrolizumab_pem_cbdca.json", "LNG", "cbdca-pembro-pem-lng"),
    ("pembrolizumab_cbdca_nab.json", "LNG", "cbdca-pembro-nab-lng"),
    ("atezolizumab_ep.json", "LNG", "cbdca-atezolizumab-ep-lng"),
    ("etoposide.json", "SNE", "cbdca-etoposide-sne"),
    ("gemcitabin4w.json", "URG", "cbdca-gemcitabin4w-urg"),
    ("vinorelbine_cbdca_adj.json", "LNG", "cbdca-vinorelbine-adj-lng"),
    ("cbdca_taxol_beva_pembro_gyn.json", "GYN", "cbdca-taxol-beva-pembro-gyn"),
    ("paclitaxel50weekly.json", "GIT", "cbdca-paclitaxel50weekly-cross-git"),
]

# (filename, domain_code, ddp_dose mg/m2, new regimen code) — cisplatin,
# BSA*ddp_dose split into 50mg vials + mannitol, combined at runtime via
# chemo_utils.ChemoDDP but not itself present in the JSON.
DDP_COMBO = [
    ("gemcitabinDDP.json", "LNG", 80, "ddp-gemcitabin-lng"),
    ("etoposide.json", "LNG", 80, "ddp-etoposide-lng"),
    ("etoposide.json", "SNE", 80, "ddp-etoposide-sne"),
    ("gemcitabin4w.json", "URG", 70, "ddp-gemcitabin4w-urg"),
    ("vinorelbine_ddp_adj.json", "LNG", 80, "ddp-vinorelbine-adj-lng"),
]

# (filename, domain_code) -> (dos5FU, dos15FU, day5FU, day15FU) mg/m2 —
# continuous-infusion 5-fluorouracil combined at runtime via
# chemo_utils.Chemo5FU, entirely absent from the JSON's own Chemo[] array
# (which only carries the smaller bolus 5-FU dose already present in e.g.
# FOLFOX.json). The two different numbers (e.g. 2400 then 1200 mg/m2) are
# printed by the legacy code as two separate lines with no further
# explanation — FOLFOX.json's own _revision note only mentions "2400 mg/m2
# 48h kivi", not the second number, so this may be vestigial/unclear even in
# the legacy app. Migrated as two explicit, clearly-labelled line items
# rather than silently picking one number or dropping the infusion
# component entirely — flagged for clinical reconciliation either way.
CONTINUOUS_5FU_COMBO = {
    ("FOLFOX.json", "CRC"): (2400, 1200, "48 hodín", "24 hodín"),
    ("FOLFIRI.json", "CRC"): (2400, 1200, "48 hodín", "24 hodín"),
    ("FOLFIRINOX.json", "CRC"): (2400, 1200, "48 hodín", "24 hodín"),
    ("FOLFIRINOX.json", "GIT"): (2400, 1200, "48 hodín", "24 hodín"),
    ("peglipiri5FU.json", "GIT"): (2400, 1200, "48 hodín", "24 hodín"),
    ("NALIRIFOX.json", "GIT"): (2400, 1200, "48 hodín", "24 hodín"),
    ("FLOT.json", "GIT"): (2600, 2600, "24 hodín", "24 hodín"),
    ("mtc5FU.json", "GIT"): (1000, 1000, "D1-4", "24 hodín"),
}

# Files whose *own* companion drug (platinum agent, trastuzumab, bevacizumab,
# encorafenib...) is computed by bespoke Python not reducible to the
# mechanical ChemoDDP/ChemoCBDCA pattern above. Migrated with whatever
# structured content the JSON does have; status forced to INCOMPLETE with an
# explicit note of what's missing and where to find it.
MANUAL_INCOMPLETE_NOTES = {
    ("encorafenib_cetuximab.json", "CRC"): (
        "Cetuximab dose varies by schedule in the legacy app (400mg/m2 first admin / 250mg/m2 weekly / "
        "500mg/m2 biweekly — ChemoThonCrc.py, 'Encorafenib + Cetuximab' branch) and encorafenib's own 300mg "
        "flat dose is hardcoded in Python, not in this JSON. Only the 400mg/m2 cetuximab variant migrated; "
        "schedule-dependent variants and encorafenib itself need manual entry."
    ),
    ("tritipi_bev.json", "CRC"): (
        "Bevacizumab 5mg/kg q2w is hardcoded in ChemoThonCrc.py ('SUNLIGHT' branch) and absent from this "
        "JSON entirely. Only trifluridine/tipiracil migrated; bevacizumab needs manual entry."
    ),
    ("cisplatin_gem_biliary.json", "GIT"): (
        "Cisplatin 25mg/m2 D1,8 (non-standard — lower dose, more frequent than the usual 80mg/m2 D1 pattern) "
        "is hardcoded in ChemoThonGit.py ('Platina + Gemcitabin, žlčové cesty' branch), not in this JSON. "
        "Only gemcitabine migrated; cisplatin needs manual entry."
    ),
    ("cbdca_gem_biliary.json", "GIT"): (
        "Carboplatin at a fixed AUC5 (not the usual user-selectable AUC 2-6) is hardcoded in ChemoThonGit.py "
        "('Platina + Gemcitabin, žlčové cesty' branch), not in this JSON. Only gemcitabine migrated; "
        "carboplatin needs manual entry."
    ),
    ("ddp_capecitabine_trastu.json", "GIT"): (
        "Cisplatin 80mg/m2 and weight-based trastuzumab (8mg/kg loading / 6mg/kg maintenance) are hardcoded "
        "in ChemoThonGit.py (HER2+ gastric branch), not in this JSON. Only capecitabine migrated; cisplatin "
        "and trastuzumab need manual entry."
    ),
    ("cbdca_capecitabine_trastu.json", "GIT"): (
        "Carboplatin (Calvert) and weight-based trastuzumab (8mg/kg loading / 6mg/kg maintenance) are "
        "hardcoded in ChemoThonGit.py (HER2+ gastric branch), not in this JSON. Only capecitabine migrated; "
        "carboplatin and trastuzumab need manual entry."
    ),
    ("oxa_capecitabine_trastu.json", "GIT"): (
        "Weight-based trastuzumab (8mg/kg loading / 6mg/kg maintenance, 'switch from cisplatin' variant) is "
        "hardcoded in ChemoThonGit.py (HER2+ gastric branch), not in this JSON. Oxaliplatin and capecitabine "
        "migrated; trastuzumab needs manual entry."
    ),
}

DRUG_CLASS_KEYWORDS = [
    ("trastuzumab deruxtecan", "adc"),
    ("trastuzumab emtansine", "adc"),
    ("sacituzumab govitecan", "adc"),
    ("enfortumab vedotin", "adc"),
    ("mirvetuximab soravtansine", "adc"),
    ("brentuximab vedotin", "adc"),
    ("polatuzumab vedotin", "adc"),
    ("pembrolizumab", "immunotherapy"),
    ("nivolumab", "immunotherapy"),
    ("atezolizumab", "immunotherapy"),
    ("durvalumab", "immunotherapy"),
    ("ipilimumab", "immunotherapy"),
    ("avelumab", "immunotherapy"),
    ("cemiplimab", "immunotherapy"),
    ("dostarlimab", "immunotherapy"),
    ("abirateron", "hormone"),
    ("enzalutamid", "hormone"),
    ("apalutamid", "hormone"),
    ("darolutamid", "hormone"),
    ("letrozol", "hormone"),
    ("anastrozol", "hormone"),
    ("exemestan", "hormone"),
    ("tamoxifen", "hormone"),
    ("leuprorelin", "hormone"),
    ("goserelin", "hormone"),
    ("fulvestrant", "hormone"),
    ("dexametazon", "supportive"),
    ("dexamethasone", "supportive"),
    ("prednison", "supportive"),
    ("palbociclib", "targeted"),
    ("ribociclib", "targeted"),
    ("abemaciclib", "targeted"),
    ("olaparib", "targeted"),
    ("talazoparib", "targeted"),
    ("capivasertib", "targeted"),
    ("neratinib", "targeted"),
    ("tucatinib", "targeted"),
    ("everolimus", "targeted"),
    ("cabozantinib", "targeted"),
    ("lenvatinib", "targeted"),
    ("pazopanib", "targeted"),
    ("sunitinib", "targeted"),
    ("encorafenib", "targeted"),
    ("cetuximab", "targeted"),
    ("panitumumab", "targeted"),
    ("bevacizumab", "targeted"),
    ("ramucirumab", "targeted"),
    ("trastuzumab", "targeted"),
    ("rituximab", "targeted"),
    ("fruquitinib", "targeted"),
]


def classify_drug(name: str) -> str | None:
    n = name.lower()
    for keyword, cls in DRUG_CLASS_KEYWORDS:
        if keyword in n:
            return cls
    return None


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return re.sub(r"-+", "-", s)


class Notes(list):
    def add(self, text: str):
        self.append(text)


def discover_file_domain_map(sk_source_dir: Path) -> dict[str, list[str]]:
    """Regex-scans each SK domain module's source for '<name>.json' literals,
    rather than hand-transcribing a static table — auditable and reproducible."""
    mapping: dict[str, list[str]] = {}
    for module_name, domain_code in MODULE_TO_DOMAIN.items():
        path = sk_source_dir / f"{module_name}.py"
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        # Some modules load via load_json("x.json") (bare filename, "data/" is
        # prepended by the helper) and others via open("data/x.json", ...)
        # directly — match both.
        for m in re.finditer(r'["\'](?:data/)?([A-Za-z0-9_\-]+\.json)["\']', text):
            fname = m.group(1)
            mapping.setdefault(fname, [])
            if domain_code not in mapping[fname]:
                mapping[fname].append(domain_code)
    return mapping


def infer_dose_unit(metric: str) -> DoseUnitType:
    m = (metric or "").lower()
    if "flat" in m:
        return DoseUnitType.FLAT_MG
    if "mg/kg" in m:
        return DoseUnitType.WEIGHT_MG_KG
    return DoseUnitType.BSA_MG_M2


def coerce_nc(nc_raw, notes: Notes, source_file: str) -> int | None:
    if isinstance(nc_raw, int):
        return nc_raw
    if isinstance(nc_raw, str):
        s = nc_raw.strip()
        if s.isdigit():
            return int(s)
        if s:
            notes.add(f"{source_file}: NC field is non-numeric free text ({s!r}); cycle_length_days left NULL.")
    return None


def coerce_dosage(value, notes: Notes, source_file: str, drug_name: str) -> tuple[float | None, str | None]:
    """Returns (numeric_value, dose_unit_override). Combo-dose strings like
    '1200/600' can't be safely auto-split without clinical judgement about
    which number belongs to which administration — flagged, not guessed."""
    if isinstance(value, (int, float)):
        return float(value), None
    if isinstance(value, str):
        s = value.strip()
        m = re.match(r"^([\d.]+)\s*mg$", s)
        if m:
            notes.add(f"{source_file}: Dosage for {drug_name} was the string {s!r} — parsed as flat {m.group(1)}mg, verify.")
            return float(m.group(1)), "flat"
        notes.add(
            f"{source_file}: Dosage for {drug_name} is an unparsed string {s!r} (likely a loading/maintenance "
            "combo dose) — left NULL, needs manual entry."
        )
        return None, None
    return None, None


def get_or_create_drug(drugs_cache: dict[str, Drug], name: str) -> Drug:
    key = name.strip().lower()
    if key in drugs_cache:
        return drugs_cache[key]
    drug = Drug(inn_name=key, name_sk=name.strip(), drug_class=classify_drug(name))
    drugs_cache[key] = drug
    return drug


MAX_DOSE_RE = re.compile(r"[Mm]ax(?:im[aá]lna)?\s*d[aá]vka:?\s*([\d.]+)\s*mg")


def parse_standard_regimen(
    data: dict,
    filename: str,
    code: str,
    domain: Domain,
    drugs_cache: dict[str, Drug],
    notes: Notes,
) -> Regimen | None:
    if "Chemo" not in data or "Day1" not in data:
        notes.add(f"{filename}: does not match the standard Chemo/Day1 schema — skipped entirely, needs manual migration.")
        return None

    cycle_length = coerce_nc(data.get("NC"), notes, filename)
    regimen = Regimen(
        code=code,
        name_sk=filename[:-5],
        primary_domain=domain,
        cycle_length_days=cycle_length,
        status=RegimenStatus.NEEDS_VERIFICATION,
        source_file=filename,
    )

    instructions = data["Day1"].get("Instructions", [])
    instructions_by_name = {i.get("Name", ""): i.get("Inst", "") for i in instructions}
    positional_ok = len(instructions) == len(data["Chemo"])

    for idx, entry in enumerate(data["Chemo"], start=1):
        name = (entry.get("Name") or "").strip()
        if not name:
            notes.add(f"{filename}: Chemo[{idx}] has no Name — skipped.")
            continue

        dose_value, unit_override = coerce_dosage(entry.get("Dosage"), notes, filename, name)
        unit = infer_dose_unit(unit_override or entry.get("DosageMetric", "mg/m2"))
        drug = get_or_create_drug(drugs_cache, name)

        instruction = instructions_by_name.get(name)
        if instruction is None and positional_ok and idx - 1 < len(instructions):
            instruction = instructions[idx - 1].get("Inst", "")
            if instruction:
                notes.add(f"{filename}: instruction for {name} matched positionally (name lookup failed) — verify.")
        instruction = instruction or ""

        cap_match = MAX_DOSE_RE.search(instruction)
        max_cap = float(cap_match.group(1)) if cap_match else None

        regimen.drugs.append(
            RegimenDrug(
                drug=drug,
                sequence_order=idx,
                dose_value=dose_value,
                dose_unit_type=unit,
                max_dose_cap_mg=max_cap,
                day_pattern=str(entry.get("Day", "")),
                instruction_sk=instruction,
            )
        )

    premed_note = data.get("Day1", {}).get("Premed", {}).get("Note")
    if premed_note:
        regimen.premedications.append(RegimenPremedication(note_sk=premed_note))

    if data.get("_source"):
        regimen.citations.append(RegimenCitation(citation_text=data["_source"]))

    evidence_text = data.get("Evidence")
    revision_text = data.get("_revision")
    revision_extra = None
    if revision_text:
        if " | " in revision_text:
            revision_extra = revision_text.split(" | ", 1)[1].strip()
        elif not re.fullmatch(r"\d{4}-\d{2}(-new)?", revision_text.strip()):
            revision_extra = revision_text.strip()

    combined_evidence = evidence_text
    if revision_extra:
        combined_evidence = f"{evidence_text}\n\nRevision note: {revision_extra}" if evidence_text else revision_extra
    if combined_evidence:
        regimen.evidence_notes.append(RegimenEvidenceNote(note_sk=combined_evidence))

    return regimen


def add_synthesized_cisplatin(regimen: Regimen, drugs_cache: dict[str, Drug], ddp_dose: float, notes: Notes, filename: str):
    drug = get_or_create_drug(drugs_cache, "cisplatin")
    regimen.drugs.insert(
        0,
        RegimenDrug(
            drug=drug,
            sequence_order=0,
            dose_value=ddp_dose,
            dose_unit_type=DoseUnitType.BSA_MG_M2,
            uses_vial_splitting=True,
            day_pattern="D1",
            instruction_sk="v 500ml RR i.v. (rozdelené na 50mg fľaše, viď rozpis)",
        ),
    )
    notes.add(
        f"{filename} ({regimen.code}): cisplatin {ddp_dose}mg/m2 dose line added programmatically — this file is "
        "combined with cisplatin via chemo_utils.ChemoDDP in the legacy app but cisplatin was not itself present "
        "in the JSON. Mechanical/deterministic synthesis (BSA*ddp_dose + standard vial-split) — verify against "
        "the live app before clinical use."
    )


def add_synthesized_carboplatin(regimen: Regimen, drugs_cache: dict[str, Drug], notes: Notes, filename: str):
    drug = get_or_create_drug(drugs_cache, "carboplatin")
    regimen.drugs.insert(
        0,
        RegimenDrug(
            drug=drug,
            sequence_order=0,
            dose_value=None,
            dose_unit_type=DoseUnitType.AUC_CALVERT,
            day_pattern="D1",
            instruction_sk="v 500ml FR i.v./60 min (Calvertov vzorec — zadajte CrCl a cieľové AUC pri výpočte)",
        ),
    )
    notes.add(
        f"{filename} ({regimen.code}): carboplatin (Calvert formula) dose line added programmatically — this file "
        "is combined with carboplatin via chemo_utils.ChemoCBDCA in the legacy app but carboplatin was not itself "
        "present in the JSON; target AUC must be supplied at calculation time, not stored. Verify against the live "
        "app before clinical use."
    )


def add_synthesized_continuous_5fu(
    regimen: Regimen,
    drugs_cache: dict[str, Drug],
    dos5FU: float,
    dos15FU: float,
    day5FU: str,
    day15FU: str,
    notes: Notes,
    filename: str,
):
    drug = get_or_create_drug(drugs_cache, "5-fluorouracil (kontinuálna infúzia)")
    next_seq = max((rd.sequence_order for rd in regimen.drugs), default=0) + 1
    regimen.drugs.append(
        RegimenDrug(
            drug=drug,
            sequence_order=next_seq,
            dose_value=dos5FU,
            dose_unit_type=DoseUnitType.BSA_MG_M2,
            day_pattern=day5FU,
            instruction_sk=f"kontinuálna i.v. infúzia (kivi) {day5FU}",
        )
    )
    if dos15FU != dos5FU:
        regimen.drugs.append(
            RegimenDrug(
                drug=get_or_create_drug(drugs_cache, "5-fluorouracil (pokračovanie infúzie)"),
                sequence_order=next_seq + 1,
                dose_value=dos15FU,
                dose_unit_type=DoseUnitType.BSA_MG_M2,
                day_pattern=day15FU,
                instruction_sk=f"pokračovanie kontinuálnej i.v. infúzie (kivi) {day15FU}",
            )
        )
    notes.add(
        f"{filename} ({regimen.code}): continuous-infusion 5-fluorouracil added programmatically from "
        f"chemo_utils.Chemo5FU ({dos5FU}mg/m2/{day5FU}"
        + (f" then {dos15FU}mg/m2/{day15FU}" if dos15FU != dos5FU else "")
        + ") — this dosing is entirely absent from the JSON itself (which only has the smaller bolus 5-FU "
        "dose). The legacy source prints these as two separate numbers with no further explanation of why "
        "they differ (FOLFOX.json's own _revision note mentions only the first number) — migrated as two "
        "explicit line items rather than guessing which is correct; please clinically reconcile."
    )


def parse_immunotherapy(data: dict, domain_imm: Domain, drugs_cache: dict[str, Drug], notes: Notes) -> list[Regimen]:
    regimens = []
    for entry in data.get("imunoterapie", []):
        name = (entry.get("name") or "").strip()
        reg_name = (entry.get("regimen name") or "").strip() or name
        dosage_raw = entry.get("dosage", "") or ""
        freq_raw = entry.get("frequency", "") or ""
        admin = entry.get("administration", "") or ""

        code = f"imm-{slugify(reg_name)}"
        cycle_match = re.search(r"(\d+)", freq_raw)
        cycle_length = int(cycle_match.group(1)) if cycle_match else None
        if cycle_length is None and freq_raw:
            notes.add(f"Immunotherapy.json {reg_name!r}: frequency {freq_raw!r} has no parseable day count.")

        regimen = Regimen(
            code=code,
            name_sk=reg_name,
            primary_domain=domain_imm,
            cycle_length_days=cycle_length,
            status=RegimenStatus.NEEDS_VERIFICATION,
            source_file="Immunotherapy.json",
        )

        dose_matches = re.findall(r"([\d.]+)\s*(mg/kg|mg)", dosage_raw)
        if len(dose_matches) != 1:
            notes.add(
                f"Immunotherapy.json {reg_name!r}: dosage {dosage_raw!r} has {len(dose_matches)} numeric "
                "component(s) (combo or unparsed) — migrated as status=incomplete, needs manual dose entry."
            )
            regimen.status = RegimenStatus.INCOMPLETE
        else:
            value_str, unit_str = dose_matches[0]
            unit = DoseUnitType.WEIGHT_MG_KG if unit_str == "mg/kg" else DoseUnitType.FLAT_MG
            drug = get_or_create_drug(drugs_cache, name)
            regimen.drugs.append(
                RegimenDrug(
                    drug=drug,
                    sequence_order=1,
                    dose_value=float(value_str),
                    dose_unit_type=unit,
                    day_pattern="D1",
                    instruction_sk=admin,
                )
            )

        if entry.get("premedication"):
            regimen.premedications.append(RegimenPremedication(note_sk=entry["premedication"]))

        regimens.append(regimen)
    return regimens


def build_hardcoded_hem_regimens(domain_hem: Domain, drugs_cache: dict[str, Drug], notes: Notes) -> list[Regimen]:
    """DHAP, R-DHAP, DA-EPOCH(-R) have no backing data/*.json file at all —
    hand-migrated directly from ChemoThonHem.py (functions DHAP/RDHAP/DA_EPOCH)."""

    def d(name):
        return get_or_create_drug(drugs_cache, name)

    regimens = []

    dhap = Regimen(
        code="dhap",
        name_sk="DHAP",
        primary_domain=domain_hem,
        cycle_length_days=21,
        status=RegimenStatus.NEEDS_VERIFICATION,
        source_file="ChemoThonHem.py:DHAP (no JSON — hardcoded)",
    )
    dhap.drugs = [
        RegimenDrug(drug=d("cisplatin"), sequence_order=0, dose_value=100, dose_unit_type=DoseUnitType.BSA_MG_M2,
                    uses_vial_splitting=True, day_pattern="D1", instruction_sk="v 500ml RR i.v."),
        RegimenDrug(drug=d("cytarabine"), sequence_order=1, dose_value=2000, dose_unit_type=DoseUnitType.BSA_MG_M2,
                    day_pattern="D2 (BID, 12h odstup)", instruction_sk="i.v. každých 12 hodín D2"),
        RegimenDrug(drug=d("dexamethasone"), sequence_order=2, dose_value=40, dose_unit_type=DoseUnitType.FLAT_MG,
                    day_pattern="D1-D4", instruction_sk="p.o./i.v. D1-D4"),
    ]
    dhap.premedications = [RegimenPremedication(
        note_sk="Palonosetron 0.5mg/Netupitant 300mg (Akynzeo) p.o. 1h pred chemo, Dexametazón 12mg i.v., "
        "Pantoprazol 40mg p.o."
    )]
    regimens.append(dhap)

    rdhap = Regimen(
        code="r-dhap",
        name_sk="R-DHAP",
        primary_domain=domain_hem,
        cycle_length_days=21,
        status=RegimenStatus.NEEDS_VERIFICATION,
        source_file="ChemoThonHem.py:RDHAP (no JSON — hardcoded)",
    )
    rdhap.drugs = [
        RegimenDrug(drug=d("rituximab"), sequence_order=0, dose_value=375, dose_unit_type=DoseUnitType.BSA_MG_M2,
                    day_pattern="D1", instruction_sk="v 500ml FR i.v. (1. infúzia: 50ml/h, stupňovito zvyšovať; "
                    "ďalšie cykly 100ml/h)"),
        RegimenDrug(drug=d("cisplatin"), sequence_order=1, dose_value=100, dose_unit_type=DoseUnitType.BSA_MG_M2,
                    uses_vial_splitting=True, day_pattern="D1", instruction_sk="v 500ml RR i.v."),
        RegimenDrug(drug=d("cytarabine"), sequence_order=2, dose_value=2000, dose_unit_type=DoseUnitType.BSA_MG_M2,
                    day_pattern="D2 (BID, 12h odstup)", instruction_sk="i.v. každých 12 hodín D2"),
        RegimenDrug(drug=d("dexamethasone"), sequence_order=3, dose_value=40, dose_unit_type=DoseUnitType.FLAT_MG,
                    day_pattern="D1-D4", instruction_sk="p.o./i.v. D1-D4"),
    ]
    rdhap.premedications = [RegimenPremedication(
        note_sk="Hydrocortison 100mg i.v., Dithiaden 1amp i.v., Pantoprazol 40mg p.o., Palonosetron 0.5mg/"
        "Netupitant 300mg (Akynzeo) p.o. 1h pred chemo, Dexametazón 12mg i.v."
    )]
    regimens.append(rdhap)

    for with_r in (False, True):
        code = "da-epoch-r" if with_r else "da-epoch"
        name = "DA-EPOCH-R" if with_r else "DA-EPOCH"
        reg = Regimen(
            code=code,
            name_sk=name,
            primary_domain=domain_hem,
            cycle_length_days=21,
            status=RegimenStatus.NEEDS_VERIFICATION,
            supports_dose_level_adjustment=True,
            source_file="ChemoThonHem.py:DA_EPOCH (no JSON — hardcoded, Wilson protocol)",
        )
        seq = 0
        if with_r:
            reg.drugs.append(RegimenDrug(drug=d("rituximab"), sequence_order=seq, dose_value=375,
                                          dose_unit_type=DoseUnitType.BSA_MG_M2, day_pattern="D1",
                                          instruction_sk="v 500ml FR i.v. D1"))
            seq += 1
        reg.drugs += [
            RegimenDrug(drug=d("etoposide"), sequence_order=seq, dose_value=50, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        scales_with_dose_level=True, day_pattern="D1-D4 (96h kontinuálna infúzia)",
                        instruction_sk="súčasť 96h kontinuálnej infúzie s doxorubicínom a vinkristínom v 1000ml FR i.v."),
            RegimenDrug(drug=d("doxorubicin"), sequence_order=seq + 1, dose_value=10, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        scales_with_dose_level=True, day_pattern="D1-D4 (96h kontinuálna infúzia)",
                        instruction_sk="súčasť 96h kontinuálnej infúzie s etopozidom a vinkristínom v 1000ml FR i.v."),
            RegimenDrug(drug=d("vincristine"), sequence_order=seq + 2, dose_value=0.4, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        day_pattern="D1-D4 (96h kontinuálna infúzia, BEZ stropu)",
                        instruction_sk="súčasť 96h kontinuálnej infúzie s etopozidom a doxorubicínom v 1000ml FR i.v."),
            RegimenDrug(drug=d("cyclophosphamide"), sequence_order=seq + 3, dose_value=750, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        scales_with_dose_level=True, day_pattern="D5", instruction_sk="v 500ml FR i.v./30-60 min"),
            RegimenDrug(drug=d("prednisone"), sequence_order=seq + 4, dose_value=60, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        day_pattern="D1-D5 (2x denne)", instruction_sk="p.o. 2x denne D1-D5"),
        ]
        reg.premedications = [RegimenPremedication(note_sk=(
            "Palonosetron 0.5mg/Netupitant 300mg (Akynzeo) p.o. 1h pred chemo, Dexametazón 12mg i.v., "
            "Pantoprazol 40mg p.o."
            + (" Pred rituximabom: Hydrocortison 100mg i.v., Dithiaden 1amp i.v., Paracetamol 1g p.o." if with_r else "")
        ))]
        reg.dose_modifications = [
            RegimenDoseModification(
                trigger_condition="ANC nadir ≥ 0.5 ×10⁹/L (nikdy nižšie), monitorované 2x týždenne z predchádzajúceho cyklu",
                action=DoseModificationAction.INCREASE,
                note="Zvýš o 1 dose level (faktor x1.2). Upravujú sa len etopozid, doxorubicín a cyklofosfamid; "
                "vinkristín a prednizón ostávajú fixné.",
            ),
            RegimenDoseModification(
                trigger_condition="ANC nadir < 0.5 ×10⁹/L pri 1-2 meraniach",
                action=DoseModificationAction.HOLD,
                note="Rovnaký dose level (bez zmeny).",
            ),
            RegimenDoseModification(
                trigger_condition="ANC nadir < 0.5 ×10⁹/L pri ≥3 meraniach ALEBO trombocyty < 25 ×10⁹/L",
                action=DoseModificationAction.REDUCE,
                note="Zníž o 1 dose level (faktor /1.2). Cyklus 1 = vždy level 1.",
            ),
        ]
        regimens.append(reg)

    notes.add(
        "DHAP, R-DHAP, DA-EPOCH and DA-EPOCH-R have no backing data/*.json file in the legacy app — they are "
        "fully hardcoded in ChemoThonHem.py (functions DHAP/RDHAP/DA_EPOCH). Hand-migrated directly from that "
        "source for this pass; please verify against the live app since no JSON file exists to diff against."
    )
    return regimens


DOSE_LEVEL_SIBLING_RE = re.compile(r"^([a-zA-Z]+?)(\d+)\.json$")


def link_dose_level_siblings(regimens_by_domain: dict[str, list[Regimen]], notes: Notes):
    """Best-effort: link e.g. ribociclib400.json to ribociclib.json as a dose
    reduction variant. Heuristic filename-pattern matching only — not
    clinically authoritative, flagged for manual verification."""
    for domain_code, regimens in regimens_by_domain.items():
        by_source = {r.source_file: r for r in regimens if r.source_file}
        for regimen in regimens:
            if not regimen.source_file:
                continue
            m = DOSE_LEVEL_SIBLING_RE.match(regimen.source_file)
            if not m:
                continue
            base, digits = m.groups()
            base_file = f"{base}.json"
            primary = by_source.get(base_file)
            if primary and primary is not regimen:
                regimen.dose_level_label = f"{digits}mg variant"
                notes.add(
                    f"{regimen.source_file} ({domain_code}): heuristically linked as a dose-level variant of "
                    f"{base_file} based on filename pattern only — verify this is clinically correct."
                )
                regimen._dose_reduction_of_source = primary  # temp attribute, resolved by caller


def enrich_english_from_aggregates(data_dir: Path, regimens_by_source: dict[str, list[Regimen]], notes: Notes):
    matched = 0
    total = 0
    for fname in sorted(AGGREGATE_ENG_FILES):
        path = data_dir / fname
        if not path.exists():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            notes.add(f"{fname}: invalid JSON, skipped for EN enrichment.")
            continue
        entries = raw if isinstance(raw, list) else raw.get("chemotherapies", [])
        for entry in entries:
            total += 1
            drug_names = {
                (c.get("Name") or "").strip().lower()
                for c in entry.get("Chemo", entry.get("chemo", []))
                if c.get("Name")
            }
            if not drug_names:
                continue
            candidates = []
            for source_file, regs in regimens_by_source.items():
                for reg in regs:
                    reg_names = {rd.drug.inn_name for rd in reg.drugs}
                    if drug_names and drug_names == reg_names:
                        candidates.append(reg)
            if len(candidates) == 1:
                matched += 1
                reg = candidates[0]
                name_en = entry.get("Name") or entry.get("name")
                if name_en:
                    reg.name_en = name_en
                instrs = entry.get("Day1", entry.get("day1", {})).get(
                    "Instructions", entry.get("Instructions", [])
                )
                instrs_by_name = {
                    (i.get("Name") or "").strip().lower(): (i.get("Instruction") or i.get("Inst") or "")
                    for i in instrs
                }
                for rd in reg.drugs:
                    en_text = instrs_by_name.get(rd.drug.inn_name)
                    if en_text:
                        rd.instruction_en = en_text
    if total:
        notes.add(
            f"EN enrichment overall: {matched}/{total} aggregate entries matched an unambiguous regimen by "
            "drug-name-set and got name_en/instruction_en populated. Unmatched entries were left SK-only — "
            "the aggregate ENG files have their own schema drift (Inst vs Instruction, NC vs NextCycle vs nc, "
            "one file with no wrapper key) which made a fully automated 1:1 match unsafe; manual reconciliation "
            "recommended for the remainder."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="../data", help="Path to the legacy data/ directory")
    parser.add_argument("--sk-source-dir", default="..", help="Path to the repo root (ChemoThonXxx.py files)")
    parser.add_argument("--report-path", default="migration_report.md")
    parser.add_argument("--database-url", default=None, help="Overrides CHEMOTHON_DATABASE_URL / config default")
    args = parser.parse_args()

    data_dir = Path(args.data_dir).resolve()
    sk_source_dir = Path(args.sk_source_dir).resolve()
    report_path = Path(args.report_path).resolve()

    from sqlalchemy.orm import sessionmaker

    engine = make_engine(args.database_url)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    notes = Notes()
    excluded_report: list[str] = []
    manual_incomplete_report: list[str] = []
    migrated_report: list[str] = []
    combo_report: list[str] = []

    domain_objs: dict[str, Domain] = {}
    for code, name_sk, name_en in DOMAINS:
        domain = Domain(code=code, name_sk=name_sk, name_en=name_en)
        session.add(domain)
        domain_objs[code] = domain

    drugs_cache: dict[str, Drug] = {}
    file_domain_map = discover_file_domain_map(sk_source_dir)

    cbdca_lookup = {(f, dom): code for f, dom, code in CBDCA_COMBO}
    ddp_lookup = {(f, dom): (dose, code) for f, dom, dose, code in DDP_COMBO}

    all_data_files = sorted(p.name for p in data_dir.glob("*.json"))
    all_files_including_stray = sorted(p.name for p in data_dir.iterdir() if p.is_file() and p.name != ".DS_Store")

    regimens_by_domain: dict[str, list[Regimen]] = {code: [] for code, _, _ in DOMAINS}
    regimens_by_source: dict[str, list[Regimen]] = {}

    accounted_for: set[str] = set()

    for fname in all_files_including_stray:
        if fname in EXCLUDED_FILES:
            excluded_report.append(f"- `{fname}` — {EXCLUDED_FILES[fname]}")
            accounted_for.add(fname)
            continue

    for fname in all_data_files:
        if fname in EXCLUDED_FILES:
            continue
        if fname in AGGREGATE_ENG_FILES:
            excluded_report.append(f"- `{fname}` — used only for the EN-enrichment pass, see report footer, not migrated as its own regimen.")
            accounted_for.add(fname)
            continue
        if fname in IMMUNOTHERAPY_FILES:
            accounted_for.add(fname)
            continue  # handled specially below

        accounted_for.add(fname)
        try:
            data = json.loads((data_dir / fname).read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            excluded_report.append(f"- `{fname}` — invalid JSON, skipped.")
            continue

        domains_for_file = file_domain_map.get(fname, [])
        if not domains_for_file:
            domains_for_file = ["UNK"]
            notes.add(f"{fname}: not referenced by any ChemoThonXxx.py module found — migrated under domain=UNK, needs manual domain assignment.")

        for domain_code in domains_for_file:
            domain = domain_objs[domain_code]

            if (fname, domain_code) in cbdca_lookup:
                code = cbdca_lookup[(fname, domain_code)]
            elif (fname, domain_code) in ddp_lookup:
                code = ddp_lookup[(fname, domain_code)][1]
            elif len(domains_for_file) == 1:
                code = slugify(fname[:-5])
            else:
                code = f"{slugify(fname[:-5])}-{domain_code.lower()}"

            regimen = parse_standard_regimen(data, fname, code, domain, drugs_cache, notes)
            if regimen is None:
                continue

            if (fname, domain_code) in cbdca_lookup:
                add_synthesized_carboplatin(regimen, drugs_cache, notes, fname)
                combo_report.append(f"- `{fname}` ({domain_code}) -> `{code}`: + synthesized carboplatin (Calvert)")
            elif (fname, domain_code) in ddp_lookup:
                ddp_dose, _ = ddp_lookup[(fname, domain_code)]
                add_synthesized_cisplatin(regimen, drugs_cache, ddp_dose, notes, fname)
                combo_report.append(f"- `{fname}` ({domain_code}) -> `{code}`: + synthesized cisplatin {ddp_dose}mg/m2")

            if (fname, domain_code) in CONTINUOUS_5FU_COMBO:
                dos5FU, dos15FU, day5FU, day15FU = CONTINUOUS_5FU_COMBO[(fname, domain_code)]
                add_synthesized_continuous_5fu(regimen, drugs_cache, dos5FU, dos15FU, day5FU, day15FU, notes, fname)
                combo_report.append(f"- `{fname}` ({domain_code}) -> `{code}`: + synthesized continuous-infusion 5-FU")

            if (fname, domain_code) in MANUAL_INCOMPLETE_NOTES:
                regimen.status = RegimenStatus.INCOMPLETE
                note = MANUAL_INCOMPLETE_NOTES[(fname, domain_code)]
                manual_incomplete_report.append(f"- `{fname}` ({domain_code}) -> `{code}`: {note}")

            session.add(regimen)
            regimens_by_domain[domain_code].append(regimen)
            regimens_by_source.setdefault(fname, []).append(regimen)
            migrated_report.append(f"- `{fname}` ({domain_code}) -> `{code}`")

    # Immunotherapy (separate schema)
    if (data_dir / "Immunotherapy.json").exists():
        imm_data = json.loads((data_dir / "Immunotherapy.json").read_text(encoding="utf-8"))
        imm_regimens = parse_immunotherapy(imm_data, domain_objs["IMM"], drugs_cache, notes)
        for r in imm_regimens:
            session.add(r)
            regimens_by_domain["IMM"].append(r)
        migrated_report.append(f"- `Immunotherapy.json` -> {len(imm_regimens)} regimens under domain IMM")

    # Hand-seeded hematology regimens with no backing JSON
    hem_regimens = build_hardcoded_hem_regimens(domain_objs["HEM"], drugs_cache, notes)
    for r in hem_regimens:
        session.add(r)
        regimens_by_domain["HEM"].append(r)
    migrated_report.append(f"- ChemoThonHem.py (hardcoded, no JSON) -> {len(hem_regimens)} regimens (DHAP, R-DHAP, DA-EPOCH, DA-EPOCH-R)")

    link_dose_level_siblings(regimens_by_domain, notes)
    enrich_english_from_aggregates(data_dir, regimens_by_source, notes)

    session.flush()
    # Resolve dose_reduction_of_id now that primaries have ids
    for regs in regimens_by_domain.values():
        for r in regs:
            primary = getattr(r, "_dose_reduction_of_source", None)
            if primary is not None:
                r.dose_reduction_of_id = primary.id

    session.commit()

    unaccounted = set(all_data_files) - accounted_for
    for fname in unaccounted:
        excluded_report.append(f"- `{fname}` — ERROR: not processed by any code path, please investigate.")

    write_report(
        report_path,
        total_files=len(all_data_files),
        migrated_report=migrated_report,
        combo_report=combo_report,
        manual_incomplete_report=manual_incomplete_report,
        excluded_report=excluded_report,
        notes=notes,
        regimens_by_domain=regimens_by_domain,
    )
    print(f"Migration complete. {sum(len(v) for v in regimens_by_domain.values())} regimens created.")
    print(f"Report written to {report_path}")
    session.close()


def write_report(path: Path, *, total_files, migrated_report, combo_report, manual_incomplete_report,
                  excluded_report, notes, regimens_by_domain):
    lines = ["# ChemoThon legacy data migration report", ""]
    lines.append(f"Source files considered in `data/`: **{total_files}**")
    lines.append("")
    lines.append("## Regimens created, by domain")
    for domain_code, regs in regimens_by_domain.items():
        if regs:
            lines.append(f"- **{domain_code}**: {len(regs)} regimens")
    incomplete_count = sum(1 for regs in regimens_by_domain.values() for r in regs if r.status == RegimenStatus.INCOMPLETE)
    lines.append("")
    lines.append(f"Total regimens: **{sum(len(v) for v in regimens_by_domain.values())}** "
                 f"({incomplete_count} marked status=incomplete)")
    lines.append("")
    lines.append(
        "**Every migrated regimen defaults to `status=needs_verification`** regardless of how well-cited the "
        "source file was — this migration does not itself assert clinical review; that determination is "
        "Filip's to make via `POST /regimens/{id}/review` once he's confirmed the migration preserved the "
        "content correctly."
    )
    lines.append("")

    lines.append("## Excluded files (not migrated)")
    lines.extend(excluded_report or ["(none)"])
    lines.append("")

    lines.append("## Regimens requiring manual, code-level completion (status=incomplete)")
    lines.append(
        "These files' *own* structured content migrated, but a companion drug (platinum agent, trastuzumab, "
        "bevacizumab, encorafenib...) is computed by bespoke Python logic in the legacy app that this automated "
        "migration could not safely reproduce without guessing at clinical intent. Each needs manual completion "
        "in the new system before clinical use:"
    )
    lines.extend(manual_incomplete_report or ["(none)"])
    lines.append("")

    lines.append("## Programmatically synthesized platinum-agent combos")
    lines.append(
        "These files are combined at runtime with cisplatin (chemo_utils.ChemoDDP) or carboplatin/Calvert "
        "(chemo_utils.ChemoCBDCA) in the legacy app. Both are simple, deterministic, shared functions (no "
        "clinical judgement varies by file), so the combination was reproduced automatically. Flagged here for "
        "spot-check, not because the transformation itself is in doubt:"
    )
    lines.extend(combo_report or ["(none)"])
    lines.append("")

    lines.append("## All migrated files -> regimen code")
    lines.extend(migrated_report)
    lines.append("")

    lines.append("## Notes and caveats")
    lines.extend(f"- {n}" for n in notes)
    lines.append("")

    lines.append("## Methodology")
    lines.append(
        "- Domain assignment was derived by regex-scanning each ChemoThonXxx.py module's source for "
        "`\"<file>.json\"` literals (see `discover_file_domain_map`), not a hand-transcribed table — "
        "reproducible and auditable, but only as complete as the regex's literal-string matches; any file "
        "referenced only via a dynamically-built variable (not a string literal) would be missed and would "
        "fall back to domain=UNK.\n"
        "- Platinum-combo detection (CBDCA_COMBO / DDP_COMBO) was built from a targeted grep of "
        "`ChemoCBDCA(`/`ChemoDDP(` call sites across the 9 SK domain modules, not an exhaustive review of "
        "every `Chemo()`/`ChemoMass()` call site for the same filenames — it's possible a file used in a "
        "platinum combo in one domain is *also* used as a plain BSA regimen elsewhere without having been "
        "caught here; recommend a follow-up QA pass.\n"
        "- Drug-class tagging (for the ADC/immunotherapy/hormone/targeted cross-cutting filters) is a static "
        "keyword list against the drug's INN name, not a clinical classification — good enough for UI "
        "filtering, not to be relied on for anything clinical.\n"
        "- Dose-level sibling linking (e.g. ribociclib.json/ribociclib400.json) is a filename-pattern heuristic "
        "only, flagged per-instance above; verify each one.\n"
        "- English-language enrichment from the aggregate chemotherapy*ENG.json files matches by exact "
        "drug-name-set overlap only; ambiguous or unmatched entries were left SK-only rather than risk "
        "attaching the wrong translation to a regimen (counts above).\n"
        "- Out of scope, untouched: SurvivoThon/, MDMColorectal/, MDMGyn/, MDMHaematology/, MDMMamma/, "
        "MDMSarcomaNET/, NOUThon/ (separate products in the same repo) and dead/orphaned Python files "
        "(ChemoThon.py, Crc.py, GC_NOU.py, extensionless ChemoThonHan/ChemoThonSne, top-level pertuzumab.json)."
    )

    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
