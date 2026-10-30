# External Output Personnel Implementation Plan

> **For agentic workers:** Use subagent-driven-development for task-scoped implementation and review. Work only inside this isolated workspace.

**Goal:** Accepted external output creates stable scoped external profiles and shows them in project personnel and a manageable external registry.
**Architecture:** Reuse ExternalWorkSubject. Persist source-scoped identity and fact association separate from HR/ProjectMember. Query and audited commands through annotation.services; generated client for React.
**Tech Stack:** Python 3.13, Django 5.2, Ninja, PostgreSQL 18, React 19, TypeScript, Ant Design.
**Spec:** docs/superpowers/specs/2026-10-30-external-output-personnel.md

## Global Constraints
- No HR, IAM, ProjectMember, financial calculation or original fact-key mutations.
- No new dependencies, no rewriting applied migrations.
- Only isolated test databases; no production migration/backfill/permission grants.
- Preserve main workspace dirty files. No commits/merge/push unless user later requests them.
- TDD for behavior. Use apply_patch. Report exact verification and existing failures.

### Task 1: External identity and output association
Files: models/execution.py, models/output_facts.py, models/output_participation.py, models/__init__.py, new annotation migration 0094; use_cases/external_output_identity.py, output_participation.py, output_normalization.py, project_personnel.py, personnel_schemas.py, relevant tests.
Interfaces: publish merge_external_output_participation(project, *, job=None, apply=False) internal service. Identity map named ExternalSourceIdentity with project, logical_source_id, source_name, external_subject, version and exact unique project/source/name. Extend fact with nullable external_subject + external_identity FKs; extend participation with nullable person / external_subject XOR and uniqueness by project+external_subject+source.
- [x] Write failing sync tests: external no-number creates 1 subject/participation; second same source sync remains1; different source remains2; known HR stays same; malformed and summary produce0; failure transaction leaves0.
- [x] Implement atomic identity resolution during successful sync publication, with source project lock and database uniqueness. Generate EXT code stable based on subject PK with safe unique provisional value inside transaction. Subject gains version for manual commands.
- [x] Preserve manually split fact external_subject while external_identity is unchanged; source-name changes must resolve to the new mapping, not reuse an unrelated old identity.
- [x] Project personnel combines roles and external participation by external subject id. No auto ProjectMember.
- [x] Run tests/test_output_participation.py, test_output_sync.py, test_output_models.py plus new tests; migration drift.

### Task 2: Registry/API, maintenance and explicit history reconcile
Files: new external_people_schemas.py, external_people_api.py, use_cases/external_people.py (split queries/commands as needed), api.py router registration, services.py exports, iam/permission_catalog.py, dedicated migration0095 for new permission if needed, tests/test_external_people.py.
Consumes Task1 model/interface contract. Produces exact API in spec. Own no Task1 files unless coordinated.
- [x] Test list/detail project scope, search/pagination, no secrets/cost data, denied identities, read-only no mutation.
- [x] Add versioned verify/link/split with actor/permission lock and audit; reject invalid IDs, empty reasons, same source target, stale version, facts outside subject/project scope. Rebuild external projection after explicit rebind without deleting participation history.
- [x] For splits, selected fact_ids create new subject and retain per-fact binding override. New source rows follow default mapping and stay UNVERIFIED; do not pretend names distinguish future physical people.
- [x] Signed preview/apply reconcile bound to actor/project and current fact digest; no real run.
- [x] New permission registered through established IAM catalog/migration, never auto grant; public services own writes.
- [x] Run API/auth/commands tests and system checks; expose contract ready to frontend.

### Task 3: Project roster + external registry frontend
Files: features/external-people/*, projects/detail/ProjectPersonnel.tsx/test, app route+navigation, generated contract/client (root generates after backend ready), tests/e2e specs.
Consumes ProjectPersonnelOut + external API spec; use generated erpApi and shared result/useResource/useMutation.
- [x] Test user-visible external number/type, search/filter, unknown company role, no loss of internal members, per-section paging.
- [x] Add registry list/detail scoped queries with loading/error/retry; edit controls only can_manage and capability. No mock success.
- [x] Verify/link/split dialogs with explicit selection, reason, current versions, pending lock; preserve form on conflict, clear on denial; no background auto-writes.
- [x] Reconcile preview then explicit confirmation action from project personnel for existing sync permission; signed token replay must not silently broaden.
- [x] Add UI tests and 1440/390 browser workflow fixtures. No new visual design language; preserve Pearl Blue.

### Task 4: Integration and release evidence
- [x] Export OpenAPI + generate API client; run contracts:check.
- [x] Ruff / ESLint / TypeScript / frontend build / targeted pytest / manage.py check / migration drift / Playwright.
- [x] Independent review of identity scope, split/link behavior, source rename/resync, permission+no-cost/no-login side effects.
- [x] Fix findings, document known limitations and deployment steps; leave branch unmerged and real DB untouched.

## Final local verification — 2026-10-30

- Backend focused aggregate: **282 passed / 168.28s**, on an isolated PostgreSQL 18 test database; targets cover output identity/normalization/sync/models/multiline, external registry API/authorization, project personnel/metrics, operating sources/aggregation and cost/profit.
- Frontend relevant regression: **9 files, 141 passed / 36.60s** (registry, reconciliation, project roster/editor, permission invalidation, navigation/router/breadcrumbs and output failure explanations).
- Browser checks: **2 passed**, real components with synthetic API fixtures at 1440px and 390px. Verified read-only controls, explicit identity command, request version/reason, successful refresh and no document-level horizontal overflow. Screenshots inspected; this is not real Feishu or logged-in production acceptance.
- `pnpm verify:static`, `pnpm typecheck`, `pnpm build:web`, `pnpm api-client:generate`, `pnpm contracts:check`, Django system check, migration drift and `git diff --check`: passed. Build retains existing main/OperationsWorkbench large-chunk advisory; no new dependencies.
- Independent Task 1 review found a multiline replacement/manual split issue, fixed and re-reviewed as approved. Task 2/3 security/UI integration review approved; no remaining actionable findings.
- Two asynchronous test assertions were corrected to await independent fact loading / post-save personnel reload, with no added sleeps or business changes. Earlier in-progress runs are superseded by the frozen-code results above.

## Handoff

The initial implementation in `codex/external-output-personnel`, based on dbbedb3, was subsequently committed as 40761a9. The initial verification above describes that feature-only tree; use the combined integration evidence below for the release candidate. No remote push or CI success is claimed.

Before use: review and commit, run the full migration graph including annotation0094/0095 in the approved target database, update frontend/backend/output workers together, and explicitly assign the independent external-person management permission if required. Read access continues to follow project scope. Historical reconciliation remains preview + explicit confirmation, never automatic. See the spec for source-name identity limits, formal-member read-only rules and manually split Sheets-row replacement safeguards.

## Subsequent integration — 2026-10-30

User subsequently authorized separate commits of main's reviewed dirty work, backup/database upgrade and local main merge (no push). Feature commit 40761a9 is preserved; period-label and cost-basis work were committed as 258230b and d01016a. Another task advanced main to 79c3d95 and parked the runtime checkout on a preservation branch during this work; integration is performed in isolated worktrees before any runtime switch.

The newer main accepts explicit external source identifiers/categories and external trial source amounts. Keep these semantics. Add nullable source_identity_key in new0097, merge migration branches with0096, and freeze old NULL mapping keys from locked pre-publication evidence so first-upgrade ID/name/category changes cannot transfer the old subject. Ambiguous evidence fails safely; no source-fact rewrite or automatic historical backfill. New discriminator and token digest behavior are covered by real isolated DB regressions and independent review. Cost integration preserves current-main rate priority/stage validation and source trial fees, adding the separately committed production operand/display improvements under a new combined calculation baseline.

### Combined release verification

- Focused backend integration: **522 passed / 210.35s**, fresh isolated PostgreSQL database, covering identity, registry, participation, sync, multiline, personnel, metrics, cost operands/rates, source trial amounts, weekly scope/reports and project cost/profit.
- Focused frontend integration: **14 files / 222 passed / 68.82s**. Static checks, TypeScript, generated contract consistency and production build all passed. Existing large-chunk advisories remain.
- External-person browser flow repeated on the combined tree: **2 passed / 8.9s**, 1440px and 390px with synthetic APIs; not real-account business acceptance.
- Combined cost/period browser checks: **8 passed**, isolated preview port with all business APIs mocked. Existing preview services were not reused or interrupted.
- Independent identity and combined-cost reviews approved. The latest main's exact-category/stage rate policy supersedes the earlier standalone alias-precedence change; no duplicate rate selector remains.
- A PostgreSQL 18 backup was restored into an isolated rehearsal database. All five pending migrations completed; hashes of original columns in 17 business/authorization tables remained unchanged. Production migration and service replacement require the approved final backup/check sequence; keep actual deployment evidence in the private release directory, not credentials or database dumps in Git.
- No automatic historical association, report recalculation, account/permission grant, or Feishu configuration change is part of this integration.
