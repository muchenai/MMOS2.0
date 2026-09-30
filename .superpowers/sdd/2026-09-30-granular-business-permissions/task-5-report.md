# Task 5 — Frontend granular permissions and contract consumers

## Scope and result

Implemented in `D:/project/Intelligent Business Analysis Platform/.worktrees/granular-business-permissions`, branch `codex/granular-business-permissions`, base `9285069ef6ff24802da312e1e24e0fa88e1ccbd9`. Task brief and approved design were consumed without opening the whole implementation plan. The binding frontend direction kept the existing React/Ant Design MMOS layout, shared UI package, tokens and theme; there is no whole-site redesign. Shared knowledge was reused read-only; no wiki edits, child agents or reviewers were created.

Final frontend full-suite result: **222 passed in 32 files, 235.31s**. Final backend related regression: **145 passed**. All listed final static/build/contract checks passed. Browser acceptance is intentionally delegated to Task 6; no browser verification is claimed here.

## Implemented behavior

- `Capabilities` is the generated complete DTO, not a permissive local partial. `canOperate` only returns a server `true` and denies missing/false values. The separate compatibility adapter may consult coarse flags only in an explicit LEGACY environment; GRANULAR menus/routes use the operations map.
- Requirement/application/project/trial/HR/organization menus and routes are independent. Create-only requirement users can reach the existing creation URL without a list/read menu. Successful creation without view capability stays on the creation page with the returned name/code and a continue-creating action; authorized viewers keep the previous detail navigation.
- Project edits are separate basics/progress forms; no mixed payload or coarse all-projects override. Reassign/void use server record flags. History is fetched only when `can_view_history`; nullable `history.application` is guarded. Project stage links reach trial detail only with `can_view_trial`; the stage consumer never unconditionally fetches trial/history.
- Requirement edit/submit/claim and application edit/submit/withdraw/direct/approve/return/force-withdraw consume separate record capabilities. Submit-only application users submit the saved snapshot without PATCHing a disabled form. View-only application customer display uses returned snapshot text, not an inaccessible options query. Force-withdraw requires a reason. Return-only approval users never see approve.
- Trial detail separately consumes registration, retrospective start/completion and correction flags through existing services/DTOs. No resource inputs/workbench or recommendation/secondment/recruitment UI were invented. Those three resource operations remain **API-only** in this batch per the controller's approved scope ruling; their backend checks, generated DTO flags and permission catalogue already exist.
- HR still requires `hr.view_people` to enter. Personnel data/status forms submit only their own category. Assignment history/change are separate; change-only editors lazily load the minimal assignment-options API, not history or complete people/department/position lists. Read-only personnel rows require no such lists.
- Department and position views independently fetch only their allowed full list. Position-only display uses stable department #ID if its name is unavailable. Create/reparent/position editing lazily uses the minimal department-options API. Department data, hierarchy and status edits send disjoint update payloads. Directory entry uses the exact server `manage_directory_sync` helper.
- Identity-link personnel search cannot use obsolete coarse business flags in GRANULAR: it uses the actual HR view or project reassign operation supported by each existing selector endpoint; otherwise it asks for an exact personnel ID. Unchanged customer/IAM/audit policy was not turned into new business authorization.
- GRANULAR project master does not expose the old arbitrary-PM creation form. The old `/projects/new` URL guides authorized users to requirements/their own initiation application. LEGACY preserves the old form. No backend bypass or new creation flow was added.
- Permission rows group module → business object → action, show actual integrated/staged/historical status, and disable deprecated selections/scopes. Environment LEGACY/GRANULAR is displayed separately from catalogue integration.
- Historical binding/exception source rows are read-only. Current live Django Group/direct rows are accurately titled “current compatible authorization”, including columns/search labels; notices identify batch `source_snapshot` as the authoritative pre-cutover history, not the live list.
- Permission preview/save explicitly whitelist AuthorizationChange/AuthorizationSave fields, including nested scope input fields. Output `is_legacy_source` never leaks into StrictSchema writes. Copying a role strips deprecated items from the new role while existing mixed live roles retain their disabled historical items.
- The controller's bounded mixed-role ruling is implemented under the existing structure/revision locks: in GRANULAR, new roles cannot include deprecated codes; existing roles must preserve exactly their database deprecated-code set (no additions or removals) while legitimate name/description/active/nonhistorical edits remain legal. Historical binding/exception rows remain wholly read-only. Group/direct grants remain live and unchanged by this role-input rule; deprecated codes still grant no GRANULAR business runtime authority.
- Central API 403 handling emits a capability-refresh event consumed by the authenticated shell. Refresh clears current route data and editors; relevant mutation handlers also drop their editors/data. The capabilities request itself does not emit another refresh, preventing recursion. The existing generated-client AUTH_EXPIRED_EVENT 401 identity revocation and non-success logout semantics were preserved.

## Contract changes

1. IAM `AuthorizationRecord.is_legacy_source: bool` is output-only and safely populated by both binding and exception mappings.
2. Approval `ApprovalApplicationOut.can_approve` / `can_return` retain already-existing service flags in the TodoDetail response; no approval domain mapping or workflow was altered.
3. OpenAPI `contracts/openapi/schema.json` and `packages/api-client/src/generated/schema.d.ts` were regenerated from Django Ninja using `pnpm api-client:generate`, never hand edited. No route/migration or input-contract field was added.

## TDD and intermediate evidence

Tests use real rendered components; only API responses are mocked. New GRANULAR fixtures include required DTO values/mode/operations and deny flags rather than role/owner inference or partial casts. Existing LEGACY fixtures use an explicit complete compatibility fixture.

- Initial UI RED: `pnpm --filter @mmos/web-admin test -- src/features/projects/GranularPermissions.test.tsx` → **11 failed / 11** before implementation. Failures included forbidden history making detail unreadable, nullable application snapshot crash, create-only route denial, mixed project editing, missing independent HR/org/approval/catalogue rendering.
- IAM source output RED: unique `POSTGRES_DB=mmos_granular_task5_flags_red2`, `python -m pytest tests/test_authorization_output_flags.py --tb=short` → **1 failed**, `KeyError: is_legacy_source`. GREEN with `...flags_green1` → **1 passed in 5.98s**. The earlier `...flags_red1` failed 401 because the authentication fixture was incomplete; that was fixed and is **not** claimed as meaningful product RED.
- Approval output RED: unique `...todo_red1`, `python -m pytest tests/test_granular_project_operations.py -k todo_application_output --tb=short` → **4 failed, 42 deselected in 8.62s**, missing output attributes. GREEN `...todo_green1` → **4 passed, 42 deselected in 6.55s** (return-only, approve-only, denied, legal LEGACY review).
- New-only success/old granular project form/trial independent controls RED: focused `GranularPermissions.test.tsx -t 'creation-only success|guides granular|trial start'` → **3 failed, 13 skipped in 13.28s**. Focused GREEN later → **16 passed in 45.39s**.
- View-only application options RED: `GranularPermissions.test.tsx -t 'application viewers'` → **1 failed, 20 skipped in 6.70s**; an options query was observed. Conditional snapshot display removed that query.
- Expanded granular/permission focused GREEN: both relevant files → **29 passed in 65.10s**, including HR/org/permission 403 handling, live input payload whitelist and assignment-only minimal loading.
- First full frontend run: `pnpm test:web -- --reporter=dot` → **215 passed, 3 failed (32 files) in 222.57s**. Three failures were complete-fixture/loading differences: missing project `can_view_trial`, department save clicked while minimal options were loading, and position option label asserted before those options loaded. Permission logic was not loosened. Four-file focused rerun after those fixes plus cap-refresh protection → **37 passed in 85.17s**.
- Capability-request recursion RED: focused `-t 'recursively refresh'` → **1 failed, 21 skipped in 5.86s**, capabilities 403 emitted its own refresh event. The capabilities call now opts out of recursively emitting the event.
- Mixed live-role real API RED: unique `POSTGRES_DB=mmos_granular_task5_mixed_red_20260930_1857`, `python -m pytest tests/test_authorization_mixed_role.py --tb=short` → **4 failed in 6.03s**, legal preservation preview was rejected 422. GREEN `...mixed_green_20260930_1859` → **4 passed in 6.53s**. Tests assert preview rolls back simulation, legitimate save succeeds, add/remove/new deprecated sets fail both preview/save, live Group legacy permission survives, and old codes have no GRANULAR runtime authority.
- New-role copy / identity-link selector RED: `...GranularPermissions.test.tsx ...PermissionManagementPage.test.tsx -t 'copy historical|identity linking'` → **2 failed, 31 skipped in 6.36s**, copy retained old checked permission and identity-link selector used obsolete people flags. Four targeted new scenarios including mixed live role and recursion later → **4 passed, 29 skipped in 12.10s**.
- Other intermediate focused runs (8/68 failures; 6/35 failures; 3/58 failures) identified old fixture missing flags, async disabled-button waits and a people-options mock incorrectly returning State rather than an options array. These were corrected at the fixture/interaction boundary and are not disguised as product TDD RED. No unhandled mock-shape error remains in the final suite.

## Final verification boundary

The final frontend full suite, lint/typecheck/build and contract checks below were run after role-copy filtering, identity-link selector fix, capabilities-recursion protection, complete fixture/loading corrections and accurate current-authorization labels. The backend 145-test run was started after the mixed-role compatibility behavior/output tests were final; subsequent edits were frontend changes and the authorization module docstring only. Final Ruff/check/drift checks include that docstring edit. The earlier frontend full run above predates the final fixes and is not claimed as final GREEN. A whole-backend suite was not rerun; the proportionate related 145-test regression includes IAM concurrency, granular runtime, conversion and project operations.

| Check | Final result |
| --- | --- |
| `pnpm lint` | exit 0; shared UI + web-admin ESLint --max-warnings 0 |
| `pnpm typecheck` | exit 0; api-client, shared UI, web-admin |
| `pnpm test:web -- --reporter=dot` | **222 passed in 32 files, 235.31s** (final run started 19:02:14) |
| `pnpm build:web` | exit 0; 3205 modules, built in 6.16s |
| `pnpm api-client:generate` | exit 0; Ninja export + openapi-typescript generation |
| `pnpm contracts:check` | OpenAPI snapshot and TypeScript client are up to date |
| Unique `POSTGRES_DB=mmos_granular_task5_mixed_final_20260930_1857`; `python -m pytest tests/test_authorization_mixed_role.py tests/test_authorization_output_flags.py tests/test_authorization.py tests/test_authorization_concurrency.py tests/test_granular_authorization.py tests/test_permission_conversion.py tests/test_granular_project_operations.py --tb=short` | **145 passed in 78.37s** |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 328 files already formatted |
| `python manage.py check` | no issues (0 silenced) |
| `python manage.py makemigrations --check --dry-run` | No changes detected |
| `git diff --check` | exit 0; only Git CRLF working-copy notices |

Every Pytest invocation used a distinct POSTGRES_DB namespace and the existing protected hashed disposable test database configuration against PostgreSQL 18. No business database migration/cutover was performed; no service restart/stop or production data mutation. The existing port 4175 frontend was untouched. No main/merge/push operation was performed.

## Files and self-review

New: `features/projects/permissions.ts`, `features/projects/GranularPermissions.test.tsx`, `src/test/fixtures.ts`; backend `tests/test_authorization_output_flags.py`, `tests/test_authorization_mixed_role.py`; this report.

Changed production frontend: `app/navigation.tsx`, `AppRoutes.tsx`, `AuthenticatedApp.tsx`; projects `api.ts`, `BusinessPages.tsx`, `ProjectDetail.tsx`, `ProjectForms.tsx`, `ProjectHistory.tsx`, `ProjectStagePage.tsx`, `projectStages.ts`, `RequirementsPage.tsx`, `ApplicationDetail.tsx`, `TrialActions.tsx`, `MasterDataPage.tsx`, `AssignmentButton.tsx`, `OrganizationPage.tsx`, `PersonLinksPage.tsx`; permission `api.ts`, `PermissionEditor.tsx`, `PermissionManagementPage.tsx`, `AuthorizationHistory.tsx`; todo `TodoPage.tsx`.

Changed test consumers: App/navigation/Projects; project list/stages/stage helper; requirements/applications/trials; master data/assignment/organization; permissions/todo. Backend production: IAM `authorization_schemas.py`, `use_cases/authorization.py`, approval `schemas.py`; added output tests to `test_granular_project_operations.py`. Generated contracts as listed above.

Scoped self-review checked operations deny-by-default, explicit LEGACY fallback, no GRANULAR coarse override, independent read queries, disjoint PATCH bodies, nullable history, valid write DTO whitelist, historical source immutability vs live current grants, mixed-role set equality under existing locks, centralized refresh with no cap-recursion, unchanged 401/logout, and no resource/workflow expansion. Existing routes/breadcrumb/UI baseline changes were preserved.

## Observations and remaining scope

- Existing controller baseline evidence covers jsdom **CSS parser** warnings. This run again reports `Could not parse CSS stylesheet` around AntD Modal/editor rendering. No blanket suppression was added.
- **Observed this round**, not claimed as established baseline: React `NaN is an invalid value for height` occurs in requirement-create/recognition tests, including `RequirementsPage.test.tsx recognizes labeled source text...`, `Projects.test.tsx requirements exposes all confirmed optional field groups`, and the new create-only test. The relevant preexisting `Input.TextArea autoSize={{minRows:10,maxRows:18}}` and existing MMOS styles were not changed; the likely jsdom measurement relationship is an inference, not a browser verification. Task 6 must check actual textarea sizing.
- **Observed this round**: jsdom `Not implemented: navigation to another Document` in full-suite link interaction; no production navigation API was added. Real browser navigation remains Task 6.
- **Observed this round**: Vite warns a minified shared chunk is 530.70 kB (>500 kB), gzip 169.58 kB. Build succeeds; no extra dependencies/design-system changes were introduced. This is not labeled baseline without prior build evidence.
- Resource actions are API-only here. Real browser acceptance and any unimplemented resource approval closure/workbench are not claimed complete.
- No identified blocking implementation concern after the final scoped review; UI/browser and the non-fatal warnings above remain explicitly handed off.

Commit message: `feat(web): configure and consume granular business permissions`. Commit identity is returned to the controller with the final handoff.
