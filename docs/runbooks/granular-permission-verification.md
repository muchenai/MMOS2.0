# Granular permission release verification

Date: 2026-09-30. Branch: `codex/granular-business-permissions`.
Task 6 starts at `aaa38e7fb805986c608e82ac3944ac1a97c26af3`.
This record covers the matching branch code and isolated tests, not a deployment or
business database cutover. The historical `project-v1-verification.md` counts are unchanged.

## Scope and evidence boundary

The release integrates 43 operations across requirements, applications, projects,
trials, people, assignments, departments and positions. Customer/IAM/audit policies
remain independent. Trial recommendation/secondment/recruitment are API-only.
The canonical operator procedure is [granular-permission-cutover.md](granular-permission-cutover.md).

Earlier implementation commits: `0ce4431` IAM catalogue/decisions, `75701ea` test DB
isolation, `88a4cf0` signed conversion, `5d86a7f` project boundaries, `aec3f82`
reviewer batching, `a40798e` HR/organization boundaries, `9285069` inactive-parent
protection, `0fad3ce` frontend/contracts, `aaa38e7` scoped-denial/task eligibility fixes.
The Task 6 commit containing this document adds final acceptance and docs, not
business authorization changes. Full-branch independent review follows its handoff.

All test identities are synthetic, with offline valid Django sessions. Only the
permission administrator is a superuser; PM/PMO and scoped business recipients are
ordinary users. No API mocks, real Feishu accounts, external TOS calls, business
migrations, service switching, merge or push are part of this acceptance.

## Commands and results

Commands run from the repository root unless a backend directory is indicated.

| Command | Result |
| --- | --- |
| In `apps/erp-server`: `$env:POSTGRES_DB='granular_task6_final_20260930'; $env:DJANGO_SETTINGS_MODULE='erp_server.settings.test'; uv run ruff check .` | Exit 0 |
| `uv run ruff format --check .` | Exit 0; 328 files already formatted |
| `uv run python manage.py check` | Exit 0; no issues |
| `uv run python manage.py makemigrations --check --dry-run` | No changes; initial unique base DB did not exist, so consistency-history probe warned. Subsequent runner checks execute after full migration on owned DBs. |
| `uv run pytest -q` | Exit 0, 672 tests; collected count independently confirmed. Protected hashed `test_mmos_granular_*` database only. |
| `pnpm api-client:generate` | Exit 0; generated contract/client unchanged |
| `pnpm contracts:check` | Exit 0; snapshot and client up to date |
| `pnpm verify:frontend` (second, standalone run) | Exit 0; ESLint + TypeScript, 32 files / 227 Vitest tests passed (228.62s), production build passed (5.71s) |
| Backend: `$env:POSTGRES_DB='granular_task6_amended_20260930'; $env:DJANGO_SETTINGS_MODULE='erp_server.settings.test'; uv run pytest tests/test_permission_conversion.py -o addopts='' -q` | Exit 0; 38 passed in 44.42s, including amended real-catalog conversion and empty/existing full-graph cases |
| `pnpm test:e2e:project` (final standalone run) | Exit 0; LEGACY 3 passed (59.6s), GRANULAR 6 passed (1.8m); both full migrations, Django checks and drift checks clean; both owned DBs verified deleted |
| Runner Ruff check/format; `git diff --check` | Exit 0; Git working-copy CRLF notices only |

The amended conversion-file run follows the full backend run; the only later
backend edit is test coverage. Final E2E runs after all test/runner edits; only
documentation changed before the initial Task 6 handoff. The review fix below then
updates three safety-test callers only. PostgreSQL server version was independently read
as 18.6. No backend or frontend production file changed in Task 6.
The initial concurrent frontend run had 225 passing and two
15-second timeouts in requirement creation tests; this is not a passing gate.
No timeout increase or blanket warning suppression is used. After other heavy
processes ended, the unchanged focused `success readable` cases passed 3/3 (22.69s),
then the unchanged full frontend gate passed at its original 15-second timeout.

### Review fix round 1 — runner safety verification

Base: `4965f5df242c520d2c68e92b13a49a8dd38681af`. The original release gate
omitted the documented runner safety command. Its old `main()` callers were
incompatible with the new required `main(mode, arguments)` signature; this was a
broken verification command, not evidence that the rejection guards passed.

- RED: `./apps/erp-server/.venv/Scripts/python.exe -B tests/e2e/test_runner_safety.py RunnerSafetyTests.test_rejects_deployed_mode_before_creating_any_resources RunnerSafetyTests.test_rejects_remote_database_before_creating_any_resources`
  exited 1 with two `TypeError` errors for missing `mode` and `arguments`, before
  either guard executed.
- Fix: all three existing safety callers now pass `("LEGACY", [])`. Original
  deployed/remote rejection assertions and existing-database preservation and
  owned-cleanup assertions are unchanged; no runner or application code changed.
- GREEN: `./apps/erp-server/.venv/Scripts/python.exe -B tests/e2e/test_runner_safety.py`
  exited 0: all 6 tests passed in 0.086s, including the real local random-database
  refusal test, preservation check, and verified owned-database cleanup.
- `uv run --project apps/erp-server ruff check --config apps/erp-server/pyproject.toml tests/e2e/test_runner_safety.py`
  and the same command with `ruff format --check` both exited 0 (1 file formatted).

Amended boundary: only the safety test and evidence documents changed after the
initial handoff. Backend/frontend/contracts/dual-mode E2E evidence above remains
the previously recorded run on unchanged runtime and workflow tests; those full
suites were not rerun for this caller-only correction. No business database or
user service was touched by the fix.

## Browser contract

`pnpm test:e2e:project` runs both modes in separate processes and independently
created `erp_e2e_<32hex>` databases, each with a full migration graph. LEGACY runs
all historical `project-workflow.spec.ts` cases; GRANULAR runs all existing
`pmo-todos.spec.ts`, `permission-management.spec.ts` and the new granular cases.
No original case is skipped. GRANULAR invokes public signed preview/apply only on
its exact owned database. Old arbitrary-PM/parent creation remains LEGACY coverage;
GRANULAR uses supported own-application claim/edit/submit/review workflows.

The runner chooses distinct free loopback ports, synchronizes frontend/proxy/CSRF/
callback/origin settings, refuses existing servers and excludes user port 4175.
The user's `::1:4175` listener remained PID 31548 during acceptance. Trace/video are
off; screenshots contain synthetic UI only. Session files are erased in `finally`;
exact-name/local/current-owner checks protect database cleanup and absence is verified.

The new real-browser test configures a role and action scope through administrator
preview/save; recipient legally creates an approved own project and writes progress;
administrator withdraws the operation through preview/save; refresh removes the
button and direct PATCH returns 403. It also checks all-read/self-write, PM404 vs
PMO200, no implicit basics/history access, remaining source explanations and the
department-derived PMO source. Separate ordinary assignment/organization actors
exercise minimal assignment options/history and organization creation while full
personnel reads remain 403.

Initial meaningful RED: `pnpm test:e2e:project granular-permissions.spec.ts` reached
real HTTP successfully, then expected GRANULAR and received LEGACY. After public
conversion bootstrap, focused test passed 1/1 and database absence was verified.
Later harness failures were missing synchronization with PATCH and AntD's spaced
two-character accessible button label; these were test corrections, not evidence
of product authorization bugs. Historical PM progress selectors follow the current
separated progress form, preserving their original permission assertions.

## Visual and warning review

Synthetic role editor screenshot: `tests/e2e/test-results/project-GRANULAR/` under
the administrator preview/withdrawal case, `granular-role-editor.png`.
The role description textarea measured 952 x 62 px and the screenshot is readable.
The actual `/requirements/new` original-source `autoSize` textarea measured
298 x 238 px after multiline input; recognition filled the requirement-name field,
navigation worked, and collected browser console errors/page errors were empty.
This is a separate observation from the role editor and directly checks the element
associated with the jsdom NaN warning. No NaN/browser sizing defect was reproduced.

Known jsdom CSS parser, Document-navigation and focused textarea-NaN warnings are
recorded rather than suppressed; the actual Chromium flow above remained functional.
Vite's shared chunk is 530.78 kB minified / 169.61 kB gzip in this final build;
its >500 kB warning is a loading/performance observation, not evidence
of incorrect authorization; no unrelated chunk refactor is included.

## Residual release restrictions

No claim is made that a target business database is convertible: identities,
temporal/source combinations, dormant configuration and incompatible ACTIVE
requirements must be reviewed in that environment. Conversion never rewrites
business state, PM assignment or login identity. Rollback needs matching code and
protected database restore with post-cutover business-write impact review.
The known claim-denial identity wording remains a minor UI limitation; it does not
grant an action or alter server denial. See controller review for final readiness.
