# 项目生命周期与状态流转

## 当前决策

项目生命周期由 `Project.status` 表达。当前新流程统一使用以下链路，旧状态只保留读取兼容：

```text
新需求池 → 承接申请 → PMO 审核通过 → TRIAL（试标中）
TRIAL → QUOTING（试标通过，报价中）
TRIAL → RETROSPECTIVE（试标失败，复盘中）→ ENDED（提交失败复盘，项目结束）
QUOTING → ESTABLISHED → OPERATING → ACCEPTING（最终验收中）→ SETTLING → CLOSED
```

新流程项目必须经过需求承接和 ERP 内部固定 PMO 审核，不得通过旧创建接口绕过。审核通过后以同一服务端时间创建项目、试标和审核事实。当前 PM 或 PMO 登记试标通过后项目进入报价中；登记失败后进入复盘中，提交失败复盘即结束项目。旧状态仅用于历史读取，不再产生新的待试标、作废或取消项目。兼容模式的直接创建入口若仍被调用，也直接创建 `TRIAL` 和进行中的试标记录。

## 状态字典

| 编码 | 中文 | 语义 | 当前能力 |
| --- | --- | --- | --- |
| `WAITING_TRIAL` | 待试标 | 旧直接创建入口产生的存量状态 | 仅历史兼容读取 |
| `TRIAL` | 试标中 | PMO 审核通过，试标作业已开始 | P3/P4 已开放 |
| `TRIAL_SUCCEEDED` | 试标成功 | 历史中间态，新记录不进入 | 仅历史兼容读取 |
| `TRIAL_FAILED` | 试标失败 | 历史中间态，新记录不进入 | 仅历史兼容读取 |
| `RETROSPECTIVE` | 复盘中 | 失败结果已登记，等待填写失败复盘 | 已开放 |
| `ENDED` | 试标失败已结束 | 失败复盘已完成，不允许重新试标 | P4 已开放终态 |
| `QUOTING` | 报价中 | 试标通过，出现在报价管理列表；报价填报尚未开放，PMO 可登记审核与客户确认资料 | 已开放 |
| `ESTABLISHED` | 已立项 | 已登记报价内审与客户确认资料 | 已开放 |
| `OPERATING` | 进行中 | 交付执行与分期验收、开票、回款并行 | 已开放 |
| `ACCEPTING` | 最终验收中 | 全部交付范围已提交，等待最终验收完成 | 已开放 |
| `SETTLING` | 结算中 | 全部有效批次及最终验收通过，等待经营结清 | 已开放 |
| `CLOSED` | 已结项 | 验收、开票、应收结清、预收分配与归档证据检查完成 | 已开放终态 |
| `VOIDED` | 已作废 | 旧流程试标前作废记录 | 仅历史兼容读取，功能已下线 |
| `CANCELLED` | 已取消 | 旧流程或预留取消记录 | 仅历史兼容读取，功能已下线 |

`DRAFT` 不是新项目状态，只能作为历史 `is_legacy=true` 数据的存量值。`ACTIVE/INACTIVE` 属于客户、人员、需求等主数据的启用状态，不属于项目生命周期。`is_legacy` 是历史隔离标记，也不是状态。

新项目正式状态为 `TRIAL`、`RETROSPECTIVE`、`ENDED`、`WAITING_QUOTE`、`QUOTING`、`ESTABLISHED`、`WAITING_START`、`OPERATING`、`PAUSED`、`STAGE_DELIVERED`、`FINAL_DELIVERED`、`ACCEPTING`、`SETTLING` 和 `CLOSED`。`WAITING_TRIAL`、`TRIAL_SUCCEEDED`、`TRIAL_FAILED`、`DELIVERY_COMPLETED`、`VOIDED`、`CANCELLED` 不进入新建、流转和普通筛选。

`APPLYING` 不是项目状态。新流程在项目创建前由 `ProjectInitiationRequest` 保存 `EDITING / SUBMITTED / RETURNED / APPROVED / WITHDRAWN` 申请状态；只有审核通过才创建项目。历史 `WAITING_TRIAL` 项目不再补写新的审核事实。

## 允许的状态转移

| 起点 | 终点 | 触发事件与条件 | 当前 |
| --- | --- | --- | --- |
| 无 | `TRIAL` | 新申请经 PMO 审核通过，或兼容模式直接创建；项目、试标和审核事实原子写入 | 开放 |
| `WAITING_TRIAL` | `VOIDED` | 旧项目作废记录 | 已下线 |
| `WAITING_TRIAL` | `TRIAL` | 旧项目进入试标的命令尚未提供 | 已下线 |
| `TRIAL` | `QUOTING` | 当前 PM 或 PMO 登记通过，系统记录时间和不可变结果版本 | 开放 |
| `TRIAL` | `RETROSPECTIVE` | 当前 PM 或 PMO 登记失败，等待提交复盘 | 开放 |
| `QUOTING` | `RETROSPECTIVE` | PMO 在复盘完成前更正为失败，保留结果版本 | 开放 |
| `RETROSPECTIVE` | `QUOTING` | PMO 在复盘完成前更正为成功，保留结果版本 | 开放 |
| `RETROSPECTIVE` | `ENDED` | 当前 PM 或 PMO 提交失败原因和复盘内容，系统写入结束日期 | 开放 |
| `QUOTING` | `ESTABLISHED` | PMO 登记报价内审和客户确认资料链接 | 开放 |
| `ESTABLISHED` | `OPERATING` | PM/PMO 确认开始执行 | 开放 |
| `OPERATING` | `ACCEPTING` | 确认全部交付范围已提交，存在已提交的最终批次且无草稿或整改批次 | 开放 |
| `ACCEPTING` | `OPERATING` | 最终批次被内部或客户退回，或 PM/PMO 主动退回执行并说明原因 | 开放 |
| `ACCEPTING` | `SETTLING` | PMO 核验全部有效批次与最终验收已获客户确认 | 开放 |
| `SETTLING` | `CLOSED` | PMO 提供归档链接；已验收金额全部开票、应收结清、无未分配款 | 开放 |

`ENDED`、`CLOSED` 是新流程终态，不允许编辑、改派或恢复。历史 `VOIDED`、`CANCELLED` 只读。报价管理展示报价中项目；详情可登记报价确认材料，尚未提供报价填报与审批引擎。状态不能通过普通资料 PATCH 直接写入；试标转移由登记结果、提交复盘或纠正结果命令触发，并校验数据范围、角色、版本和业务材料，追加状态历史与审计。

## 阶段门

阶段门是推进状态所需的证据和决策，不是状态本身，也不与状态一对一映射：

- 新流程的 PMO 审核通过直接创建 `TRIAL` 项目，不另建通用 G2 接口。
- 试标通过直接进入 `QUOTING`；报价管理当前只提供项目列表。
- G4 支持 `QUOTING → ESTABLISHED`。
- G5 覆盖验收决策，支持 `ACCEPTING → SETTLING`。
- G6 支持 `SETTLING → CLOSED`。

当前不实现通用阶段门表或报价填报审批；验收、结算及结项通过专用受控命令实现。试标结果由 `ProjectTrial` 保存当前态，由 `ProjectTrialResultRevision` 追加保存首次结果和每次 PMO 更正；失败复盘内容保存在当前试标记录并保留审计，项目状态历史只记录生命周期变化，不能代替试标结果版本。

## 错误与历史规则

- 未登录或无对象权限：401/403；不可见对象按既有数据范围返回 404。
- 参数不合法：422。
- 当前状态、版本、子项目、下游关联或阶段证据不满足：409。
- 失败转移不修改项目、不增加状态历史，不写半条审计。
- 首次结果时间由服务器生成且永久保留；客户端提交时间字段会被拒绝。
- 登记失败结果可先不填写复盘；提交复盘必须填写试标失败原因和失败复盘内容，资料链接可选且仅接受 HTTP(S)。
- 当前 PM 和 PMO 均可登记结果、提交复盘；仅 PMO 可在项目结束前更正结果。
- 并发登记使用数据库行锁和版本校验，只允许一个请求成功；项目、试标、结果版本、状态历史和审计处于同一事务。
- 状态历史追加保存；创建的原状态为空值，前端显示为 `—`。
- legacy 数据不自动回填、不伪造项目状态；预检只报告问题类型、数量和记录 ID。
- 已完成失败复盘的旧 `TRIAL_FAILED` 记录保持先前迁移后的 `ENDED`。旧 `TRIAL_SUCCEEDED` 迁入 `QUOTING`，未完成的 `TRIAL_FAILED` 迁入 `RETROSPECTIVE`；旧复盘字段合并预填到新内容字段，保留原结果版本。

## 分期验收与财务并行

分期验收状态与项目生命周期分离，同一项目可同时存在多期待审核、待客户确认或已通过批次；普通分期验收不推进项目主状态。金额来自真实发票、应收、到账款及分配记录。操作规则与部署检查见 [分期验收与财务台账](../runbooks/staged-acceptance-settlement.md)。
