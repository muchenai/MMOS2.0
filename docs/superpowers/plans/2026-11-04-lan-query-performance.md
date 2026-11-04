# LAN Query Performance Implementation Plan

Goal: reduce measured LAN query latency and repeated SQL while preserving exact authorization, latest approval semantics, financial calculation and data freshness.
Architecture: request-local explicit authorization and read contexts, batched query projections, consolidated dashboard read endpoint. No cross-request authorization cache. Target measured baseline8596db7.
Tech Stack: existing Django5.2/Python3.13/PostgreSQL18/React19/Ant Design.
Spec: user requested a repair plan and implementation for the five measured bottlenecks; baseline evidence scratch/lan-performance-findings-20261104.md.

## Global constraints
- Preserve tenant/config/authority boundaries and explicit denies in legacy/granular modes. No user-global cache.
- Preserve exact latest-instance selection, pagination, filters, current and historical snapshots, calculated money and dates.
- Use new migration only if supported by EXPLAIN evidence. No changes to applied migrations.
- New API contracts generated centrally by root. Existing clients remain compatible.
- Read-only real DB profiling only, business writes forbidden during benchmarks. Tests use isolated Docker PostgreSQL25100/Redis25101, distinct db names.
- Live runtime remains original operating-todo-owner workspace until verification and authorized release.

## Tasks
- [x] HR approval optimization. Own integration/use_cases/approval_display.py and read helper(s), focused tests; optional new migration after coordination. Verify fixture with many historical events and latest statuses, name/boundary filters, count/detail agreement; compare response equality and real read-only EXPLAIN.
- [x] Trial and position-cost batching. Own annotation/use_cases/trials.py,trial_output.py and payroll current summary service. Query counts near constant at1/5/20 records, preserve operator eligibility/internal roles and cost-month rules. Existing public APIs unchanged.
- [x] Dashboard consolidation. Own annotation operations dashboard reader/API/schema plus web operating dashboard/client/tests. Reuse one per-request data context for four outputs, preserve per-panel semantics and explicit authority/filters, one poll cycle. No long-lived cache. Root registers exports/generates client as needed.
- [x] Todo counts (root). approval/use_cases/todos.py and annotation count services pass explicit request-local auth; avoid full list materialization for total count where semantics allow. Validate four counts and immediate grant revocation on next call.
- [x] Root integration, contract regeneration, isolated tests, static/type/build checks and before/after real read-only profile. Independent review fixes before final delivery.

## Verification
- Focused regression first RED then GREEN; add query-budget tests for real scaling/authorization boundaries.
- Ruff, Django check/migration drift, Pytest; ESLint/TypeScript/Vitest and dashboard browser interaction if changed.
- Compare baseline and repaired service output digests using same readonly database snapshot, never logging sensitive payloads.
- Record measured numbers and scope, source commit, no unsupported percentile claims from small samples.

## 完成情况与实测（2026-11-04）

- 人事审批复用请求内授权及最新候选，保留每条SQL的并发最新事件检查和历史人员证明校验。新增 integration0034 并发复合索引，已备份业务库后应用。
- 待办四种来源共享一次权限评估，经营待办直接聚合计数。
- 试标批量读取项目角色及产出配置权限；岗位成本汇总批量读取当前有效版本和别名冲突。
- 新增 operations/dashboard/read，共用一次经营来源读取。趋势独立范围、两张对比图自选及15秒刷新保留；顶部范围缩小时自选取交集，空交集保持空。权限拒绝立即清空数据，并允许显式调整筛选后重试。

| 项目 | 原查询SQL次数 | 修复后SQL次数 | 发布后服务耗时 |
|---|---|---|---|
| 转正/离职审批20条 |52|34|0.66–0.74秒|
| 调岗审批20条 |51|33|0.55–0.68秒|
| 待办数量 |106|32|0.22–0.24秒|
| 试标20条 |148|27|约0.12秒|
| 岗位成本摘要20条 |84|6|0.01–0.02秒|
| 周经营看板四类读取 |285|统一读取72|约0.39–0.52秒|

这些是管理员上下文、同业务库只读采样的服务耗时，不含真实HTTP身份校验、客户端网络及渲染，不代表生产p95。看板原四请求可并行，总SQL/计算成本下降不等于浏览器首屏同比例下降。原接口保留兼容，刷新前的旧前端继续可用。

## 验证与发布状态

- 待办45项、试标/产出/岗位成本211项、人事审批84项、看板62项相关后端测试通过。各组存在重复用例，不合计为独立总数。
- 看板15项Vitest、关键浏览器流程1项通过（桌面及390px布局）；TypeScript、ESLint、Ruff、Django check、迁移漂移、OpenAPI客户端一致性及生产构建通过。
- 同一导出PostgreSQL只读快照及固定时间对照12组完整响应哈希，除computed_at外保持一致。另补3个新审批事件/历史证明变化并发回归。
- 本地127.0.0.1:4185与局域网192.168.109.15:4175已切换本分支工作区；后台任务容器同步更新。健康检查200，局域网JS资源哈希与dist一致。
- 首次发布源码分支codex/lan-query-performance，基线8596db7；首次发布时尚未提交。运行版本为该分支已验证工作区，后续提交记录见下方。
- 发布脚本、数据库备份及回滚入口保存在D:/work/mmos-private-backups/lan-performance-20261104。前一版本启动脚本位于customer-main-20261104/run.ps1；新增索引为兼容性新增。

## 提交与主线集成（2026-11-04）

- 性能修改提交为4ed641f。合入本地main时保留66479ab的空来源异常排除规则、异常提示及期间问题入口。
- 合并补充了项目/日期范围回归：共用来源读取时，摘要和环比的异常项目数仍按各自范围统计，不纳入独立趋势或快捷概览的额外范围。修复前3项新增用例中2项失败，修复后均通过。
- 合并结果通过151项相关后端测试、16项前端测试，以及Ruff、ESLint、TypeScript、Django检查、迁移漂移和OpenAPI客户端一致性检查。此为针对本次变更的本地验证，不代表全仓库或远端CI结果。
- 提交合并不改变运行目录：本地及局域网服务继续使用lan-query-performance工作区，保留该目录及分支。本次未推送远端。
