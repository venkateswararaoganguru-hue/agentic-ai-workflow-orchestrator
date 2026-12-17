# Changelog

All notable changes to this project are documented here. Dates are the
actual dates changes were made.

## 2026-12-17

Initial public portfolio release of Agentic AI Workflow Orchestrator.

### Added
- Planner/executor engine with typed tool registry, human-approval gate, RBAC, PII redaction, prompt-injection blocking, and audit log over synthetic data (deterministic default planner, no live LLM required). FastAPI service, CLI demo, Dockerfile.
- Architecture guide in `docs/architecture.md` (component map, data
  flow, design decisions, limitations).
- `Makefile` with install/test/run targets matching the README
  commands, and an MIT `LICENSE`.
- 21 tests passing, including new edge-case coverage for the calculator and safety helpers.
