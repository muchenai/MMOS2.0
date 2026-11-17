# Recruitment Requests Implementation Plan

> Execute with subagent-driven-development: separate domain, frontend, integration ownership; no commits/merges/deployment unless user requests.

**Goal:** Approved recruitment requests, manager approval, HR assignment/reassignment, one-time migration and reliable Feishu delivery.
**Architecture:** HR owns a new RecruitmentRequest aggregate and immutable revisions/events plus delivery jobs. Existing RecruitmentDemand remains historical compatibility data. Approval owns shared tasks; integration owns Feishu I/O; frontend consumes generated API. No live migration or external writes during development.
**Tech Stack:** Existing Django/Ninja/Postgres/Celery and React/Ant Design.
**Spec:** docs/superpowers/specs/2026-11-11-recruitment-request-design.md

## Constraints and API coordination
- Reuse codex/develop; main untouched. No branch/worktree creation or commits.
- Current unrelated untracked deployment plan must remain unchanged.
- Data ownership rules and permissions as AGENTS. No name-based person mapping.
- API namespace /api/v1/hr/recruitment-requests: options, list/create, /{id}, /{id}/resubmit, /{id}/review, /assign, /{id}/reassign, /{id}/retry.
- Domain implementer writes exact schema contract first into .superpowers/sdd/recruitment-request/api-contract.md; frontend implements from it. Root generates contract after backend routes ready.
- Approval type RECRUITMENT_REQUEST; object_type recruitment_request. Use approval public services.
- Root owns delivery orchestration/integration worker, tasks scheduling, migration command, final checks. Domain agent owns HR model/schema/service/API/migration/permission catalog and approval todo integration. Frontend agent owns web files only.

## Task 1: Domain and fixed approval
Files: HR models/recruitment_requests.py; recruitment_api.py; recruitment_schemas.py; use_cases/recruitment_requests*.py; HR services/model exports/migration; IAM permission catalog; approval business_tasks/todos.
- [ ] Specify typed contract including form fields/options, capabilities, list/detail/events and assignment batch result.
- [ ] Write failing tests for submit idempotence, owner scope, correct manager position/permission, rejection/revision, expiry/final invoice, batch partial success, reassign and unlimited mutual exclusion.
- [ ] Implement domain and migration with durable delivery intent on assignment. Public service boundaries for worker prepare/complete/fail.
- [ ] Targeted pytest + check + migration drift. No actual delivery; root supplies adapter.

## Task 2: Frontend
Files: features/recruitment/*; app routes/navigation; Trial and ProjectRecruitment entry points; tests.
- [ ] Test unified entry points, form validation, conditional department fields, rejection/resubmit, assignment/reassignment and failures.
- [ ] Implement searchable catalog form, paginated list, detail/history, batch results, concise errors. All controls gated by backend capabilities.
- [ ] Use generated API client; no unsafe type erasure. Keep historical recruitment records visible, remove old creation form once routed to new form.
- [ ] ESLint + TS + relevant Vitest.

## Task 3: Delivery, migration, integration validation
Files: integration recruitment adapter; HR dispatch use case/tasks; settings/celery schedule; management command; tests and technical docs.
- [ ] Write failing tests for no send before assignment, stable create token, unknown result pause, reassign same record, stale HR task cannot overwrite new assignment, ended no-create and pre-end update, failure notification.
- [ ] Map target fields by stable IDs, validate live types/options, resolve HR-app identities through existing mapping, enforce real-write gate. Keep external calls outside request transactions.
- [ ] Add preflight/import command using reviewed structured export, record_id unique and no external replay; preserve unknown historical approvals, fail ambiguous mappings. Dry run default, apply explicit.
- [ ] Generate OpenAPI/client, run static/typecheck/targeted tests/build, review full diff. Record remaining environment-only verification separately.

## Decisions
- Existing source only has headcount/text direct dispatch; new approved flow cannot be achieved by renaming old states.
- Real schema/identity/HR option validation occurs at delivery; missing values fail with PM notification, no auto-created choices.
- manager position and HR department resolved to stable configured IDs, bootstrap by exact unique names only, never grant permissions merely due to department membership.
