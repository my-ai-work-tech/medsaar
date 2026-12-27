"""
MedSaar Clinical Vault — Complete FastAPI Backend (v19)
=======================================================
Target file path on Cloud Shell / Backend repo:
    backend/app/main.py

Built directly on top of your verified working backup (accounts/reports/security/
routes_lifecycle/otp_service bindings preserved 100%) with surgical upgrades:
  - Unified Clinical Biomarker Canonicalizer (merges variant names like Vitamin B-12 /
    Vitamin B12 and Total Leucocyte Count / WBC across legacy & new rows).
  - Full Historical Longitudinal Trends across ALL active dates tracking BOTH:
      * >= 2 total out-of-range readings (consecutive OR intermittent)
      * consecutive out-of-range streaks (backward-compatible with React UI)
  - Structured A4 Clinical Doctor PDF export (`app/services/doctor_pdf.py`)
    with native ReportLab vector trend charts, shaded normal reference bands,
    deterministic specialist routing, single-OOR watchlist, auto-chunked full
    historical matrix, and source report traceability appendix.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import asyncpg
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from google.auth.transport import requests as google_auth_requests
from google.cloud import storage
from google.oauth2 import id_token as google_id_token
from langgraph.types import Command
from pydantic import BaseModel, Field

from app import db as db_mod
from app import security as sec_mod
from app.agent_graph import medsaar_agent
from app.config import settings
from app.services.doctor_pdf import build_doctor_report_pdf

try:
    from app import otp_service as otp_mod
except ImportError:
    otp_mod = None

try:
    from app.routes_lifecycle import lifecycle_router
except ImportError:
    lifecycle_router = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("medsaar.api")

# Introspected column cache populated at startup for zero-crash schema compatibility
_TABLE_COLUMNS: Dict[str, Set[str]] = {}
# Pending LangGraph upload metadata cache (in-memory per Cloud Run warm instance)
_PENDING_UPLOADS: Dict[str, Dict[str, Any]] = {}

MANDATORY_DISCLAIMER = (
    "DISCLAIMER: AI-Generated Analytical Summary — Validate with a Verified Medical Practitioner. "
    "MedSaar does NOT diagnose diseases or recommend medications/dosages."
)

_DEFAULT_UI_PREFS: Dict[str, str] = {
    "theme": "dark",
    "font_family": "sans",
    "font_size": "md",
    "language": "en",
}

_RELATIONSHIP_LABELS: Dict[str, str] = {
    "main": "Main Profile (Self)",
    "spouse": "Spouse",
    "father": "Father",
    "mother": "Mother",
    "father_in_law": "Father-in-law",
    "mother_in_law": "Mother-in-law",
    "son": "Son",
    "daughter": "Daughter",
    "brother": "Brother",
    "sister": "Sister",
}

_UNIQUE_RELATIONSHIPS: Set[str] = {
    "main",
    "spouse",
    "father",
    "mother",
    "father_in_law",
    "mother_in_law",
}
_MALE_ONLY_RELATIONSHIPS: Set[str] = {"father", "father_in_law", "son", "brother"}
_FEMALE_ONLY_RELATIONSHIPS: Set[str] = {"mother", "mother_in_law", "daughter", "sister"}
_OLDER_THAN_MAIN_RELATIONSHIPS: Set[str] = {"father", "mother", "father_in_law", "mother_in_law"}
_YOUNGER_THAN_MAIN_RELATIONSHIPS: Set[str] = {"son", "daughter"}


def _normalize_relationship(raw: Optional[str]) -> str:
    val = re.sub(r"[\s\-]+", "_", (raw or "").strip().lower())
    return val if val in _RELATIONSHIP_LABELS else ""


def _effective_relationship(prof: Dict[str, Any], active_profiles: List[Dict[str, Any]]) -> str:
    rel = _normalize_relationship(prof.get("relationship"))
    if rel:
        return rel
    if prof.get("is_default"):
        return "main"
    if active_profiles and active_profiles[0].get("profile_id") == prof.get("profile_id"):
        if not any(
            _normalize_relationship(p.get("relationship")) == "main" or p.get("is_default")
            for p in active_profiles
        ):
            return "main"
    return ""


def _validate_family_relationships(
    existing_active_profiles: List[Dict[str, Any]],
    *,
    editing_profile_id: Optional[str],
    candidate_name: str,
    candidate_age: int,
    candidate_gender: str,
    candidate_relationship: str,
    previous_main_new_relationship: Optional[str] = None,
) -> Tuple[str, Optional[str], Optional[str]]:
    """
    Validates relationship uniqueness, gender alignment, and age hierarchy across
    ALL active profiles on the account before persisting.

    Returns:
        (normalized_relationship, old_main_profile_id_to_reassign, normalized_old_main_new_rel)
    Raises HTTPException(400) on any rule violation.
    """
    other_active = [p for p in existing_active_profiles if p["profile_id"] != editing_profile_id]
    current_main = next(
        (p for p in other_active if _effective_relationship(p, existing_active_profiles) == "main"),
        None,
    )

    rel = _normalize_relationship(candidate_relationship)
    if not rel:
        if len(other_active) == 0:
            rel = "main"
        else:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Please specify a valid relationship: main, spouse, father, mother, "
                    "father_in_law, mother_in_law, son, daughter, brother, or sister."
                ),
            )

    if len(other_active) == 0 and rel != "main":
        raise HTTPException(
            status_code=400,
            detail="The first active profile on your account must be marked as the Main Profile.",
        )

    was_editing_main = bool(editing_profile_id) and any(
        p["profile_id"] == editing_profile_id
        and _effective_relationship(p, existing_active_profiles) == "main"
        for p in existing_active_profiles
    )
    if was_editing_main and rel != "main":
        raise HTTPException(
            status_code=400,
            detail=(
                "One profile must remain the Main Profile. To change this profile's relationship, "
                "edit another family member and promote them to Main Profile first."
            ),
        )

    old_main_id: Optional[str] = None
    old_main_new_rel: Optional[str] = None

    simulated: List[Dict[str, Any]] = []
    for p in other_active:
        eff_rel = _effective_relationship(p, existing_active_profiles)
        if rel == "main" and current_main and p["profile_id"] == current_main["profile_id"]:
            reassign = _normalize_relationship(previous_main_new_relationship)
            if not reassign or reassign == "main":
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Only one Main Profile is allowed. Provide previous_main_new_relationship "
                        f"to reassign {current_main['full_name']}."
                    ),
                )
            eff_rel = reassign
            old_main_id = current_main["profile_id"]
            old_main_new_rel = reassign

        simulated.append(
            {
                "profile_id": p["profile_id"],
                "full_name": p["full_name"],
                "age": int(p["age"]),
                "gender": (p.get("gender") or "other").lower(),
                "relationship": eff_rel,
            }
        )

    simulated.append(
        {
            "profile_id": editing_profile_id or "__NEW__",
            "full_name": candidate_name,
            "age": int(candidate_age),
            "gender": (candidate_gender or "other").lower(),
            "relationship": rel,
        }
    )

    mains = [p for p in simulated if p["relationship"] == "main"]
    if len(mains) != 1:
        raise HTTPException(
            status_code=400,
            detail="Exactly one active profile must be marked as the Main Profile.",
        )
    main_prof = mains[0]

    seen_unique: Dict[str, Dict[str, Any]] = {}
    for p in simulated:
        r_key = p["relationship"]
        if not r_key:
            continue
        if r_key in _UNIQUE_RELATIONSHIPS:
            if r_key in seen_unique:
                lbl = _RELATIONSHIP_LABELS[r_key]
                raise HTTPException(
                    status_code=400,
                    detail=f"Only one profile can be marked as {lbl}. '{seen_unique[r_key]['full_name']}' is already marked as {lbl}.",
                )
            seen_unique[r_key] = p

    for p in simulated:
        r_key = p["relationship"]
        if not r_key:
            continue
        lbl = _RELATIONSHIP_LABELS[r_key]

        if r_key in _MALE_ONLY_RELATIONSHIPS and p["gender"] != "male":
            raise HTTPException(
                status_code=400,
                detail=f"{p['full_name']} is marked as {lbl}, so gender must be Male.",
            )
        if r_key in _FEMALE_ONLY_RELATIONSHIPS and p["gender"] != "female":
            raise HTTPException(
                status_code=400,
                detail=f"{p['full_name']} is marked as {lbl}, so gender must be Female.",
            )

        if p["profile_id"] == main_prof["profile_id"]:
            continue

        if r_key in _OLDER_THAN_MAIN_RELATIONSHIPS and not (p["age"] > main_prof["age"]):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{p['full_name']} ({lbl}, age {p['age']}) must be older than "
                    f"Main Profile {main_prof['full_name']} (age {main_prof['age']})."
                ),
            )
        if r_key in _YOUNGER_THAN_MAIN_RELATIONSHIPS and not (p["age"] < main_prof["age"]):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{p['full_name']} ({lbl}, age {p['age']}) must be younger than "
                    f"Main Profile {main_prof['full_name']} (age {main_prof['age']})."
                ),
            )

    return rel, old_main_id, old_main_new_rel


def _sanitize_ui_preferences(raw: Any) -> Dict[str, str]:
    """Validates and normalizes per-profile UI display preferences (theme, font, size, language)."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    src = raw if isinstance(raw, dict) else {}
    return {
        "theme": src.get("theme") if src.get("theme") in {"dark", "light"} else _DEFAULT_UI_PREFS["theme"],
        "font_family": (
            src.get("font_family")
            if src.get("font_family") in {"sans", "serif", "mono"}
            else _DEFAULT_UI_PREFS["font_family"]
        ),
        "font_size": (
            src.get("font_size")
            if src.get("font_size") in {"sm", "md", "lg"}
            else _DEFAULT_UI_PREFS["font_size"]
        ),
        "language": (
            src.get("language")
            if src.get("language") in {"en", "hi", "bn", "or", "ta"}
            else _DEFAULT_UI_PREFS["language"]
        ),
    }

# Canonical Biomarker Dictionary:
# (Canonical Name, LOINC Code, Clinical Panel, Suggested Specialist, Aliases)
_CANONICAL_BIOMARKER_SPECS: List[Tuple[str, str, str, str, List[str]]] = [
    (
        "HbA1c",
        "4548-4",
        "GLYCEMIC PANEL",
        "Endocrinologist / Diabetologist",
        ["hba1c", "hb a1c", "glycated hemoglobin", "glycosylated hemoglobin", "a1c", "hemoglobin a1c"],
    ),
    (
        "Fasting Blood Glucose",
        "1558-6",
        "GLYCEMIC PANEL",
        "Endocrinologist / General Physician",
        ["fasting blood glucose", "fasting blood sugar", "fbs", "glucose fasting", "blood glucose fasting", "plasma glucose fasting"],
    ),
    (
        "Postprandial Blood Glucose",
        "1521-4",
        "GLYCEMIC PANEL",
        "Endocrinologist / General Physician",
        ["postprandial blood glucose", "ppbs", "post prandial blood sugar", "glucose pp", "blood glucose pp", "glucose post prandial"],
    ),
    (
        "Random Blood Glucose",
        "2345-7",
        "GLYCEMIC PANEL",
        "Endocrinologist / General Physician",
        ["random blood glucose", "rbs", "random blood sugar", "glucose random"],
    ),
    (
        "Total Cholesterol",
        "2093-3",
        "LIPID PROFILE",
        "Cardiologist / General Physician",
        ["total cholesterol", "cholesterol total", "serum cholesterol", "cholesterol"],
    ),
    (
        "LDL Cholesterol",
        "13457-7",
        "LIPID PROFILE",
        "Cardiologist / General Physician",
        ["ldl cholesterol", "ldl", "ldl c", "low density lipoprotein", "cholesterol ldl", "direct ldl"],
    ),
    (
        "HDL Cholesterol",
        "2085-9",
        "LIPID PROFILE",
        "Cardiologist / General Physician",
        ["hdl cholesterol", "hdl", "hdl c", "high density lipoprotein", "cholesterol hdl"],
    ),
    (
        "Triglycerides",
        "2571-8",
        "LIPID PROFILE",
        "Cardiologist / General Physician",
        ["triglycerides", "triglyceride", "tg", "serum triglycerides"],
    ),
    (
        "VLDL Cholesterol",
        "13458-5",
        "LIPID PROFILE",
        "Cardiologist / General Physician",
        ["vldl cholesterol", "vldl", "vldl c"],
    ),
    (
        "Hemoglobin",
        "718-7",
        "HEMATOLOGY / CBC",
        "Hematologist / General Physician",
        ["hemoglobin", "haemoglobin", "hb", "hgb"],
    ),
    (
        "Total Leucocyte Count (WBC)",
        "6690-2",
        "HEMATOLOGY / CBC",
        "Hematologist / General Physician",
        [
            "total leucocyte count",
            "total leucocyte count wbc",
            "total leukocyte count",
            "total leukocyte count wbc",
            "tlc",
            "wbc",
            "wbc count",
            "white blood cell count",
            "leucocyte count",
            "leukocyte count",
        ],
    ),
    (
        "RBC Count",
        "789-8",
        "HEMATOLOGY / CBC",
        "Hematologist / General Physician",
        ["rbc count", "rbc", "total rbc count", "red blood cell count", "erythrocyte count"],
    ),
    (
        "Platelet Count",
        "777-3",
        "HEMATOLOGY / CBC",
        "Hematologist / General Physician",
        ["platelet count", "platelets", "plt", "thrombocyte count"],
    ),
    (
        "PCV / Hematocrit",
        "4544-3",
        "HEMATOLOGY / CBC",
        "Hematologist / General Physician",
        ["pcv", "hematocrit", "haematocrit", "hct", "packed cell volume"],
    ),
    ("MCV", "787-2", "HEMATOLOGY / CBC", "Hematologist / General Physician", ["mcv", "mean corpuscular volume"]),
    ("MCH", "785-6", "HEMATOLOGY / CBC", "Hematologist / General Physician", ["mch", "mean corpuscular hemoglobin"]),
    ("MCHC", "786-4", "HEMATOLOGY / CBC", "Hematologist / General Physician", ["mchc", "mean corpuscular hemoglobin concentration"]),
    ("RDW-CV", "788-0", "HEMATOLOGY / CBC", "Hematologist / General Physician", ["rdw", "rdw cv", "red cell distribution width"]),
    ("ESR", "4537-7", "HEMATOLOGY / CBC", "General Physician / Rheumatologist", ["esr", "erythrocyte sedimentation rate"]),
    (
        "SGPT (ALT)",
        "1742-6",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["sgpt", "alt", "sgpt alt", "alt sgpt", "alanine aminotransferase", "alanine transaminase"],
    ),
    (
        "SGOT (AST)",
        "1920-8",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["sgot", "ast", "sgot ast", "ast sgot", "aspartate aminotransferase", "aspartate transaminase"],
    ),
    (
        "Bilirubin Total",
        "1975-2",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["bilirubin total", "total bilirubin", "serum bilirubin total", "t bilirubin"],
    ),
    (
        "Bilirubin Direct",
        "1968-7",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["bilirubin direct", "direct bilirubin", "conjugated bilirubin"],
    ),
    (
        "Bilirubin Indirect",
        "1971-1",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["bilirubin indirect", "indirect bilirubin", "unconjugated bilirubin"],
    ),
    (
        "Alkaline Phosphatase (ALP)",
        "6768-6",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["alkaline phosphatase", "alp", "serum alkaline phosphatase"],
    ),
    (
        "GGT",
        "2324-2",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["ggt", "gamma gt", "gamma glutamyl transferase", "ggtp"],
    ),
    (
        "Total Protein",
        "2885-2",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["total protein", "serum total protein", "protein total"],
    ),
    (
        "Serum Albumin",
        "1751-7",
        "LIVER FUNCTION (LFT)",
        "Gastroenterologist / Hepatologist",
        ["albumin", "serum albumin"],
    ),
    (
        "Serum Creatinine",
        "2160-0",
        "KIDNEY FUNCTION (KFT)",
        "Nephrologist",
        ["creatinine", "serum creatinine", "creatinine serum"],
    ),
    (
        "eGFR",
        "33914-3",
        "KIDNEY FUNCTION (KFT)",
        "Nephrologist",
        ["egfr", "estimated gfr", "gfr"],
    ),
    (
        "Blood Urea",
        "3091-6",
        "KIDNEY FUNCTION (KFT)",
        "Nephrologist",
        ["blood urea", "urea", "serum urea"],
    ),
    (
        "BUN (Blood Urea Nitrogen)",
        "3094-0",
        "KIDNEY FUNCTION (KFT)",
        "Nephrologist",
        ["bun", "blood urea nitrogen"],
    ),
    (
        "Uric Acid",
        "3084-1",
        "KIDNEY FUNCTION (KFT)",
        "Rheumatologist / General Physician",
        ["uric acid", "serum uric acid"],
    ),
    ("Sodium", "2951-2", "KIDNEY FUNCTION (KFT)", "Nephrologist / General Physician", ["sodium", "serum sodium", "na"]),
    ("Potassium", "2823-3", "KIDNEY FUNCTION (KFT)", "Nephrologist / General Physician", ["potassium", "serum potassium", "k"]),
    ("Chloride", "2075-0", "KIDNEY FUNCTION (KFT)", "General Physician", ["chloride", "serum chloride", "cl"]),
    (
        "TSH",
        "3016-3",
        "THYROID PROFILE",
        "Endocrinologist",
        ["tsh", "thyroid stimulating hormone", "tsh ultrasensitive", "ultrasensitive tsh", "s tsh"],
    ),
    ("Free T4", "3024-7", "THYROID PROFILE", "Endocrinologist", ["free t4", "ft4", "free thyroxine"]),
    ("Free T3", "3051-0", "THYROID PROFILE", "Endocrinologist", ["free t3", "ft3", "free triiodothyronine"]),
    ("Total T4", "3026-2", "THYROID PROFILE", "Endocrinologist", ["total t4", "t4", "t4 total", "thyroxine"]),
    ("Total T3", "3053-6", "THYROID PROFILE", "Endocrinologist", ["total t3", "t3", "t3 total", "triiodothyronine"]),
    (
        "Vitamin B12",
        "2132-9",
        "VITAMINS & MINERALS",
        "General Physician",
        ["vitamin b12", "vitamin b 12", "vit b12", "vit b 12", "cyanocobalamin", "b12", "serum vitamin b12"],
    ),
    (
        "Vitamin D (25-OH)",
        "1989-3",
        "VITAMINS & MINERALS",
        "General Physician / Orthopedist",
        [
            "vitamin d",
            "vitamin d 25 oh",
            "25 oh vitamin d",
            "25 hydroxy vitamin d",
            "vitamin d total",
            "vit d",
            "vit d3",
            "vitamin d3",
        ],
    ),
    ("Serum Iron", "2498-4", "VITAMINS & MINERALS", "Hematologist / General Physician", ["iron", "serum iron"]),
    ("Ferritin", "2276-4", "VITAMINS & MINERALS", "Hematologist / General Physician", ["ferritin", "serum ferritin"]),
    ("Calcium", "17861-6", "VITAMINS & MINERALS", "General Physician / Endocrinologist", ["calcium", "serum calcium", "total calcium"]),
    ("Folate (Folic Acid)", "2284-8", "VITAMINS & MINERALS", "General Physician", ["folate", "folic acid", "vitamin b9"]),
    ("hs-CRP", "30522-7", "INFLAMMATION & OTHER PARAMETERS", "Cardiologist / General Physician", ["hs crp", "hscrp", "high sensitivity crp", "crp", "c reactive protein"]),
]

_BIOMARKER_ALIAS_MAP: Dict[str, Tuple[str, str, str, str]] = {}
for _cname, _loinc, _panel, _spec, _aliases in _CANONICAL_BIOMARKER_SPECS:
    _BIOMARKER_ALIAS_MAP[re.sub(r"[^a-z0-9]+", " ", _cname.lower()).strip()] = (_cname, _loinc, _panel, _spec)
    for _al in _aliases:
        _BIOMARKER_ALIAS_MAP[re.sub(r"[^a-z0-9]+", " ", _al.lower()).strip()] = (_cname, _loinc, _panel, _spec)


def _normalize_biomarker_label(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = s.replace("b-12", "b12").replace("b 12", "b12")
    s = re.sub(r"[\(\)\[\],/_\-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _canonicalize_biomarker(raw_name: str, raw_loinc: Optional[str] = None) -> Dict[str, str]:
    cleaned = " ".join((raw_name or "Unknown Parameter").strip().split())
    norm = _normalize_biomarker_label(cleaned)
    hit = _BIOMARKER_ALIAS_MAP.get(norm)
    if not hit:
        no_paren = _normalize_biomarker_label(re.sub(r"\([^)]*\)", "", cleaned))
        hit = _BIOMARKER_ALIAS_MAP.get(no_paren)

    if hit:
        cname, loinc_code, panel, specialist = hit
        key = re.sub(r"[^a-z0-9]+", "_", _normalize_biomarker_label(cname)).strip("_")
        return {
            "key": key,
            "canonical_name": cname,
            "loinc_code": loinc_code,
            "clinical_panel": panel,
            "suggested_specialist": specialist,
        }

    key = re.sub(r"[^a-z0-9]+", "_", norm).strip("_") or "unknown_param"
    clean_loinc = _clean_loinc_for_db(raw_loinc)
    return {
        "key": key,
        "canonical_name": cleaned,
        "loinc_code": clean_loinc,
        "clinical_panel": "INFLAMMATION & OTHER PARAMETERS",
        "suggested_specialist": "General Physician",
    }


# ============================================================================
# SAFE CONFIG & SECURITY ADAPTERS (UNCHANGED FROM WORKING BACKUP)
# ============================================================================
def _cfg(name: str, default: str = "") -> str:
    val = getattr(settings, name, None)
    if val is not None and str(val).strip() != "":
        return str(val).strip()
    return os.getenv(name, default).strip()


def _get_pool() -> asyncpg.Pool:
    fn = getattr(db_mod, "get_pool", None) or getattr(db_mod, "get_db_pool", None)
    if not callable(fn):
        raise RuntimeError("app.db must expose get_pool()")
    return fn()


def _hash_mobile(mobile: str) -> str:
    fn = (
        getattr(sec_mod, "hash_lookup_key", None)
        or getattr(sec_mod, "hmac_hash", None)
        or getattr(sec_mod, "hash_mobile", None)
    )
    if callable(fn):
        return fn(mobile.strip())
    secret = (_cfg("APP_HMAC_SECRET") or _cfg("JWT_SECRET_KEY") or "medsaar-hmac").encode("utf-8")
    return hmac.new(secret, mobile.strip().encode("utf-8"), hashlib.sha256).hexdigest()


def _encrypt_bytes(plaintext: Optional[str]) -> Optional[bytes]:
    if plaintext is None:
        return None
    fn = (
        getattr(sec_mod, "encrypt_pii", None)
        or getattr(sec_mod, "encrypt_field", None)
        or getattr(sec_mod, "encrypt_text", None)
    )
    if callable(fn):
        out = fn(plaintext)
        return out if isinstance(out, (bytes, bytearray)) else str(out).encode("utf-8")
    raw_key = hashlib.sha256(
        (_cfg("PII_ENCRYPTION_KEY") or _cfg("JWT_SECRET_KEY") or "medsaar-fallback-key").encode("utf-8")
    ).digest()
    nonce = os.urandom(12)
    ct = AESGCM(raw_key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return nonce + ct


def _decrypt_bytes(ciphertext: Any) -> Optional[str]:
    if ciphertext is None:
        return None
    if isinstance(ciphertext, str):
        return ciphertext
    raw = bytes(ciphertext)
    fn = (
        getattr(sec_mod, "decrypt_pii", None)
        or getattr(sec_mod, "decrypt_field", None)
        or getattr(sec_mod, "decrypt_text", None)
    )
    if callable(fn):
        try:
            return fn(raw)
        except Exception:
            pass
    try:
        raw_key = hashlib.sha256(
            (_cfg("PII_ENCRYPTION_KEY") or _cfg("JWT_SECRET_KEY") or "medsaar-fallback-key").encode("utf-8")
        ).digest()
        return AESGCM(raw_key).decrypt(raw[:12], raw[12:], None).decode("utf-8")
    except Exception:
        return raw.decode("utf-8", errors="replace")


def _issue_jwt(account_id: str) -> str:
    fn = getattr(sec_mod, "create_access_token", None) or getattr(sec_mod, "issue_access_token", None)
    if callable(fn):
        return fn(account_id)
    raise RuntimeError("app.security must expose create_access_token(account_id)")


def _get_fallback_otp_provider() -> str:
    if otp_mod is not None:
        fn = getattr(otp_mod, "get_active_otp_provider", None)
        if callable(fn):
            return str(fn())
    return _cfg("OTP_PROVIDER", "FIREBASE").upper()


# ============================================================================
# LIFESPAN & SCHEMA INTROSPECTION (UNCHANGED FROM WORKING BACKUP)
# ============================================================================
async def _refresh_table_columns(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name IN (
                'accounts', 'profiles', 'reports', 'lab_observations',
                'abdm_consent_requests', 'abdm_hiu_keys'
              )
            """
        )
    grouped: Dict[str, Set[str]] = defaultdict(set)
    for r in rows:
        grouped[r["table_name"]].add(r["column_name"])
    _TABLE_COLUMNS.clear()
    _TABLE_COLUMNS.update(grouped)
    logger.info("Introspected public tables: %s", {k: len(v) for k, v in _TABLE_COLUMNS.items()})


async def _ensure_table_columns(pool: asyncpg.Pool) -> None:
    """Lazily populates schema column metadata if startup introspection was skipped."""
    if not _TABLE_COLUMNS:
        try:
            await _refresh_table_columns(pool)
        except Exception as exc:
            logger.warning("Lazy schema introspection failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_fn = getattr(db_mod, "init_pool", None) or getattr(db_mod, "init_db_pool", None)
    close_fn = getattr(db_mod, "close_pool", None) or getattr(db_mod, "close_db_pool", None)
    if callable(init_fn):
        res = init_fn()
        if asyncio.iscoroutine(res):
            await res
    try:
        pool = _get_pool()
        # Safe idempotent migrations for per-profile UI preferences and family relationships
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS ui_preferences JSONB DEFAULT '{}'::jsonb"
                )
                await conn.execute(
                    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS relationship VARCHAR(32)"
                )
                await conn.execute(
                    "UPDATE profiles SET relationship = 'main' WHERE relationship IS NULL AND is_default = TRUE"
                )
        except Exception as mig_exc:
            logger.info("Skipping auto-migration for profiles columns: %s", mig_exc)
        await _refresh_table_columns(pool)
    except Exception as exc:
        logger.warning("Schema introspection skipped on startup: %s", exc)
    yield
    if callable(close_fn):
        res = close_fn()
        if asyncio.iscoroutine(res):
            await res


app = FastAPI(title="MedSaar Clinical Vault API", version="15.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

if lifecycle_router is not None:
    app.include_router(lifecycle_router)


# ============================================================================
# PYDANTIC REQUEST SCHEMAS
# ============================================================================
class SendOtpRequest(BaseModel):
    mobile_number: str = Field(..., pattern=r"^\+91[6-9]\d{9}$")


class VerifyOtpRequest(BaseModel):
    mobile_number: str = Field(..., pattern=r"^\+91[6-9]\d{9}$")
    otp: str = Field(..., min_length=4, max_length=8)


class FirebaseLoginRequest(BaseModel):
    id_token: str = Field(..., min_length=20)


class ProfileCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=160)
    age: int = Field(..., ge=0, le=120)
    gender: str = Field(default="other")
    abha_address: Optional[str] = Field(default=None, max_length=160)
    relationship: Optional[str] = Field(default=None, max_length=32)
    previous_main_new_relationship: Optional[str] = Field(default=None, max_length=32)
    parental_consent_verified: bool = False
    ui_preferences: Optional[Dict[str, Any]] = None


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[str] = None
    abha_address: Optional[str] = Field(default=None, max_length=160)
    relationship: Optional[str] = Field(default=None, max_length=32)
    previous_main_new_relationship: Optional[str] = Field(default=None, max_length=32)
    parental_consent_verified: Optional[bool] = None
    ui_preferences: Optional[Dict[str, Any]] = None


class ConfirmProfileRequest(BaseModel):
    thread_id: str
    confirmed_profile_id: str


class AbdmConsentInitRequest(BaseModel):
    profile_id: str
    abha_address: str
    lookback_days: int = Field(default=90, ge=1, le=3650)


# ============================================================================
# HELPERS: DATA NORMALIZATION, DEDUPLICATION, GCS UPLOAD & INTERRUPT PARSING
# ============================================================================
def _normalize_source_name(source_type: str, lab_name: Optional[str]) -> str:
    raw = (lab_name or "").strip() or source_type
    return re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()


def _clean_loinc_for_db(raw_loinc: Optional[str]) -> str:
    """
    Returns canonical LOINC code, or 'UNMAPPED' when absent so PostgreSQL's
    `lab_observations.loinc_code NOT NULL` constraint is always satisfied while
    `param_norm` falls back to `parameter_name`.
    """
    val = (raw_loinc or "").strip()
    if val.upper() in {"", "UNMAPPED", "UNKNOWN", "N/A", "NONE", "NULL"}:
        return "UNMAPPED"
    return val[:32]


def _clean_loinc_for_api(db_loinc: Optional[str]) -> Optional[str]:
    val = (db_loinc or "").strip()
    if val.upper() in {"", "UNMAPPED", "UNKNOWN", "N/A", "NONE", "NULL"}:
        return None
    return val


def _evaluate_flag(value: float, ref_low: Optional[float], ref_high: Optional[float]) -> str:
    if ref_low is not None and value < ref_low:
        return "LOW"
    if ref_high is not None and value > ref_high:
        return "HIGH"
    return "NORMAL"


def _parse_report_date(raw_date: Optional[str]) -> date:
    if raw_date:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(raw_date))
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                pass
    return date.today()


def _upload_bytes_to_gcs(blob_path: str, gcs_uri: str, file_bytes: bytes, mime_type: str) -> str:
    bucket_name = _cfg("GCS_REPORTS_BUCKET", "medsaar-reports")
    if not bucket_name:
        return f"local://{blob_path}"
    try:
        client = storage.Client()
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_path)
        blob.upload_from_string(file_bytes, content_type=mime_type or "application/pdf")
        return gcs_uri
    except Exception as exc:
        logger.warning("GCS upload failed (%s), falling back to local URI marker", exc)
        return f"local://{blob_path}"


def _extract_interrupt_payload(agent: Any, config: Dict[str, Any], result: Any) -> Optional[Dict[str, Any]]:
    if isinstance(result, dict) and result.get("__interrupt__"):
        first = result["__interrupt__"][0]
        val = getattr(first, "value", first)
        if isinstance(val, dict):
            return val
    try:
        snap = agent.get_state(config)
        for task in getattr(snap, "tasks", None) or []:
            for intr in getattr(task, "interrupts", None) or []:
                val = getattr(intr, "value", intr)
                if isinstance(val, dict):
                    return val
    except Exception:
        pass
    return None


async def _get_or_create_account(conn: asyncpg.Connection, mobile_number: str) -> str:
    mobile_hash = _hash_mobile(mobile_number)
    acols = _TABLE_COLUMNS.get("accounts", set())
    hash_col = "phone_hash" if "phone_hash" in acols else ("mobile_hash" if "mobile_hash" in acols else "phone_hash")
    enc_col = next(
        (c for c in ("phone_encrypted", "mobile_encrypted", "mobile_enc", "phone_enc") if c in acols),
        "phone_encrypted" if hash_col == "phone_hash" else None,
    )

    row = await conn.fetchrow(
        f"SELECT account_id::text FROM accounts WHERE {hash_col} = $1 LIMIT 1",
        mobile_hash,
    )
    if row:
        return row["account_id"]

    if enc_col:
        row = await conn.fetchrow(
            f"""
            INSERT INTO accounts ({hash_col}, {enc_col})
            VALUES ($1, $2)
            ON CONFLICT ({hash_col}) DO UPDATE SET {enc_col} = EXCLUDED.{enc_col}
            RETURNING account_id::text
            """,
            mobile_hash,
            _encrypt_bytes(mobile_number),
        )
    else:
        row = await conn.fetchrow(
            f"INSERT INTO accounts ({hash_col}) VALUES ($1) RETURNING account_id::text",
            mobile_hash,
        )
    return row["account_id"]


async def _fetch_account_profiles(
    conn: asyncpg.Connection,
    account_id: str,
    include_deleted: bool = True,
) -> List[Dict[str, Any]]:
    pcols = _TABLE_COLUMNS.get("profiles", set())
    has_deleted = "deleted_at" in pcols
    name_col = "full_name_enc" if "full_name_enc" in pcols else "full_name"
    abha_col = "abha_address_enc" if "abha_address_enc" in pcols else (
        "abha_address" if "abha_address" in pcols else "NULL"
    )
    consent_col = (
        "parental_consent_verified"
        if "parental_consent_verified" in pcols
        else ("parental_consent" if "parental_consent" in pcols else "FALSE")
    )
    is_default_col = "is_default" if "is_default" in pcols else "FALSE"
    rel_col = "relationship" if "relationship" in pcols else "NULL::varchar AS relationship"
    prefs_col = "ui_preferences" if "ui_preferences" in pcols else "NULL::jsonb AS ui_preferences"

    del_select = "deleted_at, purge_after" if has_deleted else "NULL::timestamptz AS deleted_at, NULL::timestamptz AS purge_after"
    del_filter = "AND ($2::boolean = TRUE OR deleted_at IS NULL)" if has_deleted else ""
    main_first_expr = (
        "(COALESCE(relationship, '') = 'main' OR COALESCE(is_default, FALSE)) DESC"
        if ("relationship" in pcols and "is_default" in pcols)
        else ("COALESCE(is_default, FALSE) DESC" if "is_default" in pcols else "")
    )
    order_parts: List[str] = []
    if has_deleted:
        order_parts.append("(deleted_at IS NOT NULL)")
    if main_first_expr:
        order_parts.append(main_first_expr)
    order_parts.append("created_at ASC")
    order_clause = "ORDER BY " + ", ".join(order_parts)

    sql = f"""
        SELECT profile_id, {name_col} AS raw_name, age, gender,
               {abha_col} AS raw_abha, {is_default_col} AS is_default,
               {rel_col}, {consent_col} AS parental_consent, {prefs_col}, {del_select}
        FROM profiles
        WHERE account_id = $1::uuid
          {del_filter}
        {order_clause}
    """
    rows = await (conn.fetch(sql, account_id, include_deleted) if has_deleted else conn.fetch(sql, account_id))

    result = []
    for r in rows:
        age_val = int(r["age"]) if r["age"] is not None else 0
        raw_prefs = r["ui_preferences"]
        parsed_prefs = _sanitize_ui_preferences(raw_prefs) if raw_prefs else {}
        eff_rel = _normalize_relationship(r["relationship"]) or ("main" if bool(r["is_default"]) else "")
        result.append(
            {
                "profile_id": r["profile_id"],
                "full_name": _decrypt_bytes(r["raw_name"]) or r["profile_id"],
                "age": age_val,
                "gender": (r["gender"] or "other").lower(),
                "abha_address": _decrypt_bytes(r["raw_abha"]) or "",
                "is_default": bool(r["is_default"]) or eff_rel == "main",
                "relationship": eff_rel,
                "is_minor": age_val < 18,
                "parental_consent": bool(r["parental_consent"]),
                "ui_preferences": parsed_prefs,
                "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
                "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
            }
        )
    return result


# ----------------------------------------------------------------------------
# DUPLICATE UPLOAD DETECTION: same file, same file name, or >=80% lab name match
# ----------------------------------------------------------------------------
_LAB_MATCH_THRESHOLD = 80.0
_LAB_NOISE_WORDS = {
    "pvt", "private", "ltd", "limited", "llp", "inc", "the", "lab", "labs", "laboratory",
    "laboratories", "diagnostic", "diagnostics", "centre", "center",
}
# Generic endings stripped even when glued to the name, e.g. "PathLabs" -> "Path"
_LAB_NOISE_SUFFIX = re.compile(
    r"(?<=...)(laboratories|laboratory|diagnostics|diagnostic|private|limited|centre|center|labs|lab|pvt|ltd|llp)$"
)
_URI_HASH_PREFIX = re.compile(r"^([0-9a-f]{16})_(.+)$")


def _split_stored_uri(uri: Optional[str]) -> Tuple[str, str]:
    """Stored objects are named '<sha256[:16]>_<file name>'. Returns (hash, lowercase name)."""
    base = (uri or "").rsplit("/", 1)[-1]
    m = _URI_HASH_PREFIX.match(base)
    return (m.group(1), m.group(2).lower()) if m else ("", base.lower())


def _levenshtein_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    longest = max(len(a), len(b))
    return (longest - prev[-1]) * 100.0 / longest


def _lab_core(tokens: List[str]) -> str:
    core = "".join(t for t in tokens if t not in _LAB_NOISE_WORDS) or "".join(tokens)
    while True:
        shorter = _LAB_NOISE_SUFFIX.sub("", core)
        if shorter == core:
            return core
        core = shorter


def _lab_similarity(a: Optional[str], b: Optional[str]) -> float:
    ta = re.sub(r"[^a-z0-9]+", " ", (a or "").lower()).split()
    tb = re.sub(r"[^a-z0-9]+", " ", (b or "").lower()).split()
    return max(
        _levenshtein_ratio("".join(ta), "".join(tb)),
        _levenshtein_ratio(_lab_core(ta), _lab_core(tb)),
    )


async def _find_duplicate_report(
    conn: asyncpg.Connection,
    *,
    profile_id: str,
    uri: str,
    lab_name: str,
    report_date: date,
    date_known: bool,
) -> Optional[Dict[str, Any]]:
    """Returns the DUPLICATE_SKIPPED response if an active report already matches."""
    rcols = _TABLE_COLUMNS.get("reports", set())
    uri_col = "gcs_uri" if "gcs_uri" in rcols else "s3_encrypted_uri"
    del_filter = "AND deleted_at IS NULL" if "deleted_at" in rcols else ""
    rows = await conn.fetch(
        f"""
        SELECT report_id::text, {uri_col} AS uri, lab_name, report_date, created_at
        FROM reports
        WHERE profile_id = $1 {del_filter}
        ORDER BY created_at ASC
        """,
        profile_id,
    )
    new_hash, new_name = _split_stored_uri(uri)
    for r in rows:
        old_hash, old_name = _split_stored_uri(r["uri"])
        if new_hash and new_hash == old_hash:
            reason = "SAME_FILE"
        elif new_name and new_name == old_name and (not date_known or r["report_date"] == report_date):
            # Same name is allowed only when both test dates are known and differ
            reason = "FILE_NAME"
        elif r["report_date"] == report_date and _lab_similarity(lab_name, r["lab_name"]) >= _LAB_MATCH_THRESHOLD:
            reason = "LAB_NAME"
        else:
            continue
        return _duplicate_response(r, profile_id, reason)
    return None


def _duplicate_response(row: Any, profile_id: str, reason: str) -> Dict[str, Any]:
    return {
        "status": "DUPLICATE_SKIPPED",
        "deduplicated": True,
        "duplicate_reason": reason,
        "report_id": row["report_id"],
        "profile_id": profile_id,
        "source_name": row["lab_name"],
        "report_date": row["report_date"].isoformat() if row["report_date"] else None,
        "uploaded_at": row["created_at"].isoformat() if row["created_at"] else None,
        "inserted_observations": 0,
        "updated_observations": 0,
        "observations": [],
    }


async def _upsert_deduplicated_report(
    conn: asyncpg.Connection,
    *,
    account_id: str,
    profile_id: str,
    source_type: str,
    lab_name: str,
    report_date: date,
    gcs_uri: str,
    observations: List[Dict[str, Any]],
) -> Tuple[str, bool, int, int]:
    """
    Persists a report and its observations with Source + Date deduplication,
    biomarker canonicalization, and safe LOINC ('UNMAPPED') handling.
    """
    rcols = _TABLE_COLUMNS.get("reports", set())
    uri_col = "gcs_uri" if "gcs_uri" in rcols else "s3_encrypted_uri"
    norm_source = _normalize_source_name(source_type, lab_name)

    existing = None
    if "source_name_norm" in rcols and "deleted_at" in rcols:
        existing = await conn.fetchrow(
            """
            SELECT report_id::text
            FROM reports
            WHERE profile_id = $1
              AND source_type = $2
              AND source_name_norm = $3
              AND report_date = $4
              AND deleted_at IS NULL
            LIMIT 1
            """,
            profile_id,
            source_type,
            norm_source,
            report_date,
        )

    if existing:
        report_id = existing["report_id"]
        was_deduplicated = True
    else:
        insert_cols = ["account_id", "profile_id", "source_type", uri_col, "status"]
        insert_vals: List[Any] = [account_id, profile_id, source_type, gcs_uri, "COMPLETED"]
        if "lab_name" in rcols:
            insert_cols.append("lab_name")
            insert_vals.append((lab_name or source_type)[:160])
        if "report_date" in rcols:
            insert_cols.append("report_date")
            insert_vals.append(report_date)

        placeholders = []
        for idx, col in enumerate(insert_cols, start=1):
            placeholders.append(f"${idx}::uuid" if col == "account_id" else f"${idx}")

        row = await conn.fetchrow(
            f"""
            INSERT INTO reports ({", ".join(insert_cols)})
            VALUES ({", ".join(placeholders)})
            RETURNING report_id::text
            """,
            *insert_vals,
        )
        report_id = row["report_id"]
        was_deduplicated = False

    inserted = 0
    updated = 0
    obs_cols = _TABLE_COLUMNS.get("lab_observations", set())
    has_param_norm = "param_norm" in obs_cols

    for obs in observations:
        raw_pname = str(obs.get("parameter_name") or obs.get("parameter") or "").strip()
        val_raw = obs.get("value_numeric") if obs.get("value_numeric") is not None else obs.get("value")
        if not raw_pname or val_raw is None:
            continue

        cinfo = _canonicalize_biomarker(raw_pname, obs.get("loinc_code"))
        pname = cinfo["canonical_name"]
        loinc_db = _clean_loinc_for_db(cinfo["loinc_code"])

        val_num = float(val_raw)
        ref_low = float(obs["ref_low"]) if obs.get("ref_low") is not None else None
        ref_high = float(obs["ref_high"]) if obs.get("ref_high") is not None else None
        unit = str(obs.get("unit") or "").strip()[:48]
        flag = obs.get("flag") or _evaluate_flag(val_num, ref_low, ref_high)

        if has_param_norm:
            rec = await conn.fetchrow(
                """
                INSERT INTO lab_observations (
                    report_id, profile_id, loinc_code, parameter_name,
                    value_numeric, unit, ref_low, ref_high, flag, observed_at
                )
                VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                ON CONFLICT (report_id, param_norm, observed_at) DO UPDATE
                SET parameter_name = EXCLUDED.parameter_name,
                    loinc_code = EXCLUDED.loinc_code,
                    value_numeric = EXCLUDED.value_numeric,
                    unit = EXCLUDED.unit,
                    ref_low = EXCLUDED.ref_low,
                    ref_high = EXCLUDED.ref_high,
                    flag = EXCLUDED.flag
                RETURNING TRUE AS is_insert
                """,
                report_id,
                profile_id,
                loinc_db,
                pname[:128],
                val_num,
                unit,
                ref_low,
                ref_high,
                flag,
                report_date,
            )
            if rec and rec["is_insert"]:
                inserted += 1
            else:
                updated += 1
        else:
            await conn.execute(
                """
                INSERT INTO lab_observations (
                    report_id, profile_id, loinc_code, parameter_name,
                    value_numeric, unit, ref_low, ref_high, flag, observed_at
                )
                VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                """,
                report_id,
                profile_id,
                loinc_db,
                pname[:128],
                val_num,
                unit,
                ref_low,
                ref_high,
                flag,
                report_date,
            )
            inserted += 1

    return report_id, was_deduplicated, inserted, updated


# ============================================================================
# HEALTH CHECK
# ============================================================================
@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "medsaar-api",
        "version": "15.0.0",
        "auth_mode": "FIREBASE_PHONE_AUTH",
        "otp_provider": _get_fallback_otp_provider(),
        "abdm_mode": _cfg("ABDM_MODE", "SANDBOX"),
        "gemini_model": _cfg("GEMINI_MODEL", "gemini-3.5-flash-lite"),
    }


# ============================================================================
# AUTHENTICATION: FIREBASE PHONE AUTH + OPTIONAL SMS OTP FALLBACK (UNCHANGED)
# ============================================================================
async def _verify_firebase_phone_token(raw_id_token: str) -> Dict[str, Any]:
    project_id = _cfg("FIREBASE_PROJECT_ID") or _cfg("GCP_PROJECT_ID", "prabas-kalpa")

    def _verify_sync() -> Dict[str, Any]:
        req = google_auth_requests.Request()
        return google_id_token.verify_firebase_token(raw_id_token, req, audience=project_id)

    try:
        claims = await asyncio.to_thread(_verify_sync)
    except Exception as exc:
        logger.warning("Firebase token verification failed: %s", exc)
        raise HTTPException(status_code=401, detail="Invalid or expired Firebase ID token.")

    if not claims or not claims.get("phone_number"):
        raise HTTPException(
            status_code=401,
            detail="Firebase ID token does not contain a verified phone_number.",
        )
    return claims


@app.post("/api/v1/auth/firebase-login")
async def firebase_phone_login(payload: FirebaseLoginRequest):
    claims = await _verify_firebase_phone_token(payload.id_token)
    phone_number = str(claims["phone_number"]).strip()

    pool = _get_pool()
    await _ensure_table_columns(pool)
    async with pool.acquire() as conn:
        account_id = await _get_or_create_account(conn, phone_number)
        profiles = await _fetch_account_profiles(conn, account_id, include_deleted=True)

    return {
        "access_token": _issue_jwt(account_id),
        "token_type": "bearer",
        "account_id": account_id,
        "auth_provider": "FIREBASE_PHONE",
        "profiles": profiles,
    }


@app.post("/api/v1/auth/send-otp")
async def send_otp(payload: SendOtpRequest):
    if otp_mod is None or not hasattr(otp_mod, "issue_otp"):
        raise HTTPException(
            status_code=503,
            detail="Direct OTP disabled; sign in using Firebase Phone Authentication.",
        )
    pool = _get_pool()
    async with pool.acquire() as conn:
        dev_otp = await otp_mod.issue_otp(conn, payload.mobile_number)

    resp: Dict[str, Any] = {
        "status": "OTP_SENT",
        "provider": _get_fallback_otp_provider(),
    }
    if dev_otp:
        resp["dev_otp"] = dev_otp
    return resp


@app.post("/api/v1/auth/verify-otp")
async def verify_otp(payload: VerifyOtpRequest):
    if otp_mod is None or not hasattr(otp_mod, "verify_stored_otp"):
        raise HTTPException(
            status_code=503,
            detail="Direct OTP disabled; sign in using Firebase Phone Authentication.",
        )
    pool = _get_pool()
    async with pool.acquire() as conn:
        await otp_mod.verify_stored_otp(conn, payload.mobile_number, payload.otp)
        account_id = await _get_or_create_account(conn, payload.mobile_number)
        profiles = await _fetch_account_profiles(conn, account_id, include_deleted=True)

    return {
        "access_token": _issue_jwt(account_id),
        "token_type": "bearer",
        "account_id": account_id,
        "profiles": profiles,
    }


# ============================================================================
# PROFILES CRUD (UNCHANGED)
# ============================================================================
@app.get("/api/v1/profiles")
async def list_profiles(
    include_deleted: bool = True,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    pool = _get_pool()
    await _ensure_table_columns(pool)
    async with pool.acquire() as conn:
        profiles = await _fetch_account_profiles(conn, account_id, include_deleted=include_deleted)
    return {"profiles": profiles}


@app.post("/api/v1/profiles")
async def create_profile(
    payload: ProfileCreateRequest,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    if payload.age < 18 and not payload.parental_consent_verified:
        raise HTTPException(
            status_code=400,
            detail="DPDP Rules 2025: Verifiable parental consent is required for age under 18.",
        )

    profile_id = f"PRF-{secrets.token_hex(4).upper()}"
    gender = payload.gender.strip().lower()
    if gender not in {"male", "female", "other"}:
        gender = "other"

    pool = _get_pool()
    await _ensure_table_columns(pool)
    pcols = _TABLE_COLUMNS.get("profiles", set())
    name_col = "full_name_enc" if "full_name_enc" in pcols else "full_name"
    name_val = _encrypt_bytes(payload.full_name.strip()) if name_col == "full_name_enc" else payload.full_name.strip()

    async with pool.acquire() as conn:
        existing_active = await _fetch_account_profiles(conn, account_id, include_deleted=False)
        rel_input = payload.relationship or ("main" if len(existing_active) == 0 else "")
        validated_rel, old_main_id, old_main_new_rel = _validate_family_relationships(
            existing_active,
            editing_profile_id=None,
            candidate_name=payload.full_name.strip(),
            candidate_age=payload.age,
            candidate_gender=gender,
            candidate_relationship=rel_input,
            previous_main_new_relationship=payload.previous_main_new_relationship,
        )
        is_default = validated_rel == "main"

        cols = ["profile_id", "account_id", name_col, "age", "gender"]
        vals: List[Any] = [profile_id, account_id, name_val, payload.age, gender]

        if "abha_address_enc" in pcols:
            cols.append("abha_address_enc")
            vals.append(_encrypt_bytes(payload.abha_address.strip()) if payload.abha_address else None)
        elif "abha_address" in pcols:
            cols.append("abha_address")
            vals.append(payload.abha_address.strip() if payload.abha_address else None)

        if "is_default" in pcols:
            cols.append("is_default")
            vals.append(is_default)

        if "relationship" in pcols:
            cols.append("relationship")
            vals.append(validated_rel)

        if "parental_consent_verified" in pcols:
            cols.append("parental_consent_verified")
            vals.append(payload.parental_consent_verified)
        elif "parental_consent" in pcols:
            cols.append("parental_consent")
            vals.append(payload.parental_consent_verified)

        clean_prefs = _sanitize_ui_preferences(payload.ui_preferences) if payload.ui_preferences else dict(_DEFAULT_UI_PREFS)
        if "ui_preferences" in pcols:
            cols.append("ui_preferences")
            vals.append(json.dumps(clean_prefs))

        ph = [
            f"${i}::uuid"
            if c == "account_id"
            else (f"${i}::jsonb" if c == "ui_preferences" else f"${i}")
            for i, c in enumerate(cols, start=1)
        ]

        async with conn.transaction():
            if old_main_id and old_main_new_rel:
                reassign_sets = []
                reassign_vals: List[Any] = []
                if "is_default" in pcols:
                    reassign_vals.append(False)
                    reassign_sets.append(f"is_default = ${len(reassign_vals)}")
                if "relationship" in pcols:
                    reassign_vals.append(old_main_new_rel)
                    reassign_sets.append(f"relationship = ${len(reassign_vals)}")
                if reassign_sets:
                    reassign_vals.extend([old_main_id, account_id])
                    await conn.execute(
                        f"UPDATE profiles SET {', '.join(reassign_sets)} WHERE profile_id = ${len(reassign_vals)-1} AND account_id = ${len(reassign_vals)}::uuid",
                        *reassign_vals,
                    )

            await conn.execute(
                f"INSERT INTO profiles ({', '.join(cols)}) VALUES ({', '.join(ph)})",
                *vals,
            )

    return {
        "profile_id": profile_id,
        "full_name": payload.full_name.strip(),
        "age": payload.age,
        "gender": gender,
        "abha_address": (payload.abha_address or "").strip(),
        "is_default": is_default,
        "relationship": validated_rel,
        "is_minor": payload.age < 18,
        "parental_consent": payload.parental_consent_verified,
        "ui_preferences": clean_prefs,
    }


@app.patch("/api/v1/profiles/{profile_id}")
async def update_profile(
    profile_id: str,
    payload: ProfileUpdateRequest,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    pool = _get_pool()
    await _ensure_table_columns(pool)
    pcols = _TABLE_COLUMNS.get("profiles", set())

    async with pool.acquire() as conn:
        active_profiles = await _fetch_account_profiles(conn, account_id, include_deleted=False)
        existing_target = next((p for p in active_profiles if p["profile_id"] == profile_id), None)
        if not existing_target:
            raise HTTPException(status_code=404, detail="Profile not found.")

        eff_age_check = payload.age if payload.age is not None else int(existing_target["age"])
        eff_consent_check = (
            payload.parental_consent_verified
            if payload.parental_consent_verified is not None
            else bool(existing_target.get("parental_consent"))
        )
        if payload.age is not None and eff_age_check < 18 and not eff_consent_check:
            raise HTTPException(
                status_code=400,
                detail="DPDP Rules 2025: Verifiable parental consent is required for age under 18.",
            )

        needs_rel_validation = any(
            v is not None
            for v in (payload.relationship, payload.age, payload.gender, payload.previous_main_new_relationship)
        )
        validated_rel: Optional[str] = None
        old_main_id: Optional[str] = None
        old_main_new_rel: Optional[str] = None

        if needs_rel_validation:
            eff_name = payload.full_name.strip() if payload.full_name is not None else existing_target["full_name"]
            eff_age = payload.age if payload.age is not None else int(existing_target["age"])
            eff_gender = (
                payload.gender.strip().lower()
                if payload.gender is not None
                else (existing_target.get("gender") or "other").lower()
            )
            if eff_gender not in {"male", "female", "other"}:
                eff_gender = "other"
            eff_rel = (
                payload.relationship
                if payload.relationship is not None
                else _effective_relationship(existing_target, active_profiles)
            )
            if eff_rel:
                validated_rel, old_main_id, old_main_new_rel = _validate_family_relationships(
                    active_profiles,
                    editing_profile_id=profile_id,
                    candidate_name=eff_name,
                    candidate_age=eff_age,
                    candidate_gender=eff_gender,
                    candidate_relationship=eff_rel,
                    previous_main_new_relationship=payload.previous_main_new_relationship,
                )

        sets: List[str] = []
        vals: List[Any] = []

        if payload.full_name is not None:
            col = "full_name_enc" if "full_name_enc" in pcols else "full_name"
            vals.append(_encrypt_bytes(payload.full_name.strip()) if col == "full_name_enc" else payload.full_name.strip())
            sets.append(f"{col} = ${len(vals)}")
        if payload.age is not None:
            vals.append(payload.age)
            sets.append(f"age = ${len(vals)}")
        if payload.gender is not None:
            g = payload.gender.strip().lower()
            vals.append(g if g in {"male", "female", "other"} else "other")
            sets.append(f"gender = ${len(vals)}")
        if payload.abha_address is not None:
            clean_abha = payload.abha_address.strip() or None
            if "abha_address_enc" in pcols:
                vals.append(_encrypt_bytes(clean_abha) if clean_abha else None)
                sets.append(f"abha_address_enc = ${len(vals)}")
            elif "abha_address" in pcols:
                vals.append(clean_abha)
                sets.append(f"abha_address = ${len(vals)}")
        if payload.parental_consent_verified is not None:
            if "parental_consent_verified" in pcols:
                vals.append(payload.parental_consent_verified)
                sets.append(f"parental_consent_verified = ${len(vals)}")
            elif "parental_consent" in pcols:
                vals.append(payload.parental_consent_verified)
                sets.append(f"parental_consent = ${len(vals)}")
        if validated_rel is not None:
            if "relationship" in pcols:
                vals.append(validated_rel)
                sets.append(f"relationship = ${len(vals)}")
            if "is_default" in pcols:
                vals.append(validated_rel == "main")
                sets.append(f"is_default = ${len(vals)}")

        clean_prefs = None
        if payload.ui_preferences is not None:
            clean_prefs = _sanitize_ui_preferences(payload.ui_preferences)
            if "ui_preferences" in pcols:
                vals.append(json.dumps(clean_prefs))
                sets.append(f"ui_preferences = ${len(vals)}::jsonb")

        if not sets:
            return {
                "status": "NO_CHANGES",
                "profile_id": profile_id,
                "relationship": validated_rel or existing_target.get("relationship"),
                "ui_preferences": clean_prefs,
            }

        vals.extend([profile_id, account_id])
        pid_idx = len(vals) - 1
        aid_idx = len(vals)

        async with conn.transaction():
            if old_main_id and old_main_new_rel:
                reassign_sets = []
                reassign_vals: List[Any] = []
                if "is_default" in pcols:
                    reassign_vals.append(False)
                    reassign_sets.append(f"is_default = ${len(reassign_vals)}")
                if "relationship" in pcols:
                    reassign_vals.append(old_main_new_rel)
                    reassign_sets.append(f"relationship = ${len(reassign_vals)}")
                if reassign_sets:
                    reassign_vals.extend([old_main_id, account_id])
                    await conn.execute(
                        f"UPDATE profiles SET {', '.join(reassign_sets)} WHERE profile_id = ${len(reassign_vals)-1} AND account_id = ${len(reassign_vals)}::uuid",
                        *reassign_vals,
                    )

            res = await conn.fetchrow(
                f"""
                UPDATE profiles
                SET {', '.join(sets)}
                WHERE profile_id = ${pid_idx} AND account_id = ${aid_idx}::uuid
                RETURNING profile_id
                """,
                *vals,
            )
            if not res:
                raise HTTPException(status_code=404, detail="Profile not found.")

    return {
        "status": "UPDATED",
        "profile_id": profile_id,
        "relationship": validated_rel or existing_target.get("relationship"),
        "is_default": (validated_rel == "main") if validated_rel is not None else existing_target.get("is_default"),
        "ui_preferences": clean_prefs,
    }


# ============================================================================
# REPORTS LISTING, SMART UPLOAD (<75% -> >80% OTHER -> NEW PROFILE) & CONFIRM
# ============================================================================
@app.get("/api/v1/profiles/{profile_id}/reports")
async def list_profile_reports(
    profile_id: str,
    include_deleted: bool = True,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    pool = _get_pool()
    await _ensure_table_columns(pool)
    rcols = _TABLE_COLUMNS.get("reports", set())
    uri_col = "gcs_uri" if "gcs_uri" in rcols else "s3_encrypted_uri"
    src_expr = "COALESCE(lab_name, source_type)" if "lab_name" in rcols else "source_type"
    rdate_expr = "report_date" if "report_date" in rcols else "created_at::date"
    has_deleted = "deleted_at" in rcols
    del_select = (
        "deleted_at, purge_after, COALESCE(deleted_with_profile, FALSE) AS deleted_with_profile"
        if has_deleted
        else "NULL::timestamptz AS deleted_at, NULL::timestamptz AS purge_after, FALSE AS deleted_with_profile"
    )
    del_filter = "AND ($3::boolean = TRUE OR deleted_at IS NULL)" if has_deleted else ""
    order_clause = (
        f"ORDER BY (deleted_at IS NOT NULL), {rdate_expr} DESC, created_at DESC"
        if has_deleted
        else f"ORDER BY {rdate_expr} DESC, created_at DESC"
    )

    async with pool.acquire() as conn:
        sql = f"""
            SELECT report_id::text, profile_id, source_type,
                   {src_expr} AS source_name,
                   {rdate_expr} AS report_date, {uri_col} AS uri, status, created_at, {del_select}
            FROM reports
            WHERE profile_id = $1
              AND account_id = $2::uuid
              {del_filter}
            {order_clause}
        """
        rep_rows = await (
            conn.fetch(sql, profile_id, account_id, include_deleted)
            if has_deleted
            else conn.fetch(sql, profile_id, account_id)
        )

        report_ids = [r["report_id"] for r in rep_rows]
        obs_by_report: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

        if report_ids:
            obs_rows = await conn.fetch(
                """
                SELECT report_id::text, loinc_code, parameter_name,
                       value_numeric, unit, ref_low, ref_high, flag
                FROM lab_observations
                WHERE report_id = ANY($1::uuid[])
                ORDER BY parameter_name ASC
                """,
                report_ids,
            )
            for o in obs_rows:
                obs_by_report[o["report_id"]].append(
                    {
                        "loinc_code": _clean_loinc_for_api(o["loinc_code"]),
                        "parameter": o["parameter_name"],
                        "value": float(o["value_numeric"]),
                        "unit": o["unit"] or "",
                        "ref_low": float(o["ref_low"]) if o["ref_low"] is not None else None,
                        "ref_high": float(o["ref_high"]) if o["ref_high"] is not None else None,
                        "flag": o["flag"] or "NORMAL",
                    }
                )

    reports = []
    for r in rep_rows:
        uri = r["uri"] or ""
        fname = uri.rsplit("/", 1)[-1] if "/" in uri else uri
        fname = _URI_HASH_PREFIX.sub(r"\2", fname)
        created_iso = r["created_at"].isoformat() if r["created_at"] else None
        reports.append(
            {
                "report_id": r["report_id"],
                "profile_id": r["profile_id"],
                "source_type": r["source_type"],
                "source_name": r["source_name"],
                "report_date": r["report_date"].isoformat() if r["report_date"] else None,
                "created_at": created_iso,
                "uploaded_at": created_iso,
                "file_name": fname or "report.pdf",
                "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
                "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
                "deleted_with_profile": bool(r["deleted_with_profile"]),
                "observations": obs_by_report.get(r["report_id"], []),
            }
        )

    return {"reports": reports}


@app.post("/api/v1/reports/upload")
async def upload_report(
    file: UploadFile = File(...),
    source_type: str = Form(default="SCAN_UPLOAD"),
    target_profile_id: Optional[str] = Form(default=None),
    lab_name_override: Optional[str] = Form(default=None),
    report_date_override: Optional[str] = Form(default=None),
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    mime_type = file.content_type or "application/pdf"
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", file.filename or "report.pdf")[:100]
    sha256_hex = hashlib.sha256(file_bytes).hexdigest()
    bucket_name = _cfg("GCS_REPORTS_BUCKET", "medsaar-reports")
    blob_path = f"accounts/{account_id}/{sha256_hex[:16]}_{safe_name}"
    gcs_uri = f"gs://{bucket_name}/{blob_path}"

    pool = _get_pool()
    await _ensure_table_columns(pool)
    async with pool.acquire() as conn:
        active_profiles = await _fetch_account_profiles(conn, account_id, include_deleted=False)

        # The exact same file already stored on this account: reject before running OCR
        rcols = _TABLE_COLUMNS.get("reports", set())
        uri_col = "gcs_uri" if "gcs_uri" in rcols else "s3_encrypted_uri"
        del_filter = "AND deleted_at IS NULL" if "deleted_at" in rcols else ""
        same_file = await conn.fetchrow(
            f"""
            SELECT report_id::text, profile_id, lab_name, report_date, created_at
            FROM reports
            WHERE account_id = $1::uuid
              AND profile_id = ANY($2::text[])
              AND strpos({uri_col}, $3) > 0 {del_filter}
            LIMIT 1
            """,
            account_id,
            [p["profile_id"] for p in active_profiles],
            f"/{sha256_hex[:16]}_",
        )
    if same_file:
        return _duplicate_response(same_file, same_file["profile_id"], "SAME_FILE")

    # Allow 0-profile direct uploads: sanitize target_profile_id if no active profile matches
    clean_target_pid = (target_profile_id or "").strip() or None
    if clean_target_pid and not any(p["profile_id"] == clean_target_pid for p in active_profiles):
        clean_target_pid = None

    thread_id = f"thr-{secrets.token_hex(6)}"
    config = {"configurable": {"thread_id": thread_id}}

    initial_state = {
        "account_id": account_id,
        "source_type": source_type,
        "target_profile_id": clean_target_pid,
        "file_bytes": file_bytes,
        "mime_type": mime_type,
        "filename": safe_name,
        "account_profiles": [
            {
                "profile_id": p["profile_id"],
                "full_name": p["full_name"],
                "gender": p.get("gender", "other"),
            }
            for p in active_profiles
        ],
    }

    try:
        result = await asyncio.to_thread(medsaar_agent.invoke, initial_state, config)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Report OCR / agent pipeline failed: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=f"Report extraction failed: {str(exc)[:240]}",
        )

    result_dict = result if isinstance(result, dict) else {}

    # Persist raw encrypted object to GCS ONLY after Vision OCR succeeds
    stored_uri = await asyncio.to_thread(
        _upload_bytes_to_gcs, blob_path, gcs_uri, file_bytes, mime_type
    )

    extracted_lab = (
        (lab_name_override or "").strip()
        or result_dict.get("extracted_lab_name")
        or source_type
    )
    extracted_dt = _parse_report_date(
        report_date_override or result_dict.get("extracted_report_date")
    )
    # OCR falls back to today when it cannot read a date, so today without an override is "unknown"
    date_known = bool((report_date_override or "").strip()) or extracted_dt != date.today()
    extracted_obs = result_dict.get("extracted_observations") or []

    # Check if LangGraph paused for smart profile-resolution HITL confirmation
    interrupt_payload = _extract_interrupt_payload(medsaar_agent, config, result)

    # When the account has 0 active profiles (user skipped initial profile creation),
    # always pause with a pre-filled CREATE_NEW_PROFILE payload extracted from the report.
    if not active_profiles:
        base_payload = dict(interrupt_payload) if isinstance(interrupt_payload, dict) else {}
        ext_details = base_payload.get("extracted_patient_details") or {}
        ext_name = (
            base_payload.get("extracted_name_on_report")
            or base_payload.get("extracted_patient_name")
            or ext_details.get("full_name")
            or result_dict.get("extracted_patient_name")
            or ""
        )
        ext_age = (
            base_payload.get("extracted_age_on_report")
            if base_payload.get("extracted_age_on_report") is not None
            else (
                base_payload.get("extracted_patient_age")
                if base_payload.get("extracted_patient_age") is not None
                else (
                    base_payload.get("extracted_age")
                    if base_payload.get("extracted_age") is not None
                    else (
                        ext_details.get("age")
                        if ext_details.get("age") is not None
                        else result_dict.get("extracted_patient_age")
                    )
                )
            )
        )
        ext_gender = (
            base_payload.get("extracted_gender_on_report")
            or base_payload.get("extracted_patient_gender")
            or base_payload.get("extracted_gender")
            or ext_details.get("gender")
            or result_dict.get("extracted_patient_gender")
            or "other"
        )
        interrupt_payload = {
            **base_payload,
            "action_required": "CONFIRM_PROFILE_MAPPING",
            "reason": "NO_EXISTING_PROFILES",
            "recommended_action": "CREATE_NEW_PROFILE",
            "extracted_name_on_report": ext_name,
            "extracted_patient_name": ext_name,
            "extracted_age_on_report": ext_age,
            "extracted_patient_age": ext_age,
            "extracted_age": ext_age,
            "extracted_gender_on_report": ext_gender,
            "extracted_patient_gender": ext_gender,
            "extracted_gender": ext_gender,
            "extracted_patient_details": {
                "full_name": ext_name,
                "age": ext_age,
                "gender": ext_gender,
            },
            "suggested_new_profile": {
                "full_name": ext_name,
                "age": ext_age,
                "gender": ext_gender,
            },
            "extracted_lab_name": extracted_lab,
            "extracted_report_date": extracted_dt.isoformat(),
            "best_similarity_score": 0.0,
            "target_similarity_score": 0.0,
            "suggested_profiles": [],
            "other_profile_suggestions": [],
            "observations_count": len(extracted_obs),
        }

    if interrupt_payload is not None:
        _PENDING_UPLOADS[thread_id] = {
            "account_id": account_id,
            "source_type": source_type,
            "lab_name": extracted_lab,
            "report_date": extracted_dt,
            "date_known": date_known,
            "gcs_uri": stored_uri,
            "observations": extracted_obs,
        }
        return {
            "status": "AWAITING_PROFILE_CONFIRM",
            "thread_id": thread_id,
            "gcs_uri": stored_uri,
            **interrupt_payload,
        }

    # Auto-matched (100% match with uploading profile) — save directly with Source + Date dedup
    resolved_pid = result_dict.get("resolved_profile_id") or clean_target_pid or active_profiles[0]["profile_id"]
    async with pool.acquire() as conn:
        duplicate = await _find_duplicate_report(
            conn, profile_id=resolved_pid, uri=stored_uri, lab_name=extracted_lab,
            report_date=extracted_dt, date_known=date_known,
        )
        if duplicate:
            return duplicate
        async with conn.transaction():
            report_id, was_dedup, inserted, updated = await _upsert_deduplicated_report(
                conn,
                account_id=account_id,
                profile_id=resolved_pid,
                source_type=source_type,
                lab_name=extracted_lab,
                report_date=extracted_dt,
                gcs_uri=stored_uri,
                observations=extracted_obs,
            )
        analytics_report = await _compute_profile_longitudinal_analytics(conn, resolved_pid, account_id)

    return {
        "status": "COMPLETED",
        "report_id": report_id,
        "profile_id": resolved_pid,
        "source_name": extracted_lab,
        "report_date": extracted_dt.isoformat(),
        "deduplicated": was_dedup,
        "inserted_observations": inserted,
        "updated_observations": updated,
        "observations": extracted_obs,
        "analytics_report": analytics_report,
    }


@app.post("/api/v1/reports/confirm-profile")
async def confirm_profile_mapping(
    payload: ConfirmProfileRequest,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    pending = _PENDING_UPLOADS.get(payload.thread_id)
    if not pending or pending["account_id"] != account_id:
        raise HTTPException(
            status_code=404,
            detail="Pending upload confirmation expired or not found. Please re-upload the report.",
        )

    # Verify chosen (or newly created) profile belongs to this account
    pool = _get_pool()
    await _ensure_table_columns(pool)
    async with pool.acquire() as conn:
        profs = await _fetch_account_profiles(conn, account_id, include_deleted=False)
        if not any(p["profile_id"] == payload.confirmed_profile_id for p in profs):
            raise HTTPException(status_code=404, detail="Confirmed profile not found or inactive.")

    config = {"configurable": {"thread_id": payload.thread_id}}
    try:
        resumed = await asyncio.to_thread(
            medsaar_agent.invoke,
            Command(resume={"confirmed_profile_id": payload.confirmed_profile_id}),
            config,
        )
    except Exception as exc:
        logger.warning("LangGraph resume notice (%s); persisting from pending cache.", exc)
        resumed = {}

    observations = (resumed.get("extracted_observations") if isinstance(resumed, dict) else None) or pending["observations"]

    async with pool.acquire() as conn:
        duplicate = await _find_duplicate_report(
            conn,
            profile_id=payload.confirmed_profile_id,
            uri=pending["gcs_uri"],
            lab_name=pending["lab_name"],
            report_date=pending["report_date"],
            date_known=pending["date_known"],
        )
        if duplicate:
            _PENDING_UPLOADS.pop(payload.thread_id, None)
            return duplicate
        async with conn.transaction():
            report_id, was_dedup, inserted, updated = await _upsert_deduplicated_report(
                conn,
                account_id=account_id,
                profile_id=payload.confirmed_profile_id,
                source_type=pending["source_type"],
                lab_name=pending["lab_name"],
                report_date=pending["report_date"],
                gcs_uri=pending["gcs_uri"],
                observations=observations,
            )
        analytics_report = await _compute_profile_longitudinal_analytics(
            conn, payload.confirmed_profile_id, account_id
        )

    _PENDING_UPLOADS.pop(payload.thread_id, None)

    return {
        "status": "COMPLETED",
        "report_id": report_id,
        "profile_id": payload.confirmed_profile_id,
        "source_name": pending["lab_name"],
        "report_date": pending["report_date"].isoformat(),
        "deduplicated": was_dedup,
        "inserted_observations": inserted,
        "updated_observations": updated,
        "observations": observations,
        "analytics_report": analytics_report,
    }


# ============================================================================
# LONGITUDINAL ANALYTICS (ALL HISTORICAL DATES + >= 2 OOR) & DOCTOR PDF EXPORT
# ============================================================================
async def _compute_profile_longitudinal_analytics(
    conn: asyncpg.Connection,
    profile_id: str,
    account_id: str,
) -> Dict[str, Any]:
    """
    Computes longitudinal analytics across 100% of active historical dates for a
    profile, canonicalizing variant lab test names and flagging every biomarker
    with >= 2 out-of-range values (both consecutive and intermittent).
    """
    rcols = _TABLE_COLUMNS.get("reports", set())
    pcols = _TABLE_COLUMNS.get("profiles", set())
    r_del = "AND r.deleted_at IS NULL" if "deleted_at" in rcols else ""
    p_del = "AND p.deleted_at IS NULL" if "deleted_at" in pcols else ""
    src_expr = "COALESCE(r.lab_name, r.source_type)" if "lab_name" in rcols else "r.source_type"
    rdate_expr = "r.report_date" if "report_date" in rcols else "r.created_at::date"

    rows = await conn.fetch(
        f"""
        SELECT o.parameter_name, o.loinc_code, o.value_numeric, o.unit,
               o.ref_low, o.ref_high, o.flag, o.observed_at,
               r.report_id::text, r.source_type, {src_expr} AS source_name
        FROM lab_observations o
        JOIN reports r  ON r.report_id  = o.report_id
        JOIN profiles p ON p.profile_id = r.profile_id
        WHERE o.profile_id = $1
          AND p.account_id = $2::uuid
          {r_del}
          {p_del}
        ORDER BY o.observed_at ASC, o.parameter_name ASC
        """,
        profile_id,
        account_id,
    )

    rep_rows = await conn.fetch(
        f"""
        SELECT r.report_id::text,
               {rdate_expr} AS report_date,
               r.source_type,
               {src_expr} AS source_name,
               (SELECT COUNT(*) FROM lab_observations lo WHERE lo.report_id = r.report_id) AS parameter_count
        FROM reports r
        JOIN profiles p ON p.profile_id = r.profile_id
        WHERE r.profile_id = $1
          AND p.account_id = $2::uuid
          {r_del}
          {p_del}
        ORDER BY {rdate_expr} DESC, r.created_at DESC
        """,
        profile_id,
        account_id,
    )

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    canon_meta: Dict[str, Dict[str, str]] = {}
    raw_labels_by_key: Dict[str, Set[str]] = defaultdict(set)
    all_dates_set: Set[str] = set()

    for r in rows:
        raw_name = str(r["parameter_name"] or "").strip()
        if not raw_name or r["value_numeric"] is None:
            continue
        cinfo = _canonicalize_biomarker(raw_name, r["loinc_code"])
        key = cinfo["key"]
        canon_meta[key] = cinfo
        raw_labels_by_key[key].add(raw_name)

        obs_date = r["observed_at"].isoformat()[:10] if r["observed_at"] else ""
        if obs_date:
            all_dates_set.add(obs_date)

        rec = dict(r)
        rec["_obs_date"] = obs_date
        rec["_raw_label"] = raw_name
        grouped[key].append(rec)

    parameters: List[Dict[str, Any]] = []
    persistent_alerts: List[Dict[str, Any]] = []
    recurring_alerts: List[Dict[str, Any]] = []
    single_watchlist: List[Dict[str, Any]] = []
    suggested_specialists: Set[str] = set()

    for key, recs in grouped.items():
        recs.sort(key=lambda x: (x["_obs_date"], str(x.get("report_id") or "")))

        # Deduplicate exact (date, source, value) in case legacy duplicate rows exist
        deduped_recs: List[Dict[str, Any]] = []
        seen_sig: Set[Tuple[str, str, float]] = set()
        for rec in recs:
            sig = (
                rec["_obs_date"],
                str(rec.get("source_name") or "").lower().strip(),
                round(float(rec["value_numeric"]), 4),
            )
            if sig not in seen_sig:
                seen_sig.add(sig)
                deduped_recs.append(rec)

        cinfo = canon_meta[key]
        latest_ref_low = next(
            (float(r["ref_low"]) for r in reversed(deduped_recs) if r["ref_low"] is not None),
            None,
        )
        latest_ref_high = next(
            (float(r["ref_high"]) for r in reversed(deduped_recs) if r["ref_high"] is not None),
            None,
        )
        latest_unit = next((str(r["unit"]).strip() for r in reversed(deduped_recs) if r.get("unit")), "")

        series: List[Dict[str, Any]] = []
        total_oor = 0
        consecutive_oor = 0
        max_consecutive_oor = 0

        for rec in deduped_recs:
            val = float(rec["value_numeric"])
            rlow = float(rec["ref_low"]) if rec["ref_low"] is not None else latest_ref_low
            rhigh = float(rec["ref_high"]) if rec["ref_high"] is not None else latest_ref_high
            flag = _evaluate_flag(val, rlow, rhigh)
            if flag == "NORMAL" and str(rec.get("flag") or "").upper() in {"HIGH", "LOW", "CRITICAL"}:
                if rlow is None and rhigh is None:
                    flag = str(rec["flag"]).upper()

            is_oor = flag != "NORMAL"
            if is_oor:
                total_oor += 1
                consecutive_oor += 1
                max_consecutive_oor = max(max_consecutive_oor, consecutive_oor)
            else:
                consecutive_oor = 0

            series.append(
                {
                    "date": rec["_obs_date"],
                    "value": val,
                    "unit": (rec.get("unit") or latest_unit or "").strip(),
                    "ref_low": rlow,
                    "ref_high": rhigh,
                    "flag": flag,
                    "source_name": rec.get("source_name") or "",
                    "source_type": rec.get("source_type") or "",
                    "raw_label": rec["_raw_label"],
                }
            )

        latest = series[-1]
        direction_ui = "Baseline"
        trend_code = "INSUFFICIENT_DATA"
        net_delta: Optional[float] = None
        if len(series) >= 2:
            delta = round(series[-1]["value"] - series[-2]["value"], 2)
            net_delta = round(series[-1]["value"] - series[0]["value"], 3)
            if delta > 0:
                direction_ui = f"Rising (+{delta})"
                trend_code = "INCREASING"
            elif delta < 0:
                direction_ui = f"Falling ({delta})"
                trend_code = "DECREASING"
            else:
                direction_ui = "Stable (0)"
                trend_code = "STABLE"

        is_recurring = total_oor >= 2
        is_persistent = consecutive_oor >= 2
        if is_persistent:
            pattern_type = "PERSISTENT_CONSECUTIVE"
        elif is_recurring:
            pattern_type = "RECURRING_INTERMITTENT"
        elif total_oor == 1:
            pattern_type = "SINGLE_OOR"
        else:
            pattern_type = "NORMAL"

        pname = cinfo["canonical_name"]
        specialist = cinfo["suggested_specialist"]

        param_obj = {
            "parameter": pname,
            "loinc_code": _clean_loinc_for_api(cinfo["loinc_code"]),
            "clinical_panel": cinfo["clinical_panel"],
            "latest_value": latest["value"],
            "unit": latest["unit"] or latest_unit,
            "ref_low": latest_ref_low,
            "ref_high": latest_ref_high,
            "latest_flag": latest["flag"],
            "trend_direction": direction_ui,
            "trend_code": trend_code,
            "net_delta": net_delta,
            "total_readings": len(series),
            "consecutive_abnormal": consecutive_oor,
            "consecutive_out_of_range_count": consecutive_oor,
            "max_consecutive_out_of_range_count": max_consecutive_oor,
            "total_out_of_range_count": total_oor,
            "is_persistently_out_of_range": is_persistent,
            "is_recurring_out_of_range": is_recurring,
            "pattern_type": pattern_type,
            "suggested_specialist": specialist,
            "raw_labels": sorted(raw_labels_by_key[key]),
            "history": series,
        }
        parameters.append(param_obj)

        if is_recurring:
            suggested_specialists.add(specialist)
            if is_persistent:
                note = (
                    f"{pname} has remained {latest['flag'].lower()} across {consecutive_oor} "
                    f"consecutive reports ({total_oor}/{len(series)} total out-of-range). "
                    f"Consider consulting a {specialist}."
                )
            else:
                note = (
                    f"{pname} recorded {total_oor} out-of-range readings across {len(series)} "
                    f"historical reports (latest: {latest['value']} {latest['unit']}, {latest['flag']}). "
                    f"Consider consulting a {specialist}."
                )

            alert_obj = {
                "parameter": pname,
                "loinc_code": _clean_loinc_for_api(cinfo["loinc_code"]),
                "consecutive_count": consecutive_oor,
                "total_out_of_range_count": total_oor,
                "total_readings": len(series),
                "pattern_type": pattern_type,
                "flag": latest["flag"],
                "suggested_specialist": specialist,
                "note": note,
            }
            recurring_alerts.append(alert_obj)
            persistent_alerts.append(alert_obj)
        elif total_oor == 1:
            single_watchlist.append(param_obj)

    parameters.sort(
        key=lambda x: (
            0 if x["is_recurring_out_of_range"] else (1 if x["total_out_of_range_count"] == 1 else 2),
            x["parameter"].lower(),
        )
    )

    source_reports = [
        {
            "report_id": rr["report_id"],
            "report_date": rr["report_date"].isoformat()[:10] if rr["report_date"] else "",
            "source_name": rr["source_name"] or rr["source_type"] or "Uploaded Report",
            "source_type": rr["source_type"] or "SCAN_UPLOAD",
            "parameter_count": int(rr["parameter_count"] or 0),
        }
        for rr in rep_rows
    ]

    all_dates = sorted(all_dates_set)
    return {
        "disclaimer": MANDATORY_DISCLAIMER,
        "profile_id": profile_id,
        "all_dates": all_dates,
        "summary_counts": {
            "total_biomarkers": len(parameters),
            "recurring_oor": len(recurring_alerts),
            "single_oor": len(single_watchlist),
            "normal_all": sum(1 for p in parameters if p["total_out_of_range_count"] == 0),
        },
        "parameters": parameters,
        "persistent_alerts": persistent_alerts,
        "recurring_out_of_range_alerts": recurring_alerts,
        "suggested_doctors_to_consult": sorted(suggested_specialists),
        "source_reports": source_reports,
    }


@app.get("/api/v1/profiles/{profile_id}/analytics")
async def get_profile_analytics(
    profile_id: str,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    pool = _get_pool()
    await _ensure_table_columns(pool)
    async with pool.acquire() as conn:
        return await _compute_profile_longitudinal_analytics(conn, profile_id, account_id)


@app.get("/api/v1/profiles/{profile_id}/export/doctor-pdf")
async def export_doctor_pdf(
    profile_id: str,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    """
    Generates and streams the structured A4 Clinical Doctor PDF across ALL
    historical active dates for the authenticated owner's profile.
    Patient PII is decrypted strictly in short-lived memory and never logged.
    """
    pool = _get_pool()
    await _ensure_table_columns(pool)
    async with pool.acquire() as conn:
        active_profiles = await _fetch_account_profiles(conn, account_id, include_deleted=False)
        profile_meta = next((p for p in active_profiles if p["profile_id"] == profile_id), None)
        if not profile_meta:
            raise HTTPException(status_code=404, detail="Profile not found or deleted.")

        analytics = await _compute_profile_longitudinal_analytics(conn, profile_id, account_id)

    # Normalize trend_direction to canonical trend_code for doctor_pdf vector badges
    pdf_analytics = dict(analytics)
    pdf_analytics["parameters"] = [
        {**p, "trend_direction": p.get("trend_code") or p.get("trend_direction")}
        for p in analytics["parameters"]
    ]

    pdf_bytes = await asyncio.to_thread(build_doctor_report_pdf, profile_meta, pdf_analytics)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="MedSaar_Doctor_Report_{profile_id}.pdf"',
            "Cache-Control": "no-store",
        },
    )


# ============================================================================
# LIVE ABDM V3 HIU CONSENT INITIATION, STATUS & FIDELIUS CALLBACKS (UNCHANGED)
# ============================================================================
def _abdm_urls() -> Dict[str, str]:
    if _cfg("ABDM_MODE", "SANDBOX").upper() == "LIVE":
        return {"hiecm": "https://apis.abdm.gov.in/api/hiecm", "cm_id": "abdm"}
    return {"hiecm": "https://dev.abdm.gov.in/api/hiecm", "cm_id": "sbx"}


async def _fetch_abdm_v3_token() -> str:
    urls = _abdm_urls()
    cid = _cfg("ABDM_CLIENT_ID")
    csec = _cfg("ABDM_CLIENT_SECRET")
    if not cid or not csec:
        raise HTTPException(status_code=503, detail="ABDM_CLIENT_ID / ABDM_CLIENT_SECRET not configured.")

    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            f"{urls['hiecm']}/gateway/v3/sessions",
            headers={
                "REQUEST-ID": str(uuid.uuid4()),
                "TIMESTAMP": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "X-CM-ID": urls["cm_id"],
            },
            json={"clientId": cid, "clientSecret": csec, "grantType": "client_credentials"},
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"ABDM V3 session auth failed ({resp.status_code}): {resp.text[:300]}",
            )
        return resp.json()["accessToken"]


@app.post("/api/v1/abdm/v3/consent/init")
async def init_abdm_consent(
    payload: AbdmConsentInitRequest,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    hiu_id = _cfg("ABDM_HIU_ID")
    if not hiu_id or hiu_id == "YOUR_HIU_ID":
        raise HTTPException(
            status_code=503,
            detail="ABDM_HIU_ID is not configured yet. Link a Sandbox HFR HIU facility ID first.",
        )

    urls = _abdm_urls()
    token = await _fetch_abdm_v3_token()
    now = datetime.now(timezone.utc)
    req_id = str(uuid.uuid4())
    from_dt = now - timedelta(days=payload.lookback_days)
    to_dt = now - timedelta(minutes=1)
    erase_dt = now + timedelta(days=30)

    body = {
        "consent": {
            "purpose": {"text": "Care Management", "code": "CAREMGT"},
            "patient": {"id": payload.abha_address.strip()},
            "hiu": {"id": hiu_id},
            "requester": {
                "name": "MedSaar Clinical Vault",
                "identifier": {"type": "REGNO", "value": hiu_id, "system": "https://www.mciindia.org"},
            },
            "hiTypes": ["DiagnosticReport"],
            "permission": {
                "accessMode": "VIEW",
                "dateRange": {
                    "from": from_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "to": to_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                },
                "dataEraseAt": erase_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "frequency": {"unit": "HOUR", "value": 1, "repeats": 0},
            },
        }
    }

    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            f"{urls['hiecm']}/consent/v3/request/init",
            headers={
                "Authorization": f"Bearer {token}",
                "REQUEST-ID": req_id,
                "TIMESTAMP": now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "X-CM-ID": urls["cm_id"],
                "X-HIU-ID": hiu_id,
            },
            json=body,
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"ABDM V3 consent init failed ({resp.status_code}): {resp.text[:300]}",
            )

    if "abdm_consent_requests" in _TABLE_COLUMNS:
        pool = _get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO abdm_consent_requests (
                    consent_request_id, account_id, profile_id, abha_address_enc,
                    status, date_range_from, date_range_to, data_erase_at
                )
                VALUES ($1::uuid, $2::uuid, $3, $4, 'REQUESTED', $5, $6, $7)
                """,
                req_id,
                account_id,
                payload.profile_id,
                _encrypt_bytes(payload.abha_address.strip()),
                from_dt,
                to_dt,
                erase_dt,
            )

    return {
        "consent_request_id": req_id,
        "status": "REQUESTED",
        "abha_address": payload.abha_address.strip(),
        "abdm_mode": _cfg("ABDM_MODE", "SANDBOX"),
    }


@app.get("/api/v1/abdm/v3/consent/{consent_request_id}")
async def get_abdm_consent_status(
    consent_request_id: str,
    account_id: str = Depends(sec_mod.get_current_account_id),
):
    if "abdm_consent_requests" not in _TABLE_COLUMNS:
        return {"consent_request_id": consent_request_id, "status": "REQUESTED"}
    pool = _get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT consent_request_id::text, status, updated_at
            FROM abdm_consent_requests
            WHERE consent_request_id = $1::uuid AND account_id = $2::uuid
            """,
            consent_request_id,
            account_id,
        )
    if not row:
        raise HTTPException(status_code=404, detail="Consent request not found.")
    return {
        "consent_request_id": row["consent_request_id"],
        "status": row["status"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


def _decrypt_fidelius_entry(
    encrypted_b64: str,
    hiu_private_raw: bytes,
    hiu_nonce: bytes,
    hip_public_b64: str,
    hip_nonce_b64: str,
) -> Dict[str, Any]:
    hiu_priv = x25519.X25519PrivateKey.from_private_bytes(hiu_private_raw)
    hip_pub = serialization.load_der_public_key(base64.b64decode(hip_public_b64))
    shared_secret = hiu_priv.exchange(hip_pub)

    hip_nonce = base64.b64decode(hip_nonce_b64)
    xor_nonce = bytes(a ^ b for a, b in zip(hiu_nonce, hip_nonce))
    aes_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=xor_nonce[:20], info=b"").derive(shared_secret)
    plaintext = AESGCM(aes_key).decrypt(xor_nonce[20:32], base64.b64decode(encrypted_b64), None)
    return json.loads(plaintext.decode("utf-8"))


@app.post("/api/v3/hiu/consent/request/on-init", status_code=202)
async def abdm_on_init(request: Request):
    body = await request.json()
    logger.info("ABDM V3 on-init received: %s", str(body)[:240])
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/consent/request/notify", status_code=202)
async def abdm_consent_notify(request: Request):
    body = await request.json()
    notif = body.get("notification") or {}
    req_id = notif.get("consentRequestId")
    status = (notif.get("status") or "").upper()
    logger.info("ABDM V3 consent notify req=%s status=%s", req_id, status)

    if req_id and "abdm_consent_requests" in _TABLE_COLUMNS:
        pool = _get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE abdm_consent_requests
                SET status = $1, updated_at = NOW()
                WHERE consent_request_id = $2::uuid
                """,
                status or "UPDATED",
                req_id,
            )
            if status == "REVOKED" and "abdm_hiu_keys" in _TABLE_COLUMNS:
                await conn.execute(
                    "DELETE FROM abdm_hiu_keys WHERE consent_request_id = $1::uuid",
                    req_id,
                )
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/consent/on-fetch", status_code=202)
async def abdm_consent_on_fetch(request: Request):
    body = await request.json()
    logger.info("ABDM V3 on-fetch received: %s", str(body)[:240])
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/health-information/on-request", status_code=202)
async def abdm_hi_on_request(request: Request):
    body = await request.json()
    logger.info("ABDM V3 HI on-request received: %s", str(body)[:240])
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/health-information/push", status_code=202)
async def abdm_hi_push(request: Request):
    body = await request.json()
    tx_id = body.get("transactionId")
    logger.info("ABDM V3 HI push received for transactionId=%s", tx_id)

    if not tx_id or "abdm_hiu_keys" not in _TABLE_COLUMNS:
        return {"status": "ACCEPTED"}

    pool = _get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT k.private_key_enc, k.nonce_enc, c.account_id::text, c.profile_id, c.consent_request_id::text
            FROM abdm_hiu_keys k
            JOIN abdm_consent_requests c ON c.consent_request_id = k.consent_request_id
            WHERE k.transaction_id = $1::uuid
            """,
            tx_id,
        )
        if not row:
            return {"status": "ACCEPTED"}

        priv_raw = base64.b64decode(_decrypt_bytes(row["private_key_enc"]) or "")
        nonce_raw = base64.b64decode(_decrypt_bytes(row["nonce_enc"]) or "")
        km = body.get("keyMaterial") or {}
        hip_pub = (km.get("dhPublicKey") or {}).get("keyValue", "")
        hip_nonce = km.get("nonce", "")

        for entry in body.get("entries") or []:
            enc_content = entry.get("content")
            if not enc_content:
                continue
            try:
                fhir = _decrypt_fidelius_entry(enc_content, priv_raw, nonce_raw, hip_pub, hip_nonce)
                obs_list = []
                for fe in fhir.get("entry") or []:
                    res = fe.get("resource") or {}
                    if res.get("resourceType") != "Observation":
                        continue
                    vq = res.get("valueQuantity") or {}
                    if vq.get("value") is None:
                        continue
                    coding = ((res.get("code") or {}).get("coding") or [{}])[0]
                    rr = (res.get("referenceRange") or [{}])[0]
                    obs_list.append(
                        {
                            "loinc_code": coding.get("code"),
                            "parameter_name": (res.get("code") or {}).get("text") or coding.get("display", "Unknown"),
                            "value_numeric": float(vq["value"]),
                            "unit": vq.get("unit") or vq.get("code") or "",
                            "ref_low": (rr.get("low") or {}).get("value"),
                            "ref_high": (rr.get("high") or {}).get("value"),
                        }
                    )

                if obs_list:
                    async with conn.transaction():
                        await _upsert_deduplicated_report(
                            conn,
                            account_id=row["account_id"],
                            profile_id=row["profile_id"],
                            source_type="ABDM_FHIR",
                            lab_name="ABDM Verified HIP",
                            report_date=date.today(),
                            gcs_uri=f"abdm://{tx_id}",
                            observations=obs_list,
                        )
            except Exception as exc:
                logger.exception("Fidelius decryption / FHIR ingest failed: %s", exc)

        await conn.execute(
            "UPDATE abdm_consent_requests SET status = 'COMPLETED', updated_at = NOW() WHERE consent_request_id = $1::uuid",
            row["consent_request_id"],
        )

    return {"status": "ACCEPTED"}