from collections import defaultdict
from typing import Dict, List

from app.security import MANDATORY_DISCLAIMER, verify_non_diagnostic_guardrails

# Canonical LOINC + Unit Conversion + Deterministic Specialist Router
LOINC_REGISTRY: Dict[str, dict] = {
    "4548-4": {
        "canonical_name": "HbA1c (Glycated Hemoglobin)",
        "canonical_unit": "%",
        "ref_low": 4.0,
        "ref_high": 5.6,
        "specialist": "Endocrinologist or Diabetologist",
        "synonyms": {"hba1c", "glycated hemoglobin", "glycosylated hb", "a1c"},
        "converters": {
            "%": lambda v: round(v, 2),
            "mmol/mol": lambda v: round(v * 0.09148 + 2.152, 2),
        },
    },
    "1558-6": {
        "canonical_name": "Fasting Blood Glucose",
        "canonical_unit": "mg/dL",
        "ref_low": 70.0,
        "ref_high": 99.0,
        "specialist": "Endocrinologist or General Physician",
        "synonyms": {"fbs", "fasting blood glucose", "fasting glucose", "glucose fasting"},
        "converters": {
            "mg/dl": lambda v: round(v, 1),
            "mmol/l": lambda v: round(v * 18.0182, 1),
        },
    },
    "2089-1": {
        "canonical_name": "LDL Cholesterol",
        "canonical_unit": "mg/dL",
        "ref_low": 0.0,
        "ref_high": 100.0,
        "specialist": "Cardiologist or General Physician",
        "synonyms": {"ldl", "ldl cholesterol", "ldl-c", "low density lipoprotein"},
        "converters": {
            "mg/dl": lambda v: round(v, 1),
            "mmol/l": lambda v: round(v * 38.67, 1),
        },
    },
    "3016-3": {
        "canonical_name": "TSH (Thyroid Stimulating Hormone)",
        "canonical_unit": "uIU/mL",
        "ref_low": 0.4,
        "ref_high": 4.5,
        "specialist": "Endocrinologist",
        "synonyms": {"tsh", "thyroid stimulating hormone", "s. tsh"},
        "converters": {
            "uiu/ml": lambda v: round(v, 2),
            "µiu/ml": lambda v: round(v, 2),
            "miu/l": lambda v: round(v, 2),
        },
    },
    "2160-0": {
        "canonical_name": "Serum Creatinine",
        "canonical_unit": "mg/dL",
        "ref_low": 0.6,
        "ref_high": 1.2,
        "specialist": "Nephrologist",
        "synonyms": {"creatinine", "serum creatinine", "s. creatinine"},
        "converters": {
            "mg/dl": lambda v: round(v, 2),
            "umol/l": lambda v: round(v / 88.4, 2),
            "µmol/l": lambda v: round(v / 88.4, 2),
        },
    },
    "718-7": {
        "canonical_name": "Hemoglobin (Hb)",
        "canonical_unit": "g/dL",
        "ref_low": 12.0,
        "ref_high": 16.5,
        "specialist": "Hematologist or General Physician",
        "synonyms": {"hemoglobin", "hb", "haemoglobin", "hgb"},
        "converters": {
            "g/dl": lambda v: round(v, 1),
            "gm/dl": lambda v: round(v, 1),
            "g/l": lambda v: round(v / 10.0, 1),
        },
    },
    "1989-3": {
        "canonical_name": "Vitamin D (25-OH)",
        "canonical_unit": "ng/mL",
        "ref_low": 30.0,
        "ref_high": 100.0,
        "specialist": "General Physician or Orthopedist",
        "synonyms": {"vitamin d", "25-oh vitamin d", "vit d", "vitamin d total"},
        "converters": {
            "ng/ml": lambda v: round(v, 1),
            "nmol/l": lambda v: round(v / 2.496, 1),
        },
    },
    "1742-6": {
        "canonical_name": "SGPT (ALT)",
        "canonical_unit": "U/L",
        "ref_low": 7.0,
        "ref_high": 45.0,
        "specialist": "Gastroenterologist / Hepatologist",
        "synonyms": {"sgpt", "alt", "sgpt (alt)", "alanine transaminase"},
        "converters": {
            "u/l": lambda v: round(v, 1),
            "iu/l": lambda v: round(v, 1),
        },
    },
}


def evaluate_flag(value: float, ref_low: float | None, ref_high: float | None) -> str:
    if ref_low is not None and value < ref_low:
        return "LOW"
    if ref_high is not None and value > ref_high:
        return "HIGH"
    return "NORMAL"


def standardize_observation(raw: dict, gender: str = "male") -> dict:
    """Maps synonym to LOINC, converts units, and applies sex-adjusted reference ranges."""
    name_key = str(raw.get("parameter_name", "")).strip().lower()
    unit_key = str(raw.get("unit", "")).strip().lower()
    orig_val = float(raw["value_numeric"])

    matched_loinc = None
    matched_spec = None
    for code, spec in LOINC_REGISTRY.items():
        if name_key in spec["synonyms"] or any(s in name_key for s in spec["synonyms"]):
            matched_loinc = code
            matched_spec = spec
            break

    if not matched_spec:
        ref_low = raw.get("ref_low")
        ref_high = raw.get("ref_high")
        return {
            "loinc_code": "UNMAPPED",
            "parameter_name": raw["parameter_name"],
            "value_numeric": orig_val,
            "unit": raw.get("unit", ""),
            "original_value": orig_val,
            "original_unit": raw.get("unit", ""),
            "ref_low": ref_low,
            "ref_high": ref_high,
            "flag": evaluate_flag(orig_val, ref_low, ref_high),
            "observed_at": raw["observed_at"],
        }

    conv_fn = matched_spec["converters"].get(unit_key, lambda v: v)
    norm_val = float(conv_fn(orig_val))

    ref_low = matched_spec["ref_low"]
    ref_high = matched_spec["ref_high"]
    if matched_loinc == "718-7":  # Hemoglobin sex-adjusted bounds
        ref_low, ref_high = (12.0, 15.5) if gender == "female" else (13.5, 17.5)
    elif matched_loinc == "2160-0":  # Creatinine sex-adjusted bounds
        ref_low, ref_high = (0.5, 1.1) if gender == "female" else (0.7, 1.3)

    return {
        "loinc_code": matched_loinc,
        "parameter_name": matched_spec["canonical_name"],
        "value_numeric": norm_val,
        "unit": matched_spec["canonical_unit"],
        "original_value": orig_val,
        "original_unit": raw.get("unit", matched_spec["canonical_unit"]),
        "ref_low": ref_low,
        "ref_high": ref_high,
        "flag": evaluate_flag(norm_val, ref_low, ref_high),
        "observed_at": raw["observed_at"],
    }


def compute_longitudinal_report(rows: List[dict]) -> dict:
    """
    Input rows MUST be de-identified (zero PII).
    Computes chronological trends, highlights out-of-range markers, detects persistent
    abnormalities (>=2 consecutive out-of-range), routes to specialists, and validates guardrails.
    """
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["parameter_name"]].append(r)

    parameter_trends = []
    persistent_alerts = []
    suggested_specialists = set()
    narrative_lines = []

    for param_name, records in sorted(grouped.items()):
        records.sort(key=lambda x: str(x["observed_at"]))
        consecutive_oor = 0
        history = []

        for rec in records:
            flag = rec["flag"]
            consecutive_oor = consecutive_oor + 1 if flag != "NORMAL" else 0
            history.append({
                "date": str(rec["observed_at"]),
                "value": rec["value_numeric"],
                "unit": rec["unit"],
                "ref_range": f"{rec['ref_low']} - {rec['ref_high']}",
                "flag": flag,
                "is_highlighted": flag != "NORMAL",
                "lab_name": rec.get("lab_name", "Lab"),
                "source_type": rec.get("source_type", "SCAN_UPLOAD"),
            })

        latest = history[-1]
        direction = "BASELINE"
        if len(history) >= 2:
            delta = round(history[-1]["value"] - history[-2]["value"], 2)
            direction = "INCREASING" if delta > 0 else ("DECREASING" if delta < 0 else "STABLE")

        is_persistent = consecutive_oor >= 2
        loinc_code = records[-1].get("loinc_code", "UNMAPPED")
        specialist = LOINC_REGISTRY.get(loinc_code, {}).get("specialist", "General Physician")

        parameter_trends.append({
            "parameter": param_name,
            "loinc_code": loinc_code,
            "latest_value": latest["value"],
            "unit": latest["unit"],
            "latest_flag": latest["flag"],
            "trend_direction": direction,
            "consecutive_out_of_range": consecutive_oor,
            "is_persistently_out_of_range": is_persistent,
            "history": history,
        })

        narrative_lines.append(
            f"- {param_name}: latest {latest['value']} {latest['unit']} ({latest['flag']}) | Trend: {direction}."
        )

        if is_persistent:
            suggested_specialists.add(specialist)
            note = (
                f"{param_name} has remained {latest['flag']} across {consecutive_oor} "
                f"consecutive reports (latest: {latest['value']} {latest['unit']} vs allowable "
                f"range {latest['ref_range']}). Consider scheduling a review with a {specialist}."
            )
            persistent_alerts.append({
                "parameter": param_name,
                "consecutive_count": consecutive_oor,
                "latest_flag": latest["flag"],
                "recommended_specialist": specialist,
                "note": note,
            })
            narrative_lines.append(f"  * Consultation Suggested: {note}")

    summary_text = "\n".join(narrative_lines) if narrative_lines else "No lab observations recorded yet."
    guardrail_status = verify_non_diagnostic_guardrails(summary_text)

    return {
        "disclaimer": MANDATORY_DISCLAIMER,
        "guardrail_verification": guardrail_status,
        "total_parameters_tracked": len(parameter_trends),
        "persistent_out_of_range_alerts": persistent_alerts,
        "suggested_doctors_to_consult": sorted(suggested_specialists),
        "parameters": parameter_trends,
        "summary_text": f"{summary_text}\n\n---\n{MANDATORY_DISCLAIMER}",
    }
	