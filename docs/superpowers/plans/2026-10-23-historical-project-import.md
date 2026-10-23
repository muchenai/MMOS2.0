# Historical Project Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 可预览、明确选择 PM 并安全导入保留源编号的历史项目，主库可见可维护。
**Architecture:** annotation 内来源标记及独立导入用例，签名预览与事务幂等确认；复用现有 React 表格和人员选择。旧 legacy 规则、正常立项流程保持不变。
**Tech Stack:** Python 3.13 / Django 5.2 / Ninja / PostgreSQL 18；React19 / TypeScript / Ant Design6，无新增依赖。
**Spec:** docs/superpowers/specs/2026-10-23-historical-project-import.md

## Global Constraints
- 保留源编号；本批客户默认字节，初始状态固定 OPERATING。
- PM 必须明确选择有效人员 ID；未映射只保留预览，不按姓名自动绑定、不赋权。
- 不伪造需求、申请、试标、报价、日期或财务金额；不放开旧 legacy 过滤。
- 源数据仅限项目候选，不写工资正文，不把真实私有清单提交 Git。
- 不部署、不推送、不改业务库；所有DB测试使用127.0.0.1:55475的专用PG18。
- 按已确认设计执行，不再重复需求确认；前后端同名契约以 Spec 为准。

### Task 1: 后端导入模型与安全服务
**Files:** models/projects.py, models/historical_imports.py, models/__init__.py, 新增迁移, historical_import_schemas.py, use_cases/historical_imports.py, services.py, api.py, audit/services.py, tests/test_historical_project_import.py。
**Interfaces:** 产生 Spec 三个路由及DTO；Project.project_origin、historical_import_metadata；Batch模型。为现有 ProjectOut 增加可选默认字段 project_origin=NATIVE、historical_import_metadata={}（兼容旧夹具）。
- [x] 写 RED 测试，通过真实 API 验证无权限拒绝、预览不写库与确认保留原编号且不造申请。
```python
assert Project.objects.filter(project_code="HISTORY-001").count() == 0
assert preview["confirmation_token"]
assert confirmed["created_count"] == 1
assert project.requirement_id is None
assert not ProjectInitiationRequest.objects.filter(project=project).exists()
```
- [x] 运行 `uv run pytest tests/test_historical_project_import.py -q`，记录RED原因。
- [x] 实现完整范围，确认重查采用客户/PM稳定锁序并使用savepoint捕获唯一冲突，不吞业务错误。
```python
with transaction.atomic():
    require_pmo_initiator(actor)
    # 验签、幂等重放、锁定资格、完整复核后再创建，任何异常整单回滚。
```
- [x] 增加并运行跨账号/失权/失效PM/过期/篡改/重放冲突/重名/并发/审计回滚测试。
- [x] 定向 Ruff、测试、check、迁移漂移；报告完整TDD证据，不提交其他任务文件。

### Task 2: 项目查询与生命周期兼容
**Files:** use_cases/access.py, projects.py, preflight.py, quotation_queries.py, tests/test_historical_project_projection.py；前端 projectStages.ts及其测试、ProjectHistory.tsx、detail/ProjectDetailOverview.tsx（由任务3协调前端）。
**Interfaces:** 消费 project_origin/HISTORICAL_IMPORT，返回无申请application=None及来源投影。PM保持非空。
- [x] 用合法 historical Project fixture 编写并运行RED：详情/历史不崩溃、本人范围及非本人拒绝、编辑保留来源、预检无假缺需求。
```python
assert services.project_history(actor, project.pk)["application"] is None
assert services.get_project(actor, project.pk)["requirement_name"] == ""
```
- [x] 修复真实空关联，不用假申请/试标；遵循现有权限，不仅前端隐藏按钮。
- [x] 在完整迁移下运行新测试及已有project-status/preflight/read-authority用例。

### Task 3: 导入预览与主库页面
**Files:** 新建 HistoricalProjectImport.tsx、historicalImportFile.ts及测试、api.ts、ProjectList.tsx/实际列表入口、app路由/面包屑；项目来源与阶段展示组件。
**Interfaces:** 消费 Spec 三端点及生成DTO；复用PmoPmSelect和客户选择器。
- [x] 编写RED：无权限无入口；139条跨页可选；未选择PM无法确认；文件载入/映射变更使token失效。
```tsx
expect(screen.queryByRole("button", { name: "确认导入" })).toBeDisabled();
await user.click(screen.getByRole("button", { name: "预检" }));
```
- [x] 实现固定JSON读取、完整分页、客户/PM明确选择、逐行问题、确认对话框、幂等重试与成功链接；不使用真实清单测试。
- [x] 来源详情/历史页和阶段显示无历史资料；原生流程显示保持原有含义。
- [x] 运行定向Vitest、ESLint和tsc；报告RED/GREEN及范围。

### Task 4: 集成、私有候选文件与回归
**Files:** OpenAPI生成、api-client生成、tests/e2e/project-specs/historical-project-import.spec.ts、docs/runbooks/historical-project-import.md；私有目录生成清单JSON（不提交）。
**Interfaces:** 以服务端生成契约为唯一请求类型来源；严格JSON文件仅安全项目信息与hold_reason。
- [x] 从已核验私有诊断数据导出154条完整候选，不抹去15条暂缓原因，PM全部空。
- [x] `pnpm api-client:generate`；运行 `pnpm verify:static`、前端typecheck/build、定向Pytest/Vitest。
- [x] 隔离E2E验证实际接口导入和主库详情/修改，拒绝普通PM；重放及阶段无假记录。
- [x] 独立审查安全性与规范后修复，交付修改清单、通过证据、剩余源表问题；不称为全系统CI通过。
