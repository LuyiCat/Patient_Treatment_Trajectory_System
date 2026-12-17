from __future__ import annotations

import hashlib
from collections import Counter
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CohortMember, CohortSnapshot, Concept, Encounter, Event, ICUStay, Patient
from ..schemas import CohortRule
from ..serializers import patients_summaries


DIAGNOSIS_SYNONYMS = {
    "感染": ["infection", "infectious", "sepsis", "pneumonia"],
    "肺部感染": ["pneumonia", "respiratory infection", "lung infection"],
    "肺炎": ["pneumonia"],
    "脓毒症": ["sepsis", "septic"],
    "糖尿病": ["diabetes", "diabetic"],
    "高血压": ["hypertension", "hypertensive"],
    "心力衰竭": ["heart failure", "cardiac failure"],
    "心衰": ["heart failure"],
    "急性肾损伤": ["acute kidney injury", "acute renal failure", "kidney injury"],
    "肾衰竭": ["renal failure", "kidney failure"],
    "慢性肾病": ["chronic kidney disease", "chronic renal disease"],
    "肾病": ["kidney", "renal"],
    "冠心病": ["coronary artery disease", "coronary disease", "ischemic heart"],
    "房颤": ["atrial fibrillation"],
}


def diagnosis_terms(value: str) -> list[str]:
    term = value.strip().lower()
    if not term:
        return []
    return [term, *DIAGNOSIS_SYNONYMS.get(value.strip(), [])]


def rule_label(rule: CohortRule, index: int) -> str:
    labels = {
        "age_min": f"年龄 ≥ {rule.value}",
        "age_max": f"年龄 ≤ {rule.value}",
        "gender": f"性别 = {rule.value}",
        "diagnosis": f"诊断包含“{rule.value}”",
        "has_lab": f"存在检验：{rule.value}",
        "lab_flag": f"检验异常：{rule.value}",
        "icu": "有 ICU 入住记录",
    }
    return f"步骤 {index + 1} · {labels.get(rule.field, rule.field)}"


def matches_rule(db: Session, patient: Patient, rule: CohortRule) -> tuple[bool, str]:
    field, value = rule.field, rule.value
    if field == "age_min":
        return (patient.anchor_age or 0) >= float(value), "年龄不足"
    if field == "age_max":
        return (patient.anchor_age or 999) <= float(value), "年龄超过上限"
    if field == "gender":
        return (patient.gender or "").upper() == str(value).upper(), "性别不匹配"
    if field == "diagnosis":
        term = str(value).strip().lower()
        diagnoses = db.scalars(select(Event.display_name).where(
            Event.patient_id == patient.patient_id, Event.event_type == "diagnosis"
        )).all()
        haystack = " ".join([patient.primary_diagnosis or "", *diagnoses]).lower()
        terms = diagnosis_terms(str(value))
        return any(term in haystack for term in terms), f"无诊断包含 {value}"
    if field == "icu":
        exists = db.scalar(select(ICUStay.id).where(ICUStay.patient_id == patient.patient_id).limit(1))
        return exists is not None, "无 ICU 记录"
    if field in {"has_lab", "lab_flag"}:
        query = select(Event).where(Event.patient_id == patient.patient_id, Event.event_type == "lab")
        term = str(value).strip().lower()
        concepts = db.scalars(select(Concept).where(Concept.category == "lab")).all()
        matching_ids = [item.concept_id for item in concepts
                        if term in item.display_name.lower() or term in " ".join(item.synonyms).lower()
                        or term in item.concept_id.lower()]
        if matching_ids:
            query = query.where(Event.concept_id.in_(matching_ids))
        elif term:
            query = query.where(Event.display_name.ilike(f"%{term}%"))
        if field == "lab_flag" or rule.operator == "abnormal":
            query = query.where(Event.flag.is_not(None), Event.flag != "")
        exists = db.scalar(query.limit(1))
        return exists is not None, "无符合条件的检验"
    return True, ""


def evaluate_cohort(
    db: Session, *, rules: list[CohortRule], allowed_patient_ids: set[str] | None,
    name: str = "未命名队列", description: str = "", cohort_id: str = "COHORT-ADHOC",
    persist_definition: bool = True,
) -> dict:
    query = select(Patient)
    if allowed_patient_ids is not None:
        if not allowed_patient_ids:
            patients = []
        else:
            patients = list(db.scalars(query.where(Patient.patient_id.in_(allowed_patient_ids)).order_by(Patient.patient_id)))
    else:
        patients = list(db.scalars(query.order_by(Patient.patient_id)))

    steps = [{
        "index": 0, "label": "初始授权患者集合", "field": "all", "value": None,
        "input_count": len(patients), "excluded_count": 0, "remaining_count": len(patients),
    }]
    remaining = patients
    matched: dict[str, list[str]] = {patient.patient_id: [] for patient in patients}
    for index, rule in enumerate(rules):
        next_remaining = []
        excluded = 0
        for patient in remaining:
            ok, _reason = matches_rule(db, patient, rule)
            if ok:
                next_remaining.append(patient)
                matched[patient.patient_id].append(rule.field)
            else:
                excluded += 1
        steps.append({
            "index": index + 1, "label": rule_label(rule, index), "field": rule.field,
            "value": rule.value, "operator": rule.operator,
            "input_count": len(remaining), "excluded_count": excluded,
            "remaining_count": len(next_remaining),
        })
        remaining = next_remaining

    member_ids = [patient.patient_id for patient in remaining]
    gender = Counter(patient.gender or "未知" for patient in remaining)
    age_bands = Counter()
    for patient in remaining:
        age = patient.anchor_age or 0
        band = "<40" if age < 40 else "40–59" if age < 60 else "60–74" if age < 75 else "≥75"
        age_bands[band] += 1
    diagnosis_counter = Counter()
    for patient in remaining:
        for diagnosis in (patient.primary_diagnosis or "未记录").split("；"):
            if diagnosis:
                diagnosis_counter[diagnosis[:48]] += 1
    distribution = {
        "gender": [{"name": key, "value": value} for key, value in gender.most_common()],
        "age_bands": [{"name": key, "value": age_bands[key]} for key in ["<40", "40–59", "60–74", "≥75"] if age_bands[key]],
        "diagnoses": [{"name": key, "value": value} for key, value in diagnosis_counter.most_common(12)],
        "synthetic": sum(1 for patient in remaining if patient.is_synthetic),
        "mimic": sum(1 for patient in remaining if not patient.is_synthetic),
    }
    canonical = str([rule.model_dump() for rule in rules]).encode()
    rules_hash = hashlib.sha256(canonical).hexdigest()
    definition_hash = hashlib.sha256(f"{cohort_id}|{name}".encode()).hexdigest()[:6]
    snapshot_id = "SNAP-" + rules_hash[:16] + "-" + definition_hash

    snapshot = db.scalar(select(CohortSnapshot).where(CohortSnapshot.snapshot_id == snapshot_id))
    if persist_definition:
        if not snapshot:
            snapshot = CohortSnapshot(snapshot_id=snapshot_id, cohort_id=cohort_id, rules_hash=rules_hash,
                                      patient_count=len(remaining), steps=steps, distribution=distribution)
            db.add(snapshot)
            db.flush()
        else:
            for old_member in db.scalars(select(CohortMember).where(CohortMember.snapshot_id == snapshot_id)):
                db.delete(old_member)
            db.flush()
        for patient in remaining:
            db.add(CohortMember(snapshot_id=snapshot_id, patient_id=patient.patient_id,
                                remained_at_step=len(rules), matched_rules=matched[patient.patient_id]))
        db.commit()
    return {
        "snapshot_id": snapshot_id, "cohort_id": cohort_id, "name": name, "description": description,
        "rules": [rule.model_dump() for rule in rules], "rules_hash": rules_hash,
        "patient_count": len(remaining),
        "created_at": (snapshot.created_at if snapshot is not None else datetime.now()).isoformat(timespec="minutes"),
        "steps": steps, "distribution": distribution,
        "members": patients_summaries(db, remaining),
        "notice": "年龄采用 MIMIC anchor_age；诊断中文关键词通过本地常见英文字表扩展。计数仅限当前账号授权范围；队列用于研究探索，不构成临床结论。",
    }
