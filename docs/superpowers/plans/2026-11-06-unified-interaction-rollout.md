# 批次 2：验收与 HR 交互推广

> **For agentic workers:** Use subagent-driven-development; implement with failing behavioral tests, independent review, then final verification. No automatic commits/deployments.

**Goal:** 将已验收的交互规范推广到验收管理及转正、调岗、离职三页。
**Architecture:** 复用现有账号隔离内存 Provider、名称组件、行操作、ResourceState、原因字数配置；不变更 API、审批规则、权限或后台任务。
**Tech Stack:** React19/TypeScript/AntDesign，Vitest/Playwright。
**Spec:** docs/superpowers/specs/2026-11-06-admin-high-priority-design.md §7。

## Global Constraints

- 当前基线 a112303b；局域网 main 不变，不重启服务，不读取真实 HR 内容。
- 不改变业务授权和业务流转；不引入飞书真实事件或业务写操作。
- 筛选只存当前账号 Provider 内存，不存个人资料、业务记录或持久化原始搜索词。
- 所有独立控件与文字选择不能触发行操作；整行 Enter 可用；多个业务入口保持原语义。
- 详情主操作及次要操作仅按已有业务能力展示；不为凑规范增加操作。
- 403 清除已显示数据与弹窗，防止自动重试；请求和动作复用既有代际/锁机制。
- 不自动提交本轮推广；此前提交完成与本轮未提交改动分开报告。

## Task 1: HR 三页及有限筛选容器

Files: shared/navigation/pilotNavigation.ts、其测试；features/hr/ApprovalListPage.tsx、ApprovalSectionPage.tsx、ApprovalDetailPage.tsx 及 HR 测试。

- [x] 补失败测试：三页分别搜索/状态/日期/分页，进入详情后返回真实卸载恢复；切换类型不得串筛选；切换账号清空；人员详情内嵌列表不得污染顶层三页。
- [x] 为 Provider 增加固定槽 `acceptances`（search、projectId?、status?:AcceptanceStatus、stage:ALL/REVIEW/CHANGES/ACCEPTED、page）、三个 HR 固定槽。不得按 personId 或记录 ID 建无限缓存。
- [x] 三页控件恢复显示和 API 参数一致；保留服务端分页、聚合和按类型请求，不增加昂贵详情读取。
- [x] 长审批号/姓名/执行说明不挤列，支持完整文本及触屏详情；合理列宽、固定表格布局与内部横向滚动。无需将 HR 字段错误命名为项目名称。
- [x] 复用整行/Enter、ResourceState；验证403清空、无重复重试与返回路径。定向测试和审查通过。

## Task 2: 验收管理推广

Files: features/settlement/AcceptancePage.tsx、AcceptanceActions.tsx、AcceptanceReview.tsx、必要的验收原因输入与对应测试。

- [x] 失败测试：长名全文/复制不触发行跳转、行内按钮不重复打开、列表真实卸载返回保留搜索/项目/状态/页码，403关闭抽屉/编辑资料。
- [x] 复用 `usePilotFilters("acceptances")`，控件恢复显示；名称用 ProjectNameCell。验收主入口沿用现有详情/抽屉，项目链接保持独立语义，不擅自改变业务流程。
- [x] 表格列宽约束和窄屏内部滚动；如多个汇总入口，不强加整行跳转。
- [x] 验收原因复用 reasonTextAreaProps，最大1000码点/实时计数。保留既有确认、权限和动作锁。
- [x] 定向测试及独立审查通过。

## Task 3: 联合验收

- [x] 新增合成 HTTP Playwright：四页桌面/窄屏、长文本/行内操作/键盘、筛选返回及权限失效；所有未配置API及外部请求拒绝。
- [x] 执行 ESLint、TypeScript、相关 Vitest、verify:static、build:web。旧测试失败区分实际回归与历史夹具问题，不伪称全量CI通过。
- [x] 汇总变更与验证报告，独立最终审查，保留未提交状态。

实施与验收记录：../reports/2026-11-06-unified-interaction-rollout.md。本次推广保持未提交。
