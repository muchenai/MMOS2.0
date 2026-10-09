# Permission Runtime Completion Implementation Plan

> **For agentic workers:** Use subagent-driven-development task by task. Existing approved scope and the user's explicit inclusion of IAM/audit authorize this implementation; no repeated design confirmation is required.

**Goal:** Integrate the existing granular permission implementation with current main and make all currently configurable nonhistorical permissions enforceable, with safe explicit conversion.

**Architecture:** Preserve Django IAM public services and whole-environment LEGACY/GRANULAR switching; merge existing work, extend the same decision/conversion mechanism, and retain domain constraints.

**Tech Stack:** Python 3.13, Django 5.2, PostgreSQL 18, React 19, TypeScript, Vite, Ant Design, Pytest, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-10-09-permission-runtime-completion-design.md`.

## Global Constraints

- Work only in `.worktrees/permission-runtime-readiness`, branch `codex/permission-runtime-readiness`; preserve other worktrees/indexes and main's uncommitted changes.
- Main base `54dc1e6d60c4bd8b919dcb20599dba43863f7293`; source parent `f496a19302c0106ca181c8f8ac841e8e86e5b01f`; source index tree `84a068d335c07d2d30d5ce13c102e68e8dcba6ca`.
- Preserve existing migrations byte-for-byte, identities, domain qualification/state/money/version checks, explicit denies and time boundaries. No business DB, real account grant, remote push or deployment.
- Run affected tests during iteration and complete required gates once on final code. Repeat only for a concrete new change/failure; no timeout inflation or broad unbounded loops.
- No new runtime modules, permission framework, field-level/department scope or delegated permission publishing. Configuration publishing remains superuser-only.

## Task 1: Integrate existing source with current main

**Files:** Existing conflicted annotation/IAM/approval services and DTOs; project/permissions/settlement/todo UI; generated contract; E2E runner/specs; additive annotation/hr/iam migration merge nodes. Preserve all automatically merged main-only files and staged source tests/docs.

**Interfaces:** Consumes the fixed main commit and full source index tree, produces a compiling integrated checkout retaining both explicit mode paths. Existing `business_permission_scope`, `business_has_permission`, `business_permissions_enabled`, `preview_permission_conversion`, `apply_permission_conversion` public services remain the common interface.

- [ ] Capture source index as a local commit object with parent f496a19, without changing the old source worktree/index/branch. Merge that source into the new isolated branch. Retain exact source/main SHAs in report.
- [ ] Resolve content conflicts by preserving main domain/UI functionality and granular checks together. Main quotation codes remain available and checked in LEGACY; Task 2 completes their GRANULAR conversion. Do not copy old whole files over newer business logic.
- [ ] Add merge migration nodes for actual graph leaves. No renaming/rewrite of prior applied migrations. Verify model-state drift after merging.
- [ ] Install frozen dependencies in this isolated worktree, regenerate API client, run Ruff/Django checks, TypeScript/ESLint and affected tests. Use unique verified-absent test DB names and verify cleanup. Do not run a full multi-mode browser suite while merge/type errors remain.
- [ ] Commit integrated result and write Task 1 report: conflicts resolved, compatibility decisions, exact tests, remaining Task 2 coverage. Review against both baselines.

## Task 2: Complete retained permissions and conversion

**Files:** `apps/erp-server/src/modules/iam/permission_catalog.py`, `use_cases/business_authorization.py`, `use_cases/permission_conversion.py`, `use_cases/authorization.py`, `use_cases/person_links.py`, `use_cases/project_authorization.py`, public `services.py`; owning quotation/customer/acceptance/delivery/execution-recruitment/file-access use cases; `modules/integration/use_cases/controlled_files.py` via annotation public service; `modules/audit/services.py`; frontend capability/menu/permission consumers and affected quotation/acceptance/lifecycle/recruitment controls; additive permission migrations as needed; new `tests/test_granular_retained_permissions.py`, main-only action/file and conversion tests; generated OpenAPI/client.

**Interfaces:** Consume Task 1 public mode/decision/conversion APIs. Produce integrated current codes for customer, quotation, IAM and audit with default LEGACY and explicitly applied conversion; retain existing endpoint/permission-code meanings.

- [ ] Write meaningful API/service regressions for each retained permission: no grant denies, active grant permits, explicit deny wins, revoked/expired grant denies next request, superseded Django rights cannot bypass GRANULAR decisions. Preserve LEGACY cases.
- [ ] Cover permission-view without publish; person-link without account creation; audit own/other/full/exclusion scopes; quotation independent view/change/review and project intersections. Capture expected RED before runtime change.
- [ ] User-approved scope addition: create distinct permissions for execution recruitment request/retry, acceptance withdrawal/retry billing handoff, execution pause/resume/plan update. Replace Task 1 temporary GRANULAR denials with owning-domain checks, frontend capabilities, additive permission migrations and equivalent legacy-source conversion. Preserve domain qualification and project/read intersections; do not reuse unrelated trial/progress permissions.
- [ ] Later approved main-only inventory: add independent output-configuration maintenance and project-notification viewing (including own mark-read). Preserve output read under project visibility; map maintenance from old CHANGE and notification read from old MANAGE with project intersection, scope/time/deny preserved. Do not silently reuse progress/history permissions or grant all PMs.
- [ ] Add retained nonhistorical permissions to integrated runtime only when their actual consumers enforce the decision. Keep historical deprecated codes read-only. Update effective-mode notice based on reality.
- [ ] Extend conversion coverage from actual historical sources. Pending IAM/audit configurations stay pending, while actual Django sources map to equivalent new scopes. Preserve customer/quotation already-effective RoleProfile sources, their windows and denies. Bump coverage version and invalidate outdated preview fingerprints.
- [ ] Test preview/apply atomicity, idempotency, missing identity, stale revision/time, pending-configuration nonactivation and scope equivalence. Use isolated synthetic data only; no force/mode-table shortcut.
- [ ] Run focused regressions, regenerate client and checks, commit and report new catalogue counts computed from code rather than retaining old hardcoded 69.

## Task 3: Integrated verification and operator handoff

**Files:** E2E retained-permissions grant/revoke coverage; affected existing E2E fixtures; `docs/runbooks/permission-management-v1.md`, `granular-permission-cutover.md`, new completion verification report.

**Interfaces:** Consume final code/converter and existing owned local test runner. Produce actual verification evidence and reviewable release/cutover procedure, not a real business cutover.

- [ ] Exercise admin role preview/save, ordinary user access, revoke and direct API denial for retained IAM/audit permissions in an owned synthetic environment. Preserve existing PM/PMO and financial workflows.
- [ ] Run backend Ruff/check/complete Pytest and applied migration/drift checks in owned PostgreSQL 18 databases, frontend lint/typecheck/Vitest/build, contract check, runner safety and both-mode browser suites. Log exact commands/results; diagnose any specific failures without repeated blind full reruns.
- [ ] Review integrated branch for inherited/new scope bypass, conversion gaps and lost main functionality. Resolve blocking findings with affected tests.
- [ ] Document per-module runtime coverage, default mode, pending historical sources, preview blockers, protected report handling, backup/controlled release steps and actual test limits. Record primary main growth or dirty changes as release integration inputs.
- [ ] Commit verified local development artifacts. Present exact branch/SHA, results and concrete business cutover prerequisites; do not switch real authorization or push without the relevant deployment action.

## Preflight task coupling

| Tasks | Shared interface | Resolution |
| --- | --- | --- |
| 1 / 2 | IAM catalog, quotation adapter, converter | Task 1 retains main LEGACY semantics; Task 2 supplies complete GRANULAR paths before release. Intermediate commits are development-only. |
| 1 / 3 | E2E runner and existing assertions | Preserve staged source tests; adapt to main UI only with observed failures and actual business assertions retained. |
| 2 / 3 | Final catalog count, conversion fingerprint and operator procedures | Compute from final code; replace old 69-count fixtures only when coverage genuinely expands. |
| 1 | Code merge vs schema graph | Resolve semantic conflicts and additive migration leaves separately; compiler success is not permission correctness. |
| 2 | Pending vs effective legacy grants | Only previously effective sources may be equivalently converted; pending intent requires later explicit publication. |
| 3 | Historical vs new evidence | Previous 1078/17 passes and 326/1 frontend failure are provenance, not acceptance of this changed branch. |
