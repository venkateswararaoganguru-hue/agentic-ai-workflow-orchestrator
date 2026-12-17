"""Synthetic data only — invented policy documents and ticket records.

No employer, customer, or real personal data is used anywhere in this repo.
Contact fields on tickets are fictional and exist to demonstrate PII redaction.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    section: str
    access: str  # "public" | "internal" | "restricted"
    text: str

    @property
    def citation(self) -> str:
        return f"[{self.doc_id} §{self.section}]"


DOCUMENTS: list[Document] = [
    Document(
        "POL-001", "Benefits Eligibility Guide", "2.1", "public",
        "Applicants may apply for benefits online, by phone, or in person at a "
        "local office. Eligibility is reviewed within 30 days of a complete "
        "application. Applicants receive a written notice explaining the "
        "decision and how to appeal.",
    ),
    Document(
        "POL-002", "Appeals and Fair Hearings", "3.4", "public",
        "An applicant who disagrees with a benefits decision may request a fair "
        "hearing within 90 days of the notice date. The hearing is conducted by "
        "an impartial officer, and the applicant may bring a representative.",
    ),
    Document(
        "POL-003", "Document Verification", "1.2", "public",
        "Identity documents accepted for verification include a state issued ID, "
        "passport, or birth certificate. Copies may be uploaded through the "
        "secure portal; originals are never required by mail.",
    ),
    Document(
        "OPS-010", "Caseworker Escalation Procedure", "4.0", "internal",
        "Caseworkers escalate stalled cases to a supervisor after 10 business "
        "days without progress. Escalations must include a summary of actions "
        "already taken and the blocking issue.",
    ),
    Document(
        "OPS-011", "Call Center Quality Standards", "2.3", "internal",
        "Agents verify caller identity with two factors before discussing case "
        "details. Calls are recorded for quality assurance and reviewed weekly "
        "by team leads.",
    ),
    Document(
        "SEC-020", "Restricted Records Handling", "1.1", "restricted",
        "Restricted case records are accessible only to compliance and admin "
        "roles. Every access to a restricted record is written to the audit log "
        "with the requester, timestamp, and stated purpose.",
    ),
    Document(
        "SEC-021", "Incident Response Playbook", "5.2", "restricted",
        "Suspected data incidents are reported to the security team within one "
        "hour. Affected systems are isolated while logs are preserved for "
        "forensic review.",
    ),
]

# Role -> document access levels the role may read.
ROLE_ACCESS: dict[str, set[str]] = {
    "viewer": {"public"},
    "agent": {"public", "internal"},
    "compliance": {"public", "internal", "restricted"},
    "admin": {"public", "internal", "restricted"},
}

# Synthetic ticket store (mutable: create/update tools write here in-process).
TICKETS: dict[str, dict] = {
    "T-1001": {
        "ticket_id": "T-1001",
        "status": "in_progress",
        "subject": "Benefits application status question",
        "assignee": "case-team-a",
        "contact_email": "applicant.example@example.com",
        "contact_phone": "555-014-2201",
    },
    "T-1002": {
        "ticket_id": "T-1002",
        "status": "resolved",
        "subject": "Document upload failed",
        "assignee": "support-team-b",
        "contact_email": "resident.example@example.com",
        "contact_phone": "555-014-7788",
    },
    "T-1003": {
        "ticket_id": "T-1003",
        "status": "open",
        "subject": "Appeal hearing scheduling",
        "assignee": "hearings-team",
        "contact_email": "caller.example@example.com",
        "contact_phone": "555-014-9012",
    },
}

RESTRICTED_RECORDS: dict[str, dict] = {
    "CASE-9001": {
        "record_id": "CASE-9001",
        "classification": "restricted",
        "summary": "Synthetic restricted case record used to demonstrate RBAC denial.",
    },
}
