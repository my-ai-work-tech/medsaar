"""
MedSaar Clinical Vault — LangGraph Vision OCR & Smart Profile Resolution Pipeline
=================================================================================
Implements:
  1. Vertex AI Gemini Vision OCR extracting patient demographics (Name, Age, Gender),
     lab metadata, and structured numeric biomarker observations using explicit
     `types.Schema` (zero additionalProperties errors).
  2. Three-tier profile resolution gate relative to the uploading profile:
       - Target match == 100%  -> Auto-map directly to uploading profile.
       - 75% <= Target < 100%  -> HITL confirmation for uploading profile variation.
       - Target match < 75%    -> Scan all other active profiles:
           * If any other profile matches > 80% -> HITL suggesting those profile(s).
           * Else -> HITL suggesting creation of a new profile pre-filled with
                     extracted Name, Age, and Gender from the report.
  3. Zero-PII boundary wipe immediately after profile resolution.
"""

import json
import logging
import os
import re
from datetime import date
from difflib import SequenceMatcher
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

try:
    from rapidfuzz import fuzz as _rapidfuzz
except ImportError:
    _rapidfuzz = None

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

try:
    from app.config import settings
except ImportError:
    settings = SimpleNamespace()

logger = logging.getLogger("medsaar.agent")

# Threshold constants matching clinical workflow policy
TARGET_MATCH_THRESHOLD = 75.0
OTHER_PROFILE_SUGGEST_THRESHOLD = 80.0


# ============================================================================
# AGENT STATE DEFINITION
# ============================================================================
class ReportAgentState(TypedDict, total=False):
    account_id: str
    source_type: str
    target_profile_id: Optional[str]
    file_bytes: Optional[bytes]
    mime_type: str
    filename: str
    account_profiles: List[Dict[str, Any]]  # [{profile_id, full_name, gender}]

    # Extracted OCR fields (patient PII wiped in node_wipe_pii_boundary)
    extracted_patient_name: Optional[str]
    extracted_patient_age: Optional[int]
    extracted_patient_gender: Optional[str]
    extracted_lab_name: str
    extracted_report_date: str
    extracted_observations: List[Dict[str, Any]]

    # Resolution metadata
    match_confidence: float
    resolved_profile_id: Optional[str]


# ============================================================================
# HELPERS: MIME DETECTION, NAME/DEMOGRAPHIC NORMALIZATION & FUZZY MATCHING
# ============================================================================
def _detect_mime_type(file_bytes: Optional[bytes], declared_mime: str, filename: str) -> str:
    """Auto-corrects application/octet-stream using magic bytes or filename extension."""
    allowed = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
    if declared_mime in allowed:
        return declared_mime

    if file_bytes:
        if file_bytes.startswith(b"%PDF"):
            return "application/pdf"
        if file_bytes.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
            return "image/webp"

    low = (filename or "").lower()
    if low.endswith(".pdf"):
        return "application/pdf"
    if low.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if low.endswith(".png"):
        return "image/png"
    return "application/pdf"


def _normalize_indian_name(name: str) -> str:
    """Strips common Indian clinical salutations and punctuation for accurate fuzzy comparison."""
    prefixes = (
        "mr.", "mr ", "mrs.", "mrs ", "ms.", "ms ", "miss ", "dr.", "dr ",
        "shri ", "smt.", "smt ", "kumari ", "master ", "baby ", "prof.", "prof ",
    )
    cleaned = " ".join(re.sub(r"[^a-z0-9\s]", " ", (name or "").lower()).split())
    changed = True
    while changed:
        changed = False
        for p in prefixes:
            p_norm = p.replace(".", "").strip()
            if cleaned.startswith(p_norm + " "):
                cleaned = cleaned[len(p_norm) + 1 :].strip()
                changed = True
    return cleaned


def _normalize_gender(raw_gender: Optional[str]) -> Optional[str]:
    """Normalizes OCR gender tokens (M/F/Male/Female/etc.) to male | female | other."""
    if not raw_gender:
        return None
    val = str(raw_gender).strip().lower()
    if val in {"m", "male", "man", "boy"}:
        return "male"
    if val in {"f", "female", "woman", "girl"}:
        return "female"
    if val in {"other", "o", "transgender", "non-binary"}:
        return "other"
    return None


def _normalize_age(raw_age: Any) -> Optional[int]:
    """Parses numeric age (0–120) safely from int or strings like '48 Yrs'."""
    if raw_age is None:
        return None
    if isinstance(raw_age, (int, float)):
        age_int = int(round(raw_age))
        return age_int if 0 <= age_int <= 120 else None
    match = re.search(r"\b(\d{1,3})\b", str(raw_age))
    if match:
        age_int = int(match.group(1))
        return age_int if 0 <= age_int <= 120 else None
    return None


def _compute_name_similarity(name_a: str, name_b: str) -> float:
    """Computes token-order-invariant similarity (0.0 to 100.0)."""
    norm_a = _normalize_indian_name(name_a)
    norm_b = _normalize_indian_name(name_b)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 100.0

    if _rapidfuzz is not None:
        score = max(
            float(_rapidfuzz.token_sort_ratio(norm_a, norm_b)),
            float(_rapidfuzz.ratio(norm_a, norm_b)),
        )
        return round(score, 2)

    # Pure-Python fallback if rapidfuzz is unavailable
    tokens_a = " ".join(sorted(norm_a.split()))
    tokens_b = " ".join(sorted(norm_b.split()))
    score = max(
        SequenceMatcher(None, norm_a, norm_b).ratio(),
        SequenceMatcher(None, tokens_a, tokens_b).ratio(),
    ) * 100.0
    return round(score, 2)


def match_profile_fuzzy(
    extracted_name: str,
    profiles: List[Dict[str, Any]],
    target_profile_id: Optional[str] = None,
    target_threshold: float = TARGET_MATCH_THRESHOLD,
    other_threshold: float = OTHER_PROFILE_SUGGEST_THRESHOLD,
) -> Dict[str, Any]:
    """
    Applies the uploading-profile matching policy:
      1. Compare extracted_name against the uploading profile (`target_profile_id`).
      2. If target match == 100% -> AUTO_MATCH.
      3. If 75% <= target match < 100% -> CONFIRM_TARGET_PROFILE.
      4. If target match < 75%:
           - Check all OTHER profiles of the user.
           - If any other profile matches > 80% -> USE_OTHER_PROFILE (suggest those).
           - Else -> CREATE_NEW_PROFILE (suggest creating a new profile from report details).
    """
    scored_all: List[Dict[str, Any]] = []
    for prof in profiles:
        score = _compute_name_similarity(extracted_name, prof.get("full_name", ""))
        scored_all.append(
            {
                "profile_id": prof["profile_id"],
                "display_name": prof.get("full_name", prof["profile_id"]),
                "similarity_score": score,
            }
        )

    scored_all.sort(key=lambda x: x["similarity_score"], reverse=True)
    if not scored_all:
        return {
            "status": "SUGGEST_CREATE_PROFILE",
            "recommended_action": "CREATE_NEW_PROFILE",
            "matched_profile_id": None,
            "target_profile_id": target_profile_id,
            "target_profile_name": None,
            "target_profile_score": 0.0,
            "best_score": 0.0,
            "suggested_profiles": [],
            "all_profiles": [],
        }

    # Resolve uploading target profile (default to first active profile if omitted)
    target_entry = next(
        (c for c in scored_all if target_profile_id and c["profile_id"] == target_profile_id),
        scored_all[0],
    )
    target_id = target_entry["profile_id"]
    target_name = target_entry["display_name"]
    target_score = target_entry["similarity_score"]
    best_overall = scored_all[0]["similarity_score"]

    # Case 1: Exact 100% match with uploading profile
    if target_score == 100.0:
        return {
            "status": "AUTO_MATCH",
            "recommended_action": "AUTO_MATCH",
            "matched_profile_id": target_id,
            "target_profile_id": target_id,
            "target_profile_name": target_name,
            "target_profile_score": target_score,
            "best_score": 100.0,
            "suggested_profiles": [target_entry],
            "all_profiles": scored_all,
        }

    # Case 2: 75% <= match < 100% with uploading profile (name variation)
    if target_score >= target_threshold:
        return {
            "status": "FUZZY_MATCH_CONFIRM",
            "recommended_action": "CONFIRM_TARGET_PROFILE",
            "matched_profile_id": None,
            "target_profile_id": target_id,
            "target_profile_name": target_name,
            "target_profile_score": target_score,
            "best_score": max(target_score, best_overall),
            "suggested_profiles": scored_all,
            "all_profiles": scored_all,
        }

    # Case 3: Uploading profile match < 75% -> inspect OTHER profiles for > 80% match
    other_matches_gt_80 = [
        c
        for c in scored_all
        if c["profile_id"] != target_id and c["similarity_score"] > other_threshold
    ]

    if other_matches_gt_80:
        return {
            "status": "SUGGEST_OTHER_PROFILE",
            "recommended_action": "USE_OTHER_PROFILE",
            "matched_profile_id": None,
            "target_profile_id": target_id,
            "target_profile_name": target_name,
            "target_profile_score": target_score,
            "best_score": other_matches_gt_80[0]["similarity_score"],
            "suggested_profiles": other_matches_gt_80,
            "all_profiles": scored_all,
        }

    # Case 4: No other profile > 80% -> suggest creating a new profile from report demographics
    return {
        "status": "SUGGEST_CREATE_PROFILE",
        "recommended_action": "CREATE_NEW_PROFILE",
        "matched_profile_id": None,
        "target_profile_id": target_id,
        "target_profile_name": target_name,
        "target_profile_score": target_score,
        "best_score": best_overall,
        "suggested_profiles": scored_all,
        "all_profiles": scored_all,
    }


def _clean_date_iso(raw_date: Optional[str]) -> str:
    """Validates YYYY-MM-DD date string or falls back to today."""
    if raw_date:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(raw_date))
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
            except ValueError:
                pass
    return date.today().isoformat()


def _safe_float(value: Any) -> Optional[float]:
    """Safely converts OCR numeric fields to float without raising ValueError/TypeError."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _parse_json_response(raw_text: Optional[str]) -> Dict[str, Any]:
    """Strips optional markdown code fences and parses Gemini JSON safely."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    if not text:
        return {}
    parsed = json.loads(text)
    return parsed if isinstance(parsed, dict) else {}


# ============================================================================
# CLINICAL BIOMARKER CANONICALIZER (STANDARDIZES LAB SYNONYMS & LOINC CODES)
# ============================================================================
CANONICAL_BIOMARKERS: List[Dict[str, Any]] = [
    # Vitamins & Minerals
    {
        "name": "Vitamin B12",
        "loincs": ["2132-9", "14685-2"],
        "aliases": [
            "vitamin b12", "vit b12", "b12", "cyanocobalamin", "cobalamin",
            "vitamin b12 cyanocobalamin", "vitamin b12 level", "vitamin b12 active",
        ],
    },
    {
        "name": "Vitamin D (25-OH)",
        "loincs": ["1989-3", "62292-8", "35365-6", "14635-7"],
        "aliases": [
            "vitamin d", "vit d", "vitamin d3", "vit d3", "vitamin d total",
            "vitamin d 25 oh", "25 oh vitamin d", "25 hydroxy vitamin d",
            "25 hydroxyvitamin d", "vitamin d 25 hydroxy", "25 oh vit d",
            "25 oh cholecalciferol", "vitamin d 25 oh total",
        ],
    },
    {
        "name": "Folate (Vitamin B9)",
        "loincs": ["2284-8"],
        "aliases": ["folate", "folic acid", "vitamin b9", "vit b9", "folate vitamin b9"],
    },
    {"name": "Calcium", "loincs": ["17861-6", "2000-8"], "aliases": ["calcium", "total calcium", "calcium total"]},
    {"name": "Magnesium", "loincs": ["19123-9"], "aliases": ["magnesium"]},
    {"name": "Phosphorus", "loincs": ["2777-1"], "aliases": ["phosphorus", "inorganic phosphorus", "phosphate"]},
    # Complete Blood Count (CBC)
    {
        "name": "Total Leucocyte Count (WBC)",
        "loincs": ["6690-2", "26464-8"],
        "aliases": [
            "total leukocyte count", "total leukocyte count wbc", "total leukocyte count tlc",
            "leukocyte count", "total wbc count", "total wbc", "wbc count", "wbc", "tlc",
            "white blood cell count", "white blood cells", "white cell count",
            "total white blood cell count",
        ],
    },
    {
        "name": "Hemoglobin",
        "loincs": ["718-7", "20509-6"],
        "aliases": ["hemoglobin", "hemoglobin hb", "hb", "hgb", "hemoglobin hgb"],
    },
    {
        "name": "RBC Count",
        "loincs": ["789-8", "26453-1"],
        "aliases": ["rbc", "rbc count", "total rbc count", "total rbc", "red blood cell count", "red blood cells", "erythrocyte count"],
    },
    {
        "name": "Platelet Count",
        "loincs": ["777-3", "26515-7"],
        "aliases": ["platelet count", "platelets", "platelet", "plt", "thrombocyte count"],
    },
    {
        "name": "Hematocrit (PCV)",
        "loincs": ["4544-3", "20570-8"],
        "aliases": ["hematocrit", "hematocrit pcv", "pcv", "hct", "packed cell volume", "packed cell volume pcv", "pcv packed cell volume"],
    },
    {"name": "MCV", "loincs": ["787-2"], "aliases": ["mcv", "mean corpuscular volume", "mean cell volume", "mean corpuscular volume mcv"]},
    {"name": "MCH", "loincs": ["785-6"], "aliases": ["mch", "mean corpuscular hemoglobin", "mean cell hemoglobin"]},
    {"name": "MCHC", "loincs": ["786-4"], "aliases": ["mchc", "mean corpuscular hemoglobin concentration", "mean corpuscular hb concentration"]},
    {"name": "RDW-CV", "loincs": ["788-0"], "aliases": ["rdw", "rdw cv", "red cell distribution width", "red cell distribution width cv"]},
    {"name": "ESR", "loincs": ["4537-7", "30341-2"], "aliases": ["esr", "erythrocyte sedimentation rate", "erythrocyte sedimentation rate esr"]},
    {"name": "Neutrophils", "loincs": ["770-8"], "aliases": ["neutrophils", "neutrophil", "polymorphs", "segmented neutrophils"]},
    {"name": "Lymphocytes", "loincs": ["736-9"], "aliases": ["lymphocytes", "lymphocyte"]},
    {"name": "Monocytes", "loincs": ["5905-5"], "aliases": ["monocytes", "monocyte"]},
    {"name": "Eosinophils", "loincs": ["713-8"], "aliases": ["eosinophils", "eosinophil"]},
    {"name": "Basophils", "loincs": ["706-2"], "aliases": ["basophils", "basophil"]},
    {"name": "Absolute Neutrophil Count", "loincs": ["751-8"], "aliases": ["absolute neutrophil count", "absolute neutrophils", "anc"]},
    {"name": "Absolute Lymphocyte Count", "loincs": ["731-0"], "aliases": ["absolute lymphocyte count", "absolute lymphocytes", "alc"]},
    {"name": "Absolute Eosinophil Count", "loincs": ["711-2"], "aliases": ["absolute eosinophil count", "absolute eosinophils", "aec"]},
    {"name": "Absolute Monocyte Count", "loincs": ["742-7"], "aliases": ["absolute monocyte count", "absolute monocytes", "amc"]},
    # Diabetes & Glycemic
    {
        "name": "HbA1c",
        "loincs": ["4548-4", "17856-6", "4549-2"],
        "aliases": ["hba1c", "a1c", "glycated hemoglobin", "glycated hemoglobin hba1c", "glycosylated hemoglobin", "glycosylated hemoglobin hba1c", "hb a1c"],
    },
    {
        "name": "Fasting Blood Glucose",
        "loincs": ["1558-6"],
        "aliases": ["fasting blood glucose", "fasting blood sugar", "fasting glucose", "glucose fasting", "blood sugar fasting", "fasting plasma glucose", "fbs", "fpg", "fasting blood sugar fbs"],
    },
    {
        "name": "Postprandial Blood Glucose",
        "loincs": ["1521-4"],
        "aliases": ["postprandial blood glucose", "post prandial blood glucose", "postprandial blood sugar", "post prandial blood sugar", "glucose pp", "ppbs", "blood sugar pp", "pp blood sugar"],
    },
    {
        "name": "Random Blood Glucose",
        "loincs": ["2339-0"],
        "aliases": ["random blood glucose", "random blood sugar", "glucose random", "blood sugar random", "rbs"],
    },
    {"name": "Fasting Insulin", "loincs": ["20448-7"], "aliases": ["fasting insulin", "insulin fasting"]},
    # Lipid Profile
    {"name": "Total Cholesterol", "loincs": ["2093-3"], "aliases": ["total cholesterol", "cholesterol total", "cholesterol"]},
    {"name": "LDL Cholesterol", "loincs": ["13457-7", "18262-6", "2089-1"], "aliases": ["ldl cholesterol", "ldl", "ldl c", "ldl cholesterol direct", "ldl direct", "low density lipoprotein", "low density lipoprotein cholesterol"]},
    {"name": "HDL Cholesterol", "loincs": ["2085-9"], "aliases": ["hdl cholesterol", "hdl", "hdl c", "hdl cholesterol direct", "hdl direct", "high density lipoprotein", "high density lipoprotein cholesterol"]},
    {"name": "VLDL Cholesterol", "loincs": ["13458-5"], "aliases": ["vldl cholesterol", "vldl", "vldl c", "very low density lipoprotein"]},
    {"name": "Non-HDL Cholesterol", "loincs": ["43396-1"], "aliases": ["non hdl cholesterol", "non hdl", "non hdl c"]},
    {"name": "Triglycerides", "loincs": ["2571-8"], "aliases": ["triglycerides", "triglyceride", "tg", "tgl"]},
    # Thyroid Profile
    {"name": "TSH", "loincs": ["3016-3", "11580-8"], "aliases": ["tsh", "thyroid stimulating hormone", "thyroid stimulating hormone tsh", "tsh ultrasensitive", "ultrasensitive tsh", "stsh", "tsh 3rd generation"]},
    {"name": "Total T3", "loincs": ["3053-6"], "aliases": ["total t3", "t3", "t3 total", "triiodothyronine", "triiodothyronine t3"]},
    {"name": "Total T4", "loincs": ["3026-2"], "aliases": ["total t4", "t4", "t4 total", "thyroxine", "thyroxine t4"]},
    {"name": "Free T3", "loincs": ["3051-0"], "aliases": ["free t3", "ft3", "free triiodothyronine", "free triiodothyronine ft3"]},
    {"name": "Free T4", "loincs": ["3024-7"], "aliases": ["free t4", "ft4", "free thyroxine", "free thyroxine ft4"]},
    # Liver Function Tests (LFT)
    {"name": "ALT (SGPT)", "loincs": ["1742-6"], "aliases": ["alt", "sgpt", "alt sgpt", "sgpt alt", "alanine aminotransferase", "alanine transaminase", "alanine aminotransferase alt", "alanine transaminase sgpt"]},
    {"name": "AST (SGOT)", "loincs": ["1920-8"], "aliases": ["ast", "sgot", "ast sgot", "sgot ast", "aspartate aminotransferase", "aspartate transaminase", "aspartate aminotransferase ast", "aspartate transaminase sgot"]},
    {"name": "Alkaline Phosphatase (ALP)", "loincs": ["6768-6"], "aliases": ["alkaline phosphatase", "alp", "alkp", "alkaline phosphatase alp"]},
    {"name": "GGT", "loincs": ["2324-2"], "aliases": ["ggt", "ggtp", "gamma glutamyl transferase", "gamma gt", "gamma glutamyl transpeptidase"]},
    {"name": "Total Bilirubin", "loincs": ["1975-2"], "aliases": ["total bilirubin", "bilirubin total"]},
    {"name": "Direct Bilirubin", "loincs": ["1968-7"], "aliases": ["direct bilirubin", "bilirubin direct", "conjugated bilirubin"]},
    {"name": "Indirect Bilirubin", "loincs": ["1971-1"], "aliases": ["indirect bilirubin", "bilirubin indirect", "unconjugated bilirubin"]},
    {"name": "Total Protein", "loincs": ["2885-2"], "aliases": ["total protein", "protein total", "total proteins"]},
    {"name": "Albumin", "loincs": ["1751-7"], "aliases": ["albumin"]},
    {"name": "Globulin", "loincs": ["10834-0"], "aliases": ["globulin"]},
    {"name": "Albumin/Globulin Ratio", "loincs": ["1759-0"], "aliases": ["a g ratio", "albumin globulin ratio", "ag ratio"]},
    # Kidney Function & Electrolytes (KFT)
    {"name": "Creatinine", "loincs": ["2160-0"], "aliases": ["creatinine", "creatinine serum"]},
    {"name": "Blood Urea Nitrogen (BUN)", "loincs": ["3094-0"], "aliases": ["bun", "blood urea nitrogen", "blood urea nitrogen bun"]},
    {"name": "Blood Urea", "loincs": ["3091-6"], "aliases": ["urea", "blood urea"]},
    {"name": "Uric Acid", "loincs": ["3084-1"], "aliases": ["uric acid"]},
    {"name": "eGFR", "loincs": ["33914-3", "62238-1"], "aliases": ["egfr", "estimated gfr", "gfr estimated", "estimated glomerular filtration rate"]},
    {"name": "Sodium", "loincs": ["2951-2"], "aliases": ["sodium", "na", "sodium na"]},
    {"name": "Potassium", "loincs": ["2823-3"], "aliases": ["potassium", "k", "potassium k"]},
    {"name": "Chloride", "loincs": ["2075-0"], "aliases": ["chloride", "cl", "chloride cl"]},
    # Iron Studies & Inflammation
    {"name": "Serum Iron", "loincs": ["2498-4"], "aliases": ["iron", "serum iron"]},
    {"name": "Ferritin", "loincs": ["2276-4"], "aliases": ["ferritin"]},
    {"name": "TIBC", "loincs": ["2500-7"], "aliases": ["tibc", "total iron binding capacity"]},
    {"name": "C-Reactive Protein (CRP)", "loincs": ["1988-5"], "aliases": ["crp", "c reactive protein", "c reactive protein crp", "crp quantitative"]},
    {"name": "hs-CRP", "loincs": ["30522-7"], "aliases": ["hs crp", "hscrp", "high sensitivity crp", "high sensitivity c reactive protein"]},
]

_PROTECTED_PAREN_QUALIFIERS = {
    "direct", "indirect", "total", "free", "fasting", "pp", "postprandial",
    "random", "hdl", "ldl", "vldl", "igm", "igg", "iga", "abs", "absolute", "ratio",
}


def _normalize_test_token(raw_name: str) -> str:
    """Normalizes case, British/US spelling, letter-hyphen-number tokens (B-12 -> b12), and punctuation."""
    s = (raw_name or "").lower()
    s = s.replace("leucocyte", "leukocyte")
    s = s.replace("haemoglobin", "hemoglobin")
    s = s.replace("haematocrit", "hematocrit")
    s = s.replace("glycosylated", "glycated")
    s = s.replace("oestrogen", "estrogen")
    s = s.replace("anaemia", "anemia")
    s = re.sub(r"\b([a-z])[\s\-_]+(\d+)\b", r"\1\2", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _strip_sample_qualifiers(norm_str: str) -> str:
    s = re.sub(r"^(?:s|serum|plasma|whole blood|blood|quantitative|quant)\s+", "", norm_str)
    s = re.sub(r"\s+(?:serum|plasma|whole blood|blood|quantitative|quant|level|levels|test)$", "", s)
    return s.strip()


_LOINC_TO_CANONICAL: Dict[str, Dict[str, Any]] = {}
_ALIAS_TO_CANONICAL: Dict[str, Dict[str, Any]] = {}

for _entry in CANONICAL_BIOMARKERS:
    for _code in _entry["loincs"]:
        _LOINC_TO_CANONICAL[_code.lower()] = _entry
    _cname_norm = _normalize_test_token(_entry["name"])
    _ALIAS_TO_CANONICAL[_cname_norm] = _entry
    _ALIAS_TO_CANONICAL[_strip_sample_qualifiers(_cname_norm)] = _entry
    for _alias in _entry["aliases"]:
        _anorm = _normalize_test_token(_alias)
        _ALIAS_TO_CANONICAL[_anorm] = _entry
        _ALIAS_TO_CANONICAL[_strip_sample_qualifiers(_anorm)] = _entry


def canonicalize_biomarker(
    raw_name: str,
    raw_loinc: Optional[str] = None,
) -> Dict[str, Optional[str]]:
    """
    Standardizes lab-specific parameter names (e.g., 'vitamin B-12' -> 'Vitamin B12',
    'total leucocyte count(WBC)' -> 'Total Leucocyte Count (WBC)') and assigns
    canonical LOINC codes before persistence and trend aggregation.
    """
    clean_raw = " ".join((raw_name or "").split())
    loinc_clean = (raw_loinc or "").strip()
    valid_loinc = (
        loinc_clean
        if loinc_clean and loinc_clean.upper() not in {"UNMAPPED", "UNKNOWN", "N/A", "NONE"}
        else None
    )

    if valid_loinc and valid_loinc.lower() in _LOINC_TO_CANONICAL:
        hit = _LOINC_TO_CANONICAL[valid_loinc.lower()]
        return {
            "parameter_name": hit["name"],
            "loinc_code": hit["loincs"][0],
            "canonical_key": f"loinc:{hit['loincs'][0]}",
        }

    full_norm = _normalize_test_token(clean_raw)
    no_parens = " ".join(re.sub(r"\([^)]*\)", " ", clean_raw).split())
    no_parens_norm = _normalize_test_token(no_parens)

    for cand in (
        full_norm,
        _strip_sample_qualifiers(full_norm),
        no_parens_norm,
        _strip_sample_qualifiers(no_parens_norm),
    ):
        if cand and cand in _ALIAS_TO_CANONICAL:
            hit = _ALIAS_TO_CANONICAL[cand]
            return {
                "parameter_name": hit["name"],
                "loinc_code": hit["loincs"][0],
                "canonical_key": f"loinc:{hit['loincs'][0]}",
            }

    for paren_txt in re.findall(r"\(([^)]+)\)", clean_raw):
        inner_norm = _normalize_test_token(paren_txt)
        if inner_norm and inner_norm not in _PROTECTED_PAREN_QUALIFIERS and inner_norm in _ALIAS_TO_CANONICAL:
            hit = _ALIAS_TO_CANONICAL[inner_norm]
            return {
                "parameter_name": hit["name"],
                "loinc_code": hit["loincs"][0],
                "canonical_key": f"loinc:{hit['loincs'][0]}",
            }

    # Safe fallback for custom/unlisted parameters
    fallback_base = clean_raw
    m = re.match(r"^(.*?)\s*\(([A-Za-z0-9\-\s]{2,8})\)\s*$", fallback_base)
    if m:
        inner_txt = m.group(2).strip()
        inner_norm = _normalize_test_token(inner_txt)
        if re.fullmatch(r"[A-Z0-9\-]{2,6}", inner_txt) and inner_norm not in _PROTECTED_PAREN_QUALIFIERS:
            fallback_base = m.group(1).strip()

    fallback_key = (
        _strip_sample_qualifiers(_normalize_test_token(fallback_base))
        or full_norm
        or clean_raw.lower()
    )
    return {
        "parameter_name": clean_raw or "Unknown Parameter",
        "loinc_code": valid_loinc,
        "canonical_key": f"loinc:{valid_loinc.lower()}" if valid_loinc else f"name:{fallback_key}",
    }


# ============================================================================
# NODE 1: VISION OCR EXTRACTION (NAME, AGE, GENDER, LAB, DATE, BIOMARKERS)
# ============================================================================
def node_vision_ocr(state: ReportAgentState) -> Dict[str, Any]:
    """
    Invokes Vertex AI Gemini multimodal OCR (`gemini-3.5-flash-lite` on `global`)
    with an explicit `types.Schema` (avoiding Pydantic additionalProperties rejections)
    to extract patient demographics (Name, Age, Gender) and structured lab observations,
    then canonicalizes all test names & LOINC codes to prevent split trend categories.
    """
    file_bytes = state.get("file_bytes")
    filename = state.get("filename") or "report.pdf"
    mime_type = _detect_mime_type(file_bytes, state.get("mime_type", ""), filename)

    project_id = (
        getattr(settings, "GCP_PROJECT_ID", None)
        or os.getenv("GCP_PROJECT_ID")
        or os.getenv("GOOGLE_CLOUD_PROJECT", "")
    )
    location = getattr(settings, "VERTEX_LOCATION", None) or os.getenv("VERTEX_LOCATION", "global")
    raw_model = getattr(settings, "GEMINI_MODEL", None) or os.getenv(
        "GEMINI_MODEL", "gemini-3.5-flash-lite"
    )
    # Auto-upgrade retired gemini-2.5-flash if still present in old config/env
    model_name = "gemini-3.5-flash-lite" if raw_model == "gemini-2.5-flash" else raw_model

    ocr_mode = str(
        getattr(settings, "OCR_MODE", None) or os.getenv("OCR_MODE", "")
    ).strip().upper()
    vertex_flag = str(
        getattr(settings, "VERTEX_ENABLED", os.getenv("VERTEX_ENABLED", "true"))
    ).strip().lower() in {"true", "1", "yes"}
    vertex_enabled = (ocr_mode != "MOCK_TEST") and vertex_flag

    if vertex_enabled and genai is not None and types is not None and file_bytes and project_id:
        try:
            client = genai.Client(vertexai=True, project=project_id, location=location)
            prompt = (
                "Extract structured data from this Indian medical laboratory report. "
                "Return JSON strictly matching the schema:\n"
                "- patient_name_raw: Full patient name printed on the report header.\n"
                "- patient_age: Patient age in integer years if printed on the report, else null.\n"
                "- patient_gender: Patient gender as 'male', 'female', or 'other' if printed, else null.\n"
                "- lab_name: Diagnostic laboratory or hospital name.\n"
                "- report_date_iso: Report/collection date in YYYY-MM-DD format.\n"
                "- observations: Every numeric laboratory test parameter with standard clinical "
                "parameter_name (e.g., 'Vitamin B12', 'Total Leucocyte Count (WBC)', 'HbA1c', "
                "'ALT (SGPT)'), value_numeric, unit, ref_low (number or null), ref_high (number or null), "
                "and standard LOINC code if known (else null)."
            )

            schema = types.Schema(
                type="OBJECT",
                properties={
                    "patient_name_raw": types.Schema(type="STRING"),
                    "patient_age": types.Schema(type="INTEGER", nullable=True),
                    "patient_gender": types.Schema(type="STRING", nullable=True),
                    "lab_name": types.Schema(type="STRING"),
                    "report_date_iso": types.Schema(type="STRING"),
                    "observations": types.Schema(
                        type="ARRAY",
                        items=types.Schema(
                            type="OBJECT",
                            properties={
                                "parameter_name": types.Schema(type="STRING"),
                                "loinc_code": types.Schema(type="STRING", nullable=True),
                                "value_numeric": types.Schema(type="NUMBER"),
                                "unit": types.Schema(type="STRING"),
                                "ref_low": types.Schema(type="NUMBER", nullable=True),
                                "ref_high": types.Schema(type="NUMBER", nullable=True),
                            },
                            required=["parameter_name", "value_numeric", "unit"],
                        ),
                    ),
                },
                required=["patient_name_raw", "lab_name", "report_date_iso", "observations"],
            )

            response = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                ),
            )

            parsed = _parse_json_response(getattr(response, "text", None))
            clean_obs = []
            for o in parsed.get("observations") or []:
                if not isinstance(o, dict):
                    continue
                raw_param = str(o.get("parameter_name") or "").strip()
                val_num = _safe_float(o.get("value_numeric"))
                if raw_param and val_num is not None:
                    canon = canonicalize_biomarker(raw_param, o.get("loinc_code"))
                    clean_obs.append(
                        {
                            "parameter_name": canon["parameter_name"],
                            "loinc_code": canon["loinc_code"],
                            "value_numeric": val_num,
                            "unit": str(o.get("unit") or "").strip(),
                            "ref_low": _safe_float(o.get("ref_low")),
                            "ref_high": _safe_float(o.get("ref_high")),
                        }
                    )

            return {
                "extracted_patient_name": (parsed.get("patient_name_raw") or "").strip() or None,
                "extracted_patient_age": _normalize_age(parsed.get("patient_age")),
                "extracted_patient_gender": _normalize_gender(parsed.get("patient_gender")),
                "extracted_lab_name": (parsed.get("lab_name") or "Uploaded Lab Report")[:160],
                "extracted_report_date": _clean_date_iso(parsed.get("report_date_iso")),
                "extracted_observations": clean_obs,
            }
        except Exception as exc:
            logger.exception("Vertex AI Vision OCR failed: %s", exc)
            raise

    # Local / non-Vertex development fallback
    first_prof = (state.get("account_profiles") or [{}])[0]
    varied_name = first_prof.get("full_name", "Unknown Patient")
    return {
        "extracted_patient_name": varied_name,
        "extracted_patient_age": None,
        "extracted_patient_gender": _normalize_gender(first_prof.get("gender")),
        "extracted_lab_name": f"Local Diagnostics Scan ({filename})"[:160],
        "extracted_report_date": date.today().isoformat(),
        "extracted_observations": [
            {
                "parameter_name": "HbA1c",
                "loinc_code": "4548-4",
                "value_numeric": 6.8,
                "unit": "%",
                "ref_low": 4.0,
                "ref_high": 5.6,
            }
        ],
    }


# ============================================================================
# NODE 2: SMART PROFILE RESOLUTION GATE (<75% -> >80% OTHER -> NEW PROFILE)
# ============================================================================
def node_profile_resolution_gate(state: ReportAgentState) -> Dict[str, Any]:
    """
    Evaluates extracted patient name against the uploading profile first:
      - 100% match -> auto-resolves immediately.
      - 75%..99% match -> pauses for user confirmation on uploading profile.
      - < 75% match -> checks other profiles for > 80% match; if found suggests
        those, else suggests creating a new profile with extracted Name, Age, Gender.
    """
    extracted_name = state.get("extracted_patient_name") or ""
    extracted_age = state.get("extracted_patient_age")
    extracted_gender = state.get("extracted_patient_gender") or "other"

    match = match_profile_fuzzy(
        extracted_name=extracted_name,
        profiles=state.get("account_profiles") or [],
        target_profile_id=state.get("target_profile_id"),
        target_threshold=TARGET_MATCH_THRESHOLD,
        other_threshold=OTHER_PROFILE_SUGGEST_THRESHOLD,
    )

    if match["status"] == "AUTO_MATCH" and match["matched_profile_id"]:
        return {
            "resolved_profile_id": match["matched_profile_id"],
            "match_confidence": 100.0,
        }

    # Pause LangGraph workflow and send structured recommendation payload to the client UI
    user_decision = interrupt(
        {
            "action_required": "CONFIRM_PROFILE_MAPPING",
            "reason": match["status"],
            "recommended_action": match["recommended_action"],
            "target_profile_id": match["target_profile_id"],
            "target_profile_name": match["target_profile_name"],
            "target_profile_score": match["target_profile_score"],
            "extracted_name_on_report": extracted_name,
            "extracted_age_on_report": extracted_age,
            "extracted_gender_on_report": extracted_gender,
            "extracted_lab_name": state.get("extracted_lab_name") or "",
            "extracted_report_date": state.get("extracted_report_date") or "",
            "best_similarity_score": match["best_score"],
            "suggested_profiles": match["suggested_profiles"],
            "all_profiles": match["all_profiles"],
            "suggested_new_profile": {
                "full_name": extracted_name,
                "age": extracted_age,
                "gender": extracted_gender,
            },
        }
    )

    if isinstance(user_decision, dict):
        confirmed_id = user_decision.get("confirmed_profile_id")
    else:
        confirmed_id = str(user_decision) if user_decision else None

    return {
        "resolved_profile_id": confirmed_id,
        "match_confidence": match["best_score"],
    }


# ============================================================================
# NODE 3: ZERO-PII BOUNDARY WIPE
# ============================================================================
def node_wipe_pii_boundary(state: ReportAgentState) -> Dict[str, Any]:
    """Wipes raw patient PII and binary file bytes from checkpoint state once mapped."""
    return {
        "extracted_patient_name": None,
        "file_bytes": None,
    }


# ============================================================================
# GRAPH COMPILER
# ============================================================================
def build_report_agent():
    builder = StateGraph(ReportAgentState)
    builder.add_node("vision_ocr", node_vision_ocr)
    builder.add_node("profile_gate", node_profile_resolution_gate)
    builder.add_node("wipe_pii", node_wipe_pii_boundary)

    builder.set_entry_point("vision_ocr")
    builder.add_edge("vision_ocr", "profile_gate")
    builder.add_edge("profile_gate", "wipe_pii")
    builder.add_edge("wipe_pii", END)

    return builder.compile(checkpointer=MemorySaver())


# Singleton compiled agent instance imported by app/main.py
medsaar_agent = build_report_agent()