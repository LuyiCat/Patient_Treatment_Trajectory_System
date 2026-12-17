from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(40), index=True)
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)
    purposes: Mapped[list[str]] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PatientGrant(Base):
    __tablename__ = "patient_grant"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(80), index=True)
    patient_id: Mapped[str] = mapped_column(String(80), index=True)
    purpose: Mapped[str] = mapped_column(String(40), index=True)
    relation: Mapped[str] = mapped_column(String(80), default="care_team")
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("subject_id", "patient_id", "purpose", name="uq_grant"),)


class Patient(Base):
    __tablename__ = "patient"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    source_subject_id: Mapped[str | None] = mapped_column(String(80), index=True)
    gender: Mapped[str | None] = mapped_column(String(8))
    anchor_age: Mapped[int | None] = mapped_column(Integer)
    anchor_year: Mapped[int | None] = mapped_column(Integer)
    anchor_year_group: Mapped[str | None] = mapped_column(String(40))
    dod: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dataset: Mapped[str] = mapped_column(String(80), default="mimic-iv-3.1")
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    display_label: Mapped[str] = mapped_column(String(120))
    primary_diagnosis: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    encounters: Mapped[list[Encounter]] = relationship(back_populates="patient")


class Encounter(Base):
    __tablename__ = "encounter"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient.patient_id"), index=True)
    source_hadm_id: Mapped[str | None] = mapped_column(String(80), index=True)
    admittime: Mapped[datetime] = mapped_column(DateTime, index=True)
    dischtime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deathtime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    admission_type: Mapped[str | None] = mapped_column(String(80))
    admission_location: Mapped[str | None] = mapped_column(String(160))
    discharge_location: Mapped[str | None] = mapped_column(String(160))
    insurance: Mapped[str | None] = mapped_column(String(80))
    language: Mapped[str | None] = mapped_column(String(80))
    marital_status: Mapped[str | None] = mapped_column(String(80))
    race: Mapped[str | None] = mapped_column(String(120))
    hospital_expire_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    stay_count: Mapped[int] = mapped_column(Integer, default=0)

    patient: Mapped[Patient] = relationship(back_populates="encounters")


class ICUStay(Base):
    __tablename__ = "icu_stay"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stay_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    patient_id: Mapped[str] = mapped_column(String(80), index=True)
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounter.encounter_id"), index=True)
    first_careunit: Mapped[str | None] = mapped_column(String(160))
    last_careunit: Mapped[str | None] = mapped_column(String(160))
    intime: Mapped[datetime] = mapped_column(DateTime)
    outtime: Mapped[datetime | None] = mapped_column(DateTime)
    los: Mapped[float | None] = mapped_column(Float)


class Concept(Base):
    __tablename__ = "concept"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    system: Mapped[str] = mapped_column(String(40))
    code: Mapped[str] = mapped_column(String(120), index=True)
    version: Mapped[str] = mapped_column(String(80))
    display_name: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(60), index=True)
    unit: Mapped[str | None] = mapped_column(String(60))
    ref_low: Mapped[float | None] = mapped_column(Float)
    ref_high: Mapped[float | None] = mapped_column(Float)
    synonyms: Mapped[list[str]] = mapped_column(JSON, default=list)


class Event(Base):
    __tablename__ = "event_unified"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient.patient_id"), index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(80), index=True)
    stay_id: Mapped[str | None] = mapped_column(String(80))
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    time_precision: Mapped[str] = mapped_column(String(20), default="minute")
    display_name: Mapped[str] = mapped_column(Text)
    concept_id: Mapped[str | None] = mapped_column(String(120), index=True)
    value_num: Mapped[float | None] = mapped_column(Float)
    value_text: Mapped[str | None] = mapped_column(Text)
    value_unit: Mapped[str | None] = mapped_column(String(80))
    normalized_value: Mapped[float | None] = mapped_column(Float)
    normalized_unit: Mapped[str | None] = mapped_column(String(80))
    ref_low: Mapped[float | None] = mapped_column(Float)
    ref_high: Mapped[float | None] = mapped_column(Float)
    flag: Mapped[str | None] = mapped_column(String(40))
    assertion: Mapped[str] = mapped_column(String(40), default="present")
    status: Mapped[str] = mapped_column(String(40), default="completed")
    source_table: Mapped[str] = mapped_column(String(120))
    source_id: Mapped[str] = mapped_column(String(160))
    evidence_ref: Mapped[str] = mapped_column(String(255), index=True)
    extraction_method: Mapped[str] = mapped_column(String(80), default="structured_etl")
    review_status: Mapped[str] = mapped_column(String(40), default="approved")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        Index("ix_event_patient_time_id", "patient_id", "event_time", "id"),
        Index("ix_event_patient_concept_time", "patient_id", "concept_id", "event_time"),
        Index("ix_event_encounter_time", "encounter_id", "event_time"),
    )


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    evidence_id: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    patient_id: Mapped[str] = mapped_column(String(80), index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(80))
    event_id: Mapped[str | None] = mapped_column(String(160), index=True)
    source_table: Mapped[str] = mapped_column(String(120))
    source_id: Mapped[str] = mapped_column(String(160))
    source_version: Mapped[str] = mapped_column(String(80))
    record_time: Mapped[datetime | None] = mapped_column(DateTime)
    title: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str] = mapped_column(Text)
    locator: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    content_hash: Mapped[str] = mapped_column(String(64))


class Claim(Base):
    __tablename__ = "claim"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    claim_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    patient_id: Mapped[str] = mapped_column(String(80), index=True)
    claim_type: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    confidence: Mapped[float | None] = mapped_column(Float)
    model_version: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ClaimEvidence(Base):
    __tablename__ = "claim_evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claim.claim_id"), index=True)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence.evidence_id"), index=True)
    polarity: Mapped[str] = mapped_column(String(20), default="supports")
    role: Mapped[str] = mapped_column(String(40), default="source")
    offset_start: Mapped[int | None] = mapped_column(Integer)
    offset_end: Mapped[int | None] = mapped_column(Integer)


class ReviewAction(Base):
    __tablename__ = "review_action"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    claim_id: Mapped[str] = mapped_column(String(120), index=True)
    action: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(Text)
    reviewer: Mapped[str] = mapped_column(String(80))
    claim_version: Mapped[int] = mapped_column(Integer)
    request_id: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CohortDefinition(Base):
    __tablename__ = "cohort_definition"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cohort_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(String(80))
    rules: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CohortSnapshot(Base):
    __tablename__ = "cohort_snapshot"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    cohort_id: Mapped[str] = mapped_column(String(80), index=True)
    rules_hash: Mapped[str] = mapped_column(String(64))
    patient_count: Mapped[int] = mapped_column(Integer)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    distribution: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CohortMember(Base):
    __tablename__ = "cohort_member"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(String(80), index=True)
    patient_id: Mapped[str] = mapped_column(String(80), index=True)
    remained_at_step: Mapped[int] = mapped_column(Integer, default=0)
    matched_rules: Mapped[list[str]] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("snapshot_id", "patient_id", name="uq_cohort_member"),)


class QueryTask(Base):
    __tablename__ = "query_task"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(40), default="nlq")
    question: Mapped[Text] = mapped_column(Text)
    patient_id: Mapped[str | None] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(40), default="planned", index=True)
    plan: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    chart_spec: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    clarification: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    parser_version: Mapped[str] = mapped_column(String(120), default="deterministic-zh-v1")
    idempotency_key: Mapped[str | None] = mapped_column(String(120), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModelRun(Base):
    __tablename__ = "model_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(String(80), index=True)
    provider: Mapped[str] = mapped_column(String(80))
    model: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(40))
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    input_hash: Mapped[str | None] = mapped_column(String(64))
    output_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExportRecord(Base):
    __tablename__ = "export_record"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    export_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    export_type: Mapped[str] = mapped_column(String(40))
    patient_id: Mapped[str | None] = mapped_column(String(80))
    snapshot_id: Mapped[str | None] = mapped_column(String(80))
    filename: Mapped[str] = mapped_column(String(255))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(40), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    __tablename__ = "audit_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    request_id: Mapped[str] = mapped_column(String(120), index=True)
    actor: Mapped[str] = mapped_column(String(80), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    patient_id: Mapped[str | None] = mapped_column(String(80), index=True)
    resource_type: Mapped[str] = mapped_column(String(60))
    resource_id: Mapped[str | None] = mapped_column(String(160))
    purpose: Mapped[str | None] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(40), default="success")
    result_count: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
