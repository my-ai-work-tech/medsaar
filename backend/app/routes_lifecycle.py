import hmac
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException
from google.cloud import storage

from app.config import settings
from app.db import get_pool
from app.security import get_current_account_id

lifecycle_router = APIRouter(tags=["Soft-Delete & Lifecycle"])
SOFT_DELETE_RETENTION_DAYS = 30


def _validate_uuid(value: str, field_name: str = "id") -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name} format.")


# ============================================================================
# 1. SOFT-DELETE A PROFILE (30-Day Window + Cascade to Currently Active Reports)
# ============================================================================
@lifecycle_router.delete("/api/v1/profiles/{profile_id}")
async def soft_delete_profile(
    profile_id: str,
    account_id: str = Depends(get_current_account_id),
):
    now = datetime.now(timezone.utc)
    purge_after = now + timedelta(days=SOFT_DELETE_RETENTION_DAYS)
    pool = get_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE profiles
                SET deleted_at = $1, purge_after = $2
                WHERE profile_id = $3
                  AND account_id = $4::uuid
                  AND deleted_at IS NULL
                RETURNING profile_id
                """,
                now,
                purge_after,
                profile_id,
                account_id,
            )
            if not row:
                raise HTTPException(status_code=404, detail="Active profile not found.")

            # Cascade soft-delete ONLY to currently active reports.
            # Independently deleted reports keep deleted_with_profile = FALSE
            # and their earlier purge_after timestamp.
            cascaded = await conn.execute(
                """
                UPDATE reports
                SET deleted_at = $1,
                    purge_after = $2,
                    deleted_with_profile = TRUE
                WHERE profile_id = $3
                  AND account_id = $4::uuid
                  AND deleted_at IS NULL
                """,
                now,
                purge_after,
                profile_id,
                account_id,
            )

    return {
        "status": "SOFT_DELETED",
        "profile_id": profile_id,
        "deleted_at": now.isoformat(),
        "purge_after": purge_after.isoformat(),
        "retention_days": SOFT_DELETE_RETENTION_DAYS,
        "cascaded_reports": cascaded,
    }


# ============================================================================
# 2. RESTORE A SOFT-DELETED PROFILE (Within 30 Days)
# ============================================================================
@lifecycle_router.post("/api/v1/profiles/{profile_id}/restore")
async def restore_profile(
    profile_id: str,
    account_id: str = Depends(get_current_account_id),
):
    now = datetime.now(timezone.utc)
    pool = get_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE profiles
                SET deleted_at = NULL, purge_after = NULL
                WHERE profile_id = $1
                  AND account_id = $2::uuid
                  AND deleted_at IS NOT NULL
                  AND purge_after > $3
                RETURNING profile_id
                """,
                profile_id,
                account_id,
                now,
            )
            if not row:
                raise HTTPException(
                    status_code=410,
                    detail="Profile not found or the 30-day restore window has expired.",
                )

            # Restore ONLY reports cascaded when this profile was deleted
            await conn.execute(
                """
                UPDATE reports
                SET deleted_at = NULL,
                    purge_after = NULL,
                    deleted_with_profile = FALSE
                WHERE profile_id = $1
                  AND account_id = $2::uuid
                  AND deleted_with_profile = TRUE
                """,
                profile_id,
                account_id,
            )

    return {"status": "RESTORED", "profile_id": profile_id}


# ============================================================================
# 3. SOFT-DELETE A SINGLE REPORT (30-Day Window)
# ============================================================================
@lifecycle_router.delete("/api/v1/reports/{report_id}")
async def soft_delete_report(
    report_id: str,
    account_id: str = Depends(get_current_account_id),
):
    valid_report_id = _validate_uuid(report_id, "report_id")
    now = datetime.now(timezone.utc)
    purge_after = now + timedelta(days=SOFT_DELETE_RETENTION_DAYS)
    pool = get_pool()

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE reports
            SET deleted_at = $1,
                purge_after = $2,
                deleted_with_profile = FALSE
            WHERE report_id = $3::uuid
              AND account_id = $4::uuid
              AND deleted_at IS NULL
            RETURNING report_id::text
            """,
            now,
            purge_after,
            valid_report_id,
            account_id,
        )
        if not row:
            raise HTTPException(status_code=404, detail="Active report not found.")

    return {
        "status": "SOFT_DELETED",
        "report_id": row["report_id"],
        "deleted_at": now.isoformat(),
        "purge_after": purge_after.isoformat(),
    }


# ============================================================================
# 4. RESTORE A SINGLE REPORT (Within 30 Days)
# ============================================================================
@lifecycle_router.post("/api/v1/reports/{report_id}/restore")
async def restore_report(
    report_id: str,
    account_id: str = Depends(get_current_account_id),
):
    valid_report_id = _validate_uuid(report_id, "report_id")
    now = datetime.now(timezone.utc)
    pool = get_pool()

    async with pool.acquire() as conn:
        chk = await conn.fetchrow(
            """
            SELECT r.report_id::text, p.deleted_at AS profile_deleted_at
            FROM reports r
            JOIN profiles p ON p.profile_id = r.profile_id
            WHERE r.report_id = $1::uuid
              AND r.account_id = $2::uuid
              AND r.deleted_at IS NOT NULL
              AND r.purge_after > $3
            """,
            valid_report_id,
            account_id,
            now,
        )
        if not chk:
            raise HTTPException(
                status_code=410,
                detail="Report not found or the 30-day restore window has expired.",
            )
        if chk["profile_deleted_at"] is not None:
            raise HTTPException(
                status_code=409,
                detail="Restore the parent profile first before restoring this report.",
            )

        try:
            await conn.execute(
                """
                UPDATE reports
                SET deleted_at = NULL,
                    purge_after = NULL,
                    deleted_with_profile = FALSE
                WHERE report_id = $1::uuid
                """,
                valid_report_id,
            )
        except asyncpg.UniqueViolationError:
            raise HTTPException(
                status_code=409,
                detail="Cannot restore: an active report already exists for this exact Source and Date.",
            )

    return {"status": "RESTORED", "report_id": valid_report_id}


# ============================================================================
# 5. INTERNAL DAILY PERMANENT PURGE (Triggered by Cloud Scheduler at 2:30 AM IST)
# ============================================================================
@lifecycle_router.post("/api/v1/internal/purge-expired")
async def permanent_purge_expired(
    x_purge_secret: str = Header(..., alias="X-Purge-Secret"),
):
    """
    Hard-deletes profiles/reports past their 30-day purge_after timestamp,
    removes their raw encrypted gs:// files from GCS, and purges expired ABDM HIU keys.
    """
    expected = settings.INTERNAL_PURGE_SECRET
    if not expected or not hmac.compare_digest(x_purge_secret, expected):
        raise HTTPException(status_code=403, detail="Unauthorized purge trigger.")

    now = datetime.now(timezone.utc)
    pool = get_pool()
    gcs = storage.Client()
    deleted_gcs = 0

    async with pool.acquire() as conn:
        # 1. Fetch gcs_uri of expired reports BEFORE hard-deleting rows
        exp_reports = await conn.fetch(
            "SELECT report_id::text, gcs_uri FROM reports WHERE purge_after <= $1",
            now,
        )

        # Delete only real gs:// objects (skips abdm:// and local:// URIs)
        for rec in exp_reports:
            uri = rec["gcs_uri"] or ""
            if uri.startswith("gs://"):
                bucket_name, blob_path = uri[5:].split("/", 1)
                try:
                    blob = gcs.bucket(bucket_name).blob(blob_path)
                    if blob.exists():
                        blob.delete()
                        deleted_gcs += 1
                except Exception:
                    # Continue purging DB rows even if object was already manually removed
                    pass

        # 2. Hard-delete expired database records inside a single transaction
        async with conn.transaction():
            rep_rows = await conn.fetch(
                "DELETE FROM reports WHERE purge_after <= $1 RETURNING report_id::text",
                now,
            )
            prof_rows = await conn.fetch(
                "DELETE FROM profiles WHERE purge_after <= $1 RETURNING profile_id",
                now,
            )
            # NHA ABDM Mandatory Data Erasure
            await conn.execute(
                "DELETE FROM abdm_hiu_keys WHERE data_erase_at <= $1",
                now,
            )
            await conn.execute(
                """
                UPDATE abdm_consent_requests
                SET status = 'EXPIRED', updated_at = $1
                WHERE data_erase_at <= $1
                  AND status NOT IN ('REVOKED', 'EXPIRED')
                """,
                now,
            )

    return {
        "purged_at": now.isoformat(),
        "hard_deleted_profiles": len(prof_rows),
        "hard_deleted_reports": len(rep_rows),
        "deleted_gcs_objects": deleted_gcs,
    }
    