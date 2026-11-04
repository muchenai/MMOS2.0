# Position Cost Maintenance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking. Subagents are optional only with explicit user choice.

**Goal:** 接入真实职位，提供持续与单月调整、季度批量维护、逻辑删除及精准内部成本重算。

**Architecture:** payroll 拥有成本时间线；organization.Position 是职位主数据；hr 提供内部人员职位只读投影；annotation 负责经营影响定位及重算。跨模块写操作只能调用 services。

**Tech Stack:** Python 3.13、Django 5.2、Ninja、PostgreSQL 18、Redis、Celery；React 19、TypeScript、Vite、Ant Design。

**Spec:** D:/work/agent_knowledge/output/2026-11-03-position-cost-maintenance-design.md（用户已确认）。

## Global Constraints

- 基线 f17af8adbdaa904bf43bd4234d978de5db9324af；独立工作区，不修改运行 main 或业务库。
- 历史版本延续；明确空值阻断旧值；零是有效金额。小时成本日成本除 8，全精度计算。
- 单月调整恢复操作前下月适用值，下月已有标准不覆盖。缺失恢复不得填零。
- 保留现有人工周报字段与审批状态。不改变外部费用、票款、原始产出。
- 不重写已应用迁移；不读取或改写历史 JSON 成本骨架。
- 只运行隔离测试库；无凭据写入文档、日志或 fixtures。新 API 必须生成契约与 API Client。

## Files and interfaces

现有需修改：
- `apps/erp-server/src/modules/payroll/{models.py,schemas.py,api.py,services.py}`
- `apps/erp-server/src/modules/payroll/use_cases/{position_costs.py,position_cost_maintenance.py}`
- `apps/erp-server/src/modules/hr/services.py` 及现有 `operating_position_projection` 实现。
- `apps/erp-server/src/modules/annotation/use_cases/operations/{sources.py,source_reads.py,recalculation.py}`
- `apps/erp-server/src/modules/annotation/services.py`
- `apps/erp-server/src/modules/iam/permission_catalog.py` 及现有权限能力投影。
- `apps/web-admin/src/features/position-costs/{PositionCostsPage.tsx,api.ts,PositionCostsPage.test.tsx}`

新增职责文件：
- `payroll/use_cases/position_cost_timeline.py`：纯时间线计算，不访问 ORM。
- `payroll/use_cases/position_cost_commands.py`：权限、事务、版本、批量幂等和审计。
- `payroll/use_cases/position_cost_mapping.py`：唯一精确映射预检及应用。
- `annotation/use_cases/operations/position_cost_impact.py`：按职位与日期定位项目周。
- `payroll/tests/test_position_cost_timeline.py`、`test_position_cost_commands.py`、`test_position_cost_mapping.py`。
- `annotation/tests/test_position_cost_impact.py`。
- 前端拆分 `PositionCostBatchEditor.tsx`、`PositionCostImpactPreview.tsx`，不继续扩大主页面。

原计划公共契约（具体实现以代码和生成契约为准）：
- `plan_cost_change(before: dict[date, Decimal | None], *, month: date, value: Decimal | None, mode: Literal['FORWARD','MONTH_ONLY']) -> dict[date, Decimal | None]`。
- `changed_cost_intervals(before, after) -> list[tuple[date, date | None]]`：左闭右开，上界 None 表示持续生效。
- `preview_position_cost_batch(actor, commands) -> dict`：返回规范化操作、职位版本、差异区间与摘要。
- `apply_position_cost_batch(actor, commands, *, preview_digest, idempotency_key) -> dict`。
- `annotation.services.invalidate_position_cost_sources(*, position_id, intervals, change_id) -> dict`：只在 payroll 成功事务中调用，任务提交在 on_commit 后。

## Task 1: 纯时间线与恢复边界

- [x] 在 `test_position_cost_timeline.py` 先添加下列失败案例：

```python
from datetime import date
from decimal import Decimal
from modules.payroll.use_cases.position_cost_timeline import plan_cost_change

def test_month_only_restores_previous_value():
    before = {date(2026, 7, 1): Decimal('100'), date(2026, 12, 1): Decimal('200')}
    after = plan_cost_change(before, month=date(2026, 10, 1), value=Decimal('150'), mode='MONTH_ONLY')
    assert after[date(2026, 11, 1)] == Decimal('100')
    assert after[date(2026, 12, 1)] == Decimal('200')
    assert before == {date(2026, 7, 1): Decimal('100'), date(2026, 12, 1): Decimal('200')}
```

- [x] 同文件增加空时间线恢复 None、下月显式值保留、十二月跨年、FORWARD 不创建恢复点、负金额拒绝、非月首拒绝、未知 mode 拒绝。
- [x] 使用无数据库的隔离 pytest 配置确认时间线测试红灯；实际命令使用 Python 虚拟环境，不是原计划中的 `pnpm test:backend`。
- [x] 实现纯函数：先计算修改前 next_month 的适用值；复制原字典；设置 month；仅 MONTH_ONLY 且 next_month 不存在时设置恢复值。验证日期、金额、mode；禁止修改入参。
- [x] 实现区间差分：并集全部边界点，比较每段的有效值与缺失状态，合并相邻相同差异；无金额变化不请求重算。
- [x] 重跑该文件通过后记录结果；不宣称数据库或前端完成。

## Task 2: 职位关联、迁移与读取链

- [x] 增加迁移测试：同名跨公司不自动关联；唯一精确名称可映射；职位改名后按 ID 取价；历史空值版本保持语义。
- [x] 扩展 PositionCostVersion：可空的 organization.Position PROTECT 外键、行版本、逻辑删除时间、操作来源与恢复来源引用；新增审计操作/职位时间线版本记录。模型仍在 models.py，禁止同名包。
- [x] 新增迁移，不修改历史；有效已映射记录按职位月份唯一；未映射记录保留旧身份约束防止重复导入。核对现有迁移叶节点后由 makemigrations 生成实际文件编号。
- [x] 实现映射预检命令，输出 counts 和 row IDs，不输出个人工资资料。apply 重新检查快照摘要；有歧义不推测公司。
- [x] HR 只读投影同时返回 position_id 和历史展示名；修改 sources.py 和 source_reads.py 缓存键为职位 ID + 月份。未映射标准进入明确异常路径，禁止静默归零。
- [x] 测试映射前后数值等价；读取旧名称只用于显式迁移过渡，不长期保留猜测兜底。

## Task 3: 批量事务、权限及 API

- [x] 写失败测试覆盖两种模式、恢复行原子性、职位组回滚、其他职位独立成功、幂等重复、陈旧预览 409、重新授权校验、逻辑删除回退、零金额。
- [x] 注册独立权限：查看完整标准、新增、修改、删除、导入、重算重试；受限当月只读由独立服务过滤字段。已有超级管理员能力保持，不自动扩大 PM/PMO 管理权限。
- [x] 新增预览/应用服务；固定顺序锁职位时间线。校验每组版本及摘要，按职位组事务落库，记录每行差异和操作人。重放幂等前仍检查当前权限与请求摘要。
- [x] 批量季度输入先展开三个月，重复键显式跳过或修改。禁止单职位组内矛盾操作。删除只影响选中记录，关联恢复行不得隐式连带删除。
- [x] 新增 `position-costs/options`、`position-costs/batch/preview`、`position-costs/batch/apply`、`position-costs/changes` 和受限当月查询路由；DTO 限制条数、日期和金额，拒绝额外字段。
- [x] 更新 CSV 导入为同一校验/命令路径；每条必须解析到真实职位，禁止绕过版本保护与精准重算。
- [x] 用上述 commands/mapping 测试及现有岗位成本 API 测试验证；生成 OpenAPI 与客户端。

## Task 4: 精准重算及恢复

- [x] 写影响测试：改变职位 A 不使职位 B 的独立项目失效；重叠业务周只投递一次；未来无数据区间不虚构报表；补录历史后取新标准。
- [x] 通过 HR 公开只读投影确定职位归属，annotation 查询内部有效来源，按每条事实日期判断区间；不要只查当月或只取一个现任姓名。
- [x] 对命中 project/week 使用现有 desired_version 失效与调度逻辑，保留计算结果但标记过期；补齐未提交自动预览和经营待办失效通知。
- [x] 测试旧任务返回 STALE、分发失败仍有持久化待处理状态、重试不重复扣成本、人工补贴/额外费用和周报审批状态不变。
- [x] 返回各变更关联的重算状态；重试仅操作失败/待处理项，不通过客户端传任意项目范围。

## Task 5: 前端及最终检查

- [x] 先写 Vitest：职位选择、季度三行、两种操作标签、差异预览、恢复行提示、409 要求重新预览、按项结果、401/403 清理。
- [x] 实现适用标准/月度维护/变更记录；使用生成客户端。当前适用标准展示来源月份及“沿用”，批量浮层按职位月份编辑，确认前显示影响范围。
- [x] 运行 `pnpm --filter @mmos/web-admin test -- src/features/position-costs`、`pnpm typecheck`、`pnpm verify:static`、`pnpm build:web`。
- [ ] 隔离库执行相关后端测试、Django check、迁移漂移检查；迁移演练确认原金额与原表保留。所有 Django 命令显式指向测试环境，禁止加载业务 .env。
- [ ] Playwright 覆盖正常身份两种调整、查询、删除预览及无权限 API 的全部组合；已完成隔离浏览器成本 4 项并保存截图，不能据此断言该整项全部覆盖。
- [ ] 检查 diff 只含本功能，按用户提交授权办理提交/合并；业务迁移与服务发布单独报告，不自动执行。

## 执行状态与验证（2026-11-03）

任务 1–5 的代码、契约和隔离测试已实施；上方未勾选的混合交付项仍包含未完成的发布动作，不能视为全项完成。相关后端组合测试 576 项通过，Django check 与迁移漂移检查通过；另有 API 11 项、前端 95 项通过（后续合同 403 时序修复后另跑合同相关 57 项）。隔离浏览器测试成本 4 项、合同 1 项通过并留存截图。这些结果不是全仓测试或真实业务验收；本次最终修复另有针对性回归验证。

未执行真实业务库迁移、角色授权、真实来源访问或同步、服务发布、提交及远端 CI。上线前须核对职位映射异常、备份并完整迁移、配置权限及核实重算。
