# Output, attendance and inheritance fixes implementation plan

**Goal:** Resolve nine failed cases from Feishu table tblCR6P29sJkB5HE view vewjclymR3 (rev2556), grouped into seven fixes.
**Architecture:** Preserve raw evidence; apply shared domain rules for effective output. Validate source selection/schema before atomic configuration replacement. Attendance normalizes headers only, preserving row values. Scope-sensitive UI/API reuse existing permissions.
**Tech stack:** Existing Django/Ninja/PostgreSQL18 and React/Ant Design. No new dependencies.
**Spec:** User-approved seven-group plan in this chat, plus source cases D:/work/mmos-private-backups/test-review-20261117/failed.json and requirement excerpt requirements.json there.

## Constraints
No commits, merges, pushes, deployment, live business writes, source-sheet edits, approval actions or Feishu status updates authorized. Worktree base 4b5d5de7. Preserve unrelated work. Browser acceptance only in-app browser with synthetic data. Tests use owned disposable PostgreSQL/Redis; each task uses its own DB shard. Do not touch another task's files without coordination.

## Task 1 — source integrity (PRD-017, USE-005)
- [x] Reproduce missing sheet selection and incomplete 22-standard-column save acceptance.
- [x] Require explicit sheet for multi-sheet links; preserve concrete selection end to end.
- [x] Enforce 22 standard columns (not all26); blank cells remain distinct from missing columns. Preserve configuration/version/status/jobs on failure.
- [x] Own integration/use_cases/project_tables.py, integration/dto/project_tables.py, annotation/use_cases/output_source_validation.py, output_sources.py if needed; related source tests. Coordinate DTO changes; attendance agent owns attendance_headers.py.

## Task 2 — attendance usability (ATT231-18, EXT-005, ATT-106)
- [x] Reproduce null.trim on historical roster, row alignment, exact-header/additional-column rejections.
- [x] Normalize stars/whitespace/newlines/known aliases in headers; ignore unknown columns; reject missing/ambiguous/duplicate canonical fields. Preserve source rows and original cells.
- [x] Normalize nullable form inputs, fix header/body alignment, test existing vs missing data and single-row editing/access.
- [x] Own integration/attendance_headers.py and attendance frontend folders + corresponding tests. Do not edit project_tables.py or output DTO without root coordination.

## Task 3 — review and selection (SUB-031, USE-002)
- [x] Reproduce reviewer losing inheritance snapshot and dropdown limited to current-page projects.
- [x] Expose immutable inherited snapshot only to authorized applicant/reviewer, show original/final classification read-only.
- [x] Server-side scoped, paged project dropdown search independent of list filters; avoid stale results and permission widening.
- [x] Own annotation/use_cases/applications.py, relevant application/subproject UI, output/OutputPage.tsx and tests. Root coordinates API service/schema generation if necessary.

## Task 4 — effective output (PRD-063, PRD-064)
- [x] Reproduce null and unaccepted output effective value errors with real sync/read tests.
- [x] Shared policy preserves source raw/normalized values. Empty source effective -> output; unaccepted applicable output -> output; accepted source0 remains0; invalid values still fail.
- [x] Explicitly account for acceptance scope/date; do not infer acceptance from source confirmation. Ensure list/detail/summary/operating consumers agree and acceptance changes cannot leave cached business reads stale.
- [x] Own output normalization/sync/queries and operating sources, domain helper + tests. No live historical rewrite; document read-only impact inventory and authorized re-evaluation strategy.

## Task 5 — integration
- [x] Review task diffs, address findings, execute targeted tests and broader relevant regression.
- [x] Run static/typecheck/Django check/migration drift; regenerate contract/client if API changes.
- [x] In-app browser acceptance with synthetic data. Document exact passes and baseline failures, clean owned services, retain uncommitted worktree.

## Implemented behavior and rollout boundary

- PRD-017 / USE-005: multi-sheet links require concrete sheet selection; all22 standard columns are required before source publication;4 extensions remain optional. Invalid replacements preserve existing configuration/version/facts/jobs.
- PRD-063 / PRD-064: business effective quantity is derived independently of immutable source evidence. Source blank or output outside an ERP ACCEPTED interval uses output; accepted explicit zero remains zero. Partial acceptance requires both interval endpoints. Undated final acceptance covers through the explicit confirmation/effective date only.
- EXT-005 / ATT-106 / ATT231-18: recognized decorated/aliased attendance headers work; unrelated extra columns ignored, missing/ambiguous standard columns rejected. Nullable historical inputs no longer crash; numeric zero remains zero; employee numbers stay on one line. Original attachment showed wrapping, not proven data-column misalignment.
- SUB-031 / USE-002: authorized reviewers receive only permitted frozen inherited fields; project selection searches/paginates the authorized server collection and clears stale pending options.
- Existing output reads derive the new value without rewriting historical source JSON. New syncs persist typed business values and revisions. Acceptance changes invalidate weekly calculations transactionally; legacy cached results are marked pending, retain old amounts, and failed recalculations retain FAILED. Historical recalculation/backfill is not executed by this change.
- No new migration. OpenAPI/client regenerated. No live source edits, approvals, Feishu test-status writes, commits, merges, pushes or4185/runtime deployment performed.

## Verification evidence (2026-11-17)

- Frontend focused suite:107 passed; monthly row editor2 passed; pending search follow-up18 passed (overlaps focused suite).
- Integration source/attendance parsing:163 passed.
- Operating cache/weekly/recalculation regression:60 passed; query budgets4 passed.
- Acceptance lifecycle regression:68 passed,1 baseline failure (LEGACY permission denial).
- `pnpm verify:static`, `pnpm typecheck`, `pnpm api-client:generate`, Django check and migration drift checks passed; no schema changes detected.
- ChatGPT in-app browser: real legacy attendance page and submit modal rendered nullable synthetic data without white screen;8/8/0 retained and blank optional fields clear. Long employee number displayed without wrap. Output list/detail displayed business200 and original60. Browser fixtures make no live business writes.
- Independent static review: pending-search stale-option finding reproduced/fixed/re-reviewed; acceptance invalidation and legacy-cache scope re-reviewed. Runtime validation is recorded separately above.
- Unmodified archive baseline `4b5d5de7b76c1a90b71e0875d3a9461ace466c00` reproduced6 existing failed assertions: legacy acceptance permission denial(1), unknown-person error-code expectation(1), category omission/restoration revision-count expectations(4). These are not counted as passing or changed to hide failures. Each baseline run used a separate owned database from implementation runs.
- Final full output regression: core198 passed/5 proven baseline failures; source496 passed/1 intentional permission-mode skip. Total694 passed/5 baseline failures/1 skip. All new regression failures resolved. Temporary Vite4197 and owned PostgreSQL/Redis services stopped; worktree retained uncommitted.

## Integration authorization

The user subsequently authorized local commit and merge into main on2026-11-17. Push, deployment, manual service restart and historical data recalculation remain outside this authorization. The implementation-stage statements above describe the prior handoff state.
