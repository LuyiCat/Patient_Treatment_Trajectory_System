from __future__ import annotations

import re

from fastapi import APIRouter, BackgroundTasks, Request
from sqlalchemy import select

from ..database import SessionLocal
from ..deps import CurrentUser, DbSession, Purpose, ensure_patient_access, audit, validate_purpose
from ..errors import AppError
from ..models import QueryTask
from ..schemas import NLQRequest
from ..services.nlq_service import create_task, execute_nlq, task_dto

router = APIRouter(prefix="/nlq", tags=["自然语言查询"])

EXAMPLES = [
    "P-SYNTH-0001 入院后 7 天肌酐趋势如何？",
    "查看 P-SYNTH-0001 的肌酐变化趋势",
    "P-SYNTH-0001 用了哪些药物？",
    "P-SYNTH-0001 有哪些诊断？",
    "肌酐异常的患者有多少人？",
    "ICU 患者中年龄大于 60 岁的有多少人？",
]


def process_task(task_id: str) -> None:
    import asyncio
    from ..config import settings
    from ..services.llm_parser import parse_question

    db = SessionLocal()
    try:
        task = db.scalar(select(QueryTask).where(QueryTask.task_id == task_id))
        if task and task.status in {"queued", "planned"}:
            candidate = None
            if settings.llm_enabled:
                candidate = asyncio.run(parse_question(task.question, ["肌酐", "白细胞", "血红蛋白", "葡萄糖"]))
            execute_nlq(db, task, candidate)
    finally:
        db.close()


@router.get("/examples")
def examples():
    return {"examples": EXAMPLES}


@router.post("/tasks", status_code=202)
def submit_task(payload: NLQRequest, background: BackgroundTasks, db: DbSession,
                user: CurrentUser, request: Request):
    purpose = validate_purpose(user, payload.purpose)
    if not payload.patient_id:
        explicit = re.search(r"P-[A-Z0-9]+(?:-[A-Z0-9]+)*", payload.question)
        if explicit:
            payload.patient_id = explicit.group(0)
        else:
            source_id = re.search(r"\b(10\d{6})\b", payload.question)
            if source_id:
                from ..models import Patient
                mapped = db.scalar(select(Patient.patient_id).where(Patient.source_subject_id == source_id.group(1)))
                if mapped:
                    payload.patient_id = mapped
    if payload.patient_id:
        ensure_patient_access(db, user, purpose, payload.patient_id)
    task = create_task(db, owner=user, question=payload.question, patient_id=payload.patient_id,
                       purpose=purpose, idempotency_key=payload.idempotency_key,
                       clarification_value=payload.clarification_value)
    audit(db, request, user, "nlq.submit", patient_id=payload.patient_id, purpose=purpose,
          resource_type="query_task", resource_id=task.task_id, details={"status": task.status})
    db.commit()
    background.add_task(process_task, task.task_id)
    return task_dto(task)


@router.get("/tasks/{task_id}")
def get_task(task_id: str, db: DbSession, user: CurrentUser, purpose: Purpose):
    task = db.scalar(select(QueryTask).where(QueryTask.task_id == task_id))
    if not task or (task.owner != user.username and user.role != "admin"):
        raise AppError(404, "TASK_NOT_FOUND", "查询任务不存在")
    if task.patient_id:
        ensure_patient_access(db, user, purpose, task.patient_id)
    elif task.purpose != purpose and user.role != "admin":
        raise AppError(404, "TASK_NOT_FOUND", "查询任务不存在")
    return task_dto(task)
