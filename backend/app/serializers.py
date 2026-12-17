from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Encounter, Event, Evidence, Patient


def iso(value) -> str | None:
    return value.isoformat(timespec="minutes") if value else None


def encounter_dto(row: Encounter) -> dict[str, Any]:
    return {
        "encounter_id": row.encounter_id,
        "source_hadm_id": row.source_hadm_id,
        "admittime": iso(row.admittime),
        "dischtime": iso(row.dischtime),
        "deathtime": iso(row.deathtime),
        "admission_type": row.admission_type,
        "admission_location": row.admission_location,
        "discharge_location": row.discharge_location,
        "insurance": row.insurance,
        "language": row.language,
        "marital_status": row.marital_status,
        "race": row.race,
        "hospital_expire_flag": row.hospital_expire_flag,
        "stay_count": row.stay_count,
    }


def event_value_label(row: Event) -> str | None:
    if row.value_num is not None:
        raw = f"{row.value_num:g}"
        if row.value_unit:
            raw += f" {row.value_unit}"
        if row.normalized_value is not None and row.normalized_unit and row.normalized_unit != row.value_unit:
            raw += f"（{row.normalized_value:.2f} {row.normalized_unit}）"
        return raw
    if row.value_text:
        return row.value_text
    return row.details.get("dose") if row.details else None


def event_dto(row: Event) -> dict[str, Any]:
    return {
        "event_id": row.event_id,
        "patient_id": row.patient_id,
        "encounter_id": row.encounter_id,
        "stay_id": row.stay_id,
        "event_type": row.event_type,
        "event_time": iso(row.event_time),
        "end_time": iso(row.end_time),
        "time_precision": row.time_precision,
        "display_name": row.display_name,
        "concept_id": row.concept_id,
        "value_label": event_value_label(row),
        "value_num": row.value_num,
        "value_text": row.value_text,
        "value_unit": row.value_unit,
        "normalized_value": row.normalized_value,
        "normalized_unit": row.normalized_unit,
        "ref_low": row.ref_low,
        "ref_high": row.ref_high,
        "flag": row.flag,
        "status": row.status,
        "assertion": row.assertion,
        "evidence_ref": row.evidence_ref,
        "source_table": row.source_table,
        "source_id": row.source_id,
        "review_status": row.review_status,
        "details": row.details or {},
    }


def evidence_dto(row: Evidence) -> dict[str, Any]:
    return {
        "evidence_id": row.evidence_id,
        "patient_id": row.patient_id,
        "encounter_id": row.encounter_id,
        "event_id": row.event_id,
        "source_table": row.source_table,
        "source_id": row.source_id,
        "source_version": row.source_version,
        "record_time": iso(row.record_time),
        "title": row.title,
        "excerpt": row.excerpt,
        "locator": row.locator or {},
        "content_hash": row.content_hash,
    }


def patient_summary(db: Session, row: Patient, *, encounters: list[Encounter] | None = None,
                    event_counts: dict[str, int] | None = None,
                    latest_event_time=None) -> dict[str, Any]:
    if encounters is None:
        encounters = list(db.scalars(
            select(Encounter).where(Encounter.patient_id == row.patient_id).order_by(Encounter.admittime.desc())
        ))
    if event_counts is None:
        grouped = db.execute(
            select(Event.event_type, func.count(Event.id)).where(Event.patient_id == row.patient_id).group_by(Event.event_type)
        ).all()
        event_counts = {kind: count for kind, count in grouped}
    if latest_event_time is None:
        latest_event_time = db.scalar(select(func.max(Event.event_time)).where(Event.patient_id == row.patient_id))
    return {
        "patient_id": row.patient_id,
        "source_subject_id": row.source_subject_id,
        "display_label": row.display_label,
        "gender": row.gender,
        "age": row.anchor_age,
        "anchor_year": row.anchor_year,
        "anchor_year_group": row.anchor_year_group,
        "dod": iso(row.dod),
        "primary_diagnosis": row.primary_diagnosis,
        "dataset": row.dataset,
        "is_synthetic": row.is_synthetic,
        "encounter_count": len(encounters),
        "event_count": sum(event_counts.values()),
        "event_counts": event_counts,
        "latest_event_time": iso(latest_event_time),
        "encounters": [encounter_dto(item) for item in encounters],
    }


def patients_summaries(db: Session, rows: list[Patient]) -> list[dict[str, Any]]:
    if not rows:
        return []
    ids = [row.patient_id for row in rows]
    encounters = defaultdict(list)
    for item in db.scalars(select(Encounter).where(Encounter.patient_id.in_(ids)).order_by(Encounter.admittime.desc())):
        encounters[item.patient_id].append(item)
    counts = defaultdict(dict)
    for pid, kind, count in db.execute(
        select(Event.patient_id, Event.event_type, func.count(Event.id))
        .where(Event.patient_id.in_(ids)).group_by(Event.patient_id, Event.event_type)
    ):
        counts[pid][kind] = count
    latest = dict(db.execute(
        select(Event.patient_id, func.max(Event.event_time)).where(Event.patient_id.in_(ids)).group_by(Event.patient_id)
    ).all())
    result = []
    for row in rows:
        all_encounters = encounters[row.patient_id]
        summary = patient_summary(
            db, row, encounters=all_encounters, event_counts=counts[row.patient_id],
            latest_event_time=latest.get(row.patient_id),
        )
        # Keep search/dashboard payloads small; patient detail returns all encounters.
        summary["encounters"] = [encounter_dto(item) for item in all_encounters[:3]]
        result.append(summary)
    return result
