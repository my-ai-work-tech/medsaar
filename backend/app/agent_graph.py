import json
import mimetypes
from datetime import date
from typing import List, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from app.config import settings

SUPPORTED_GEMINI_MIMES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/heic",
}


def resolve_supported_mime_type(
    raw_bytes: bytes,
    declared_mime: Optional[str],
    filename: str = "",
) -> str:
    """
    Auto-detects the true MIME type from file magic bytes (and filename fallback).
    Prevents Vertex AI 400 errors when curl.exe or mobile clients send 'application/octet-stream'.
    """
    head = raw_bytes[:16]
    if head.lstrip().startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        return "image/webp"

    cleaned = (declared_mime or "").split(";")[0].strip().lower()
    if cleaned in SUPPORTED_GEMINI_MIMES:
        return cleaned

    guessed, _ = mimetypes.guess_type(filename or "")
    if guessed and guessed.lower() in SUPPORTED_GEMINI_MIMES:
        return guessed.lower()

    raise ValueError(
        f"Unsupported or unreadable file type ('{declared_mime or 'unknown'}'). "
        "Please upload a valid PDF, JPG, PNG, or WEBP lab report."
    )


# Structured OCR Schema enforced on Gemini 3.5 Flash-Lite
class ExtractedRow(BaseModel):
    parameter_name: str
    value_numeric: float
    unit: str
    ref_low: Optional[float] = None
    ref_high: Optional[float] = None


class ExtractedLabReport(BaseModel):
    patient_name_raw: str = Field(..., description="Printed patient name; purged after matching")
    lab_name: str
    report_date_iso: str = Field(..., description="YYYY-MM-DD")
    observations: List[ExtractedRow]


class ReportAgentState(TypedDict):
    account_id: str
    file_bytes: Optional[bytes]
    mime_type: str
    filename: str
    account_profiles: List[dict]           # [{profile_id, full_name, gender}]
    extracted_patient_name: Optional[str]
    extracted_lab_name: str
    extracted_report_date: str
    extracted_observations: List[dict]
    match_confidence: float
    resolved_profile_id: Optional[str]


def _normalize_indian_name(name: str) -> str:
    prefixes = ("mr.", "mr ", "mrs.", "mrs ", "ms.", "ms ", "dr.", "dr ", "shri ", "smt.", "smt ")
    cleaned = " ".join((name or "").lower().replace(".", " ").split())
    for p in prefixes:
        p_norm = p.replace(".", "").strip()
        if cleaned.startswith(p_norm + " "):
            cleaned = cleaned[len(p_norm) + 1:].strip()
    return cleaned


def match_profile_fuzzy(extracted_name: str, profiles: List[dict], threshold: float = 75.0) -> dict:
    """
    Implements the >=75% fuzzy match confirmation rule:
    - 100% single match -> AUTO_MATCH
    - 75% <= score < 100% (or multiple >=75%) -> CONFIRM_REQUIRED
    - < 75% -> NO_MATCH (user picks existing or creates new profile)
    """
    norm_ext = _normalize_indian_name(extracted_name)
    scored = []
    for p in profiles:
        norm_p = _normalize_indian_name(p["full_name"])
        score = round(
            max(fuzz.token_sort_ratio(norm_ext, norm_p), fuzz.ratio(norm_ext, norm_p)),
            2,
        )
        scored.append({
            "profile_id": p["profile_id"],
            "display_name": p["full_name"],
            "similarity_score": score,
        })
    scored.sort(key=lambda x: x["similarity_score"], reverse=True)
    if not scored:
        return {"status": "NO_MATCH", "matched_profile_id": None, "best_score": 0.0, "candidates": []}

    eligible = [c for c in scored if c["similarity_score"] >= threshold]
    if scored[0]["similarity_score"] == 100.0 and len(eligible) == 1:
        return {
            "status": "AUTO_MATCH",
            "matched_profile_id": scored[0]["profile_id"],
            "best_score": 100.0,
            "candidates": eligible,
        }
    if len(eligible) >= 1:
        return {
            "status": "CONFIRM_REQUIRED",
            "matched_profile_id": None,
            "best_score": scored[0]["similarity_score"],
            "candidates": scored,
        }
    return {
        "status": "NO_MATCH",
        "matched_profile_id": None,
        "best_score": scored[0]["similarity_score"],
        "candidates": scored,
    }


def node_vision_ocr(state: ReportAgentState) -> dict:
    """Extracts structured biomarker rows using MOCK_TEST (offline) or Vertex AI Gemini 3.5 Flash-Lite."""
    if settings.OCR_MODE == "VERTEX_AI" and state.get("file_bytes"):
        from google import genai
        from google.genai import types

        raw_bytes = state["file_bytes"]
        mime = resolve_supported_mime_type(
            raw_bytes,
            state.get("mime_type"),
            state.get("filename", ""),
        )
        if mime == "application/pdf" and not raw_bytes.lstrip().startswith(b"%PDF-"):
            raise ValueError(
                "Invalid PDF file uploaded for live VERTEX_AI OCR (missing %PDF- header). "
                "Upload a real PDF/JPG/PNG lab report, or set OCR_MODE=MOCK_TEST for dummy files."
            )

        client = genai.Client(
            vertexai=True,
            project=settings.GCP_PROJECT_ID,
            location=settings.GEMINI_LOCATION,
        )
        prompt = (
            "Extract ONLY factual lab report values printed in this document. "
            "Do NOT diagnose diseases or suggest medicines. Convert dates to YYYY-MM-DD. "
            "If the report date is missing, use today's date in YYYY-MM-DD format."
        )
        response = client.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=[
                types.Part.from_bytes(data=raw_bytes, mime_type=mime),
                prompt,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ExtractedLabReport,
            ),
        )
        parsed = ExtractedLabReport(**json.loads(response.text))
        try:
            clean_date = date.fromisoformat(parsed.report_date_iso).isoformat()
        except ValueError:
            clean_date = date.today().isoformat()

        return {
            "file_bytes": None,  # Drop raw bytes from graph state immediately
            "extracted_patient_name": parsed.patient_name_raw,
            "extracted_lab_name": (parsed.lab_name or "Uploaded Lab Report")[:160],
            "extracted_report_date": clean_date,
            "extracted_observations": [o.model_dump() for o in parsed.observations],
        }

    # Default MOCK_TEST mode: simulates a local lab scan with a ~85% name variation to test HITL
    primary_name = (
        state["account_profiles"][0]["full_name"]
        if state["account_profiles"]
        else "Rajesh Kumar Sharma"
    )
    parts = primary_name.split()
    varied_name = (
        f"Mr. {parts[0]} {parts[1][0]}. {parts[-1]}"
        if len(parts) >= 3
        else f"Mr. {primary_name} K."
    )
    return {
        "file_bytes": None,
        "extracted_patient_name": varied_name,
        "extracted_lab_name": f"Local Diagnostics Scan ({state['filename']})"[:160],
        "extracted_report_date": date.today().isoformat(),
        "extracted_observations": [
            {"parameter_name": "HbA1c", "value_numeric": 7.1, "unit": "%"},
            {"parameter_name": "FBS", "value_numeric": 7.4, "unit": "mmol/L"},  # Auto-converts to mg/dL
            {"parameter_name": "LDL Cholesterol", "value_numeric": 138.0, "unit": "mg/dL"},
        ],
    }


def node_profile_resolution_gate(state: ReportAgentState) -> dict:
    """Checks 75% fuzzy name match. Pauses via LangGraph interrupt() for user confirmation."""
    match = match_profile_fuzzy(
        state.get("extracted_patient_name") or "",
        state["account_profiles"],
        threshold=75.0,
    )
    if match["status"] == "AUTO_MATCH":
        return {
            "resolved_profile_id": match["matched_profile_id"],
            "match_confidence": match["best_score"],
        }

    # PAUSE EXECUTION — returns confirmation payload to FastAPI -> Frontend
    user_decision = interrupt({
        "action_required": "CONFIRM_PROFILE_MAPPING",
        "reason": match["status"],
        "extracted_name_on_report": state.get("extracted_patient_name"),
        "best_similarity_score": match["best_score"],
        "suggested_profiles": match["candidates"],
    })
    confirmed_id = (
        user_decision.get("confirmed_profile_id")
        if isinstance(user_decision, dict)
        else str(user_decision)
    )
    return {
        "resolved_profile_id": confirmed_id,
        "match_confidence": match["best_score"],
    }


def node_wipe_pii_boundary(state: ReportAgentState) -> dict:
    """Explicit Zero-PII boundary: scrubs extracted name & profile names from agent state."""
    return {
        "extracted_patient_name": None,
        "account_profiles": [],
    }


def build_medsaar_agent():
    builder = StateGraph(ReportAgentState)
    builder.add_node("vision_ocr", node_vision_ocr)
    builder.add_node("profile_gate", node_profile_resolution_gate)
    builder.add_node("wipe_pii", node_wipe_pii_boundary)

    builder.set_entry_point("vision_ocr")
    builder.add_edge("vision_ocr", "profile_gate")
    builder.add_edge("profile_gate", "wipe_pii")
    builder.add_edge("wipe_pii", END)

    # Note: Swap MemorySaver() with AsyncPostgresSaver in Stage 3 Production
    return builder.compile(checkpointer=MemorySaver())


medsaar_agent = build_medsaar_agent()
