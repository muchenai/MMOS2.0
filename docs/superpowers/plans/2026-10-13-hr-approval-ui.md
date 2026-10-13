# 人事前端与审批展示实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让人事人员可以查询收到的飞书审批及真实人事异动，统一最新前端入口。

**Architecture:** integration 管接入与只读审批投影，hr 管人员和异动查询，iam 管授权。页面不触发人事处理；生成 OpenAPI 客户端后前端消费契约。

**Tech Stack:** Django 5.2、Ninja、PostgreSQL 18、Celery、React 19、TypeScript、Ant Design。

**Spec:** `docs/superpowers/specs/2026-10-13-hr-approval-ui-design.md`

## Global Constraints

- 不修改真实人员、权限、审批定义/实例；不启用审批业务处理或真实回写，不释放 OBSERVED。
- 后台身份绑定、SSO、账号开通和已应用历史迁移保留。
- 数据范围在搜索、统计、分页前实施，不能仅隐藏按钮；其他租户/应用、未知人员及旧 JSON 默认不披露。
- 飞书状态与 ERP 执行状态分列；展示投影不能成为 HR 业务证据。
- 请求使用生成客户端；视觉继承 MMOS 现有主题，不新增刷新按钮。
- 本地原库迁移与部署需单独确认；开发验证只使用隔离测试数据库。

### Task 1: 后端安全读取与契约

**Files:** integration 下新增 `dto/approval_display.py`、`use_cases/approval_display.py`、`approval_display_api.py`；按需新增 `models/approval_display.py` 和新增 migration；hr 新增 `use_cases/personnel_queries.py`，通过各自 services/api 注册；修改 iam `permission_catalog.py` 接入已有 `integration.view_approval_events`；新增 `tests/test_hr_display.py`；更新 contracts 和 api-client。

**Interfaces:** 输出人事审批分页和详情、人员详情、人事异动分页和详情。精确路径与 DTO 在测试中固定，前端从本任务生成契约消费，不猜类型。

- [ ] 写 RED API 测试：仅观察审批可读但无 HR 写，重复事件聚合；部门范围不能读未匹配或他人事件；计数不泄露；无授权/旧模式拒绝审批查询；其他应用租户拒绝；人物姓名不用于绑定；HR 按既有人员/任职历史数据范围。

```python
response = roster.client.get('/api/v1/integrations/feishu/approvals')
assert response.status_code == 200
assert response.json()['count'] == 1
assert response.json()['items'][0]['erp_status'] == 'OBSERVED'
assert not PersonnelChange.objects.exists()
```

- [ ] 在隔离 PG18 跑测试看到 404/预期功能缺失失败，实施最小查询。
- [ ] 只读展示元数据使用独立投影（编号、类型、明确人员映射、生效日期和安全目标摘要）。若新增持久化模型，新增 migration，绝不使用 ApprovalEvidence。可用有界 Celery 定时/命令补充已接收实例，不挂在 SDK ACK 通路；只读外部适配必须当前 app/tenant/config 精确校验，有限重试并记录固定安全失败码。不得返回 Token、完整表单、离职原因等敏感正文。
- [ ] 保留不变的原始回执；聚合用 event_version 及 id 排序，非到达先后；元数据缺失时显示详情未读取，HR 结果只有存在真实异动才显示。
- [ ] HR 的人事异动前后摘要只读结构化现有记录，旧 JSON 不当作事实；人员详情复用人员主库资格校验与公开查询，不改用户绑定。
- [ ] Ruff、Django check、迁移漂移及针对性测试；运行 `pnpm api-client:generate`，报告新增精确 endpoints/DTO 和测试证据，提交仅本任务文件。

### Task 2: 人事页面、导航及旧入口清理

**Files:** 新建 `apps/web-admin/src/features/hr/` 各查询页面与 `api.ts`、测试；修改 app 导航/路由、BusinessPages、人员主库；整理 organization-sync 页签；删除 PersonLinksPage 和仅页面使用封装；保留后端 API 及绑定模型。

**Interfaces:** 消费 Task 1 生成 endpoints/DTO。路径为 `/people/{id}`、`/hr-approvals`、`/hr-approvals/{id}`、`/personnel-changes`、`/personnel-changes/{id}`，同步仍 `/directory-sync`。

- [ ] 写 RED 测试：有权限出现四个人事入口，身份关联不出现且旧路由不渲染操作页面；仅观察与待审批并列，未匹配不猜人；点击整行和键盘能进入详情；人员详情含历史/关联记录；403 撤销旧数据；同步三个页签共享原组件不混合授权。

```tsx
expect(screen.getByRole('columnheader', {name:'飞书审批状态'})).toBeInTheDocument();
expect(screen.getByRole('columnheader', {name:'ERP同步状态'})).toBeInTheDocument();
expect(screen.getByText('仅观察')).toBeInTheDocument();
```

- [ ] 逐项实现，复用 @mmos/ui EntityListPage、ObjectDetailPage、clickableRow、ResourceState、EnumTag、原权限与 session 请求。不引入新运行时依赖、大量 any 或手写重复请求类型。
- [ ] 人员基础编辑/启停和任职影响预览保留且服从原权限，历史按钮不默认扩大为全量权限。
- [ ] 审批页有权限内统计和筛选，详情含元数据缺失/失败/仅观察提示；无同意审批、释放、手动刷新。同步目录、账号开通、映射拆页签并保留独立确认。
- [ ] ESLint、typecheck、完整 Vitest、build，修复与本任务相关回归；报告测试证据与提交。

### Task 3: 联通验收与最终交付

**Files:** `tests/e2e/hr-display.spec.ts` 或按仓库实际结构补充独立安全 smoke；`docs/runbooks/hr-management.md`。

- [ ] 真实后端隔离 PG18 配置已授权合成人员/事件，不操作正式人员；Playwright 验证列表→详情、身份入口消失、仅观察状态以及跨范围直接请求拒绝。
- [ ] 复核完整 diff、契约一致、迁移不漂移、身份及仅观察测试；报告真实飞书读取与 synthetic 联通的区别。
- [ ] 不默认推送/合并或升级原库；交付分支和后续本地部署需求，所有步骤结果写运行手册。
