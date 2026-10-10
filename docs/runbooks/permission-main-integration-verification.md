# Permission runtime and fixed main integration — 2026-10-10

Integration uses clean permission HEAD `f8cdd1bb636161a88552ef3c51f1ff370365dc9f`
and fixed local main `39039272dcd55e2028b86885e47263e1b979151e`, including
`1e7ab3f`, `ae031fe`, `ccf4e8f`, `b2627ee`, `3903927`. Work is isolated in
`.worktrees/permission-runtime-readiness`. The primary checkout and its six
unstaged files have not been operated on. Remote publication belongs to the
controller and is separate from this local implementation evidence.

## Preserved behavior and exact authorization

Main's workflow summaries, status/security tags, optional pause/resume reason,
expanded project basics/personnel editing and reorganized current-personnel layout
are combined with independent granular permissions, current object scopes, explicit
denies, expiry, protected projections and mounted permission invalidation.

| Main entry | Existing authorization |
| --- | --- |
| Application summary | `visible_applications`, `annotation.view_application` |
| Trial summary | Visible project scope intersected with `annotation.view_trial` |
| Current personnel roster | Scoped `annotation.view_project` |
| List milestone projection | `annotation.view_project_history` intersected with visible projects; LEGACY retains its existing full projection |
| Project role selector | `annotation.edit_project_basics` plus visible project in GRANULAR; existing `change_project` in LEGACY |
| Expanded basics/personnel PATCH | `annotation.edit_project_basics`; mixed progress additionally needs `annotation.update_project_progress` |
| PAUSE/RESUME controls | Exact server-projected lifecycle action and corresponding existing business permission; current project version |

LEGACY keeps main's expanded responsible-PM edit behavior and manager requirements
for SETTLE/CLOSE. No new permission mapping, legacy fallback or new production grant
was introduced. New summaries/personnel consume the existing permission-change
generation and terminal-denial behavior. Compact stage nodes defer forbidden history
and use the current object read flags. No business state or authorization cutover
was performed in a real environment.

## Historical migration and upgrade proof

`0045_merge_current_basics_permissions` is an empty additive annotation merge node
depending on `0044_merge_permission_runtime` and `0044_project_current_basics`.
Its Git blob is `1c7535fc4e4aa89f6411778cf71586d653cbf71b`.
Every historical migration was checked with `git ls-tree` against working-tree
`git hash-object`; 101 files from permission HEAD and 89 from main match exactly.
SHA256 of lexicographically sorted complete historical Git ls-tree migration lines
(mode/type/blob/path metadata, UTF-8, LF joined, trailing LF):

- Permission parent: `599a8cc68c3b3c2f26286578fa40c027ef9065e36f4183e2664b15709dac0551`.
- Main parent: `0e3390fb295e5ba356779ee9e1b16f2e38b512da7648daa42e9f0afe94476cfb`.

`MMOS_GIT=D:/软件/Git/cmd/git.exe uv run --project apps/erp-server python tests/e2e/verify-runtime-migrations.py --origins fresh main source` passed (exit 0).
The verifier validates PostgreSQL 18 and database absence before creating each
random exact-owned database. Fresh plus both fixed-parent upgrades apply the complete
leaf graph, pass Django check (0 issues) and migration drift (no changes), retain
default LEGACY and create no fresh grants. Both upgrade origins preserve historical
fields and primary keys for seeded User, LoginGrant, FeishuIdentity,
LegacyFeishuIdentity, UserPersonLink, Person, Group, RoleProfile, AuthorizationBinding,
PermissionScope, Customer, Project and AcceptanceBatch, plus baseline Permission and
ContentType rows and group/user/role/scope grant edges. These seeded rows are proven;
this is not a claim about an arbitrary production database. No identity values are
printed. All three verifier databases were dropped and independently confirmed absent.

## Static and runtime gate evidence

Commands use frozen installed dependencies. Git:
`D:/软件/Git/cmd/git.exe`; uv:
`C:/Users/Administrator/.local/bin/uv.exe`. Backend commands run in apps/erp-server;
pnpm and E2E commands run in the isolated repository root.

`pnpm api-client:generate`, `pnpm lint`, `pnpm typecheck`,
`pnpm contracts:check`, `pnpm build:web` passed. First typecheck identified two test
Project fixtures missing seven new contract-default strings; the fixtures were
updated to the real merged contract. Build transformed 3249 modules in 11.89s;
existing 807.26k chunk warning remains. Initial Ruff check passed; format check found
four mixed-newline files, mechanically formatted only those exact files. Final
Ruff check and format check passed (425 formatted files). Final typecheck, lint,
contracts check and build passed; final build 3249 modules / 7.32s, same retained
807.26k chunk warning.

Full backend and frontend ran once on the semantically merged production tree
after selector/summary repairs and before the final list-history/modal fixes:

| Command | Original result |
| --- | --- |
| `POSTGRES_DB=mmos_main_merge_full_20261010 uv run pytest -o addopts='--strict-markers' -q` | exit 1; 1275 passed / 3 failed; 939.67s |
| `pnpm test:web` | exit 1; 50 passed / 4 failed files, 454 passed / 14 failed tests, 7 unhandled errors; 648.18s |

Backend failures: two granular tests PATCHed `purpose`, explicitly removed from
the main current-project contract. They now test `terminal` without weakening the
independent basics/progress permission or atomicity assertions. One historical
migration test selected an arbitrary `0035_` node; with permission and commercial
siblings this could leave commercial SQL applied while requesting the old state.
It now targets the exact unchanged `0035_staged_acceptance_settlement` node.

Frontend failures: Projects 2, GranularPermissions 4, detail-layout 2 and
GranularSettlement 6. Old personnel mocks returned objects instead of the actual
array (all 7 unhandled errors); current mocks are exact endpoint arrays. Legacy
basics cases use the full-editor entry, layout actions come from current ProjectOut,
and independent PAUSE/RESUME fixtures use correct statuses/current labels. The
denied-ledger case retains exact 1-event/2-request assertions and passes in the
covering queue; its original duplicate-event result is retained, not asserted to be
a separately proven production defect.

Additional RED regressions proved project-list history leakage (1 failed / 66
deselected, 13.21s) and editor reappearance after only the object action was revoked
(2 failed / 4 passed, 21.54s). Production fixes restrict milestone queries to exact
history-authorized projects and clear invalid edit modes. New summary and roster
tests verify immediate mounted-data removal, terminal denial and forbidden compact
entry suppression. A history test was added after full-backend collection and two
Projects clicks changed after their full-frontend file completed; no production
source changed during either full run. They belong only to the following final
focused evidence, not to the original broad counters:

- `POSTGRES_DB=mmos_main_merge_focused_20261010 uv run pytest -o addopts='--strict-markers' -q tests/test_granular_project_operations.py tests/test_project_personnel.py tests/test_commercial_foundation_migrations.py tests/test_granular_project_delivery.py`: exit 0, 122 passed / 94.32s.
- `pnpm --filter @mmos/web-admin exec vitest run src/app/Projects.test.tsx src/features/projects/GranularPermissions.test.tsx src/features/projects/ProjectDetail.layout.test.tsx src/features/settlement/GranularSettlement.test.tsx src/features/projects/PermissionMainIntegration.test.tsx`: exit 0, 5 files / 105 passed / 269.21s, no unhandled errors.

No second broad suite, dependency changes, timeout increases, warning suppression
or authorization/domain assertion relaxation was used. These are original broad
results plus covering final-state regressions, not a claim that a second complete
final-state suite was executed.

## Browser safety and evidence

The owned runner rejects existing/nonlocal databases and port 4175, seeds offline
synthetic sessions, disables trace/video and removes credentials in finally.
`uv run --project apps/erp-server python tests/e2e/test_runner_safety.py` passed
9 tests initially in 4.917s and finally in 3.666s, including real collection and Windows synthetic fixture ACLs.
The new main layout spec was subsequently included in both modes and updated to
the runner's actual owned frontend Origin. Its GRANULAR role-edit case first proves
the converted ordinary PM has no basics selector access, then grants only the
existing `edit_project_basics:self` to that synthetic owner via public signed
preview/save. The retained granular workflows remain in discovery.

`uv run --project apps/erp-server python tests/e2e/run-project-e2e.py project-workflow.spec.ts project-detail-layout.spec.ts quotation-workflow.spec.ts acceptance-v2.spec.ts pmo-todos.spec.ts retained-permissions.spec.ts staged-settlement.spec.ts`
ran BOTH modes: LEGACY 7 passed / 1 failed (4.6m), GRANULAR 8 passed / 1 failed
(5.7m), exit 1. New layout passed in both (23.9s / 28.1s), including responsive
fields and exact synthetic role editing. Quotation, acceptance, retained IAM/audit
and staged settlement passed. Original LEGACY forms timeout was an obsolete fill
against the new security Select; updated to select L2. Current LEGACY PM basics
now correctly verifies expanded main editing while scope and CSRF remain guarded.
GRANULAR PMO polled before the direct POST completed; the existing endpoint-bound
POST/GET completion helper now verifies both 200/APPROVED and disappearance of the
old confirm control. Its original single case passed with `--mode GRANULAR
pmo-todos.spec.ts --grep 'PM review'` (1 passed / 1.4m).

LEGACY bounded checks exposed two further test assumptions: the first 40.6s run
asserted list visibility while the snapshot still showed the loading skeleton; the
next 43.6s run expected no QUOTING rows despite two legitimate shared PM-owned
historical fixtures. The case now waits for its actual list response and searches
its newly created unique project code before asserting the status intersection.
Only this same single case was run again, with the original 120s test limit.
The last authorized run, `--mode LEGACY project-workflow.spec.ts --grep 'real ERP
forms'`, still failed (exit 1, 1 failed / 41.7s). Unique-code search returned
count 1; the same search intersected with QUOTING returned count 0, and the empty
filter result assertion passed. After clicking `清除条件`, line 210's child-row
visibility assertion timed out at its unchanged 5000ms. The final snapshot shows
empty search/status controls but `共 0 个项目` and `暂无项目`; it is not a passing
clear-filter result. The last logged list GET is the filtered HTTP 200 response
(25 bytes). No completed clear-filter GET/response or body is recorded before
teardown, so this evidence cannot distinguish missing reload from an unfinished
reload. It does not prove a server filtering or permission defect. Later assertions
in this same case, including the updated LEGACY PM basics write, were not reached
and are not claimed browser-proven. Its raw output also ends with pnpm's misleading
`Command "playwright" not found` after Playwright had already executed the case;
the runner exit remains 1 and the original assertion failure is retained.

At the controller's instruction this known failure is handed off for read-only
review; no additional retry, timeout increase or speculative production repair was
made. Publication remains blocked by this incomplete LEGACY workflow evidence.
Logs and the exact failing snapshot remain under the new ignored task workspace
and `tests/e2e/test-results/project-LEGACY/` respectively.

## Final cleanup and local handoff

Final read-only audit: `uv run --project apps/erp-server python
.superpowers/sdd/2026-10-10-permission-main-integration/audit_cleanup.py`, exit 0
/ 6.55s. PostgreSQL18 reports all 17 exact task names absent: four absent test base
names, their four derived test databases, three migration verifier databases and
six browser databases. All six exact `.tmp/<browser-db>` ownership/credential
directories are absent. Runners reported exact-owned removal and verified absence;
the final audit independently confirms it. Historical Git blobs match both parents
and no unmerged paths remain. No task-owned server/test process is left running.

Self-review checked all ten conflict resolutions and automatically merged readers,
writers, permission-event subscribers, object projections and lifecycle controls.
No historical migration, permission catalog, lockfile or main's protected primary
changes were edited. New history and object-only editor revocation regressions
cover the concrete production repairs. Known LEGACY clear-filter failure, original
broad test failures and the existing build warning remain disclosed. This is a
local merge commit handoff, not a successful publication gate or final all-green
claim. Controller review and any authorized bounded repair precede remote updates;
this task performed no push or deployment.

## Review repair round 1 — 2026-10-10

Base local merge: `26c5b3bfd42b814887a328040659d69baf1c0e00`. The review's sole
Important finding was incomplete LEGACY workflow evidence, not a confirmed product
filter defect. A pre-armed barrier now matches only the actual UI-triggered GET
`/api/v1/annotation-projects/projects` with empty/absent search, absent status,
offset 0 and current limit 20. It asserts HTTP 200 and successful `finished()`, then
checks the returned items include this case's child and exclude its parent. It does
not require count 1 after clearing. Sanitized request start/finish/failure evidence
contains no headers, session, full query or business fields. All original downstream
column, history, CSRF, basics, progress, reassignment and session-loss assertions
remain. Their current labels and response contracts were checked before running.

Only one covering run was authorized and executed:
`uv run --project apps/erp-server python tests/e2e/run-project-e2e.py --mode LEGACY project-workflow.spec.ts --grep 'real ERP forms'`.
Exit 1, 1 failed / 57.3s. Clear request started at 77ms, finished at 6828ms; at
6975ms the parsed HTTP 200 body had count 6, child included and parent excluded.
No matching-request error was emitted. The original child-row assertion then
passed, as did applying the hidden customer column. This completes the previous
clear-filter evidence gap; it does not establish every later scenario assertion.

New failure is at `project-workflow.spec.ts:257:72`: after `page.reload()`,
`项目阶段` columnheader was absent for the unchanged 5000ms assertion. Snapshot
shows the list's loading skeleton, not a loaded table with a missing column. The
reload's completed projects GET is absent from the retained log. The immediately
preceding customer-header count-0 check can pass during loading, so persisted column
configuration is still not proven. History/CSRF/basics/progress/reassignment and
final session-loss checks were not reached. No production request/render bug is
established by this snapshot. No additional run, sleep, timeout change or production
edit was made. A further endpoint-bound reload barrier needs controller direction;
the overall LEGACY publication gate remains incomplete.

Owned database `erp_e2e_bf9ef10db3c944c5890e95cafa681c4c` was dropped in finally and
the runner verified absence. Exact task ownership/credential directory was removed;
the final read-only ownership audit includes this seventh browser name. Raw log is
`browser-legacy-review-round1.log` in the new ignored task workspace. Prior broad
and targeted counters are unchanged; there was no full-suite rerun. This round
changes only the E2E evidence barrier and documentation and is committed locally
for review, with no primary checkout/business database/port4175/push operations.

### Authorized complete-case synchronization and final result

First review repair was committed as `9f9ad3fb9f2b89d207383fb05999ad9c884aebd5`.
Controller then authorized a single consolidated audit/repair of the complete
original case's remaining load boundaries, retaining the 120000ms whole-case limit.
The local `readAfter` helper follows the existing endpoint-completion pattern:
pre-arm a new UI request, await its response and successful transfer, parse the body
and assert the expected status before rendering assertions. It observes only the
specified path and logs method/path/elapsed phase, never headers/queries/bodies.
It wraps genuine list/detail navigation, reload and mutation-triggered refreshes;
new forms still use their real control readiness. Positive table readiness now
precedes the persisted absent-customer-column check. All business assertions remain.

Same original single-case command was executed once on the synchronized test and
failed at the unchanged 120000ms limit (exit 1, 1 failed, reported 2.0m). It had
already passed clear/list persistence, hidden-parent/history 404, CSRF 403 and
current basics/progress 200. The failure was a test assumption introduced here:
outsider lacks `view_project`, so `BusinessPages` rejects the route without mounting
ProjectDetail and never issues the awaited detail GET. This was not a slow detail
request or product failure. Timeout teardown additionally reported context already
closed. The exact log is `browser-legacy-review-synchronized.log`; retained snapshot
was the reporter's first admin page, not evidence of outsider detail state.

Controller explicitly authorized correcting that proven test assumption and one
further original-case run. Outsider now waits for the actual capabilities response,
then keeps its original route-denial wording, no-project-data UI assertion and
separate direct API 403 check. The remaining denied history/session-loss branches
were traced through keyed route remount: they await the initial project 404/401,
not an unreachable history GET. No product route/permission change was made.

Final same command: exit 0, **1 passed** (case reported 1.5m; total 1.6m), reached
the last login-visible/project-data-absent assertions under the unchanged 120s limit.
Clear GET start 81ms / finish 7955ms / body 8113ms, HTTP 200/count 6 with child
included and parent excluded. Persisted list reload finished at 9438ms, then stage
header present/customer header absent passed. Original column persistence, parent
scope/history, CSRF, current LEGACY basics, progress, outsider denial, reassignment,
former-PM 404/data clearing, new-PM access/history, voiding, immutable creation
snapshot/operation history and final 401 business-data clearing all passed.
Final 401 object request started 50ms / finished 57ms; void refresh/history finished
2325ms / 2486ms. Final log: `browser-legacy-review-contract-corrected.log`.

Both additional exact-owned databases
`erp_e2e_7f80ee0b131f456faf7438cea80abd0b` and
`erp_e2e_7c834d1e8f9a4b3397ffc6c06ef17125` were dropped and independently
confirmed absent; exact credential/ownership directories are also absent. Final
read-only audit covers 20 task base/database names and nine browser directories.
Original failed results remain historical evidence, not suppressed. The previously
blocking original LEGACY case is now covered completely; controller review and
remote publication remain separate. No full suite was repeated and no production
file, assertion timeout, whole-case budget, permissions or domain assertion was
relaxed in this round.
