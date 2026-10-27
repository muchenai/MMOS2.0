# Unified output source implementation plan

> Execute in the isolated codex/unified-output-source worktree. Use test-driven-development and a read-only review before handoff. Do not merge or push.

## Approved specification

The user approved one canonical output binding shared by startup documents, PM startup todos, and output collection configuration. Submit once, resolve a Feishu document and explicitly select its sheet when not supplied; never guess the first sheet. Read current headers on every sync attempt, safely handle field changes, retain previous valid facts on structural failure. Preserve existing historical facts, data scopes and signing rules. No new dependency or module.

## Constraints

- React/TypeScript/AntD, Django/Ninja/PostgreSQL/Celery remain unchanged.
- External Feishu reads go through integration services. Business writes remain inside annotation services. No external IO inside long database locks.
- Retain authorization, version/lease checks, idempotency, audit and configuration change cancellation of queued sync jobs.
- One ProjectOutputConfiguration is canonical. ProjectStartupLink OUTPUT may remain a derived evidence projection, not a second independently editable source.
- Source validation must succeed before output startup todo is completed. Do not regress operating/closed project states after later source edits.
- No live business writes, real sync, grant changes, migration application or service restart during implementation. Prepare read-only historical conflict report and targeted permission rollout instructions.
- Another unmerged commit 35fc248 has document-layout changes and a startup evidence helper. Reuse narrowly, do not merge unrelated document layout or quotation policy.

### Task 1: Implement and verify the unified source workflow

Files: annotation/use_cases/output_sources.py, project_startup.py, project_work_items.py and focused new helper(s); annotation output/startup schemas and routes; integration services and a focused source-options adapter; output_sync.py and existing job/config projections; web-admin OutputSourceForm, ProjectStartup/ProjectOutputConfig/OutputPage; API contracts and tests.

Interfaces:
- A project-scoped POST source-options endpoint accepts a URL and returns explicit options (label, canonical full URL, resource kind and document/table/view identifiers); it is read-only and requires current source-management permission. Existing exact-link resolve remains strict.
- Source save reuses save_output_source, with validated optional startup context only if required for idempotency. Configuration and derived startup evidence must publish in the same transaction.
- Generic startup OUTPUT submission must not bypass source validation/permissions. Either delegate to the canonical source save with versioned payload or reject old raw-link writes and route UI to shared source editor; legacy successful idempotent replay must not mutate binding.
- Startup read projection uses canonical binding, falls back to history only as clearly unvalidated information, and exposes precise per-field capability. Missing OUTPUT/startup work must use the same effective binding rule.
- Every sync execution/retry reads fresh headers; fixed column order is never reused. Persist actual schema/mapping evidence for each attempt. Supported exact fields can be discovered dynamically; incompatible rename/missing/duplicate headers fail safely without clearing facts. Avoid claiming stable ID rename recovery when adapter only supplies names.
- Source options cover Sheets and Wiki->Sheets, and preserve existing Base/view behavior. Support explicit Base selection if feasible through existing client; no guessing. Reject unsupported paths/hosts and malformed identifiers before calling Feishu.
- UI selects workbooks/sheets from explicit options, keeps selection/mapping invalidation tied to URL edits, and prevents stale asynchronous results overwriting current input.
- Startup PM task opens the shared output editor at the existing deep link. Source edit from collection page is reflected back in documents. Labels: 配置产出表 / 修改产出表 / 查看产出表.
- Missing management permission must be clearly explained, never silently bypassed. Targeted employee grant remains a rollout step, not a global role change.
- Read-only reconciliation classifies same binding, startup-only, config-only, conflicts and missing selections. No automatic overwrite or network reads merely to view a list.

Steps:
- [ ] Establish scoped clean baseline against disposable PostgreSQL/Redis.
- [ ] Write and run failing tests for canonical config/startup evidence, invalid source rollback, source permissions, explicit sheet choices, stale UI resolution and changed headers on subsequent sync.
- [ ] Implement minimal scoped service/DTO/UI changes; add migration only if traceable sync schema evidence cannot reuse suitable existing fields.
- [ ] Update affected old tests to the new approved validated-source rule without mocking away binding/permission behavior.
- [ ] Generate OpenAPI/client; run Ruff, Django check, migration drift, TypeScript, ESLint, targeted backend/frontend suites and Playwright.
- [ ] Prepare historical read-only preflight command plus short rollout notes. Self-review then report exact test evidence and all remaining limitations. Leave code uncommitted unless controller requests commit for review packaging.

### Task 2: Review and readiness

- [ ] Independent read-only review of Task 1 requirements, concurrency, authorization and data retention.
- [ ] Fix important findings and rerun affected tests.
- [ ] Controller verifies current test output, inspects historical live data read-only, and reports completion versus deployment/permissions pending. Do not claim deployed while still on isolated branch.
