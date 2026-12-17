from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Query, Request
from sqlalchemy import or_, select

from ..config import settings
from ..deps import CurrentUser, DbSession, Purpose, authorized_patient_ids, ensure_patient_access, audit
from ..errors import AppError
from ..models import Encounter, Patient
from ..serializers import patient_summary, patients_summaries

router = APIRouter(prefix="/patients", tags=["患者与就诊"])


@router.get("")
def list_patients(
    db: DbSession, user: CurrentUser, purpose: Purpose, request: Request,
    q: str = Query(default="", max_length=120), limit: int = Query(default=100, ge=1, le=500),
    dataset: Literal["all", "mimic", "synthetic"] = "all",
):
    query = select(Patient)
    allowed = authorized_patient_ids(db, user, purpose)
    if allowed is not None:
        if not allowed:
            return {"items": [], "total": 0}
        query = query.where(Patient.patient_id.in_(allowed))
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.where(or_(
            Patient.display_label.ilike(term), Patient.patient_id.ilike(term),
            Patient.source_subject_id.ilike(term), Patient.primary_diagnosis.ilike(term),
        ))
    if dataset == "mimic":
        query = query.where(Patient.is_synthetic.is_(False))
    elif dataset == "synthetic":
        query = query.where(Patient.is_synthetic.is_(True))
    rows = list(db.scalars(query.order_by(Patient.is_synthetic.desc(), Patient.patient_id).limit(limit)))
    items = patients_summaries(db, rows)
    audit(db, request, user, "patient.search", patient_id=None, purpose=purpose,
          resource_type="patient", result_count=len(items), details={"q": q[:80]})
    db.commit()
    return {"items": items, "total": len(items), "policy_version": settings.policy_version}


@router.get("/{patient_id}")
def get_patient(db: DbSession, user: CurrentUser, purpose: Purpose, patient_id: str):
    ensure_patient_access(db, user, purpose, patient_id)
    row = db.scalar(select(Patient).where(Patient.patient_id == patient_id))
    if not row:
        raise AppError(404, "RESOURCE_HIDDEN", "当前访问范围内不存在该患者")
    summary = patient_summary(db, row)
    return {"patient": summary, "encounters": summary["encounters"], "policy_version": settings.policy_version}


@router.get("/{patient_id}/encounters")
def list_encounters(db: DbSession, user: CurrentUser, purpose: Purpose, patient_id: str):
    ensure_patient_access(db, user, purpose, patient_id)
    rows = db.scalars(select(Encounter).where(Encounter.patient_id == patient_id).order_by(Encounter.admittime)).all()
    return {"items": [{"encounter_id": row.encounter_id, "admittime": row.admittime,
                       "dischtime": row.dischtime, "admission_type": row.admission_type} for row in rows]}
