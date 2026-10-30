# External costs and source-driven weekly scope implementation plan

> **For agentic workers:** Use test-driven development and independent ownership; review the integrated result before delivery. No commit, merge, push, deployment or business-data repair in this implementation request.

**Goal:** Accept explicitly external output people without HR records, calculate their costs independently from sales quotations, and require weekly reports only for actual current-source detail records while retaining historical reports and visible source failures.

**Architecture:** Extend existing annotation normalization and operating-source services. Keep internal identity rules and permissions unchanged. Add a stage dimension to external rate configuration, use its own billing method, and apply one shared week-scope projection across lists, commands, dashboard and work items.

**Tech Stack:** Python 3.13, Django 5.2, PostgreSQL 18, React 19, TypeScript, Ant Design, generated Ninja API client.

**Spec:** User-approved proposal in this chat, 2026-10-30: external people do not require employee records; effective-dated production costs; missing production rates remain actionable; no bound source/no actual week records means no new weekly submission obligation; preserve submitted reports and unresolved source failures; unquoted projects have zero revenue and actual costs. Historical repricing is not newly authorized. A later approved amendment on the same day replaces external TRIAL rate calculation with the source `试标成本` amount directly.

## Global constraints

- Use the isolated `codex/external-cost-weekly-scope` worktree based on `dbbedb3`.
- No business database writes, migration, source resync, job execution or service restart. Tests use isolated PostgreSQL 18 only.
- No login grants or HR records created for external output identities. Internal missing identities never become external implicitly.
- Preserve exact decimal arithmetic, current data scopes, source lineage, optimistic concurrency and audit.
- Do not mix cost stages or rates when grouping same-person/day facts; never count source trial fees twice.
- Existing submitted reports/manual amounts remain accessible. Unknown source state is not verified emptiness.
- Only file owners edit their assigned surfaces; root owns integration and generated contracts.
- Latest user clarification supersedes the initial TRIAL-rate rule: external TRIAL rows use their source trial-cost amount exactly once, without HR/rate/category/quantity cost dependencies; formal rows retain separately recorded source trial fees. Unknown or conflicting internal/external identity remains unresolved. Do not erase historical charges.

### Task 1: External source identities

Files: `output_normalization.py`, `output_person_types.py`, related output identity/normalization tests.

- [x] Add failing tests for unregistered 兼职 with/without external ID, registered-internal conflict, unknown internal, category conflict and stable separate-category identity.
- [x] Reuse classification vocabulary in ingestion. Explicit external category may have null `person_id`; prefer supplied external identifier, otherwise project/category/name temporary key. Keep source row IDs for idempotence and never create HR/login data.
- [x] Run focused tests and report exact evidence and any migration/reconciliation concerns.

```python
assert normalized['person'] is None
assert normalized['person_type'] == '兼职'
assert first['person_key'] == same_person_next_day['person_key']
```

### Task 2: Actual-source week eligibility

Files: operations `week_scope.py`, `weekly_commands.py`, `unsubmitted.py`, `work_items.py`, dashboard period selection only as necessary; matching tests.

- [x] Add failing cases for active project without source, empty current source, cost-only detail, malformed/failed sync, historical submitted report and removed/rebound sources.
- [x] Make actual current-source DETAIL rows the source of new submission eligibility. Keep existing report access. Project status alone does not create a submission obligation; source failures belong to reconciliation, not a fabricated empty report.
- [x] Update callers so absence does not hide partial/unresolved sync and count/list/commands agree.
- [x] Verify targeted DB tests using dedicated database name `external_scope_tests`.

```python
assert not scope(active_project_without_source).required
assert scope(project_with_attendance_and_zero_output).required
assert scope(project_with_existing_report).required
```

### Task 3: Stage-specific independent external rate configuration

Files: `models/operating_sources.py`, new migration after 0093, `operating_sources_schemas.py`, operations `source_maintenance.py`; frontend `ProjectPricingSettings.tsx` and its tests. Root generates contracts after schema is stable.

- [x] Test external rates can be maintained before a customer quotation, separately for TRIAL/PRODUCTION, with version and permission checks. Stored TRIAL rates remain accessible but the approved amendment excludes them from current calculation.
- [x] Add `work_stage` (TRIAL/PRODUCTION; existing records migrate as PRODUCTION). `pricing_method` is the cost method, independent of customer quotation; new rates use 包时 or 计件. Existing 包天/包月 records retain their original hourly consumption semantics and are labelled as historical hourly cost methods rather than silently divided again.
- [x] Production rate selection uses project/category/stage/work-date latest effective date, never customer quote. Multiple equally effective production rates are explicit ambiguity, not guessed. Existing categories and aliases retain their known category mapping; external trial rows bypass rate selection entirely.
- [x] Add stage/method controls and explanatory copy to current pricing page, preserve audit/optimistic locking, and surface invalid or conflicting configuration.
- [x] Test migration and UI/API contract on isolated DB only.

### Task 4: Calculation integration and diagnostics (root)

Files: operations `sources.py`, `aggregation.py`, `calculation_detail.py`, `cost_detail.py`, `numeric_policy.py`, frontend issue labels/presentation; focused tests and contracts.

- [x] Write failing tests: external trial with 8h and a rate of 25 but source trial cost 180 costs 180; unquoted production has value 0/cost 200/profit -200/margin null; missing production rate is incomplete, never free; source trial field is not added twice.
- [x] Introduce external cost-method input separate from sales pricing. Internal costs retain current HR position lookup; external costs never require HR position.
- [x] A genuine absence of succeeded quote selects cost-only mode. Ambiguous/invalid quote is still an error. Do not overwrite old submitted reports as part of deployment or perform historical repair.
- [x] Keep calculation rows, daily totals, cost decomposition and displayed formulas consistent; missing-rate reasons include stage/type/date/person through authorized detail rows.
- [x] Raise formula cache version, regenerate OpenAPI/client, run Ruff/Django check/migration drift and related Pytest/Vitest/TypeScript/ESLint. Use synthetic browser scenario for external-rate entry, no real writes.

### Task 5: Integration review and handoff

- [x] Review permission clearing, source identity collisions, unknown-vs-empty handling, submitted-history preservation, amount precision and external-rate ambiguity.
- [x] Resolve findings and rerun only covering tests.
- [x] Record migration/deployment prerequisites and historical repair as separate authorized follow-up, with screenshots and actual verification results. Leave work uncommitted for user review.

## Progress

- Implemented in the isolated worktree from dbbedb3; main and running services remain unchanged.
- Initial implementation verification before the source-trial-cost amendment: **496 passed in 93.91s**, adjacent output sync/multiline **83 passed**. Review fixes cover generic external-ID collisions and external rows leaking into the HR-position table; independent scoped re-review approved both fixes with no remaining blockers.
- Initial six-file frontend suite: **64 passed**. Synthetic Chromium: **5 flows passed**, with one cost-preview flow rerun after wording changes. Those screenshots remain in `scratch/external-cost-ui/`; amendment evidence is recorded separately below.
- Frontend checks, generated contract consistency, Ruff/ESLint, Django checks, migration drift and production build have passed. Browser verification uses synthetic APIs only, never business data.
- These are local, task-related verification results, not the complete repository test suite or remote CI. Production build retains the existing bundle-size warning (chunks over 500 kB).

## Release and data boundaries

- Apply the initial implementation's migration `annotation.0094_external_rate_work_stage` before running this backend; existing rates become `PRODUCTION` without changing their original amounts or hourly-consumption semantics. The source-trial-cost amendment adds no migration: external trial work uses source amounts, not internal HR costs or stored TRIAL rates.
- Configure external production rate category, work stage, cost method and effective date in project pricing settings. Missing or ambiguous production rates remain actionable errors rather than free labor. Retained TRIAL rates are labelled as unused by current calculation.
- Existing rows rejected before this change require an explicitly authorized source resync after deployment. This implementation does not execute source syncs, invalidate business results, repair records or recalculate historical reports.
- **Historical repricing remains a separate policy decision:** the existing latest-approved-quote invalidation/recalculation mechanism is preserved. A future first quotation can therefore reprice an earlier cost-only week when existing invalidation runs. This change does not promise frozen historical zero revenue and does not introduce an unapproved new freezing rule.
- A successful empty read does not need all-calendar-day coverage; absent work dates are skipped. Retirement of previously observed rows still requires deletion evidence. Failed/unread sources are not treated as verified emptiness.
- Final review noted an unbenchmarked follow-up: source work-item reconciliation can scan many historical weeks and query open sync tasks one week at a time. Its existing write limit is preserved; bulk-query performance optimization is separate from this behavior change.

## Approved source-trial-cost amendment

- Only positively identified external rows with work type `试标` change: each row's complete cost is the source `试标成本` amount. Same-person/day lines sum exactly; project/weekly totals never add the external-trial subset a second time.
- Existing source cells left blank remain zero. Missing columns, invalid amounts, source synchronization errors and identity conflicts remain actionable; no fallback to rate or HR cost is used.
- Internal trial costs and external production formulas are unchanged. The existing `external_trial_fee` detail field now exposes the original amount for trial rows as well as the separate production charge; its API description is updated.
- Trial detail labels use `按来源表试标成本`, show the source amount and mark fee rate/date/billing quantity not applicable. Existing TRIAL configuration is retained with an exclusion notice.
- Formula version V8 prevents reusing V7 computed results. No business re-sync, batch recalculation, service switch, merge or push is included.
- Amendment verification: **213 related backend tests passed**, **55 frontend tests passed**, **7 synthetic Chromium flows passed** (plus a screenshot-framing rerun). Ruff/ESLint, TypeScript/build, generated contracts, Django check and migration drift passed. Independent scoped review approved with no findings. This is task-related local verification, not full remote CI.
- Related integration regression also fixed: failed/partial/queued source-only project-cost previews have no persisted calculation status. Their component projection now retains source issues and null totals rather than raising an attribute error. Existing saved-report behavior remains unchanged.
- Current screenshots and exact commands are recorded in `scratch/trial-source-cost-ui.md` and `scratch/trial-source-cost-verification.md`. No commits, deployment, business source resync or batch historical recalculation were performed.
