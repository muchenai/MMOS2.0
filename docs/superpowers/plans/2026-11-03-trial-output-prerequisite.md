# Trial-stage output binding implementation plan

## Approved requirements and constraints

Move output binding from startup to trial. Approval creating a trial must create a PM upload todo. Existing parsing, view selection, field mapping and source saving are reused, not duplicated. Both SUCCESS and FAILURE require a persisted validated binding. Preview/selection alone do not qualify. Failed save leaves todo open. Successful save completes same todo. Failure retains binding, facts and costs; result records retain source version evidence. Successful trial carries binding through quotation. Startup generates MANAGEMENT only, but still requires valid output to start. Group creation stays asynchronous and retryable; never roll back ERP approval on notification failure. No cost formula changes. No new dependencies or permission bypasses. Explicit permission + self scope continues. No production writes, migration application, commit, merge, push or deployment this turn.

Apply to revision7 live trial flow; completed results are not reopened. Existing failed-retrospective completion must not be newly blocked. Existing WAITING_START projects without output get a separate OUTPUT_REPAIR transition task, not a new startup upload task. Subproject/direct paths without a trial retain their existing lifecycle, with repair access when output missing. Historical reconciliation defaults to preview and must preserve completed audit history. Never infer cost identity by names. Existing SQL/API boundaries and AGENTS.md apply.

## Task 1: Implement the connected workflow with tests

Files: annotation/use_cases/creation.py, trials.py, trial_revision7.py, project_work_items.py, output_binding.py, project_startup.py, project_startup_documents.py; related services/schema/model/migration files only where needed. Frontend TrialActions.tsx, TrialsPage.tsx/TrialOverview.tsx, ProjectStartup.tsx and actual startup modal, existing ProjectOutputConfig and todo projection. API contract/generated client if DTO changes.

- [ ] Baseline focused trial/startup tests using scratch/run-external-tests.ps1 (isolated database only).
- [ ] Add failing backend tests: approval creates one TRIAL_OUTPUT task; no approval no task; invalid binding rejects both results without mutation; valid saved binding completes task and permits results; duplicate result replay works; output failure preserves task; failure evidence survives replacement; current PM transfer and permission rejection; startup management-only; legacy repair dry-run/no business state mutation.
- [ ] Implement a focused trial-output use case with reusable effective_output predicate. Unique source key scoped to trial. Atomic save/output publication updates task. Project lock serializes source save and result submission. Existing failed-result replay is recognized before new gate. Record binding evidence with result revision or immutable domain snapshot (use migration if model changes). Do not overload failure retrospective material_url as production table.
- [ ] Extend TrialOut with explicit binding state and permission capabilities, separate missing binding from no authority. Frontend list and details use same rule. Configuration action reuses existing editor; after save reload trial/todos. Bind failure never unlocks result buttons.
- [ ] Remove startup OUTPUT creation from ensure_startup_work_items and obsolete pending queries/counts. Update startup modal, standalone page, labels and quote notification; preserve general source maintenance and historical route compatibility. Missing prior binding in WAITING_START becomes OUTPUT_REPAIR with working route; no false DONE for retired old todos. Preserve completed historic tasks.
- [ ] Add failing frontend tests for unbound/read-only/bound/save failure and startup single management form; implement and verify. Keep existing failure retrospective validation.
- [ ] Add default-preview reconciliation command for existing current trial tasks and old startup tasks. Apply only explicit and tested, not run on real database.
- [ ] Generate OpenAPI/client if changed; run affected backend tests, Ruff/static, manage.py check and drift in isolated DB, TypeScript, affected Vitest and frontend build. Critical isolated Playwright coverage if practical; report unperformed verification explicitly.

## Task 2: Independent review and handoff

- [ ] Review diff for requirements, permission/data scope, source save race/replay, todo idempotency, history integrity, startup and special-path regressions.
- [ ] Fix important findings and repeat covering tests.
- [ ] Report code/tests/migrations/historical preview and deployment status. Do not claim service updated.

## Test environment

Workspace: C:/Users/Administrator/.codex/worktrees/formula-result-reader/Intelligent Business Analysis Platform, base 1cd46ab. Python D:/work/mmos-venvs/output-personnel/Scripts/python.exe. Node PATH: D:/work/mmos-private-backups/rev7-release-20261023-9847100/runtime; C:/Users/Administrator/AppData/Local/mmos-toolchain/bin. UV_PROJECT_ENVIRONMENT=D:/work/mmos-venvs/output-personnel. Existing scratch/run-external-tests.ps1 -Database mmos_external_summary_merge -Targets tests/test_rev7_trial_review.py (accepts string array targets). Test postgres/redis containers mmos-cost-calendar-test-pg/redis. Never use local development settings for tests.
