# Task 1 — quotation amendments integration with pinned main

Status: implemented, focused verification passed, ready for controller independent review and Task 2 frozen acceptance. No push, live deployment, business migration, or final full backend/browser run was performed.

## Scope and history

- Workspace: `D:/project/Intelligent Business Analysis Platform/.worktrees/quotation-amendments`.
- Branch: `codex/quotation-amendments-main-integration`.
- Verified pre-merge HEAD: `5401065555e0d2749a699e9b916bf1ea3ba12f61` (pinned main).
- Feature second parent: `5367160ce4de2093f96ebd37fa8f78a0f6dfb184`.
- Tracked tree was clean before merge; the new integration plan was the sole visible untracked worktree file. Read root AGENTS and `git show 5367160:docs/superpowers/specs/2026-10-15-quotation-amendments-design.md` before merging.
- Used `git merge --no-ff --no-commit 5367160ce4de2093f96ebd37fa8f78a0f6dfb184`; this is a real merge preserving both histories.
- Every git invocation used both exact command-scoped safe.directory values. Commit identity is command-scoped `Drcheng71 <458369123@qq.com>`.
- No subagents/reviewers dispatched. No original acceptance plan/evidence contents were read or edited. Existing feature documentation/evidence enters the merge unchanged from its parent.

## Conflict decisions

| Conflict | Resolution and preserved behavior |
| --- | --- |
| annotation/types.py | Explicitly export attendance detail/submission, output job, and quotation amendment DTOs alongside existing quotation/signing/acceptance DTOs. |
| approval/api.py | Union all six fixed todo detail families and all review response families; retain attendance/output IDs and add amendment ID. |
| approval/use_cases/todos.py | Query union includes initiation, quotation, acceptance, output backfill, monthly attendance and amendment. Retain existing attendance lock ordering, output date rejection, subproject idempotent dispatch and add amendment review dispatch. |
| audit/services.py | Union explicit safe field and action allowlists for project groups/subprojects/output and quotation amendments/adjustments; no raw snapshot logging added. |
| test_granular_project_operations.py | Preserve exact feature set assertions and main additions: annotation catalog is exactly 81, all five amendment operations independently represented. |
| test_granular_settlement_catalog.py | Independent literal baseline expands to main's 108 codes; five exact amendment codes/scopes produce exact 113-code union, 111 integrated and two pending. Preserve subproject definition and no-automatic-grant assertions. |
| test_granular_settlement_migrations.py | Preserve main output-source/group permission non-grant assertions and exact feature catalog equality; expected total becomes 113. Add separate pinned-main upgrade regression. |
| ProjectDetailFields.tsx | Preserve empty field-grid guard, category tabs and personnel behavior; pass denial callback through signing section for sensitive-state cleanup. |
| QuotationPage.test.tsx | Preserve main project_type/source_type/source_application fixtures and tests; add all three amendment capability defaults. |
| TodoPage.tsx | Union six task schemas and rendering branches, preserve attendance/output/subproject behavior and amendment comparisons/decision pane. All labels retained. |
| quotationFixture.ts | Preserve typed ORDINARY project/source and signing fields; add amendment capabilities with false defaults. |
| contracts/openapi/schema.json and generated schema.d.ts | Regenerated together from merged Django source. Neither generated side selected manually. |
| playwright.project.config.ts | Retain exact owned-database/runner/fixture checks and LEGACY workflow/remaining partitioning; add quotation-amendments.spec.ts only to GRANULAR selection. |
| run-project-e2e.py | Keep extracted attendance/subproject/group fixture modules and partition ownership machinery. Exact fresh catalog is 113; converter is 91 implemented plus 22 manual-only, with five amendment operations independently retained. |

Auto-merged routes, model exports, quotation models/schemas/services, IAM catalog/converter/authorization, breadcrumbs, file access, signing and quotation queries were inspected. The existing PROFIT amendment upload path coexists with the main OUTPUT and SIGNING paths. Old signing facts/approval snapshots are not overwritten by amendment operations. Main project-group, attendance/output and subproject public service boundaries remain present.

## Non-mechanical failures, RED evidence and corrections

### Name uniqueness compatibility

First focused batch: **210 tests, 201 passed and nine failed** (see `task-1-focused-backend.log`). Eight failures were synthetic fixtures violating main's `project_name_normalized_uq`, not a reason to weaken uniqueness:

- Five quotation summary/scope cases cloned a Project, changed only project_code and retained the same name.
- One signing query-budget case did the same in a four-project loop.
- Two granular application approval/direct-create cases used the name of an existing fixture project for a newly established project.

Corrected only synthetic names: distinct quote clones, distinct signing clones and `待立项项目` for the pending application snapshot. All original scope, pagination, query-budget, independent permission and approval assertions remain.

### Windows credential-file ownership

The ninth RED was the existing real filesystem ACL test: owner was `BUILTIN\\Administrators` instead of the current user SID. Python 3.13's restrictive Windows mode created a protected DACL, but elevated token ownership still defaulted to the group.

Added narrow owner assignment with PowerShell Get-Acl/SetOwner/Set-Acl after exclusive directory/file creation and **before JSON credentials are written**. Restricted DACL and POSIX 0700/0600 behavior remain. Failure aborts credential generation. No credential contents appear in the command or logs. The mkdir unit fixture now actually executes its wrapped filesystem operation, so owner verification runs against a real directory.

The failed/covering fixture and runner safety/protocol rerun was **32 passed in 47.63s** (`task-1-focused-green.log`). Real ownership plus exclusive file creation was rerun again after final shell-string formatting in the 35-case covering batch and passed.

### Child quotation boundary

Upstream todo/subproject/group focused batch: **182 tests, 180 passed and two failed** (`task-1-upstream-todos.log`). Both failures were main's existing LEGACY/GRANULAR child read contract asserting every quotation-context capability false. Feature amendment capabilities exposed repricing on a child quote confirmed by its initiation approval.

Escalated this material semantic question. Controller ruled to preserve main's explicit read-only SUBPROJECT boundary; the older feature spec is not authorization to invent a child repricing workflow. Decision is reflected in the refreshed brief/plan and quotation-amendments runbook.

Added 20 parametrized regression cases (LEGACY/GRANULAR × service/real session HTTP × context/history candidates/preview/request/direct). Payloads include a real child acceptance batch and attempted history amount adjustment. They assert child-specific 409, unchanged quote version/price and acceptance amount, and no amendment row. RED command failed on the first new service-context case with DID NOT RAISE (`task-1-child-red.log`). Existing upstream capability tests were already RED before the fix.

Then fenced amendment source by both project_type and quotation source, disabled added child capabilities, rejected child editing context/candidates/preview/submit/direct/review through the shared current-quote guard, and preserved ordinary project behavior. Requests/direct submits assert the child-specific rejection, so an invalid fingerprint alone cannot satisfy the test. Final child file: **46 passed in 29.77s**, comprising 26 existing cases plus 20 new cases (`task-1-child-green.log`). Ordinary amendment/adjustment/query plus actual ACL covering batch: **35 passed in 62.89s** (`task-1-boundary-covering-green.log`).

## Append-only migration evidence

Added only these empty merge migrations, with `operations = []`:

- annotation `0063_merge_quotation_amendments_and_output`, dependencies `0062_projectoutputconfiguration_field_mapping` and feature `0051_quotation_amended_zero`.
- iam `0023_merge_quotation_amendments_and_project_groups`, dependencies `0022_register_project_group_permission` and feature `0018_register_quotation_amendment_permissions`.

Graph inspection reports exactly those single annotation/iam leaves (`task-1-graph.log`). Full empty migration succeeded on the exact owned synthetic database `mmos_integration_t1_20261016`, including both histories and both merges (`task-1-empty-migrate.log`).

New `test_pinned_main_upgrade_preserves_quote_facts_and_exact_permission_grants` passed separately (`task-1-main-upgrade.log`). It constructs the exact pinned-main annotation/iam leaves with feature migrations unapplied, creates synthetic original quote facts and a direct existing permission grant, upgrades to merged leaves and verifies quote facts, old permission IDs/grants and five ungranted amendment definitions. Existing two historical branch-upgrade tests also passed in the initial focused batch. No existing migration contents were changed relative to either parent; the merge only adds migrations from the opposite history plus the two new empty merges.

## Exact verification commands and results

Unless stated otherwise cwd is the integration workspace. Every environment-dependent command first dot-sourced `. 'D:/project/Intelligent Business Analysis Platform/scratch/local-env.ps1' -TestEnvironment`; test DB names below are synthetic and all connections are PostgreSQL 18 on `127.0.0.1:55445`, Redis `127.0.0.1:55446`. Test settings/fixtures disable or replace external Feishu/TOS effects. No business DB 5432/Redis 6380 or live service mutation was used.

1. `uv sync --locked --project apps/erp-server` and `pnpm install --frozen-lockfile`: passed, lockfiles unchanged. uv reported hardlink fallback to copy (cache/filesystem layout); not a dependency resolution failure.
2. `pnpm api-client:generate`: passed twice, final logged in `task-1-api-generation.log`. `pnpm contracts:check`: passed, current schema/client reproducible (`task-1-contracts.log`).
3. `pnpm lint` and `pnpm typecheck`: workspace passed, zero warnings/errors (`task-1-lint.log`, `task-1-typecheck.log`).
4. `pnpm --filter @mmos/web-admin test src/features/quotations src/features/todos src/features/projects/ProjectDetail src/features/settlement src/shared/components/ControlledFileUpload.test.tsx src/app/breadcrumbs.test.ts`: **18 files, 257 tests passed** (`task-1-frontend.log`).
5. With POSTGRES_DB=`mmos_integration_t1_20261016`: `uv run --project apps/erp-server pytest apps/erp-server/tests/test_quotations.py apps/erp-server/tests/test_quotation_amendments.py apps/erp-server/tests/test_quotation_adjustments.py apps/erp-server/tests/test_quotation_cash.py apps/erp-server/tests/test_quotation_query_performance.py apps/erp-server/tests/test_quotation_signing.py apps/erp-server/tests/test_project_signing.py apps/erp-server/tests/test_granular_settlement_catalog.py apps/erp-server/tests/test_granular_settlement_migrations.py apps/erp-server/tests/test_permission_converter_coverage.py apps/erp-server/tests/test_granular_project_operations.py tests/e2e/test_runner_safety.py tests/e2e/test_output_protocol.py tests/e2e/test_group_protocol.py tests/e2e/test_attendance_protocol.py -q --tb=short`: initial **201 passed, nine failed**, all nine corrected and covered as above. This was focused backend plus runner/protocol tests, not full backend or browser acceptance.
6. Same DB variable: `uv run --project apps/erp-server pytest apps/erp-server/tests/test_quotation_query_performance.py apps/erp-server/tests/test_project_signing.py::test_signing_list_uses_bounded_queries_with_complete_approved_material apps/erp-server/tests/test_granular_project_operations.py::test_direct_eligibility_does_not_turn_normal_submit_into_direct apps/erp-server/tests/test_granular_project_operations.py::test_successful_approval_needs_no_project_view_and_forbids_self_review tests/e2e/test_runner_safety.py tests/e2e/test_output_protocol.py tests/e2e/test_group_protocol.py tests/e2e/test_attendance_protocol.py -o addopts='--strict-markers' -q --tb=short`: **32 passed**.
7. With POSTGRES_DB=`mmos_integration_t1_mainupgrade_20261016`: `uv run --project apps/erp-server pytest apps/erp-server/tests/test_granular_settlement_migrations.py::test_pinned_main_upgrade_preserves_quote_facts_and_exact_permission_grants -q --tb=short`: **one passed**.
8. With POSTGRES_DB=`mmos_integration_t1_upstream_20261016`: `uv run --project apps/erp-server pytest apps/erp-server/src/modules/annotation/tests/test_attendance_reviews.py apps/erp-server/src/modules/annotation/tests/test_output_requests.py apps/erp-server/src/modules/annotation/tests/test_subproject_read_compatibility.py apps/erp-server/src/modules/annotation/tests/test_subproject_reviews.py apps/erp-server/src/modules/annotation/tests/test_project_group_hooks.py -q --tb=short`: initial **180 passed, two failed**; the two are covered GREEN by item 10.
9. With POSTGRES_DB=`mmos_integration_t1_child_20261016`: `uv run --project apps/erp-server pytest apps/erp-server/src/modules/annotation/tests/test_subproject_read_compatibility.py -k 'amendments_and_historical' --reuse-db -x -o addopts='--strict-markers' -q --tb=short`: **one intended RED, 26 deselected**, stopped on first new case before implementation.
10. Same child DB variable: `uv run --project apps/erp-server pytest apps/erp-server/src/modules/annotation/tests/test_subproject_read_compatibility.py --reuse-db -o addopts='--strict-markers' -q --tb=short`: **46 passed**.
11. Same child DB variable: `uv run --project apps/erp-server pytest apps/erp-server/tests/test_quotation_amendments.py apps/erp-server/tests/test_quotation_adjustments.py apps/erp-server/tests/test_quotation_query_performance.py tests/e2e/test_runner_safety.py::RunnerSafetyTests::test_owned_directory_and_synthetic_file_have_restrictive_actual_acl tests/e2e/test_runner_safety.py::RunnerSafetyTests::test_session_fixture_is_exclusively_created_private_before_write --reuse-db -o addopts='--strict-markers' -q --tb=short`: **35 passed**.
12. From `apps/erp-server`: `uv run ruff check .` and `uv run ruff format --check .`: passed; **754 files formatted** (`task-1-ruff.log`, `task-1-ruff-format.log`). From workspace: `uv run --project apps/erp-server ruff check tests/e2e/run-project-e2e.py tests/e2e/test_runner_safety.py`: passed (`task-1-e2e-ruff.log`). E2E format check under backend line-length configuration also passed for both files.
13. With the owned base DB above: `uv run --project apps/erp-server python apps/erp-server/manage.py migrate --noinput`, `uv run --project apps/erp-server python apps/erp-server/manage.py check`, and `uv run --project apps/erp-server python apps/erp-server/manage.py makemigrations --check --dry-run`: all passed; check reports no issues, drift reports no changes. Base DB was created explicitly through a PG55445 postgres administrative connection before migrate.
14. Graph/catalog inspection through Django shell: annotation single leaf 0063, iam single leaf 0023, exact catalog **113 / annotation 81**, converter **91 implemented / 22 manual-only**.

Invocation caveats recorded rather than hidden: the initial drift attempt warned the synthetic base DB did not yet exist; the database was then explicitly created/migrated and check/drift reran without warning. A root-level Ruff format check initially included E2E files under a different default width; only two backend files needed repository formatting. An explicit backend config invoked from workspace produced 263 mostly first-party import-classification diagnostics on unchanged files; rerunning from the project's native directory passed without modifying any unrelated imports. One new concatenated PowerShell command string was parenthesized and shortened for lint. Git emitted expected LF-to-CRLF worktree warnings on new files.

## Self-review and handoff

- Conflict-marker search across backend/frontend/generated contracts/E2E found none; unmerged index list is empty; staged source diff --check is clean. Raw evidence logs preserve SQL whitespace literals and terminal blank lines, and controller briefs preserve their trailing blank line; an unrestricted check reports only these evidence-file whitespace diagnostics.
- Compared migration path statuses against both parents: no existing migration modifications/deletions; only opposite-parent migrations and two new empty merges.
- No tests/assertions skipped or deleted to obtain GREEN. Exact catalog assertions represent both histories; query budgets and security assertions remain.
- Main checkout status remains tracked-clean, with only the pre-existing unrelated CLI design spec files untracked. No main files, current service processes, business DB/data, credentials or auth policy were changed.
- No full backend run was started. No browser workflow acceptance claimed. Task 2 owns one final frozen full backend and the required browser evidence after independent review.
- Intentional product limit: child quotations remain immutable through independent quotation workflows, even with amendment permissions. A child repricing feature requires separate workflow design.
- The synthetic base DB and --reuse-db child test DB remain isolated on PG55445 for reproducible follow-up; no business database cleanup or broad deletion was performed.
- Commit subject: `Merge quotation amendments with current main and preserve workflow boundaries`; parents are the pinned main and feature above. Controller can retrieve the resulting SHA with git rev-parse HEAD and package independent review.
