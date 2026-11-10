# 批次 3 第 1 步：对象级权限判断链路核对

日期：2026-11-06。代码基线：`a112303b`，分支 `codex/system-runtime-status-20261106`。

本次仅梳理规则和下一步接口边界，未实现诊断接口/页面，未修改业务规则、授权、数据库或运行服务，未提交。工作区此前验收及 HR 推广改动保留。

依据为当前源码及现有测试内容；未读取某个真实人员的授权配置，也未运行本报告涉及的后端测试。因此下面说明的是代码规则，不是局域网当前授权/发布状态的断言。

关联总体设计：[高优先级方案第 8 节](../specs/2026-11-06-admin-high-priority-design.md)。

## 1. 结论

三个方向都需要分层解释：主体资格 → 操作授权来源 → 对象范围 → 当前业务条件 → 本次输入/并发条件。不能根据角色名称推导结果，不能直接把前端 `can_*` 当作一次写入必定成功的证明。

| 诊断方向 | 当前决定因素 | 必须独立展示的结果 |
| --- | --- | --- |
| 立项审核 | 普通/子项目、查看与通过/退回的独立权限、负责人范围、冻结候选池与当前资格、自审限制、当前任务/轮次、申请及来源状态 | 能否查看、能否通过、能否退回、为什么不满足；通过与退回不能合并成一个布尔值 |
| 报价提交 | 查看项目、查看报价、编辑报价的范围交集；流程版本；新流程报价职责及任职资格；草稿/新建入口、来源、价格材料、策略 | 能否进入提交操作；走审批还是直接生效；资料/版本是否尚需核验 |
| 项目成本查看 | 项目可见范围与经营读取范围交集；成本/产值/利润分开授权；人员成本明细的额外资格 | 页面是否可访问、各金额是否可见、人员成本明细是否可见；无记录不能解释成无权限 |

本期不开放指定项目/部门项目新范围，不默认补授权限，不实现通用表达式或规则引擎。

## 2. 统一身份及授权底座

### 当前事实

- `iam/use_cases/business_authorization.py:17` 从 `BusinessPermissionCutover` 读取 LEGACY/GRANULAR 模式。GRANULAR 不沿用普通 Django 老授权兜底；LEGACY 使用原有完整规则。诊断必须明确显示实际模式。
- `project_authorization.runtime_context`（`:77`）及 `business_authorization._decision`（`:125`）重新确认用户启用、非集成主体、未到访问终止时间；不能信任调用方传入的旧 User 属性。
- `business_explanation`（`:29`）核对 UserPersonLink、人员 ACTIVE/INTERNAL、有效 LoginGrant、允许租户、精确工号及 FeishuIdentity。人员/部门/岗位绑定、角色启用和有效期共同形成授权来源，人员明确禁止扣减允许范围。
- 有效期采用 `valid_from <= now < valid_until`（`authorization.py:393`）。任职资格影响部门/岗位绑定和特定职责，但不是所有操作都统一要求有效任职；不能新增“一项身份条件异常则所有操作拒绝”的总开关。
- 超级管理员具有现有特殊语义：部分 IAM 授权直接为 all，但仍须执行领域自审、候选、任务及状态限制。新流程报价职责另外要求有效人员和有效公司任职，不能因超管身份直接略过。
- 项目 self 是项目 `pm_id`；申请 self 是 `responsible_pm_id`；申请 assigned 是领域确认的当前任务候选关系。它们不是同一条件，不能把 `assigned`、`restricted` 转换为普通 self/all。

### 可复用与缺口

- 现有 `iam.services.authorization_explain` / `authorization.py:560` 是按人员解释授权来源；它没有对象 ID，也不判断业务状态，因此不能直接充当新接口。
- `business_explanation` 已过滤未生效、过期和停用的来源。返回中“没有允许项”不能直接断言“权限过期”。下一步需由 IAM 公开服务补充适用来源的失效原因和引用 ID，且不得让失效来源参与有效授权。
- `AuthorizationRevision` 可作为授权配置版本之一，但任职变动、离职生效、对象版本、策略/候选池版本及时间边界也会改变结果。单个授权版本不能证明诊断仍有效。
- `authorization.revision()` 使用 `get_or_create`，不适合直接放入只读诊断路径；`fingerprint()` 扫描多张整表，也不适合每次诊断调用。应读取现有版本并限定查询上下文，不创建记录或扫整库。

## 3. 立项审核

### 真实入口与链路

| 入口 | 调用链 |
| --- | --- |
| 普通立项审核 | `annotation/api.py:330` → `annotation.services.review_application` → `use_cases/applications.py:671` |
| 子项目立项审核 | `annotation/subproject_api.py:90` → `annotation.services.review_subproject_application` → `use_cases/subproject_reviews.py:311` |
| 前端能力 | `applications.py` 的申请能力投影 → `application_review_allowed`（`:135`）+ 当前申请/任务状态 |
| 授权范围 | `application_operation`（`:91`）→ `iam.services.application_authorization/application_scope_allows` |
| 冻结候选 | `approval.services.project_task_candidate/project_task_review_allowed` → `approval/use_cases/routing.py:297/530` |

### 判断顺序与原因

1. 识别普通或子项目，不将子项目送入普通审核接口。独立诊断 APPROVE 与 RETURN。
2. 检查当前主体及对象读取范围。GRANULAR 下 `annotation.view_application` 与 `annotation.approve_application` 或 `annotation.return_application` 分别匹配同一申请。允许范围并集减去明确禁止；assigned 由当前待办候选提供，不能由请求参数宣称。
3. 已配置路由的任务使用提交时冻结的候选池及 assignment_version。现在新加入部门不等于自动进入旧候选池；旧候选仍需当前身份有效，并至少保有一种有效来源关系。改派后旧候选不能继续审核。
4. 未配置路由的兼容路径使用 `project_reviewer_eligible`。它根据已配置审核角色、有效绑定等判断，不根据“PMO”字符串；LEGACY 还检查原管理/查看范围。
5. 发起人不能自审。超级管理员也不能绕过此限制或配置后的候选关系。
6. 申请须 SUBMITTED、尚未生成项目。GRANULAR 普通申请要求当前 PENDING 任务；从待办入口提交还要匹配 task_id。子项目另外检查任务对象、提交轮次与实例当前轮次。
7. 写入校验申请版本，退回原因必填且满足既有长度限制，必须存在有效提交快照。按钮能力没有完整表达这些提交时约束。
8. 审核通过还会进入建项前校验：普通项目需求须处于可审核状态、客户有编号前缀、PM/角色/名称等有效；子项目额外验证父项目、发起人当前资格、报价来源及客户。退回不能误套“建项成功条件”，否则可能阻止用户退回修正。

历史子项目可能有立项与报价复合审批。`application_review_allowed` 对 `quotation_policy_version_id` / `quotation_composite` 使用报价审批资格；必须保留此兼容分支，不能仅看立项审核权。

### 下一步抽取边界

`application_review_allowed` 已是候选/操作资格的复用点，但未覆盖写入口全部条件。应在 annotation 内部抽取只读的“当前审核条件”决策，普通/子项目分别适配；approval 提供任务及候选决策，IAM 提供来源和对象范围。对建项前校验先分离读检查与创建/锁操作，不能调用 `create_project_from_application` 或 `_business_valid` 来做模拟审核。

## 4. 报价提交

### 真实入口

- 新建并提交：`quotation_api.py:39` → `quotation_create`（`use_cases/quotations.py:241`，`submit=true`）。
- 已有草稿提交：`quotation_api.py:54` → `quotation_submit`（`quotations.py:373`）→ `submit_locked`（`:175`）。
- 公共读取：`quotation_project`、`eligibility`、`quote_capabilities`、`quotation_authorization`，均位于 `quotation_queries.py`。

新建并提交与已有草稿提交需要在诊断中区分。没有报价记录不等于用户无提交资格；已退回记录需要新一轮草稿，不能直接对旧记录调用 submit。

### 权限、来源和状态

- 对同一项目同时满足 `annotation.view_project`、`annotation.view_quotation`、`annotation.change_quotation` 的范围约束。项目须非 legacy；self 按项目 PM 判断。旧流程子项目报价不能走普通独立提交入口。
- `flow_revision >= 7` 时，`rev7_quote_manager`（`quotation_queries.py:65`）还要求有效人员、VALID 公司任职及 `annotation.perform_project_quotation`。该职责支持 all，但仍与报价查看/编辑对象范围相交，不扩大它们。
- 普通项目需成功试标、成功状态和可信修订来源；新流程子项目需立项通过并处于待报价状态。项目状态按商业流程版本及 flow_revision 判断，历史版本存在额外历史资料核验条件。
- 已有记录须草稿，试标来源版本一致，计价方式和正单价齐备，利润附件/链接符合现有校验。新建入口还检查是否已有未退回的活动或成功报价。
- 版本、幂等键、来源变化属于本次命令条件。诊断不会创建幂等回执，也不能保证未来提交成功。

### 审批与直接生效

- 新流程 `flow_revision >= 7`：通过上述报价职责等门槛后，`submit_locked` 的执行策略为直接成功；不是“任何叫 PMO 的角色都免审”。
- 旧流程：由 `quotation_policy_decision`（`approval/use_cases/quotation_routing.py:124`）及独立 `annotation.bypass_quotation_review` 判断。审核权不隐含免审权；策略 REQUIRED 不允许使用免审直接生效。
- 需要审核时，还要存在能完成审核的有效候选池。不能仅凭 `can_submit_directly=false` 断言“可以提交，只是要审批”。
- 只读策略投影 `quotation_policy_capability` 可复用，但必须与实际提交时重新解析候选池的条件核对；诊断不冻结名单，不新建待办。

### 已确认的新旧差异：签单

当前 `quotation_completion.validate_draft_signing/apply_signing`（`:14/19`）拒绝在报价载荷写入签单资料，提示由 PMO 在项目详情独立维护；签单 PENDING 不阻断报价提交。`project_startup.py:188` 也明确签单独立跟进。

现有 `tests/test_quotation_direct_submission.py:39` 明确测试签单待处理时仍可直接提交，并保留签单 PENDING。这与早期知识库“签单完成后才能报价”的记录不同。本次按当前源码解释；不恢复旧规则，不把该差异误写成诊断阻断项。是否恢复旧规则属于另一个业务变更。

### 下一步抽取边界

把提交前“读权限/范围、报价职责、状态/来源、已保存资料、审批走向”形成 annotation 内部结构化决策，保留 `quotation_create/submit` 的锁、幂等和真正写入。现有 can_create/can_submit 是按钮资格投影，不等价于所有本次表单内容已经有效。

## 5. 项目成本查看

入口：`project_cost_api.py:15` → `annotation.services.project_cost_profit` → `use_cases/operations/project_costs.py:193`。

| 层次 | 当前规则 | 诊断要点 |
| --- | --- | --- |
| 项目读取 | 先 `project_for_actor` | 项目可见范围成立才继续，不泄露其他项目存在性 |
| 经营页面读取 | 再 `operations.access.require_project/read_filter` | GRANULAR 下经营报告或经营财务读取范围的并集，扣除相关禁止；LEGACY 有项目查看兼容路径 |
| 成本汇总与分项 | `amount_access.amount_permissions` 的 cost | GRANULAR 需要 `annotation.view_operating_cost` 与经营读取范围同时覆盖当前项目；无成本权限时金额脱敏、人员行清空 |
| 产值、利润、利润率 | value/profit 分开；利润率还要求 value+profit | 成本可见不自动使其他金额可见，不用一个 cost 布尔值概括全部字段 |
| 人员成本明细 | `payroll.services.can_manage_position_costs` AND cost | 当前实现前者由 `cost_actor(actor).is_superuser` 决定；普通岗位成本查看权限不自动开放该项目人员明细 |
| 数据完整性 | 报告、来源、计算状态、无记录 | 属于数据质量，不能冒充授权失败；诊断不返回金额、工资或人员成本正文 |

证据：`operations/amount_access.py:14`、`amount_projection.project_cost_projection`、`payroll/use_cases/position_cost_maintenance.py:18`。

诊断只读取这些权限和必要项目元数据；不要调用整个 `project_cost_profit` 或 `_ReportReads` 来判断权限，因为它们会进入成本计算/历史汇总路径，成本远高于权限判断。

## 6. 下一步返回结构建议（未生成接口契约）

以下是边界建议，不是已发布 DTO；实施第 2 步时确认并同步 OpenAPI/API Client。

- **评估上下文**：评估时间、LEGACY/GRANULAR、诊断人/被诊断人 ID、对象类型/ID/版本、适用流程版本；可用时包含授权版本、策略版本、任务/assignment_version。
- **授权结果**：主体资格与各操作独立的来源、有效期、适用范围、命中禁止及来源引用；不要把角色名称作为决策输入。
- **业务结果**：按操作显示状态、候选、自审、来源等检查，已知阻断项使用稳定原因码；后续层被遮蔽时标记未评估，不能伪造“全部通过”。
- **报价走向**：等待审核/直接生效/当前不可提交；区分新建并提交、草稿提交和退回后新轮次。未提供新表单内容时显示“输入待核验”。
- **成本字段能力**：页面、cost/value/profit/margin、人员明细分别输出可见性；任何结果都不携带原始金额。
- **结论语义**：当前权限/业务条件满足、阻断、或资料待核验。满足只表示评估时点条件，不作为真实写入授权凭证。
- **建议**：链接到相应权限/审批配置或业务页面，建议不自动授予权限、不自动改派或重放提交。

建议的原因码族：`identity.*`、`permission.*`、`scope.*`、`approval.*`、`business.*`、`input.*`、`concurrency.*`。例如自审禁止与未在候选池必须分开；没有有效授予与明确禁止必须分开；资料待核验不能归为无权限。

## 7. 安全和模块边界

1. 诊断入口独立授权，首批仅有效超级管理员，不能从日志查看权或普通权限管理查看权自动推导。
2. 诊断人拥有查看诊断结果的权限，被诊断人仅作为评估主体，不创建其 Session，不临时修改其权限。
3. 诊断人无法访问的目标统一返回不可诊断/不存在。对获准诊断的对象，被诊断人没有相应权限应显示阻断，这正是功能目的；需区分两种身份。
4. 仅通过 IAM、approval、annotation 各自 `services.py` 公开接口组合；不从其他模块导入内部 use_cases。只抽取首批三个方向需要的判断，不建立第二套授权引擎。
5. 业务写入仍在锁内重新校验；不能用“先真的写再回滚”模拟诊断，因为通知、任务和审计可能产生副作用。
6. 不调用配置保存、任务创建、签单更新、价格计算或外部系统。未来可追加诊断审计，只记录诊断人、目标引用、操作和脱敏原因码，不改变业务/权限数据。
7. 单次诊断复用请求内上下文；不为列表每行调用诊断接口，不将结果跨用户/跨授权版本缓存为可信授权。

## 8. 第 2 步的实施拆分与验收矩阵

建议先实现可复用只读决策及对照测试，再接诊断 API，最后做权限管理页面。决策函数必须让按钮投影、诊断与真实业务入口共享规则；允许表单/幂等/锁内新鲜度条件留在执行层，但要明确标为提交时核验。

| 验收组 | 必测场景 |
| --- | --- |
| 身份与来源 | 停用、访问终止、登录身份不匹配、授权未生效/刚过期、部门/岗位来源失效、明确禁止、超管特殊路径 |
| 立项 | 通过/退回权限不同、self/assigned 与禁止组合、冻结后新入部门、移出来源/改派、自审、旧任务/轮次、版本冲突、普通/子项目/历史复合审批 |
| 报价 | 三个基础范围交集、新流程有效任职和报价职责、旧流程 REQUIRED/独立免审权、没有可用审核人、普通试标来源变化、子项目流程版本、新建/草稿/退回、缺失价格材料 |
| 签单兼容 | 当前独立签单规则保持不变；在报价载荷夹带签单字段仍拒绝，不把历史知识库规则加回提交门槛 |
| 成本 | 可看项目但不可看经营、可看经营但无金额、各金额独立、跨项目禁止、利润率组合权限、普通读者与超管明细差异、无数据不等于无权限 |
| 安全与一致性 | 诊断人/主体分离、目标不可枚举、诊断结果不含金额/材料正文、诊断不写业务/权限、不触发任务、真实拒绝不改变业务状态或动作记录、并发后真实命令重新拒绝 |

现有测试锚点：`test_project_approval_routing.py`、`test_quotation_direct_submission.py`、`annotation/tests/test_rev7_deferred_quotation.py`、`test_project_cost_profit.py`、`test_operating_amount_permissions.py`。本次只阅读测试定义，不将它们记录为本轮测试通过。

**本步完成标准**：入口、复用点、条件分层、新旧差异和测试矩阵已核对；没有开始第 2 步编码。
