"""API tests via FastAPI TestClient."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["planner"] == "deterministic"
    assert "knowledge_search" in body["tools"]


def test_run_and_audit_endpoints():
    response = client.post("/run", json={
        "session_id": "api-s1",
        "message": "How do I appeal a benefits decision?",
        "role": "viewer",
    })
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["citations"]

    audit = client.get("/sessions/api-s1/audit")
    assert audit.status_code == 200
    events = [e["event"] for e in audit.json()]
    assert "run_started" in events and "step_succeeded" in events


def test_approve_flow_over_api():
    created = client.post("/run", json={
        "session_id": "api-s2",
        "message": "Create a ticket for a portal login issue",
        "role": "agent",
    }).json()
    assert created["status"] == "pending_approval"

    forbidden = client.post("/approve", json={
        "run_id": created["run_id"], "approver_role": "viewer",
    })
    assert forbidden.status_code == 403

    approved = client.post("/approve", json={
        "run_id": created["run_id"], "approver_role": "agent",
    })
    assert approved.status_code == 200
    assert approved.json()["status"] == "completed"


def test_approve_unknown_run_is_404():
    response = client.post("/approve", json={"run_id": "run-nope", "approver_role": "agent"})
    assert response.status_code == 404
