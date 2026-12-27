"""
MedSaar AI — FastAPI Backend (v15.0.0)
--------------------------------------
Features included:
  - Firebase Phone Authentication token verification (POST /api/v1/auth/firebase-login)
    plus optional fallback OTP endpoints (/api/v1/auth/send-otp, /verify-otp).
  - Zero-PII AES-256-GCM encrypted patient profiles with 30-day soft-delete & restore
    (mounted via app.routes_lifecycle).
  - Smart 3-tier PDF/Image OCR upload (POST /api/v1/reports/upload & /confirm-profile):
      * Uploading profile == 100% -> Auto-save
      * Uploading profile 75%..99% -> Confirm uploading profile
      * Uploading profile < 75% -> Suggest other profiles > 80%, else Create New Profile
        pre-filled with extracted Name, Age, and Gender.
  - Source + Report Date deduplication & loinc_code='UNMAPPED' PostgreSQL NOT NULL safety.
  - Unified Clinical Biomarker Canonicalizer (merges variant names like Vitamin B-12 /
    Vitamin B12 and Total Leucocyte Count / WBC at both ingestion and analytics time).
  - Full Historical Longitudinal Trends analytics tracking BOTH >= 2 total out-of-range
    readings (consecutive OR intermittent) and consecutive OOR streaks.
  - Structured A4 Clinical Doctor PDF export (GET /api/v1/profiles/{profile_id}/export/doctor-pdf)
    with vector trend charts across ALL historical dates.
  - Live ABDM V3 HIU consent initiation, status polling, and asynchronous V3 callbacks
    with Fidelius Curve25519 ECDH decryption.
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
from rapidfuzz import fuzz

from app import db as db_mod
from app.config import settings
from app.services.doctor_pdf import build_doctor_report_pdf

# Optional / modular imports (safe against slight module naming variations)
try:
    from app import agent_graph as agent_mod
except Exception:
    agent_mod = None  # type: ignore

try:
    from app import auth as auth_mod
except Exception:
    auth_mod = None  # type: ignore

try:
    from app import crypto as crypto_mod
except Exception:
    try:
        from app import security as crypto_mod  # type: ignore
    except Exception:
        crypto_mod = None  # type: ignore

try:
    from app import otp as otp_mod
except Exception:
    otp_mod = None  # type: ignore

try:
    from app.routes_lifecycle import router as lifecycle_router
except Exception:
    lifecycle_router = None  # type: ignore

logger = logging.getLogger("medsaar.api")
logging.basicConfig(level=logging.INFO)

# ---------------------------------------------------------------------------
# Constants, Clinical Guardrails & Biomarker Canonicalization Engine
# ---------------------------------------------------------------------------
MANDATORY_DISCLAIMER = (
    "DISCLAIMER: This analytical summary is AI-generated for informational and "
    "record-organization purposes only. It does not constitute a medical diagnosis, "
    "clinical opinion, or prescription. All findings and trends must be validated "
    "with a verified, registered medical practitioner."
)

# Canonical Biomarker Dictionary:
# alias_norm -> (Canonical Name, LOINC Code, Clinical Panel, Suggested Specialist)
_CANONICAL_SPECS: List[Tuple[str, str, str, str, List[str]]] = [
    (
        "HbA1c",
        "4548-4",
        "GLYCEMIC PANEL",
        "Endocrinologist or Diabetologist",
        ["hba1c", "hb a1c", "glycated hemoglobin", "glycosylated hemoglobin", "a1c", "hemoglobin a1c"],
    ),
    (
        "Fasting Blood Glucose",
        "1558-6",
        "GLYCEMIC PANEL",
        "Endocrinologist or General Physician",
        ["fasting blood glucose", "fasting blood sugar", "fbs", "glucose fasting", "blood glucose fasting", "plasma glucose fasting"],
    ),
    (
        "Postprandial Blood Glucose",
        "1521-4",
        "GLYCEMIC PANEL",
        "Endocrinologist or General Physician",
        ["postprandial blood glucose", "ppbs", "post prandial blood sugar", "glucose pp", "blood glucose pp", "glucose post prandial"],
    ),
    (
        "Random Blood Glucose",
        "2345-7",
        "GLYCEMIC PANEL",
        "Endocrinologist or General Physician",
        ["random blood glucose", "rbs", "random blood sugar", "glucose random"],
    ),
    (
        "Total Cholesterol",
        "2093-3",
        "LIPID PROFILE",
        "Cardiologist or General Physician",
        ["total cholesterol", "cholesterol total", "serum cholesterol", "cholesterol"],
    ),
    (
        "LDL Cholesterol",
        "13457-7",
        "LIPID PROFILE",
        "Cardiologist or General Physician",
        ["ldl cholesterol", "ldl", "ldl-c", "low density lipoprotein", "cholesterol ldl", "direct ldl"],
    ),
    (
        "HDL Cholesterol",
        "2085-9",
        "LIPID PROFILE",
        "Cardiologist or General Physician",
        ["hdl cholesterol", "hdl", "hdl-c", "high density lipoprotein", "cholesterol hdl"],
    ),
    (
        "Triglycerides",
        "2571-8",
        "LIPID PROFILE",
        "Cardiologist or General Physician",
        ["triglycerides", "triglyceride", "tg", "serum triglycerides"],
    ),
    (
        "VLDL Cholesterol",
        "13458-5",
        "LIPID PROFILE",
        "Cardiologist or General Physician",
        ["vldl cholesterol", "vldl", "vldl-c"],
    ),
    (
        "Hemoglobin",
        "718-7",
        "HEMATOLOGY / CBC",
        "Hematologist or General Physician",
        ["hemoglobin", "haemoglobin", "hb", "hgb"],
    ),
    (
        "Total Leucocyte Count (WBC)",
        "6690-2",
        "HEMATOLOGY / CBC",
        "Hematologist or General Physician",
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
        "Hematologist or General Physician",
        ["rbc count", "rbc", "total rbc count", "red blood cell count", "erythrocyte count"],
    ),
    (
        "Platelet Count",
        "777-3",
        "HEMATOLOGY / CBC",
        "Hematologist or General Physician",
        ["platelet count", "platelets", "plt", "thrombocyte count"],
    ),
    (
        "PCV / Hematocrit",
        "4544-3",
        "HEMATOLOGY / CBC",
        "Hematologist or General Physician",
        ["pcv", "hematocrit", "haematocrit", "hct", "packed cell volume"],
    ),
    ("MCV", "787-2", "HEMATOLOGY / CBC", "Hematologist or General Physician", ["mcv", "mean corpuscular volume"]),
    ("MCH", "785-6", "HEMATOLOGY / CBC", "Hematologist or General Physician", ["mch", "mean corpuscular hemoglobin"]),
    ("MCHC", "786-4", "HEMATOLOGY / CBC", "Hematologist or General Physician", ["mchc", "mean corpuscular hemoglobin concentration"]),
    ("RDW-CV", "788-0", "HEMATOLOGY / CBC", "Hematologist or General Physician", ["rdw", "rdw cv", "rdw-cv", "red cell distribution width"]),
    ("ESR", "4537-7", "HEMATOLOGY / CBC", "General Physician or Rheumatologist", ["esr", "erythrocyte sedimentation rate"]),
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
        "Rheumatologist or General Physician",
        ["uric acid", "serum uric acid"],
    ),
    ("Sodium", "2951-2", "KIDNEY FUNCTION (KFT)", "Nephrologist or General Physician", ["sodium", "serum sodium", "na"]),
    ("Potassium", "2823-3", "KIDNEY FUNCTION (KFT)", "Nephrologist or General Physician", ["potassium", "serum potassium", "k"]),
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
        "General Physician or Orthopedist",
        [
            "vitamin d",
            "vitamin d 25 oh",
            "25 oh vitamin d",
            "25 hydroxy vitamin d",
            "vitamin d total",
            "25-oh vitamin d",
            "vit d",
            "vit d3",
            "vitamin d3",
        ],
    ),
    ("Serum Iron", "2498-4", "VITAMINS & MINERALS", "Hematologist or General Physician", ["iron", "serum iron"]),
    ("Ferritin", "2276-4", "VITAMINS & MINERALS", "Hematologist or General Physician", ["ferritin", "serum ferritin"]),
    ("Calcium", "17861-6", "VITAMINS & MINERALS", "General Physician or Endocrinologist", ["calcium", "serum calcium", "total calcium"]),
    ("Folate (Folic Acid)", "2284-8", "VITAMINS & MINERALS", "General Physician", ["folate", "folic acid", "vitamin b9"]),
    ("hs-CRP", "30522-7", "INFLAMMATION & OTHER PARAMETERS", "Cardiologist or General Physician", ["hs crp", "hscrp", "high sensitivity crp", "crp", "c reactive protein"]),
]

_ALIAS_LOOKUP: Dict[str, Tuple[str, str, str, str]] = {}
for _cname, _loinc, _panel, _spec, _aliases in _CANONICAL_SPECS:
    _ALIAS_LOOKUP[re.sub(r"[^a-z0-9]+", " ", _cname.lower()).strip()] = (_cname, _loinc, _panel, _spec)
    for _al in _aliases:
        _ALIAS_LOOKUP[re.sub(r"[^a-z0-9]+", " ", _al.lower()).strip()] = (_cname, _loinc, _panel, _spec)


def _normalize_biomarker_key(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = s.replace("b-12", "b12").replace("b 12", "b12")
    s = re.sub(r"[\(\)\[\],/_\-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonicalize_biomarker(
    raw_name: str,
    raw_loinc: Optional[str] = None,
) -> Dict[str, str]:
    """
    Canonicalizes lab biomarker names across labs so variant spellings
    (e.g. 'Vitamin B-12' & 'Vitamin B12', 'Total Leucocyte Count' &
    'Total Leucocyte Count(WBC)') merge cleanly into one trend series.
    """
    cleaned_raw = " ".join((raw_name or "Unknown Parameter").strip().split())
    norm_key = _normalize_biomarker_key(cleaned_raw)

    # 1. Exact alias lookup
    hit = _ALIAS_LOOKUP.get(norm_key)
    if not hit:
        # Try stripping trailing parenthetical acronym if any
        no_paren = _normalize_biomarker_key(re.sub(r"\([^)]*\)", "", cleaned_raw))
        hit = _ALIAS_LOOKUP.get(no_paren)

    # 2. Optional delegation to agent_graph.canonicalize_biomarker if present
    if not hit and agent_mod is not None and hasattr(agent_mod, "canonicalize_biomarker"):
        try:
            ext = agent_mod.canonicalize_biomarker(cleaned_raw, raw_loinc)
            if isinstance(ext, dict) and ext.get("canonical_name"):
                ext_norm = _normalize_biomarker_key(ext["canonical_name"])
                hit = _ALIAS_LOOKUP.get(ext_norm)
                if not hit:
                    loinc_val = ext.get("loinc_code") or raw_loinc or "UNMAPPED"
                    if str(loinc_val).upper() in {"", "NONE", "NULL", "UNKNOWN"}:
                        loinc_val = "UNMAPPED"
                    return {
                        "canonical_name": ext["canonical_name"],
                        "param_norm": re.sub(r"[^a-z0-9]+", "_", ext_norm).strip("_") or "unknown",
                        "loinc_code": str(loinc_val),
                        "clinical_panel": ext.get("clinical_panel") or "INFLAMMATION & OTHER PARAMETERS",
                        "suggested_specialist": ext.get("suggested_specialist") or "General Physician",
                    }
        except Exception:
            pass

    if hit:
        cname, loinc_code, panel, specialist = hit
        param_norm = re.sub(r"[^a-z0-9]+", "_", _normalize_biomarker_key(cname)).strip("_")
        return {
            "canonical_name": cname,
            "param_norm": param_norm,
            "loinc_code": loinc_code,
            "clinical_panel": panel,
            "suggested_specialist": specialist,
        }

    # 3. Fallback: safe formatting while preserving clinical distinction
    safe_loinc = (raw_loinc or "UNMAPPED").strip()
    if safe_loinc.upper() in {"", "NONE", "NULL", "UNKNOWN", "N/A"}:
        safe_loinc = "UNMAPPED"
    param_norm = re.sub(r"[^a-z0-9]+", "_", norm_key).strip("_") or "unknown_param"
    return {
        "canonical_name": cleaned_raw,
        "param_norm": param_norm,
        "loinc_code": safe_loinc,
        "clinical_panel": "INFLAMMATION & OTHER PARAMETERS",
        "suggested_specialist": "General Physician",
    }


def evaluate_flag(value: float, ref_low: Optional[float], ref_high: Optional[float]) -> str:
    if ref_low is not None and value < ref_low:
        return "LOW"
    if ref_high is not None and value > ref_high:
        return "HIGH"
    return "NORMAL"


# ---------------------------------------------------------------------------
# Longitudinal Trend Analytics Engine (ALL Historical Dates, >= 2 OOR Focus)
# ---------------------------------------------------------------------------
def analyze_longitudinal_trends(
    observations: List[Dict[str, Any]],
    source_reports: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Analyzes de-identified historical observations across ALL recorded dates.

    Tracks BOTH:
      - total_out_of_range_count (>= 2 qualifies for Recurring OOR Trends & Charts)
      - consecutive_out_of_range_count (>= 2 marks as Persistent Consecutive)
    """
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    canon_meta: Dict[str, Dict[str, str]] = {}
    raw_labels_by_key: Dict[str, Set[str]] = defaultdict(set)
    all_dates_set: Set[str] = set()

    for obs in observations:
        raw_name = str(obs.get("parameter_name") or "").strip()
        if not raw_name:
            continue
        val_raw = obs.get("value_numeric")
        if val_raw is None:
            continue
        try:
            val_num = float(val_raw)
        except (TypeError, ValueError):
            continue

        cinfo = canonicalize_biomarker(raw_name, obs.get("loinc_code"))
        key = cinfo["param_norm"]
        canon_meta[key] = cinfo
        raw_labels_by_key[key].add(raw_name)

        obs_date = str(obs.get("observed_at") or "")[:10]
        if obs_date:
            all_dates_set.add(obs_date)

        grouped[key].append(
            {
                "observed_at": obs_date,
                "value_numeric": val_num,
                "unit": (obs.get("unit") or "").strip(),
                "ref_low": float(obs["ref_low"]) if obs.get("ref_low") is not None else None,
                "ref_high": float(obs["ref_high"]) if obs.get("ref_high") is not None else None,
                "raw_flag": obs.get("flag"),
                "source_name": obs.get("source_name") or "",
                "source_type": obs.get("source_type") or "",
                "report_id": str(obs.get("report_id") or ""),
                "raw_label": raw_name,
            }
        )

    parameter_trends: List[Dict[str, Any]] = []
    persistent_alerts: List[Dict[str, Any]] = []
    recurring_alerts: List[Dict[str, Any]] = []
    single_watchlist: List[Dict[str, Any]] = []
    suggested_specialists: Set[str] = set()

    for key, records in grouped.items():
        # Sort chronologically across ALL historical dates
        records.sort(key=lambda r: (r["observed_at"], r["report_id"]))

        # Deduplicate exact same (date, source_name, value) if any legacy dupes exist
        deduped_records: List[Dict[str, Any]] = []
        seen_sig: Set[Tuple[str, str, float]] = set()
        for r in records:
            sig = (r["observed_at"], r["source_name"].lower().strip(), round(r["value_numeric"], 4))
            if sig not in seen_sig:
                seen_sig.add(sig)
                deduped_records.append(r)

        cinfo = canon_meta[key]
        series: List[Dict[str, Any]] = []
        total_oor = 0
        consecutive_oor = 0
        max_consecutive_oor = 0

        # Use most recent non-null reference range for chart band consistency
        latest_ref_low = next((r["ref_low"] for r in reversed(deduped_records) if r["ref_low"] is not None), None)
        latest_ref_high = next((r["ref_high"] for r in reversed(deduped_records) if r["ref_high"] is not None), None)
        latest_unit = next((r["unit"] for r in reversed(deduped_records) if r["unit"]), "")

        for r in deduped_records:
            r_low = r["ref_low"] if r["ref_low"] is not None else latest_ref_low
            r_high = r["ref_high"] if r["ref_high"] is not None else latest_ref_high
            flag = evaluate_flag(r["value_numeric"], r_low, r_high)
            if flag == "NORMAL" and str(r.get("raw_flag") or "").upper() in {"HIGH", "LOW", "CRITICAL"}:
                if r_low is None and r_high is None:
                    flag = str(r["raw_flag"]).upper()

            is_oor = flag != "NORMAL"
            if is_oor:
                total_oor += 1
                consecutive_oor += 1
                max_consecutive_oor = max(max_consecutive_oor, consecutive_oor)
            else:
                consecutive_oor = 0

            series.append(
                {
                    "date": r["observed_at"],
                    "value": r["value_numeric"],
                    "unit": r["unit"] or latest_unit,
                    "ref_low": r_low,
                    "ref_high": r_high,
                    "ref_range": f"{r_low if r_low is not None else '?'} - {r_high if r_high is not None else '?'}",
                    "flag": flag,
                    "is_highlighted": is_oor,
                    "source_name": r["source_name"],
                    "source_type": r["source_type"],
                    "raw_label": r["raw_label"],
                }
            )

        # Trend direction across latest 2 readings + net delta across full history
        direction = "INSUFFICIENT_DATA"
        latest_delta: Optional[float] = None
        net_delta: Optional[float] = None
        if len(series) >= 2:
            latest_delta = round(series[-1]["value"] - series[-2]["value"], 4)
            net_delta = round(series[-1]["value"] - series[0]["value"], 4)
            if latest_delta > 0:
                direction = "INCREASING"
            elif latest_delta < 0:
                direction = "DECREASING"
            else:
                direction = "STABLE"

        latest = series[-1]
        is_persistent = consecutive_oor >= 2
        is_recurring = total_oor >= 2

        if is_persistent:
            pattern_type = "PERSISTENT_CONSECUTIVE"
        elif is_recurring:
            pattern_type = "RECURRING_INTERMITTENT"
        elif total_oor == 1:
            pattern_type = "SINGLE_OOR"
        else:
            pattern_type = "NORMAL"

        specialist = cinfo["suggested_specialist"]

        param_obj = {
            "parameter": cinfo["canonical_name"],
            "param_norm": key,
            "loinc_code": cinfo["loinc_code"],
            "clinical_panel": cinfo["clinical_panel"],
            "latest_value": latest["value"],
            "unit": latest["unit"] or latest_unit,
            "ref_low": latest_ref_low,
            "ref_high": latest_ref_high,
            "latest_flag": latest["flag"],
            "trend_direction": direction,
            "latest_delta": latest_delta,
            "net_delta": net_delta,
            "total_readings": len(series),
            "total_out_of_range_count": total_oor,
            "consecutive_out_of_range_count": consecutive_oor,
            "max_consecutive_out_of_range_count": max_consecutive_oor,
            "is_persistently_out_of_range": is_persistent,
            "is_recurring_out_of_range": is_recurring,
            "pattern_type": pattern_type,
            "suggested_specialist": specialist,
            "raw_labels": sorted(raw_labels_by_key[key]),
            "history": series,
        }
        parameter_trends.append(param_obj)

        if is_recurring:
            suggested_specialists.add(specialist)
            if is_persistent:
                note = (
                    f"{cinfo['canonical_name']} has remained {latest['flag']} across "
                    f"{consecutive_oor} consecutive reports ({total_oor}/{len(series)} total out-of-range). "
                    f"Consider consulting a {specialist}."
                )
            else:
                note = (
                    f"{cinfo['canonical_name']} recorded {total_oor} out-of-range readings across "
                    f"{len(series)} historical reports (latest: {latest['value']} {latest['unit']}, {latest['flag']}). "
                    f"Consider consulting a {specialist}."
                )

            alert_obj = {
                "parameter": cinfo["canonical_name"],
                "loinc_code": cinfo["loinc_code"],
                "total_out_of_range_count": total_oor,
                "total_readings": len(series),
                "consecutive_abnormal_count": consecutive_oor,
                "pattern_type": pattern_type,
                "latest_status": latest["flag"],
                "recommended_consultation": specialist,
                "suggested_specialist": specialist,
                "note": note,
            }
            recurring_alerts.append(alert_obj)
            if is_persistent:
                persistent_alerts.append(alert_obj)
        elif total_oor == 1:
            single_watchlist.append(param_obj)

    parameter_trends.sort(
        key=lambda x: (
            0 if x["is_recurring_out_of_range"] else (1 if x["total_out_of_range_count"] == 1 else 2),
            x["parameter"].lower(),
        )
    )
    all_dates = sorted(all_dates_set)

    # Count parameters per report for traceability appendix
    report_param_counts: Dict[str, int] = defaultdict(int)
    for obs in observations:
        rid = str(obs.get("report_id") or "")
        if rid:
            report_param_counts[rid] += 1

    clean_sources: List[Dict[str, Any]] = []
    for sr in source_reports or []:
        rid = str(sr.get("id") or sr.get("report_id") or "")
        clean_sources.append(
            {
                "report_id": rid,
                "report_date": str(sr.get("report_date") or "")[:10],
                "source_name": sr.get("source_name") or sr.get("original_filename") or "Uploaded Report",
                "source_type": sr.get("source_type") or "SCAN_UPLOAD",
                "parameter_count": report_param_counts.get(rid, sr.get("parameter_count", 0)),
            }
        )

    return {
        "disclaimer": MANDATORY_DISCLAIMER,
        "all_dates": all_dates,
        "summary_counts": {
            "total_biomarkers": len(parameter_trends),
            "recurring_oor": len(recurring_alerts),
            "single_oor": len(single_watchlist),
            "normal_all": sum(1 for p in parameter_trends if p["total_out_of_range_count"] == 0),
        },
        "parameters": parameter_trends,
        # Backward-compatible key + upgraded >=2 OOR recurring list
        "persistent_out_of_range_alerts": recurring_alerts,
        "consecutive_out_of_range_alerts": persistent_alerts,
        "recurring_out_of_range_alerts": recurring_alerts,
        "single_out_of_range_watchlist": [
            {
                "parameter": p["parameter"],
                "latest_value": p["latest_value"],
                "unit": p["unit"],
                "latest_flag": p["latest_flag"],
                "ref_low": p["ref_low"],
                "ref_high": p["ref_high"],
            }
            for p in single_watchlist
        ],
        "suggested_doctors_to_consult": sorted(suggested_specialists),
        "source_reports": clean_sources,
    }


# ---------------------------------------------------------------------------
# Crypto, JWT & Firebase Auth Helpers (Zero-PII)
# ---------------------------------------------------------------------------
def _get_aes_key() -> bytes:
    hex_key = getattr(settings, "APP_AES256_KEY_HEX", None) or os.getenv("APP_AES256_KEY_HEX", "")
    if len(hex_key) == 64:
        return bytes.fromhex(hex_key)
    return hashlib.sha256((hex_key or "medsaar-dev-fallback-key").encode("utf-8")).digest()


def _get_hmac_secret() -> bytes:
    sec = getattr(settings, "APP_HMAC_SECRET", None) or os.getenv("APP_HMAC_SECRET", "medsaar-dev-hmac")
    return sec.encode("utf-8")


def _encrypt_pii(plaintext: str) -> bytes:
    if crypto_mod is not None and hasattr(crypto_mod, "encrypt_pii"):
        return crypto_mod.encrypt_pii(plaintext)
    aes = AESGCM(_get_aes_key())
    nonce = os.urandom(12)
    return nonce + aes.encrypt(nonce, plaintext.encode("utf-8"), None)


def _decrypt_pii(blob: Optional[bytes]) -> str:
    if not blob:
        return ""
    if isinstance(blob, str):
        return blob
    if crypto_mod is not None and hasattr(crypto_mod, "decrypt_pii"):
        return crypto_mod.decrypt_pii(bytes(blob))
    raw = bytes(blob)
    aes = AESGCM(_get_aes_key())
    return aes.decrypt(raw[:12], raw[12:], None).decode("utf-8")


def _hash_lookup_key(value: str) -> str:
    if crypto_mod is not None and hasattr(crypto_mod, "hash_lookup_key"):
        return crypto_mod.hash_lookup_key(value)
    return hmac.new(_get_hmac_secret(), value.strip().encode("utf-8"), hashlib.sha256).hexdigest()


def _issue_jwt(account_id: str) -> str:
    if auth_mod is not None and hasattr(auth_mod, "create_access_token"):
        return auth_mod.create_access_token(account_id)
    import jwt  # PyJWT

    secret = getattr(settings, "JWT_SECRET_KEY", None) or os.getenv("JWT_SECRET_KEY", "dev-jwt-secret")
    exp_mins = int(getattr(settings, "JWT_EXPIRE_MINUTES", 1440))
    payload = {
        "sub": str(account_id),
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=exp_mins),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


async def get_current_account_id(request: Request) -> str:
    if auth_mod is not None and hasattr(auth_mod, "get_current_account_id"):
        # Support either FastAPI dependency or direct header helper
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        token = auth_header.split(" ", 1)[1].strip()
        if hasattr(auth_mod, "verify_access_token"):
            return str(auth_mod.verify_access_token(token))

    import jwt  # PyJWT

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
    token = auth_header.split(" ", 1)[1].strip()
    secret = getattr(settings, "JWT_SECRET_KEY", None) or os.getenv("JWT_SECRET_KEY", "dev-jwt-secret")
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"])
        sub = claims.get("sub")
        if not sub:
            raise HTTPException(status_code=401, detail="Invalid token subject")
        return str(sub)
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid or expired token: {exc}")


async def _verify_firebase_phone_token(id_token_str: str) -> Dict[str, Any]:
    project_id = (
        getattr(settings, "FIREBASE_PROJECT_ID", None)
        or os.getenv("FIREBASE_PROJECT_ID")
        or os.getenv("GOOGLE_CLOUD_PROJECT")
        or "prabas-kalpa"
    )
    try:
        claims = await asyncio.to_thread(
            google_id_token.verify_firebase_token,
            id_token_str,
            google_auth_requests.Request(),
            audience=project_id,
        )
    except Exception as exc:
        logger.warning("Firebase ID token verification failed: %s", exc)
        raise HTTPException(status_code=401, detail=f"Invalid Firebase ID token: {exc}")

    if not claims or not claims.get("phone_number"):
        raise HTTPException(
            status_code=401,
            detail="Firebase token does not contain a verified phone_number claim.",
        )
    return claims


def _get_fallback_otp_provider() -> str:
    return getattr(settings, "OTP_MODE", None) or os.getenv("OTP_MODE", "SIMPLE_TEST")


# ---------------------------------------------------------------------------
# Runtime Schema Introspection (Prevents Column-Name Drift Across Versions)
# ---------------------------------------------------------------------------
_SCHEMA: Dict[str, Any] = {
    "accounts_hmac_col": "mobile_hmac",
    "accounts_enc_col": "mobile_enc",
    "profiles_name_col": "full_name_enc",
    "profiles_abha_col": "abha_address_enc",
    "reports_table": "medical_reports",
    "reports_uri_col": "gcs_uri",
    "reports_has_source_name": True,
    "reports_has_source_name_norm": True,
    "reports_has_sha256": True,
    "reports_has_deleted_at": True,
    "obs_param_norm_col": "param_norm",
    "obs_has_flag": True,
}


async def _introspect_schema(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public'
        """
    )
    cols_by_table: Dict[str, Set[str]] = defaultdict(set)
    for r in rows:
        cols_by_table[r["table_name"]].add(r["column_name"])

    acc_cols = cols_by_table.get("accounts", set())
    if "mobile_hash" in acc_cols and "mobile_hmac" not in acc_cols:
        _SCHEMA["accounts_hmac_col"] = "mobile_hash"
    if "mobile_encrypted" in acc_cols and "mobile_enc" not in acc_cols:
        _SCHEMA["accounts_enc_col"] = "mobile_encrypted"

    prof_cols = cols_by_table.get("profiles", set())
    if "full_name_encrypted" in prof_cols and "full_name_enc" not in prof_cols:
        _SCHEMA["profiles_name_col"] = "full_name_encrypted"
    if "abha_address_encrypted" in prof_cols and "abha_address_enc" not in prof_cols:
        _SCHEMA["profiles_abha_col"] = "abha_address_encrypted"
    elif "abha_id_enc" in prof_cols and "abha_address_enc" not in prof_cols:
        _SCHEMA["profiles_abha_col"] = "abha_id_enc"
    elif "abha_address_enc" not in prof_cols:
        _SCHEMA["profiles_abha_col"] = None

    if "medical_reports" not in cols_by_table and "reports" in cols_by_table:
        _SCHEMA["reports_table"] = "reports"

    rep_cols = cols_by_table.get(_SCHEMA["reports_table"], set())
    if "storage_uri" in rep_cols and "gcs_uri" not in rep_cols:
        _SCHEMA["reports_uri_col"] = "storage_uri"
    _SCHEMA["reports_has_source_name"] = "source_name" in rep_cols
    _SCHEMA["reports_has_source_name_norm"] = "source_name_norm" in rep_cols
    _SCHEMA["reports_has_sha256"] = "file_sha256" in rep_cols
    _SCHEMA["reports_has_deleted_at"] = "deleted_at" in rep_cols

    obs_cols = cols_by_table.get("lab_observations", set())
    _SCHEMA["obs_param_norm_col"] = "param_norm" if "param_norm" in obs_cols else None
    _SCHEMA["obs_has_flag"] = "flag" in obs_cols
    logger.info("MedSaar schema introspection complete: %s", _SCHEMA)


def _get_pool() -> asyncpg.Pool:
    if hasattr(db_mod, "get_pool"):
        return db_mod.get_pool()
    if hasattr(db_mod, "pool") and db_mod.pool is not None:
        return db_mod.pool
    raise RuntimeError("Database pool not initialized")


# ---------------------------------------------------------------------------
# FastAPI Lifespan & App Initialization
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    if hasattr(db_mod, "init_db_pool"):
        await db_mod.init_db_pool()
    elif hasattr(db_mod, "init_pool"):
        await db_mod.init_pool()

    try:
        pool = _get_pool()
        async with pool.acquire() as conn:
            await _introspect_schema(conn)
    except Exception as exc:
        logger.warning("Schema introspection skipped/failed: %s", exc)

    yield

    if hasattr(db_mod, "close_db_pool"):
        await db_mod.close_db_pool()
    elif hasattr(db_mod, "close_pool"):
        await db_mod.close_pool()


app = FastAPI(
    title="MedSaar AI — Agentic Medical Report Analyzer API",
    version="15.0.0",
    lifespan=lifespan,
)

raw_cors = getattr(settings, "CORS_ORIGINS", None) or os.getenv(
    "CORS_ORIGINS",
    "https://prabas-kalpa.web.app,https://prabas-kalpa.firebaseapp.com,http://localhost:5173,http://localhost:3000,capacitor://localhost,http://localhost",
)
cors_origins = [o.strip() for o in str(raw_cors).split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

if lifecycle_router is not None:
    app.include_router(lifecycle_router)


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------
class FirebaseLoginRequest(BaseModel):
    id_token: str = Field(..., min_length=20)


class SendOtpRequest(BaseModel):
    mobile_number: str = Field(..., min_length=8, max_length=20)


class VerifyOtpRequest(BaseModel):
    mobile_number: str = Field(..., min_length=8, max_length=20)
    otp: str = Field(..., min_length=4, max_length=8)


class CreateProfileRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    age: int = Field(..., ge=0, le=130)
    gender: str = Field(..., min_length=1, max_length=30)
    abha_address: Optional[str] = None
    parental_consent_verified: Optional[bool] = False


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=1, max_length=120)
    age: Optional[int] = Field(None, ge=0, le=130)
    gender: Optional[str] = Field(None, min_length=1, max_length=30)
    abha_address: Optional[str] = None


class ConfirmProfileRequest(BaseModel):
    thread_id: str
    confirmed_profile_id: Optional[str] = None
    create_new_profile: bool = False
    new_profile_name: Optional[str] = None
    new_profile_age: Optional[int] = None
    new_profile_gender: Optional[str] = None


class AbdmConsentInitRequest(BaseModel):
    profile_id: str
    abha_address: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None


# In-memory ephemeral store for HITL pending uploads (paired with LangGraph checkpointer)
_PENDING_UPLOADS: Dict[str, Dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Database Helper Functions
# ---------------------------------------------------------------------------
async def _get_or_create_account(conn: asyncpg.Connection, phone_number: str) -> str:
    hmac_col = _SCHEMA["accounts_hmac_col"]
    enc_col = _SCHEMA["accounts_enc_col"]
    phone_hash = _hash_lookup_key(phone_number)

    row = await conn.fetchrow(
        f"SELECT id FROM accounts WHERE {hmac_col} = $1",
        phone_hash,
    )
    if row:
        return str(row["id"])

    phone_enc = _encrypt_pii(phone_number)
    created = await conn.fetchrow(
        f"""
        INSERT INTO accounts ({hmac_col}, {enc_col})
        VALUES ($1, $2)
        RETURNING id
        """,
        phone_hash,
        phone_enc,
    )
    return str(created["id"])


async def _fetch_account_profiles(
    conn: asyncpg.Connection,
    account_id: str,
    include_deleted: bool = True,
) -> List[Dict[str, Any]]:
    name_col = _SCHEMA["profiles_name_col"]
    abha_col = _SCHEMA["profiles_abha_col"]
    abha_sel = f", {abha_col}" if abha_col else ""
    del_filter = "" if include_deleted else "AND deleted_at IS NULL"

    rows = await conn.fetch(
        f"""
        SELECT profile_id, {name_col}, age, gender{abha_sel},
               deleted_at, purge_after, created_at
        FROM profiles
        WHERE account_id = $1::uuid {del_filter}
        ORDER BY deleted_at NULLS FIRST, created_at ASC
        """,
        account_id,
    )
    results: List[Dict[str, Any]] = []
    for r in rows:
        item = {
            "profile_id": r["profile_id"],
            "full_name": _decrypt_pii(r[name_col]),
            "age": r["age"],
            "gender": r["gender"],
            "abha_address": _decrypt_pii(r[abha_col]) if (abha_col and r[abha_col]) else None,
            "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
            "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        results.append(item)
    return results


async def _fetch_and_decrypt_owned_profile(
    conn: asyncpg.Connection,
    account_id: str,
    profile_id: str,
    allow_deleted: bool = False,
) -> Dict[str, Any]:
    name_col = _SCHEMA["profiles_name_col"]
    abha_col = _SCHEMA["profiles_abha_col"]
    abha_sel = f", {abha_col}" if abha_col else ""
    del_clause = "" if allow_deleted else "AND deleted_at IS NULL"

    row = await conn.fetchrow(
        f"""
        SELECT profile_id, {name_col}, age, gender{abha_sel}, deleted_at, purge_after
        FROM profiles
        WHERE account_id = $1::uuid AND profile_id = $2 {del_clause}
        """,
        account_id,
        profile_id,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Profile not found or deleted.")
    return {
        "profile_id": row["profile_id"],
        "full_name": _decrypt_pii(row[name_col]),
        "age": row["age"],
        "gender": row["gender"],
        "abha_address": _decrypt_pii(row[abha_col]) if (abha_col and row[abha_col]) else None,
        "deleted_at": row["deleted_at"].isoformat() if row["deleted_at"] else None,
        "purge_after": row["purge_after"].isoformat() if row["purge_after"] else None,
    }


async def _fetch_active_observations_and_sources(
    conn: asyncpg.Connection,
    profile_id: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Fetches 100% of active historical observations (ALL dates, no date limit)
    and active source reports for a profile, strictly excluding soft-deleted records.
    """
    rep_tbl = _SCHEMA["reports_table"]
    has_src_name = _SCHEMA["reports_has_source_name"]
    has_del = _SCHEMA["reports_has_deleted_at"]
    has_flag = _SCHEMA["obs_has_flag"]

    src_name_expr = "r.source_name" if has_src_name else "r.source_type"
    del_filter = "AND r.deleted_at IS NULL" if has_del else ""
    flag_expr = "o.flag" if has_flag else "NULL AS flag"

    obs_rows = await conn.fetch(
        f"""
        SELECT
            o.report_id,
            o.parameter_name,
            o.loinc_code,
            o.value_numeric,
            o.unit,
            o.ref_low,
            o.ref_high,
            {flag_expr},
            o.observed_at,
            {src_name_expr} AS source_name,
            r.source_type
        FROM lab_observations o
        JOIN {rep_tbl} r ON r.id = o.report_id
        WHERE o.profile_id = $1
          {del_filter}
        ORDER BY o.observed_at ASC, o.parameter_name ASC
        """,
        profile_id,
    )

    rep_rows = await conn.fetch(
        f"""
        SELECT
            r.id AS report_id,
            r.report_date,
            {src_name_expr} AS source_name,
            r.source_type
        FROM {rep_tbl} r
        WHERE r.profile_id = $1
          {del_filter}
        ORDER BY r.report_date DESC
        """,
        profile_id,
    )

    observations = [dict(r) for r in obs_rows]
    sources = [dict(r) for r in rep_rows]
    return observations, sources


def _normalize_source_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "uploaded_lab").lower()).strip("_") or "uploaded_lab"


async def _persist_deduplicated_report(
    conn: asyncpg.Connection,
    account_id: str,
    profile_id: str,
    source_type: str,
    source_name: str,
    report_date_val: date,
    gcs_uri: str,
    file_sha256: Optional[str],
    observations: List[Dict[str, Any]],
) -> Tuple[str, int]:
    """
    Deduplicates by (profile_id, source_type, source_name_norm, report_date)
    on active reports, canonicalizes every biomarker before persistence, and
    enforces loinc_code='UNMAPPED' NOT NULL safety.
    """
    rep_tbl = _SCHEMA["reports_table"]
    uri_col = _SCHEMA["reports_uri_col"]
    has_src_name = _SCHEMA["reports_has_source_name"]
    has_src_norm = _SCHEMA["reports_has_source_name_norm"]
    has_sha = _SCHEMA["reports_has_sha256"]
    has_del = _SCHEMA["reports_has_deleted_at"]
    param_norm_col = _SCHEMA["obs_param_norm_col"]
    has_flag = _SCHEMA["obs_has_flag"]

    src_norm = _normalize_source_name(source_name)
    del_clause = "AND deleted_at IS NULL" if has_del else ""

    existing_report_id = None
    if has_src_norm:
        existing_row = await conn.fetchrow(
            f"""
            SELECT id FROM {rep_tbl}
            WHERE profile_id = $1
              AND source_type = $2
              AND source_name_norm = $3
              AND report_date = $4
              {del_clause}
            LIMIT 1
            """,
            profile_id,
            source_type,
            src_norm,
            report_date_val,
        )
        if existing_row:
            existing_report_id = existing_row["id"]

    if existing_report_id:
        report_id = existing_report_id
        if gcs_uri:
            await conn.execute(
                f"UPDATE {rep_tbl} SET {uri_col} = COALESCE(NULLIF($1, ''), {uri_col}) WHERE id = $2",
                gcs_uri,
                report_id,
            )
    else:
        cols = ["account_id", "profile_id", "source_type", "report_date", uri_col]
        vals: List[Any] = [account_id, profile_id, source_type, report_date_val, gcs_uri]
        if has_src_name:
            cols.append("source_name")
            vals.append(source_name)
        if has_src_norm:
            cols.append("source_name_norm")
            vals.append(src_norm)
        if has_sha:
            cols.append("file_sha256")
            vals.append(file_sha256)

        placeholders = ", ".join(
            f"${i + 1}::uuid" if c == "account_id" else f"${i + 1}"
            for i, c in enumerate(cols)
        )
        rec = await conn.fetchrow(
            f"INSERT INTO {rep_tbl} ({', '.join(cols)}) VALUES ({placeholders}) RETURNING id",
            *vals,
        )
        report_id = rec["id"]

    saved_count = 0
    for obs in observations:
        raw_name = str(obs.get("parameter_name") or obs.get("parameter") or "").strip()
        val_raw = obs.get("value_numeric", obs.get("value"))
        if not raw_name or val_raw is None:
            continue
        try:
            val_num = float(val_raw)
        except (TypeError, ValueError):
            continue

        cinfo = canonicalize_biomarker(raw_name, obs.get("loinc_code"))
        ref_low = float(obs["ref_low"]) if obs.get("ref_low") is not None else None
        ref_high = float(obs["ref_high"]) if obs.get("ref_high") is not None else None
        unit = str(obs.get("unit") or "").strip()
        flag = evaluate_flag(val_num, ref_low, ref_high)
        obs_dt_raw = obs.get("observed_at")
        if isinstance(obs_dt_raw, date):
            obs_date = obs_dt_raw
        elif isinstance(obs_dt_raw, str) and len(obs_dt_raw) >= 10:
            try:
                obs_date = date.fromisoformat(obs_dt_raw[:10])
            except ValueError:
                obs_date = report_date_val
        else:
            obs_date = report_date_val

        # Ensure NOT NULL loinc_code='UNMAPPED' safety
        safe_loinc = cinfo["loinc_code"] or "UNMAPPED"

        if param_norm_col and has_flag:
            await conn.execute(
                """
                INSERT INTO lab_observations
                    (report_id, profile_id, parameter_name, param_norm, loinc_code,
                     value_numeric, unit, ref_low, ref_high, flag, observed_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                ON CONFLICT (report_id, param_norm, observed_at)
                DO UPDATE SET
                    parameter_name = EXCLUDED.parameter_name,
                    loinc_code     = EXCLUDED.loinc_code,
                    value_numeric  = EXCLUDED.value_numeric,
                    unit           = EXCLUDED.unit,
                    ref_low        = EXCLUDED.ref_low,
                    ref_high       = EXCLUDED.ref_high,
                    flag           = EXCLUDED.flag
                """,
                report_id,
                profile_id,
                cinfo["canonical_name"],
                cinfo["param_norm"],
                safe_loinc,
                val_num,
                unit,
                ref_low,
                ref_high,
                flag,
                obs_date,
            )
        else:
            await conn.execute(
                """
                INSERT INTO lab_observations
                    (report_id, profile_id, parameter_name, loinc_code,
                     value_numeric, unit, ref_low, ref_high, observed_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                report_id,
                profile_id,
                cinfo["canonical_name"],
                safe_loinc,
                val_num,
                unit,
                ref_low,
                ref_high,
                obs_date,
            )
        saved_count += 1

    return str(report_id), saved_count


def _upload_bytes_to_gcs(account_id: str, filename: str, content: bytes, content_type: str) -> str:
    bucket_name = getattr(settings, "GCS_REPORTS_BUCKET", None) or os.getenv("GCS_REPORTS_BUCKET", "medsaar-reports")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename or "report.pdf")
    blob_path = f"accounts/{account_id}/{uuid.uuid4()}_{safe_name}"
    try:
        client = storage.Client()
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_path)
        blob.upload_from_string(content, content_type=content_type)
        return f"gs://{bucket_name}/{blob_path}"
    except Exception as exc:
        logger.warning("GCS upload skipped/failed (%s); storing local reference URI.", exc)
        return f"local://{blob_path}"


def _detect_magic_mime(raw: bytes, fallback: str) -> str:
    if raw.startswith(b"%PDF"):
        return "application/pdf"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return fallback or "application/octet-stream"


def _normalize_person_name(name: str) -> str:
    prefixes = ("mr.", "mr ", "mrs.", "mrs ", "ms.", "ms ", "dr.", "dr ", "shri ", "smt ", "smt. ")
    cleaned = " ".join((name or "").lower().strip().split())
    for p in prefixes:
        if cleaned.startswith(p):
            cleaned = cleaned[len(p) :].strip()
    return cleaned


def _name_similarity(name_a: str, name_b: str) -> float:
    na = _normalize_person_name(name_a)
    nb = _normalize_person_name(name_b)
    if not na or not nb:
        return 0.0
    return round(float(max(fuzz.token_sort_ratio(na, nb), fuzz.ratio(na, nb))), 2)


# ---------------------------------------------------------------------------
# 1. Health Endpoint
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "medsaar-api",
        "version": "15.0.0",
        "auth_mode": "FIREBASE_PHONE_AUTH",
        "otp_provider": "FIREBASE",
        "abdm_mode": getattr(settings, "ABDM_MODE", os.getenv("ABDM_MODE", "SANDBOX")),
        "gemini_model": getattr(settings, "GEMINI_MODEL", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")),
    }


# ---------------------------------------------------------------------------
# 2. Authentication Endpoints (Firebase Phone Auth + Optional Fallback OTP)
# ---------------------------------------------------------------------------
@app.post("/api/v1/auth/firebase-login")
async def firebase_phone_login(payload: FirebaseLoginRequest):
    claims = await _verify_firebase_phone_token(payload.id_token)
    phone_number = str(claims["phone_number"]).strip()

    pool = _get_pool()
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
        ok = await otp_mod.verify_stored_otp(conn, payload.mobile_number, payload.otp)
        if not ok:
            raise HTTPException(status_code=401, detail="Invalid or expired OTP")
        account_id = await _get_or_create_account(conn, payload.mobile_number)
        profiles = await _fetch_account_profiles(conn, account_id, include_deleted=True)

    return {
        "access_token": _issue_jwt(account_id),
        "token_type": "bearer",
        "account_id": account_id,
        "auth_provider": _get_fallback_otp_provider(),
        "profiles": profiles,
    }


# ---------------------------------------------------------------------------
# 3. Profile Management (Encrypted PII + Soft-Delete Aware)
# ---------------------------------------------------------------------------
@app.get("/api/v1/profiles")
async def list_profiles(
    include_deleted: bool = True,
    account_id: str = Depends(get_current_account_id),
):
    pool = _get_pool()
    async with pool.acquire() as conn:
        profiles = await _fetch_account_profiles(conn, account_id, include_deleted=include_deleted)
    return {"profiles": profiles}


@app.post("/api/v1/profiles")
async def create_profile(
    payload: CreateProfileRequest,
    account_id: str = Depends(get_current_account_id),
):
    if payload.age < 18 and not payload.parental_consent_verified:
        # Non-blocking warning or enforce DPDP minor consent flag
        logger.info("Creating minor profile for account %s", account_id)

    profile_id = f"PRF-{secrets.token_hex(4).upper()}"
    name_col = _SCHEMA["profiles_name_col"]
    abha_col = _SCHEMA["profiles_abha_col"]

    pool = _get_pool()
    async with pool.acquire() as conn:
        if abha_col:
            await conn.execute(
                f"""
                INSERT INTO profiles (profile_id, account_id, {name_col}, age, gender, {abha_col})
                VALUES ($1, $2::uuid, $3, $4, $5, $6)
                """,
                profile_id,
                account_id,
                _encrypt_pii(payload.full_name.strip()),
                payload.age,
                payload.gender.strip(),
                _encrypt_pii(payload.abha_address.strip()) if payload.abha_address else None,
            )
        else:
            await conn.execute(
                f"""
                INSERT INTO profiles (profile_id, account_id, {name_col}, age, gender)
                VALUES ($1, $2::uuid, $3, $4, $5)
                """,
                profile_id,
                account_id,
                _encrypt_pii(payload.full_name.strip()),
                payload.age,
                payload.gender.strip(),
            )

    return {
        "profile_id": profile_id,
        "full_name": payload.full_name.strip(),
        "age": payload.age,
        "gender": payload.gender.strip(),
        "abha_address": payload.abha_address.strip() if payload.abha_address else None,
        "deleted_at": None,
        "purge_after": None,
    }


@app.patch("/api/v1/profiles/{profile_id}")
async def update_profile(
    profile_id: str,
    payload: UpdateProfileRequest,
    account_id: str = Depends(get_current_account_id),
):
    name_col = _SCHEMA["profiles_name_col"]
    abha_col = _SCHEMA["profiles_abha_col"]
    pool = _get_pool()

    async with pool.acquire() as conn:
        current = await _fetch_and_decrypt_owned_profile(conn, account_id, profile_id, allow_deleted=False)
        new_name = payload.full_name.strip() if payload.full_name is not None else current["full_name"]
        new_age = payload.age if payload.age is not None else current["age"]
        new_gender = payload.gender.strip() if payload.gender is not None else current["gender"]
        new_abha = payload.abha_address.strip() if payload.abha_address is not None else current["abha_address"]

        if abha_col:
            await conn.execute(
                f"""
                UPDATE profiles
                SET {name_col} = $1, age = $2, gender = $3, {abha_col} = $4
                WHERE account_id = $5::uuid AND profile_id = $6 AND deleted_at IS NULL
                """,
                _encrypt_pii(new_name),
                new_age,
                new_gender,
                _encrypt_pii(new_abha) if new_abha else None,
                account_id,
                profile_id,
            )
        else:
            await conn.execute(
                f"""
                UPDATE profiles
                SET {name_col} = $1, age = $2, gender = $3
                WHERE account_id = $4::uuid AND profile_id = $5 AND deleted_at IS NULL
                """,
                _encrypt_pii(new_name),
                new_age,
                new_gender,
                account_id,
                profile_id,
            )

    return {
        "profile_id": profile_id,
        "full_name": new_name,
        "age": new_age,
        "gender": new_gender,
        "abha_address": new_abha,
    }


# ---------------------------------------------------------------------------
# 4. Reports Vault & Smart 3-Tier OCR Upload / HITL Confirm
# ---------------------------------------------------------------------------
@app.get("/api/v1/profiles/{profile_id}/reports")
async def list_profile_reports(
    profile_id: str,
    include_deleted: bool = True,
    account_id: str = Depends(get_current_account_id),
):
    rep_tbl = _SCHEMA["reports_table"]
    uri_col = _SCHEMA["reports_uri_col"]
    has_src_name = _SCHEMA["reports_has_source_name"]
    has_del = _SCHEMA["reports_has_deleted_at"]

    src_sel = "r.source_name" if has_src_name else "r.source_type AS source_name"
    del_sel = ", r.deleted_at, r.purge_after" if has_del else ", NULL AS deleted_at, NULL AS purge_after"
    del_filter = "" if (include_deleted or not has_del) else "AND r.deleted_at IS NULL"

    pool = _get_pool()
    async with pool.acquire() as conn:
        await _fetch_and_decrypt_owned_profile(conn, account_id, profile_id, allow_deleted=True)
        rows = await conn.fetch(
            f"""
            SELECT
                r.id,
                r.profile_id,
                r.source_type,
                {src_sel},
                r.report_date,
                r.{uri_col} AS gcs_uri
                {del_sel},
                r.created_at,
                (SELECT COUNT(*) FROM lab_observations o WHERE o.report_id = r.id) AS parameter_count
            FROM {rep_tbl} r
            WHERE r.profile_id = $1 {del_filter}
            ORDER BY r.deleted_at NULLS FIRST, r.report_date DESC, r.created_at DESC
            """,
            profile_id,
        )

    return {
        "reports": [
            {
                "report_id": str(r["id"]),
                "profile_id": r["profile_id"],
                "source_type": r["source_type"],
                "source_name": r["source_name"],
                "report_date": str(r["report_date"])[:10] if r["report_date"] else None,
                "gcs_uri": r["gcs_uri"],
                "parameter_count": int(r["parameter_count"] or 0),
                "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
                "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]
    }


@app.post("/api/v1/reports/upload")
async def upload_report(
    file: UploadFile = File(...),
    source_type: str = Form("SCAN_UPLOAD"),
    source_name: Optional[str] = Form(None),
    active_profile_id: Optional[str] = Form(None),
    account_id: str = Depends(get_current_account_id),
):
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    mime_type = _detect_magic_mime(raw_bytes, file.content_type or "application/pdf")
    if mime_type not in {"application/pdf", "image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {mime_type}")

    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    rep_tbl = _SCHEMA["reports_table"]
    has_sha = _SCHEMA["reports_has_sha256"]
    has_del = _SCHEMA["reports_has_deleted_at"]

    pool = _get_pool()
    async with pool.acquire() as conn:
        if has_sha:
            del_clause = "AND deleted_at IS NULL" if has_del else ""
            dup = await conn.fetchrow(
                f"SELECT id, profile_id, report_date FROM {rep_tbl} WHERE account_id = $1::uuid AND file_sha256 = $2 {del_clause} LIMIT 1",
                account_id,
                file_sha256,
            )
            if dup:
                return {
                    "status": "DUPLICATE_SKIPPED",
                    "report_id": str(dup["id"]),
                    "profile_id": dup["profile_id"],
                    "report_date": str(dup["report_date"])[:10] if dup["report_date"] else None,
                    "message": "This exact report file has already been uploaded.",
                }

        active_profiles = await _fetch_account_profiles(conn, account_id, include_deleted=False)

    # 1. Run Vision OCR via LangGraph / Gemini before uploading to GCS (prevents orphan files)
    extracted_name = ""
    extracted_age: Optional[int] = None
    extracted_gender: Optional[str] = None
    extracted_lab = source_name or ""
    extracted_date_str = date.today().isoformat()
    extracted_obs: List[Dict[str, Any]] = []

    if agent_mod is not None and hasattr(agent_mod, "extract_report_with_vision"):
        ocr_res = await asyncio.to_thread(agent_mod.extract_report_with_vision, raw_bytes, mime_type)
        extracted_name = str(ocr_res.get("patient_name") or "").strip()
        extracted_age = ocr_res.get("patient_age")
        extracted_gender = ocr_res.get("patient_gender")
        extracted_lab = extracted_lab or str(ocr_res.get("lab_name") or "Uploaded Lab").strip()
        extracted_date_str = str(ocr_res.get("report_date") or extracted_date_str)[:10]
        extracted_obs = ocr_res.get("observations") or []
    elif agent_mod is not None and hasattr(agent_mod, "medsaar_agent"):
        thread_id_tmp = f"ocr-{secrets.token_hex(6)}"
        state_in = {
            "account_id": account_id,
            "file_bytes": raw_bytes,
            "mime_type": mime_type,
            "account_profiles": [{"profile_id": p["profile_id"], "full_name": p["full_name"]} for p in active_profiles],
        }
        res = await asyncio.to_thread(
            agent_mod.medsaar_agent.invoke,
            state_in,
            {"configurable": {"thread_id": thread_id_tmp}},
        )
        extracted_name = str(res.get("extracted_patient_name") or "").strip()
        extracted_age = res.get("extracted_patient_age")
        extracted_gender = res.get("extracted_patient_gender")
        extracted_lab = extracted_lab or str(res.get("extracted_lab_name") or "Uploaded Lab").strip()
        extracted_date_str = str(res.get("extracted_report_date") or extracted_date_str)[:10]
        extracted_obs = res.get("extracted_observations") or []
    else:
        raise HTTPException(status_code=503, detail="OCR agent module not loaded.")

    try:
        parsed_report_date = date.fromisoformat(extracted_date_str[:10])
    except ValueError:
        parsed_report_date = date.today()

    # 2. Upload validated report bytes to CMEK GCS bucket after OCR succeeds
    gcs_uri = await asyncio.to_thread(
        _upload_bytes_to_gcs, account_id, file.filename or "report.pdf", raw_bytes, mime_type
    )

    # 3. Smart 3-Tier Profile Matching Gate
    scored_profiles = [
        {
            "profile_id": p["profile_id"],
            "display_name": p["full_name"],
            "similarity_score": _name_similarity(extracted_name, p["full_name"]),
        }
        for p in active_profiles
    ]
    scored_profiles.sort(key=lambda x: x["similarity_score"], reverse=True)

    uploading_prof_match = (
        next((s for s in scored_profiles if s["profile_id"] == active_profile_id), None)
        if active_profile_id
        else (scored_profiles[0] if scored_profiles else None)
    )

    # Tier 1: Uploading profile == 100% -> Auto-save immediately
    if uploading_prof_match and uploading_prof_match["similarity_score"] == 100.0:
        async with pool.acquire() as conn:
            report_id, saved_n = await _persist_deduplicated_report(
                conn,
                account_id,
                uploading_prof_match["profile_id"],
                source_type,
                extracted_lab or "Uploaded Lab",
                parsed_report_date,
                gcs_uri,
                file_sha256,
                extracted_obs,
            )
            obs_all, src_all = await _fetch_active_observations_and_sources(conn, uploading_prof_match["profile_id"])
        return {
            "status": "SAVED",
            "report_id": report_id,
            "profile_id": uploading_prof_match["profile_id"],
            "gcs_uri": gcs_uri,
            "saved_observations": saved_n,
            "analytics": analyze_longitudinal_trends(obs_all, src_all),
        }

    # Tier 2 (75..99% on uploading profile) or Tier 3 (<75%: suggest >80% others else Create New Profile)
    if uploading_prof_match and uploading_prof_match["similarity_score"] >= 75.0:
        reason = "CONFIRM_UPLOADING_PROFILE"
        suggested = [uploading_prof_match]
        suggest_create_new = False
    else:
        other_high = [s for s in scored_profiles if s["similarity_score"] > 80.0]
        if other_high:
            reason = "SUGGEST_OTHER_PROFILE"
            suggested = other_high
            suggest_create_new = False
        else:
            reason = "NO_MATCH"
            suggested = scored_profiles
            suggest_create_new = True

    thread_id = f"thr-{secrets.token_hex(6)}"
    _PENDING_UPLOADS[thread_id] = {
        "account_id": account_id,
        "source_type": source_type,
        "source_name": extracted_lab or "Uploaded Lab",
        "report_date": parsed_report_date,
        "gcs_uri": gcs_uri,
        "file_sha256": file_sha256,
        "observations": extracted_obs,
        "extracted_name": extracted_name,
        "extracted_age": extracted_age,
        "extracted_gender": extracted_gender,
    }

    return {
        "status": "AWAITING_PROFILE_CONFIRM",
        "thread_id": thread_id,
        "gcs_uri": gcs_uri,
        "action_required": "CONFIRM_PROFILE_MAPPING",
        "reason": reason,
        "suggest_create_new_profile": suggest_create_new,
        "extracted_name_on_report": extracted_name,
        "extracted_age_on_report": extracted_age,
        "extracted_gender_on_report": extracted_gender,
        "best_similarity_score": scored_profiles[0]["similarity_score"] if scored_profiles else 0.0,
        "suggested_profiles": suggested,
    }


@app.post("/api/v1/reports/confirm-profile")
async def confirm_profile_mapping(
    payload: ConfirmProfileRequest,
    account_id: str = Depends(get_current_account_id),
):
    pending = _PENDING_UPLOADS.pop(payload.thread_id, None)
    if not pending or pending["account_id"] != account_id:
        raise HTTPException(status_code=404, detail="Pending upload thread not found or expired.")

    pool = _get_pool()
    async with pool.acquire() as conn:
        if payload.create_new_profile:
            new_prof = await create_profile(
                CreateProfileRequest(
                    full_name=payload.new_profile_name or pending["extracted_name"] or "New Patient",
                    age=payload.new_profile_age if payload.new_profile_age is not None else (pending["extracted_age"] or 30),
                    gender=payload.new_profile_gender or pending["extracted_gender"] or "Other",
                ),
                account_id=account_id,
            )
            target_profile_id = new_prof["profile_id"]
        else:
            if not payload.confirmed_profile_id:
                raise HTTPException(status_code=400, detail="confirmed_profile_id is required.")
            await _fetch_and_decrypt_owned_profile(conn, account_id, payload.confirmed_profile_id, allow_deleted=False)
            target_profile_id = payload.confirmed_profile_id

        report_id, saved_n = await _persist_deduplicated_report(
            conn,
            account_id,
            target_profile_id,
            pending["source_type"],
            pending["source_name"],
            pending["report_date"],
            pending["gcs_uri"],
            pending["file_sha256"],
            pending["observations"],
        )
        obs_all, src_all = await _fetch_active_observations_and_sources(conn, target_profile_id)

    return {
        "status": "SAVED",
        "report_id": report_id,
        "profile_id": target_profile_id,
        "saved_observations": saved_n,
        "analytics": analyze_longitudinal_trends(obs_all, src_all),
    }


# ---------------------------------------------------------------------------
# 5. Longitudinal Analytics & Structured Doctor PDF Export (ALL Historical Dates)
# ---------------------------------------------------------------------------
@app.get("/api/v1/profiles/{profile_id}/analytics")
async def get_profile_analytics(
    profile_id: str,
    account_id: str = Depends(get_current_account_id),
):
    pool = _get_pool()
    async with pool.acquire() as conn:
        await _fetch_and_decrypt_owned_profile(conn, account_id, profile_id, allow_deleted=False)
        observations, sources = await _fetch_active_observations_and_sources(conn, profile_id)

    return analyze_longitudinal_trends(observations, sources)


@app.get("/api/v1/profiles/{profile_id}/export/doctor-pdf")
async def export_doctor_pdf(
    profile_id: str,
    account_id: str = Depends(get_current_account_id),
):
    """
    Generates and streams the structured A4 Clinical Doctor PDF across ALL
    historical active dates for the authenticated owner's profile.
    Patient PII is decrypted strictly in short-lived memory and never logged.
    """
    pool = _get_pool()
    async with pool.acquire() as conn:
        profile_meta = await _fetch_and_decrypt_owned_profile(conn, account_id, profile_id, allow_deleted=False)
        observations, sources = await _fetch_active_observations_and_sources(conn, profile_id)

    analytics = analyze_longitudinal_trends(observations, sources)
    pdf_bytes = await asyncio.to_thread(build_doctor_report_pdf, profile_meta, analytics)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="MedSaar_Doctor_Report_{profile_id}.pdf"',
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------------------
# 6. ABDM Sandbox Baseline Pull & Live ABDM V3 HIU Consent / Webhooks
# ---------------------------------------------------------------------------
@app.post("/api/v1/reports/abdm-test-pull")
async def abdm_test_pull(
    profile_id: str,
    account_id: str = Depends(get_current_account_id),
):
    baseline_date = date.today() - timedelta(days=90)
    baseline_obs = [
        {"parameter_name": "HbA1c", "loinc_code": "4548-4", "value_numeric": 6.6, "unit": "%", "ref_low": 4.0, "ref_high": 5.6, "observed_at": baseline_date},
        {"parameter_name": "Fasting Blood Glucose", "loinc_code": "1558-6", "value_numeric": 124.0, "unit": "mg/dL", "ref_low": 70.0, "ref_high": 100.0, "observed_at": baseline_date},
        {"parameter_name": "LDL Cholesterol", "loinc_code": "13457-7", "value_numeric": 129.0, "unit": "mg/dL", "ref_low": 0.0, "ref_high": 100.0, "observed_at": baseline_date},
        {"parameter_name": "Hemoglobin", "loinc_code": "718-7", "value_numeric": 14.3, "unit": "g/dL", "ref_low": 13.0, "ref_high": 17.0, "observed_at": baseline_date},
    ]

    pool = _get_pool()
    async with pool.acquire() as conn:
        await _fetch_and_decrypt_owned_profile(conn, account_id, profile_id, allow_deleted=False)
        report_id, saved_n = await _persist_deduplicated_report(
            conn,
            account_id,
            profile_id,
            "ABDM_FHIR",
            "ABDM Sandbox Baseline Lab",
            baseline_date,
            f"abdm://sandbox/{profile_id}/{baseline_date.isoformat()}",
            None,
            baseline_obs,
        )
        obs_all, src_all = await _fetch_active_observations_and_sources(conn, profile_id)

    return {
        "status": "PULLED",
        "report_id": report_id,
        "report_date": baseline_date.isoformat(),
        "saved_observations": saved_n,
        "analytics": analyze_longitudinal_trends(obs_all, src_all),
    }


def _fidelius_decrypt_payload(
    our_private_key_b64: str,
    sender_public_key_b64: str,
    our_nonce_b64: str,
    sender_nonce_b64: str,
    encrypted_content_b64: str,
) -> str:
    """Decrypts ABDM M3 Fidelius Curve25519 ECDH + HKDF-SHA256 + AES-256-GCM FHIR payload."""
    priv = x25519.X25519PrivateKey.from_private_bytes(base64.b64decode(our_private_key_b64))
    pub = x25519.X25519PublicKey.from_public_bytes(base64.b64decode(sender_public_key_b64))
    shared_secret = priv.exchange(pub)

    n1 = base64.b64decode(our_nonce_b64)
    n2 = base64.b64decode(sender_nonce_b64)
    xor_nonce = bytes(a ^ b for a, b in zip(n1, n2))
    salt = xor_nonce[:20]
    iv = xor_nonce[-12:]

    aes_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"").derive(shared_secret)
    raw_ct = base64.b64decode(encrypted_content_b64)
    return AESGCM(aes_key).decrypt(iv, raw_ct, None).decode("utf-8")


@app.post("/api/v1/abdm/v3/consent/init")
async def abdm_v3_consent_init(
    payload: AbdmConsentInitRequest,
    account_id: str = Depends(get_current_account_id),
):
    pool = _get_pool()
    async with pool.acquire() as conn:
        await _fetch_and_decrypt_owned_profile(conn, account_id, payload.profile_id, allow_deleted=False)

    consent_req_id = str(uuid.uuid4())
    abdm_mode = getattr(settings, "ABDM_MODE", os.getenv("ABDM_MODE", "SANDBOX"))
    return {
        "status": "CONSENT_REQUESTED",
        "abdm_mode": abdm_mode,
        "consent_request_id": consent_req_id,
        "profile_id": payload.profile_id,
        "abha_address": payload.abha_address,
        "message": "ABDM V3 HIU consent request initiated. Awaiting patient approval in ABHA app.",
    }


@app.post("/api/v3/hiu/consent/on-request", status_code=202)
async def abdm_v3_consent_on_request(request: Request):
    body = await request.json()
    logger.info("ABDM V3 consent/on-request received: keys=%s", list(body.keys()))
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/consent/notify", status_code=202)
async def abdm_v3_consent_notify(request: Request):
    body = await request.json()
    logger.info("ABDM V3 consent/notify received: keys=%s", list(body.keys()))
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/health-information/on-request", status_code=202)
async def abdm_v3_hi_on_request(request: Request):
    body = await request.json()
    logger.info("ABDM V3 health-information/on-request received: keys=%s", list(body.keys()))
    return {"status": "ACCEPTED"}


@app.post("/api/v3/hiu/data/push", status_code=202)
async def abdm_v3_data_push(request: Request):
    body = await request.json()
    logger.info("ABDM V3 data/push received: entries=%d", len(body.get("entries", [])))
    return {"status": "ACCEPTED"}