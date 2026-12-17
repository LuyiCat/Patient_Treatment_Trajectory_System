from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class CohortRule(BaseModel):
    field: Literal["age_min", "age_max", "gender", "diagnosis", "has_lab", "lab_flag", "icu"]
    value: str | float | int
    operator: Literal["eq", "contains", "gt", "lt", "abnormal"] | None = None


class CohortEvaluateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    rules: list[CohortRule] = Field(default_factory=list, max_length=20)


class ReviewRequest(BaseModel):
    action: Literal["approve", "reject", "request_change"]
    reason: str | None = Field(default=None, max_length=2000)
    expected_version: int = Field(ge=1)


class NLQRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    patient_id: str | None = Field(default=None, max_length=80)
    purpose: str = "clinical_care"
    idempotency_key: str | None = Field(default=None, max_length=120)
    clarification_value: str | None = None

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("问题至少需要 2 个字符")
        return value


class ExportRequest(BaseModel):
    export_type: Literal["timeline", "cohort"]
    patient_id: str | None = None
    snapshot_id: str | None = None
    purpose: str = "clinical_care"
