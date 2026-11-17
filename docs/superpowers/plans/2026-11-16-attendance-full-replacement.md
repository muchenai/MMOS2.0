# Attendance full replacement Implementation Plan
> **For agentic workers:** Use subagent-driven-development to implement task-by-task.
**Goal:** Implement confirmed monthly attendance filters and atomic full-table replacement.
**Architecture:** Reuse PM/month aggregate and effective projection; freeze complete replacement before approval, apply atomically. UI navigation persists only local permitted filter state.
**Tech Stack:** React19/AntDesign/TypeScript; Django5.2/Ninja/PostgreSQL18.
**Spec:** ../specs/2026-11-16-attendance-full-replacement.md
## Global Constraints
Preserve prior customer-filter uncommitted changes. No commits/merge/deploy. No schema edits to applied migrations. All cross-module writes via services. Real business data untouched. Built-in browser only for UI acceptance.
## Task 1: Full replacement domain
Files: annotation/use_cases/attendance_month_changes.py, attendance_month_validation.py, attendance_month_jobs.py, models/attendance_month.py and new migration only if needed; tests/attendance_month/ existing suites.
- [x] Write failing tests: A/B → A/C removes B; bad/empty table preserves all; late replacement approval atomic; stale job/approval cannot overwrite newer; actor must authorize entire deletion scope; cross PM/month isolated; hand edits overwritten on next full import.
- [x] Run RED against isolated Postgres/Redis.
- [x] Implement complete snapshot semantics and historical replaced projection, preserving existing manual row mutation contracts. Proposed query filter API accepts target_id with target_type; applied table filtering happens before count/pagination.
- [x] Run related backend tests and Ruff; review spec and quality.
## Task 2: Filter navigation and preview
Files: attendance-month/AttendanceMonthWorkspace.tsx, MonthEffectiveTable.tsx, MonthChangeDetail.tsx, MonthHistory.tsx, api.ts; attendance/AttendanceWorkspace.tsx; relevant tests.
- [x] Add failing UI tests for month/PM preservation/no fallback, target cascade, URL/detail restoration, error retry and removed refresh controls.
- [x] Implement filters; backend target_id/type integrated in generated API client. Keep source target choices permission scoped.
- [x] Replace optional delete/exclude-error controls for full import with fixed complete-removal preview and blocking validation; retain manual-edit behavior.
- [x] Run scoped Vitest, lint, types; review.
## Task 3: Integration and evidence
- [x] Generate API schema/client, run verify:static, typecheck, related pytest/Vitest, manage.py check, migration drift.
- [x] Use isolated test services; built-in browser actual acceptance if login available, otherwise report exact blocker.
- [x] Final review, record test results and remaining baseline failures, preserve workspace without commit/deploy.
## Rulings
Existing customer-filter work belongs to same chat and is preserved. Development attendance files match main at inspection. Full replacement applies complete table submissions; row edit stays partial. Backend implementation must enforce full PM/month write authority before removal, not silently treat partial delegation as full authority.

## Verification record (2026-11-16)
- Backend lifecycle 27 passed; query/domain 30 passed with 1 known baseline deselected after reproducing exact failure on untouched main (`same_employee_can_attend_two_authorized_departments`). No new migration; manage.py check and migration drift passed.
- Frontend scoped suite 44 passed, additional navigation 6 passed and history 4 passed; final combined rerun recorded in scratch/attendance-replacement-vitest-final.log.
- verify:static, typecheck and contracts:check passed before final polling/page refinements; final rerun in scratch/attendance-replacement-*-final.log.
- Built-in browser tested real modified components with synthetic API fixtures only: type/object filtering, reload preserving URL/filter, history replacement marker and desktop layout. No real Feishu submission, approval, or authenticated end-to-end acceptance claimed. Temporary port 4187 preview removed after inspection.
- Review findings fixed: history page reset on PM/month change; manual approval waiting no longer polls every two seconds; positive integer URL parsing. Queued/running only polls; focus refreshes history.
- No commit, merge, push or service update. Prior customer-filter work preserved.

Final result: frontend combined 54/54 passed, backend lifecycle 27/27 and domain/query 30/30 selected passed (1 pre-existing baseline excluded and reported). Final verify:static passed after resolving focus listener Hook dependency; typecheck and contracts:check passed. No database migration required. No remote CI run.
