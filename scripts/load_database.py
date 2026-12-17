#!/usr/bin/env python3
"""Build the local MedTrace database from the audited MIMIC subset and synthetic cases."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models import (  # noqa: E402
    Claim, ClaimEvidence, Concept, Encounter, Evidence, Event, ICUStay,
    Patient, PatientGrant, ReviewAction, User,
)
from app.security import hash_password  # noqa: E402
from sqlalchemy import select  # noqa: E402

MIMIC = ROOT / "dataset" / "mimic_subset"
PROCESSED = ROOT / "dataset" / "processed"

LAB_CONCEPTS = {
    "50912": ("LOINC:2160-0", "肌酐", "mg/dL", 0.5, 1.2, "umol", 88.4, "μmol/L"),
    "51006": ("LOINC:3094-0", "尿素氮", "mg/dL", 7, 20, "bun", 0.357, "mmol/L"),
    "50931": ("LOINC:2345-7", "葡萄糖", "mg/dL", 70, 100, "glucose", 0.0555, "mmol/L"),
    "50971": ("LOINC:2823-3", "钾", "mEq/L", 3.5, 5.2, "identity", 1, "mmol/L"),
    "50983": ("LOINC:2951-2", "钠", "mEq/L", 135, 145, "identity", 1, "mmol/L"),
    "50902": ("LOINC:2075-0", "氯", "mEq/L", 96, 106, "identity", 1, "mmol/L"),
    "50882": ("LOINC:1963-8", "碳酸氢盐", "mEq/L", 22, 29, "identity", 1, "mmol/L"),
    "51222": ("LOINC:718-7", "血红蛋白", "g/dL", 12, 17.5, "identity", 1, "g/dL"),
    "51221": ("LOINC:4544-3", "红细胞压积", "%", 36, 50, "identity", 1, "%"),
    "51265": ("LOINC:777-3", "血小板", "K/uL", 150, 400, "identity", 1, "×10⁹/L"),
    "51301": ("LOINC:6690-2", "白细胞", "K/uL", 4, 11, "identity", 1, "×10⁹/L"),
    "50960": ("LOINC:19123-9", "镁", "mg/dL", 1.5, 2.5, "identity", 1, "mg/dL"),
    "50893": ("LOINC:17861-6", "总钙", "mg/dL", 8.5, 10.5, "identity", 1, "mg/dL"),
    "50970": ("LOINC:2777-1", "磷酸盐", "mg/dL", 2.5, 4.5, "identity", 1, "mg/dL"),
    "50863": ("LOINC:2157-6", "肌酸激酶", "IU/L", 30, 200, "identity", 1, "IU/L"),
    "50910": ("LOINC:13969-1", "肌酸激酶同工酶", "ng/mL", 0, 5, "identity", 1, "ng/mL"),
    "50861": ("LOINC:1742-6", "丙氨酸氨基转移酶", "IU/L", 7, 56, "identity", 1, "IU/L"),
    "50878": ("LOINC:1925-7", "天冬氨酸氨基转移酶", "IU/L", 10, 40, "identity", 1, "IU/L"),
    "50885": ("LOINC:1975-2", "总胆红素", "mg/dL", 0.2, 1.2, "identity", 1, "mg/dL"),
    "50924": ("LOINC:1751-7", "白蛋白", "g/dL", 3.5, 5, "identity", 1, "g/dL"),
    "51003": ("LOINC:3094-0", "尿素氮", "mg/dL", 7, 20, "bun", 0.357, "mmol/L"),
}

CHART_CONCEPTS = {
    "220045": ("LOINC:8867-4", "心率", "bpm", 60, 100, "identity", 1, "次/分"),
    "220050": ("LOINC:8480-6", "动脉收缩压", "mmHg", 90, 140, "identity", 1, "mmHg"),
    "220051": ("LOINC:8462-4", "动脉舒张压", "mmHg", 60, 90, "identity", 1, "mmHg"),
    "220179": ("LOINC:8480-6", "无创收缩压", "mmHg", 90, 140, "identity", 1, "mmHg"),
    "220180": ("LOINC:8462-4", "无创舒张压", "mmHg", 60, 90, "identity", 1, "mmHg"),
    "220210": ("LOINC:9279-1", "呼吸频率", "insp/min", 12, 20, "identity", 1, "次/分"),
    "220277": ("LOINC:2708-6", "血氧饱和度", "%", 95, 100, "identity", 1, "%"),
    "223762": ("LOINC:8310-5", "体温（摄氏）", "°C", 36, 37.5, "identity", 1, "°C"),
    "223761": ("LOINC:8310-5", "体温（华氏）", "°F", 96.8, 99.5, "fahrenheit", 1, "°C"),
    "226512": ("LOINC:29463-7", "体重", "kg", None, None, "identity", 1, "kg"),
}

OUTPUT_CONCEPTS = {
    "226559": "尿量（导尿管）",
    "226560": "尿量（自主排尿）",
    "226561": "尿量",
    "226584": "尿量（粪便管）",
    "227510": "尿量（导尿管）",
}

EVENT_LABELS = {
    "lab": "检验", "vital": "监护", "diagnosis": "诊断", "procedure": "操作",
    "medication": "用药", "intake_output": "出入量", "encounter": "就诊", "note": "病程",
}


def dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def fnum(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
        return number if number == number and abs(number) < 1e12 else None
    except (ValueError, TypeError):
        return None


def read_rows(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normalized(item: str, value: float, unit: str | None, mapping: tuple):
    _cid, _name, source_unit, low, high, method, factor, target_unit = mapping
    if method == "umol" and (unit or source_unit).lower().startswith("mg/dl"):
        return value * 88.4, target_unit
    if method == "bun" and (unit or source_unit).lower() == "mg/dl":
        return value * 0.357, target_unit
    if method == "glucose" and (unit or source_unit).lower() == "mg/dl":
        return value * 0.0555, target_unit
    if method == "fahrenheit":
        return (value - 32) * 5 / 9, "°C"
    return value, unit or target_unit


def make_concepts(db) -> None:
    seen_concepts: set[str] = set()
    for item, mapping in {**LAB_CONCEPTS, **CHART_CONCEPTS}.items():
        cid, name, unit, low, high, _method, _factor, norm_unit = mapping
        if cid in seen_concepts:
            continue
        seen_concepts.add(cid)
        existing = db.query(Concept).filter_by(concept_id=cid).first()
        synonyms = [name, cid.split(":")[-1]]
        if name == "肌酐":
            synonyms += ["creatinine", "Cr", "肌酐趋势", "肾功能"]
        elif name == "葡萄糖":
            synonyms += ["glucose", "血糖"]
        elif name == "血红蛋白":
            synonyms += ["hemoglobin", "Hb", "贫血"]
        elif name == "白细胞":
            synonyms += ["WBC", "白细胞计数", "感染指标"]
        elif name == "心率":
            synonyms += ["heart rate", "HR"]
        elif name == "血氧饱和度":
            synonyms += ["SpO2", "血氧", "氧饱和度"]
        values = dict(system=cid.split(":")[0], code=cid.split(":")[1], version=settings.concept_version,
                      display_name=name, category="lab" if item in LAB_CONCEPTS else "vital",
                      unit=norm_unit, ref_low=low, ref_high=high, synonyms=synonyms)
        if existing:
            for key, value in values.items():
                setattr(existing, key, value)
        else:
            db.add(Concept(concept_id=cid, **values))
    for item, name in OUTPUT_CONCEPTS.items():
        cid = f"MIMIC-OUT:{item}"
        if not db.query(Concept).filter_by(concept_id=cid).first():
            db.add(Concept(concept_id=cid, system="MIMIC_LOCAL", code=item,
                           version=settings.concept_version, display_name=name,
                           category="output", unit="mL", synonyms=[name, "尿量", "urine output"]))
    db.commit()


def load_mimic(db) -> dict:
    stats: Counter = Counter()
    quality: list[dict] = []
    patients: dict[str, Patient] = {}
    admissions: dict[str, Encounter] = {}
    stays: dict[str, ICUStay] = {}

    for row in read_rows(MIMIC / "hosp/patients.csv"):
        pid = f"P-{row['subject_id']}"
        patient = Patient(
            patient_id=pid, source_subject_id=row["subject_id"], gender=row["gender"],
            anchor_age=int(row["anchor_age"]), anchor_year=int(row["anchor_year"]),
            anchor_year_group=row["anchor_year_group"], dod=dt(row["dod"]),
            dataset="MIMIC-IV v3.1 · 本地子集", is_synthetic=False,
            display_label=f"MIMIC 患者 {row['subject_id']}",
        )
        db.add(patient)
        patients[row["subject_id"]] = patient
        stats["patients"] += 1
    db.flush()

    for row in read_rows(MIMIC / "hosp/admissions.csv"):
        if row["subject_id"] not in patients:
            continue
        eid = f"ENC-{row['hadm_id']}"
        encounter = Encounter(
            encounter_id=eid, patient_id=f"P-{row['subject_id']}", source_hadm_id=row["hadm_id"],
            admittime=dt(row["admittime"]), dischtime=dt(row["dischtime"]),
            deathtime=dt(row["deathtime"]), admission_type=row["admission_type"],
            admission_location=row["admission_location"], discharge_location=row["discharge_location"],
            insurance=row["insurance"], language=row["language"], marital_status=row["marital_status"],
            race=row["race"], hospital_expire_flag=row["hospital_expire_flag"] == "1",
        )
        db.add(encounter)
        admissions[row["hadm_id"]] = encounter
        stats["admissions"] += 1
    db.flush()

    for row in read_rows(MIMIC / "icu/icustays.csv"):
        if row["subject_id"] not in patients:
            continue
        stay = ICUStay(
            stay_id=f"ICU-{row['stay_id']}", patient_id=f"P-{row['subject_id']}",
            encounter_id=f"ENC-{row['hadm_id']}", first_careunit=row["first_careunit"],
            last_careunit=row["last_careunit"], intime=dt(row["intime"]), outtime=dt(row["outtime"]),
            los=fnum(row["los"]),
        )
        db.add(stay)
        stays[row["stay_id"]] = stay
        if row["hadm_id"] in admissions:
            admissions[row["hadm_id"]].stay_count += 1
        stats["icu_stays"] += 1
    db.flush()

    icd_titles = {}
    for row in read_rows(MIMIC / "hosp/d_icd_diagnoses.csv"):
        icd_titles[(row["icd_version"], row["icd_code"])] = row["long_title"]

    diagnoses_by_patient: defaultdict[str, list[str]] = defaultdict(list)
    for row in read_rows(MIMIC / "hosp/diagnoses_icd.csv"):
        if row["subject_id"] not in patients:
            continue
        hadm = row["hadm_id"]
        encounter = admissions.get(hadm)
        if not encounter:
            stats["orphan_diagnoses"] += 1
            continue
        title = icd_titles.get((row["icd_version"], row["icd_code"]), f"ICD {row['icd_code']}")
        cid = f"ICD-{row['icd_version']}:{row['icd_code']}"
        eid = f"EVT-DX-{row['subject_id']}-{hadm}-{row['seq_num']}"
        evidence_id = f"EVID-DX-{row['subject_id']}-{hadm}-{row['seq_num']}"
        db.add_all([
            Event(event_id=eid, patient_id=f"P-{row['subject_id']}", encounter_id=f"ENC-{hadm}",
                  event_type="diagnosis", event_time=encounter.admittime, time_precision="encounter",
                  display_name=title, concept_id=cid, status="documented",
                  source_table="diagnoses_icd", source_id=f"{hadm}:{row['seq_num']}",
                  evidence_ref=evidence_id, extraction_method="structured_etl",
                  details={"icd_code": row["icd_code"], "icd_version": row["icd_version"],
                           "seq_num": int(row["seq_num"]), "time_semantics": "admission_linked_not_onset"}),
            Evidence(evidence_id=evidence_id, patient_id=f"P-{row['subject_id']}",
                     encounter_id=f"ENC-{hadm}", event_id=eid, source_table="diagnoses_icd",
                     source_id=f"{hadm}:{row['seq_num']}", source_version=settings.source_version,
                     record_time=encounter.admittime, title=f"诊断记录 · ICD-{row['icd_version']} {row['icd_code']}",
                     excerpt=f"{title}（住院诊断序号 {row['seq_num']}；诊断记录关联入院时间，不代表确诊或起病时间。）",
                     locator={"hadm_id": hadm, "seq_num": row["seq_num"], "icd_code": row["icd_code"]},
                     content_hash=hashlib.sha256(f"{eid}:{title}".encode()).hexdigest()),
        ])
        if int(row["seq_num"]) <= 3:
            diagnoses_by_patient[f"P-{row['subject_id']}"].append(title)
        stats["diagnoses"] += 1
    db.flush()

    for pid, titles in diagnoses_by_patient.items():
        patients[pid[2:]].primary_diagnosis = "；".join(titles[:2])

    # Admission/discharge and ICU interval events.
    for hadm, encounter in admissions.items():
        for suffix, time, name, status in [
            ("ADM", encounter.admittime, "入院", "completed"),
            ("DIS", encounter.dischtime, "出院", "completed"),
        ]:
            if not time:
                continue
            eid = f"EVT-ENC-{hadm}-{suffix}"
            db.add(Event(event_id=eid, patient_id=encounter.patient_id, encounter_id=encounter.encounter_id,
                         event_type="encounter", event_time=time, display_name=name, status=status,
                         source_table="admissions", source_id=f"{hadm}:{suffix}",
                         evidence_ref=f"EVID-ENC-{hadm}-{suffix}", time_precision="minute",
                         details={"admission_type": encounter.admission_type,
                                  "discharge_location": encounter.discharge_location}))
    for stay_id, stay in stays.items():
        eid = f"EVT-ICU-{stay_id}"
        db.add(Event(event_id=eid, patient_id=stay.patient_id, encounter_id=stay.encounter_id,
                     stay_id=stay.stay_id, event_type="encounter", event_time=stay.intime,
                     end_time=stay.outtime, display_name=f"ICU · {stay.first_careunit or '重症监护'}",
                     source_table="icustays", source_id=stay_id, evidence_ref=f"EVID-ICU-{stay_id}",
                     status="completed", details={"los_days": stay.los}))

    lab_items = set(LAB_CONCEPTS)
    for row in read_rows(MIMIC / "hosp/labevents.csv"):
        if row["subject_id"] not in patients or row["itemid"] not in lab_items:
            continue
        value = fnum(row["valuenum"])
        if value is None or not row["charttime"]:
            continue
        mapping = LAB_CONCEPTS[row["itemid"]]
        cid, name, source_unit, default_low, default_high, _method, _factor, norm_unit = mapping
        low, high = fnum(row["ref_range_lower"]), fnum(row["ref_range_upper"])
        if low is None:
            low = default_low
        if high is None:
            high = default_high
        raw_unit = row["valueuom"] or source_unit
        norm_value, normalized_unit = normalized(row["itemid"], value, raw_unit, mapping)
        flag = row["flag"] or ("abnormal" if (low is not None and value < low) or (high is not None and value > high) else None)
        eid = f"EVT-LAB-{row['labevent_id']}"
        evidence_id = f"EVID-LAB-{row['labevent_id']}"
        db.add_all([
            Event(event_id=eid, patient_id=f"P-{row['subject_id']}",
                  encounter_id=f"ENC-{row['hadm_id']}" if row["hadm_id"] else None,
                  event_type="lab", event_time=dt(row["charttime"]), display_name=name, concept_id=cid,
                  value_num=value, value_text=row["value"], value_unit=raw_unit,
                  normalized_value=norm_value, normalized_unit=normalized_unit,
                  ref_low=low, ref_high=high, flag=flag, source_table="labevents",
                  source_id=row["labevent_id"], evidence_ref=evidence_id,
                  details={"specimen_id": row["specimen_id"], "itemid": row["itemid"],
                           "storetime": row["storetime"], "priority": row["priority"]}),
            Evidence(evidence_id=evidence_id, patient_id=f"P-{row['subject_id']}",
                     encounter_id=f"ENC-{row['hadm_id']}" if row["hadm_id"] else None,
                     event_id=eid, source_table="labevents", source_id=row["labevent_id"],
                     source_version=settings.source_version, record_time=dt(row["charttime"]),
                     title=f"{name} · 原始检验记录",
                     excerpt=f"{row['value']} {raw_unit}".strip() + (f"；参考范围 {low:g}–{high:g} {raw_unit}" if low is not None and high is not None else ""),
                     locator={"labevent_id": row["labevent_id"], "specimen_id": row["specimen_id"],
                              "itemid": row["itemid"], "charttime": row["charttime"], "storetime": row["storetime"]},
                     content_hash=hashlib.sha256(f"{eid}:{row['value']}:{row['charttime']}".encode()).hexdigest()),
        ])
        stats["lab_events"] += 1
        if stats["lab_events"] % 5000 == 0:
            db.commit()
            db.expunge_all()

    chart_items = set(CHART_CONCEPTS)
    for source_row_number, row in enumerate(read_rows(MIMIC / "icu/chartevents.csv"), start=2):
        if row["subject_id"] not in patients or row["itemid"] not in chart_items:
            continue
        value = fnum(row["valuenum"])
        if value is None or not row["charttime"]:
            continue
        mapping = CHART_CONCEPTS[row["itemid"]]
        cid, name, source_unit, low, high, _method, _factor, norm_unit = mapping
        raw_unit = row["valueuom"] or source_unit
        norm_value, normalized_unit = normalized(row["itemid"], value, raw_unit, mapping)
        eid = f"EVT-VITAL-{row['subject_id']}-{row['stay_id']}-{row['charttime'].replace('-', '').replace(':', '').replace(' ', '')}-{row['itemid']}"
        # Duplicate chart rows can share the above key; include a digest of value/storetime.
        eid += "-" + hashlib.sha1(f"{row['value']}|{row['storetime']}|{row.get('caregiver_id', '')}".encode()).hexdigest()[:10]
        eid += f"-r{source_row_number}"
        evidence_id = f"EVID-{eid[4:]}"
        db.add_all([
            Event(event_id=eid, patient_id=f"P-{row['subject_id']}", encounter_id=f"ENC-{row['hadm_id']}",
                  stay_id=f"ICU-{row['stay_id']}", event_type="vital", event_time=dt(row["charttime"]),
                  display_name=name, concept_id=cid, value_num=value, value_text=row["value"],
                  value_unit=raw_unit, normalized_value=norm_value, normalized_unit=normalized_unit,
                  ref_low=low, ref_high=high, flag="abnormal" if row["warning"] == "1" else None,
                  source_table="chartevents", source_id=eid.removeprefix("EVT-VITAL-"), evidence_ref=evidence_id,
                  details={"itemid": row["itemid"], "storetime": row["storetime"]}),
            Evidence(evidence_id=evidence_id, patient_id=f"P-{row['subject_id']}",
                     encounter_id=f"ENC-{row['hadm_id']}", event_id=eid, source_table="chartevents",
                     source_id=eid.removeprefix("EVT-VITAL-"), source_version=settings.source_version,
                     record_time=dt(row["charttime"]), title=f"{name} · 监护记录",
                     excerpt=f"{row['value']} {raw_unit}".strip(),
                     locator={"stay_id": row["stay_id"], "itemid": row["itemid"], "charttime": row["charttime"]},
                     content_hash=hashlib.sha256(eid.encode()).hexdigest()),
        ])
        stats["vital_events"] += 1
        if stats["vital_events"] % 5000 == 0:
            db.commit()
            db.expunge_all()

    for source_row_number, row in enumerate(read_rows(MIMIC / "icu/outputevents.csv"), start=2):
        if row["subject_id"] not in patients or row["itemid"] not in OUTPUT_CONCEPTS:
            continue
        value = fnum(row["value"])
        if value is None or not row["charttime"]:
            continue
        item = row["itemid"]
        name = OUTPUT_CONCEPTS.get(item, f"出入量项目 {item}")
        cid = f"MIMIC-OUT:{item}"
        if not db.query(Concept).filter_by(concept_id=cid).first():
            db.add(Concept(concept_id=cid, system="MIMIC_LOCAL", code=item, version=settings.concept_version,
                           display_name=name, category="output", unit=row["valueuom"] or "mL",
                           synonyms=[name, "出入量"]))
        eid = f"EVT-OUT-{row['subject_id']}-{row['stay_id']}-{row['charttime'].replace('-', '').replace(':', '').replace(' ', '')}-{item}-{value}"
        eid += "-" + hashlib.sha1(f"{row['storetime']}|{row.get('caregiver_id', '')}".encode()).hexdigest()[:8]
        eid += f"-r{source_row_number}"
        db.add(Event(event_id=eid, patient_id=f"P-{row['subject_id']}", encounter_id=f"ENC-{row['hadm_id']}",
                     stay_id=f"ICU-{row['stay_id']}", event_type="intake_output", event_time=dt(row["charttime"]),
                     display_name=name, concept_id=cid, value_num=value, value_unit=row["valueuom"],
                     normalized_value=value, normalized_unit=row["valueuom"], source_table="outputevents",
                     source_id=eid, evidence_ref=f"EVID-{eid[4:]}", details={"itemid": item}))
        stats["output_events"] += 1

    db.commit()
    quality.append({"check": "selected_patients", "actual": len(patients), "status": "pass"})
    quality.append({"check": "orphan_diagnoses", "actual": stats["orphan_diagnoses"], "status": "pass"})
    return dict(stats)


def add_synthetic(db) -> None:
    if db.query(Patient).filter_by(patient_id="P-SYNTH-0001").first():
        return
    synthetic = [
        dict(pid="P-SYNTH-0001", name="演示患者 · 陈某", age=68, gender="M", diagnosis="肺部感染；肌酐变化待评估"),
        dict(pid="P-SYNTH-0002", name="演示患者 · 林某", age=54, gender="F", diagnosis="2 型糖尿病；高血压"),
        dict(pid="P-SYNTH-0003", name="演示患者 · 周某", age=72, gender="M", diagnosis="脓毒症恢复；急性肾损伤"),
        dict(pid="P-SYNTH-0004", name="演示患者 · 吴某", age=45, gender="F", diagnosis="社区获得性肺炎"),
    ]
    base = datetime(2026, 3, 1, 8, 0)
    for index, spec in enumerate(synthetic):
        pid = spec["pid"]
        admit = base.replace(day=1 + index)
        discharge = admit.replace(day=10 + index)
        db.add(Patient(patient_id=pid, source_subject_id=None, gender=spec["gender"], anchor_age=spec["age"],
                       anchor_year=2026, dataset="内置合成演示数据", is_synthetic=True,
                       display_label=spec["name"], primary_diagnosis=spec["diagnosis"]))
        eid = f"ENC-SYNTH-{index + 1:04d}"
        db.add(Encounter(encounter_id=eid, patient_id=pid, source_hadm_id=None, admittime=admit,
                         dischtime=discharge, admission_type="EW EMER.", admission_location="急诊",
                         discharge_location="家庭", insurance="演示医保", language="中文",
                         marital_status="已婚", race="合成", stay_count=1))
        db.flush()
        db.add(Event(event_id=f"{pid}-ADM", patient_id=pid, encounter_id=eid, event_type="encounter",
                     event_time=admit, display_name="入院（合成）", source_table="synthetic_encounter",
                     source_id="adm", evidence_ref=f"EVID-{pid}-ADM", review_status="approved",
                     details={"synthetic": True}))
        db.add(Event(event_id=f"{pid}-DIS", patient_id=pid, encounter_id=eid, event_type="encounter",
                     event_time=discharge, display_name="出院（合成）", source_table="synthetic_encounter",
                     source_id="dis", evidence_ref=f"EVID-{pid}-DIS", details={"synthetic": True}))
        diagnoses = [spec["diagnosis"].split("；")[0], "高血压" if index % 2 == 0 else "2 型糖尿病"]
        for dx_index, diagnosis in enumerate(diagnoses):
            cid = f"SYNTH-CONCEPT:DX-{index}-{dx_index}"
            if not db.query(Concept).filter_by(concept_id=cid).first():
                db.add(Concept(concept_id=cid, system="SYNTH", code=f"DX{index}{dx_index}",
                               version=settings.concept_version, display_name=diagnosis,
                               category="diagnosis", synonyms=[diagnosis]))
            event_id = f"{pid}-DX-{dx_index}"
            evidence_id = f"EVID-{event_id}"
            db.add_all([
                Event(event_id=event_id, patient_id=pid, encounter_id=eid, event_type="diagnosis",
                      event_time=admit, time_precision="encounter", display_name=diagnosis, concept_id=cid,
                      status="documented", source_table="synthetic_diagnosis", source_id=str(dx_index),
                      evidence_ref=evidence_id, details={"synthetic": True, "time_semantics": "admission_linked"}),
                Evidence(evidence_id=evidence_id, patient_id=pid, encounter_id=eid, event_id=event_id,
                         source_table="synthetic_diagnosis", source_id=str(dx_index), source_version="synthetic-v1",
                         record_time=admit, title="合成诊断记录", excerpt=f"入院诊断：{diagnosis}。此记录仅用于系统演示。",
                         locator={"synthetic": True}, content_hash=hashlib.sha256(event_id.encode()).hexdigest()),
            ])

    pid = "P-SYNTH-0001"
    eid = "ENC-SYNTH-0001"
    admit = base
    # Creatinine sequence mirrors the worked example in the project research report.
    for day, value in [(2, 1.0), (4, 1.4), (6, 1.9), (8, 1.3)]:
        time = datetime(2026, 3, day, 6, 0)
        event_id = f"EVT-SYNTH-CR-{day:02d}"
        evidence_id = f"EVID-SYNTH-CR-{day:02d}"
        normalized_value = value * 88.4
        db.add_all([
            Event(event_id=event_id, patient_id=pid, encounter_id=eid, event_type="lab",
                  event_time=time, display_name="肌酐", concept_id="LOINC:2160-0", value_num=value,
                  value_unit="mg/dL", normalized_value=normalized_value, normalized_unit="μmol/L",
                  ref_low=0.5, ref_high=1.2, flag="high" if value > 1.2 else None,
                  source_table="synthetic_labevents", source_id=f"CR-{day}", evidence_ref=evidence_id,
                  details={"synthetic": True}),
            Evidence(evidence_id=evidence_id, patient_id=pid, encounter_id=eid, event_id=event_id,
                     source_table="synthetic_labevents", source_id=f"CR-{day}", source_version="synthetic-v1",
                     record_time=time, title="合成肌酐检验", excerpt=f"肌酐 {value:.1f} mg/dL（{normalized_value:.1f} μmol/L），参考范围 0.5–1.2 mg/dL。",
                     locator={"synthetic": True, "charttime": time.isoformat()},
                     content_hash=hashlib.sha256(event_id.encode()).hexdigest()),
        ])
    other_labs = [
        (2, "LOINC:6690-2", "白细胞", 12.8, "×10⁹/L", 4, 11),
        (4, "LOINC:6690-2", "白细胞", 15.2, "×10⁹/L", 4, 11),
        (6, "LOINC:6690-2", "白细胞", 11.6, "×10⁹/L", 4, 11),
        (3, "LOINC:2345-7", "葡萄糖", 8.6, "mmol/L", 3.9, 6.1),
        (5, "LOINC:2345-7", "葡萄糖", 7.4, "mmol/L", 3.9, 6.1),
        (4, "LOINC:2823-3", "钾", 4.8, "mmol/L", 3.5, 5.2),
    ]
    for day, cid, name, value, unit, low, high in other_labs:
        time = datetime(2026, 3, day, 6, 0)
        event_id = f"EVT-SYNTH-LAB-{day}-{cid.split(':')[1]}"
        evidence_id = f"EVID-{event_id}"
        db.add(Event(event_id=event_id, patient_id=pid, encounter_id=eid, event_type="lab", event_time=time,
                     display_name=name, concept_id=cid, value_num=value, value_unit=unit,
                     normalized_value=value, normalized_unit=unit, ref_low=low, ref_high=high,
                     flag="high" if value > high else None, source_table="synthetic_labevents",
                     source_id=event_id, evidence_ref=evidence_id, details={"synthetic": True}))
        db.add(Evidence(evidence_id=evidence_id, patient_id=pid, encounter_id=eid, event_id=event_id,
                        source_table="synthetic_labevents", source_id=event_id, source_version="synthetic-v1",
                        record_time=time, title=f"合成{name}检验", excerpt=f"{name} {value} {unit}；参考范围 {low}–{high} {unit}。",
                        locator={"synthetic": True}, content_hash=hashlib.sha256(event_id.encode()).hexdigest()))

    medication_intervals = [
        ("VANC", "万古霉素", datetime(2026, 3, 2, 8), datetime(2026, 3, 6, 8), "1 g · 静脉滴注 · 每 12 小时"),
        ("FLUID", "0.9% 氯化钠补液", datetime(2026, 3, 1, 10), datetime(2026, 3, 3, 10), "500 mL · 静脉滴注"),
        ("INSULIN", "甘精胰岛素", datetime(2026, 3, 2, 21), datetime(2026, 3, 8, 21), "8 IU · 皮下注射 · 每晚"),
    ]
    for code, name, start, end, dose in medication_intervals:
        event_id = f"EVT-SYNTH-MED-{code}"
        evidence_id = f"EVID-{event_id}"
        cid = f"RXNORM-SYNTH:{code}"
        if not db.query(Concept).filter_by(concept_id=cid).first():
            db.add(Concept(concept_id=cid, system="RXNORM_SYNTH", code=code, version="synthetic-v1",
                           display_name=name, category="medication", synonyms=[name, code.lower()]))
        db.add(Event(event_id=event_id, patient_id=pid, encounter_id=eid, event_type="medication",
                     event_time=start, end_time=end, display_name=name, concept_id=cid, value_text=dose,
                     status="completed", source_table="synthetic_medications", source_id=code,
                     evidence_ref=evidence_id, details={"synthetic": True, "dose": dose, "route": "见医嘱文本"}))
        db.add(Evidence(evidence_id=evidence_id, patient_id=pid, encounter_id=eid, event_id=event_id,
                        source_table="synthetic_medications", source_id=code, source_version="synthetic-v1",
                        record_time=start, title=f"合成用药医嘱 · {name}", excerpt=f"{name}：{dose}；{start:%Y-%m-%d %H:%M} 至 {end:%Y-%m-%d %H:%M}。",
                        locator={"synthetic": True}, content_hash=hashlib.sha256(event_id.encode()).hexdigest()))
    procedure_start = datetime(2026, 3, 3, 14, 30)
    procedure_id = "EVT-SYNTH-OP-01"
    db.add(Event(event_id=procedure_id, patient_id=pid, encounter_id=eid, event_type="procedure",
                 event_time=procedure_start, end_time=procedure_start.replace(hour=16), display_name="床旁超声检查",
                 concept_id="SNOMED-SYNTH:US", status="completed", source_table="synthetic_procedures",
                 source_id="OP-01", evidence_ref="EVID-SYNTH-OP-01", details={"synthetic": True}))
    db.add(Evidence(evidence_id="EVID-SYNTH-OP-01", patient_id=pid, encounter_id=eid, event_id=procedure_id,
                    source_table="synthetic_procedures", source_id="OP-01", source_version="synthetic-v1",
                    record_time=procedure_start, title="合成操作记录 · 床旁超声",
                    excerpt="2026-03-03 14:30 行床旁超声检查，操作过程顺利。此记录为演示数据。",
                    locator={"synthetic": True}, content_hash=hashlib.sha256(procedure_id.encode()).hexdigest()))

    note_time = datetime(2026, 3, 5, 9, 0)
    note_text = ("病程记录（合成）：患者今日咳嗽、咳痰，考虑肺部感染，继续抗感染治疗。"
                 "患者否认既往慢性肾脏疾病史。近两日尿量尚可，复查肌酐呈上升趋势，需结合容量状态、"
                 "感染及合并用药动态评估。")
    note_event = "EVT-SYNTH-NOTE-01"
    db.add(Event(event_id=note_event, patient_id=pid, encounter_id=eid, event_type="note", event_time=note_time,
                 display_name="首次主治医师查房记录", source_table="synthetic_notes", source_id="NOTE-01",
                 evidence_ref="EVID-SYNTH-NOTE-01", extraction_method="synthetic_note",
                 details={"synthetic": True, "document_type": "progress_note"}))
    db.add(Evidence(evidence_id="EVID-SYNTH-NOTE-01", patient_id=pid, encounter_id=eid, event_id=note_event,
                    source_table="synthetic_notes", source_id="NOTE-01", source_version="synthetic-v1",
                    record_time=note_time, title="首次主治医师查房记录（合成）", excerpt=note_text,
                    locator={"synthetic": True, "sections": [{"heading": "病程记录", "start": 0, "end": len(note_text)}]},
                    content_hash=hashlib.sha256(note_text.encode()).hexdigest()))

    claims = [
        ("CLAIM-CR-RISE", "observation", "3 月 2 日至 3 月 6 日肌酐由 88.4 升至 167.96 μmol/L，呈持续上升。", "pending", 0.91,
         [("EVID-SYNTH-CR-02", "supports"), ("EVID-SYNTH-CR-04", "supports"), ("EVID-SYNTH-CR-06", "supports")]),
        ("CLAIM-CR-FALL", "observation", "3 月 6 日至 3 月 8 日肌酐由 167.96 降至 114.92 μmol/L。", "approved", 0.95,
         [("EVID-SYNTH-CR-06", "supports"), ("EVID-SYNTH-CR-08", "supports")]),
        ("CLAIM-CKD", "hypothesis", "患者存在既往慢性肾脏疾病。", "pending", 0.38,
         [("EVID-SYNTH-NOTE-01", "contradicts"), ("EVID-SYNTH-CR-06", "supports")]),
        ("CLAIM-INFECTION", "clinical", "病程记录提示肺部感染，需结合其他检查由临床医生确认。", "pending", 0.76,
         [("EVID-SYNTH-NOTE-01", "supports")]),
    ]
    db.flush()
    for claim_id, kind, text, status, confidence, links in claims:
        db.add(Claim(claim_id=claim_id, patient_id=pid, claim_type=kind, text=text, status=status,
                     confidence=confidence, model_version="deterministic-demo-v1"))
    db.flush()
    existing_evidence = set(db.scalars(select(Evidence.evidence_id)).all())
    missing = [evidence_id for _, _, _, _, _, links in claims for evidence_id, _ in links
               if evidence_id not in existing_evidence]
    if missing:
        raise RuntimeError(f"Synthetic claim evidence references missing rows: {sorted(set(missing))}")
    for claim_id, kind, text, status, confidence, links in claims:
        for evidence_id, polarity in links:
            db.add(ClaimEvidence(claim_id=claim_id, evidence_id=evidence_id, polarity=polarity,
                                 role="support" if polarity == "supports" else "counter"))
    db.flush()
    db.commit()


def seed_users_and_grants(db) -> None:
    users = [
        ("admin", "系统管理员", "admin", ["*"], ["clinical_care", "research", "quality_review"]),
        ("clinician", "林医生", "clinician", ["patient:read", "timeline:read", "cohort:read", "cohort:write", "nlq:use", "review:read", "review:write", "export:create", "audit:read"], ["clinical_care", "quality_review"]),
        ("researcher", "周研究员", "researcher", ["patient:read", "timeline:read", "cohort:read", "cohort:write", "nlq:use", "review:read", "export:create", "full_data:read"], ["research"]),
    ]
    passwords = {"admin": "admin123", "clinician": "clinician123", "researcher": "research123"}
    for username, name, role, permissions, purposes in users:
        user = db.query(User).filter_by(username=username).first()
        if not user:
            user = User(username=username, display_name=name, role=role,
                        password_hash=hash_password(passwords[username]), permissions=permissions, purposes=purposes)
            db.add(user)
        else:
            user.display_name, user.role, user.permissions, user.purposes = name, role, permissions, purposes
    db.flush()
    for user in users:
        username = user[0]
        for patient in db.query(Patient).all():
            for purpose in user[4]:
                if not db.query(PatientGrant).filter_by(subject_id=username, patient_id=patient.patient_id, purpose=purpose).first():
                    db.add(PatientGrant(subject_id=username, patient_id=patient.patient_id, purpose=purpose,
                                        relation="demo_authorized_care_team", valid_until=None))
    db.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Drop and rebuild all local tables")
    parser.add_argument("--synthetic-only", action="store_true", help="Skip MIMIC and initialize four synthetic demo cases")
    args = parser.parse_args()
    if args.reset:
        if engine.dialect.name != "sqlite" and settings.environment == "production":
            raise SystemExit("Refusing to reset production database")
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        make_concepts(db)
        if args.synthetic_only:
            stats = {"skipped": "synthetic-only requested"}
        elif not db.query(Patient).filter(Patient.is_synthetic.is_(False)).first():
            if not (MIMIC / "hosp/patients.csv").exists():
                raise SystemExit(f"MIMIC subset not found: {MIMIC}; run scripts/extract_mimic_subset.py or use --synthetic-only")
            stats = load_mimic(db)
        else:
            stats = {"skipped": "MIMIC already loaded; use --reset to rebuild"}
        add_synthetic(db)
        seed_users_and_grants(db)
        manifest_path = MIMIC / "manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        quality = {
            "source": "MIMIC-IV v3.1 local streaming subset + explicitly labeled synthetic cases",
            "source_manifest": manifest,
            "load_stats": stats,
            "counts": {
                "patients": db.query(Patient).count(), "encounters": db.query(Encounter).count(),
                "icu_stays": db.query(ICUStay).count(), "events": db.query(Event).count(),
                "evidence": db.query(Evidence).count(), "claims": db.query(Claim).count(),
            },
            "semantics": {
                "timestamps": "MIMIC source timestamps are deidentified local wall-clock values without timezone; API marks source timezone as unspecified.",
                "diagnosis_time": "Admission-linked time, not onset or confirmation time.",
                "missing_domains": "The selected source contains no prescriptions, procedures or notes. Those views use only records explicitly labeled synthetic.",
                "unit_conversion": "Creatinine mg/dL × 88.4 = μmol/L; BUN mg/dL × 0.357 = mmol/L; glucose mg/dL × 0.0555 = mmol/L.",
            },
            "generated_at": datetime.now().astimezone().isoformat(),
        }
        PROCESSED.mkdir(parents=True, exist_ok=True)
        (PROCESSED / "quality_report.json").write_text(json.dumps(quality, ensure_ascii=False, indent=2))
        print(json.dumps(quality["counts"], ensure_ascii=False, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
