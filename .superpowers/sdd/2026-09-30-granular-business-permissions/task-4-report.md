# Task 4 — HR, organization and integration permissions

## Scope and outcome

Implemented in `D:/project/Intelligent Business Analysis Platform/.worktrees/granular-business-permissions`, branch `codex/granular-business-permissions`, from base `aec3f825238e07819a60dee571015c8c682b4515`. No helpers/subagents, real-business cutover, real-business migrations, service restarts, main-branch edits, merges or pushes were performed.

The six HR and nine organization operations now use public IAM decisions in GRANULAR mode. LEGACY has a complete separate branch retaining existing Django permissions. Full lists stay independently gated; assignment history/change explicitly keep their API exception from full person read permission. Mixed changed categories are all authorized before mutation or audit, with structure lock and transactional writes. Existing employee-link immutability, current-assignment deactivation blockers, department tree/cycle/status checks, position in-use restrictions, assignment history/projections and directory identity constraints remain enforced.

Create DTOs retain their existing names and default ACTIVE status. New update DTOs use only explicitly supplied fields, then services remove fields whose values did not change. Omitted status/parent/department preserve the existing values; explicit `parent_id: null` clears a parent. Explicit null for non-nullable name/employee/status/position-department fields is rejected. Empty/no-change updates return the authorized existing record without mutation or audit. `employment_status` remains absent from all write DTOs.

Inactive creation requires both create and status permission. Person updates require `hr.view_people` plus each actual changed category (`hr.edit_person`, `hr.set_person_status`). Department updates require `organization.view_departments` plus edit/reparent/status as applicable. Position updates require `organization.view_positions` plus edit/status as applicable. Creation does not imply full-list access.

`department.reparented` explicitly records old/new parent IDs; organization create/update and position create/update are now registered safe audit events. All audit records remain transactional. A reparent also has the ordinary department update audit containing the complete changed-field set.

An explicit 15-code integration allowlist complements the existing explicit 28 annotation-code allowlist. All 43 current business catalog entries are integrated; future entries still default pending. Existing pending HR configuration conversion tests remain intact, and the release-readiness blocking test now simulates one unintegrated operation so the safety gate remains tested. No production apply was performed.

## Public interfaces and exact contracts for Task 5

Existing public signatures remain unchanged:

- `hr.services.people_page(actor, *, search="", offset=0, limit=50)` requires `hr.view_people`.
- `hr.services.save_person(actor, data, *, person_id=None)` creates or partially updates, with category gates above.
- `hr.services.assignment_history(actor, person_id)` requires only `hr.view_assignment_history`; checks minimal target identity and returns existing assignment history projection.
- `hr.services.change_primary_assignment(actor, person_id, organization_id, position_id, manager_id, reason)` requires only `hr.change_primary_assignment` and existing domain validation; no person-view dependency.
- `organization.services.list_organizations(actor)` requires `organization.view_departments` in GRANULAR.
- `organization.services.list_positions(actor, organization_id=None)` requires `organization.view_positions` in GRANULAR.
- `organization.services.save_organization(actor, data, organization_id=None)` and `save_position(actor, data, position_id=None)` retain call signatures and accept partial updates.

New interfaces:

- `hr.services.assignment_options(actor, *, organization_id=None)` returns `{departments, positions, managers}`, each a list of `{id: int, name: str}` only. Requires `hr.change_primary_assignment`; history-only users are denied. Departments and managers are ACTIVE only; positions and their departments are ACTIVE, with optional exact department filter. This endpoint grants no full person or organization read.
- `GET /api/v1/hr/assignment-options?organization_id=<id>` consumes that service. Response DTO: `AssignmentOptions`, item DTO: `MinimalOption`. Generated operation: `modules_hr_api_assignment_options`.
- `organization.services.department_options(actor)` returns ACTIVE department `{id, name}` only, when the actor has any of `organization.create_department`, `organization.reparent_department`, `organization.create_position`, `organization.edit_position`, `hr.change_primary_assignment`. LEGACY retains the existing manage-structure-or-manage-assignment read qualification.
- `GET /api/v1/organization/department-options` consumes that service. Response: `DepartmentOption[]`. Generated operation: `modules_organization_api_department_options`. No separate duplicate position-options route was added.
- `iam.services.directory_sync_eligible(actor) -> bool` is the shared exact full conjunction used by integration review, IAM account sync and capabilities. In GRANULAR all 15 below must evaluate to scope `all`, with current IAM identity/roles/periods/denies. LEGACY preserves the three existing coarse grants. Confirmation checks occur after the structure lock, and account sync rechecks inside it.

Exact directory conjunction:

```
hr.view_people
hr.create_person
hr.edit_person
hr.set_person_status
hr.view_assignment_history
hr.change_primary_assignment
organization.view_departments
organization.create_department
organization.edit_department
organization.reparent_department
organization.set_department_status
organization.view_positions
organization.create_position
organization.edit_position
organization.set_position_status
```

Write schemas:

| Endpoint | Create DTO | PATCH DTO | PATCH fields |
| --- | --- | --- | --- |
| `/api/v1/hr/people` | `PersonInput` | `PersonUpdateInput` | optional `employee_no`, `name`, `status` |
| `/api/v1/organization/departments` | `OrganizationInput` | `OrganizationUpdateInput` | optional `organization_name`, `parent_id` (nullable), `status` |
| `/api/v1/organization/positions` | `PositionInput` | `PositionUpdateInput` | optional `position_name`, `organization_id`, `status` |

Capabilities continue at the existing annotation capabilities endpoint, using the existing `operations` record. All 15 codes appear in both modes. In GRANULAR update capabilities intersect their relevant person/department/position view capability; assignment history and change keep the service-level exception and do not intersect person view. Task 5 must additionally require person view for personnel-page UI entry points. Creation has no view dependency. In LEGACY the 15 projections represent the real coarse gates, including manage-assignment qualification for the full department/position lists.

Compatibility `manage_people`, `manage_organization`, `manage_assignments` are explicitly false in GRANULAR; Task 5 must consume `operations`. `manage_directory_sync` remains the derived boolean from the full shared conjunction. `permissions_mode` stays `GRANULAR`/`LEGACY`. Unmigrated identity/audit/permission-management behavior is unchanged. `is_legacy_source` DTO/UI additions remain Task 5 work and were not added here.

## TDD and verification evidence

All Python commands below ran from `apps/erp-server` with `./.venv/Scripts/python.exe`. Each Pytest command used a distinct `POSTGRES_DB`; test settings derive a protected hashed `test_mmos_granular_...` database. The existing business DB was touched only by read-only check/drift/export commands. No credentials or `.env` were printed.

1. RED1: `$env:POSTGRES_DB='mmos_granular_task4_red1'; ./.venv/Scripts/python.exe -m pytest tests/test_granular_hr_organization.py --tb=short` → **31 failed, 2 passed in 9.64s**. Expected failures: missing granular gates (new roles rejected), missing partial DTOs (PATCH missing-field 422), missing selection routes (404), directory full-conjunction tests DID NOT RAISE under old coarse grants, missing public helper, missing view intersections. Mixed person patch reached the old full-DTO validation rather than new authorization; this reflects the missing partial-update feature, not a fixture error.
2. GREEN1: `POSTGRES_DB=mmos_granular_task4_green1`, same test command → **1 failed, 32 passed in 31.86s**. Remaining implementation error was a Person `name` annotation alias conflicting with the real model field. Corrected to select the real name and alias only ID; no permission or domain gate was loosened.
3. GREEN2: `POSTGRES_DB=mmos_granular_task4_green2`; `-m pytest tests/test_granular_hr_organization.py tests/test_organization_assignment_api.py tests/test_directory_accounts.py src/modules/hr/tests src/modules/organization/tests src/modules/integration/tests/test_directory_review.py tests/test_permission_conversion.py tests/test_service_boundaries.py --tb=short` → **130 passed in 78.08s (0:01:18)**.
4. Expanded edge verification: `POSTGRES_DB=mmos_granular_task4_edges1`; `-m pytest tests/test_granular_hr_organization.py tests/test_granular_project_operations.py::test_granular_business_catalog_is_integrated_after_hr_organization_callers --tb=short` → **45 passed in 35.42s**. Covers API explicit-null/omitted fields, own-object view intersection, account/person/identity/grant/link revocations, nonempty real account provisioning and first-directory confirmation before/after permission revocation. Only the external Feishu snapshot fetch is stubbed; service permissions, models, audit and writes are real.
5. `-m ruff check .` → **All checks passed!**; `-m ruff format --check .` → **326 files already formatted**.
6. `manage.py check` → **System check identified no issues (0 silenced).**
7. `manage.py makemigrations --check --dry-run` → **No changes detected**.
8. From repo root `pnpm api-client:generate` → exit 0; OpenAPI exported and TypeScript client generated. `pnpm contracts:check` → **OpenAPI snapshot and TypeScript client are up to date.** `pnpm --filter @mmos/api-client typecheck` → exit 0.
9. Full backend: `POSTGRES_DB=mmos_granular_task4_full1`; `-m pytest --tb=short` → **655 passed in 255.74s (0:04:15)**. Includes all original backend tests, new granular cases, LEGACY partial API preservation, runtime boundary scan and conversion/readiness regressions.

## Files changed

- `apps/erp-server/src/modules/hr/{api.py,schemas.py,services.py,use_cases/people.py,use_cases/assignment.py}`
- `apps/erp-server/src/modules/organization/{api.py,schemas.py,services.py}`
- `apps/erp-server/src/modules/iam/{services.py,permission_catalog.py,use_cases/directory_accounts.py}`
- `apps/erp-server/src/modules/integration/use_cases/directory_review.py`
- `apps/erp-server/src/modules/annotation/use_cases/access.py` (existing capabilities source)
- `apps/erp-server/src/modules/audit/services.py`
- `apps/erp-server/tests/test_granular_hr_organization.py` (new), `test_organization_assignment_api.py`, `test_granular_project_operations.py`, `test_permission_conversion.py`
- `contracts/openapi/schema.json`, `packages/api-client/src/generated/schema.d.ts`
- This report.

## Self-review and concerns

Reviewed domain/service changes, mode branches, changed-category authorization, lock order, minimal projections, generated DTO nullability and readiness metadata against the Task 4 brief and binding spec. Cross-module writes continue through target public services; integration import identity and projection algorithms and Feishu callback behavior were not expanded. Existing full LEGACY service/API callers remain valid; a LEGACY API regression now also verifies partial updates preserve omitted fields.

No correctness concerns identified. Deployment still requires Task 5 frontend/permission DTO integration and the later coordinated reviewed cutover. Backend catalog readiness alone is not a production cutover authorization or completed frontend rollout.

Shared context was reused read-only from `D:/work/agent_knowledge/output/context-20260930-131256.md`, with the vault rules/index and relevant [migration/permission lesson](D:/work/agent_knowledge/wiki/experiences/2026-09-29-已应用数据迁移的安全替代与权限核验.md) and [runtime boundary lesson](D:/work/agent_knowledge/wiki/concepts/机器人运行时迁移完成需做四层边界审计.md). No independent wiki mutation was performed.

## Review fix round 1 — validate unchanged relationships on activation

Base: `a40798ec296da19259e93a130f212a277fcfa75d`. The review found one domain-state regression: changed-field filtering removed omitted or unchanged relation IDs, so a disabled department or position could be activated under an inactive related department. This supersedes the original self-review's no-concerns statement for that case.

The two related-state checks in `organization/services.py` now run when the relation changes **or** the actual requested status change is ACTIVE. The resulting parent/owning department is validated before any mutation or audit. Permission classification is unchanged: unchanged parent/department IDs do not require reparent/edit permission; status-only callers still need the existing view and status gates. No unrelated restructuring, DTO, API or contract changes were made.

Added eight real-service regressions in `test_granular_hr_organization.py`: department/position × LEGACY/GRANULAR × status-only/unchanged relation explicitly supplied. Fixtures disable the child position, child department and parent through the public services in valid domain order. Every attempted activation under the inactive relation asserts HTTP-domain 409, no status/relation mutation and no new audit. The same actor then successfully activates the record after restoring the related department, with no granular edit/reparent permission.

Commands from `apps/erp-server`, each Pytest using its own protected derived test database:

- RED: `$env:POSTGRES_DB='mmos_granular_task4_fix1_red'; ./.venv/Scripts/python.exe -m pytest tests/test_granular_hr_organization.py -k activation_under_inactive_department --tb=short` → **8 failed, 44 deselected in 7.71s**. All eight failures were expected **DID NOT RAISE HttpError** from the existing activation bypass, not fixture/state errors.
- GREEN: `$env:POSTGRES_DB='mmos_granular_task4_fix1_green'; ./.venv/Scripts/python.exe -m pytest tests/test_granular_hr_organization.py -k activation_under_inactive_department --tb=short` → **8 passed, 44 deselected in 6.85s**.
- Focused domain/import/architecture regression: `$env:POSTGRES_DB='mmos_granular_task4_fix1_focused'; ./.venv/Scripts/python.exe -m pytest tests/test_granular_hr_organization.py tests/test_organization_assignment_api.py tests/test_directory_accounts.py src/modules/organization/tests src/modules/hr/tests/test_assignment_maintenance.py src/modules/hr/tests/test_assignment_service.py src/modules/integration/tests/test_directory_review.py tests/test_service_boundaries.py --tb=short` → **103 passed in 41.49s**.
- `./.venv/Scripts/python.exe -m ruff check .` → **All checks passed!**
- `./.venv/Scripts/python.exe -m ruff format --check .` → **326 files already formatted**.
- `./.venv/Scripts/python.exe manage.py check` → **System check identified no issues (0 silenced).**
- `./.venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → **No changes detected**.
- From repo root, `git diff --check` → exit 0; `pnpm contracts:check` → **OpenAPI snapshot and TypeScript client are up to date.** The contracts required no regeneration because neither API nor DTO changed.

Proportionate verification for this two-condition fix is the 103-test focused run plus complete lint/check/drift/contracts. The earlier **655-test full backend result** applies to the original Task 4 commit; a new full backend run was not performed for this fix. Self-review confirms both relation-ID cases and both modes, successful activation without extra action grants, and transactional denial before audit. No remaining concerns identified. Only organization services, the covering test file and this appended report are included in the fix commit.
