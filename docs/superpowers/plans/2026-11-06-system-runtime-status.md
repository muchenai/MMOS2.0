# MMOS Runtime Status Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans task-by-task.

**Goal:** Deliver stages 0 and 1: record the observed runtime baseline and build a read-only, authorized system runtime page.
**Architecture:** Existing IAM owns authorization, integration aggregates safe runtime observations, annotation exposes aggregate task facts. Frontend consumes generated API types and compares its immutable build identity with the backend observation.
**Tech Stack:** Existing React 19, TypeScript, Ant Design, Django 5.2, Ninja, PostgreSQL 18, Redis, Celery.
**Spec:** docs/superpowers/specs/2026-11-06-admin-high-priority-design.md (sections 1–6,11–12 only).

## Global Constraints

- Work only in the isolated system-runtime-status worktree based on main 90884f92. No business DB writes, migrations against business DB, service replacements, merges, pushes or commits in this turn. User approved implementation stages 0+1, not publication.
- Existing services and unrelated checkout files are untouched. Tests use test_gate-owned ephemeral PostgreSQL 18/Redis 8. Do not read or print private env contents.
- Runtime observations must be authorized on every call using a fresh real User. No implication from audit permission. New iam.view_system_status permission is explicit, no automatic grants. Initial production audience remains superusers unless separately granted.
- Runtime service is GET-only. It must never inspect Celery synchronously, send tasks, contact Feishu/TOS, clear caches, retry work or expose secrets/URLs/paths/worker node identifiers.
- Missing, malformed, future or stale heartbeats are unknown/unavailable, never healthy. Existing 120-second freshness and 5-second future skew bounds apply. Display timestamps and source.
- Cross-module writes are forbidden; cross-module logic calls public services. Domain task summaries live in annotation; orchestration lives in integration; authorization lives in iam.
- Public API contracts are generated; frontend uses generated API client. Unknown data remains null/unknown, never false zero.
- Design follows existing MMOS tokens/font/components. Left-aligned compact sections, versions table, component states, task summary. No decorative dashboard redesign.
- Every task includes focused RED/GREEN tests and reports evidence. Reviewer gets changed files including new files. Do not spawn your own subagents.

## Agreed API envelope

GET /api/v1/integrations/runtime-status, operation_id system_runtime_status.
Response named SystemRuntimeStatus:
- checked_at: ISO datetime
- backend_revision: string|null; config_version: string|null
- components: list of RuntimeComponent { key:string, label:string, state: "ready"|"unavailable"|"unknown"|"not_integrated", revision:string|null, config_version:string|null, observed_at:datetime|null, reason_code:string|null }
- consistency: "match"|"mismatch"|"unknown"; consistency_reasons: list[string]
- jobs: list of RuntimeJobSummary { key:"output"|"attendance", label:string, state:"ready"|"unknown", observed_at:datetime|null, queued:int|null, running:int|null, failed:int|null, last_success_at:datetime|null, last_failure_at:datetime|null, issues:list[RuntimeIssue] }
- RuntimeIssue { code:string, count:int }, codes are allowlisted safe machine codes, never raw exception messages.
Keys for components: web, database, cache, project_worker, project_beat, hr_tasks, finance_tasks. HR and finance display not_integrated until separate signal contracts exist.
Counts report one explicitly documented window or current task state; don't imply all-time completeness. Latest times label their scope. Unknown/missing infrastructure doesn't become zero.
Navigation capability is operations["iam.view_system_status"] in existing Capabilities, no second client identity source.
Backend revision is captured once per application process (settings/startup), using validated explicit MMOS_RELEASE_REVISION, /app/REVISION or source Git HEAD with dirty marking; requests never spawn git. Dirty revisions cannot produce a match verdict.
Frontend build metadata is a compiled constant __MMOS_BUILD__ { revision:string|null, builtAt:string }, declared in TS. Build artifact runtime-version.json carries same value. No credentials or internal paths.

### Task 1: Backend runtime observations, explicit authorization and generated contract

**Files:** modify iam permission_catalog.py, models/authorization.py, services.py and new IAM migration; add iam/use_cases/system_status_authorization.py; modify annotation services/access capability projection; add annotation/use_cases/runtime_job_summary.py; integration runtime_status_api.py, dto/runtime_status.py, use_cases/runtime_status.py, services.py/api.py; backend revision helper in erp_server and startup settings; tests in apps/erp-server/tests/test_system_runtime_status.py plus annotation tests as needed; generated contracts.
**Interfaces:** produces the exact envelope above and operations capability. Consumes existing heartbeat keys project-jobs:heartbeat:worker/beat, project app config version, real task models and current auth services.

- [ ] Write API/service RED tests for anonymous/ordinary/audit-only denied; fake/stale disabled user denied; superuser allowed; explicit runtime permission allowed in proper IAM semantics; revoked grant denied even with same actor object.
Example expected behavior:
```python
def test_audit_permission_does_not_authorize_runtime_status(client, audit_only_user):
    client.force_login(audit_only_user)
    response = client.get("/api/v1/integrations/runtime-status")
    assert response.status_code == 403
```
- [ ] Write heartbeat tests using locmem cache; fresh matching revisions -> match, differing -> mismatch, missing/malformed/expired/future -> unknown/unavailable; omit unexpected cache payload fields.
- [ ] Write task fixtures for success/failure/recovery and unknown DB/cache cases; ensure counts use documented states/window and don't emit secrets. No external network operations in route.
- [ ] Run RED through pnpm test:backend --jobs 1 --file tests/test_system_runtime_status.py (test imports must allow meaningful missing-route failure).
- [ ] Implement minimal DTO, fresh permission helper, read-only observation aggregation and public task summary. Cache aggregate task facts briefly (30s), authorize before any cache access, mark observed_at and unknown errors. Reuse existing task error codes/recovery semantics where relevant.
- [ ] Runtime metadata resolver validates safe ASCII identifiers, bounded length and clean/dirty; no git on request. Existing worker revision protocol remains compatible, not rewritten.
- [ ] Register permission on existing IAM RoleProfile Meta with migration; no role grants and no new domain model. Update catalogue/conversion safeguards as required to classify new permission as explicit rather than auto-mapped legacy.
- [ ] GREEN focused tests; pnpm api-client:generate; Ruff, Django check and migration drift in isolated test service environment. Report baseline failures separately.
- [ ] Self-review and write task-1-report.md including exact commands, RED/GREEN evidence, final envelope, query/cache behavior, no commits.

### Task 2: Build identity and runtime status UI

**Files:** apps/web-admin/vite.config.ts plus apps/web-admin/build/runtimeMetadata.ts (or .mjs) helper with tests; src/vite-env.d.ts; features/system-status/{SystemStatusPage.tsx,api.ts,presentation.ts,system-status.css,tests}; app routing/navigation/breadcrumbs tests and registrations; safe build-version config for existing deployment Dockerfile if needed.
**Interfaces:** consumes Task 1 generated SystemRuntimeStatus, ops capability and endpoint. Produces /system-status page and compiled __MMOS_BUILD__ plus runtime-version.json.

- [ ] Add RED tests for runtime permission navigation/direct route deny; success table display; missing signal not rendered healthy; incompatible backend revision warning; API 403 clears previous sensitive state.
Example DOM behavior:
```tsx
expect(screen.getByText("运行状态")).toBeVisible();
expect(screen.getByText("未接入")).toBeVisible();
expect(screen.queryByRole("button", { name: "重启服务" })).not.toBeInTheDocument();
```
- [ ] Add metadata helper tests running against controlled inputs/temp Git repository: clean revision, tracked/untracked dirty, no Git/explicit release ID, invalid identifier; emitted file matches compiled constant by actual build check.
- [ ] Run RED focused Vitest.
- [ ] Build page using existing PageHeader/PageState and semantic status labels. Sections: version observation; component table; output/attendance job summary. Keep 375px layout usable with wrapping or clearly contained table scroll; no global horizontal overflow.
- [ ] Show browser build timestamp/revision, backend and worker versions. Compare only known clean versions; dirty/unknown shows unverified, mismatch indicates refresh/deployment check. A successful backend response does not prove all services healthy.
- [ ] Poll at 30 seconds only when document visible; AbortController cleanup on unmount, no overlapping calls, ignore late responses, manual refresh. Preserve old data after network failure only with explicit stale label; erase it on 401/403.
- [ ] Use generated client via existing result/error mechanism. Route access checked from operations; endpoint remains authority.
- [ ] GREEN focused Vitest and app integration, ESLint/typecheck/build. Use fixed deployed revision input in source-free Docker build; no false clean marker for dirty work.
- [ ] Self-review and write task-2-report.md with focused tests and metadata evidence; no commits.

### Task 3: Synthetic browser validation, baseline record and delivery checks

**Files:** tests/e2e/specs/system-runtime-status.spec.ts; docs/runbooks/system-runtime-status.md; docs/superpowers/reports/2026-11-06-system-runtime-status.md; README minimal feature status link.
**Interfaces:** validates Tasks 1+2 as a complete read-only UI; no real user session creation or business mutations.

- [ ] Record stage-0 observations with timestamps: main 90884f92; LAN 192.168.109.15:4175 Vite dev; backend 8085; current runtime health DB/cache ok; project worker image permissions-90884f92; read-only business DB query GRANULAR, permission_refinements_v1 present, zero migration plan. Mark PM/PMO/finance actual user behavior unverified; baseline tests synthetic.
- [ ] Add Playwright synthetic API fixture for ordinary user denied, administrator version mismatch, missing heartbeat, expired session, known jobs. Run only isolated loopback server with synthetic response routes; never navigate live service for mutations.
- [ ] Assert desktop and narrow viewport layout, refresh, readonly actions, no stale data after revoked access. Capture screenshots for review.
- [ ] Run pnpm verify:static, pnpm typecheck, focused web tests/build, contracts:check; backend targeted regression covering IAM catalog, auth and output health using test_gate. Run verify:test-tools if build/test tooling changes; no need for unrelated full ERP functional suite.
- [ ] Document setup/release identity variables, interpretation of unknown/ready, 120s/30s signal semantics, explicit permission migration, limitations (HR/finance not integrated, heartbeat not task success), deployment and rollback instructions. No service changes.
- [ ] Independent whole-diff review and fix material findings; leave feature branch uncommitted for requested commit step.
