from __future__ import annotations

import hashlib

from fastapi import APIRouter, Request
from sqlalchemy import select

from ..deps import CurrentUser, DbSession, Purpose, ensure_patient_access, audit
from ..errors import AppError
from ..models import Evidence, Event

router = APIRouter(prefix="/evidence", tags=["原始证据"])


@router.get("/{evidence_id}")
def get_evidence(evidence_id: str, db: DbSession, user: CurrentUser, purpose: Purpose, request: Request):
    row = db.scalar(select(Evidence).where(Evidence.evidence_id == evidence_id))
    if not row:
        event = db.scalar(select(Event).where(Event.evidence_ref == evidence_id))
        if not event:
            raise AppError(404, "EVIDENCE_NOT_FOUND", "证据不存在")
        ensure_patient_access(db, user, purpose, event.patient_id)
        audit(db, request, user, "evidence.read", patient_id=event.patient_id, purpose=purpose,
              resource_type="evidence", resource_id=evidence_id, details={"fallback": "structured_event"})
        db.commit()
        from ..serializers import iso
        return {
            "evidence_id": evidence_id, "patient_id": event.patient_id,
            "encounter_id": event.encounter_id, "event_id": event.event_id,
            "source_table": event.source_table, "source_id": event.source_id,
            "source_version": "source-record-v1", "record_time": iso(event.event_time),
            "title": f"{event.display_name} · 结构化来源记录",
            "excerpt": (f"{event.display_name}；{event.value_num:g} {event.value_unit or ''}".strip()
                        if event.value_num is not None else event.display_name),
            "locator": {"event_id": event.event_id, "source_id": event.source_id,
                        "note": "该事件未建立独立 evidence 行；此处为结构化字段摘要，不是病历原文。"},
            "content_hash": hashlib.sha256(f"{event.event_id}:{event.source_table}:{event.source_id}".encode()).hexdigest(),
            "synthetic": event.source_table.startswith("synthetic"),
        }
    ensure_patient_access(db, user, purpose, row.patient_id)
    audit(db, request, user, "evidence.read", patient_id=row.patient_id, purpose=purpose,
          resource_type="evidence", resource_id=evidence_id)
    db.commit()
    from ..serializers import evidence_dto
    return evidence_dto(row)
