import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import asyncpg
import httpx
from fastapi import HTTPException

from app.config import settings
from app.security import hash_otp, hash_phone

logger = logging.getLogger("medsaar.otp")


async def check_rate_limit(
    conn: asyncpg.Connection,
    bucket_key: str,
    max_hits: int = 5,
    window_minutes: int = 15,
) -> None:
    """Atomic PostgreSQL 18 sliding-window rate limiter (replaces Redis INCR/EXPIRE)."""
    new_window_end = datetime.now(timezone.utc) + timedelta(minutes=window_minutes)
    row = await conn.fetchrow(
        """
        INSERT INTO api_rate_limits (bucket_key, hit_count, window_end)
        VALUES ($1, 1, $2)
        ON CONFLICT (bucket_key) DO UPDATE
        SET
            hit_count  = CASE
                             WHEN api_rate_limits.window_end <= NOW() THEN 1
                             ELSE api_rate_limits.hit_count + 1
                         END,
            window_end = CASE
                             WHEN api_rate_limits.window_end <= NOW() THEN EXCLUDED.window_end
                             ELSE api_rate_limits.window_end
                         END
        RETURNING hit_count;
        """,
        bucket_key,
        new_window_end,
    )
    if row["hit_count"] > max_hits:
        raise HTTPException(
            status_code=429,
            detail="Too many OTP requests. Please wait 15 minutes and try again.",
        )


async def issue_otp(conn: asyncpg.Connection, mobile_number: str) -> Optional[str]:
    """
    Generates a 6-digit OTP and stores its SHA-256 hash in PostgreSQL 18 (5-min expiry).
    - In SIMPLE_TEST mode: logs and returns the OTP directly (zero TRAI DLT setup).
    - In MSG91_DLT mode: dispatches SMS via MSG91 and returns None.
    """
    p_hash = hash_phone(mobile_number)
    await check_rate_limit(conn, f"otp_req:{p_hash}", max_hits=10 if settings.OTP_MODE == "SIMPLE_TEST" else 3)

    otp = f"{secrets.randbelow(900000) + 100000}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    await conn.execute(
        """
        INSERT INTO otp_verifications (phone_hash, otp_hash, attempts, expires_at)
        VALUES ($1, $2, 0, $3)
        ON CONFLICT (phone_hash) DO UPDATE
        SET otp_hash = EXCLUDED.otp_hash,
            attempts = 0,
            expires_at = EXCLUDED.expires_at,
            created_at = NOW();
        """,
        p_hash,
        hash_otp(otp),
        expires_at,
    )

    if settings.OTP_MODE == "SIMPLE_TEST":
        logger.warning("[SIMPLE_TEST OTP] Mobile hash %s... -> OTP: %s", p_hash[:10], otp)
        return otp

    if settings.OTP_MODE == "MSG91_DLT":
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://control.msg91.com/api/v5/otp",
                headers={"authkey": settings.MSG91_AUTH_KEY, "Content-Type": "application/json"},
                json={
                    "template_id": settings.MSG91_DLT_TEMPLATE_ID,
                    "mobile": mobile_number.lstrip("+"),
                    "otp": otp,
                },
            )
            resp.raise_for_status()
        return None

    raise HTTPException(status_code=500, detail=f"Unsupported OTP_MODE: {settings.OTP_MODE}")


async def verify_stored_otp(conn: asyncpg.Connection, mobile_number: str, submitted_otp: str) -> str:
    """Validates OTP hash against PostgreSQL 18, enforces max 5 attempts, returns phone_hash."""
    p_hash = hash_phone(mobile_number)
    row = await conn.fetchrow(
        """
        SELECT otp_hash, attempts, expires_at
        FROM otp_verifications
        WHERE phone_hash = $1 AND expires_at > NOW();
        """,
        p_hash,
    )
    if not row:
        raise HTTPException(status_code=400, detail="OTP expired or not requested.")
    if row["attempts"] >= 5:
        raise HTTPException(status_code=429, detail="Maximum OTP attempts exceeded. Request a new OTP.")

    expected_hash = row["otp_hash"]
    if not hmac.compare_digest(expected_hash, hash_otp(submitted_otp)):
        await conn.execute(
            "UPDATE otp_verifications SET attempts = attempts + 1 WHERE phone_hash = $1;",
            p_hash,
        )
        raise HTTPException(status_code=400, detail="Invalid OTP.")

    # Single-use OTP: delete immediately upon verification
    await conn.execute("DELETE FROM otp_verifications WHERE phone_hash = $1;", p_hash)
    return p_hash
	