import base64
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import settings


def get_abdm_base_urls() -> Dict[str, str]:
    if settings.ABDM_MODE == "LIVE":
        return {
            "hiecm": "https://apis.abdm.gov.in/api/hiecm",
            "abha": "https://abha.abdm.gov.in/api/abha/v3",
            "cm_id": "abdm",
        }
    return {
        "hiecm": "https://dev.abdm.gov.in/api/hiecm",
        "abha": "https://abhasbx.abdm.gov.in/abha/api/v3",
        "cm_id": "sbx",
    }


async def fetch_abdm_v3_token() -> str:
    urls = get_abdm_base_urls()
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            f"{urls['hiecm']}/gateway/v3/sessions",
            headers={
                "REQUEST-ID": str(uuid.uuid4()),
                "TIMESTAMP": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "X-CM-ID": urls["cm_id"],
            },
            json={
                "clientId": settings.ABDM_CLIENT_ID,
                "clientSecret": settings.ABDM_CLIENT_SECRET,
                "grantType": "client_credentials",
            },
        )
        resp.raise_for_status()
        return resp.json()["accessToken"]


def generate_fidelius_keypair() -> Dict[str, str]:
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
        "public_key_b64": base64.b64encode(pub_der).decode(),
        "private_key_raw": priv_raw,
        "nonce_raw": nonce,
        "nonce_b64": base64.b64encode(nonce).decode(),
    }


def decrypt_fidelius_entry(
    encrypted_b64: str,
    hiu_private_raw: bytes,
    hiu_nonce: bytes,
    hip_public_b64: str,
    hip_nonce_b64: str,
) -> Dict[str, Any]:
    """
    Decrypts an ABDM Fidelius-encrypted FHIR R4 bundle:
      1. X25519 ECDH shared secret
      2. XOR(hiu_nonce, hip_nonce) -> salt = first 20 bytes, iv = last 12 bytes
      3. HKDF-SHA256 -> 32-byte AES key
      4. AES-256-GCM decrypt -> FHIR JSON
    """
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


async def init_abdm_v3_consent(abha_address: str, lookback_days: int = 90) -> Dict[str, Any]:
    """
    Initiates an ABDM V3 HIU Consent Request for DiagnosticReport artifacts.
    IMPORTANT V3 RULES:
      - Omit 'hip' completely to query all facilities ('hip': null is rejected).
      - 'dateRange.to' must NOT be in the future.
    """
    urls = get_abdm_base_urls()
    token = await fetch_abdm_v3_token()
    now = datetime.now(timezone.utc)
    req_id = str(uuid.uuid4())
    from_iso = (now - timedelta(days=lookback_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    to_iso = (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    erase_iso = (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    payload = {
        "consent": {
            "purpose": {"text": "Care Management", "code": "CAREMGT"},
            "patient": {"id": abha_address},
            "hiu": {"id": settings.ABDM_HIU_ID},
            "requester": {
                "name": "MedSaar Clinical Vault",
                "identifier": {"type": "REGNO", "value": settings.ABDM_HIU_ID, "system": "https://www.mciindia.org"},
            },
            "hiTypes": ["DiagnosticReport"],
            "permission": {
                "accessMode": "VIEW",
                "dateRange": {"from": from_iso, "to": to_iso},
                "dataEraseAt": erase_iso,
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
                "X-HIU-ID": settings.ABDM_HIU_ID,
            },
            json=payload,
        )
        resp.raise_for_status()
        return {
            "consent_request_id": req_id,
            "date_range_from": from_iso,
            "date_range_to": to_iso,
            "data_erase_at": erase_iso,
            "http_status": resp.status_code,
        }


def extract_observations_from_fhir_bundle(fhir_bundle: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extracts numeric Observation resources from a decrypted HL7 FHIR R4 Bundle."""
    observations = []
    for entry in fhir_bundle.get("entry", []):
        res = entry.get("resource", {})
        if res.get("resourceType") != "Observation":
            continue
        vq = res.get("valueQuantity")
        if not vq or vq.get("value") is None:
            continue
        coding = (res.get("code", {}).get("coding") or [{}])[0]
        ref_range = (res.get("referenceRange") or [{}])[0]
        observations.append(
            {
                "loinc_code": coding.get("code"),
                "parameter": res.get("code", {}).get("text") or coding.get("display", "Unknown"),
                "value": float(vq["value"]),
                "unit": vq.get("unit") or vq.get("code") or "",
                "ref_low": ref_range.get("low", {}).get("value"),
                "ref_high": ref_range.get("high", {}).get("value"),
            }
        )
    return observations