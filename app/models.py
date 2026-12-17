"""Typed models for plans, steps, runs, and audit events."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def _now() -> datetime:
    return datetime.now(timezone.utc)


class StepStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DENIED = "denied"
    BLOCKED = "blocked"
    PENDING_APPROVAL = "pending_approval"
    SKIPPED = "skipped"


class RunStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    DENIED = "denied"
    PENDING_APPROVAL = "pending_approval"


class PlanStep(BaseModel):
    step_id: str = Field(default_factory=lambda: f"step-{uuid4().hex[:8]}")
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""


class Plan(BaseModel):
    intent: str
    steps: list[PlanStep] = Field(default_factory=list)


class StepResult(BaseModel):
    step_id: str
    tool: str
    status: StepStatus
    attempts: int = 0
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class AuditEvent(BaseModel):
    timestamp: datetime = Field(default_factory=_now)
    session_id: str
    run_id: str
    event: str
    detail: dict[str, Any] = Field(default_factory=dict)


class RunResult(BaseModel):
    run_id: str = Field(default_factory=lambda: f"run-{uuid4().hex[:12]}")
    session_id: str
    status: RunStatus
    intent: str = "unknown"
    answer: str = ""
    citations: list[str] = Field(default_factory=list)
    plan: Plan | None = None
    steps: list[StepResult] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
