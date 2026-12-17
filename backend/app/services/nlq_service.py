from __future__ import annotations

import json
import logging
import re
import traceback
from datetime import datetime, timedelta
from types import SimpleNamespace

logger = logging.getLogger("medtrace.nlq")

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import authorized_patient_ids
from ..models import Concept, Event, Patient, QueryTask, User
from ..schemas import CohortRule
from ..serializers import event_dto
from .cohort_service import evaluate_cohort

TREND_WORDS = ("趋势", "变化", "折线", "复查", "时间序列", "走势")
COUNT_WORDS = ("多少", "人数", "队列", "分布", "统计", "几条", "数量")


def task_dto(task: QueryTask) -> dict:
    return {
        "task_id": task.task_id, "status": task.status, "question": task.question,
        "progress": task.progress, "plan": task.plan or {}, "result": task.result,
        "chart_spec": task.chart_spec, "clarification": task.clarification,
        "error": task.error, "parser_version": task.parser_version,
        "created_at": task.created_at.isoformat(timespec="minutes") if task.created_at else None,
        "completed_at": task.completed_at.isoformat(timespec="minutes") if task.completed_at else None,
    }


def detect_concept(db: Session, question: str, category: str = "lab") -> Concept | None:
    concepts = list(db.scalars(select(Concept).where(Concept.category == category)))
    candidates = []
    for concept in concepts:
        names = [concept.display_name, *(concept.synonyms or [])]
        for name in names:
            if name and len(name) >= 2 and name.lower() in question.lower():
                candidates.append((len(name), concept))
                break
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def parse_days(question: str) -> int | None:
    match = re.search(r"(\d+)\s*(?:天|日)", question)
    if match:
        return min(max(int(match.group(1)), 1), 3650)
    if "一周" in question or "7 天" in question:
        return 7
    if "两周" in question or "14 天" in question:
        return 14
    if "一个月" in question or "30 天" in question:
        return 30
    return None


def authorized_patients(db: Session, task: QueryTask) -> list[Patient]:
    user = db.scalar(select(User).where(User.username == task.owner))
    allowed = authorized_patient_ids(db, user, task.purpose) if user else set()
    query = select(Patient)
    if allowed is not None:
        if not allowed:
            return []
        query = query.where(Patient.patient_id.in_(allowed))
    return list(db.scalars(query.order_by(Patient.patient_id)))


def clarification(question: str, message: str, options: list[dict], field: str = "patient_id") -> dict:
    return {"question": message, "field": field, "options": options[:8]}


def execute_nlq(db: Session, task: QueryTask, candidate: dict | None = None) -> None:
    task.status = "running"
    task.progress = 25
    db.commit()
    try:
        question = task.question.strip()
        if candidate:
            # The remote model is advisory. Only the whitelisted intent and slots survive;
            # patient identity and authorization always come from the task/session.
            intent = candidate.get("intent")
            if intent == "cohort_count":
                question = "患者有多少人 " + json.dumps(candidate.get("rules", []), ensure_ascii=False)
            elif intent == "medication_list":
                question = "当前患者用了哪些药物？"
            elif intent == "diagnosis_list":
                question = "当前患者有哪些诊断？"
            elif intent == "lab_trend":
                question = f"{candidate.get('concept') or '肌酐'}趋势 {candidate.get('days') or ''}天"
            task.parser_version = "validated-llm-candidate-v1+deterministic-templates"
        patients = authorized_patients(db, task)
        allowed_ids = [patient.patient_id for patient in patients]
        patient = None
        if task.patient_id:
            if task.patient_id not in allowed_ids:
                raise PermissionError("patient outside authorized scope")
            patient = db.scalar(select(Patient).where(Patient.patient_id == task.patient_id))

        # Queue counting / distribution intent uses the same deterministic cohort engine.
        if patient is None and any(word in question for word in COUNT_WORDS) and not any(word in question for word in TREND_WORDS):
            rules: list[CohortRule] = []
            if candidate and candidate.get("intent") == "cohort_count" and isinstance(candidate.get("rules"), list):
                allowed_fields = {"age_min", "age_max", "gender", "diagnosis", "has_lab", "lab_flag", "icu"}
                for raw_rule in candidate["rules"][:10]:
                    if not isinstance(raw_rule, dict) or raw_rule.get("field") not in allowed_fields:
                        continue
                    try:
                        rules.append(CohortRule.model_validate({
                            "field": raw_rule["field"], "value": raw_rule.get("value", ""),
                        }))
                    except (ValueError, TypeError):
                        continue
            concept = detect_concept(db, question)
            if "异常" in question and concept:
                rules.append(CohortRule(field="lab_flag", value=concept.display_name))
            elif concept and ("高于" in question or "升高" in question):
                rules.append(CohortRule(field="has_lab", value=concept.display_name))
            if "icu" in question.lower() or "重症" in question:
                rules.append(CohortRule(field="icu", value="yes"))
            age_match = re.search(r"(?:年龄|年纪)?\s*(?:大于|超过|≥|>=)\s*(\d{1,3})\s*岁?", question)
            if age_match:
                rules.append(CohortRule(field="age_min", value=int(age_match.group(1))))
            gender_match = re.search(r"(男性|女性|男|女)", question)
            if gender_match:
                rules.append(CohortRule(field="gender", value="M" if "男" in gender_match.group(1) else "F"))
            diagnosis_match = re.search(r"(?:诊断|患有|合并|感染|糖尿病|高血压)([\u4e00-\u9fffA-Za-z]{2,12})", question)
            if not concept and diagnosis_match and not any(word in question for word in ("多少", "人数")):
                pass
            if "感染" in question and not concept:
                rules.append(CohortRule(field="diagnosis", value="感染"))
            if not rules:
                rules.append(CohortRule(field="icu", value="yes"))
            result = evaluate_cohort(db, rules=rules, allowed_patient_ids=set(allowed_ids),
                                     name="NLQ 动态队列", description=question, cohort_id="COHORT-NLQ",
                                     persist_definition=False)
            task.plan = {"intent": "cohort_count", "rules": [rule.model_dump() for rule in rules],
                         "patient_scope": "server_authorized_scope", "template": "cohort.attrition.v1",
                         "evidence_required": True}
            task.result = {
                "title": "符合条件的患者队列",
                "summary": f"按当前授权范围与 {len(rules)} 条规则，共 {result['patient_count']} 名患者；初始集合 {result['steps'][0]['remaining_count']} 人。",
                "stats": {"patient_count": result["patient_count"],
                          "initial_count": result["steps"][0]["remaining_count"],
                          "rule_count": len(rules)},
                "columns": ["patient_id", "display_label", "age", "gender", "primary_diagnosis", "dataset"],
                "rows": [{"patient_id": m["patient_id"], "display_label": m["display_label"], "age": m["age"],
                          "gender": m["gender"], "primary_diagnosis": m["primary_diagnosis"],
                          "dataset": "合成" if m["is_synthetic"] else "MIMIC"} for m in result["members"][:200]],
                "distribution": result["distribution"],
                "snapshot_id": result["snapshot_id"],
                "evidence_ids": [],
            }
            task.chart_spec = {"chart_type": "funnel", "title": "队列逐步留存",
                               "x": "label", "y": "remaining_count", "data": result["steps"],
                               "snapshot_id": result["snapshot_id"]}
            task.status = "succeeded"
            task.progress = 100
            task.completed_at = datetime.now()
            db.commit()
            return

        if patient is None:
            metric = detect_concept(db, question)
            options = [{"label": f"{item.display_label} · {item.primary_diagnosis or '暂无诊断'}",
                        "value": item.patient_id} for item in patients[:8]]
            task.plan = {"intent": "clarify_patient", "candidate_metric": metric.display_name if metric else None}
            task.clarification = clarification(question, "该问题需要先确定患者。请选择一位已授权患者：", options)
            task.status = "clarification_required"
            task.progress = 100
            db.commit()
            return

        concept = detect_concept(db, question)
        if any(word in question for word in ("用药", "药物", "万古霉素", "胰岛素", "治疗方案")) and not any(word in question for word in TREND_WORDS):
            rows = list(db.scalars(select(Event).where(
                Event.patient_id == patient.patient_id, Event.event_type == "medication"
            ).order_by(Event.event_time)))
            if "万古霉素" in question:
                rows = [row for row in rows if "万古霉素" in row.display_name] or rows
            task.plan = {"intent": "medication_list", "patient_scope": patient.patient_id,
                         "template": "patient.medications.v1", "limit": 200}
            task.result = {
                "title": f"{patient.display_label} · 用药记录",
                "summary": f"共找到 {len(rows)} 条用药区间；用药时间来自合成演示医嘱或结构化记录。",
                "columns": ["event_time", "display_name", "value_label", "end_time", "status", "evidence_ref"],
                "rows": [{**event_dto(row)} for row in rows], "evidence_ids": [row.evidence_ref for row in rows],
            }
            task.chart_spec = {"chart_type": "table", "title": "用药明细"}
            task.status = "succeeded"
            task.progress = 100
            task.completed_at = datetime.now()
            db.commit()
            return

        if any(word in question for word in ("诊断", "疾病")) and not concept:
            rows = list(db.scalars(select(Event).where(
                Event.patient_id == patient.patient_id, Event.event_type == "diagnosis"
            ).order_by(Event.event_time)))
            task.plan = {"intent": "diagnosis_list", "patient_scope": patient.patient_id,
                         "template": "patient.diagnoses.v1", "time_semantics": "admission_linked"}
            task.result = {
                "title": f"{patient.display_label} · 诊断记录",
                "summary": f"共 {len(rows)} 条诊断。诊断时间按住院关联展示，不代表起病或确诊时间。",
                "columns": ["event_time", "display_name", "status", "evidence_ref"],
                "rows": [event_dto(row) for row in rows[:300]],
                "evidence_ids": [row.evidence_ref for row in rows[:300]],
            }
            task.chart_spec = {"chart_type": "table", "title": "诊断列表"}
            task.status = "succeeded"
            task.progress = 100
            task.completed_at = datetime.now()
            db.commit()
            return

        # Default patient intent is a registered lab trend.
        if concept is None:
            concept = db.scalar(select(Concept).where(Concept.concept_id == "LOINC:2160-0"))
        days = parse_days(question)
        conditions = [Event.patient_id == patient.patient_id, Event.event_type == "lab",
                      Event.value_num.is_not(None)]
        if concept is not None:
            conditions.append(Event.concept_id == concept.concept_id)
        else:
            conditions.append(Event.display_name.ilike("%肌酐%"))
            concept = SimpleNamespace(concept_id=None, display_name="肌酐", ref_low=0.5, ref_high=1.2)
        events = list(db.scalars(select(Event).where(*conditions).order_by(Event.event_time, Event.id)))
        anchor = None
        window = None
        if days:
            if "入院" in question:
                anchor = db.scalar(select(Event).where(Event.patient_id == patient.patient_id,
                                                       Event.event_type == "encounter",
                                                       Event.display_name.in_(["入院", "入院（合成）"]))
                                   .order_by(Event.event_time))
            elif "用药" in question or "给药" in question or "治疗" in question:
                medication_name = "万古霉素" if "万古霉素" in question else None
                med_query = select(Event).where(Event.patient_id == patient.patient_id,
                                                Event.event_type == "medication").order_by(Event.event_time)
                medications = list(db.scalars(med_query))
                if medication_name:
                    medications = [row for row in medications if medication_name in row.display_name]
                anchor = medications[0] if medications else None
            if anchor:
                start = anchor.event_time
                end = start + timedelta(days=days)
                events = [row for row in events if start <= row.event_time < end]
                window = {"start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"),
                          "anchor_event_id": anchor.event_id, "days": days}

        points = []
        for row in events:
            value = row.normalized_value if row.normalized_value is not None else row.value_num
            points.append({"event_id": row.event_id, "event_time": row.event_time.isoformat(timespec="minutes"),
                           "value": round(value, 3), "raw_value": row.value_num, "unit": row.normalized_unit or row.value_unit,
                           "flag": row.flag, "evidence_ref": row.evidence_ref})
        if not points:
            task.plan = {"intent": "lab_trend", "concept_id": concept.concept_id, "window": window}
            task.result = {"title": f"{concept.display_name}趋势", "summary": "当前时间窗内没有符合条件的数值记录；可调整时间窗或指标。",
                           "columns": [], "rows": [], "stats": {"count": 0}, "evidence_ids": []}
            task.chart_spec = {"chart_type": "line", "title": f"{concept.display_name}趋势", "data": []}
            task.status = "succeeded"
        else:
            values = [point["value"] for point in points]
            change = values[-1] - values[0]
            direction = "上升" if change > 0 else "下降" if change < 0 else "基本持平"
            change_label = f"首尾变化 {change:+.2f} {unit}" if (unit := points[0]["unit"]) else f"首尾变化 {change:+.2f}"
            pattern = ""
            if len(values) >= 3 and values[-1] < max(values) and values[-2] >= max(values[:-1]):
                pattern = f"，先升后降，峰值 {max(values):g}"
            unit = points[0]["unit"]
            task.plan = {
                "intent": "lab_trend_after_index" if window else "lab_trend",
                "patient_scope": "server_authorized_scope", "concept_id": concept.concept_id,
                "concept_name": concept.display_name, "window": window, "time_field": "charttime",
                "assertion": ["present"], "template": "patient.lab_trend.v1", "limit": 5000,
                "evidence_required": True,
            }
            task.result = {
                "title": f"{concept.display_name}趋势",
                "summary": f"共 {len(points)} 次记录，{points[0]['value']:g} → {points[-1]['value']:g} {unit}，{change_label}，整体{direction}{pattern}。",
                "columns": ["event_time", "value", "unit", "flag", "evidence_ref"],
                "rows": points, "stats": {"count": len(points), "min": min(values), "max": max(values),
                                          "first": values[0], "last": values[-1], "change": round(change, 3)},
                "evidence_ids": [point["evidence_ref"] for point in points],
                "window": window,
            }
            task.chart_spec = {"chart_type": "line", "title": f"{concept.display_name}趋势",
                               "x": "event_time", "y": "value", "unit": unit,
                               "ref_low": concept.ref_low, "ref_high": concept.ref_high,
                               "data": points, "anchor": window}
            task.status = "succeeded"
        task.progress = 100
        task.completed_at = datetime.now()
        db.commit()
    except Exception as exc:
        logger.exception("NLQ task failed: %s", task.task_id)
        db.rollback()
        task = db.get(QueryTask, task.id)
        task.status = "failed"
        task.error = f"查询执行失败：{type(exc).__name__}: {str(exc)[:300]}"
        task.progress = 100
        task.completed_at = datetime.now()
        db.commit()


def create_task(db: Session, *, owner: User, question: str, patient_id: str | None, purpose: str,
                idempotency_key: str | None = None, clarification_value: str | None = None) -> QueryTask:
    if idempotency_key:
        existing = db.scalar(select(QueryTask).where(QueryTask.owner == owner.username,
                                                      QueryTask.idempotency_key == idempotency_key))
        if existing:
            return existing
    if clarification_value and clarification_value.startswith("P-"):
        patient_id = clarification_value
    task = QueryTask(task_id="TASK-" + __import__("uuid").uuid4().hex[:16].upper(), owner=owner.username,
                     kind="nlq", question=question, patient_id=patient_id, purpose=purpose,
                     status="queued", progress=0, plan={}, idempotency_key=idempotency_key)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task
