from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from ..cache import cache_mode
from ..config import settings
from ..deps import CurrentUser, DbSession, Purpose, authorized_patient_ids, ensure_patient_access, audit, validate_purpose  # noqa: F401
from ..errors import AppError
from ..models import (
    AuditEvent, Claim, CohortMember, CohortSnapshot, Encounter, Event, Evidence,
    ExportRecord, Patient, QueryTask,
)
from ..schemas import ExportRequest
from ..serializers import event_dto

router = APIRouter(tags=["总览、导出与审计"])


@router.get("/dashboard")
def dashboard(db: DbSession, user: CurrentUser, purpose: Purpose, request: Request):
    allowed = authorized_patient_ids(db, user, purpose)
    patient_query = select(Patient)
    event_query = select(Event)
    evidence_query = select(Evidence)
    claim_query = select(Claim)
    if allowed is not None:
        if not allowed:
            return {"stats": {"patient_count": 0, "encounter_count": 0, "event_count": 0,
                              "evidence_count": 0, "pending_reviews": 0, "cohort_count": 0},
                    "dataset": {}, "diagnosis_distribution": [], "event_distribution": [],
                    "recent_audits": [], "quick_patients": []}
        patient_query = patient_query.where(Patient.patient_id.in_(allowed))
        event_query = event_query.where(Event.patient_id.in_(allowed))
        evidence_query = evidence_query.where(Evidence.patient_id.in_(allowed))
        claim_query = claim_query.where(Claim.patient_id.in_(allowed))
    patient_count = db.scalar(select(func.count()).select_from(patient_query.subquery())) or 0
    event_count = db.scalar(select(func.count()).select_from(event_query.subquery())) or 0
    evidence_count = db.scalar(select(func.count()).select_from(evidence_query.subquery())) or 0
    encounter_count = db.scalar(select(func.count(Encounter.id)).where(
        Encounter.patient_id.in_(allowed) if allowed is not None else True)) or 0
    pending = db.scalar(select(func.count()).select_from(
        claim_query.where(Claim.status.in_(["pending", "changes_requested"])).subquery())) or 0
    cohort_count = db.scalar(select(func.count(CohortSnapshot.id))) or 0

    event_rows = db.execute(event_query.with_only_columns(Event.event_type, func.count(Event.id))
                            .group_by(Event.event_type).order_by(func.count(Event.id).desc())).all()
    event_labels = {"lab": "检验", "vital": "监护", "diagnosis": "诊断", "medication": "用药",
                    "procedure": "操作", "note": "病程", "intake_output": "出入量", "encounter": "就诊"}
    diagnosis_rows = db.execute(
        select(Patient.primary_diagnosis, func.count(Patient.id)).where(
            Patient.patient_id.in_(allowed) if allowed is not None else True,
            Patient.primary_diagnosis.is_not(None)
        ).group_by(Patient.primary_diagnosis).order_by(func.count(Patient.id).desc()).limit(8)
    ).all()
    audit_query = select(AuditEvent).order_by(AuditEvent.occurred_at.desc()).limit(12)
    if user.role != "admin" and "audit:read" not in user.permissions:
        audit_query = audit_query.where(AuditEvent.actor == user.username)
    audits = db.scalars(audit_query).all()
    from ..serializers import patients_summaries
    quick_query = patient_query.order_by(Patient.is_synthetic.desc(), Patient.patient_id).limit(8)
    quick = patients_summaries(db, list(db.scalars(quick_query)))
    mimic_count = db.scalar(select(func.count(Patient.id)).where(
        Patient.is_synthetic.is_(False), Patient.patient_id.in_(allowed) if allowed is not None else True)) or 0
    synthetic_count = patient_count - mimic_count
    audit(db, request, user, "dashboard.read", purpose=purpose, resource_type="dashboard")
    db.commit()
    return {
        "stats": {"patient_count": patient_count, "encounter_count": encounter_count,
                  "event_count": event_count, "evidence_count": evidence_count,
                  "pending_reviews": pending, "cohort_count": cohort_count},
        "dataset": {"name": "MIMIC-IV v3.1 本地授权子集", "version": settings.source_version,
                    "source_version": settings.source_version, "concept_version": settings.concept_version,
                    "graph_version": settings.graph_version, "policy_version": settings.policy_version,
                    "mimic_patients": mimic_count, "synthetic_patients": synthetic_count,
                    "database": settings.database_url.split(":", 1)[0],
                    "notice": "MIMIC 记录已去标识；合成用药、操作和笔记仅用于功能演示，不能作为真实临床事实。"},
        "diagnosis_distribution": [{"name": name or "未记录", "value": count} for name, count in diagnosis_rows],
        "event_distribution": [{"name": event_labels.get(kind, kind), "value": count} for kind, count in event_rows],
        "recent_audits": [{"audit_id": row.id, "occurred_at": row.occurred_at.isoformat(timespec="minutes"),
                           "actor": row.actor, "action": row.action, "patient_id": row.patient_id,
                           "outcome": row.outcome, "request_id": row.request_id} for row in audits],
        "quick_patients": quick,
    }


@router.get("/exports")
def list_exports(db: DbSession, user: CurrentUser, purpose: Purpose):
    rows = db.scalars(select(ExportRecord).where(ExportRecord.owner == user.username)
                      .order_by(ExportRecord.created_at.desc()).limit(100)).all()
    return {"items": [export_dto(row) for row in rows]}


def export_dto(row: ExportRecord) -> dict:
    return {"export_id": row.export_id, "export_type": row.export_type, "patient_id": row.patient_id,
            "snapshot_id": row.snapshot_id, "filename": row.filename, "row_count": row.row_count,
            "status": row.status, "created_at": row.created_at.isoformat(timespec="minutes")}


@router.post("/exports")
def create_export(payload: ExportRequest, db: DbSession, user: CurrentUser, request: Request):
    purpose = validate_purpose(user, payload.purpose)
    if "export:create" not in user.permissions and "*" not in user.permissions:
        raise AppError(403, "ACTION_FORBIDDEN", "当前角色不能导出数据")
    if payload.export_type == "timeline":
        if not payload.patient_id:
            raise AppError(422, "PATIENT_REQUIRED", "导出时间轴必须指定患者")
        ensure_patient_access(db, user, purpose, payload.patient_id)
        rows = list(db.scalars(select(Event).where(Event.patient_id == payload.patient_id)
                               .order_by(Event.event_time, Event.id).limit(20000)))
        patient_id = payload.patient_id
        snapshot_id = None
        filename = f"timeline_{patient_id}_{datetime.now():%Y%m%d%H%M%S}.csv"
    else:
        if not payload.snapshot_id:
            raise AppError(422, "SNAPSHOT_REQUIRED", "导出队列必须指定快照")
        snapshot = db.scalar(select(CohortSnapshot).where(CohortSnapshot.snapshot_id == payload.snapshot_id))
        if not snapshot:
            raise AppError(404, "SNAPSHOT_NOT_FOUND", "队列快照不存在")
        allowed = authorized_patient_ids(db, user, purpose)
        query = select(CohortMember).where(CohortMember.snapshot_id == payload.snapshot_id)
        members = list(db.scalars(query))
        if allowed is not None:
            members = [member for member in members if member.patient_id in allowed]
        rows = list(db.scalars(select(Patient).where(Patient.patient_id.in_([m.patient_id for m in members])))) if members else []
        patient_id = None
        snapshot_id = payload.snapshot_id
        filename = f"cohort_{snapshot_id}_{datetime.now():%Y%m%d%H%M%S}.csv"
    export_id = "EXP-" + uuid.uuid4().hex[:16].upper()
    record = ExportRecord(export_id=export_id, owner=user.username, export_type=payload.export_type,
                          patient_id=patient_id, snapshot_id=snapshot_id, filename=filename,
                          row_count=len(rows), status="ready")
    db.add(record)
    audit(db, request, user, "export.create", patient_id=patient_id, purpose=purpose,
          resource_type="export", resource_id=export_id, result_count=len(rows))
    db.commit()
    return export_dto(record)


@router.get("/exports/{export_id}/download")
def download_export(export_id: str, db: DbSession, user: CurrentUser, purpose: Purpose, request: Request):
    record = db.scalar(select(ExportRecord).where(ExportRecord.export_id == export_id))
    if not record or (record.owner != user.username and user.role != "admin"):
        raise AppError(404, "EXPORT_NOT_FOUND", "导出文件不存在或不属于当前用户")
    if record.patient_id:
        ensure_patient_access(db, user, purpose, record.patient_id)
    output = io.StringIO()
    output.write("\ufeff")
    if record.export_type == "timeline":
        rows = list(db.scalars(select(Event).where(Event.patient_id == record.patient_id)
                               .order_by(Event.event_time, Event.id)))
        fields = ["event_id", "event_time", "end_time", "event_type", "display_name", "concept_id",
                  "value_num", "value_unit", "normalized_value", "normalized_unit", "flag", "status",
                  "source_table", "source_id", "evidence_ref"]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            data = event_dto(row)
            data["event_time"] = row.event_time.isoformat()
            data["end_time"] = row.end_time.isoformat() if row.end_time else ""
            writer.writerow(data)
    else:
        allowed = authorized_patient_ids(db, user, purpose)
        member_query = select(CohortMember.patient_id).where(CohortMember.snapshot_id == record.snapshot_id)
        ids = list(db.scalars(member_query))
        if allowed is not None:
            ids = [pid for pid in ids if pid in allowed]
        writer = csv.writer(output)
        writer.writerow(["patient_id", "display_label", "gender", "anchor_age", "primary_diagnosis", "dataset"])
        if ids:
            for row in db.scalars(select(Patient).where(Patient.patient_id.in_(ids)).order_by(Patient.patient_id)):
                writer.writerow([row.patient_id, row.display_label, row.gender, row.anchor_age,
                                 row.primary_diagnosis, "synthetic" if row.is_synthetic else "MIMIC-IV"])
    audit(db, request, user, "export.download", patient_id=record.patient_id, purpose=purpose,
          resource_type="export", resource_id=export_id, result_count=record.row_count)
    db.commit()
    content = output.getvalue().encode("utf-8")
    return StreamingResponse(iter([content]), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{record.filename}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })


@router.get("/audit")
def list_audit(db: DbSession, user: CurrentUser, purpose: Purpose, limit: int = 50, offset: int = 0):
    limit = min(max(limit, 1), 200)
    query = select(AuditEvent)
    if user.role != "admin" and "audit:read" not in user.permissions:
        query = query.where(AuditEvent.actor == user.username)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [{
        "audit_id": row.id, "occurred_at": row.occurred_at.isoformat(timespec="seconds"),
        "request_id": row.request_id, "actor": row.actor, "action": row.action,
        "patient_id": row.patient_id, "resource_type": row.resource_type, "resource_id": row.resource_id,
        "purpose": row.purpose, "outcome": row.outcome, "result_count": row.result_count,
        "latency_ms": row.latency_ms, "details": row.details,
    } for row in rows], "total": total}


@router.get("/health", tags=["系统"])
def health(db: DbSession):
    db.execute(select(1))
    return {"status": "ok", "service": "medtrace-api", "version": "1.0.0",
            "database": "postgresql" if settings.database_url.startswith("postgresql") else "sqlite",
            "graph": "neo4j" if settings.neo4j_uri else "postgres_projection",
            "cache": cache_mode(),
            "ai_parser": "remote_llm+validated_template" if settings.llm_enabled else "deterministic_zh_v1"}
