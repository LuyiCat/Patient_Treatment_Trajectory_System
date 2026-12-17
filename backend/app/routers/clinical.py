from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from ..cache import get_json, set_json
from ..config import settings
from ..deps import CurrentUser, DbSession, Purpose, ensure_patient_access, audit
from ..errors import AppError
from ..models import Claim, ClaimEvidence, Concept, Event, Evidence, Patient, ReviewAction
from ..security import decode_cursor, encode_cursor
from ..schemas import ReviewRequest
from ..serializers import event_dto, evidence_dto

router = APIRouter(prefix="/patients", tags=["轨迹、检验与证据"])
claims_router = APIRouter(prefix="/claims", tags=["结论与人工复核"])

EventType = Literal["lab", "vital", "medication", "procedure", "diagnosis", "note", "intake_output", "encounter"]


def parse_time(value: str | None, default: datetime) -> datetime:
    if not value:
        return default
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError as exc:
        raise AppError(422, "VALIDATION_ERROR", "时间格式应为 ISO 8601，例如 2026-03-01T00:00:00") from exc


def query_fingerprint(patient_id: str, start: datetime, end: datetime, kinds: list[str], limit: int) -> str:
    raw = f"{patient_id}|{start.isoformat()}|{end.isoformat()}|{','.join(sorted(kinds))}|{limit}|{settings.concept_version}"
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()[:16]


@router.get("/{patient_id}/timeline")
def timeline(
    db: DbSession, user: CurrentUser, purpose: Purpose, request: Request, patient_id: str,
    start: str | None = None, end: str | None = None,
    kinds: list[EventType] | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500), cursor: str | None = None,
):
    ensure_patient_access(db, user, purpose, patient_id)
    patient = db.scalar(select(Patient).where(Patient.patient_id == patient_id))
    if not patient:
        raise AppError(404, "RESOURCE_HIDDEN", "当前访问范围内不存在该患者")
    default_end = datetime(2026, 3, 20) if patient.is_synthetic else datetime(9999, 1, 1)
    start_dt = parse_time(start, datetime.min)
    end_dt = parse_time(end, default_end)
    if start and end and end_dt <= start_dt:
        raise AppError(422, "INVALID_TIME_WINDOW", "结束时间必须晚于开始时间")
    if start and end and end_dt - start_dt > timedelta(days=3660):
        raise AppError(422, "TIME_WINDOW_TOO_LARGE", "单次时间窗不能超过 10 年，请缩小范围")
    selected_kinds = list(dict.fromkeys(kinds or ["lab", "vital", "medication", "procedure", "diagnosis", "note", "intake_output", "encounter"]))
    query_hash = query_fingerprint(patient_id, start_dt, end_dt, selected_kinds, limit)
    scope_fp = hashlib.sha256(f"{user.username}|{purpose}|{settings.policy_version}".encode()).hexdigest()[:16]
    after_time, after_id = None, None
    if cursor:
        payload = decode_cursor(cursor, {"patient_id": patient_id, "query_hash": query_hash,
                                          "scope_fingerprint": scope_fp})
        after_time = datetime.fromisoformat(payload["after_time"])
        after_id = payload["after_id"]

    cache_key = f"medtrace:v1:timeline:{query_hash}:{scope_fp}:{after_id or 'first'}:{limit}"
    cached = get_json(cache_key) if not cursor else None
    if cached is not None:
        cached["request_id"] = getattr(request.state, "request_id", "system")
        cached["cache_hit"] = True
        audit(db, request, user, "timeline.read", patient_id=patient_id, purpose=purpose,
              resource_type="patient_timeline", result_count=len(cached["events"]),
              details={"query_hash": query_hash, "cache": "hit"})
        db.commit()
        return cached

    conditions = [Event.patient_id == patient_id, Event.event_time >= start_dt,
                  Event.event_time < end_dt, Event.event_type.in_(selected_kinds)]
    if after_time is not None:
        conditions.append((Event.event_time > after_time) |
                           ((Event.event_time == after_time) & (Event.id > int(after_id))))
    rows = list(db.scalars(
        select(Event).where(*conditions).order_by(Event.event_time, Event.id).limit(limit + 1)
    ))
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if has_more and rows:
        last = rows[-1]
        next_cursor = encode_cursor({
            "patient_id": patient_id, "after_time": last.event_time.isoformat(), "after_id": str(last.id),
            "query_hash": query_hash, "scope_fingerprint": scope_fp, "policy_version": settings.policy_version,
        })
    request_id = getattr(request.state, "request_id", "system")
    response = {
        "patient_id": patient_id, "events": [event_dto(row) for row in rows], "next_cursor": next_cursor,
        "has_more": has_more, "snapshot": settings.source_version, "query_hash": query_hash,
        "scope_fingerprint": scope_fp, "policy_version": settings.policy_version, "request_id": request_id,
        "cache_hit": False, "time_semantics": "source local wall-clock; diagnosis time is admission-linked",
    }
    if not cursor:
        set_json(cache_key, response, ttl=45)
    audit(db, request, user, "timeline.read", patient_id=patient_id, purpose=purpose,
          resource_type="patient_timeline", result_count=len(rows), details={"query_hash": query_hash, "cache": "miss"})
    db.commit()
    return response


@router.get("/{patient_id}/labs")
def labs(
    db: DbSession, user: CurrentUser, purpose: Purpose, patient_id: str,
    concept_ids: list[str] | None = Query(default=None), start: str | None = None, end: str | None = None,
):
    ensure_patient_access(db, user, purpose, patient_id)
    start_dt = parse_time(start, datetime.min)
    end_dt = parse_time(end, datetime(9999, 1, 1))
    conditions = [Event.patient_id == patient_id, Event.event_type == "lab",
                  Event.value_num.is_not(None), Event.event_time >= start_dt, Event.event_time < end_dt]
    if concept_ids:
        conditions.append(Event.concept_id.in_(concept_ids))
    rows = list(db.scalars(select(Event).where(*conditions).order_by(Event.event_time, Event.id).limit(10000)))
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.concept_id or row.display_name].append(row)
    series = []
    for cid, events in grouped.items():
        first = events[0]
        concept = db.scalar(select(Concept).where(Concept.concept_id == cid)) if cid else None
        ref_low, ref_high = (concept.ref_low, concept.ref_high) if concept else (first.ref_low, first.ref_high)
        if first.value_unit and first.normalized_unit and first.value_unit != first.normalized_unit:
            if first.value_unit.lower().startswith("mg/dl") and first.normalized_unit == "μmol/L":
                ref_low = ref_low * 88.4 if ref_low is not None else None
                ref_high = ref_high * 88.4 if ref_high is not None else None
            elif first.value_unit.lower() == "mg/dl" and first.normalized_unit == "mmol/L" and first.concept_id == "LOINC:3094-0":
                ref_low = ref_low * 0.357 if ref_low is not None else None
                ref_high = ref_high * 0.357 if ref_high is not None else None
            elif first.value_unit.lower() == "mg/dl" and first.normalized_unit == "mmol/L":
                ref_low = ref_low * 0.0555 if ref_low is not None else None
                ref_high = ref_high * 0.0555 if ref_high is not None else None
        series.append({
            "concept_id": cid, "display_name": first.display_name,
            "unit": first.normalized_unit or first.value_unit,
            "source_unit": first.value_unit,
            "ref_low": ref_low,
            "ref_high": ref_high,
            "points": [{
                "event_id": event.event_id, "event_time": event.event_time.isoformat(timespec="minutes"),
                "value": event.normalized_value if event.normalized_value is not None else event.value_num,
                "raw_value": event.value_num, "raw_unit": event.value_unit, "unit": event.normalized_unit or event.value_unit,
                "flag": event.flag, "evidence_ref": event.evidence_ref,
            } for event in events],
        })
    treatments = list(db.scalars(select(Event).where(
        Event.patient_id == patient_id, Event.event_type.in_(["medication", "procedure"]),
        Event.event_time >= start_dt, Event.event_time < end_dt,
    ).order_by(Event.event_time)))
    return {"series": series, "treatments": [event_dto(row) for row in treatments],
            "unit_policy_version": settings.concept_version}


@router.get("/{patient_id}/graph")
def graph(db: DbSession, user: CurrentUser, purpose: Purpose, patient_id: str, max_hops: int = 2):
    ensure_patient_access(db, user, purpose, patient_id)
    events = list(db.scalars(select(Event).where(Event.patient_id == patient_id).order_by(Event.event_time).limit(1200)))
    nodes, edges = [], []
    seen = set()

    def add_node(node_id: str, label: str, node_type: str, **kwargs):
        if node_id in seen:
            return
        seen.add(node_id)
        nodes.append({"id": node_id, "label": label, "type": node_type, **kwargs})

    add_node(patient_id, patient_id.replace("P-", "患者 "), "patient")
    encounters = sorted({row.encounter_id for row in events if row.encounter_id})
    for encounter_id in encounters:
        add_node(encounter_id, encounter_id.replace("ENC-", "住院 "), "encounter")
        edges.append({"id": f"edge-{patient_id}-{encounter_id}", "source": patient_id,
                      "target": encounter_id, "label": "就诊", "type": "HAS_ENCOUNTER", "review_status": "approved"})

    diagnoses = [row for row in events if row.event_type == "diagnosis"][:18]
    for row in diagnoses:
        node_id = row.concept_id or row.event_id
        add_node(node_id, row.display_name[:36], "diagnosis", concept_id=row.concept_id,
                 event_time=row.event_time.isoformat(timespec="minutes"), status=row.status)
        if row.encounter_id:
            edges.append({"id": f"edge-{row.event_id}-dx", "source": row.encounter_id, "target": node_id,
                          "label": "诊断", "type": "HAS_DIAGNOSIS", "review_status": row.review_status})

    # Keep the graph readable while retaining the full event/evidence neighborhood.
    important = [row for row in events if row.event_type in {"lab", "medication", "procedure", "note"}]
    if len(important) > 90:
        step = max(1, len(important) // 90)
        important = important[::step]
    for row in important:
        node_id = row.event_id
        node_type = {"lab": "observation", "medication": "medication", "procedure": "procedure", "note": "note"}[row.event_type]
        add_node(node_id, row.display_name[:32], node_type, event_time=row.event_time.isoformat(timespec="minutes"),
                 status=row.status, concept_id=row.concept_id)
        if row.encounter_id:
            edges.append({"id": f"edge-{node_id}-enc", "source": row.encounter_id, "target": node_id,
                          "label": row.event_type, "type": "HAS_EVENT", "review_status": row.review_status})
        evidence_node = row.evidence_ref
        add_node(evidence_node, f"证据 · {row.source_table}", "evidence")
        edges.append({"id": f"edge-{node_id}-ev", "source": node_id, "target": evidence_node,
                      "label": "来源", "type": "EVIDENCED_BY", "review_status": "approved"})

    # Temporal links within the selected admission provide a traversable care path.
    previous = None
    for row in important[:60]:
        if previous and previous.encounter_id == row.encounter_id:
            edges.append({"id": f"edge-{previous.event_id}-{row.event_id}", "source": previous.event_id,
                          "target": row.event_id, "label": "时间先后", "type": "PRECEDES", "review_status": "approved"})
        previous = row

    return {"nodes": nodes, "edges": edges, "meta": {
        "graph_version": settings.graph_version, "node_count": len(nodes), "edge_count": len(edges),
        "source": "postgres_projection", "max_hops": min(max(max_hops, 1), 2),
        "notice": "派生关系可由事实表重建；模型候选边与审核边分开标记。",
    }}


@router.get("/{patient_id}/claims")
def patient_claims(db: DbSession, user: CurrentUser, purpose: Purpose, patient_id: str,
                   status: str | None = None):
    ensure_patient_access(db, user, purpose, patient_id)
    query = select(Claim).where(Claim.patient_id == patient_id)
    if status and status != "all":
        query = query.where(Claim.status == status)
    claims = list(db.scalars(query.order_by(Claim.created_at)))
    return {"items": [claim_dto(db, claim) for claim in claims]}


def claim_dto(db: Session, claim: Claim) -> dict:
    links = db.execute(
        select(ClaimEvidence, Evidence).join(Evidence, Evidence.evidence_id == ClaimEvidence.evidence_id)
        .where(ClaimEvidence.claim_id == claim.claim_id)
    ).all()
    return {
        "claim_id": claim.claim_id, "patient_id": claim.patient_id, "claim_type": claim.claim_type,
        "text": claim.text, "status": claim.status, "version": claim.version,
        "confidence": claim.confidence, "model_version": claim.model_version,
        "updated_at": claim.updated_at.isoformat(timespec="minutes") if claim.updated_at else None,
        "evidence": [{**evidence_dto(evidence), "polarity": link.polarity, "role": link.role,
                       "offset_start": link.offset_start, "offset_end": link.offset_end}
                      for link, evidence in links],
    }


@claims_router.get("/{claim_id}")
def get_claim(db: DbSession, user: CurrentUser, purpose: Purpose, claim_id: str):
    claim = db.scalar(select(Claim).where(Claim.claim_id == claim_id))
    if not claim:
        raise AppError(404, "CLAIM_NOT_FOUND", "结论不存在")
    ensure_patient_access(db, user, purpose, claim.patient_id)
    return claim_dto(db, claim)


@claims_router.post("/{claim_id}/reviews")
def review_claim(db: DbSession, user: CurrentUser, purpose: Purpose, request: Request, claim_id: str,
                 payload: "ReviewRequest"):
    claim = db.scalar(select(Claim).where(Claim.claim_id == claim_id).with_for_update())
    if not claim:
        raise AppError(404, "CLAIM_NOT_FOUND", "结论不存在")
    ensure_patient_access(db, user, purpose, claim.patient_id)
    if "*" not in user.permissions and "review:write" not in user.permissions:
        raise AppError(403, "ACTION_FORBIDDEN", "当前角色没有审核结论的权限")
    if payload.expected_version != claim.version:
        raise AppError(409, "VERSION_CONFLICT", "结论已被其他审核人更新，请刷新后重试",
                       {"current_version": claim.version})
    if payload.action == "request_change" and not (payload.reason or "").strip():
        raise AppError(422, "REVIEW_REASON_REQUIRED", "要求修改时必须填写原因")
    previous_version = claim.version
    claim.version += 1
    claim.status = {"approve": "approved", "reject": "rejected", "request_change": "changes_requested"}[payload.action]
    db.add(ReviewAction(claim_id=claim_id, action=payload.action, reason=payload.reason,
                        reviewer=user.username, claim_version=previous_version,
                        request_id=getattr(request.state, "request_id", None)))
    audit(db, request, user, "claim.review", patient_id=claim.patient_id, purpose=purpose,
          resource_type="claim", resource_id=claim_id, details={"action": payload.action, "from_version": previous_version})
    db.commit()
    return claim_dto(db, claim)
