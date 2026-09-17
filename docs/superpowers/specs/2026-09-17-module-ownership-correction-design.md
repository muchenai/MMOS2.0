# 模型归属与服务边界纠偏设计

日期：2026-09-17。状态：设计已获用户确认；代码纠偏、隔离库演练及原库升级已完成。经用户授权，审批回调已先在 Nginx/Django 双层隔离，再停写备份、升级及恢复服务。证据见 `docs/runbooks/model-ownership-upgrade.md`。

## 1. 结论与范围

保留数据库、迁移模型归属、收紧服务边界。沿用现有九个 Django 模块、PostgreSQL 18 和现有部署方式，不增加微服务、事件总线、Agent 运行时或财务模块。

本次交付是结构纠偏，不是业务功能完成。保留已有表、主键、业务数据、约束、索引和已应用迁移；不补猜测的业务字段、薪资公式或审批规则。JSON 空壳模型仍标记为未实现业务设计。

只拆文件不能解决模型归属；删表重建有数据风险，均不采用。

## 2. 已核实的现状

- `annotation/models.py` 混放项目、人事、薪资、审批、集成和审计模型。
- HR 服务导入 annotation 的 PersonnelChange、ProbationConversion、PersonLifecycleHistory；审批服务导入其 ApprovalInstance；集成服务导入其 IntegrationInboxEvent。
- IAM 已有用于登录的 FeishuIdentity；annotation 另有同名 JSON 空壳，二者不是同一结构，不能直接合并。
- 工作树存在大量未提交文件和迁移。未提交不代表未应用，必须以数据库迁移记录核对，不能重写历史迁移。
- 本文不将历史测试结果作为本次验收证据。

## 3. 模型归属清单

下表为当前 annotation 中模型的完整搬迁或保留决策；每个模型只注册一次。其他模块现有模型保持原归属。

| 目标模块 | 模型 |
| --- | --- |
| hr | RecruitmentDemand、RecruitmentProfile、Candidate、PendingOnboarding、CandidateApplication、InterviewRecord、CandidateSkillTag、RecruitmentDemandProfile、PersonLifecycleHistory、EmploymentContract、PersonnelChange、ProbationConversion、SalaryAdjustment、ContractRenewal、PromotionTransfer、IdentityChange、Resignation、AvailableTalent、LeaveRecord、TimeOffRecord、SocialInsuranceRecord、InternInsurance |
| payroll | SalaryProfile、PayrollBatch、PayrollResult、PayrollResultItem、PayrollStatement、PositionCost、PositionCostHistory |
| approval | ApprovalDefinition、ApprovalInstance、ApprovalTask、ApprovalAction |
| integration | FileObject、BusinessAttachment、FeishuTenant、IntegrationInboxEvent、IntegrationSyncBatch、IntegrationSyncFailure |
| iam | DataScopeRule；原 annotation.FeishuIdentity 改名为 LegacyFeishuIdentity，物理表仍为 feishu_identity |
| audit | AuditLog、SensitiveAccessLog、ExportLog |
| annotation：项目与执行 | Project、ProjectStatusHistory、ExternalWorkSubject、ProjectMember、ProjectWorkRecord、ProjectRequirement、ProjectInitiationRequest、ProjectTrial、ProjectQuote、ProjectAcceptance、ProjectDailyOperation、ProjectRiskReview、ProjectDailyOutputSummary、ProjectCost |
| annotation：暂存经营配套 | Customer、Supplier、Receivable、Invoice、CollectionRecord、CollectionAllocation、PaymentPlan、Payment、PaymentAllocation、Procurement、ProcurementAcceptance、CompanyContract、ExpenseClaim、SupplierInvoice |

SalaryAdjustment 是人事调薪事件，归 HR；薪资配置与岗位成本口径归 payroll。这些归属不代表新增调薪计算逻辑。财务采购配套单独分文件保留，不把它们解释为完整财务系统。

LegacyFeishuIdentity 是隔离保存的历史结构，不进入登录、自动匹配或同步权威链路，不从中自动迁移身份数据。现有 IAM 登录模型、表名、绑定规则均不变。历史 AuditLog 与现有 AuditEvent 也不自动合并。

## 4. 文件和调用边界

复杂模块使用 `models/` 包，`__init__.py` 显式导出本模块模型，按人事异动、招聘、项目、执行、历史经营配套等职责拆文件。小模块保留 models.py；禁止同目录同时存在 models.py 和 models/。

保留 services.py 为跨模块公开入口；较复杂实现放入 `use_cases/`，不同时建立 services.py 与 services/。不为每个模型机械增加 Repository、接口和 DTO。

目标调用方向：integration.services → approval.services → hr.services；HR 和其他业务模块通过 audit.services 记录审计。任务与路由只调用本模块服务，不直接调其他模块内部 handler。

- integration 拥有外部标识解析、事件存储和适配，不拥有人员状态。
- approval 拥有审批实例及分发，不能直接更新 HR 模型。
- hr 拥有人员、任职和生命周期事务。
- assistant 只能携带真实用户上下文调用公开业务服务。
- 跨模块模型引用用于 ForeignKey 或明确只读查询时允许；跨模块保存、创建、更新、删除禁止。
- 测试 fixture 与历史 migration 中的模型引用不按运行时业务违规处理，但不能借此忽略运行时代码。

优先保持现有公开函数签名、返回值和 API 契约，调整内部调用与测试导入。移走模型不在 annotation 重新导出兼容别名，避免继续隐藏归属错误。

## 5. 存量数据库迁移设计

采用新增 `SeparateDatabaseAndState` 迁移调整 Django state，而不是运行物理 DeleteModel/CreateModel。明确指定原 db_table，尤其默认带 app 前缀的表不能随代码移动被改名。

执行顺序：

1. 记录迁移图、表与模型映射、相关表行数和约束，检查 ContentType、Permission、泛型引用和序列；不输出敏感行数据。
2. 在隔离 PostgreSQL 测试库构造当前迁移状态和代表性数据，演练迁移。存量环境执行前取得可恢复备份并验证恢复步骤；无备份不执行存量升级。
3. 目标模块新增模型 state；更新依赖模型引用；源模块移除旧 state，按迁移依赖图排序。不得出现循环依赖或物理删表 SQL。
4. 以历史模型 RunPython 迁移 ContentType 的 app_label，保留 ID，使已有 Permission 和泛型关联继续指向原 ContentType。LegacyFeishuIdentity 同时变更 model 名及对应默认权限 codename，保留权限 ID 和用户/组关联。
5. 若目标 ContentType 或 Permission 已存在冲突，原子中止并报告冲突键，不自动删除或合并权限。空库不存在源 ContentType 时由迁移后的 post_migrate 正常创建。
6. 核对升级前后业务行数、主键、字段内容、约束、索引和权限关联。核对失败则不恢复业务写入。

迁移 SQL 检查必须明确区分 state 操作与物理操作。所有历史 migration 保持原样，新增迁移同时支持从零重放和当前库升级；不使用 fake 掩盖差异。

升级期间停止 Web 写入和 Worker 消费，避免新旧代码同时使用不同权限标签。回退必须同步回退新增迁移 state、ContentType/权限标签及应用版本；已有业务数据不回滚、不删除。若发现冲突或后续依赖已阻止安全回退，停机处理，不强制迁移。

## 6. 架构防回退测试

- 用完整归属清单验证 app registry 中每个模型的 app_label 和 db_table。
- 扫描运行时代码导入与 ORM 写入，拒绝已知跨模块直接写入及内部 use_cases/dispatcher 依赖；包含别名和反例测试。静态扫描不是完整权限证明，补服务调用测试和代码 review。
- 路由/任务测试验证调用公开服务；approval 不直接写 HR，integration 不直接写 HR 或审批模型。
- MigrationExecutor 测试旧状态→新状态→旧状态，覆盖普通数据、默认表名、ContentType、用户/组权限、泛型关联、冲突中止和事务回滚。
- 独立数据库测试从空库完整 migrate，验证无 migration drift。
- 保留全部已有测试；不删除测试、关闭类型检查或为通过测试跳过业务断言。

## 7. 验收与文档

先读取仓库实际脚本确定命令，再运行 Ruff check、Ruff format check、Django check、makemigrations --check、迁移演练和后端 Pytest。契约导出前后比较；如 API 变化则生成客户端并执行对应前端检查。

同步 README、AGENTS 的模型包和服务入口约定，以及实际目录说明。最终报告列出修改文件、实际命令、结果和阻塞，不以模型搬家宣称权限或业务功能已完成。

完成条件：归属清单闭合、运行时跨模块写入消除、迁移双路径通过、存量数据/权限关联保留、现有测试回归通过、未完成业务与安全问题明确登记。

## 8. 明确不在本轮解决的事项

飞书 Webhook 验签和租户校验、事件可靠入队、审批详情真实联调、有效日期调度、业务幂等约束、组织外部标识映射和完整数据权限，不因结构调整而视为完成。未验证安全性之前，审批回调不能作为可上线能力。本轮不配置飞书后台，不调用真实审批，不改写人员生命周期数据。

## 9. 评审检查

- 已给出全部现有 annotation 模型归属，包括同名身份和经营配套例外。
- 无删表重建、历史迁移改写、自动权限合并或身份合并步骤。
- 模型结构整理与业务字段完善分开验收。
- 本文件为设计，不是迁移已执行或测试已通过的报告。
