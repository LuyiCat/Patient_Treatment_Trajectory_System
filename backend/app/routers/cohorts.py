from __future__ import annotations

import hashlib

from fastapi import APIRouter, Request
from sqlalchemy import select

from ..deps import CurrentUser, DbSession, Purpose, authorized_patient_ids, audit
from ..errors import AppError
from ..models import CohortDefinition, CohortMember, CohortSnapshot, Patient
from ..schemas import CohortEvaluateRequest, CohortRule
from ..services.cohort_service import evaluate_cohort
from ..serializers import patients_summaries

router = APIRouter(prefix="/cohorts", tags=["队列研究"])


@router.get("")
def list_cohorts(db: DbSession, user: CurrentUser, purpose: Purpose):
    definitions = list(db.scalars(select(CohortDefinition).order_by(CohortDefinition.created_at.desc())))
    items = []
    for definition in definitions:
        snapshot = db.scalar(select(CohortSnapshot).where(CohortSnapshot.cohort_id == definition.cohort_id)
                             .order_by(CohortSnapshot.created_at.desc()))
        items.append({
            "cohort_id": definition.cohort_id, "name": definition.name,
            "description": definition.description, "owner": definition.owner,
            "version": definition.version, "rules": definition.rules,
            "snapshot": {"snapshot_id": snapshot.snapshot_id, "patient_count": snapshot.patient_count,
                         "created_at": snapshot.created_at.isoformat(timespec="minutes")} if snapshot else None,
        })
    # Always offer a reproducible starter cohort without pretending it was user-created.
    if not items:
        items.append({"cohort_id": "COHORT-DEMO-ICU", "name": "ICU 患者研究队列",
                      "description": "有 ICU 入住记录的授权患者；可在此基础上添加年龄与诊断条件。",
                      "owner": "system", "version": 1,
                      "rules": [{"field": "icu", "value": "yes", "operator": "eq"}], "snapshot": None})
    return {"items": items}


@router.post("/evaluate")
def evaluate(payload: CohortEvaluateRequest, db: DbSession, user: CurrentUser, purpose: Purpose,
             request: Request):
    allowed = authorized_patient_ids(db, user, purpose)
    name = payload.name or "未命名研究队列"
    cohort_id = "COHORT-" + hashlib.sha256(f"{user.username}|{name}".encode()).hexdigest()[:12].upper()
    definition = db.scalar(select(CohortDefinition).where(CohortDefinition.cohort_id == cohort_id))
    if not definition:
        definition = CohortDefinition(cohort_id=cohort_id, name=name, description=payload.description,
                                      owner=user.username, rules=[rule.model_dump() for rule in payload.rules])
        db.add(definition)
    else:
        definition.rules = [rule.model_dump() for rule in payload.rules]
        definition.version += 1
        definition.name = name
    db.commit()
    result = evaluate_cohort(db, rules=payload.rules, allowed_patient_ids=allowed, name=name,
                             description=payload.description or "", cohort_id=cohort_id)
    audit(db, request, user, "cohort.evaluate", purpose=purpose, resource_type="cohort_snapshot",
          resource_id=result["snapshot_id"], result_count=result["patient_count"],
          details={"rule_count": len(payload.rules), "rules_hash": result["rules_hash"]})
    db.commit()
    return result


@router.get("/{snapshot_id}")
def get_snapshot(snapshot_id: str, db: DbSession, user: CurrentUser, purpose: Purpose):
    snapshot = db.scalar(select(CohortSnapshot).where(CohortSnapshot.snapshot_id == snapshot_id))
    if not snapshot:
        raise AppError(404, "SNAPSHOT_NOT_FOUND", "队列快照不存在")
    allowed = authorized_patient_ids(db, user, purpose)
    definition = db.scalar(select(CohortDefinition).where(CohortDefinition.cohort_id == snapshot.cohort_id))
    if allowed is not None and definition:
        scoped = evaluate_cohort(
            db, rules=[CohortRule.model_validate(rule) for rule in definition.rules],
            allowed_patient_ids=allowed, name=definition.name, description=definition.description or "",
            cohort_id=definition.cohort_id, persist_definition=False,
        )
        scoped["notice"] = "步骤计数、分布与成员均已按当前账号授权范围重新计算。"
        return scoped
    member_ids = list(db.scalars(select(CohortMember.patient_id).where(
        CohortMember.snapshot_id == snapshot_id)))
    patients = list(db.scalars(select(Patient).where(Patient.patient_id.in_(member_ids)).order_by(Patient.patient_id))) if member_ids else []
    definition = db.scalar(select(CohortDefinition).where(CohortDefinition.cohort_id == snapshot.cohort_id))
    return {
        "snapshot_id": snapshot.snapshot_id, "cohort_id": snapshot.cohort_id,
        "name": definition.name if definition else "研究队列", "description": definition.description if definition else "",
        "rules": definition.rules if definition else [], "rules_hash": snapshot.rules_hash,
        "patient_count": len(patients), "created_at": snapshot.created_at.isoformat(timespec="minutes"),
        "steps": snapshot.steps, "distribution": snapshot.distribution,
        "members": patients_summaries(db, patients),
        "notice": "成员列表已按当前账号权限重新过滤，展示人数可能小于快照总计数。" if allowed is not None else "",
    }
