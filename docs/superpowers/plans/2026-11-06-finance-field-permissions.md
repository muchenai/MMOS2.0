# Finance Field Permissions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 财务模块和逐字段授权在现有页面、接口及原件访问完整生效，项目金额权限不变。
**Architecture:** 静态字段目录生成既有 IAM 权限；统一调用级决策上下文；领域显式响应投影和写入白名单；前端消费 field_access 并以矩阵编辑现有权限码；独立指纹转换。
**Tech Stack:** Python 3.13/Django5.2/PostgreSQL18/Redis/Celery，React19/TypeScript/AntDesign，Pytest/Vitest/Playwright。
**Spec:** `docs/superpowers/specs/2026-11-06-finance-field-permissions-design.md`

## Global Constraints

- 财务禁止不改变项目内金额和客户薄摘要权限。
- 本轮不新增 CSV/Excel 表格导出，仅控制现有功能和原件访问。
- 保持已有审批、业务状态、幂等、版本与公司/项目范围；不猜测公司或 Person 归属。
- 公共跨模块调用走 services.py；不修改已应用迁移；只用隔离测试库。
- README 是另一项未提交文档，不修改、不提交；本轮用户只授权开发，不自动提交、合并、推送、发布。
- 权限缺失、未知字段、未知 owner 默认拒绝；管理员例外沿用现有真实账号校验。
- 同一请求批量复用 IAM 上下文，不做字段级N+1；只跑相关测试与必要工程门禁。

## Task 1: Field registry and IAM decisions

**Files:** Create iam/finance_field_catalog.py, iam/finance_schemas.py, iam/use_cases/finance_authorization.py, iam/migrations/0031_finance_field_permissions.py, tests/test_finance_field_permissions.py. Modify iam/permission_catalog.py, iam/permission_guidance.py, iam/models/authorization.py, iam/authorization_schemas.py, iam/services.py, iam/use_cases/permission_conversion.py and exact catalog tests.

**Interfaces:** Implement the five public service signatures in the Spec. FinanceAuthorization holds a fresh per-call summary. Field metadata appears in AuthorizationCatalogItem as optional `finance_resource`, `finance_field`, `finance_action`; preserve existing properties. Field access entries are `read`, `editable`, `exportable`.

- [x] Read the backend/frontend inventories in this plan's ignored workspace and source DTOs. Register all current canonical fields for the nine resources, no guessed application fields. Codes use `iam.fin_<resource>_<field>_<action>` plus `iam.access_finance`; each declared code must be registered exactly once. No edit code for immutable source-only fields.
- [x] Write red tests before implementation:
```python
def test_other_project_amount_is_not_inherited_from_basic_all(granular_actor):
    grant("iam.access_finance", "all")
    grant(field_code("invoice", "invoice_no", "view"), "all")
    grant(field_code("invoice", "amount", "view"), "self")
    assert access("invoice", owner_person_id=other.pk)["amount"]["read"] == "hidden"
    assert access("invoice", owner_person_id=person.pk)["amount"]["read"] == "full"
```
Use real create_ready_actor/grant_operation fixtures. Add module-deny, field-deny, mask/full, validity/role membership, missing owner, inactive/ended/integration actor, tampered actor-superuser flag and dependency tests.
- [x] Implement finite catalog and metadata, mask utility with no raw-value retention, dependencies (e.g. net income+expense), real-actor checks, legacy compatibility only under LEGACY, and no cross-request caches.
- [x] Extend existing authorization preview/save atomically for NEW finance-field exceptions only: same person/effect/window, 1–500 unique scopes, all registered finance-field/gate codes. Existing exception editing and ordinary exceptions remain one scope. Return first id compatibly; test multi-scope preview rollback, save/stale fingerprint, and disallowed mixed ordinary bulk inputs. The UI uses this for deny(view)+deny(mask), not sequential HTTP saves.
- [x] Freeze model Meta + seed definitions in migration; include new codes in old-converter manual-only coverage (never expand old source automatically). Verify `pytest tests/test_finance_field_permissions.py` plus catalog coverage; `manage.py check` and migration drift.
- [x] Write task report and diff review package; leave changes uncommitted per user workflow.

## Task 2: Customers, cash and project settlement boundaries

**Files:** annotation/use_cases/customer_access.py, catalog.py, operations/cash_queries.py, cash_commands.py, cash_business_links.py, cash_link_facts.py, invoice_receipts.py, settlements.py, settlement_access.py, settlement_options.py, invoice_details.py, group_invoices.py, acceptance_billing.py, billing_finance_scope.py, invoice_todo_projection.py; annotation/{schemas,cash_schemas,settlement_schemas,acceptance_schemas,startup_schemas}.py; annotation/services.py; API entry adapters and new focused projection modules/tests.

**Interfaces:** Consume Task1 public helpers and `FinanceFieldAccess`; return `field_access` on financial rows/detail/overview and projected child rows. Original project summary services keep their DTOs and amount permissions. Extend main/operating capabilities with `finance_access` and action results already accounting for module/required fields.

- [x] Write failing HTTP/service tests: module denied + old cash/customer/invoice permission returns403; customer summary/project settlement still readable; invoice amount hidden in nested allocations/history; hidden customer tax cannot search; forbidden nested edit403 and DB unchanged.
```python
assert client.get(finance_url).status_code == 403
assert client.get(project_summary_url).status_code == 200
before = snapshot(row)
assert client.patch(url, hidden_field_payload).status_code == 403
assert snapshot(row) == before
```
- [x] Keep original row/operation checks. Introduce explicit finance entry wrappers rather than caller-supplied context flags. All finance mutations, candidates, invoice todos and completion actions require gate. Preserve internal calls from project calculation and acceptance.
- [x] Add explicit domain mapping for every response field/nested snapshot in inventory. Only technical IDs/version/envelope survive unknown business fields. Output nullable slots with metadata; don't turn null to0. Propagate canonical grants to aliases and original snapshots. Hide dependent aggregates/links/attachments when content would disclose denied fields.
- [x] Validate actual provided write fields recursively, exclude only fixed protocol keys (idempotency/version/target identifiers). Preserve required business values, forbid hidden-value resets, and keep current unsupported update/void409 semantics for otherwise-authorized actors.
- [x] Cover search, filters/order and cash chart data/drilldown. Existing unowned cash/customer fields use all only; no fabricated company filter.
- [x] Run relevant customer/cash/settlement tests with explicit new finance grants in positive fixtures, keep old-negative cases narrow. Report, scoped review, no commit.

## Task 3: Contracts, approval source data, costs and originals

**Files:** annotation/use_cases/contracts.py, contract_api.py; integration/use_cases/contract_access.py, contract_attachments.py, contract_configuration.py, contract_sync.py, finance_approval_records.py, finance_approval_downloads.py, finance_approval_links.py, finance_payment_targets.py and corresponding DTO/API files; payroll/use_cases/position_cost_access.py, position_cost_maintenance.py, position_cost_commands.py, position_cost_import_files.py, position_costs.py; payroll/schemas.py; files/use-case authorization paths under integration; focused tests.

**Interfaces:** Same field_access contract; extend finance field catalog only where inventory proves missing canonical fields, registering any additions with a new migration (never rewrite applied Task1 migration). Domain calculation/finance-link internal projection uses original data, human response projection uses finance field access.

- [x] Red tests for contract amount/AI/terms/history/source URL, arbitrary approval JSON nested sensitive value, payroll exact hourly value and before/after/import CSV; direct preview/download denied despite old URL; project calculation unchanged.
```python
body = limited_actor_get(detail_url).json()
assert secret_amount not in json.dumps(body)
assert limited_actor_get(raw_file_url).status_code == 403
```
- [x] Contract has 40 canonical source slots; map source Chinese names to stable registry keys, lists and details share grants. Constrain unstructured fields by sensitive dependencies. Unknown source slots never bypass registry.
- [x] Finance approval typed canonical output only. Arbitrary raw fields/value JSON must not pass through; show unavailable projection rather than guessing identities or source-field classification. Full original access requires complete sensitive-content authorization; re-read and config operations retain original independent permissions and module gate.
- [x] Payroll human queries/commands/previews/history/original files require field access; core resolve_position_cost/calculation functions remain unchanged. Import/apply checks all financial input fields; metadata options cannot leak costs.
- [x] Enforce file authorization at actual controlled file reads, not just metadata/UI; protect historical originals and source links, preserve TOS path routing. Add purpose/context separation where files are also legitimately exposed by project summaries.
- [x] Run scoped domain/file tests and report. Do not contact real Feishu/TOS or apply business migrations.

## Task 4: Explicit preservation conversion

**Files:** iam/use_cases/finance_permission_conversion.py, iam/management/commands/refine_finance_field_permissions.py, iam/services.py, audit/services.py, tests/test_finance_field_conversion.py, docs/runbooks/finance-field-permissions.md.

**Interfaces:** `preview_finance_field_permissions(actor)` returns fingerprint/can_apply/blockers/role_changes/source mappings; `apply_finance_field_permissions(actor, fingerprint, reason=...)` is atomic audited/idempotent. Store one-shot receipt under BusinessPermissionCutover.mapping `finance_field_permissions_v1`.

- [x] Write fixtures with role-bound and personal old read/write/file sources, forbidden/expired/future/inactive/historical rows, target collision and changed source. Assert no preview writes; only exact old-access fields copied; module-only does not grant page; no new original-file capability without proven old path.
```python
preview = preview_finance_field_permissions(admin)
assert permissions_snapshot() == before
receipt = apply_finance_field_permissions(admin, preview["fingerprint"], reason="测试")
revoke(receipt["scope_ids"][0])
apply_finance_field_permissions(admin, preview["fingerprint"], reason="重试")
assert revoked_scope.is_active is False
```
- [x] Derive edges from explicit catalog source metadata and current domain prerequisites, not role/person names. Preserve scope/windows/effects/M2M; detect dormant activation and target mismatch. Merge only proven equivalent sources, otherwise block.
- [x] Compare old source access to prospective new page/field access for own/other records and current supported company boundaries, including new module gate and masks. Expose unmapped original/source-widget cases as reviewable blockers instead of broad permission grants.
- [x] Use fresh active real superuser and lifecycle validation, structure lock, revision/fingerprint, bounded transaction and one audit. Keep originals intact, no startup grant hook.
- [x] Test preview/apply/stale/idempotent/source-equivalence, document stopped-window backup/migrate/preview/apply/versioned restart and rollback constraints.

## Task 5: Frontend policy editor and financial views

**Files:** web-admin features/permissions (new FinanceFieldMatrix.tsx plus editor/picker/catalog), app/{navigation,router,breadcrumbs,AppRoutes,AuthenticatedApp}.tsx, features/projects/{BusinessPages,MasterDataPage,CustomerDetail,CustomerSummaryPage}.tsx, features/operations cash components/workbench, settlement components, contracts, finance-approvals, position-costs, shared finance-field helpers; generated client contract from completed backend.

**Interfaces:** generated Capabilities/OperatingCapabilities finance_access and resource field_access; catalog finance_resource/finance_field/finance_action. Missing field access is denied on finance views; legacy server supplies explicit full projection. No raw requests or manually duplicated API types.

- [x] Generate OpenAPI/client from completed backend. Red UI tests for module hidden but project remains, field matrix full/mask/none conversion to codes, no auto-grant of dependencies, field-limited table/form, missing metadata fail-closed, zero distinct from hidden.
- [x] Matrix groups by resource and field; view selector, editable and original-access toggles only when supported. Reuse role/binding/exception preview/save, data scopes, search and source explanation. Explicit deny selected through existing deny exception semantics, read prohibition includes full/mask. No hidden implicit role expansion.
- [x] Gate finance routes/menu/cash workbench/invoice todos and finance actions from project pages. Preserve project views/amounts and customer thin route; update breadcrumb/return aliases without granting full customer access.
- [x] Apply field access to cells, tooltips, copyable values, charts, sorting/filter options, modal initialValues and request bodies, nested history and attachments. Hide unusable mandatory action forms; submit only authorized edited fields, never hidden defaults. Read-only source controls remain read-only.
- [x] Run related Vitest, ESLint/typecheck/build once integrated. Real isolated browser scenarios: finance denied/project accessible; two viewers see different invoice fields; masked identifier absent raw; permitted edit preserves hidden fields; direct original denied. Capture screenshots/request evidence using synthetic data only.

## Task 6: Integration and whole-change verification

**Files:** generated contracts/client, affected catalog/fixture tests, docs/runbooks/finance-field-permissions.md, this plan's verification ledger. README remains separate.

- [x] Ensure all inventory endpoints classify as finance gate, project-retained, or trusted internal; maintain coverage table including every file endpoint and arbitrary JSON projection.
- [x] Run backend Ruff, targeted Pytest regressions/security matrices, Django check, migration drift; frontend ESLint/TypeScript/Vitest/build; contracts:check and verify:static. No unrelated whole-repo repeat runs.
- [x] Check query counts for batched field decisions on 1 vs20 rows; financial responses do not execute one IAM resolution per field/record. Check allowed full fields preserve pre-change values/calculation.
- [x] Independent final review for spec and security gaps; fix concrete findings, rerun only affected checks. Record exact evidence and any unavoidable external validation limits.
- [x] Deliver development result plus migration/runbook instructions, no production writes or service restarts, no commit/merge/push until user asks.
