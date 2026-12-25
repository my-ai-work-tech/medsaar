import re
from datetime import date
from typing import List, Dict, Any, Tuple
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def normalize_source_name(source_type: str, lab_name: str | None) -> str:
    raw = (lab_name or "").strip() or source_type
    return re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()


def clean_loinc_code(code: str | None) -> str | None:
    if not code:
        return None
    val = code.strip()
    if val.upper() in {"", "UNMAPPED", "UNKNOWN", "N/A", "NONE"}:
        return None
    return val


async def upsert_deduplicated_report(
    db: AsyncSession,
    *,
    account_id: str,
    profile_id: str,
    source_type: str,
    lab_name: str | None,
    report_date: date,
    s3_encrypted_uri: str,
    observations: List[Dict[str, Any]],
) -> Tuple[str, bool, int, int]:
    """
    Deduplicates reports based on (profile_id, source_type, normalized_source_name, report_date).
    Returns: (report_id, was_deduplicated, inserted_obs_count, updated_obs_count)
    """
    norm_source = normalize_source_name(source_type, lab_name)

    existing = await db.execute(
        text(
            """
            SELECT report_id FROM reports
            WHERE profile_id = :pid
              AND source_type = :stype
              AND source_name_norm = :snorm
              AND report_date = :rdate
              AND deleted_at IS NULL
            LIMIT 1
            """
        ),
        {"pid": profile_id, "stype": source_type, "snorm": norm_source, "rdate": report_date},
    )
    row = existing.first()

    if row:
        report_id = str(row.report_id)
        was_deduplicated = True
    else:
        ins = await db.execute(
            text(
                """
                INSERT INTO reports (
                    account_id, profile_id, source_type, lab_name,
                    report_date, s3_encrypted_uri, status
                )
                VALUES (:aid, :pid, :stype, :lname, :rdate, :uri, 'COMPLETED')
                RETURNING report_id
                """
            ),
            {
                "aid": account_id,
                "pid": profile_id,
                "stype": source_type,
                "lname": lab_name or source_type,
                "rdate": report_date,
                "uri": s3_encrypted_uri,
            },
        )
        report_id = str(ins.scalar_one())
        was_deduplicated = False

    inserted = 0
    updated = 0
    for obs in observations:
        res = await db.execute(
            text(
                """
                INSERT INTO lab_observations (
                    report_id, profile_id, loinc_code, parameter_name,
                    value_numeric, unit, ref_low, ref_high, flag, observed_at
                )
                VALUES (
                    :rid, :pid, :loinc, :pname, :val, :unit,
                    :rlow, :rhigh, :flag, :odate
                )
                ON CONFLICT (report_id, param_norm, observed_at) DO UPDATE
                SET value_numeric = EXCLUDED.value_numeric,
                    unit = EXCLUDED.unit,
                    ref_low = EXCLUDED.ref_low,
                    ref_high = EXCLUDED.ref_high,
                    flag = EXCLUDED.flag
                RETURNING (xmax = 0) AS is_insert
                """
            ),
            {
                "rid": report_id,
                "pid": profile_id,
                "loinc": clean_loinc_code(obs.get("loinc_code")),
                "pname": obs["parameter"],
                "val": float(obs["value"]),
                "unit": obs["unit"],
                "rlow": obs.get("ref_low"),
                "rhigh": obs.get("ref_high"),
                "flag": obs.get("flag", "NORMAL"),
                "odate": report_date,
            },
        )
        if res.scalar_one():
            inserted += 1
        else:
            updated += 1

    await db.commit()
    return report_id, was_deduplicated, inserted, updated
