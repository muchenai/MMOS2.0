# 查询性能改造验证记录（2026-11-12）

## 交付范围

已完成已确认方案的四批代码修改与本地范围验证。开发起点 `44107a86ca77f3ac843321bbacd0296bfe55fd85`，工作区 `C:/Users/Administrator/.codex/worktrees/notification-center-layout/Intelligent Business Analysis Platform`。本任务未写入 main 工作区 `D:/project/Intelligent Business Analysis Platform`；未提交、合并、推送、部署，未修改业务数据库或生产日志配置。

结束时只读核对：本开发HEAD仍为上述起点；main已由并行工作推进到`73b8da447e3b6e0571188b75cfe8c69e6dd50999`，不能声称全局main保持任务开始时版本。本任务未执行该集成，也未重启或切换运行服务。任务拥有的隔离PostgreSQL/Redis已成功移除。

数据库验证使用本任务拥有的隔离 PostgreSQL 18 / Redis 和合成数据。共享 shard0 串行执行；财务复核使用同一隔离服务中的独立 shard1。SQL 数是服务调用实测，不是 HTTP p95。权限模式和数据状态不同，绝对值不同。

## 四批实施结果

| 批次 | 路径 | 实施与验证 |
| --- | --- | --- |
| 1 | 未办开票申请 | 按块批量成员、已分配金额和主体事实，保留过期识别、NEEDS_INFO、总数、版本及有效占用。直接归属1/10/50个申请、limit1：43/61/141 → 43/43/43 SQL；历史归属45/45/45。 |
| 1 | 合并开票组 | 本页成员、历史、发票 Exists 和请求内授权，保留全成员可见性。1/10/50组：41/203/923 → 26/26/26 SQL；历史归属27/27/27。 |
| 1 | 客户同步状态 | 批量失败/待同步投影，保留 FAILED > PENDING > COMPLETE、首条失败记录与空错误码语义。本轮相同夹具1/10/50：23/41/121 → 21/21/21 SQL；早期审计夹具有额外固定查询。 |
| 1 | 岗位选项 | 一次组织上下文、提前搜索，保留有效期与祖先规则。1/10/50岗位：7/16/56 → 4/4/4 SQL，匹配和无匹配搜索均覆盖。 |
| 2 | 合同历史/能力 | 同次调用复用权限与公司判定；分页诊断 Window 按job各限100，保留原DTO。历史1/10条18/127 → 10/10；50条也10。普通GRANULAR capabilities188 → 18。诊断仍绑定已加载job轮次，避免并发重试串轮次。 |
| 2 | 审批候选 | 批量人员、账号、部门来源和公开IAM summary，保留来源/自审/作用域和即时撤权。候选1/10人62/620 → 18/18；50人也18。 |
| 2 | PMO监督 | 按每个真实PM当前权限构造队列；配置报价事实只读取一次，UNION每块最多50人、DB count/page，仍can_review=False。非空、self作用域队列2/10/50经理均104 SQL，分页/撤权与不同PM范围验证通过。 |
| 2 | 招聘项目/经理资格 | 项目立项/完成条件批量读取，1/10/50项目28/46/126 → 28/28/28；公开经理资格批量服务保持唯一有效主任职和登录绑定条件，1/10/50人与逐人结果相同。 |
| 3 | 人员资格 | 限定请求人员及主管、岗位、部门祖先和离职围栏，保留READ_CHANGED。固定1人、增加无关1/10/50组人员/任职/岗位/部门时均7 SQL、6个模型实例；本地仪器测量约20ms、40–57KB。 |
| 3 | 开票候选 | 直接归属主体/金额/占用条件在DB分页前筛选；历史兼容分块核验；仅本页事件。2/10/50候选、limit1：24/24/24 SQL（历史27/27/27），读取事件仅属于返回批次。相比原22次增加固定2次，换取事件读取量有界。 |
| 3 | 产出覆盖 | 日期/范围索引保留歧义、试生产、来源与完整性规则。1/10/50相同scope比较次数由0/135/3675降为0/0/0；512种scope组合与旧规则逐项对照通过。 |
| 3 | 通讯录/筛选元数据 | 身份索引取候选并保留碰撞校验、限定任职读取；1/10/50用户的候选工号比较均2次。分类仍在一致性锁内。人员筛选元数据独立加载，权限事件/能力变化/重试/数据变更刷新；相关前端27项通过。 |
| 4 | GET组织选项 | 顶层REPEATABLE READ READ ONLY快照；外层已有事务保留原锁，写入口重新校验。4项双连接测试覆盖持结构锁时两类GET不阻塞、快照一致、下一请求撤权、嵌套事务锁回退。 |
| 4 | 执行计划/观测 | 默认关闭的安全采样中间件提供request/SQL count/sum/max/HMAC，8项通过。通知1000事实、财务1002请求采集有界EXPLAIN，未盲目新增索引。 |

## 验证结论与基线失败

- 新财务/产出28项通过：独立新库验证及1项合成历史夹具修正后的定向复跑。涵盖历史归属、畸形冻结ID、金额/主体变化、有效占用、分页事件和512组合产出规则。
- HR/组织/目录/招聘8文件共202项通过；最终13项性能/快照用例是202项的子集，在上下文整理后再次通过。
- 新IAM/合同/候选/PMO18项通过；审查新增1项并发轮次回归后合同5项通过，其中4项与前述重叠，独立新增用例合计19项。
- 安全观测8项通过，含真实数据库execute_wrapper计数。
- 前端MasterDataPage 27项通过；全工作区TypeScript通过。
- 最终`pnpm verify:static`通过（共享Python检查范围、Ruff格式与ESLint）；`manage.py check`无问题；`makemigrations --check --dry-run`无变化；`git diff --check`通过。未改变API路由或DTO，无契约/客户端再生成需求。
- 广义IAM/合同/审批相关11文件257项：修改后171通过、10失败、76夹具错误。原始起点源码在同一隔离库重跑同257项，结果同样171/10/76；逐测试结果差异为空。主要错误是原有夹具同公司部门重名唯一约束冲突，另有缺财务入口授权与旧验收期望。没有将这些失败标为通过。
- 广义财务首轮136通过/10失败（含1项有意的HR批量服务RED）。9个既有财务/产出失败中，6项在新隔离库通过：事务测试flush会清掉仅由数据迁移创建的权限，复用test DB会保留该状态。其余3项在原始起点源码、同一新库中原样失败：历史工作项数量、客户创建旧字段契约、现金字段权限。详见分项报告。
- 独立完整差异审查最终无未解决P1/P2。审查发现并修复：公开监督服务不能以预加载manager参数跳过授权；合同诊断不能读取并发推进后的新轮次。两项均有真实ORM RED/GREEN。
- 没有运行完整后端/前端全集、浏览器E2E或指定提交的远端CI；本记录仅声明上述本地范围通过与基线对照，不声明完整CI通过。

## 成本边界与上线注意

- 没有跨请求权限缓存，写操作继续在原有锁后重新授权。只读快照期间提交的权限变化影响下一次请求，不授权后续写操作。
- IAM批量summary仍读取一次全局授权图，消除了逐用户重建；不能据此声称所有IAM内存都由页大小约束。
- 通讯录分类仍持一致性锁，优化了锁内CPU/读取量。移出锁需要覆盖跨公司工号冲突的完整变化围栏，本轮未引入不完整校验。
- 产出仍读取选定项目/日期范围内合格事实；历史候选仍须扫描必要事实形成准确可用ID集合。已去除两两覆盖比较与非本页历史事件加载，未声称所有总量内存成本消失。
- 财务1002条历史请求计划显示相关子计划约175–179ms执行量、最多1002次循环；这是单条SQL计算量，并非额外往返。没有万条历史或生产并发验收结论。
- 通知计划样本为管理员、500项目通知+500runtime提醒，output源为空；不代表普通GRANULAR复杂scope。最慢首次SQL调用8.843ms，热缓存EXPLAIN top5为0.127–0.930ms。所有探针SQL限定15秒，不保留原SQL参数。
- 观测默认关闭，只覆盖同步DB视图当前线程连接SQL；其他线程、异步外部工作和streaming正文迭代不在统计范围。不记录原SQL、参数、URL路径/query、异常正文或人员身份。生产启用按`docs/runbooks/query-observation.md`单独评估采样率与开销。

## 修改位置

- `annotation/use_cases/`：acceptance_company、acceptance_groups、billing_applications、catalog、customer_finance_sync、invoice_matters、operations/supervision、output_queries、output_requests。
- `approval/use_cases/`：routing、quotation_routing、todos。
- `hr`：recruitment_requests及公开services；`iam`：company_qualification、person_links、project_authorization及公开services。
- `integration/use_cases/`：contract_access、contract_sync、directory_preview。
- `organization/use_cases/`：department_authorization、department_options、foundation、resource_validation。
- `erp_server/query_observation.py`、`settings/base.py`；前端`features/projects/MasterDataPage.tsx`及相关测试。

## 可追溯证据

审计基线保留在`docs/testing/query-performance-audit-2026-11-12.md`。分项报告在`scratch/perf-audit/finance-implementation.md`、`hr-implementation.md`、`explain-and-observation.md`、`final-review.md`。

关键机器证据：`iam-contract-final-targeted.xml`、`contract-review-fix.xml`、`iam-contract-regressions.xml`、`baseline-iam-contract-regressions.xml`、`iam-baseline-comparison.json`、`finance-green-suite.xml`、`finance-fresh-verification.xml`、`finance-fresh-followup.xml`、`finance-baseline-three.xml`、`explain-results.jsonl`。scratch是本地验证产物，关键结论已保存于本文。
