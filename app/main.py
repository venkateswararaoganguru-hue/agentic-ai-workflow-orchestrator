"""FastAPI surface for the orchestrator.

Endpoints:
- GET  /health
- POST /run                          {session_id, message, role}
- POST /approve                      {run_id, approver_role}
- GET  /sessions/{session_id}/audit
- GET  /tools                        (registry introspection)

Roles are passed explicitly for demo purposes; production would derive the
role from an authenticated token (OIDC/JWT) instead of the request body.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import __version__
from .engine import Orchestrator
from .models import AuditEvent, RunResult

app = FastAPI(
    title="Agentic AI Workflow Orchestrator",
    description="Portfolio implementation with synthetic data. Default planner is deterministic; no live LLM required.",
    version=__version__,
)
orchestrator = Orchestrator()


class RunRequest(BaseModel):
    session_id: str = Field(min_length=1)
    message: str = Field(min_length=1)
    role: str = "viewer"


class ApproveRequest(BaseModel):
    run_id: str = Field(min_length=1)
    approver_role: str = "agent"


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": __version__,
        "planner": getattr(orchestrator.planner, "name", "custom"),
        "tools": orchestrator.registry.names(),
    }


@app.get("/tools")
def tools() -> list[dict]:
    return orchestrator.registry.describe()


@app.post("/run", response_model=RunResult)
def run(request: RunRequest) -> RunResult:
    return orchestrator.run(request.session_id, request.message, request.role)


@app.post("/approve", response_model=RunResult)
def approve(request: ApproveRequest) -> RunResult:
    try:
        return orchestrator.approve(request.run_id, request.approver_role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/sessions/{session_id}/audit", response_model=list[AuditEvent])
def session_audit(session_id: str) -> list[AuditEvent]:
    return orchestrator.audit(session_id)
