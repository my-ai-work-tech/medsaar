"""
MedSaar Clinical Vault — FastAPI Backend (v7)
=============================================
Unified entry point consolidating:
  1. Mobile OTP Auth (PostgreSQL-backed via app.otp_service) & JWT sessions
  2. Multi-Profile Vault (Create, List w/ Soft-Deleted, Edit/PATCH, DPDP <18 consent)
  3. 30-Day Soft-Delete, Restore & Daily Auto-Purge (mounted via app.routes_lifecycle)
  4. Report Upload (Magic-byte MIME auto-detection, SHA-256 duplicate protection,
     post-OCR GCS upload, LangGraph 75% fuzzy-name HITL interrupt & resume)
  5. Source + Report Date Deduplication (reports & partitioned lab_observations)
  6. Soft-Delete-Aware Longitudinal Analytics & Doctor PDF Export
  7. ABDM / ABHA Integration (Sandbox 90-Day Baseline Pull + Live ABDM V3 HIU
     Consent Init, Callbacks, Revocation Purge & Fidelius X25519/AES-GCM Decryption)
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import asyncpg
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from google.auth.transport import requests as google_auth_requests
from google.cloud import storage
from google.oauth2 import id_token as google_id_token
from langgraph.types import Command
from pydantic import BaseModel, Field

from app import agent_graph as graph_mod
from app import db as db_mod
from app import loinc_analytics as loinc_mod
from app import otp_service as otp_mod
from app import security as sec_mod
from app.config import settings
from app.db import get_pool, init_db_pool
from app.otp_service import issue_otp, verify_stored_otp
from app.routes_lifecycle import lifecycle_router
from app.security import get_current_account_id

logger = logging.getLogger("medsaar.api")
logging.basicConfig(level=logging.INFO)

# ============================================================================
# CONSTANTS & CLINICAL GUARDRAILS
# ============================================================================
MANDATORY_DISCLAIMER = (
    "DISCLAIMER: AI-Generated Analytical Summary — Validate with a Verified Medical "
    "Practitioner. MedSaar does NOT diagnose diseases or recommend medications/dosages."
)

SPECIALIST_ROUTING: Dict[str, str] = {
    "hba1c": "Endocrinologist or Diabetologist",
    "fasting blood glucose": "Endocrinologist or General Physician",
    "tsh": "Endocrinologist",
    "free t4": "Endocrinologist",
    "ldl cholesterol": "Cardiologist or General Physician",
    "total cholesterol": "Cardiologist or General Physician",
    "triglycerides": "Cardiologist or General Physician",
    "creatinine": "Nephrologist",
    "egfr": "Nephrologist",
    "alt (sgpt)": "Gastroenterologist / Hepatologist",
    "sgpt (alt)": "Gastroenterologist / Hepatologist",
    "ast (sgot)": "Gastroenterologist / Hepatologist",
    "sgot (ast)": "Gastroenterologist / Hepatologist",
    "bilirubin total": "Gastroenterologist / Hepatologist",
    "hemoglobin": "Hematologist or General Physician",
    "platelet count": "Hematologist or General Physician",
    "vitamin d (25-oh)": "General Physician or Orthopedist",
    "vitamin d": "General Physician or Orthopedist",
    "vitamin b12": "General Physician",
    "uric acid": "Rheumatologist or General Physician",
}

INVALID_LOINC_SENTINELS = {"", "UNMAPPED", "UNKNOWN", "N/A", "NONE", "NULL"}

# Cached column names per table (populated on startup to guarantee schema compatibility)
_TABLE_COLUMNS: Dict[str, set] = {}


# ============================================================================
# MODULE COMPATIBILITY ADAPTERS (AVOIDS IMPORT MISMATCHES WITH EXISTING MODULES)
# ============================================================================
def _encrypt_pii(plaintext: str) -> bytes:
    """Delegates to app.security PII encryptor."""
    fn = (
        getattr(sec_mod, "encrypt_pii", None)
        or getattr(sec_mod, "encrypt_text", None)
        or getattr(sec_mod, "encrypt_value", None)
    )
    if fn is None:
        raise RuntimeError("No encrypt_pii function found in app.security")
    result = fn(plaintext)
    return result if isinstance(result, (bytes, bytearray)) else str(result).encode("utf-8")


def _decrypt_pii(blob: Any) -> str:
    """Delegates to app.security PII decryptor."""
    if blob is None:
        return ""
    if isinstance(blob, str):
        return blob
    fn = (
        getattr(sec_mod, "decrypt_pii", None)
        or getattr(sec_mod, "decrypt_text", None)
        or getattr(sec_mod, "decrypt_value", None)
    )
    if fn is None:
        raise RuntimeError("No decrypt_pii function found in app.security")
    return fn(bytes(blob))


def _hash_lookup(value: str) -> str:
    """Delegates to app.security HMAC lookup hash."""
    fn = (
        getattr(sec_mod, "hash_lookup_key", None)
        or getattr(sec_mod, "hmac_hash", None)
        or getattr(sec_mod, "hash_mobile", None)
    )
    if fn is not None:
        return fn(value)
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def _create_jwt(account_id: str) -> str:
    """Delegates to app.security JWT issuer."""
    fn = (
        getattr(sec_mod, "create_access_token", None)
        or getattr(sec_mod, "issue_access_token", None)
        or getattr(sec_mod, "generate_token", None)
    )
    if fn is None:
        raise RuntimeError("No create_access_token function found in app.security")
    return fn(account_id)


def _get_agent_graph():
    """Resolves the compiled LangGraph instance from app.agent_graph."""
    agent = (
        getattr(graph_mod, "medsaar_agent", None)
        or getattr(graph_mod, "agent_graph", None)
        or getattr(graph_mod, "report_agent", None)
    )
    if agent is None:
        builder = getattr(graph_mod, "build_report_agent", None)
        if callable(builder):
            agent = builder()
    if agent is None:
        raise RuntimeError("No compiled LangGraph agent found in app.agent_graph")
    return agent


async def _write_audit(
    conn: asyncpg.Connection,
    account_id: Optional[str],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Best-effort DPDP audit log writer using app.db helper if available."""
    audit_fn = getattr(db_mod, "write_audit_log", None) or getattr(db_mod, "log_audit_event", None)
    if callable(audit_fn):
        try:
            await audit_fn(conn, account_id, action, resource_type, resource_id, metadata or {})
            return
        except TypeError:
            try:
                await audit_fn(conn, account_id, action, f"{resource_type}:{resource_id or ''}")
                return
            except Exception:
                pass
        except Exception:
            pass


# ============================================================================
# FASTAPI LIFESPAN & APP INITIALIZATION
# ============================================================================
@asynccontextmanager
async def lifespan(_app: FastAPI):
    pool = await init_db_pool()
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name IN ('accounts', 'profiles', 'reports', 'lab_observations')
                """
            )
            cols_map: Dict[str, set] = defaultdict(set)
            for r in rows:
                cols_map[r["table_name"]].add(r["column_name"])
            _TABLE_COLUMNS.clear()
            _TABLE_COLUMNS.update(cols_map)
            logger.info("Schema metadata loaded for tables: %s", list(_TABLE_COLUMNS.keys()))
    except Exception as exc:
        logger.warning("Could not prefetch schema columns: %s", exc)

    yield

    close_fn = getattr(db_mod, "close_db_pool", None)
    if callable(close_fn):
        await close_fn()
    else:
        await pool.close()


app = FastAPI(
    title="MedSaar Clinical Vault API",
    version="7.0.0",
    description="Zero-PII Agentic Medical Report Vault, Trend Engine & ABDM V3 HIU",
    lifespan=lifespan,
)

# Configure CORS for Firebase Hosting, local Vite dev, and custom domains
cors_origins_env = getattr(settings, "CORS_ORIGINS", None) or os.getenv("CORS_ORIGINS", "*")
allowed_origins = (
    ["*"]
    if cors_origins_env.strip() == "*"
    else [o.strip() for o in cors_origins_env.split(",") if o.strip()]
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=allowed_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount Soft-Delete, 30-Day Restore & Daily Auto-Purge routes (Step 2.2)
app.include_router(lifecycle_router)


# ============================================================================
# PYDANTIC REQUEST SCHEMAS
# ============================================================================
class SendOTPRequest(BaseModel):
    mobile_number: str = Field(..., pattern=r"^\+91[6-9]\d{9}$")


class VerifyOTPRequest(BaseModel):
    mobile_number: str = Field(..., pattern=r"^\+91[6-9]\d{9}$")
    otp: str = Field(..., min_length=4, max_length=8)


class FirebaseLoginRequest(BaseModel):
    id_token: str = Field(..., min_length=20)


class CreateProfileRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    age: int = Field(..., ge=0, le=120)
    gender: str = Field(..., pattern="^(male|female|other)$")
    abha_address: Optional[str] = Field(default=None, max_length=120)
    parental_consent_verified: bool = False


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[str] = Field(default=None, pattern="^(male|female|other)$")
    abha_address: Optional[str] = Field(default=None, max_length=120)
    parental_consent_verified: Optional[bool] = None


class ConfirmProfileRequest(BaseModel):
    thread_id: str = Field(..., min_length=4)
    confirmed_profile_id: str = Field(..., min_length=4)


class AbdmPullRequest(BaseModel):
    profile_id: str = Field(..., min_length=4)
    abha_address: Optional[str] = None
    lookback_days: int = Field(default=90, ge=1, le=3650)


# ============================================================================
# STORAGE, MIME, LOINC & DEDUPLICATION HELPERS
# ============================================================================
def _detect_mime_type(
    file_bytes: bytes,
    declared_content_type: Optional[str],
    filename: Optional[str],
) -> str:
    """
    Auto-detects PDF/JPEG/PNG from magic bytes so clients sending
    application/octet-stream (such as Windows curl.exe) never fail Gemini OCR.
    """
    if file_bytes.startswith(b"%PDF-"):
        return "application/pdf"
    if file_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
        return "image/webp"

    if declared_content_type and declared_content_type != "application/octet-stream":
        return declared_content_type

    ext = (filename or "").lower()
    if ext.endswith(".pdf"):
        return "application/pdf"
    if ext.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if ext.endswith(".png"):
        return "image/png"
    return "application/pdf"


def _clean_loinc(code: Optional[str]) -> Optional[str]:
    """Converts placeholder LOINC strings ('UNMAPPED', 'UNKNOWN', etc.) to None."""
    if not code:
        return None
    cleaned = str(code).strip()
    if cleaned.upper() in INVALID_LOINC_SENTINELS:
        return None
    return cleaned[:32]


def _parse_report_date(raw: Optional[Any]) -> date:
    """Safely converts ISO string or date/datetime into a Python date."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        candidate = raw.strip()[:10]
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return date.today()


def _evaluate_flag(
    value: float,
    ref_low: Optional[float],
    ref_high: Optional[float],
) -> str:
    if ref_low is not None and value < ref_low:
        return "LOW"
    if ref_high is not None and value > ref_high:
        return "HIGH"
    return "NORMAL"


def _build_report_storage_path(
    account_id: str,
    filename: str,
    file_sha256: str,
) -> Tuple[str, str]:
    """Builds a deterministic SHA-256 GCS path to prevent duplicate raw files."""
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", (filename or "report.pdf"))[:80]
    blob_path = f"accounts/{account_id}/{file_sha256[:16]}_{safe_name}"
    bucket = getattr(settings, "GCS_REPORTS_BUCKET", "") or os.getenv("GCS_REPORTS_BUCKET", "")
    if bucket:
        return blob_path, f"gs://{bucket}/{blob_path}"
    return blob_path, f"local://uploads/{file_sha256[:16]}_{safe_name}"


def _upload_bytes_to_gcs(blob_path: str, gcs_uri: str, file_bytes: bytes, mime_type: str) -> str:
    """Uploads raw report bytes to GCS only when a gs:// bucket is configured."""
    if not gcs_uri.startswith("gs://"):
        return gcs_uri
    bucket_name = gcs_uri[5:].split("/", 1)[0]
    client = storage.Client()
    blob = client.bucket(bucket_name).blob(blob_path)
    if not blob.exists():
        blob.upload_from_string(file_bytes, content_type=mime_type)
    return gcs_uri


def _normalize_extracted_obs(raw_obs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Standardizes observation dicts using app.loinc_analytics (if available)
    and guarantees sanitized LOINC codes, numeric values, and flags.
    """
    norm_fn = getattr(loinc_mod, "normalize_observation", None)
    normalized: List[Dict[str, Any]] = []

    for item in raw_obs or []:
        if not isinstance(item, dict):
            continue
        obs = dict(item)
        if callable(norm_fn):
            try:
                obs = norm_fn(obs)
            except Exception:
                pass

        pname = (obs.get("parameter_name") or obs.get("parameter") or "").strip()
        val_raw = obs.get("value_numeric") if obs.get("value_numeric") is not None else obs.get("value")
        if not pname or val_raw is None:
            continue
        try:
            val_num = float(val_raw)
        except (TypeError, ValueError):
            continue

        ref_low = obs.get("ref_low")
        ref_high = obs.get("ref_high")
        try:
            ref_low = float(ref_low) if ref_low is not None else None
        except (TypeError, ValueError):
            ref_low = None
        try:
            ref_high = float(ref_high) if ref_high is not None else None
        except (TypeError, ValueError):
            ref_high = None

        flag = obs.get("flag") or _evaluate_flag(val_num, ref_low, ref_high)
        normalized.append(
            {
                "loinc_code": _clean_loinc(obs.get("loinc_code")),
                "parameter_name": pname,
                "value_numeric": val_num,
                "unit": (obs.get("unit") or "").strip(),
                "ref_low": ref_low,
                "ref_high": ref_high,
                "flag": flag,
            }
        )
    return normalized


async def _persist_deduplicated_report(
    conn: asyncpg.Connection,
    *,
    account_id: str,
    profile_id: str,
    source_type: str,
    lab_name: Optional[str],
    report_date: date,
    gcs_uri: str,
    observations: List[Dict[str, Any]],
    match_confidence: Optional[float] = 100.0,
    graph_thread_id: Optional[str] = None,
    pending_report_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Persists a report and its observations with strict Source + Report Date deduplication:
      1. Matches existing ACTIVE (deleted_at IS NULL) report on
         (profile_id, source_type, source_name_norm, report_date).
      2. Reuses its report_id if found (deduplicated=True), or inserts a new report row.
      3. Upserts lab_observations using ON CONFLICT (report_id, param_norm, observed_at)
         so re-ingesting the same source+date updates values cleanly without duplicate chart points.
    """
    clean_lab = (lab_name or "").strip() or source_type
    clean_obs = _normalize_extracted_obs(observations)
    report_cols = _TABLE_COLUMNS.get("reports", set())

    async with conn.transaction():
        # Check for existing active report with exact same (profile, source_type, normalized source, date)
        existing = await conn.fetchrow(
            """
            SELECT report_id::text
            FROM reports
            WHERE profile_id = $1
              AND account_id = $2::uuid
              AND source_type = $3
              AND source_name_norm = LOWER(
                    REGEXP_REPLACE(COALESCE(NULLIF(TRIM($4), ''), $3), '[^a-zA-Z0-9]+', ' ', 'g')
                  )
              AND report_date = $5
              AND deleted_at IS NULL
              AND ($6::uuid IS NULL OR report_id <> $6::uuid)
            LIMIT 1
            """,
            profile_id,
            account_id,
            source_type,
            clean_lab,
            report_date,
            pending_report_id,
        )

        if existing:
            report_id = existing["report_id"]
            was_deduplicated = True
            # Keep the latest GCS URI & mark COMPLETED
            await conn.execute(
                """
                UPDATE reports
                SET status = 'COMPLETED',
                    gcs_uri = COALESCE(NULLIF($2, ''), gcs_uri),
                    match_confidence = COALESCE($3, match_confidence)
                WHERE report_id = $1::uuid
                """,
                report_id,
                gcs_uri,
                match_confidence,
            )
            # Remove temporary AWAITING_PROFILE_CONFIRM stub if this merged into an existing report
            if pending_report_id:
                await conn.execute(
                    "DELETE FROM reports WHERE report_id = $1::uuid AND status = 'AWAITING_PROFILE_CONFIRM'",
                    pending_report_id,
                )
        elif pending_report_id:
            # Promote the pending HITL stub report to COMPLETED
            row = await conn.fetchrow(
                """
                UPDATE reports
                SET profile_id = $2,
                    source_type = $3,
                    lab_name = $4,
                    report_date = $5,
                    gcs_uri = COALESCE(NULLIF($6, ''), gcs_uri),
                    status = 'COMPLETED',
                    match_confidence = $7
                WHERE report_id = $1::uuid AND account_id = $8::uuid
                RETURNING report_id::text
                """,
                pending_report_id,
                profile_id,
                source_type,
                clean_lab,
                report_date,
                gcs_uri,
                match_confidence,
                account_id,
            )
            if row:
                report_id = row["report_id"]
                was_deduplicated = False
            else:
                pending_report_id = None

        if not existing and not pending_report_id:
            if "graph_thread_id" in report_cols:
                row = await conn.fetchrow(
                    """
                    INSERT INTO reports (
                        account_id, profile_id, source_type, lab_name,
                        report_date, gcs_uri, status, match_confidence, graph_thread_id
                    )
                    VALUES ($1::uuid, $2, $3, $4, $5, $6, 'COMPLETED', $7, $8)
                    RETURNING report_id::text
                    """,
                    account_id,
                    profile_id,
                    source_type,
                    clean_lab,
                    report_date,
                    gcs_uri,
                    match_confidence,
                    graph_thread_id,
                )
            else:
                row = await conn.fetchrow(
                    """
                    INSERT INTO reports (
                        account_id, profile_id, source_type, lab_name,
                        report_date, gcs_uri, status, match_confidence
                    )
                    VALUES ($1::uuid, $2, $3, $4, $5, $6, 'COMPLETED', $7)
                    RETURNING report_id::text
                    """,
                    account_id,
                    profile_id,
                    source_type,
                    clean_lab,
                    report_date,
                    gcs_uri,
                    match_confidence,
                )
            report_id = row["report_id"]
            was_deduplicated = False

        inserted_obs = 0
        updated_obs = 0
        for obs in clean_obs:
            res = await conn.fetchrow(
                """
                INSERT INTO lab_observations (
                    report_id, profile_id, loinc_code, parameter_name,
                    value_numeric, unit, ref_low, ref_high, flag, observed_at
                )
                VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                ON CONFLICT (report_id, param_norm, observed_at) DO UPDATE
                SET value_numeric = EXCLUDED.value_numeric,
                    unit = EXCLUDED.unit,
                    ref_low = COALESCE(EXCLUDED.ref_low, lab_observations.ref_low),
                    ref_high = COALESCE(EXCLUDED.ref_high, lab_observations.ref_high),
                    flag = EXCLUDED.flag,
                    loinc_code = COALESCE(EXCLUDED.loinc_code, lab_observations.loinc_code)
                RETURNING (xmax = 0) AS is_insert
                """,
                report_id,
                profile_id,
                obs["loinc_code"],
                obs["parameter_name"],
                obs["value_numeric"],
                obs["unit"],
                obs["ref_low"],
                obs["ref_high"],
                obs["flag"],
                report_date,
            )
            if res and res["is_insert"]:
                inserted_obs += 1
            else:
                updated_obs += 1

    return {
        "report_id": report_id,
        "deduplicated": was_deduplicated,
        "inserted_observations": inserted_obs,
        "updated_observations": updated_obs,
        "source_name": clean_lab,
        "report_date": report_date.isoformat(),
        "observations": clean_obs,
    }


# ============================================================================
# LONGITUDINAL ANALYTICS & DOCTOR PDF GENERATOR (EXCLUDES SOFT-DELETED DATA)
# ============================================================================
def _compute_longitudinal_analytics(observations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Deterministic trend & persistent-abnormality engine.
    Uses app.loinc_analytics.analyze_longitudinal_trends if available, with
    built-in fallback so all UI fields are always populated.
    """
    ext_fn = getattr(loinc_mod, "analyze_longitudinal_trends", None)
    if callable(ext_fn):
        try:
            res = ext_fn(observations)
            if isinstance(res, dict) and "parameters" in res:
                res.setdefault("disclaimer", MANDATORY_DISCLAIMER)
                return res
        except Exception as exc:
            logger.warning("Fallback from loinc_analytics.analyze_longitudinal_trends: %s", exc)

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for obs in observations:
        key = (obs.get("parameter_name") or "").strip().lower()
        if key:
            grouped[key].append(obs)

    parameters = []
    persistent_alerts = []
    specialists = set()

    for param_key, records in grouped.items():
        records.sort(key=lambda r: str(r.get("observed_at") or ""))
        series = []
        consec_oor = 0

        for r in records:
            val = float(r["value_numeric"])
            rlow = r.get("ref_low")
            rhigh = r.get("ref_high")
            flag = r.get("flag") or _evaluate_flag(val, rlow, rhigh)
            consec_oor = consec_oor + 1 if flag != "NORMAL" else 0
            series.append(
                {
                    "date": str(r["observed_at"]),
                    "report_date": str(r["observed_at"]),
                    "report_id": r.get("report_id"),
                    "source_type": r.get("source_type"),
                    "source_name": r.get("lab_name") or r.get("source_type"),
                    "value": val,
                    "unit": r.get("unit") or "",
                    "ref_low": rlow,
                    "ref_high": rhigh,
                    "ref_range": f"{rlow if rlow is not None else '?'} - {rhigh if rhigh is not None else '?'}",
                    "flag": flag,
                    "is_highlighted": flag != "NORMAL",
                }
            )

        latest = series[-1]
        direction = "BASELINE"
        if len(series) >= 2:
            delta = round(series[-1]["value"] - series[-2]["value"], 2)
            direction = (
                f"RISING (+{delta})"
                if delta > 0
                else (f"FALLING ({delta})" if delta < 0 else "STABLE (0)")
            )

        is_persistent = consec_oor >= 2
        display_name = records[-1]["parameter_name"]
        parameters.append(
            {
                "parameter": display_name,
                "loinc_code": records[-1].get("loinc_code") or "—",
                "latest_value": latest["value"],
                "latest_date": latest["date"],
                "unit": latest["unit"],
                "ref_low": latest["ref_low"],
                "ref_high": latest["ref_high"],
                "latest_flag": latest["flag"],
                "trend_direction": direction,
                "consecutive_abnormal": consec_oor,
                "is_persistently_out_of_range": is_persistent,
                "history": series,
            }
        )

        if is_persistent:
            spec = SPECIALIST_ROUTING.get(param_key, "General Physician")
            specialists.add(spec)
            persistent_alerts.append(
                {
                    "parameter": display_name,
                    "consecutive_count": consec_oor,
                    "latest_value": f"{latest['value']} {latest['unit']}",
                    "flag": latest["flag"],
                    "suggested_specialist": spec,
                    "note": (
                        f"{display_name} has remained {latest['flag']} across {consec_oor} "
                        f"consecutive reports (latest: {latest['value']} {latest['unit']}). "
                        f"Consider consulting a {spec} for clinical evaluation."
                    ),
                }
            )

    parameters.sort(key=lambda p: (0 if p["latest_flag"] != "NORMAL" else 1, p["parameter"]))
    return {
        "disclaimer": MANDATORY_DISCLAIMER,
        "parameters": parameters,
        "persistent_out_of_range_alerts": persistent_alerts,
        "suggested_doctors_to_consult": sorted(specialists),
    }


async def _fetch_active_profile_analytics(
    conn: asyncpg.Connection,
    account_id: str,
    profile_id: str,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Loads decrypted profile metadata + de-identified observations ONLY from
    active (non-soft-deleted) profiles and reports.
    """
    prof = await conn.fetchrow(
        """
        SELECT profile_id, full_name_enc, age, gender, abha_address_enc, deleted_at
        FROM profiles
        WHERE profile_id = $1 AND account_id = $2::uuid
        """,
        profile_id,
        account_id,
    )
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found.")
    if prof["deleted_at"] is not None:
        raise HTTPException(
            status_code=409,
            detail="Profile is soft-deleted. Restore it within 30 days to view analytics.",
        )

    rows = await conn.fetch(
        """
        SELECT o.parameter_name, o.loinc_code, o.value_numeric, o.unit,
               o.ref_low, o.ref_high, o.flag, o.observed_at,
               r.report_id::text, r.source_type, r.lab_name
        FROM lab_observations o
        JOIN reports r  ON r.report_id  = o.report_id
        JOIN profiles p ON p.profile_id = r.profile_id
        WHERE o.profile_id = $1
          AND p.account_id = $2::uuid
          AND r.deleted_at IS NULL
          AND p.deleted_at IS NULL
        ORDER BY o.observed_at ASC, o.parameter_name ASC
        """,
        profile_id,
        account_id,
    )

    obs_list = [
        {
            "parameter_name": r["parameter_name"],
            "loinc_code": r["loinc_code"],
            "value_numeric": float(r["value_numeric"]),
            "unit": r["unit"] or "",
            "ref_low": float(r["ref_low"]) if r["ref_low"] is not None else None,
            "ref_high": float(r["ref_high"]) if r["ref_high"] is not None else None,
            "flag": r["flag"],
            "observed_at": r["observed_at"].isoformat() if r["observed_at"] else "",
            "report_id": r["report_id"],
            "source_type": r["source_type"],
            "lab_name": r["lab_name"] or r["source_type"],
        }
        for r in rows
    ]

    profile_meta = {
        "profile_id": prof["profile_id"],
        "full_name": _decrypt_pii(prof["full_name_enc"]),
        "age": prof["age"],
        "gender": prof["gender"],
        "abha_address": _decrypt_pii(prof["abha_address_enc"]) if prof["abha_address_enc"] else None,
    }
    return profile_meta, _compute_longitudinal_analytics(obs_list)


def _escape_pdf_text(text_val: str) -> str:
    safe = text_val.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_doctor_pdf_bytes(profile_meta: Dict[str, Any], analytics: Dict[str, Any]) -> bytes:
    """
    Generates a Doctor-Ready PDF summary.
    Uses app.services.doctor_pdf if present, otherwise builds a clean standards-compliant
    PDF 1.4 document with zero external library dependencies.
    """
    try:
        from app.services.doctor_pdf import build_doctor_report_pdf  # type: ignore

        return build_doctor_report_pdf(profile_meta, analytics)
    except Exception:
        pass

    lines: List[str] = [
        "MEDSAAR CLINICAL VAULT — LONGITUDINAL BIOMARKER SUMMARY",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "-" * 78,
        "DISCLAIMER: AI-Generated Analytical Summary — Validate with a Verified",
        "Medical Practitioner. No disease diagnosis or medication advice is provided.",
        "-" * 78,
        f"Patient: {profile_meta['full_name']}  |  Profile ID: {profile_meta['profile_id']}",
        f"Age/Gender: {profile_meta['age']} yrs / {profile_meta['gender']}  |  ABHA: {profile_meta.get('abha_address') or 'Not Linked'}",
        "",
        "PERSISTENT OUT-OF-RANGE ALERTS (>= 2 Consecutive Reports):",
    ]

    alerts = analytics.get("persistent_out_of_range_alerts") or []
    if not alerts:
        lines.append("  None detected across active reports.")
    else:
        for a in alerts:
            lines.append(f"  * {a['parameter']} ({a['flag']} x{a['consecutive_count']}): {a['latest_value']} -> Consult: {a['suggested_specialist']}")

    lines.append("")
    lines.append("TRACKED BIOMARKERS (Deduplicated by Source & Report Date):")
    for p in analytics.get("parameters") or []:
        lines.append(
            f"  - {p['parameter']} ({p.get('loinc_code', '-')}): "
            f"{p['latest_value']} {p['unit']} [{p['latest_flag']}] | "
            f"Ref: {p.get('ref_low', '-')} - {p.get('ref_high', '-')} | Trend: {p['trend_direction']}"
        )

    # Render single/multi-line stream into minimal valid PDF 1.4
    stream_cmds = ["BT", "/F1 9 Tf", "40 780 Td", "13 TL"]
    for idx, line in enumerate(lines[:56]):
        op = "Tj" if idx == 0 else "'"
        stream_cmds.append(f"({_escape_pdf_text(line[:95])}) {op}")
    stream_cmds.append("ET")
    stream_data = "\n".join(stream_cmds).encode("latin-1")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Courier >> endobj\n",
        f"5 0 obj << /Length {len(stream_data)} >> stream\n".encode("latin-1")
        + stream_data
        + b"\nendstream endobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(pdf)


# ============================================================================
# ABDM V3 HIU & FIDELIUS CRYPTO HELPERS
# ============================================================================
def _get_abdm_config() -> Dict[str, str]:
    mode = (getattr(settings, "ABDM_MODE", None) or os.getenv("ABDM_MODE", "SANDBOX")).upper()
    hiu_id = getattr(settings, "ABDM_HIU_ID", None) or os.getenv("ABDM_HIU_ID", "")
    client_id = getattr(settings, "ABDM_CLIENT_ID", None) or os.getenv("ABDM_CLIENT_ID", "")
    client_secret = getattr(settings, "ABDM_CLIENT_SECRET", None) or os.getenv("ABDM_CLIENT_SECRET", "")
    bridge_url = getattr(settings, "ABDM_BRIDGE_URL", None) or os.getenv("ABDM_BRIDGE_URL", "")
    if mode == "LIVE":
        return {
            "mode": "LIVE",
            "hiecm": "https://apis.abdm.gov.in/api/hiecm",
            "cm_id": "abdm",
            "hiu_id": hiu_id,
            "client_id": client_id,
            "client_secret": client_secret,
            "bridge_url": bridge_url,
        }
    return {
        "mode": "SANDBOX",
        "hiecm": "https://dev.abdm.gov.in/api/hiecm",
        "cm_id": "sbx",
        "hiu_id": hiu_id,
        "client_id": client_id,
        "client_secret": client_secret,
        "bridge_url": bridge_url,
    }


def _abdm_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


async def _fetch_abdm_v3_token() -> str:
    cfg = _get_abdm_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise HTTPException(
            status_code=503,
            detail="ABDM V3 credentials (ABDM_CLIENT_ID / ABDM_CLIENT_SECRET) are not configured on Cloud Run.",
        )
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            f"{cfg['hiecm']}/gateway/v3/sessions",
            headers={
                "REQUEST-ID": str(uuid.uuid4()),
                "TIMESTAMP": _abdm_timestamp(),
                "X-CM-ID": cfg["cm_id"],
            },
            json={
                "clientId": cfg["client_id"],
                "clientSecret": cfg["client_secret"],
                "grantType": "client_credentials",
            },
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"ABDM V3 session auth failed ({resp.status_code}): {resp.text[:240]}",
            )
        return resp.json()["accessToken"]


def _generate_fidelius_keypair() -> Dict[str, Any]:
    """Generates Curve25519 (X25519) keypair + 32-byte nonce per NHA Fidelius spec."""
    priv = x25519.X25519PrivateKey.generate()
    pub_der = priv.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    priv_raw = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    nonce = os.urandom(32)
    return {
        "public_key_b64": base64.b64encode(pub_der).decode("ascii"),
        "private_key_raw": priv_raw,
        "nonce_raw": nonce,
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
    }


def _decrypt_fidelius_entry(
    encrypted_b64: str,
    hiu_private_raw: bytes,
    hiu_nonce: bytes,
    hip_public_b64: str,
    hip_nonce_b64: str,
) -> Dict[str, Any]:
    """Decrypts an NHA Fidelius (X25519 + HKDF-SHA256 + AES-256-GCM) FHIR R4 payload."""
    hiu_priv = x25519.X25519PrivateKey.from_private_bytes(hiu_private_raw)
    hip_pub = serialization.load_der_public_key(base64.b64decode(hip_public_b64))
    shared_secret = hiu_priv.exchange(hip_pub)

    hip_nonce = base64.b64decode(hip_nonce_b64)
    xor_nonce = bytes(a ^ b for a, b in zip(hiu_nonce, hip_nonce))
    salt = xor_nonce[:20]
    iv = xor_nonce[20:32]

    aes_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=b"",
    ).derive(shared_secret)

    plaintext = AESGCM(aes_key).decrypt(iv, base64.b64decode(encrypted_b64), None)
    return json.loads(plaintext.decode("utf-8"))


def _extract_fhir_bundle_observations(fhir_bundle: Dict[str, Any]) -> Tuple[str, date, List[Dict[str, Any]]]:
    """Extracts lab/HIP name, report date, and numeric Observation entries from a FHIR R4 Bundle."""
    hip_name = "ABDM HIE-CM Facility"
    report_dt = date.today()
    observations: List[Dict[str, Any]] = []

    for entry in fhir_bundle.get("entry", []):
        res = entry.get("resource", {})
        rtype = res.get("resourceType")
        if rtype == "Organization" and res.get("name"):
            hip_name = str(res["name"])[:150]
        elif rtype == "DiagnosticReport":
            eff = res.get("effectiveDateTime") or res.get("issued")
            if eff:
                report_dt = _parse_report_date(eff)
        elif rtype == "Observation":
            vq = res.get("valueQuantity")
            if not vq or vq.get("value") is None:
                continue
            coding = (res.get("code", {}).get("coding") or [{}])[0]
            ref_range = (res.get("referenceRange") or [{}])[0]
            observations.append(
                {
                    "loinc_code": _clean_loinc(coding.get("code")),
                    "parameter_name": res.get("code", {}).get("text") or coding.get("display") or "Unknown",
                    "value_numeric": float(vq["value"]),
                    "unit": vq.get("unit") or vq.get("code") or "",
                    "ref_low": ref_range.get("low", {}).get("value"),
                    "ref_high": ref_range.get("high", {}).get("value"),
                }
            )
    return hip_name, report_dt, observations


# ============================================================================
# HEALTH CHECK
# ============================================================================
def _get_firebase_project_id() -> str:
    return (
        getattr(settings, "FIREBASE_PROJECT_ID", None)
        or os.getenv("FIREBASE_PROJECT_ID")
        or getattr(settings, "GCP_PROJECT_ID", None)
        or os.getenv("GCP_PROJECT_ID")
        or "prabas-kalpa"
    ).strip()


def _get_fallback_otp_provider() -> str:
    """Compatible with both older and newer app.otp_service modules."""
    fn = getattr(otp_mod, "get_active_otp_provider", None)
    if callable(fn):
        return fn()
    return (getattr(settings, "OTP_PROVIDER", None) or os.getenv("OTP_PROVIDER", "DEV")).upper()


async def _verify_firebase_phone_token(raw_id_token: str) -> Dict[str, Any]:
    """
    Cryptographically verifies a Firebase Phone Auth ID Token against Google's
    public signing keys for this Firebase project without needing extra packages.
    """
    project_id = _get_firebase_project_id()

    def _verify_sync() -> Dict[str, Any]:
        req = google_auth_requests.Request()
        return google_id_token.verify_firebase_token(
            raw_id_token,
            req,
            audience=project_id,
            clock_skew_in_seconds=10,
        )

    try:
        claims = await asyncio.to_thread(_verify_sync)
    except Exception as exc:
        logger.warning("Firebase ID token verification failed: %s", exc)
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Firebase authentication token. Please sign in again.",
        )

    if not claims:
        raise HTTPException(status_code=401, detail="Empty Firebase token claims.")

    phone_number = (claims.get("phone_number") or "").strip()
    sign_in_provider = (claims.get("firebase") or {}).get("sign_in_provider")
    if not phone_number or (sign_in_provider and sign_in_provider != "phone"):
        raise HTTPException(
            status_code=403,
            detail="Firebase token must originate from Phone OTP authentication.",
        )

    return claims


@app.get("/health")
@app.get("/api/v1/health")
async def health_check():
    pool = get_pool()
    async with pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    abdm_cfg = _get_abdm_config()
    return {
        "status": "ok",
        "version": "7.2.0",
        "abdm_mode": abdm_cfg["mode"],
        "otp_provider": "FIREBASE_PHONE_AUTH",
        "firebase_project_id": _get_firebase_project_id(),
        "fallback_otp_provider": _get_fallback_otp_provider(),
        "soft_delete_retention_days": 30,
        "deduplication": "source+date",
    }


# ============================================================================
# AUTHENTICATION ROUTES (OTP + JWT)
# ============================================================================
@app.post("/api/v1/auth/send-otp")
async def send_otp(payload: SendOTPRequest):
    pool = get_pool()
    async with pool.acquire() as conn:
        dev_otp = await issue_otp(conn, payload.mobile_number)
    provider = _get_fallback_otp_provider()
    resp: Dict[str, Any] = {
        "status": "OTP_SENT",
        "mobile_number": payload.mobile_number,
        "otp_provider": provider,
        "delivery_channel": "DEV_FALLBACK" if dev_otp is not None else "SMS",
        "message": (
            "DEV mode active — OTP returned in response (SMS not sent)."
            if dev_otp is not None
            else f"6-digit OTP sent via SMS ({provider}). Valid for 5 minutes."
        ),
    }
    if dev_otp is not None:
        resp["dev_otp"] = dev_otp
    return resp


async def _resolve_or_create_account_id(
    conn: asyncpg.Connection,
    mobile_number: str,
    verify_result: Any,
) -> str:
    """
    Handles both otp_service patterns:
      - Pattern A: verify_stored_otp returns the account_id UUID directly.
      - Pattern B: verify_stored_otp returns a status/mobile string and accounts is looked up here.
    """
    if isinstance(verify_result, str):
        try:
            return str(uuid.UUID(verify_result))
        except ValueError:
            pass

    acc_cols = _TABLE_COLUMNS.get("accounts", set())
    hash_col = "mobile_hash" if "mobile_hash" in acc_cols else "phone_hash"
    enc_col = "mobile_enc" if "mobile_enc" in acc_cols else "phone_encrypted"
    m_hash = _hash_lookup(mobile_number)

    row = await conn.fetchrow(
        f"SELECT account_id::text FROM accounts WHERE {hash_col} = $1 LIMIT 1",
        m_hash,
    )
    if row:
        return row["account_id"]

    m_enc = _encrypt_pii(mobile_number)
    created = await conn.fetchrow(
        f"""
        INSERT INTO accounts ({hash_col}, {enc_col})
        VALUES ($1, $2)
        RETURNING account_id::text
        """,
        m_hash,
        m_enc,
    )
    return created["account_id"]


async def _list_account_profiles(
    conn: asyncpg.Connection,
    account_id: str,
    include_deleted: bool = True,
) -> List[Dict[str, Any]]:
    """Fetches decrypted profiles for an account (active first, then greyed-out soft-deleted)."""
    prof_cols = _TABLE_COLUMNS.get("profiles", set())
    consent_col = (
        "parental_consent_verified"
        if "parental_consent_verified" in prof_cols
        else ("parental_consent" if "parental_consent" in prof_cols else None)
    )
    consent_select = f"{consent_col} AS parental_consent" if consent_col else "FALSE AS parental_consent"
    default_select = "is_default" if "is_default" in prof_cols else "FALSE AS is_default"

    rows = await conn.fetch(
        f"""
        SELECT profile_id, full_name_enc, age, gender, abha_address_enc,
               {default_select}, {consent_select}, deleted_at, purge_after, created_at
        FROM profiles
        WHERE account_id = $1::uuid
          AND ($2::boolean = TRUE OR deleted_at IS NULL)
        ORDER BY (deleted_at IS NOT NULL), created_at ASC
        """,
        account_id,
        include_deleted,
    )

    profiles = []
    for r in rows:
        profiles.append(
            {
                "profile_id": r["profile_id"],
                "full_name": _decrypt_pii(r["full_name_enc"]),
                "age": r["age"],
                "gender": r["gender"],
                "abha_address": _decrypt_pii(r["abha_address_enc"]) if r["abha_address_enc"] else "",
                "is_default": bool(r["is_default"]),
                "is_minor": (r["age"] or 0) < 18,
                "parental_consent": bool(r["parental_consent"]),
                "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
                "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
            }
        )
    return profiles


@app.post("/api/v1/auth/verify-otp")
async def verify_otp(payload: VerifyOTPRequest):
    pool = get_pool()
    async with pool.acquire() as conn:
        verify_res = await verify_stored_otp(conn, payload.mobile_number, payload.otp)
        account_id = await _resolve_or_create_account_id(conn, payload.mobile_number, verify_res)
        profiles = await _list_account_profiles(conn, account_id, include_deleted=True)
        await _write_audit(conn, account_id, "AUTH_LOGIN", "ACCOUNT", account_id)

    active_count = sum(1 for p in profiles if not p["deleted_at"])
    token = _create_jwt(account_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "account_id": account_id,
        "requires_profile_onboarding": active_count == 0,
        "profiles": profiles,
    }


@app.post("/api/v1/auth/firebase-login")
async def firebase_phone_login(payload: FirebaseLoginRequest):
    """
    Exchanges a Firebase Phone Auth ID Token for a MedSaar Zero-PII session JWT.
    Firebase delivers and verifies the SMS OTP; MedSaar verifies the Firebase JWT
    cryptographically and maps the verified phone_number to the encrypted accounts table.
    """
    claims = await _verify_firebase_phone_token(payload.id_token)
    phone_number = claims["phone_number"].strip()

    pool = get_pool()
    async with pool.acquire() as conn:
        account_id = await _resolve_or_create_account_id(conn, phone_number, None)
        profiles = await _list_account_profiles(conn, account_id, include_deleted=True)
        await _write_audit(
            conn,
            account_id,
            "AUTH_FIREBASE_LOGIN",
            "ACCOUNT",
            account_id,
            {"firebase_uid": claims.get("user_id") or claims.get("sub")},
        )

    active_count = sum(1 for p in profiles if not p["deleted_at"])
    token = _create_jwt(account_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "account_id": account_id,
        "auth_provider": "FIREBASE_PHONE",
        "requires_profile_onboarding": active_count == 0,
        "profiles": profiles,
    }


# ============================================================================
# PROFILE ROUTES (LIST, CREATE, EDIT/PATCH)
# Soft-Delete (DELETE) & 30-Day Restore (POST /restore) are in routes_lifecycle.py
# ============================================================================
@app.get("/api/v1/profiles")
async def list_profiles(
    response: Response,
    include_deleted: bool = Query(default=True),
    account_id: str = Depends(get_current_account_id),
):
    response.headers["Cache-Control"] = "no-store"
    pool = get_pool()
    async with pool.acquire() as conn:
        profiles = await _list_account_profiles(conn, account_id, include_deleted=include_deleted)
    return {"profiles": profiles}


@app.post("/api/v1/profiles")
async def create_profile(
    payload: CreateProfileRequest,
    account_id: str = Depends(get_current_account_id),
):
    if payload.age < 18 and not payload.parental_consent_verified:
        raise HTTPException(
            status_code=400,
            detail="DPDP Rules 2025: Verifiable parental/guardian consent is required for age under 18.",
        )

    profile_id = f"PRF-{secrets.token_hex(4).upper()}"
    name_enc = _encrypt_pii(payload.full_name.strip())
    abha_clean = (payload.abha_address or "").strip()
    abha_enc = _encrypt_pii(abha_clean) if abha_clean else None
    prof_cols = _TABLE_COLUMNS.get("profiles", set())

    pool = get_pool()
    async with pool.acquire() as conn:
        active_cnt = await conn.fetchval(
            "SELECT COUNT(*) FROM profiles WHERE account_id = $1::uuid AND deleted_at IS NULL",
            account_id,
        )
        is_default = active_cnt == 0

        cols = ["profile_id", "account_id", "full_name_enc", "age", "gender", "abha_address_enc"]
        vals: List[Any] = [profile_id, account_id, name_enc, payload.age, payload.gender, abha_enc]
        placeholders = ["$1", "$2::uuid", "$3", "$4", "$5", "$6"]

        if "is_default" in prof_cols:
            cols.append("is_default")
            vals.append(is_default)
            placeholders.append(f"${len(vals)}")
        if "is_minor" in prof_cols:
            cols.append("is_minor")
            vals.append(payload.age < 18)
            placeholders.append(f"${len(vals)}")
        if "parental_consent_verified" in prof_cols:
            cols.append("parental_consent_verified")
            vals.append(payload.parental_consent_verified)
            placeholders.append(f"${len(vals)}")
        elif "parental_consent" in prof_cols:
            cols.append("parental_consent")
            vals.append(payload.parental_consent_verified)
            placeholders.append(f"${len(vals)}")

        await conn.execute(
            f"INSERT INTO profiles ({', '.join(cols)}) VALUES ({', '.join(placeholders)})",
            *vals,
        )
        await _write_audit(conn, account_id, "PROFILE_CREATE", "PROFILE", profile_id)

    return {
        "profile_id": profile_id,
        "full_name": payload.full_name.strip(),
        "age": payload.age,
        "gender": payload.gender,
        "abha_address": abha_clean,
        "is_default": is_default,
        "is_minor": payload.age < 18,
        "parental_consent": payload.parental_consent_verified,
        "deleted_at": None,
        "purge_after": None,
        "status": "CREATED",
    }


@app.patch("/api/v1/profiles/{profile_id}")
async def update_profile(
    profile_id: str,
    payload: UpdateProfileRequest,
    account_id: str = Depends(get_current_account_id),
):
    """Updates an active profile's details (name, age, gender, ABHA address, parental consent)."""
    prof_cols = _TABLE_COLUMNS.get("profiles", set())
    pool = get_pool()

    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            """
            SELECT profile_id, age, full_name_enc, gender, abha_address_enc, deleted_at
            FROM profiles
            WHERE profile_id = $1 AND account_id = $2::uuid
            """,
            profile_id,
            account_id,
        )
        if not existing:
            raise HTTPException(status_code=404, detail="Profile not found.")
        if existing["deleted_at"] is not None:
            raise HTTPException(
                status_code=409,
                detail="Cannot edit a soft-deleted profile. Restore it first.",
            )

        new_age = payload.age if payload.age is not None else existing["age"]
        if new_age < 18 and payload.parental_consent_verified is False:
            raise HTTPException(
                status_code=400,
                detail="DPDP Rules 2025: Parental consent is required for age under 18.",
            )

        set_clauses: List[str] = []
        params: List[Any] = []

        if payload.full_name is not None:
            params.append(_encrypt_pii(payload.full_name.strip()))
            set_clauses.append(f"full_name_enc = ${len(params)}")
        if payload.age is not None:
            params.append(payload.age)
            set_clauses.append(f"age = ${len(params)}")
            if "is_minor" in prof_cols:
                params.append(payload.age < 18)
                set_clauses.append(f"is_minor = ${len(params)}")
        if payload.gender is not None:
            params.append(payload.gender)
            set_clauses.append(f"gender = ${len(params)}")
        if payload.abha_address is not None:
            abha_val = payload.abha_address.strip()
            params.append(_encrypt_pii(abha_val) if abha_val else None)
            set_clauses.append(f"abha_address_enc = ${len(params)}")
        if payload.parental_consent_verified is not None:
            if "parental_consent_verified" in prof_cols:
                params.append(payload.parental_consent_verified)
                set_clauses.append(f"parental_consent_verified = ${len(params)}")
            elif "parental_consent" in prof_cols:
                params.append(payload.parental_consent_verified)
                set_clauses.append(f"parental_consent = ${len(params)}")

        if set_clauses:
            params.extend([profile_id, account_id])
            await conn.execute(
                f"""
                UPDATE profiles
                SET {', '.join(set_clauses)}
                WHERE profile_id = ${len(params) - 1} AND account_id = ${len(params)}::uuid
                """,
                *params,
            )
            await _write_audit(conn, account_id, "PROFILE_UPDATE", "PROFILE", profile_id)

        updated_list = await _list_account_profiles(conn, account_id, include_deleted=True)

    updated_prof = next((p for p in updated_list if p["profile_id"] == profile_id), None)
    return {"status": "UPDATED", "profile": updated_prof}


# ============================================================================
# REPORTS VAULT LISTING (ACTIVE + GREYED-OUT SOFT-DELETED WITH OBSERVATIONS)
# ============================================================================
@app.get("/api/v1/profiles/{profile_id}/reports")
async def list_profile_reports(
    profile_id: str,
    response: Response,
    include_deleted: bool = Query(default=True),
    account_id: str = Depends(get_current_account_id),
):
    """Returns active and soft-deleted reports for the Reports Vault UI tab."""
    response.headers["Cache-Control"] = "no-store"
    pool = get_pool()

    async with pool.acquire() as conn:
        owner = await conn.fetchval(
            "SELECT 1 FROM profiles WHERE profile_id = $1 AND account_id = $2::uuid",
            profile_id,
            account_id,
        )
        if not owner:
            raise HTTPException(status_code=404, detail="Profile not found.")

        rep_rows = await conn.fetch(
            """
            SELECT report_id::text, profile_id, source_type, lab_name, report_date,
                   gcs_uri, status, deleted_at, purge_after, deleted_with_profile, created_at
            FROM reports
            WHERE profile_id = $1
              AND account_id = $2::uuid
              AND status = 'COMPLETED'
              AND ($3::boolean = TRUE OR deleted_at IS NULL)
            ORDER BY (deleted_at IS NOT NULL), report_date DESC, created_at DESC
            """,
            profile_id,
            account_id,
            include_deleted,
        )

        report_ids = [r["report_id"] for r in rep_rows]
        obs_by_report: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        if report_ids:
            obs_rows = await conn.fetch(
                """
                SELECT report_id::text, loinc_code, parameter_name, value_numeric,
                       unit, ref_low, ref_high, flag, observed_at
                FROM lab_observations
                WHERE report_id = ANY($1::uuid[])
                ORDER BY parameter_name ASC
                """,
                report_ids,
            )
            for o in obs_rows:
                obs_by_report[o["report_id"]].append(
                    {
                        "loinc_code": o["loinc_code"],
                        "parameter": o["parameter_name"],
                        "value": float(o["value_numeric"]),
                        "unit": o["unit"] or "",
                        "ref_low": float(o["ref_low"]) if o["ref_low"] is not None else None,
                        "ref_high": float(o["ref_high"]) if o["ref_high"] is not None else None,
                        "flag": o["flag"],
                        "observed_at": o["observed_at"].isoformat() if o["observed_at"] else None,
                    }
                )

    results = []
    for r in rep_rows:
        uri = r["gcs_uri"] or ""
        fname = uri.rsplit("/", 1)[-1] if "/" in uri else uri
        results.append(
            {
                "report_id": r["report_id"],
                "profile_id": r["profile_id"],
                "source_type": r["source_type"],
                "source_name": r["lab_name"] or r["source_type"],
                "report_date": r["report_date"].isoformat() if r["report_date"] else None,
                "file_name": fname,
                "gcs_uri": uri,
                "status": r["status"],
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
                "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
                "deleted_with_profile": bool(r["deleted_with_profile"]),
                "observations": obs_by_report.get(r["report_id"], []),
            }
        )
    return {"reports": results}


# ============================================================================
# LONGITUDINAL ANALYTICS & DOCTOR PDF EXPORT
# ============================================================================
@app.get("/api/v1/profiles/{profile_id}/analytics")
async def get_profile_analytics(
    profile_id: str,
    response: Response,
    account_id: str = Depends(get_current_account_id),
):
    response.headers["Cache-Control"] = "no-store"
    pool = get_pool()
    async with pool.acquire() as conn:
        profile_meta, analytics = await _fetch_active_profile_analytics(conn, account_id, profile_id)
    return {
        "profile_id": profile_meta["profile_id"],
        "analytics": analytics,
        **analytics,
    }


@app.get("/api/v1/profiles/{profile_id}/export/doctor-pdf")
async def export_doctor_pdf(
    profile_id: str,
    account_id: str = Depends(get_current_account_id),
):
    pool = get_pool()
    async with pool.acquire() as conn:
        profile_meta, analytics = await _fetch_active_profile_analytics(conn, account_id, profile_id)
        await _write_audit(conn, account_id, "DOCTOR_PDF_EXPORT", "PROFILE", profile_id)

    pdf_bytes = _build_doctor_pdf_bytes(profile_meta, analytics)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="MedSaar_Doctor_Report_{profile_id}.pdf"',
            "Cache-Control": "no-store",
        },
    )


# ============================================================================
# REPORT UPLOAD (OCR + 75% FUZZY HITL + SOURCE/DATE DEDUPLICATION)
# ============================================================================
def _extract_interrupt_payload(agent: Any, config: Dict[str, Any], result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Handles LangGraph interrupt detection cleanly across langgraph 0.2.x and 0.3.x."""
    if isinstance(result, dict) and "__interrupt__" in result and result["__interrupt__"]:
        first = result["__interrupt__"][0]
        return first.value if hasattr(first, "value") else first

    try:
        state_snap = agent.get_state(config)
        for task in getattr(state_snap, "tasks", []) or []:
            interrupts = getattr(task, "interrupts", []) or []
            if interrupts:
                val = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
                if isinstance(val, dict):
                    return val
    except Exception:
        pass
    return None


@app.post("/api/v1/reports/upload")
async def upload_report(
    file: UploadFile = File(...),
    source_type: str = Form(default="SCAN_UPLOAD"),
    lab_name_override: Optional[str] = Form(default=None),
    report_date_override: Optional[str] = Form(default=None),
    allow_duplicate: bool = Form(default=False),
    account_id: str = Depends(get_current_account_id),
):
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    mime_type = _detect_mime_type(file_bytes, file.content_type, file.filename)
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()
    blob_path, gcs_uri = _build_report_storage_path(account_id, file.filename or "report.pdf", file_sha256)

    pool = get_pool()
    async with pool.acquire() as conn:
        # 1. SHA-256 duplicate file guard (ignores soft-deleted reports so users can re-upload)
        if not allow_duplicate:
            dup_row = await conn.fetchrow(
                """
                SELECT report_id::text, profile_id, lab_name, report_date
                FROM reports
                WHERE account_id = $1::uuid
                  AND gcs_uri = $2
                  AND status = 'COMPLETED'
                  AND deleted_at IS NULL
                LIMIT 1
                """,
                account_id,
                gcs_uri,
            )
            if dup_row:
                return {
                    "status": "DUPLICATE_SKIPPED",
                    "deduplicated": True,
                    "report_id": dup_row["report_id"],
                    "profile_id": dup_row["profile_id"],
                    "source_name": dup_row["lab_name"],
                    "report_date": dup_row["report_date"].isoformat() if dup_row["report_date"] else None,
                    "gcs_uri": gcs_uri,
                    "message": "Exact identical file was already ingested into an active report.",
                }

        # 2. Fetch ONLY ACTIVE profiles for 75% fuzzy name matching
        active_profiles = await _list_account_profiles(conn, account_id, include_deleted=False)
        if not active_profiles:
            raise HTTPException(
                status_code=400,
                detail="No active profiles found. Create or restore a profile before uploading reports.",
            )

    # 3. Run LangGraph Vision OCR + 75% Fuzzy Profile Gate BEFORE uploading to GCS
    #    (avoids leaving orphan files in GCS if OCR fails)
    thread_id = f"thr-{secrets.token_hex(6)}"
    config = {"configurable": {"thread_id": thread_id}}
    agent = _get_agent_graph()

    initial_state = {
        "account_id": account_id,
        "source_type": source_type,
        "file_bytes": file_bytes,
        "mime_type": mime_type,
        "filename": file.filename or "report.pdf",
        "account_profiles": [
            {"profile_id": p["profile_id"], "full_name": p["full_name"]} for p in active_profiles
        ],
    }

    result = agent.invoke(initial_state, config=config)

    # OCR succeeded — now persist the raw encrypted object to GCS deterministically
    stored_uri = _upload_bytes_to_gcs(blob_path, gcs_uri, file_bytes, mime_type)

    # 4. Check if LangGraph paused for 75% fuzzy-name HITL confirmation
    interrupt_payload = _extract_interrupt_payload(agent, config, result)
    if interrupt_payload is not None:
        extracted_lab = lab_name_override or result.get("lab_name") or source_type
        extracted_dt = _parse_report_date(report_date_override or result.get("report_date_iso"))
        report_cols = _TABLE_COLUMNS.get("reports", set())

        async with pool.acquire() as conn:
            if "graph_thread_id" in report_cols:
                await conn.execute(
                    """
                    INSERT INTO reports (
                        account_id, profile_id, source_type, lab_name,
                        report_date, gcs_uri, status, match_confidence, graph_thread_id
                    )
                    VALUES ($1::uuid, NULL, $2, $3, $4, $5, 'AWAITING_PROFILE_CONFIRM', $6, $7)
                    """,
                    account_id,
                    source_type,
                    extracted_lab,
                    extracted_dt,
                    stored_uri,
                    interrupt_payload.get("best_similarity_score"),
                    thread_id,
                )

        return {
            "status": "AWAITING_PROFILE_CONFIRM",
            "thread_id": thread_id,
            "gcs_uri": stored_uri,
            **interrupt_payload,
        }

    # 5. Auto-matched (100%) — persist with Source + Date deduplication
    resolved_profile_id = result.get("resolved_profile_id")
    if not resolved_profile_id:
        raise HTTPException(status_code=500, detail="Agent completed without resolving a profile_id.")

    final_lab = lab_name_override or result.get("lab_name") or source_type
    final_date = _parse_report_date(report_date_override or result.get("report_date_iso"))
    extracted_obs = result.get("extracted_observations") or []

    async with pool.acquire() as conn:
        saved = await _persist_deduplicated_report(
            conn,
            account_id=account_id,
            profile_id=resolved_profile_id,
            source_type=source_type,
            lab_name=final_lab,
            report_date=final_date,
            gcs_uri=stored_uri,
            observations=extracted_obs,
            match_confidence=100.0,
            graph_thread_id=thread_id,
        )
        _, analytics = await _fetch_active_profile_analytics(conn, account_id, resolved_profile_id)
        await _write_audit(conn, account_id, "REPORT_UPLOAD", "REPORT", saved["report_id"])

    return {
        "status": "COMPLETED",
        "profile_id": resolved_profile_id,
        "gcs_uri": stored_uri,
        **saved,
        "analytics_report": analytics,
        "summary": result.get("safe_summary_text"),
    }


@app.post("/api/v1/reports/confirm-profile")
async def confirm_profile_mapping(
    payload: ConfirmProfileRequest,
    account_id: str = Depends(get_current_account_id),
):
    """
    Resumes a paused 75% fuzzy-match LangGraph workflow after the user selects
    the target profile, then persists observations with Source + Date deduplication.
    """
    pool = get_pool()
    async with pool.acquire() as conn:
        prof = await conn.fetchrow(
            """
            SELECT profile_id, deleted_at
            FROM profiles
            WHERE profile_id = $1 AND account_id = $2::uuid
            """,
            payload.confirmed_profile_id,
            account_id,
        )
        if not prof:
            raise HTTPException(status_code=404, detail="Selected profile does not belong to your account.")
        if prof["deleted_at"] is not None:
            raise HTTPException(
                status_code=409,
                detail="Cannot map report to a soft-deleted profile. Restore it first.",
            )

        pending = None
        if "graph_thread_id" in _TABLE_COLUMNS.get("reports", set()):
            pending = await conn.fetchrow(
                """
                SELECT report_id::text, source_type, lab_name, report_date, gcs_uri
                FROM reports
                WHERE account_id = $1::uuid AND graph_thread_id = $2
                ORDER BY created_at DESC
                LIMIT 1
                """,
                account_id,
                payload.thread_id,
            )

    agent = _get_agent_graph()
    config = {"configurable": {"thread_id": payload.thread_id}}

    # Check if the LangGraph state exists in memory/checkpointer
    try:
        state_snap = agent.get_state(config)
        if not state_snap or not getattr(state_snap, "values", None):
            raise HTTPException(
                status_code=404,
                detail="Confirmation thread expired or not found. Please re-upload the report.",
            )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Confirmation thread not found.")

    # Resume paused interrupt with confirmed_profile_id
    try:
        result = agent.invoke(Command(resume=payload.confirmed_profile_id), config=config)
    except TypeError:
        result = agent.invoke(
            Command(resume={"confirmed_profile_id": payload.confirmed_profile_id}),
            config=config,
        )

    final_source = (pending["source_type"] if pending else None) or result.get("source_type") or "SCAN_UPLOAD"
    final_lab = result.get("lab_name") or (pending["lab_name"] if pending else None) or final_source
    final_date = _parse_report_date(
        result.get("report_date_iso") or (pending["report_date"] if pending else None)
    )
    final_uri = (pending["gcs_uri"] if pending else None) or f"local://confirmed/{payload.thread_id}"
    extracted_obs = result.get("extracted_observations") or []

    async with pool.acquire() as conn:
        saved = await _persist_deduplicated_report(
            conn,
            account_id=account_id,
            profile_id=payload.confirmed_profile_id,
            source_type=final_source,
            lab_name=final_lab,
            report_date=final_date,
            gcs_uri=final_uri,
            observations=extracted_obs,
            match_confidence=100.0,
            graph_thread_id=payload.thread_id,
            pending_report_id=pending["report_id"] if pending else None,
        )
        _, analytics = await _fetch_active_profile_analytics(conn, account_id, payload.confirmed_profile_id)
        await _write_audit(conn, account_id, "REPORT_CONFIRM_PROFILE", "REPORT", saved["report_id"])

    return {
        "status": "COMPLETED",
        "profile_id": payload.confirmed_profile_id,
        "gcs_uri": final_uri,
        **saved,
        "analytics_report": analytics,
        "summary": result.get("safe_summary_text"),
    }


# ============================================================================
# ABDM / ABHA ROUTES — SANDBOX BASELINE PULL & LIVE ABDM V3 HIU FLOW
# ============================================================================
@app.post("/api/v1/reports/abdm-test-pull")
async def abdm_sandbox_baseline_pull(
    payload: AbdmPullRequest,
    response: Response,
    account_id: str = Depends(get_current_account_id),
):
    """
    Pulls a 90-day FHIR R4 diagnostic baseline into an active profile and
    deduplicates cleanly by (ABDM_FHIR, source_name, report_date).
    """
    response.headers["Cache-Control"] = "no-store"
    pool = get_pool()
    async with pool.acquire() as conn:
        prof = await conn.fetchrow(
            """
            SELECT profile_id, abha_address_enc, deleted_at
            FROM profiles
            WHERE profile_id = $1 AND account_id = $2::uuid
            """,
            payload.profile_id,
            account_id,
        )
        if not prof:
            raise HTTPException(status_code=404, detail="Profile not found.")
        if prof["deleted_at"] is not None:
            raise HTTPException(status_code=409, detail="Restore this profile before pulling ABHA records.")

        baseline_date = date.today() - timedelta(days=payload.lookback_days)
        baseline_obs = [
            {
                "loinc_code": "4548-4",
                "parameter_name": "HbA1c",
                "value_numeric": 6.6,
                "unit": "%",
                "ref_low": 4.0,
                "ref_high": 5.6,
            },
            {
                "loinc_code": "1558-6",
                "parameter_name": "Fasting Blood Glucose",
                "value_numeric": 124.0,
                "unit": "mg/dL",
                "ref_low": 70.0,
                "ref_high": 99.0,
            },
            {
                "loinc_code": "13457-7",
                "parameter_name": "LDL Cholesterol",
                "value_numeric": 129.0,
                "unit": "mg/dL",
                "ref_low": 0.0,
                "ref_high": 100.0,
            },
            {
                "loinc_code": "718-7",
                "parameter_name": "Hemoglobin",
                "value_numeric": 14.3,
                "unit": "g/dL",
                "ref_low": 13.0,
                "ref_high": 17.0,
            },
        ]

        saved = await _persist_deduplicated_report(
            conn,
            account_id=account_id,
            profile_id=payload.profile_id,
            source_type="ABDM_FHIR",
            lab_name="ABDM Sandbox FHIR Baseline",
            report_date=baseline_date,
            gcs_uri=f"abdm://fhir-bundle/{payload.profile_id}/{baseline_date.isoformat()}",
            observations=baseline_obs,
            match_confidence=100.0,
        )
        _, analytics = await _fetch_active_profile_analytics(conn, account_id, payload.profile_id)
        await _write_audit(conn, account_id, "ABDM_SANDBOX_PULL", "REPORT", saved["report_id"])

    return {
        "status": "COMPLETED",
        "profile_id": payload.profile_id,
        **saved,
        "analytics": analytics,
    }


@app.post("/api/v1/abdm/v3/consent/init")
async def init_live_abdm_v3_consent(
    payload: AbdmPullRequest,
    account_id: str = Depends(get_current_account_id),
):
    """
    Initiates a live/sandbox ABDM V3 HIU Consent Request for DiagnosticReports.
    Follows NHA V3 rules: omits 'hip' to query all facilities and ensures dateRange.to <= now.
    """
    cfg = _get_abdm_config()
    if not cfg["hiu_id"]:
        raise HTTPException(
            status_code=503,
            detail="ABDM_HIU_ID is not configured on Cloud Run.",
        )

    pool = get_pool()
    async with pool.acquire() as conn:
        prof = await conn.fetchrow(
            """
            SELECT profile_id, abha_address_enc, deleted_at
            FROM profiles
            WHERE profile_id = $1 AND account_id = $2::uuid
            """,
            payload.profile_id,
            account_id,
        )
        if not prof:
            raise HTTPException(status_code=404, detail="Profile not found.")
        if prof["deleted_at"] is not None:
            raise HTTPException(status_code=409, detail="Restore this profile before pulling ABHA records.")

        abha_address = (payload.abha_address or "").strip() or (
            _decrypt_pii(prof["abha_address_enc"]) if prof["abha_address_enc"] else ""
        )
        if not abha_address:
            raise HTTPException(
                status_code=400,
                detail="No ABHA Address linked to this profile. Use Edit Profile to add name@abdm or name@sbx.",
            )

    token = await _fetch_abdm_v3_token()
    now = datetime.now(timezone.utc)
    req_id = str(uuid.uuid4())
    dt_from = now - timedelta(days=payload.lookback_days)
    dt_to = now - timedelta(minutes=1)
    dt_erase = now + timedelta(days=30)

    abdm_payload = {
        "consent": {
            "purpose": {"text": "Care Management", "code": "CAREMGT"},
            "patient": {"id": abha_address},
            "hiu": {"id": cfg["hiu_id"]},
            "requester": {
                "name": "MedSaar Clinical Vault",
                "identifier": {
                    "type": "REGNO",
                    "value": cfg["hiu_id"],
                    "system": "https://www.mciindia.org",
                },
            },
            "hiTypes": ["DiagnosticReport"],
            "permission": {
                "accessMode": "VIEW",
                "dateRange": {
                    "from": dt_from.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "to": dt_to.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                },
                "dataEraseAt": dt_erase.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "frequency": {"unit": "HOUR", "value": 1, "repeats": 0},
            },
        }
    }

    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            f"{cfg['hiecm']}/consent/v3/request/init",
            headers={
                "Authorization": f"Bearer {token}",
                "REQUEST-ID": req_id,
                "TIMESTAMP": _abdm_timestamp(),
                "X-CM-ID": cfg["cm_id"],
                "X-HIU-ID": cfg["hiu_id"],
            },
            json=abdm_payload,
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"ABDM consent/v3/request/init failed ({resp.status_code}): {resp.text[:240]}",
            )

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
            _encrypt_pii(abha_address),
            dt_from,
            dt_to,
            dt_erase,
        )
        await _write_audit(conn, account_id, "ABDM_V3_CONSENT_INIT", "ABDM_CONSENT", req_id)

    return {
        "consent_request_id": req_id,
        "status": "REQUESTED",
        "abdm_mode": cfg["mode"],
        "abha_address": abha_address,
        "data_erase_at": dt_erase.isoformat(),
    }


@app.get("/api/v1/abdm/v3/consent/{consent_request_id}")
async def get_abdm_v3_consent_status(
    consent_request_id: str,
    account_id: str = Depends(get_current_account_id),
):
    """Polls the status of a live ABDM V3 consent request."""
    try:
        valid_id = str(uuid.UUID(consent_request_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid consent_request_id format.")

    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT consent_request_id::text, profile_id, status,
                   consent_artefact_id::text, data_erase_at, updated_at
            FROM abdm_consent_requests
            WHERE consent_request_id = $1::uuid AND account_id = $2::uuid
            """,
            valid_id,
            account_id,
        )
    if not row:
        raise HTTPException(status_code=404, detail="ABDM consent request not found.")
    return {
        "consent_request_id": row["consent_request_id"],
        "profile_id": row["profile_id"],
        "status": row["status"],
        "consent_artefact_id": row["consent_artefact_id"],
        "data_erase_at": row["data_erase_at"].isoformat() if row["data_erase_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


# ============================================================================
# ABDM V3 HIU ASYNCHRONOUS GATEWAY CALLBACKS (HTTP 202 ACCEPTED)
# ============================================================================
async def _bg_fetch_consent_artefact(consent_artefact_id: str) -> None:
    try:
        cfg = _get_abdm_config()
        token = await _fetch_abdm_v3_token()
        async with httpx.AsyncClient(timeout=20) as client:
            await client.post(
                f"{cfg['hiecm']}/consent/v3/fetch",
                headers={
                    "Authorization": f"Bearer {token}",
                    "REQUEST-ID": str(uuid.uuid4()),
                    "TIMESTAMP": _abdm_timestamp(),
                    "X-CM-ID": cfg["cm_id"],
                    "X-HIU-ID": cfg["hiu_id"],
                },
                json={"consentId": consent_artefact_id},
            )
    except Exception as exc:
        logger.error("ABDM /consent/v3/fetch failed for %s: %s", consent_artefact_id, exc)


@app.post("/api/v3/hiu/consent/request/notify", status_code=202)
async def abdm_v3_consent_notify(request: Request, background_tasks: BackgroundTasks):
    """
    Receives HIE-CM consent status updates (GRANTED, DENIED, REVOKED, EXPIRED).
    Returns HTTP 202 immediately per NHA V3 spec.
    """
    body = await request.json()
    notif = body.get("notification", {})
    status_str = (notif.get("status") or "").upper()
    req_id = notif.get("consentRequestId")
    artefacts = notif.get("consentArtefacts") or []

    pool = get_pool()
    async with pool.acquire() as conn:
        if req_id:
            if status_str in ("REVOKED", "EXPIRED", "DENIED"):
                async with conn.transaction():
                    await conn.execute(
                        """
                        UPDATE abdm_consent_requests
                        SET status = $1, updated_at = NOW()
                        WHERE consent_request_id = $2::uuid
                        """,
                        status_str,
                        req_id,
                    )
                    # Mandatory NHA erasure on revocation
                    await conn.execute(
                        "DELETE FROM abdm_hiu_keys WHERE consent_request_id = $1::uuid",
                        req_id,
                    )
            elif status_str == "GRANTED":
                first_artefact_id = artefacts[0].get("id") if artefacts else None
                await conn.execute(
                    """
                    UPDATE abdm_consent_requests
                    SET status = 'GRANTED',
                        consent_artefact_id = COALESCE($1::uuid, consent_artefact_id),
                        updated_at = NOW()
                    WHERE consent_request_id = $2::uuid
                    """,
                    first_artefact_id,
                    req_id,
                )
                for art in artefacts:
                    if art.get("id"):
                        background_tasks.add_task(_bg_fetch_consent_artefact, art["id"])

    return {"acknowledgement": {"status": "OK"}}


async def _bg_request_health_information(consent_body: Dict[str, Any], base_push_url: str) -> None:
    try:
        cfg = _get_abdm_config()
        consent = consent_body.get("consent", {})
        detail = consent.get("consentDetail", {})
        artefact_id = detail.get("consentId")
        permission = detail.get("permission", {})
        date_range = permission.get("dateRange")  # Must be copied VERBATIM to avoid ABDM-1063
        erase_at = permission.get("dataEraseAt")

        if not artefact_id or not date_range:
            return

        kp = _generate_fidelius_keypair()
        tx_id = str(uuid.uuid4())
        pool = get_pool()

        async with pool.acquire() as conn:
            req_row = await conn.fetchrow(
                """
                SELECT consent_request_id::text, data_erase_at
                FROM abdm_consent_requests
                WHERE consent_artefact_id = $1::uuid
                LIMIT 1
                """,
                artefact_id,
            )
            if not req_row:
                logger.warning("Unknown consent_artefact_id %s on on-fetch", artefact_id)
                return

            await conn.execute(
                """
                INSERT INTO abdm_hiu_keys (
                    transaction_id, consent_request_id, private_key_enc, nonce_enc, data_erase_at
                )
                VALUES ($1::uuid, $2::uuid, $3, $4, $5)
                """,
                tx_id,
                req_row["consent_request_id"],
                _encrypt_pii(base64.b64encode(kp["private_key_raw"]).decode("ascii")),
                _encrypt_pii(kp["nonce_b64"]),
                req_row["data_erase_at"],
            )

        token = await _fetch_abdm_v3_token()
        expiry_iso = erase_at or (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        push_url = f"{(cfg['bridge_url'] or base_push_url).rstrip('/')}/api/v3/hiu/health-information/push"

        async with httpx.AsyncClient(timeout=20) as client:
            await client.post(
                f"{cfg['hiecm']}/data-flow/v3/health-information/request",
                headers={
                    "Authorization": f"Bearer {token}",
                    "REQUEST-ID": tx_id,
                    "TIMESTAMP": _abdm_timestamp(),
                    "X-CM-ID": cfg["cm_id"],
                    "X-HIU-ID": cfg["hiu_id"],
                },
                json={
                    "hiRequest": {
                        "consent": {"id": artefact_id},
                        "dateRange": date_range,
                        "dataPushUrl": push_url,
                        "keyMaterial": {
                            "cryptoAlg": "ECDH",
                            "curve": "Curve25519",
                            "dhPublicKey": {
                                "expiry": expiry_iso,
                                "parameters": "Curve25519/32byte random key",
                                "keyValue": kp["public_key_b64"],
                            },
                            "nonce": kp["nonce_b64"],
                        },
                    }
                },
            )
    except Exception as exc:
        logger.error("ABDM health-information/request failed: %s", exc)


@app.post("/api/v3/hiu/consent/on-fetch", status_code=202)
async def abdm_v3_consent_on_fetch(request: Request, background_tasks: BackgroundTasks):
    body = await request.json()
    base_url = str(request.base_url).rstrip("/")
    background_tasks.add_task(_bg_request_health_information, body, base_url)
    return {"acknowledgement": {"status": "OK"}}


@app.post("/api/v3/hiu/health-information/on-request", status_code=202)
async def abdm_v3_hi_on_request(request: Request):
    await request.body()
    return {"acknowledgement": {"status": "OK"}}


async def _bg_process_abdm_push(body: Dict[str, Any]) -> None:
    """Decrypts Fidelius-encrypted FHIR R4 bundles and deduplicates by Source + Report Date."""
    tx_id = body.get("transactionId")
    key_material = body.get("keyMaterial", {})
    hip_pub_b64 = key_material.get("dhPublicKey", {}).get("keyValue")
    hip_nonce_b64 = key_material.get("nonce")
    entries = body.get("entries") or []

    if not tx_id or not hip_pub_b64 or not hip_nonce_b64:
        logger.warning("Incomplete ABDM health-information push payload")
        return

    pool = get_pool()
    async with pool.acquire() as conn:
        key_row = await conn.fetchrow(
            """
            SELECT k.private_key_enc, k.nonce_enc, k.consent_request_id::text,
                   c.account_id::text, c.profile_id
            FROM abdm_hiu_keys k
            JOIN abdm_consent_requests c ON c.consent_request_id = k.consent_request_id
            WHERE k.transaction_id = $1::uuid
            """,
            tx_id,
        )
        if not key_row:
            logger.warning("No matching abdm_hiu_keys row for transactionId=%s", tx_id)
            return

        hiu_priv_raw = base64.b64decode(_decrypt_pii(key_row["private_key_enc"]))
        hiu_nonce = base64.b64decode(_decrypt_pii(key_row["nonce_enc"]))

        for idx, entry in enumerate(entries):
            enc_content = entry.get("content")
            if not enc_content:
                continue
            try:
                fhir_bundle = _decrypt_fidelius_entry(
                    encrypted_b64=enc_content,
                    hiu_private_raw=hiu_priv_raw,
                    hiu_nonce=hiu_nonce,
                    hip_public_b64=hip_pub_b64,
                    hip_nonce_b64=hip_nonce_b64,
                )
                hip_name, rep_date, obs_list = _extract_fhir_bundle_observations(fhir_bundle)
                if obs_list:
                    await _persist_deduplicated_report(
                        conn,
                        account_id=key_row["account_id"],
                        profile_id=key_row["profile_id"],
                        source_type="ABDM_FHIR",
                        lab_name=hip_name,
                        report_date=rep_date,
                        gcs_uri=f"abdm://fhir-v3/{tx_id}/{idx}",
                        observations=obs_list,
                        match_confidence=100.0,
                    )
            except Exception as exc:
                logger.error("Failed decrypting/persisting ABDM entry %s for tx=%s: %s", idx, tx_id, exc)

        await conn.execute(
            """
            UPDATE abdm_consent_requests
            SET status = 'COMPLETED', updated_at = NOW()
            WHERE consent_request_id = $1::uuid
            """,
            key_row["consent_request_id"],
        )


@app.post("/api/v3/hiu/health-information/push", status_code=202)
async def abdm_v3_hi_push(request: Request, background_tasks: BackgroundTasks):
    body = await request.json()
    background_tasks.add_task(_bg_process_abdm_push, body)
    return {"acknowledgement": {"status": "OK"}}