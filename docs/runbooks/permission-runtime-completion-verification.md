# Permission runtime completion verification — 2026-10-09

## Final development review outcome

The whole-branch review of `54dc1e6..076c68c` identified two P2 defects:
mounted permission consumers omitted invalidation, and LEGACY lifecycle projections
advertised manager-only actions to ordinary editors. Both were repaired in
`f6d7bb9a8e6729b559d9f9e3d30f1330a50476eb`. The single scoped rereview approved
both repairs and found no new Critical/Important breakage in the fix. Its recorded
covering evidence is 124 backend tests, 85 frontend tests, and the strengthened
11-case mounted invalidation run. These are scoped results, not a fresh full-suite
certificate. Earlier pending-review and failed-run descriptions below are historical
checkpoints; the final repair sections record their resolution.

Development implementation and review are complete on the pinned branch. Latest-main
integration, unproven historical login/link migration preservation, protected target
preview and explicitly authorized deployment/cutover remain release prerequisites.
No real environment has been migrated or switched by this work.

This is development evidence, not a business cutover authorization. Work was isolated
to `codex/permission-runtime-readiness`, Task 3 base
`18c783f3da8a8a1e5592c54eff01d6e9d15504f2`, PostgreSQL 18.6 and frozen dependencies.
The release integrates pinned main `54dc1e6d60c4bd8b919dcb20599dba43863f7293`
and permission source `f496a19302c0106ca181c8f8ac841e8e86e5b01f`.
Moving main was **not** merged: the read-only observed main SHA subsequently became
`39039272dcd55e2028b86885e47263e1b979151e`. A separately authorized integration,
review and affected verification of that growth is a release prerequisite.

## Runtime coverage and operator preconditions

The exact business catalog contains 86 integrated operations: annotation 67, HR 6,
organization 9, IAM 2 and audit 2. Eight historical read-only definitions make 94
catalog entries. Converter coverage is the exact business-code set, version
`retained-execution-files.v3`, not a count-only bypass. Fresh/full migrations remain
LEGACY and create no roles/bindings/scopes. The owned upgrade verifier proves the
specific baseline Permission/ContentType rows, seeded grant edges and business rows
listed below survive; it does not prove historical login-binding preservation.
No old migration was edited.

GRANULAR enforces quotation, customer maintenance, permission-read/person-link,
audit self/full, execution/output configuration, recruitment/retry, controlled-file
purpose and ownership, HR/organization, acceptance/settlement/lifecycle independently.
Permission publication and conversion remain active-superuser only. Operation grants
do not bypass current assignment, scope, status/version/money/evidence, independent
review, direct-create department or self-review checks. Audit allows across both view
codes are unioned before all denies are subtracted; audit self is the caller's actor ID.

Historical project-only and finance-only grants can genuinely differ on controlled
file purposes. These differences block conversion. Do not globally pregrant quotation,
edit source data, remove deny assertions or set the mode table to obtain green output.
Pending/dormant configurations do not automatically become effective.

Before a real release: approve a matching code/contract/client/frontend SHA, protected
backup and tested restoration, complete migration graph, stopped/controlled writers
and workers, reviewed identities/assignments/policy/legacy source graph, and a current
unblocked signed preview. Follow [cutover procedure](granular-permission-cutover.md).
The CLI creates its output exclusively but does not enforce private parent ACLs.
Independently verify a private, non-reparse operator-controlled parent outside every
checkout **before** invoking it; verify file ACLs afterwards. Reports contain a signed
credential: no logs, screenshots, shell transcripts/history, public artifacts or Git.
Protect apply-token argument collection or use a protected operator Python session.
Keep a sanitized evidence summary separate from the protected report.

## Commands and immutable full-run evidence

Commands below ran from this worktree; backend commands use `apps/erp-server` unless
prefixed `--project`. Full gates ran once; subsequent checks were affected cohorts,
not blind full-suite repetition. `uv` was
`C:/Users/Administrator/.local/bin/uv.exe`; Git was `D:/软件/Git/cmd/git.exe`.

| Gate | Actual result |
| --- | --- |
| `uv run ruff check src tests` | Passed. |
| `uv run ruff format --check src tests` | Initial three test-file CRLF/LF formatting failures; mechanically formatted only test files. Final check: 414 files already formatted. |
| `POSTGRES_DB=mmos_runtime_task3_full_20261009 uv run pytest -q` | Completed 100%, exit 1, seven failures. Collect-only proved 1,238 original tests; 1,231 passes inferred from collection minus failures, not a printed full-run pass total. No full rerun. |
| `uv run pytest --collect-only -o addopts='--strict-markers' -q` | 1,238 original tests collected; no database writes. Later three new regression tests are separate. |
| `pnpm lint`, `pnpm typecheck` | Passed; repeated after affected test changes, passed. |
| `pnpm test:web` | 434 passed, 7 failed, 441 tests; 45 passed/5 failed files; 601.27s. No full rerun. |
| `pnpm build:web` | Passed separately despite test-chain failure; Vite 3,245 modules, 7.96s. |
| `pnpm contracts:check` | Passed: OpenAPI and generated client up to date; no DTO/route change. |
| `uv run --project apps/erp-server python tests/e2e/test_runner_safety.py` | 9 passed initially in 4.223s; final affected discovery/ACL rerun 9 passed in 3.704s. |
| `pnpm test:e2e` | Initial smoke 12 passed/3 failed, 15 tests, 18.1s. |
| `uv run --project apps/erp-server python tests/e2e/run-project-e2e.py` | Initial owned real suites: LEGACY 4 passed/3 failed (7 tests, 3.7m); GRANULAR 6 passed/9 failed (15 tests, 6.2m). |

Do not present the original full gates as green. Focused results below establish the
specific repairs, but are not a second full gate certificate.

## Backend failure-to-repair correspondence

Original failures: `test_granular_business_catalog_is_integrated_after_hr_organization_callers`
had obsolete annotation count 54 (actual 67); coverage-incomplete regression had
obsolete 68 after deliberately removing one operation (actual 85 of 86); both
historical migration parametrizations expected obsolete IAM leaf 0011 (actual 0014);
two settlement history tests exposed a valid nullable initiation actor raising
`KeyError: None`; capability budget saw 630 queries against unchanged limit 35.

Repairs retain exact coverage/missing-operation assertions and all historical fields,
PKs and edges, while allowing additive V2 columns. Nullable history uses the existing
`系统/未认证` display convention; GRANULAR still conceals an unowned application.
Capability evaluation reuses one fresh call-local IAM context, not a global/session
cache. The new GRANULAR budget test was first RED: 1,361 queries/1.613s. GREEN:
22 queries/0.035s and the next call after revocation 20 queries/0.024s; budget remains
35. Audit union/deny removal, revocation and exact `valid_until` boundary are checked.

Affected backend commands/results:

- `POSTGRES_DB=mmos_runtime_task3_focused_20261009 uv run pytest -o addopts='--strict-markers' -q tests/test_project_authorization_runtime.py tests/test_granular_settlement_projections.py tests/test_permission_converter_coverage.py tests/test_granular_settlement_migrations.py tests/test_granular_project_operations.py`: 93 passed/2 failed, 95 tests, 106.68s. The two failures were a newly incorrect assertion on intentionally hidden application data and exact old/new column-set equality; both corrected narrowly.
- `POSTGRES_DB=mmos_runtime_task3_history_20261009 uv run pytest -o addopts='--strict-markers' -q tests/test_granular_settlement_projections.py tests/test_granular_settlement_migrations.py`: 17 passed, 75.73s, including nullable-history regression.
- `POSTGRES_DB=mmos_runtime_task3_budget_red_20261009 uv run pytest -o addopts='--strict-markers' -qs tests/test_capability_evaluation_budget.py::test_granular_capability_budget_and_next_call_revocation`: 1 failed, 11.96s (expected RED).
- `POSTGRES_DB=mmos_runtime_task3_budget_green_20261009 uv run pytest -o addopts='--strict-markers' -qs tests/test_capability_evaluation_budget.py tests/test_project_authorization_runtime.py`: 14 passed, 14.47s; same-user next-call revoke and audit/time-boundary cases passed.
- `POSTGRES_DB=mmos_runtime_task3_capabilities_20261009 uv run pytest -o addopts='--strict-markers' -q tests/test_granular_retained_permissions.py tests/test_directory_accounts.py tests/test_granular_project_operations.py`: 104 passed, 53.30s.

Each Pytest cohort used a distinct uncreated synthetic base name and the test-settings
SHA256-derived `test_mmos_granular_…` database. Never reuse a business or another
cohort's database. Pytest cleanup is checked separately before handoff.

## Applied migration proof

`tests/e2e/verify-runtime-migrations.py` creates exact absent randomly named owned
local databases, validates PostgreSQL 18 first, and drops only its own database
after proving current ownership. It reads migration targets from pinned Git trees,
uses the full final leaf graph, and compares all historical fields of the baseline
Permission and ContentType rows, plus its one seeded User, Person, Group, RoleProfile,
AuthorizationBinding, PermissionScope, Customer, Project and AcceptanceBatch. It also
checks the seeded user's group/direct permission edges, group/role permission edges
and scope's permission ID. Those exact rows/edges are proven, not arbitrary historical
records. No LoginGrant, FeishuIdentity, LegacyFeishuIdentity or UserPersonLink was
seeded/snapshotted; their applied-history preservation remains unproven by this verifier.
MigrationExecutor omits `post_migrate`;
the verifier explicitly creates historical model permissions as an actual baseline
`migrate` command would, before capturing IDs/data and upgrading.

Fresh origin passed check/drift/default LEGACY/no grants on
`mmos_runtime_verify_ec357f84196846d4b95a71d605c690ca`.
`MMOS_GIT=D:/软件/Git/cmd/git.exe uv run --project apps/erp-server python tests/e2e/verify-runtime-migrations.py --origins main source`
passed for main database `mmos_runtime_verify_d542d7c636d743cb860425be1a3b5c37`
and source `mmos_runtime_verify_d65c25148d6b4badad6abe328351f039`.
Each reported `check` with zero issues, `makemigrations --check --dry-run` with no
changes, and verified owned database absence after cleanup. Earlier verifier setup
failures (replaced migration target, omitted model permissions, custom primary-key
name) are preserved as failed-run provenance; none changed historical migrations.

## Frontend failures, warnings and focused evidence

The seven full Vitest failures were: two stale assertions excluding main's refresh
buttons (ApplicationDetail/RequirementsPage), plus five 15s timeouts (permission
editor, three creation-success cases, mounted settlement allocation validator).
The unchanged timeout cohort ran with
`pnpm exec vitest run src/features/permissions/PermissionManagementPage.test.tsx src/features/projects/GranularPermissions.test.tsx src/features/settlement/GranularSettlement.test.tsx -t 'does not send output flags|keeps .* success readable|blocks deferred real form completion after mounted allocation' --reporter=dot`:
4 passed/1 failed/84 skipped, 38.80s. This does not prove the failures were flaky.
Corrected refresh cases passed (2 passed/43 skipped in the three-file focused run).
The editor was diagnosed and scoped to its real dialog; wrong named/stale-node
attempts failed and were retained. Final focused original-name test passed without
increasing 15s: 1 passed/16 skipped, test 12.31s (16.37s run). Margin remains small.

Warnings were not suppressed or dependencies changed:

- jsdom 27.4.0/@acemir CSSOM rejects AntD Tabs generated empty custom properties
  `--ant-tabs-horizontal-item-margin:;` and `--ant-tabs-horizontal-item-margin-rtl:;`:
  diagnostic causes `Unexpected ;` at line 1 chars 552/591. A temporary additive
  jsdom error listener preserved the original errors and identified the CSS.
- AntD quotation `Input.TextArea autoSize` uses `@rc-component/input`
  `calculateNodeHeight`; jsdom has no layout, empty computed padding/border values
  become `parseFloat(...)` NaN. An isolated DOM diagnostic reproduced the warning.
  Real LEGACY quotation tests checked finite textarea heights greater than 20 and
  no CSS/NaN browser console errors. This is not a claim that jsdom measures layout.
- TOS dependency emitted `SyntaxWarning: invalid escape sequence '\d'` in `tos/utils.py:1155`.
- Vite emitted its standard >500k chunk warning (largest 806.76k); browser runners
  emitted NO_COLOR/FORCE_COLOR precedence warnings. No warning was hidden.

Smoke failed because mocked capabilities omitted mode/new audit operations and the
stage-denial mock returned success. Corrected only those fixtures: three-file run
2 passed/1 failed (14.2s); remaining main denial text/breadcrumb assertion corrected,
one-test run passed (9.2s). Real assertions, not mocked API responses, cover permissions
in the owned browser suite.

## Real browser evidence and final limits

The new retained spec is explicitly included in GRANULAR `testMatch`; so are existing
V2 quotation and acceptance cases. Four finance/return/lifecycle fixtures are explicit
lawful **V1 origins** in the owned database, matching the existing staged V1 seed.
New V2 project creation/approval is never downgraded or forced past WAITING_QUOTE.
Historical finance fixture quotation-read grants are explicit and narrow to mirror
equivalent old file-purpose access; newly granular financial operators receive only
their tested action set. Separate validation actors avoid cascading grants after a
failed test. API status/assertion failures include response details.

First affected BOTH run selected quotation/staged/retained/PMO/granular-settlement/V2:
LEGACY 3 passed/1 failed (4 tests, 1.7m); GRANULAR 5 passed/7 failed (12 tests, 8.4m).
Observed repairs: actual list/detail GET waits, mode-specific exact lifecycle response
fields, main's `已退回` label, and GRANULAR acceptance drawer. LEGACY lifecycle returns
the allowed full summary; GRANULAR returns only four mutation-receipt fields.
The LEGACY failed staged case then passed alone (39.8s test, 44.0s run).

After the call-local performance repair, the seven-case GRANULAR run finished
3 passed/4 failed (5.3m): both quotation cases and return-only passed. No timeout
was increased. V2 and retained had concrete remaining test-target issues (default
billing tab and overlapping dropdown options) and were rechecked separately.

Before round 1, two existing cases were explicitly **not passed**:

- `tests/e2e/project-specs/pmo-todos.spec.ts:115` at `f19ccf2` (now `:139`): after the independent PMO
  `POST /api/v1/approvals/todos/6/review` returned 200, expected `已通过`; actual
  page snapshot remained the main loading skeleton. The previous detail GET returned
  200, but no subsequent completed detail GET was recorded before assertion failure.
- `tests/e2e/project-specs/staged-settlement.spec.ts:66` at `f19ccf2` (now `:79`): after
  `POST /api/v1/annotation-projects/acceptances/4/review` returned 200, expected the
  row's `待客户确认`; actual acceptance workbench remained loading (empty statistic
  placeholders, loading project selector and skeleton instead of rows). The review
  response succeeded; the subsequent list render was not proven complete.

These were unresolved integrated browser limits, not proven flaky tests or proven
domain authorization failures. The bounded round-1 evidence below assesses the loading/response sequence
and readiness before release; passed API mutations do not substitute for these UI
assertions. Individual request durations were not instrumented in that run, so only
the displayed assertion timeout is claimed (5s), not a fabricated endpoint duration.

Final seven-case command was
`uv run --project apps/erp-server python tests/e2e/run-project-e2e.py --mode GRANULAR acceptance-v2.spec.ts granular-settlement.spec.ts pmo-todos.spec.ts quotation-workflow.spec.ts retained-permissions.spec.ts staged-settlement.spec.ts -g 'paused final|return-only|PM review|quotation |retained IAM|staged acceptance'`:
3 passed/4 failed (5.3m). After the two specific target corrections,
`uv run --project apps/erp-server python tests/e2e/run-project-e2e.py --mode GRANULAR acceptance-v2.spec.ts retained-permissions.spec.ts`
passed **2/2** (1.5m): V2 test 1.1m, retained test 21.1s. Retained proves real admin
role/binding preview/save, ordinary read-only configuration, person-link save,
audit self/full/deny-self union semantics, role removal and four direct API403s.
V2 proves controlled uploads, actual quotation approval, submit/independent review,
delivery completion, continued prior-stage approval, and real UI `complete-zero`200.
At that point PMO/staged remained the two explicitly unresolved cases above; that
browser run was not all green. V2 billing does have a frontend entry:
`InvoiceLedger` defaults to real invoices in GRANULAR and offers the existing
`开票事项` tab; that tab contains `BillingRequests`/zero-amount processing. Earlier
missing-UI suspicion was disproved by bounded source inspection, without UI/domain
changes. The V2 case retains real UI zero-finance completion, not an API substitute.

Every browser run creates new owned synthetic DBs/offline sessions, refuses existing
DBs/nonlocal hosts/4175, disables traces/video, redacts request query strings, removes
credentials and verifies the exact owned database absent. Screenshots contain only
synthetic UI data. Runner ACL checks prove its synthetic fixture parent/file privacy;
they do not prove privacy of an arbitrary operator preview parent.

Read-only final cleanup checked exactly 21 completed cohort names (six uncreated
Pytest bases, six SHA256-derived test DBs, three migration DBs, six completed browser
DBs), all absent. The final two-case database
`erp_e2e_3b91b2fca3e742f5adab0d0b394ead63` was then removed and verified absent by
the runner. Temporary warning diagnostics were removed; no business database,
real grant, historical migration, 4175 server, other checkout/index, push or deployment
was touched. Final backend Ruff: all checks passed/414 files formatted; runner
files separately all checks passed/three files formatted; `git diff --check` passed.

Handoff is development verification evidence, not a completed release/cutover gate.
Final read-only review, moving-main integration and protected target-environment
preview remain required before any real deployment or cutover. Original full failures
remain recorded even when their affected tests later pass.

## Task 3 review repair round 1 — base `f19ccf2`

Review Important 1–2 are repaired in tests, not by changing business state/UI or
authorization. The visible/enabled approval control establishes initial detail
readiness; the todo ID comes from the current URL. `mutationAndRefresh` registers
the exact POST and a new exact-ID GET **request** before the click, binds the response
to that request object, and awaits both complete transfers and JSON bodies. The test
asserts APPROVED task/application IDs, nonzero approved project linkage and no review
actions before the real `已通过` UI (`pmo-todos.spec.ts:139`). The top-level task
`project_id` remains null because the submission snapshot predates project creation;
the live application project ID must match the POST receipt.

Staged review first awaits the initial list body and exact submitted acceptance row,
then binds the new same-path/same-query GET before confirmation. POST and fresh list
must agree on exact acceptance/project IDs and INTERNAL_APPROVED before real
`待客户确认` (`staged-settlement.spec.ts:79`). Customer confirmation similarly checks
ACCEPTED then real `客户已确认`; financial, guarded lifecycle and final `已结项`
assertions remain. Logs contain only labels, methods, paths, status, relative start/
finished milliseconds and a fixed failure event: no headers/body/query/credentials.
No sleeps, retries, timeout increases, API substitutes or dependency changes.

Exact bounded browser commands:

- `uv run --project apps/erp-server python tests/e2e/run-project-e2e.py --mode GRANULAR pmo-todos.spec.ts -g 'PM review'`: first 1 failed, test 57.3s. Refreshed APPROVED body/actions/UI and failed-trial retrospective/direct-initiation passed; newly reached old `QUOTING` assertion failed with actual `WAITING_QUOTE` at `:185`. Original failure evidence retained here, not called flaky.
- Pinned `54dc1e6` `trials.py:302` and current `trials.py:349` both choose WAITING_QUOTE on V2 trial SUCCESS (QUOTING only V1). Current `project_status.py:11` defines 待报价; pinned/current `quotations.py:153` transitions QUOTING upon quotation submission. Controller approved correcting only that obsolete expected enum. Same exact PMO command then **1 passed**, test 1.1m/run 1.2m, including final project-list UI and INITIATED exclusion. Business state was not modified.
- `uv run --project apps/erp-server python tests/e2e/run-project-e2e.py staged-settlement.spec.ts -g 'staged acceptance keeps delivery'`: **LEGACY 1 passed**, test 38.3s/run 42.4s; **GRANULAR 1 passed**, test 28.5s/run 32.7s. All downstream assertions completed; no further browser runs.

Sanitized timings below are milliseconds from each action observer registration,
not fabricated endpoint latency. All completed responses were HTTP 200 and body
assertions passed; no requestfailed event occurred.

| Mode/action | POST start→finished | Fresh GET start→finished | Proven fresh state |
| --- | --- | --- | --- |
| First PMO GRANULAR approve | 54→3561 | 3577→8357 | task 2/application 6 APPROVED, linked project, can_review=false; UI passed before downstream stale enum failure |
| Final PMO GRANULAR approve | 56→3402 | 3422→7646 | same exact-ID/linkage/status checks, real UI and rest of workflow passed |
| LEGACY staged review | 425→1011 | 1029→1631 | exact acceptance 1/project 1 INTERNAL_APPROVED |
| LEGACY staged confirm | 420→705 | 720→1088 | exact acceptance 1 ACCEPTED |
| GRANULAR staged review | 404→1616 | 1636→3315 | exact acceptance 1/project 1 INTERNAL_APPROVED |
| GRANULAR staged confirm | 429→1173 | 1192→2433 | exact acceptance 1 ACCEPTED |

Minor 5 targeted command from backend:
`POSTGRES_DB=mmos_runtime_task3_review_20261009 uv run pytest -o addopts='--strict-markers' -q tests/test_granular_hr_organization.py::test_directory_and_account_sync_require_full_conjunction_and_ignore_old_grants tests/test_granular_hr_organization.py::test_directory_sync_full_grants_then_denial_revoke_both_entrypoints tests/test_granular_hr_organization.py::test_capabilities_apply_view_intersection_but_assignment_api_keeps_exception`
→ **17 passed, 19.26s**. Two same-actor capability assertions added to existing
full-conjunction/deny test prove true before deny and false next call after deny.
All 15 missing-right cases and view intersections remain unchanged.

`pnpm --filter @mmos/web-admin lint` and `pnpm --filter @mmos/web-admin exec tsc --noEmit`
passed. Additional affected E2E typecheck passed via the installed web compiler:
`pnpm --filter @mmos/web-admin exec tsc --noEmit --target ES2022 --module ESNext --moduleResolution bundler --types node --skipLibCheck '../../tests/e2e/project-specs/refresh-evidence.ts' '../../tests/e2e/project-specs/pmo-todos.spec.ts' '../../tests/e2e/project-specs/staged-settlement.spec.ts'`.
An earlier attempt through `@mmos/e2e` failed because that package has no `tsc` binary;
no dependency was added. Exact touched Python Ruff check passed; initial format-check
found mixed CRLF/LF, exact-file mechanical format then check passed. `git diff --check`
passed. The original full-suite and deferred warning evidence above remains unchanged.

Read-only exact round-1 cleanup proved absent: uncreated base
`mmos_runtime_task3_review_20261009`, derived `test_mmos_granular_bb2b5eb2607fcf844b36`,
and four runner-owned DBs `erp_e2e_5a0876bb024e4750b9c2d47e05b9c6c4`,
`erp_e2e_35448fdfb9e947afb76765427b2f07a7`, `erp_e2e_76c81f5c59d24881815cbb8fc390ea85`,
`erp_e2e_5caa377ca4534743b4f276125428c234`. Each browser runner removed credentials
and independently verified its owned DB absent. No business DB/real grants/main
integration/push/deploy occurred. Minor 3 proof is deliberately narrowed above:
historical login/identity/person-link preservation still needs separate applied-history
evidence before that claim can be made; this bounded repair did not expand verifier scope.

## Final review P2 repair — base `076c68c`

Both final-review P2 findings have focused repairs. Application candidate/stage lists,
application detail, trial list/detail and todo list/detail opt into the existing
permission-event resource generation/terminal-denial behavior. Organization and
master-data lists also invalidate; an open organization/person create/edit/status/
hierarchy editor is discarded when its exact action disappears. Conditional state
reset follows the existing detail-page pattern; no permission framework or retry
loop was introduced. LEGACY lifecycle projection again requires manager authority
for SETTLE/CLOSE; GRANULAR retains independent action checks.

Backend commands from `apps/erp-server`:

- `$env:POSTGRES_DB='mmos_runtime_finalfix_red_20261009'; uv run pytest -o addopts='--strict-markers' -q tests/test_project_delivery.py -k legacy_lifecycle_projection`: expected **2 failed/6 deselected**, 15.25s. PM incorrectly advertised SETTLE in ACCEPTING and CLOSE in SETTLING.
- `$env:POSTGRES_DB='mmos_runtime_finalfix_green_20261009'; uv run pytest -o addopts='--strict-markers' -q tests/test_project_delivery.py tests/test_granular_project_operations.py`: **71 passed**, 50.63s, including PM versus PMO projections in both states.
- `$env:POSTGRES_DB='mmos_runtime_finalfix_lifecycle_20261009'; uv run pytest -o addopts='--strict-markers' -q tests/test_granular_project_delivery.py`: **53 passed**, 24.52s, including action-only SETTLE/CLOSE without legacy edit/manager authority and unchanged atomic denials/evidence/version guards.
- `uv run ruff check .` / `uv run ruff format --check .`: passed; **417 files already formatted**. Initial exact-file format check failed on mixed newlines/one expression; exact-file mechanical formatting fixed it.

From repository root,
`uv run --project apps/erp-server python tests/e2e/verify-runtime-migrations.py --origins fresh`
used existing ownership safeguards and a verified-absent PostgreSQL 18 database
`mmos_runtime_verify_27e57d59ebda4a7a8fb36650d12d39fe`: full graph applied,
`python manage.py check` **0 issues**, `makemigrations --check --dry-run` **no changes**,
LEGACY default/no grants; exact owned database dropped and verified absent.
This is fresh-origin evidence only and adds no historical identity preservation proof.

Frontend commands from repository root:

- `pnpm --filter @mmos/web-admin exec vitest run src/features/projects/MountedPermissionInvalidation.test.tsx --reporter=dot`: first **11 failed**, 26.41s. Ten exposed missing event/editor handling; the shell case first missed lazy initial readiness. A bounded `-t 'shell edit'` diagnostic again failed initial readiness (6.46s); waiting for its actual detail request, without changing timeouts, then gave the expected RED (7.77s): revoked application field remained editable. First GREEN **11 passed**, 19.49s.
- `pnpm --filter @mmos/web-admin exec vitest run src/features/projects/MountedPermissionInvalidation.test.tsx src/features/projects/ApplicationDetail.test.tsx src/features/projects/ApplicationList.test.tsx src/features/projects/TrialsPage.test.tsx src/features/projects/OrganizationPage.test.tsx src/features/projects/MasterDataPage.test.tsx src/features/projects/useResource.test.tsx src/features/todos/TodoPage.test.tsx --reporter=dot`: **85 passed/8 files**, 65.22s. This includes existing draft, force-confirmation, list, editor and co-settled-403 hook behaviors.
- The final two detail cases were strengthened to prove already-displayed data, an in-flight old refresh, then narrowing with the same global view boolean, terminal403 and late old result discard. Temporarily removing only the two detail subscriptions and running the same file with `-t 'all-to-self'` gave **2 failed/9 skipped**, 8.15s; its application fake initially counted option reads. Correcting the fake to isolate detail reads gave the expected **2 failed/9 skipped**, 7.82s (both stayed at one read). Restored production subscriptions, final full new-file command: **11 passed**, 20.39s.
- `pnpm --filter @mmos/web-admin lint` and `pnpm --filter @mmos/web-admin exec tsc --noEmit`: passed finally. The first lint caught two newly added effect-state updates; conditional render reset fixed them. No suppression/dependency/timeout changes.
- `git diff --check`: passed. Vitest continues to print unsuppressed AntD/jsdom CSS warnings; failed pnpm executions also print their misleading trailing “vitest not found” wrapper after Vitest's actual failure report. These were not installation failures.

All Pytest base names and their SHA256-derived test names were independently checked
absent before use, on PostgreSQL **180006**. Final read-only exact-name cleanup query
proved all seven names absent: the three bases above,
`test_mmos_granular_3bd256896c0e5bde1617`,
`test_mmos_granular_78262e6d208689ed52da`,
`test_mmos_granular_d96041dc2195748c4e96`, and the fresh verifier database above.
No business DB, 4175 server, real grants, main integration, push/deploy/cutover or
reviewer dispatch. These are bounded repair results, not a new full-suite or real
browser certificate. Original full failures, editor timing margin and warning debt
remain qualified; historical LoginGrant/FeishuIdentity/LegacyFeishuIdentity/
UserPersonLink migration preservation remains unproven by the existing verifier.
