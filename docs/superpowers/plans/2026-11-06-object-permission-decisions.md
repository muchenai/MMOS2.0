# 批次 3：共享只读决策基础

> **For agentic workers:** Use subagent-driven-development. Failing tests before implementation, independent review, isolated backend gate. No feature commits, pushes, deployment or service changes.

**Goal:** 把现有立项审核、报价资格、成本字段权限提取成可复用结构化只读决策；不在本步创建诊断 API/页面。
**Architecture:** annotation 内部决策函数承接已有判断，原布尔接口/能力投影/执行入口适配同一决策。IAM/approval/payroll 仍通过各自 services 提供资格，不另建授权引擎。
**Tech Stack:** Python3.13/Django5.2/PostgreSQL18/Pytest。
**Spec:** docs/superpowers/reports/2026-11-06-object-permission-diagnosis-audit.md 与总体设计§8。

## Global Constraints

- 当前基线 a112303b。前一轮所有前端及文档未提交改动保留。
- 不改变业务允许集合、候选池、自审、模式切换、签单独立规则和金额脱敏；不自动授予权限。
- 真实写入仍在原事务/锁内重新判断；不把诊断结果作为凭证。不以写后回滚模拟只读。
- 本步只读决策表示操作资格/字段能力。表单校验、锁内版本/幂等以及尚未提取的建项校验明确标记为提交时检查，不能承诺一定成功。
- 原API结果与异常状态不变，不新增接口或Migration，不输出金额、签单/利润材料正文、个人敏感资料。
- 不新增跨模块 use_cases 导入；不调用全量成本计算/外部服务判断权限。
- 保持列表请求内批量授权上下文复用，不新增每行重新读取整套授权。
- 所有DB测试经现有隔离门禁；不能直接使用普通默认数据库/Redis运行pytest。必要时建立干净临时验证快照，保留源文件hash；临时快照提交不进入当前分支。

## Shared result contract

`modules.annotation.decisions.ActionDecision` 为冻结 dataclass，字段：`allowed: bool`、`reason_codes: tuple[str, ...] = ()`、`pending_checks: tuple[str, ...] = ()`。只承载稳定码，不含Model/User/金额。允许也可有 pending_checks；未检查不得伪装允许。无动态表达式执行、无通用规则注册器。

## Task 1: 立项审核资格决策

Files: annotation/decisions.py（公共小类型）、use_cases/applications.py 及必要的新 application_decisions.py；新 tests/test_application_decisions.py。

- [x] RED：复用现有 routing/approval fixture，覆盖通过/退回独立权限、self/assigned、禁止、自审、冻结候选身份失效；结构化结果与原真实审核资格一致。
- [x] 将 application_review_allowed 内实际资格判断迁入/改为 application_review_decision；旧函数只适配 `.allowed`。原普通/子项目执行调用及按钮投影自动共享该判断，不新增拒绝路径或改变原业务校验次序。
- [x] 提供明确拒绝码（自审、候选/资格、操作/范围、历史复合报价）；无法细分来源时不得猜测“过期”。保留已有 authorization 快照优化。
- [x] allowed 结果标明资格之外的申请/任务状态、版本、请求内容/建项前校验仍由原执行层负责。验证诊断无业务/审批写入。
- [x] 定向回归和独立审查。

## Task 2: 报价操作资格与来源决策

Files: use_cases/quotation_queries.py、quotations.py（仅需接入的校验）、新 quotation_decisions.py 及 tests/test_quotation_decisions.py。

- [x] RED：普通/旧子项目/新子项目、新流程独立职责、当前范围禁止、草稿及新建资格、成功试标来源、旧策略REQUIRED与bypass、签单PENDING不阻断。
- [x] 将已有范围/新流程职责及来源资格抽成共享决策，原 quotation_project 写权限、quote_capabilities 和 require_eligible 使用同一规则。避免建立与实际提交并行的第二套判断。
- [x] 保留旧 eligibility 的 `(bool, Chinese reason)` 兼容接口/原409文案；结构化稳定码与其源自同一规则。明确输入、来源版本、价格/附件、候选活性、版本和幂等仍需执行层核验。
- [x] 不把 `can_submit_directly` 当成总权限；禁止绕过项目及报价可见性，也不新增整套授权的逐行查询。
- [x] 定向回归和独立审查。

## Task 3: 成本可见性决策

Files: use_cases/operations/project_costs.py、amount_access.py/amount_projection.py（必要时）、新 cost_visibility.py 及 tests/test_cost_visibility_decisions.py。

- [x] RED：读页面/成本/产值/利润/利润率/人员明细独立，跨项目禁止，普通读者/有效超管，缺数据不等于无权限。
- [x] 将现有 amount_permissions 与 can_manage_position_costs 组合为只读结构化可见性；project_cost_profit 实际结果和 can_view_details 使用同一结果。页面读取继续原 project_for_actor + require_project，异常状态保持不变。
- [x] 不读取/计算金额来判断权限；结果仅含允许标记/稳定码，保持行数据与金额脱敏一致。
- [x] 定向回归和独立审查。

## Task 4: 统一验证与交付

- [x] 冻结后端源文件，建立隔离验证快照，逐文件hash一致；既有 test-backend gate 执行三组新增测试及相关旧回归。
- [x] 执行 Ruff、pytest、Django check、makemigrations --check --dry-run 与 pnpm verify:static；新增60项及分方向回归通过，联合门禁及原基线三项失败如实记录，不称全量CI通过。
- [x] 独立代码/规格审查，记录未提取的执行层边界和下一步API工作；未提交、不部署。

交付与完整验证边界见 ../reports/2026-11-06-object-permission-decisions.md。功能分支未提交；API/页面未实现。
