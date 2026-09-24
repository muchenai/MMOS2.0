# 人事处组织管理与飞书同步 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 完成部门与公司级职位管理，首次从飞书初始化，随后以 ERP 为准经飞书机器人发起和查看同步。

**Architecture:** `organization` 管部门与职位；`hr` 管员工任职；`integration` 管飞书快照、外部 ID、批次、回写及机器人事件；`iam` 校验真实操作者。初次读取形成可验证快照和差异预览，切换后 ERP 事务提交触发 Celery 回写，每日对账只报告飞书漂移。

**Tech Stack:** Python 3.13、Django 5.2、Django Ninja、PostgreSQL 18、Redis、Celery、Pytest；React 19、TypeScript、Vite、Ant Design、Vitest、Playwright。

**Spec:** `docs/superpowers/specs/2026-09-24-organization-feishu-sync-design.md`

## Global Constraints

- 运行时模块固定为 `iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`、`assistant`；不得为同步另起模块或服务。
- 跨模块写入只通过目标模块 `services.py`；`api.py` 只定义路由和 DTO；飞书适配仅在 `integration`。
- 保留已应用 Migration 原样；现有职位、任职、ContentType 和权限 ID 不得删表重建或自动合并。
- 只匹配允许租户内员工编号及已绑定飞书身份；姓名、邮箱不得兜底；通讯录快照缺失不得触发离职。
- 外部副作用由事务提交后投递 Celery；任务有幂等键、有限重试和可观测失败；日志不含 Session、Token、密码、工资、身份证或完整简历。
- 后端至少运行 Ruff、Pytest、`manage.py check`、Migration 漂移检查；前端至少运行 ESLint、TypeScript、Vitest；路由变更生成 OpenAPI 和 API Client。
- 当前工作区有用户未提交修改；只提交本计划涉及的文件，执行时使用隔离工作树。

## File Map

| Unit | Files and responsibility |
| --- | --- |
| 组织领域 | `modules/organization/models.py` 保存部门/职位；`services.py` 公开服务；`use_cases/catalog.py` 校验、查询和修改；`api.py` 和 `schemas.py` 定义合同；新 Migration 转换职位归属 |
| HR 任职 | `modules/hr/use_cases/organization_import.py` 仅处理可确定的主任职初始化；`hr/services.py` 导出入口 |
| 飞书适配 | `modules/integration/feishu/organization_client.py` 读部门/职务/员工及受管字段写入；不包含 ORM |
| 导入和同步 | `integration/models/organization_sync.py` 存映射/批次/记录；`use_cases/organization_import.py` 预览与执行；`use_cases/organization_sync.py` 回写/对账；`tasks.py` Celery 入口；`services.py` 公开入口；`api.py` 路由 |
| 机器人 | `integration/use_cases/organization_bot.py` 验证事件、身份、命令和卡片批次版本；复用现有 inbox 与 integration 服务 |
| 管理端 | `features/organization/api.ts` 用生成客户端请求；`OrganizationPage.tsx` 部门/职位；`SyncCenterPage.tsx` 批次和差异；`app/AppRoutes.tsx`、`navigation.tsx` 接路由和权限 |

## Task 1: 组织领域与权限

**Files:**
- Modify: `apps/erp-server/src/modules/organization/models.py`
- Create: `apps/erp-server/src/modules/organization/use_cases/catalog.py`, `apps/erp-server/src/modules/organization/schemas.py`
- Modify: `apps/erp-server/src/modules/organization/services.py`, `apps/erp-server/src/modules/organization/api.py`
- Create: `apps/erp-server/src/modules/organization/migrations/0002_*.py`
- Test: `apps/erp-server/src/modules/organization/tests/test_catalog.py`

**Interfaces:** `list_departments(actor) -> list[dict]`, `save_department(actor, payload: dict, department_id: int | None = None) -> dict`, `list_positions(actor) -> list[dict]`, `save_position(actor, payload: dict, position_id: int | None = None) -> dict`.

- [ ] **Step 1: Write failing tests.** Cover unprivileged denial; create parent/child; duplicate code; parent cycle; active child/person prevents deactivation; duplicate position name in one company; and existing `EmploymentAssignment.position_id` remaining stable after migration. Example:

```python
def test_department_cycle_rejected(hr_admin, company, department):
    with pytest.raises(ValueError, match="cycle"):
        save_department(hr_admin, {"parent_id": department.pk}, company.pk)
```

- [ ] **Step 2: Run focused tests.** `cd apps/erp-server; uv run pytest src/modules/organization/tests/test_catalog.py -q` must fail because the service does not exist.
- [ ] **Step 3: Implement the catalog.** Add `organization.manage_organization` permission; use `actor.has_perm`, `transaction.atomic`, row locks for tree changes; validate `organization_type` and company ancestry. Keep existing table and keys. Make `Position.organization` point to company roots, migrating existing department-owned positions to their company ancestor without merging IDs. DTOs expose integer IDs, code, name, parent/company ID, status.

```python
def require_organization_admin(actor) -> None:
    if not actor.is_active or not actor.has_perm("organization.manage_organization"):
        raise PermissionDenied("organization.manage_organization")
```

- [ ] **Step 4: Run focused tests and checks.** `uv run pytest src/modules/organization/tests/test_catalog.py -q`; `uv run python manage.py makemigrations --check --dry-run`; `uv run python manage.py check` must pass.
- [ ] **Step 5: Commit only organization files.**

## Task 2: 完整飞书快照与外部映射

**Files:**
- Create: `apps/erp-server/src/modules/integration/feishu/organization_client.py`, `apps/erp-server/src/modules/integration/models/organization_sync.py`
- Modify: `apps/erp-server/src/modules/integration/models/__init__.py`
- Create: `apps/erp-server/src/modules/integration/migrations/0003_*.py`
- Test: `apps/erp-server/src/modules/integration/tests/test_organization_client.py`

**Interfaces:** `FeishuOrganizationClient.fetch_snapshot() -> DirectorySnapshot` with `departments`, `job_titles`, `users`, `scope`, `snapshot_hash`; `FeishuOrganizationClient.create_department(payload)`, `patch_department(external_id, payload)`, `patch_user(open_id, payload)`, `get_department(external_id)`, `get_user(open_id)`; `OrganizationExternalMap` unique on provider/app/tenant/kind/external_id and kind/internal_id; `OrganizationSyncBatch` and `OrganizationSyncItem` hold versioned work and per-item status.

- [ ] **Step 1: Write HTTP transport tests.** Mock `httpx` like `test_contact_client.py`. Verify complete pagination, department parent IDs, `open_department_id`, `job_title_id`, user `department_ids`, `orders`, `job_title`, `employee_no`, duplicate/conflicting IDs and incomplete scope. Example:

```python
def test_incomplete_page_rejects_snapshot(fake_transport):
    client = FeishuOrganizationClient(transport=fake_transport)
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        client.fetch_snapshot()
```

- [ ] **Step 2: Confirm tests fail.** `uv run pytest src/modules/integration/tests/test_organization_client.py -q`.
- [ ] **Step 3: Implement read/write adapter and models.** Reuse token/error helpers in `contact_client.py`; never expose secret in exception text. Use `open_department_id` consistently. Reject repeated page tokens, duplicate IDs with inconsistent payloads and missing configured roots. Model unique constraints enforce one-to-one external mappings and batch item idempotency.

```python
@dataclass(frozen=True)
class DirectorySnapshot:
    departments: tuple[dict, ...]
    job_titles: tuple[dict, ...]
    users: tuple[dict, ...]
    scope: dict
    snapshot_hash: str
```

- [ ] **Step 4: Verify client and migration.** Focused Pytest, `manage.py check`, and Migration drift check must pass.
- [ ] **Step 5: Commit adapter, models and tests.**

## Task 3: 首次导入预览与执行

**Files:**
- Create: `apps/erp-server/src/modules/integration/use_cases/organization_import.py`, `apps/erp-server/src/modules/hr/use_cases/organization_import.py`
- Modify: `apps/erp-server/src/modules/integration/services.py`, `apps/erp-server/src/modules/hr/services.py`, `apps/erp-server/src/modules/integration/api.py`
- Test: `apps/erp-server/src/modules/integration/tests/test_organization_import.py`, `apps/erp-server/src/modules/hr/tests/test_organization_import.py`

**Interfaces:** `preview_organization_import(actor, company_roots: dict[str, int]) -> dict` returns `batch_id`, `version`, counts and conflicts; `execute_organization_import(actor, batch_id: int, version: str) -> dict`; `hr.services.import_primary_assignments(rows: list[dict], effective_on: date, source_batch_id: int) -> dict`.

- [ ] **Step 1: Write failing tests.** Complete snapshot previews without writes; missing employee number, duplicate code, unknown primary department and unresolved title appear as conflicts; repeated execution is idempotent; stale preview rejected; no login grants/offboarding created. Example:

```python
def test_preview_does_not_write_organization(hr_admin, snapshot):
    preview = preview_organization_import(hr_admin, {"od-root": 1}, snapshot=snapshot)
    assert preview["counts"]["departments_new"] == 2
    assert Organization.objects.count() == 1
```

- [ ] **Step 2: Run focused tests to red.** `uv run pytest src/modules/integration/tests/test_organization_import.py src/modules/hr/tests/test_organization_import.py -q`.
- [ ] **Step 3: Implement preview and import.** Persist snapshot digest and normalized rows in batch staging, compare by mapping/employee number only, list all conflicts, require exact version on execute. Apply departments parent-first, then positions, then call `organization.services` and `hr.services` for domain writes. Use transaction and per-record idempotency; unresolved employee rows remain skipped with reason. Initial import never calls outbound Feishu methods.

```python
def require_current_preview(batch: OrganizationSyncBatch, version: str) -> None:
    if batch.preview_version != version or batch.status != "PREVIEWED":
        raise ValueError("stale_preview")
```

- [ ] **Step 4: Verify tests, ownership boundaries and migrations.** Focused Pytest plus `tests/test_service_boundaries.py`, `tests/test_model_ownership.py`, `manage.py check`.
- [ ] **Step 5: Commit import workflow.**

## Task 4: ERP 回写、重试与对账

**Files:**
- Create: `apps/erp-server/src/modules/integration/use_cases/organization_sync.py`
- Modify: `apps/erp-server/src/modules/integration/tasks.py`, `apps/erp-server/src/modules/integration/services.py`, `apps/erp-server/src/modules/integration/api.py`, `apps/erp-server/src/erp_server/settings/base.py`
- Test: `apps/erp-server/src/modules/integration/tests/test_organization_sync.py`

**Interfaces:** `preview_organization_push(actor) -> dict`, `confirm_organization_push(actor, batch_id: int, version: str) -> dict`, `run_organization_push(batch_id: int) -> dict`, `reconcile_organization(actor | None = None) -> dict`; Celery task `push_organization_batch(batch_id)`.

- [ ] **Step 1: Write failing tests.** Parent-before-child, read-before-write conflict, preservation of secondary departments, rate-limit retry, permanent permission failure, partial batch state, repeat task idempotency, and reconciliation reporting drift without ERP writes. Example:

```python
def test_drift_does_not_mutate_erp(fake_feishu, department):
    fake_feishu.rename(department.external_id, "外部改名")
    result = reconcile_organization()
    assert result["conflicts"] == 1
    department.refresh_from_db()
    assert department.organization_name != "外部改名"
```

- [ ] **Step 2: Run tests to red.** `uv run pytest src/modules/integration/tests/test_organization_sync.py -q`.
- [ ] **Step 3: Implement queue and reconciliation.** After domain transaction commit, enqueue item IDs with stable idempotency keys. Compare current Feishu fields with last acknowledged baseline, halt conflicted records, patch only owned fields, re-read success, update batch/item state. Preserve non-primary `department_ids` by replacing only the previously mapped primary ID. Celery retries transient errors with bounded backoff; terminal errors remain visible. Schedule daily reconciliation through existing beat config.

```python
@shared_task(bind=True, max_retries=5)
def push_organization_batch(self, batch_id: int) -> None:
    try:
        run_organization_push(batch_id)
    except TransientFeishuError as exc:
        raise self.retry(exc=exc, countdown=min(60 * 2**self.request.retries, 900))
```

- [ ] **Step 4: Verify targeted tests and Celery task registration.** Run focused Pytest, `manage.py check`, and duplicate delivery test.
- [ ] **Step 5: Commit push and reconcile workflow.**

## Task 5: 飞书机器人入口

**Files:**
- Create: `apps/erp-server/src/modules/integration/use_cases/organization_bot.py`
- Modify: `apps/erp-server/src/modules/integration/api.py`, `apps/erp-server/src/modules/integration/services.py`, `apps/erp-server/src/modules/integration/tasks.py`
- Test: `apps/erp-server/src/modules/integration/tests/test_organization_bot.py`

**Interfaces:** `ingest_organization_bot_event(headers: dict, body: bytes) -> dict` validates signature and stores inbox event; `handle_organization_bot_event(event_id: int) -> dict` resolves existing `iam.FeishuIdentity` to ERP actor, then calls integration service for status/preview/confirm.

- [ ] **Step 1: Write failing tests.** Invalid signature, unknown identity, insufficient permission, replayed event, expired card version and cross-tenant event all fail closed; authorized preview and confirm return batch ID and current state.
- [ ] **Step 2: Run tests to red.** `uv run pytest src/modules/integration/tests/test_organization_bot.py -q`.
- [ ] **Step 3: Implement event and card handling.** Reuse existing webhook verification/inbox pattern; derive actor from exact `app_id + tenant_key + open_id` binding, not the message header tenant alone. Card callback carries batch ID and preview version, never permissions. Reply with summarized counts and ERP link; send no employee details in a group card.

```python
def handle_organization_bot_event(event_id: int) -> dict:
    event = IntegrationInboxEvent.objects.get(pk=event_id)
    actor = resolve_exact_bound_actor(event)
    return dispatch_organization_command(actor, event.details)
```

- [ ] **Step 4: Verify replay and permission tests.** Run focused Pytest and `manage.py check`.
- [ ] **Step 5: Commit bot entry.**

## Task 6: 管理端与合同

**Files:**
- Create: `apps/web-admin/src/features/organization/api.ts`, `apps/web-admin/src/features/organization/OrganizationPage.tsx`, `apps/web-admin/src/features/organization/SyncCenterPage.tsx`
- Modify: `apps/web-admin/src/app/AppRoutes.tsx`, `apps/web-admin/src/app/navigation.tsx`, `apps/web-admin/src/app/router.ts`, `apps/web-admin/src/features/projects/api.ts`
- Test: `apps/web-admin/src/features/organization/OrganizationPage.test.tsx`, `apps/web-admin/src/features/organization/SyncCenterPage.test.tsx`, `apps/web-admin/src/app/navigation.test.tsx`
- Generate: `contracts/openapi/schema.json`, `packages/api-client/src/generated/schema.d.ts`

**Interfaces:** API DTOs from Tasks 1, 3 and 4; route `/organization` for department and position tabs, `/organization/sync` for import preview, batch status, conflicts and retry. Navigation visible only with explicit organization permission.

- [ ] **Step 1: Write failing UI tests.** HR admin sees organization navigation; non-admin does not. Department tree and position list render API results; stale import preview disables execute; partial sync shows failed item counts and retry action.
- [ ] **Step 2: Run tests to red.** `pnpm --filter @enterprise-erp/web-admin test -- OrganizationPage SyncCenterPage navigation`.
- [ ] **Step 3: Regenerate contract and implement views.** Run `pnpm api-client:generate`; use generated types and existing fetch wrapper; add lazy routes and Ant Design forms/tables. Confirm actions display exact batch version/counts. Do not expose secret or raw event body.

```tsx
if (!capabilities.manage_organization) return <PageState state="forbidden" />;
return path === "/organization/sync" ? <SyncCenterPage /> : <OrganizationPage />;
```

- [ ] **Step 4: Verify UI and generated contract.** Run ESLint, TypeScript, Vitest, `pnpm contracts:check`; add Playwright coverage for preview → confirm → partial failure state.
- [ ] **Step 5: Commit UI and generated artifacts.**

## Task 7: 上线切换演练与总验证

**Files:**
- Modify: `README.md`, `docs/domain/README.md`, `docs/database/database-data-dictionary.md`, `docs/database/database-design.md`, `.env.example`
- Test: `apps/erp-server/tests/test_organization_cutover.py`, `tests/e2e/organization-sync.spec.ts`

**Interfaces:** Uses all public services and UI from Tasks 1–6. No new production API.

- [ ] **Step 1: Add cutover rehearsal test.** Fake a complete Feishu snapshot, preview/import it twice, switch to ERP source, change a department, push, then introduce Feishu drift and confirm reconciliation reports it without changing ERP. Assert no LoginGrant or offboarding event is created.
- [ ] **Step 2: Run rehearsal to red, then fix only missing integrated behavior.** `cd apps/erp-server; uv run pytest tests/test_organization_cutover.py -q`.
- [ ] **Step 3: Update operator docs.** Document scopes, explicit company-root mapping, dry-run/execute commands, rollback by disabling outbound sync and retaining mappings, failure queue, and daily reconciliation. Sync README and data dictionary with actual models and Migration behavior.
- [ ] **Step 4: Run required gates.** `pnpm verify:backend`, `pnpm verify:frontend`, `pnpm contracts:check`, and targeted Playwright. Record failures caused by unrelated dirty changes separately; do not edit them.
- [ ] **Step 5: Commit documentation and end-to-end tests.**
