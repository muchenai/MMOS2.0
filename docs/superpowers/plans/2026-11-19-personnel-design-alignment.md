# 人员调配页面局部对齐计划

> 执行采用 subagent-driven-development；用户已确认上一轮对照结论及局部对齐方案。保留当前未提交工作，不提交、推送或部署。

**目标：**恢复参考设计的信息层级与操作可发现性，保留正式应用外壳、真实权限和既有业务规则。

**基线：**参考 ca6b13fadf31aa974806b8b006406c2ef200ae5b；本轮修改前工作区快照为临时目录 mmos-scheduling-implementation/before-design-alignment。截图见 .superpowers/sdd/design-comparison-20261119。

## 已批准设计

- 调休列表直接展示原开始日期、实际或计划恢复日、调休日数（不含恢复日）、前任 PM 与接收安排；计划与实际明确区分。未确认信息显示待核实，不从当前负责人倒推历史。
- 申请列表合并人员、工号及申请类型，之后显示原 PM → 用人 PM、项目/时段、状态、操作。
- 项目栏显示当前身份语境、项目编号、拖入提示；在项人员提供“已发布可用计划”快捷筛选，复用 status=PUBLISHED，不改变权限。
- 筛选控件带可见标题，独立浅底分组；日期标签随视图明确用途。能力、学历、专业继续来源待接入。
- 批量动作在可办理身份中始终可见，无选择或选中人员不符合动作时禁用；仍采用服务端 actions，不创造权限。
- 人员行提供明确拖动手柄，共用现有选择、目标校验与日期表单；取消不提交。验证已选组与未选单人的行为。
- 不重写全局导航，不增加身份切换，不更换详情抽屉，不拆分通知页，不改变状态机或工时事实。

## 1. 只读投影与契约

文件：annotation/use_cases/scheduling_workspace.py、scheduling_schemas.py、tests/test_scheduling_workspace.py、contracts/openapi/schema.json、packages/api-client/src/generated/schema.d.ts。

- [x] 先补 HTTP 用例：已恢复、未来恢复、未提取、同日零日、历史更正及不可见接收项目，不把未知当零。
- [x] 从 Project.project_code、LEAVE.restored_on、关联 EXTRACT 与现有有效更正依据投影；新增字段保持可空可选，避免破坏旧调用。
- [x] 运行隔离容器 pytest、Ruff、Django check、迁移漂移；pnpm api-client:generate。
- [x] 独立审查只读边界、权限、期间计算与契约兼容。

## 2. 页面局部对齐

文件：features/personnel-scheduling/PersonnelLists.tsx、SchedulingRequests.tsx、InternRestRecords.tsx、personnel-scheduling.css 及对应 Vitest。

- [x] 先写组件回归：申请列顺序、调休计划/实际与零日、项目编号与发布快捷筛选、批量动作禁用/启用、拖动预填及取消零提交。
- [x] 接入第一步生成的类型，保留跨页选择与筛选变化清空机制；只新增直接服务本轮范围的小组件。
- [x] 运行关联 Vitest、TypeScript、ESLint、build:web，并审查增量。

## 3. 浏览器与交付

- [x] 仅用 ChatGPT 内置浏览器；对照 1440 和 805 宽度，核对筛选、批量按钮、申请列、调休信息和拖放。
- [x] 原生拖放若失败，先查明事件链原因再最小修复，不将组件模拟事件等同浏览器验收。
- [x] 执行 pnpm verify:static、契约独立一致性检查；保存实际截图，更新原验收手册相关条目。
- [x] 最终增量审查，无新增业务决定则持续完成，不重复请求批准。
