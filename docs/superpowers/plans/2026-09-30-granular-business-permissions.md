# Granular Business Permissions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为已确认业务动作提供独立授权，并以可预览、可阻断的等价映射安全切换旧授权。

**Architecture:** IAM 注册逐操作目录、统一决定允许集合并扣除人员禁止。业务服务在对象读取及事务写入时校验具体操作与范围；环境级切换状态保证未确认配置仍使用完整旧决策，切换后绝不回退旧大权限。前端消费逐操作能力，发布通过显式迁移预览与确认完成。

**Tech Stack:** React 19、TypeScript、Vite、Ant Design、Python 3.13、Django 5.2 LTS、Django Ninja、PostgreSQL 18、Pytest、Vitest、Playwright。

**Spec:** `docs/superpowers/specs/2026-09-30-granular-business-permissions-design.md`。

## Global Constraints

- 权限发布仍限有效超级管理员。
- 不引入通用策略表达式引擎或独立权限服务。
- 部门数据范围、项目归属部门字段、客户权限拆分、身份关联权限拆分、安全审计权限拆分、普通权限管理员委派、导出、字段级敏感权限、薪资、报价审批、验收和开票业务不纳入本次扩展。
- 飞书审批回调继续关闭，人员在职状态继续只读。
- 无允许默认拒绝；不同操作不能提升彼此范围。
- 已有 `manage_all_projects` 和 `change_project` 完成映射后仅保留为历史来源，不参与本次业务运行时放行。
- 迁移不修改登录授权、飞书身份、人员任职、业务状态、项目 PM 或组织结构。
- 已应用 Migration 不改写，不清理 Permission 或 ContentType。
- 人员和组织等模块中，此前只是拟生效的 RoleProfile／绑定／例外，不在首次切换时自动启用。
- 普通 PM 仅可维护进展的旧能力不能映射成基础资料编辑。
- 权限不能绕过业务状态、自审及直接立项指定部门条件。
- 跨模块业务写入必须通过目标模块公开 services，生成的客户端来自 OpenAPI。
- 不迁移本地业务库、不重启业务服务、不推送或合并共享 main；验收仅使用隔离测试库。

## Workspace and Verification

开发目录为 `.worktrees/granular-business-permissions`，分支 `codex/granular-business-permissions`，起点 `a88b23dbd372a79a28b10d1f1743cd2ba8760f0e`。应用在完整切换之前不用于本地业务服务。

后端每个命令设置唯一 `POSTGRES_DB`，Pytest 创建和清理自己的 `test_` 数据库。当前基础服务不可用时先修复测试环境，不能用 SQLite 替代 PostgreSQL 或绕过测试。若需要读取本地配置，只设置需要的环境变量，不打印密码或 Token。

```powershell
$env:POSTGRES_DB = 'mmos_granular_task1_20260930'
uv run --project apps/erp-server pytest apps/erp-server/tests/test_granular_authorization.py --tb=short
uv run --project apps/erp-server ruff check apps/erp-server
uv run --project apps/erp-server ruff format --check apps/erp-server
uv run --project apps/erp-server python apps/erp-server/manage.py check
uv run --project apps/erp-server python apps/erp-server/manage.py makemigrations --check --dry-run
```

前端命令：`pnpm lint`、`pnpm typecheck`、`pnpm test:web`、`pnpm build:web`。关键业务浏览器测试：`pnpm test:e2e:project`，现有 runner 自动建立随机隔离库和离线身份。

## File Responsibilities

| 文件 | 职责 |
| --- | --- |
| `iam/permission_catalog.py` | 权限定义、对象和操作分组、支持范围、旧项标识 |
| `iam/use_cases/business_authorization.py` | 新业务权限的范围和对象判定，不含业务状态 |
| `iam/use_cases/permission_conversion.py` | 旧能力映射、预览差异、确认切换 |
| `iam/models/authorization.py` | 切换状态和可追溯迁移批次，不保存业务正文 |
| `iam/management/commands/permission_cutover.py` | 显式管理员预览和确认命令 |
| 现有 `annotation/use_cases` | 需求、申请、项目、试标及资源动作的领域校验 |
| 现有 `approval/services.py` | 与申请操作范围一致的待办查询和处理 |
| 现有 HR、organization、integration 服务 | 资料类别写入校验及已有导入的最小依赖 |
| `web-admin/src/features/projects/permissions.ts` | 读取服务端逐动作能力的前端辅助，不计算数据范围 |
| 权限页及现有业务页 | 按对象和操作显示授权，读取合法数据，控制按钮 |
| `tests/granular_helpers.py` | 合成人员、关联、任职、权限及切换测试 fixture |

## Task 1: Permission catalogue and unified decisions

**Files:**
- Create `apps/erp-server/src/modules/iam/permission_catalog.py`.
- Create `apps/erp-server/src/modules/iam/use_cases/business_authorization.py`.
- Modify `iam/models/authorization.py`, `iam/models/__init__.py`, `iam/services.py`, `iam/authorization_schemas.py`, `iam/use_cases/authorization.py`.
- Add new IAM and owning-model migrations; do not edit existing migrations.
- Create `apps/erp-server/tests/granular_helpers.py`, `test_granular_authorization.py`.

**Interfaces:**
- Produces `business_permissions_enabled() -> bool`.
- Produces `business_permission_scope(actor, permission_code: str) -> str` with `none/self/all/all_except_self`.
- Produces `business_has_permission(actor, permission_code: str, *, owner_person_id: int | None = None) -> bool` and `require_business_permission(actor, permission_code: str, *, owner_person_id: int | None = None) -> None`.
- Produces `BusinessPermissionCutover` singleton with `mode=LEGACY|GRANULAR`; default LEGACY, only Task 2 public service may activate.
- Produces new registered permissions from the spec, catalogue metadata `object`, `action`, `deprecated`, actual integration status, supported scopes. Preserve unchanged permissions and their IDs.

- [ ] Step 1: Write real-model fixtures using Person, User, LoginGrant, FeishuIdentity, EmploymentAssignment and person PermissionScope, not mocked permissions. Add a fixture utility that activates only a disposable test database and refuses use without Pytest context. Add these behavior tests before production code:

```python
def test_full_read_does_not_grant_full_write(ready_actor, operation_grant):
    actor, person = ready_actor
    operation_grant(person, 'annotation.view_project', 'all')
    operation_grant(person, 'annotation.update_project_progress', 'self')
    assert business_has_permission(actor, 'annotation.view_project', owner_person_id=person.pk + 1)
    assert not business_has_permission(actor, 'annotation.update_project_progress', owner_person_id=person.pk + 1)
    assert not business_has_permission(actor, 'annotation.edit_project_basics', owner_person_id=person.pk)

def test_old_group_cannot_bypass_explicit_new_denial(ready_actor, operation_grant):
    actor, person = ready_actor
    actor.user_permissions.add(Permission.objects.get(codename='manage_all_projects'))
    operation_grant(person, 'annotation.view_project', 'all', effect='deny')
    assert business_permission_scope(actor, 'annotation.view_project') == 'none'
```

Also test inactive accounts/people, missing identity, disabled role, expired sources, disallow unregistered codes, all minus self denial, no per-request stale permission cache, no automatic permission addition to existing bindings, and dormant Django CRUD grants remaining ineffective.
- [ ] Step 2: Run the focused file, preserve RED evidence for denied/new independent behavior; failure must name missing decision or wrong allowance rather than unavailable database.
- [ ] Step 3: Implement catalogue and uncached unified service. Reuse current assignment matching via existing IAM internals, export only public service interfaces. Do not include business status or implicit `manage_all_projects` expansion in new decisions. Expose legacy compatibility only to callers operating entirely in LEGACY mode, never as denied-new fallback. Preserve new configuration explanations without mixing old permissions into migrated action results. Register permission definitions in new migrations and actual per-item integration status.
- [ ] Step 4: Run new tests and existing authorization/runtime tests in a disposable DB. Run Ruff, Django check and migration drift; keep all existing LEGACY tests valid. Update catalogue and UI-output DTO tests where added metadata is expected.
- [ ] Step 5: Commit scoped files as `feat(iam): add granular permission catalogue and unified decisions`, write report with exact commands, RED/GREEN evidence, migration names and exported signatures.

## Task 2: Equivalent migration preview and explicit cutover

**Files:**
- Create `iam/use_cases/permission_conversion.py`, `iam/management/commands/permission_cutover.py`.
- Modify `iam/models/authorization.py`, `iam/services.py`, IAM migrations, `iam/use_cases/project_roles.py`, `hr_roles.py`, `project_authorization.py`, audit action registration.
- Create `apps/erp-server/tests/test_permission_conversion.py`.

**Interfaces:**
- Consumes Task 1 catalogue and new decisions.
- Produces `preview_permission_conversion(actor) -> dict` with fingerprint, differences, blocked reasons, candidate sources, signed preview token and configuration revision.
- Produces `apply_permission_conversion(actor, *, preview_token: str, reason: str) -> dict` with batch identifier, new revision and mode. Requires active superuser, reason, fresh matching fingerprint, no blocked differences; atomic and idempotent.
- CLI: `permission_cutover --actor-id ID --preview --output PATH`, and `permission_cutover --actor-id ID --apply --preview-token TOKEN --reason REASON`. Outputs stay outside tracked files; no token in audit.

- [ ] Step 1: Add independent fixtures for a PM, PMO, people-only admin, assignment-only admin, pending HR role, dormant CRUD holder, user without person link and expiry-bound sources. Test behavior with literal expected operation sets:

```python
def test_pending_hr_configuration_is_not_activated(conversion_fixture):
    admin, actor, person = conversion_fixture.pending_hr_role()
    preview = preview_permission_conversion(admin)
    assert preview['pending_configurations']
    if not preview['blocked_reasons']:
        apply_permission_conversion(admin, preview_token=preview['preview_token'], reason='test')
        assert not business_has_permission(actor, 'hr.edit_person')

def test_preview_rejects_old_group_change(conversion_fixture):
    admin = conversion_fixture.admin
    preview = preview_permission_conversion(admin)
    conversion_fixture.add_legacy_permission('hr.manage_people')
    with pytest.raises(HttpError):
        apply_permission_conversion(admin, preview_token=preview['preview_token'], reason='test')
    assert not business_permissions_enabled()
```

Add tests proving PM basics stay denied, expiry and role/department/person sources survive, deny-derived actions remain denied, an unlinked old legal account blocks, stale preview rejects changed identity/policy/time-window/group/M2M data, repeats do not duplicate grants, audit failure rolls back, unknown combination blocks instead of flattening permanent people grants, full enumeration exceeds UI limits, initializing policy after cutover neither resets new permissions nor regrants revoked bindings.
- [ ] Step 2: Run focused conversion tests for RED and record actual missing or incorrect behavior.
- [ ] Step 3: Implement documented candidate mapping using old effective runtime results and traceable sources, not names or mechanical old-code bundles. Preserve actual legacy HR/organization rights but stage merely pending configs disabled. Migrate combined conditions only where equivalence is demonstrable; report blocked differences otherwise. Fingerprint full old/new configuration, identities, policy, memberships and assignment changes, include crossing effective-time boundaries. Lock structure, re-evaluate then commit configuration, revision, batch and cutover together. Keep legacy sources read-only and ineffective after switching.
- [ ] Step 4: Run conversion and unified tests, full backend suite before scoped commit. Add tests for complete migration graph from empty database and existing migration chain using historical models. No real business DB application.
- [ ] Step 5: Commit as `feat(iam): preview and confirm equivalent permission cutover`, report traceability, any blocked cases and concrete interfaces for business agents.

## Task 3: Project business and approvals use independent operations

**Files:**
- Modify `annotation/use_cases/access.py`, `catalog.py`, `applications.py`, `projects.py`, `trials.py`, `trial_resource_access.py`, `creation.py`, `overview.py`, `candidates.py` if present.
- Modify `approval/services.py`, `annotation/schemas.py`, related DTOs and routes only when necessary.
- Modify `iam/use_cases/project_authorization.py` reviewer/direct helpers to preserve policy qualification with new action decisions in GRANULAR mode.
- Create `apps/erp-server/tests/test_granular_project_operations.py` and extend relevant existing project/intake/review/trial/resource tests.
- Regenerate changed OpenAPI/client contract with `pnpm api-client:generate`.

**Interfaces:**
- Consumes Task 1 new decisions, Task 2 complete switch. In LEGACY mode, current behavior stays consistent; in GRANULAR mode, operations consult only new decisions, never old group fallback.
- Produces capabilities `operations: dict[str,bool]` and `permissions_mode: LEGACY|GRANULAR`, preserving required compatibility fields for untouched modules without using coarse fields for migrated route gates.
- Produces record action capabilities: requirement view/create/edit/submit/claim, application edit/submit/withdraw/force/approve/return/direct, project history/edit_basics/update_progress/reassign/void, trial view/record/start/complete/correct. Keep current DTO naming where sufficient and add missing flags with denied defaults.

- [ ] Step 1: Use disposable GRANULAR fixtures and real services for these independent failures:

```python
def test_project_viewer_cannot_claim_without_claim_permission(project_fixture):
    actor = project_fixture.grant('annotation.view_project', 'self')
    project_fixture.grant('annotation.view_available_requirements', 'all')
    with pytest.raises(PermissionDenied):
        claim_requirement(actor, project_fixture.available_requirement.pk, project_fixture.claim_input)

def test_mixed_project_patch_is_atomic(project_fixture):
    actor = project_fixture.grant('annotation.update_project_progress', 'self')
    project = project_fixture.project
    with pytest.raises(PermissionDenied):
        update_project(actor, project.pk, {'version': project.version, 'remarks': 'allowed', 'purpose': 'denied'})
    project.refresh_from_db()
    assert project.remarks == ''
    assert project.purpose == ''
```

Also cover available-only requirement ID/raw-body rejection, separate create/edit/submit/claim and own application actions, approve versus return, no eligible approver, scoped todo counts/detail/initiated/handled, own actor restrictions, direct versus ordinary submit, exact PMO department and superuser restriction, project history access without detail failure, basic-only versus progress-only edits, reassign/void independent scopes, trial and resource independent writes/denials, ID options restricted minimal projections, counts and filters applying scope before pagination.
- [ ] Step 2: Run new focused tests for RED. Run unchanged old regression tests in LEGACY mode separately so new expectations are not smuggled into old fixtures.
- [ ] Step 3: Implement per-route/action checks as service-level conditions and transactional rechecks. Scope application and project queries at ORM level, and apply action/read intersections. Make `/submit` ordinary submission and `/direct-initiate` explicit in GRANULAR mode. Reviewer availability needs approve permission for the submitted application; return-only reviewer must not make submission look approvable. Derive todos from new action scopes and policy eligibility. Mixed field edits validate all categories before mutation. Return minimum options for action-specific forms without granting master-data management. Preserve immutable data, states, audit, history redaction and private drafts.
- [ ] Step 4: Run focused and full backend tests, Ruff, check, drift and regenerate client. Update tests needed for intentional contract changes without weakening ownership checks.
- [ ] Step 5: Commit as `feat(projects): enforce independent business operation permissions`, report capability contract and field category definitions consumed by Task 5.

## Task 4: HR, organization and integration dependencies

**Files:**
- Modify `hr/use_cases/people.py`, `assignment.py`, `hr/schemas.py`, `hr/api.py`, `hr/services.py`.
- Modify `organization/services.py`, `schemas.py`, `api.py`.
- Modify `integration/use_cases/directory_review.py`, `iam/use_cases/directory_accounts.py`, capabilities source and audit registration as needed.
- Create `apps/erp-server/tests/test_granular_hr_organization.py`, extend `test_organization_assignment_api.py` and directory tests.
- Regenerate contract after new update and minimal option DTOs.

**Interfaces:**
- Consumes unified public IAM interfaces and cutover mode.
- Produces separate create/update DTOs; update explicitly optional fields, no absent-field default mutation.
- Produces minimal assignment options endpoint/service for departments, positions and managers returning IDs/names only; full lists retain their read permission.
- Produces all HR/department/position capabilities in `operations`.
- Produces public `directory_sync_eligible(actor) -> bool` or `require_directory_sync(actor) -> None`, representing exact conjunction of migrated old HR/organization capabilities, shared by integration and IAM account sync.

- [ ] Step 1: Write real-service/API tests for mixed patch denial, unchanged-status success, omitted-status preservation, creation of inactive entities requiring status permission, independent department name/reparent/status, independent position edit/status, assignment-only history/change without full people view, minimal options without whole records, role/exception/expiry effective at runtime, directory/account sync no old-permission bypass.

```python
def test_person_name_editor_cannot_disable(hr_fixture):
    actor, person = hr_fixture.editor
    with pytest.raises(PermissionDenied):
        save_person(actor, {'name': 'changed', 'status': 'INACTIVE'}, person_id=person.pk)
    person.refresh_from_db()
    assert person.name == 'before'
    assert person.status == 'ACTIVE'

def test_assignment_only_cannot_read_people(hr_fixture):
    actor, person = hr_fixture.assignment_only
    assert assignment_history(actor, person.pk) is not None
    with pytest.raises(PermissionDenied):
        people_page(actor)
```

- [ ] Step 2: Run new tests for RED, distinguish missing permissions from state/data fixture errors.
- [ ] Step 3: Implement create/update services honoring explicitly provided and actually changed fields. Preserve worker import identity checks, statuses, in-service and organization locks. Separate minimal selection reads from whole-master reads. For assignment-only API targets, use its own operation permission and minimal identity rather than implicitly grant full people view. Replace both directory and account-sync coarse gates after cutover with the full migrated conjunction; calls to target public services remain authoritative.
- [ ] Step 4: Run new and existing HR/org/directory tests, full backend suite, lint/check/drift and generate contracts.
- [ ] Step 5: Commit as `feat(hr): separate people assignment department and position permissions`, report DTO/service changes.

## Task 5: Frontend operations, permission editor and contract consumers

**Files:**
- Create `apps/web-admin/src/features/projects/permissions.ts`.
- Modify capabilities typing and methods in projects API, `app/navigation.tsx`, `AppRoutes.tsx`, `BusinessPages.tsx`, business forms/detail/list and assignment/history components.
- Modify `features/permissions/PermissionEditor.tsx`, `PermissionManagementPage.tsx`, supporting APIs.
- Modify generated-contract consumers only through generated type definitions; don't hand-edit generated schema.
- Extend Vitest navigation/routes, requirement/application/project/trial, people/org/assignment and permission editor tests.

**Interfaces:**
- Consumes server `operations` and `permissions_mode` plus record-specific capabilities and new DTOs.
- Helper `canOperate(capabilities, code): boolean` returns only the server operation value (false if missing); it cannot infer roles, ownership or data scope. LEGACY compatibility rendering is isolated by explicit mode for unchanged fixtures/environments.

- [ ] Step 1: Add rendering tests using real components with complete fixtures, mock only API responses. Viewer sees project but no edits or historical data; new-only user reaches create route without read menu; progress editor cannot enter base editing; application view-only has no claim/submit/withdraw; return-only approval hides approve; HR viewer lacks add/edit/status/assignment; department versus position view shows only legal tab; grouped permission catalogue exposes separate operations and cannot select deprecated items.

```tsx
it('keeps project detail readable without history permission', async () => {
  render(<ProjectDetail id={1} manageAll={false} navigate={vi.fn()} />);
  expect(await screen.findByText('合成项目')).toBeInTheDocument();
  expect(screen.queryByText('项目历史')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', {name: '改派 PM'})).not.toBeInTheDocument();
});
```

Complete this fixture with valid ProjectOut fields and server false history/edit capabilities; the API stub for history rejects, ensuring unconditional fetching makes the test fail through visible detail failure.
- [ ] Step 2: Run focused Vitest for RED and preserve actual UI failure evidence.
- [ ] Step 3: Render menus, tabs and actions from per-operation values. Load history only when permitted; separate basic/progress forms and status controls, use explicit update DTOs and minimal assignment options. Show new versus staged/migrated catalogue and read-only old sources accurately. Handle 403 by dropping editor and refreshing capabilities; retain existing 401 invalidation. Use explicit direct-initiate endpoint and server flags rather than role names. Do not add empty quotation/acceptance/invoice authorization switches.
- [ ] Step 4: Run lint, TypeScript, full Vitest and build, regenerate/check contracts. Fix complete fixture types rather than optional permissive fallback in GRANULAR mode.
- [ ] Step 5: Commit as `feat(web): configure and consume granular business permissions`, report UI behavior and contract consistency.

## Task 6: Cutover integration, browser acceptance and release documentation

**Files:**
- Modify `tests/e2e/run-project-e2e.py` fixtures/bootstrap and project E2E specs.
- Create `tests/e2e/project-specs/granular-permissions.spec.ts`.
- Modify `docs/runbooks/permission-management-v1.md`, project runbook current permission sections, existing permission spec status; add `docs/runbooks/granular-permission-cutover.md`.
- Extend conversion/whole-migration tests and fix cross-task integration defects with regression tests before corrections.

**Interfaces:**
- Consumes all preceding code, signed conversion services and complete API contract.
- Produces operator commands for preview/apply, prerequisites, blocked differences and rollback; no actual business cutover.
- Produces complete release evidence listing test commands, branch commits, residual risks and worktree readiness.

- [ ] Step 1: Add browser acceptance using real server fixtures. Configure a role and action scope, login as recipient, perform a valid action, withdraw the action through administrator preview/save, refresh and assert both button absence and direct API 403. Verify PM/PMO scopes, view-all/write-self combination, assignment/organization-only boundaries and inherited source explanation.

```ts
expect(await employee.page.getByRole('button', {name: '更新进展'}).isVisible()).toBe(true);
// Administrator saves an operation removal through the actual permission UI.
await employee.page.reload();
await expect(employee.page.getByRole('button', {name: '更新进展'})).toHaveCount(0);
const response = await employee.page.request.patch(projectUrl, {
  data: {version: projectVersion, remarks: 'forbidden'},
  headers: {'X-CSRFToken': csrfToken},
});
expect(response.status()).toBe(403);
```

Use real session fixtures and generated route paths. Initial conversion is invoked only on runner's random local DB. Test before granular bootstrapping to obtain meaningful RED, then implement isolated bootstrap and exact route changes.
- [ ] Step 2: Run focused E2E RED, add missing fixtures and fix actual authorization integration failures with targeted Pytest/Vitest regressions first.
- [ ] Step 3: Update operator docs with exact commands, preview limitations, stage status, no secret logging, backups and new permission catalog. Document stopped configuration versus merely pending state, unknown source/identity blocking and restoration risks. No business database apply in this task.
- [ ] Step 4: Run complete backend/frontend quality gates, `pnpm api-client:generate`, `pnpm contracts:check`, full project E2E on isolated database, full migration graph. Capture counts and output, distinguish pre-existing CSS parser warnings from functional failures.
- [ ] Step 5: Commit as `test(permissions): verify granular cutover and authorization workflows`. Perform whole-branch review and final fixes, then hand off the verified branch; merging/pushing or local service switching requires user's next instruction.

## Review Checkpoints

每个 Task 先 RED、后实现、再 GREEN，提交后审查规格符合性及质量。前一任务接口和审查未通过前，不并行修改后续同一文件。最终进行一次全分支权限边界审查；任何未解释的扩权、旧权限兜底、越权读取或非原子写入均阻止交付为可上线。

## Plan Self Review

范围对应规格七组业务动作及资源/导入调用方。Task 1 输出权限服务，Task 2 输出安全转换，Task 3/4 只消费这些服务，Task 5 消费已生成契约，Task 6 覆盖迁移及跨层验证。部门范围、未完成模块和普通权限委派没有实施任务。既有 CRUD 权限、拟生效配置和 PM 进展升级风险都有显式测试。接口和 DTO 在生成后才进入前端，不以手改客户端补救。
