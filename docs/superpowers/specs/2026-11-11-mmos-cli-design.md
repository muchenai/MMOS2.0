# MMOS CLI 定制设计（审阅修订版）
## 当前实施状态（2026-11-13）

M0/M1 查询与委托、M2 普通写入/文件、M3 计划→Session 确认→单次执行→回执恢复已接入开发工作区。M3 Task1–4 至 `db9011d7`，Task5 待独立审阅提交。32 个敏感操作 available，6 个 not_enabled。版本限制、独立 scope、停用原因、测试证据及人工验收清单见 [CLI M3 使用与验收](../../runbooks/mmos-cli-m3.md)。共享环境部署、用户本人及测试员人工验收待完成，远端 CI 未运行。

## 历史调查与设计证据

历史修订日期为 2026-11-11，该次仅修改设计文档，原稿保留。该次源码事实与接口统计沿用原稿基线，未重新核验源码或原始证据。原有相对链接保留仓库语境，在 Downloads 中不保证可访问。下文关于“当前”“拟新增”“空壳”的描述均属于 2026-10-15 基线调查，实际实施状态以上文及状态矩阵为准。

已确认的首版策略：

- 委托覆盖员工全部可见对象，grant 限定操作类型，不增加指定项目/对象名单。对象范围与操作权限每次由领域服务实时校验；员工权限扩大或缩小时，CLI 同步变化。授权页必须明确显示此含义。
- 敏感动作采用 ERP Session + CSRF 页面确认（方案 A），不增加再次认证依赖。它阻止仅持有 CLI 凭据的调用者自行确认，不证明真人在场；AI 若同时控制浏览器，也可能完成确认。产品和审计统一称“Session 确认”。

日期：2026-10-15。最终代码基线：`835652212ecf39f080e494ea5b1b3aef5824f2ce`。目标用户：员工及员工授权的 AI 助手。首版业务优先级：项目经营——需求、立项、报价、验收、结算。

2026-10-15 本文件形成时是基于该基线仓库的设计方案，当时 mmos-cli 尚未实现或部署。现有业务能力以源码与 OpenAPI 快照交叉核验，未访问生产库。调查开始于d6e7bf59，期间仓库并发合入项目执行功能；已按最终基线重新生成接口清单，并补查报价、子项目、审批与权限变更。本次仅新增设计及证据文档。

## 1. 推荐决策

采用 **TypeScript 薄客户端 + Django assistant 受控命令入口 + IAM 员工委托凭据 + 现有领域 services**。

可执行名固定为 `mmos-cli`，工作区包建议为 `@mmos/cli`，放在 `packages/mmos-cli`，利用当前 `packages/*` workspace。沿用项目 Node 22 / TypeScript 基线；不引入 Go 工具链、独立 FastAPI 服务或新的业务数据库。CLI 本身不包含模型运行时，Codex 等 Agent 通过终端及随包提供的 Skills 调用它。

| 候选 | 适配情况 | 决策 |
|---|---|---|
| TS CLI + 当前 Django | 复用 pnpm、OpenAPI 类型、开发工具，权限与事务集中在已有服务 | 推荐 |
| Python CLI + 当前 Django | 可沿用 Python 团队能力，但客户端安装与现有 TS 客户端契约会分两套；不能直接 import Django 操作生产库 | 如全员已有 Python 环境可选 |
| fork lark-cli Go 代码 | 需剥离飞书 Token、API Catalog、应用配置、平台 SDK；维护额外语言和大量不适用命令 | 不作为首版路线 |

lark-cli 最值得复用的是“有业务语义的快捷命令、元数据驱动命令树、schema 自发现、统一凭据与输出”。其本地策略和 `--yes` 不是 MMOS 的最终授权机制。

## 2. 当前系统实际具备什么

已逐项将最终 OpenAPI 的 **192 个操作、170 个路径**匹配到源码函数：101 GET、72 POST、13 PATCH、6 PUT。完整清单见 [API 证据表](2026-10-15-mmos-cli/api-inventory.csv)，基线摘要见 [证据元数据](2026-10-15-mmos-cli/evidence-summary.json)。这说明契约入口存在，不等于 192 个操作都应对 AI 开放，也不证明部署状态。

| 当前基础 | 代码事实 | mmos-cli 的复用点 |
|---|---|---|
| 浏览器认证 | `erp_session → current_actor`，飞书身份、LoginGrant、auth_version、租户和离职截止检查 | 提取共同身份有效性校验，保持浏览器 Session 行为 |
| 业务权限 | LEGACY/GRANULAR 切换、角色和人员 allow/deny、项目及组织对象范围 | 领域服务仍为最终裁决者，CLI 不建第二套角色 |
| 经营闭环 | 需求、立项申请、试标、报价、验收、结算已有服务 | 建立逐项允许的 CLI 操作映射 |
| 新合入项目执行 | 子项目、产量、月度出勤、项目群已有路由与服务 | 只读DTO兼容新类型；写入按首版范围明确排除或单独接入 |
| 固定审批 | `approval.review_todo` 按任务分发到业务审核 | 复用审批任务与状态，不另造工作流引擎 |
| 幂等/版本 | 报价和结算等有幂等键，多项动作带版本 | 保留原字段与冲突语义；不声称全站已经统一幂等 |
| 文件 | 受控上传/下载、项目和用途校验、审计 | 通过 integration 公开服务处理，不暴露 TOS key |
| Assistant（2026-10-15 基线） | 当时仅 health；services 为空壳 | 在此新增命令注册、执行和确认编排 |
| 薪资 | api.py 只有空 Router | 不注册可执行薪资命令 |

源码基准：[API 挂载](../../../apps/erp-server/src/erp_server/api.py)、[IAM](../../../apps/erp-server/src/modules/iam/services.py)、[业务权限](../../../apps/erp-server/src/modules/iam/use_cases/business_authorization.py)、[领域公开服务](../../../apps/erp-server/src/modules/annotation/services.py)、[Assistant](../../../apps/erp-server/src/modules/assistant/api.py)。

知识库里的旧 FastAPI Agent 方案已被 [ADR-0003](../../adr/0003-single-process-assistant.md) 替代。部分 README/AGENTS 摘要也落后于组织/人事的细粒度权限代码，本设计遵守其工程规则，但不把旧完成度描述当作实现证据。

## 3. 从 lark-cli 调用关系到 MMOS

上轮 REA 已锁定本地 lark-cli 1.0.71；其 Go 构建 revision 与对应官方源码一致。当前环境缺原生反编译引擎，因此调用关系依据对应源码静态核验，不宣称是 REA 反编译出的运行时调用图。详细函数关系及证据限制见 [lark-cli 调用链](2026-10-15-mmos-cli/lark-cli-callgraph.md)。

| lark-cli 组件 | mmos-cli 对应组件 |
|---|---|
| Cobra command tree + Registry | TS 命令树，来源为构建期 MMOS command manifest |
| Shortcut / typed service / raw API | `+业务快捷命令` / 类型化资源命令 / `call <已登记command-id>` |
| Factory / CredentialProvider | 每次进程调用创建 CliContext、profile、CredentialStore、HttpClient |
| API metadata 与 schema | 已有 Ninja DTO/OpenAPI + 显式 CLI 元数据 |
| user / bot | v1 仅有效 MMOS 员工委托，无自动 bot 回退 |
| scope preflight / local policy | 客户端提前提示；服务端 grant 与真实业务权限共同检查 |
| DoAPI / DoSDKRequest | 仅请求 MMOS 受控命令 API，服务端调用现有领域 services |
| confirmation_required | 普通写显式调用；指定高风险动作生成服务端确认计划 |
| JSON envelope + exit code | 稳定 JSON、request ID、可分类错误、无默认调试输出 |
| embedded Skills | 随 CLI 发布 mmos-shared、mmos-project、mmos-quotation 等技能文档 |

`call` 只接受服务端登记的 operation ID，不能传任意 URL、Python import 路径、Model、SQL 或方法名。它提供接近 lark-cli 原始层的参数完整性，同时保留 MMOS 的执行边界。

## 4. 目标调用链

```mermaid
flowchart TD
  A[员工 / Codex 等 AI] --> B[mmos-cli 命令解析]
  B --> C[manifest 参数校验与 profile]
  C --> D[员工委托凭据]
  D --> E[Django assistant 受控入口]
  E --> F[IAM 验证员工有效性与CLI grant]
  F --> G[command registry: scope / 参数 / 风险]
  G --> H[领域 services公开入口]
  H --> I[真实权限与对象范围 / 状态 / version]
  I --> J[事务 / 业务幂等 / 审批 / 审计]
  J --> K[允许输出的DTO]
  K --> L[JSON / 表格 / 文件]
```

保持现有 `/api/v1/` 默认 Session 认证。只为新增 CLI/Assistant 执行入口提供受限 Bearer 认证，不能把全站 Ninja auth 改为“Session 或任何 CLI Token 都能进”。同一命令通过友好命令、shortcut、call 调用，最后都落到同一个服务端 operation。

### 4.1 适配模块与目录

以下是 2026-10-15 设计基线中的拟新增或拟修改路径，当时尚未生成实现。当前结构由实际源码与实施状态矩阵说明。

```text
packages/mmos-cli/
  src/main.ts                  命令入口、版本、退出码
  src/runtime/                 CliContext、profile、HTTP、错误与输出
  src/auth/                    配对登录、刷新、撤销、OS凭据库适配
  src/commands/                auth/schema/skills及业务命令装配
  src/shortcuts/               +brief、+today等有界只读编排
  src/generated/               manifest派生类型；禁止手改
  skills/                     mmos-shared及按领域拆分的使用说明
  tests/                      CLI契约、进程、跨平台测试
contracts/cli/manifest.json     从服务端显式注册表导出
apps/erp-server/src/
  erp_server/command_contracts.py  无领域状态的OperationSpec类型
  modules/iam/                 CLI配对与grant、公共身份验证
  modules/assistant/          registry、dispatch、plan/execute、执行回执
  modules/annotation/         本领域CLI适配器，经services.py公开
  modules/approval/           现有待办服务与必要的类型导出
  modules/integration/        现有受控文件服务
  modules/audit/              CLI关联审计字段与受控写入服务
apps/web-admin/src/            CLI设备授权页、敏感操作确认页
```

遵守九模块约束，新增 CLI 数据归 IAM/Assistant/Audit，不新增 Django `cli` App。`assistant/api.py → assistant/services.py → annotation.services`；禁止 assistant 导入 `annotation.use_cases` 或直接保存项目 Model。

域内适配器可以使用本域 DTO 与用例，通过 `services.py` 暴露注册信息和固定执行入口。若跨模块确实需要 DTO，应由 `types.py` 显式导出；现有 `annotation/types.py` 已有该模式。不能从 assistant 直接 import 别的模块的 `schemas.py`，否则会违反现有架构测试。

### 4.2 契约生成

保留 Ninja DTO 为业务字段真相源，避免再手写一套 JSON 参数定义。新增显式 operation 元数据包含：

`command_id、cli_path、业务HTTP入口参考、输入/输出Schema、handler、scope要求、risk、字段限制、版本字段、幂等模式、确认模式、分页模式、审计动作、最低协议版本`。

例如 `quotation.create` 固定为草稿创建，复用 `QuotationCreate`，服务端限制 `submit=false`。不能让只获得“创建草稿”scope 的 AI 通过 `--data '{"submit":true}'` 同时提交审批。还要注意：现有quotation_create在旧v1项目首次报价时，即使submit=false，也可能迁移经营流程到v2并改变项目状态和版本。M2仅允许已处于v2的普通项目创建报价；旧v1项目仍在ERP页面复核该影响后处理，不能仅凭“草稿”命名把它当低风险。子项目报价跟随其立项流程，现有服务禁止其主动create/update/submit。以上限制在服务端事务中检查。

现有 OpenAPI operationId 大多含 Python 模块名，不适合作为长期 CLI 命令标识。使用显式稳定 ID（如 `project.get`），并记录到已有 operationId 的映射。后端重构函数名不应改变用户命令。

现有 `packages/api-client/src/index.ts` 是浏览器 Cookie/CSRF 工厂，不能原样当 Node Bearer 客户端。CLI 复用生成类型与 DTO 契约，建立独立传输适配器。新增 manifest 与 OpenAPI 一同在 CI 导出比对；生成代码不手改。

## 5. 为项目经营设计的命令树

命令名是拟议接口。现有 HTTP 路由只作为服务对照，CLI Token 默认不能直接调用这些浏览器路由。

```text
mmos-cli
  auth login / wait / status / logout
  profile add / list / use
  whoami | doctor | capabilities | schema | skills list/read
  requirement list/get/available/create/update/submit/claim/unpublish
  application list/get/summary/update/submit/withdraw/direct-initiate
  project list/get/history/summary/update/reassign/void/+brief
  trial list/get/summary/result
  quotation list/get/context/create/update/submit
  acceptance list/get/create/update/submit/withdraw/confirm/void
  settlement invoices/receipts/receivables/summary/billing-requests
  settlement invoice create/reverse
  settlement receipt create/allocate/reverse
  approval list/count/get/review
  file upload/download
  operation plan/get/execute/result
  work +today
  call <registered-command-id> --data @payload.json
```

树中的全部动作是目标覆盖，不在第一个版本同时开启。`schema` 返回 `availability=available|not_enabled`，而不是在 help 中把未实现命令伪装为可调用。

### 5.1 只读经营接入矩阵（分M1a/M1b交付）

下表路径均以 `/api/v1` 开头；函数来自对应模块 `services.py`。返回中的 `can_*` 只代表相应领域当前判断；另输出与 CLI grant 取交集后的 `effective_actions`，不从前端按钮倒推授权。

| 拟议命令 | 现有路由 | 公开服务 | 授权注意 |
|---|---|---|---|
| `requirement list/get/available` | GET `/annotation-projects/requirements`、`/{id}`、`/available` | requirements / requirement_detail / available_requirements | 全部需求与可承接需求不是相同范围 |
| `application list/get/summary` | GET `/annotation-projects/applications`、`/{id}`、`/summary` | applications / application_detail / application_summary | 本人及当前审核能力，不只认 PM/PMO 名称 |
| `project list/get/history` | GET `/annotation-projects/projects`、`/{id}`、`/{id}/history` | projects / project_detail / project_history | 使用 visible_projects / project_for_actor |
| `project summary` | GET `/annotation-projects/projects/overview-summary` | project_overview_summary | 不能对全表聚合后再在客户端筛选 |
| `trial list/get/summary` | GET `/annotation-projects/trials`、`/projects/{id}/trial`、`/trials/summary` | trials / trial_detail / trial_summary | get 入参是 project ID，明确命名 `--project-id` |
| `quotation list/get/context` | GET `/annotation-projects/quotations`、`/{id}`、`/projects/{id}/quotation-context` | quotations / quotation_detail / quotation_context | 保留报价范围、可操作能力和签约条件 |
| `acceptance list/get` | GET `/annotation-projects/acceptances`、`/{id}` | acceptance_list / acceptance_detail | 保留 workflow_version 与现有版本分支 |
| `settlement invoices` | GET `/annotation-projects/settlement/invoices` | settlement_invoices | 发票读取权限与项目范围 |
| `settlement receipts` | GET `/annotation-projects/settlement/receipts` | settlement_receipts | 回款读取权限与项目范围 |
| `settlement receivables` | GET `/annotation-projects/settlement/receivables` | settlement_receivables | outstanding_only 过滤留在服务端 |
| `settlement summary --project-id` | GET `/annotation-projects/projects/{id}/settlement-summary` | project_settlement_summary | can_view_finance=false 时财务字段保持 null，不转成0 |
| `settlement billing-requests` | GET `/annotation-projects/billing-requests` | billing_requests | 复用开票请求范围 |
| `approval list/count/get` | GET `/approvals/todos`、`/count`、`/{id}` | todos / todo_count / todo_detail | 待办、已办、我发起分别使用原tab参数 |
| `file download` | GET `/integrations/files/{id}/download` | integration.download_file | 重新校验项目及purpose，返回流，不暴露storage_key |

参考：[项目路由](../../../apps/erp-server/src/modules/annotation/api.py)、[报价路由](../../../apps/erp-server/src/modules/annotation/quotation_api.py)、[验收路由](../../../apps/erp-server/src/modules/annotation/acceptance_api.py)、[结算路由](../../../apps/erp-server/src/modules/annotation/settlement_api.py)、[待办路由](../../../apps/erp-server/src/modules/approval/api.py)。

客户列表并非普通 PM 可随意读取：`customers` 要求 `annotation.manage_customers`。给需求创建提供客户选项时，应复用业务 options 服务，而非给所有人授权客户管理列表。客户虽已移到前端财务菜单，后端仍归 annotation；CLI 友好分组可以不同，不为命名搬迁领域模型。

### 5.2 第二交付：受控写入

| 命令 | 已有服务 | 开放条件 |
|---|---|---|
| `requirement create/update` | save_requirement | DTO、字段范围；update保留version；无业务幂等的create先补命令回执 |
| `requirement submit` | submit_requirement | 独立submit scope、当前版本与业务必填字段 |
| `requirement claim` | claim_requirement | 一次业务动作返回立项申请，不再调用第二次create |
| `application update/submit/withdraw` | save_application / submit_application / withdraw_application | M2仅普通申请；子项目必须走专用服务；保留exclude_unset、version |
| `quotation create/update/submit` | quotation_create / quotation_update / quotation_submit | 仅普通项目；create固定草稿且M2仅v2项目；submit独立scope；保留业务idempotency_key |
| `acceptance create/update/submit/withdraw` | acceptance_create / acceptance_update / acceptance_submit / acceptance_withdraw_v2 | 不绕开已有workflow版本与角色判断 |
| `project update` | update_project | 限定基础资料或进展字段，不能由通用update变成改派/作废 |

用户侧流程示例（未来 CLI）：

```powershell
mmos-cli requirement available --limit 20 --json
mmos-cli requirement get --id 101 --json
mmos-cli requirement claim --id 101 --data @claim.json --dry-run
mmos-cli requirement claim --id 101 --data @claim.json --idempotency-key claim-101-001
mmos-cli application get --id 203 --json
mmos-cli application submit --id 203 --data @submit.json
mmos-cli approval list --tab PENDING --json
```

其中 ID 是示例。payload 字段、版本和枚举必须由 `schema` 查询，不能从示例猜业务默认值。立项批准后创建项目并进入试标是已有领域事务，CLI 不自行创建空项目再补关联。

此经营链描述普通项目。新合入子项目有独立立项/继承/报价规则，`requirement_id`可能为空；`project_type=SUBPROJECT`和`non_applicable_stages`必须保留。`project +brief`按其阶段标记跳过不适用的需求/试标，返回not_applicable，不能当缺数据后补建普通流程。

具体地，子项目审批通过直接创建OPERATING、经营流程v2项目，并生成SUCCEEDED的SUBPROJECT来源报价；不走普通试标和主动报价。读取保留parent_id以及报价的project_type/source_type/source_application_id，子项目申请不能套用普通申请写命令。

### 5.3 第三交付：高风险经营动作

| 动作 | 复用入口 | 建议门禁 |
|---|---|---|
| 审核立项/报价/验收 | approval.review_todo | ERP 页面确认本次决策，继续执行现有不能自审/轮次/任务状态约束 |
| 直接立项、改派、作废 | direct_initiate_application / reassign_project / void_project | 独立scope、目标影响预览、版本绑定确认 |
| 遗留v1验收确认、零额完成 | acceptance_confirm / complete_zero_request | confirm只适用v1；零额完成按原业务状态。展示金额/凭据/后续开票影响，再确认 |
| 发票、回款、分配、冲销 | settlement_* 公开服务 | 金额字符串、证据、幂等/版本、ERP确认页 |
| 项目结算与关闭 | project_delivery_action | 按action拆成独立CLI operation；不开放任意action透传 |

统一 `delivery-action` 现在有 START、PAUSE、RESUME、SETTLE、CLOSE 等动作，不能给一个宽泛 `project:write` scope 就让调用者修改 action 完成关闭。服务端必须由 command ID 固定 action。相似地，审批 APPROVE 与 RETURN 按真实动作校验，而不是只检查“能调用 review”。

验收不能混用v1/v2：现有acceptance_confirm和acceptance_void对v2明确返回409，新版不再走客户确认/作废；acceptance_withdraw_v2也有自己的状态条件，不是任意版本的通用撤销。命令schema说明版本边界，实际对象的effective_actions只列当前可用动作。

审批还必须按真实任务类型约束。新HEAD的review_todo除普通立项/报价/验收，还能处理PROJECT_OUTPUT_BACKFILL、PROJECT_MONTHLY_ATTENDANCE和子项目立项。M3经营首批仅允许明确注册的普通立项、普通项目报价和项目验收审核；服务端读取任务及关联对象决定类型，不能信任客户端type。对PROJECT_INITIATION还需检查application.project_type。其他类型可在授权范围内展示待办，但effective_actions标为未开放CLI审核。每个类型/决策拥有具体scope，通用review/call不能扩大范围。

后续扩展已有明确入口：`subproject parent-options/inheritance/create/submit/withdraw`对应subproject_*公开服务；`output records/summary/jobs`对应output_*服务；`attendance roster/effective/history`对应monthly_attendance_*服务；`group status`对应integration.project_group_result。它们不是空规划，但先不纳入M2写入范围。子项目创建应复用inheritance_token、parent_version和UUID幂等键，不能复制主项目记录模拟。

M1待办读取定义为员工当前全部可见待办，保留最新详情union（包括出勤详情可为null）；不在客户端删掉新类型后保留原count。M3审核仅开放上文明确类型。新TodoReview中的UUID幂等键按类型校验，不能全局放宽成任意字符串。

项目审核还可能在事务提交后排入外部项目群事件；确认页应说明该后续影响。建群或通知失败不回滚已经成功的ERP业务；显示独立失败/等待状态，而不是重做审核。

组织、人员查询后续可接；任职、权限配置、目录导入/账号开通、飞书同步、薪资不随第一版经营命令一起开放。后台 `apply_assignment_approval` 等不带员工 actor 的可信入口永远不由“扫描 services 导出”自动注册。

## 6. 员工登录：沿用飞书 SSO，增加 MMOS 设备委托

当前 MMOS 是飞书 OAuth 客户端，并不是 OAuth 授权服务器。建议实现一个有限的 MMOS CLI 配对协议，借鉴 Device Flow 的发起/浏览器确认/轮询交互，不把有限内部协议宣传为完整 OAuth 服务。

```mermaid
sequenceDiagram
  participant C as mmos-cli
  participant I as IAM
  participant W as ERP浏览器页面
  participant F as 飞书SSO
  C->>I: 创建配对请求（请求scope、客户端版本）
  I-->>C: request_id、短期轮询秘密、验证页面地址
  C->>W: 展示链接/二维码
  W->>F: 未登录时走现有SSO
  F-->>W: 现有Session登录完成
  W->>I: Session+CSRF确认设备及scope
  I->>I: 验证身份与授权上限
  C->>I: 使用本地轮询秘密领取结果
  I-->>C: 短期access token与可撤销grant
```

拟议端点：

| 端点 | 身份 | 用途 |
|---|---|---|
| POST `/api/v1/iam/cli/device-requests` | 无员工身份，有限速 | 创建短时请求，不能取得业务数据 |
| POST `/api/v1/iam/cli/device-requests/{id}/token` | 配对秘密 | 轮询和一次性领取凭据；秘密不放URL |
| GET/POST `/api/v1/iam/cli/device-requests/{id}/consent` | 现有Session；POST必须CSRF | 显示设备和scope并确认/拒绝 |
| POST `/api/v1/iam/cli/tokens/refresh` | 轮换refresh凭据 | 续签仍在有效委托期内的access token |
| GET `/api/v1/iam/cli/session` | CliBearer | whoami、grant范围与过期信息 |
| POST `/api/v1/iam/cli/logout` | CliBearer | 撤销当前CLI grant并清本地凭据 |

浏览器页面用 `/cli/authorize`，登录返回此站内页面，适配 `safe_return_to`（现有逻辑拒绝 `/api/` 返回地址）。Token 不经 URL、二维码、浏览器 localStorage 或终端日志传递；CLI 的 `--no-wait` 仅输出 request ID/验证地址，轮询秘密保存在本地 OS 凭据库，`auth wait --request-id` 从本机读取。

已确认首版策略：配对请求5分钟、access token15分钟、grant及refresh最长8小时且不无限滑动；access到期不得超过grant截止时间。这不是现有系统默认。刷新轮换与并发锁一次实现；同 key 重用或委托撤销后拒绝。服务端存 token hash；Windows 用系统凭据库/DPAPI，生产不默认降级明文文件。

IAM 抽取 `validate_interactive_identity` 公共逻辑，保留 current_actor 中的飞书应用/tenant允许名单、有效LoginGrant、员工号绑定、非integration principal、User active、auth_version、离职cutoff检查。CLI 每次请求调用它；不能凭token里的user_id直接构造“已登录员工”。Session验证与CliBearer各自取得凭据，共享同一有效性判断。

CliBearer在受控入口同时建立明确 actor/request.auth；需要 request.user 的兼容代码也必须设置为同一主体。拒绝同一个执行请求同时带Session与Bearer，避免认证顺序产生主体混淆。CLI token不能用于业务浏览器路由，也不能用于设备授权或敏感确认页面。

退出语义明确：普通Web退出仅退出当前浏览器；CLI logout撤销当前grant；“退出所有设备”显式撤销用户所有grant。停用/离职/auth_version变化必须使所有CLI访问失效，不依赖用户主动logout。后端撤销失败时不能显示“已远端撤销成功”。

MMOS存在飞书tenant身份及公司/部门范围，但当前代码不能据此推断所有业务表都是多租户SaaS模型。profile绑定部署实例ID与受信base URL；业务公司/项目范围继续由当前领域服务判断，不新造一个万能 `--tenant` 过滤器。

## 7. 服务端授权与参数约束

```text
可执行 = 当前员工身份有效
      ∩ CLI grant尚有效且包含本次operation scope
      ∩ 当前部署已开放该operation
      ∩ 领域操作权限
      ∩ 当前对象与字段范围
      ∩ 当前状态机/版本/审批条件
```

grant是额外上限，员工即使是superuser也不能超出grant。功能权限检查不等于对象权限；`business_has_permission` 没有 owner_person_id 时只判断功能，最终必须仍调用 project_for_actor、operation_rows、people_filter 等领域范围入口。

初始scope按操作分组，例如 `project:read`、`requirement:read`、`requirement:draft`、`requirement:submit`、`requirement:claim`、`quotation:read`、`quotation:draft`、`quotation:submit`、`acceptance:read`、`settlement:read`、`approval:read`。敏感写用更具体scope，如 `settlement:receipt:create`、`settlement:invoice:reverse`。scope不取代 `annotation.create_settlement_invoice` 等真实权限及其依赖。

不要把角色名写死为 PM/PMO，不复制一次登录时的权限快照持续使用。沿用 IAM 当前 LEGACY/GRANULAR 模式、allow减deny、人员绑定与组织资格。

查询输出显式批准CLI字段并沿用领域字段可见性；Web DTO新增字段不得自动进入CLI输出。`can_view_finance=false`、金额为null表示不可见，不表示金额为零；快捷汇总不得把不可见金额参与加总。`--jq/--fields` 仅做显示筛选，无法代替服务端脱敏。下载在实际读取时重新校验项目和文件purpose，不缓存长期TOS直链。

文件operation的grant与manifest还须限定purpose。经营首版只开放经评审的SIGNING/PROFIT/EVIDENCE/ACCEPTANCE用途；新OUTPUT用途有独立产出权限且仅支持CSV/XLSX，不能用通用file:upload/download scope顺带开放。读取不可见OUTPUT文件时不泄漏其元数据。

未来开放产出/考勤时，不应统一强加project:read作为前提：当前这组权限刻意不依赖普通project-read，使用其自身PM/PA范围服务。领域权限依赖由现有IAM/服务定义，CLI不凭命令名字自行推导。

## 8. 确认、业务审批和幂等

### 8.1 两种不同的确认

现有 HR 任职 `preview_token` 已绑定actor、参数摘要、assignment_version、授权stamp，5分钟有效；这可借鉴为执行一致性样板。但AI能自行取得preview_token，因此它不是人工同意证明。

拟新增 `assistant.CommandPlan` 仅在敏感动作需要：标准化command ID/参数摘要、对象版本、grant、actor、过期时间、确认状态。由现有ERP Session页面展示影响并确认。CLI只能读取计划状态、申请执行，不能用CliBearer把计划标为confirmed。

确认门禁在统一dispatch强制执行：注册为需要计划确认的operation，经普通invoke、call或shortcut进入时一律返回confirmation_required；不能选择另一入口跳过。execute只使用服务端保存的command、规范参数和版本，不接受替换payload。首次执行必须在锁内验证同actor/grant、confirmed、未过期、未消费，并把计划消费与业务提交放在同一事务。

**操作确认不代替业务审批。** 例如报价提交仍生成原有待办，审批人仍走 `review_todo`，保持既有不能自审、轮次和角色约束。不能用一次CLI设备授权批准今后所有财务动作。

首版基础写入不一律增加审批流程；指定敏感动作才要求页面确认。若AI同时被授予浏览器控制能力，不能声称页面点击天然证明人类在场；需要人类控制的再次认证或企业批准机制时，另接SSO增强校验。

### 8.2 执行顺序

公共前置：`认证 → grant检查 → DTO及固定字段检查 → 当前授权范围校验 → 原子事务内锁定幂等记录`，然后分两支：

- 已成功且digest相同：重新验证当前对象读取权限后返回执行结果引用，不再要求原version匹配或原计划仍未消费；不得再次产生业务副作用。
- 未执行：锁定计划与目标，检查当前权限、原version、状态及确认有效性，调用领域服务，原子写入审计关联/回执并消费计划，提交后继续原有on_commit任务。

同键不同digest直接冲突；同步事务未提交时不承诺可查询RUNNING状态，并发等待超时返回EXECUTION_OUTCOME_UNKNOWN。该分支设计复用当前任职/目录导入的回执模式，避免成功动作导致版本递增后，正常重放反而错误报409。

计划不应通过“执行真实业务后rollback”来预览；那可能触发文件等外部副作用。需要预览的领域动作提供纯校验/影响描述入口，真正执行仍完整复验。

同一幂等键+不同参数返回409；同键同参数先验证当前主体/对象权限再返回结果引用。业务幂等键格式与作用域逐命令登记；兼容时直接透传，不兼容时经显式适配器稳定映射，禁止重试换键。对尚无领域幂等的同步DB写操作，可以在assistant内用外层事务使回执与领域提交原子化；跨外部副作用的动作在明确重试语义前不开放自动重试。

收到409不能自动读最新version再重放原写入；这会覆盖期间人工修改。网络超时也不能盲目再次创建，先按幂等键查执行结果。结果回执使用对象引用并重新授权读取，避免返回已失去权限时缓存的敏感响应。

金融金额始终用十进制字符串。现有 `SettlementMoney` 拒绝float/bool，限制两位小数；CLI不能用JS Number解析再传回。报价单价有不同精度，按实际schema保留，不统一截为两位。

## 9. 服务端命令协议与客户端体验

拟议受控端点：

```text
GET  /api/v1/assistant/commands
GET  /api/v1/assistant/commands/{command_id}/schema
POST /api/v1/assistant/commands/{command_id}/invoke
POST /api/v1/assistant/plans
GET  /api/v1/assistant/plans/{plan_id}
POST /api/v1/assistant/plans/{plan_id}/confirm   # Session+CSRF专用
POST /api/v1/assistant/plans/{plan_id}/execute
GET  /api/v1/assistant/executions/{execution_id}
```

invoke以命令语义识别read/write，不能因HTTP是POST就推断风险。文件上传/下载使用专门的流式受控适配端点，入口仍检查operation注册与grant，再调用integration.services。不能通过通用JSON接口把整个文件base64装进模型上下文。

客户端统一选项：`--profile`、`--json`（默认）、`--format table`、`--data @file/-`、`--dry-run`、`--limit`、`--page-all`、`--max-pages`、`--output`、`--idempotency-key`。limit边界沿用业务Schema，分页上限默认有界。更新时间必须携带时区；版本值显式保留；仅发送明确设置的PATCH字段，保留false/0/null与“未提供”的区别。flag与JSON内同一字段（尤其idempotency_key）值不同则拒绝，避免无提示覆盖。

`--dry-run` 只做本地参数与请求预览；敏感动作在线预览用plan接口；普通写入首版不提供通用在线预检，执行时完整校验。`--yes`若保留，仅跳过本地提示，绝不代替服务端confirmation。

输出例（示意）：

```json
{
  "ok": true,
  "command": "project.get",
  "data": {"project_id": 123, "version": 7},
  "meta": {"request_id": "server-generated", "contract_version": "1"}
}
```

```json
{
  "ok": false,
  "error": {
    "type": "state_conflict",
    "code": "VERSION_CONFLICT",
    "retryable": false,
    "hint": "重新读取对象并复核变更"
  },
  "meta": {"request_id": "server-generated"}
}
```

现有业务错误主要是 `{detail}` 与HttpError，不能靠中文字符串猜机器码。先对接入的业务异常增加可选稳定code，并保持浏览器兼容；未分类409退化为STATE_CONFLICT，不伪造更精确诊断。

建议CLI退出码：0成功，2参数，3需登录，4权限或scope拒绝，5状态/版本冲突，6传输/服务暂不可用，10需确认，11异步处理中。stdout只放机器结果或指定格式，诊断写stderr，update提示不污染JSON。客户端禁止跨origin转发Authorization，profile目标改变必须重新配对。

`schema`离线可读随包manifest，在线校验服务端schema版本。服务端契约不兼容时拒绝写入并提示升级，不盲目运行旧字段。客户端缓存能力只用于提示，不能缓存最终授权。

## 10. 面向AI的快捷命令与Skills

M1b提供以下只读组合：

- `project +brief --id`：项目详情、试标、报价上下文、验收与结算摘要；各部分独立授权，明确不可见/未启用，不能暗中扩大scope。
- `work +today`：本人可见待办及经营摘要；不读取全员再由AI挑选。
- `settlement receivables --outstanding-only`：直接复用服务端应收投影；不让AI自行用二进制浮点重算金额。

随包提供 `mmos-shared`、`mmos-project`、`mmos-quotation`、`mmos-acceptance`、`mmos-settlement`、`mmos-approval`。技能写明先schema、先查询、精确ID、版本冲突停止、幂等键复用、何时回ERP确认、哪些字段不可猜。文档对AI有指导作用，实际限制仍由服务端执行。

一期不做通用自动审批Agent、不接LLM SDK、不建设任意插件运行时；这些都不是获得 lark-cli 使用效果的必要条件。

## 11. 最小技术数据与审计改造

只列技术概念，模型最终字段在实施评审时确定，不猜新的业务字段或审批节点：

| 归属 | 技术记录 | 核心责任 |
|---|---|---|
| IAM | CliDeviceRequest | 一次性配对、hash秘密、到期、状态、确认员工、轮询限速 |
| IAM | CliGrant / CliToken | 员工身份、auth_version、实例、scope、refresh轮换、撤销 |
| Assistant | CommandPlan | 指定高风险动作的参数/对象版本绑定及Session确认 |
| Assistant | CommandExecution | operation、grant、幂等键、digest、状态、结果引用 |
| Audit | CLI关联上下文 | request_id、command_id、execution_id、grant_id、可信客户端来源 |

现有 BusinessOperation 不可变但缺上述CLI关联字段；新增字段用新migration，保留既有记录和动作/字段白名单。领域服务继续写原业务审计，assistant写命令执行记录；利用显式上下文/受控ContextVar关联，跨请求必须清理。客户端传来的actor_type和request-id不能当可信来源，沿用 RequestIdMiddleware 的服务端ID。

不能把token、session、完整审批载荷、工资/身份证/简历写入命令日志。CLI没有本地审计日志不应影响服务器审计；本地日志不作为业务审计依据。

## 12. 实施阶段与验收

### M0：契约与授权基础

建立显式命令注册、manifest导出、IAM共同身份验证、设备配对和撤销；实现auth/profile/whoami/schema/doctor。新增技术model必须走migration，浏览器Session回归不变。

验收：禁用员工、auth_version提升、离职cutoff、身份绑定失效、错误部署实例均拒绝；CLI token无法进入未登记浏览器API；Session+Bearer混用拒绝；manifest未知字段和未知command拒绝。

### M1a：最小可用只读版

仅接 project list/get、quotation context，以及对应schema和最小Skills。M0同时用project.get打通真实领域鉴权，不只验证health。M1a验收后交付0.1.x内部固定版本。

验收：配对到真实查询的完整链路、scope拒绝、对象越权、权限实时撤回、未知枚举、中文路径和机器输出。其余只读经营查询、文件及两个shortcut放入M1b。

### M1b：扩展只读经营版

按5.1接需求/申请/项目/试标/报价/验收/结算/待办，补两个只读shortcut和对应Skills。M1a交付第一可用版本0.1.x，M1b延续该版本线，安装使用内部分发源与固定版本，不在本次设计中发布包。

验收：相同数据、查询条件、领域权限且grant允许操作时，Web与CLI共同公开字段及列表/数量一致；all_except_self和人员deny生效；财务不可见保持null；客户字典不意外获得manage_customers权限；普通/子项目及新待办union正确解析；不适用阶段不补建；分页与文件下载有界；UTF-8、中文路径、Windows参数数组均正常。

### M2：草稿和提交版

先以requirement.create完成单写操作的幂等与恢复验收，再逐项加入5.2其他写动作及受控文件上传（下载在M1b）；补缺失幂等与审计关联，不复制领域状态机。风险上限由注册表和服务端grant共同控制。

验收：同键同请求无重复，同键不同请求409；丢失响应可查询；409不自动覆盖；`quotation.create submit=true`拒绝；M2不能通过旧v1项目创建草稿隐式迁移经营流程或对SUBPROJECT主动报价；PATCH未提供字段不被清空；文件用途和项目匹配且不能切换为未授权OUTPUT。

### M3：敏感经营动作

上线Session确认页和单次计划执行，再逐项开放审核、改派、作废、验收确认、发票/回款及冲销。保留已有业务审批，不新建BPMN。

验收：首次执行的参数替换、过期、换员工、换grant、对象版本变化、权限撤回均拒绝；invoke/call不能跳过确认或改任务类型进入未开放审批。拒绝再次消费计划产生副作用，但同键同请求在当前授权有效时允许返回成功回执；审批任务不能自审；操作成功但通知失败仍返回业务成功和独立通知状态。

提交前运行 pnpm verify:static；修改检查工具时另跑 pnpm verify:test-tools。报告区分局部、本地完整和指定提交远端CI，未完成不得声明通过。后端改动按AGENTS运行 Ruff、pytest、manage.py check、Migration漂移检查；契约修改执行 `pnpm api-client:generate` 与 `pnpm contracts:check`；CLI补typecheck/单元/子进程测试；新增页面跑前端检查与关键Playwright。新增权限用隔离测试数据库验证，不用真实业务数据演示写入。

当前不提供固定人天承诺：复杂度主要取决于CLI凭据协议、共享身份校验回归、高风险确认与幂等缺口，而不是命令数量。每阶段先以验收条件控制范围，再根据实现任务估时。

## 13. 评审结论与剩余决策

本方案已经按用户选择聚焦项目经营，建议先落实 M0+M1a，再扩展M1b。设计默认员工本机运行CLI、AI通过同一工具调用，生产使用HTTPS，CLI 按操作类型最小授权，对象范围覆盖员工实时可见的全部对象，不宣称按项目隔离。若未来改为集中式多员工Agent平台，必须为每次调用创建独立员工上下文，禁止全局缓存一个CredentialProvider供多人使用。

委托范围、Session确认强度、凭据有效期，以及配对/刷新响应丢失后重新登录授权的取舍，均已由用户确认。方案评审通过后再编制具体开发任务并实现。

证据附件：[lark调用关系](2026-10-15-mmos-cli/lark-cli-callgraph.md)、[192项API清单](2026-10-15-mmos-cli/api-inventory.csv)、[源码基线](2026-10-15-mmos-cli/evidence-summary.json)。


## 14. 审阅后补充的实施契约

本节细化前文原则；以下为推荐实现约束，不是已实现事实。第2、3、5节保留为原稿基线接入证据。实施每个命令前，在接入记录中复核目标提交、公开服务、scope、字段、版本、幂等、确认方式与测试；未核验不得开放。

### 14.1 注册表与输出契约

handler只保存在服务端注册表，不导出公开manifest。注册表仅做固定映射和执行策略；状态机和对象授权仍在领域服务，特殊适配使用显式函数，不增加表达式引擎。

复用Ninja业务类型及校验规则，但显式批准CLI输入输出字段。区分协议版本、operation_revision和部署availability。破坏性字段、枚举或执行语义变更提升命令修订；写入须提交受支持修订，否则副作用前拒绝。兼容新增响应字段可忽略，未知枚举保留原值，不推导写动作；未知待办类型只能展示安全通用字段。effective_actions是当前快照候选动作，不保证后续成功。

### 14.2 配对、刷新与撤销恢复

已由用户确认：配对或刷新成功但响应丢失时，首版接受重新登录授权。采用故障后重新配对方案，不保存可重放的明文凭据响应。

- 配对状态PENDING、APPROVED、DENIED、EXPIRED、CLAIMED，确认与领取原子转换。并发领取仅一次成功。稳定错误码包括AUTHORIZATION_PENDING、ACCESS_DENIED、EXPIRED_REQUEST、ALREADY_CLAIMED；轮询返回最小间隔并限流。
- 配对页面显示部署、员工、scope、全部实时可见对象范围，以及与终端对应的核对码。不能自动批准；客户端设备名不作为可信设备身份。
- 领取成功但响应丢失，不重发秘密。新增受限cancel端点，原轮询秘密在请求有效期内只能取消所属请求并撤销其grant；随后重新配对。超过有效期通过员工Session设备管理撤销残留grant。
- 客户端按部署实例和grant取得跨进程刷新锁，锁内重读凭据，再刷新并原子保存。服务端事务保证refresh仅消费一次；旧refresh重用返回REFRESH_REUSED并撤销所属grant，停止重试并重新配对。该简单方案不能区分响应丢失与盗用，正常故障也可能要求重新登录。
- 刷新成功但本地保存失败必须明确报错，不降级明文、不循环重试旧凭据。服务端只存token hash。
- logout允许有效access或当前有效refresh二选一；refresh只能撤销所属grant，不获得业务能力。无有效凭据时使用Session设备管理。M0增加本人设备列表、指定grant撤销及全部撤销；远端失败不得显示撤销成功。

M0新增验收：并发领取、领取响应丢失、并发刷新、刷新响应丢失、本地保存失败、access过期后撤销，以及拒绝/过期请求不能签发凭据。

### 14.3 幂等和并发

首版只承诺同步同数据库业务与回执原子提交，不引入后台租约或可见RUNNING状态。不满足此前提的操作必须单独设计后再开放。

- 唯一约束为部署内(actor_id, command_id, idempotency_key)。grant记录审计关联但不进唯一键，避免重新授权后重复执行。当前grant必须允许该命令，未消费计划仍须匹配原grant。
- 首次创建记录的竞争依靠数据库唯一约束和savepoint处理，不能仅锁定尚不存在的记录。锁顺序为幂等记录、计划、领域对象；接入时验证与领域既有锁顺序兼容。
- digest包含command修订、规范参数、版本及固定字段；区分缺省/null，金额不经浮点；不含认证秘密或request ID。
- 每个写operation声明键格式、长度、必填性和领域映射；需要UUID时严格校验。稳定映射必须验证作用域和无碰撞，不能每次重试重新生成。
- 成功重放验证当前身份、scope和结果读取权限，不再要求原version或已消费计划有效。不可读结果不泄漏内容，不得再次执行。
- 新增POST /api/v1/assistant/executions/lookup，按当前员工、command_id与idempotency_key查询。未查到返回NOT_OBSERVED，不证明从未执行；客户端可显式使用同键同参数重发，由唯一约束串行化，不自动换键。
- 提交前中断整体回滚；提交后响应丢失可查成功回执。锁等待超时/网络超时返回结果未知，不伪称确定处理中。同步结果未知使用退出码6及EXECUTION_OUTCOME_UNKNOWN；11仅用于真实可查询异步任务。
- 首版不自动清除成功回执的最小防重信息，不因grant到期删除。未来清理先设计防重墓碑或过期拒绝机制，不能使旧键成为新操作。
- 外部副作用沿用领域幂等和on_commit，业务结果与通知状态分离；不宣称必然送达。需要可靠补投的动作在独立恢复机制可用后开放。

M2新增验收：并发首次写入、锁超时、提交前后中断、无execution_id时查回执、换grant重试、不同digest冲突、UUID校验和权限撤销。

### 14.4 确认计划绑定

计划增加operation_revision、服务端规范参数和领域预览返回的关联版本/前置条件。确认页只能使用服务端保存内容，不能信任CLI自报影响。相关对象、命令语义或政策变化须重新生成并确认；不相关部署变化无需使所有计划失效。

M3新增验收：关联版本变化、命令修订变化、同计划不同键并发不重复执行。Session确认不称真人认证，不增加再次认证依赖。

### 14.5 文件、组合结果与分页

下载使用临时文件，成功后原子落盘，失败清理；服务端文件名只展示、不决定本地路径。拒绝路径穿越，默认不覆盖已有文件，显式覆盖才替换。流端点接入前确定大小上限和连接/空闲/总超时，未配置不得开放。

上传与业务绑定分离时，integration区分已绑定/未绑定文件；清理仅处理超期且无有效引用的文件。生命周期和保留期在M2文件接入前确认，确认前不开放上传。

shortcut每部分标记ok/forbidden/not_applicable/unavailable/error；主对象无权限整体拒绝，不能通过子查询泄漏存在性。主对象成功、部分失败时partial=true。多个查询不是一致快照，每部分带读取时间及可用版本。

分页返回has_more、truncated、pages_read及可用下一页参数；达到max-pages不能伪装全量。部分失败或截断使用退出码12并保留可用数据。

### 14.6 M2上传生命周期确认（2026-11-12）

用户确认采用自动发现待清理文件、人工确认删除。仅CLI新上传文件纳入候选发现，默认上传超过24小时且无有效业务引用时列为候选，已绑定文件排除。发现和标记不删除文件。删除须经过ERP Session+CSRF确认，执行前复核当前权限与引用，CLI Bearer不能自行确认。现有上传reservation技术失败恢复保持原行为。外部存储删除必须具备可恢复状态、有限重试、幂等及审计，保留防重记录。该确认称Session确认。

### 14.7 2026-12-10 全业务域扩展落地记录（v0.2.0 / Phase 0–5）

- 在保持原设计第 6–11 节与 14.1–14.6 节所有安全约束（实时员工权限、独立 scope、单库原子幂等、高危 ERP Session 确认、无 `--yes` 绕过）不变的前提下，已完成全部 8 个运行时业务模块（`annotation`、`approval`、`organization`、`payroll`、`hr`、`integration`、`iam`、`audit`）的显式命令注册与契约导出（累计 682 条命令、215 个独立 scope、19 项内置技能）。
- `assistant/registry.py` 仅导入各业务模块公开 `services.py`，延续严格模块边界；新增通用流式下载/导出与通用 multipart 上传（含可选文件支持）端点，并引入 `RESTRICTED_READ_SCOPES` 将 5 项高敏 PII 只读 scope 强制排除在 `all:read` 与分域读预设之外。
- 明确排除系统健康/根路由、OAuth/登录/CLI 自管理、外部签章与飞书回调、测试时钟/模拟桩及免登录公开签退入口；所有已停用旧协议（如旧开票/回款/旧现金台账/旧通讯录 `open_id` 裁决）以 `not_enabled` 保留可发现契约。
- Phase 6 已将客户端 `CredentialStore` 抽象为可插拔 `CredentialBackend`：保留 Windows CurrentUser DPAPI（v1 密文格式兼容），并新增 macOS Keychain（`/usr/bin/security -i` stdin 写入 256-bit 封装密钥 + AES-256-GCM AAD 密文）与 Linux Secret Service（`secret-tool` stdin 写入 + AES-256-GCM AAD 密文），按 `resolve(MMOS_CLI_HOME)+profile+origin` 隔离且无可用安全后端时 fail-closed，绝不降级明文。macOS/Linux 路径已在 Windows 通过协议级单测验证，真实 macOS/Linux 宿主验收待对应环境执行。

