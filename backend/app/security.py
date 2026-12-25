import hashlib
import hmac
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Dict

import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

MANDATORY_DISCLAIMER = (
    "AI-GENERATED ANALYTICAL REPORT (MedSaar AI): This report is generated strictly "
    "for longitudinal record tracking and informational visibility. It does NOT provide "
    "any disease diagnosis or medication/dosage recommendation. All values, out-of-range "
    "flags, and specialist suggestions MUST be validated with a verified medical practitioner."
)

FORBIDDEN_CLINICAL_PATTERNS = [
    r"\byou have\b\s+\w+",
    r"\bdiagnosed with\b",
    r"\bdiagnosis:\b",
    r"\bstart taking\b",
    r"\bprescribe\b",
    r"\bdosage\b",
    r"\btake\s+\d+\s*(mg|mcg|ml|tablet|capsule)",
    r"\b(metformin|atorvastatin|levothyroxine|amlodipine|insulin)\b",
]

bearer_scheme = HTTPBearer()


def hash_phone(mobile_number: str) -> str:
    """Keyed HMAC-SHA256 hash so mobile numbers are searchable without plaintext storage."""
    normalized = mobile_number.strip()
    return hmac.new(
        settings.HMAC_SECRET.encode("utf-8"),
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.strip().encode("utf-8")).hexdigest()


def _get_aes_key() -> bytes:
    key = bytes.fromhex(settings.AES_FALLBACK_KEY_HEX)
    if len(key) != 32:
        raise ValueError("AES_FALLBACK_KEY_HEX must be exactly 64 hex characters (32 bytes).")
    return key


def encrypt_pii(plaintext: str) -> bytes:
    """Encrypts PII strings with AES-256-GCM (random 96-bit nonce prepended)."""
    if not plaintext:
        return b""
    aesgcm = AESGCM(_get_aes_key())
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return nonce + ciphertext


def decrypt_pii(blob: bytes | None) -> str:
    """Decrypts AES-256-GCM ciphertext back to UTF-8 string in memory only."""
    if not blob:
        return ""
    aesgcm = AESGCM(_get_aes_key())
    nonce, ciphertext = blob[:12], blob[12:]
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")


def create_access_token(account_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": account_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_EXPIRY_MINUTES)).timestamp()),
        "iss": "medsaar-ai",
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")


def get_current_account_id(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> str:
    try:
        payload = jwt.decode(
            creds.credentials,
            settings.JWT_SECRET,
            algorithms=["HS256"],
            issuer="medsaar-ai",
        )
        return str(payload["sub"])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired access token.")


def verify_non_diagnostic_guardrails(text: str) -> Dict[str, bool]:
    """Hard safety verifier ensuring zero disease diagnoses or drug suggestions."""
    for pattern in FORBIDDEN_CLINICAL_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            raise ValueError(
                f"Clinical Guardrail Violation: Output matched prohibited pattern '{pattern}'."
            )
    return {"passed": True, "non_diagnostic": True, "rx_free": True}
	