# 项目生命周期与状态流转

## 当前决策

项目生命周期由 `Project.status` 表达。当前后端已开放两条兼容链路：

```text
历史 V1 兼容创建 → WAITING_TRIAL（待试标）→ VOIDED（已作废）

新需求池 → 承接申请 → PMO 审核通过 → TRIAL（试标中）
TRIAL → TRIAL_SUCCEEDED（试标成功，本期停止推进）
TRIAL → TRIAL_FAILED（试标失败）→ RETROSPECTIVE（项目复盘）→ ENDED（项目结束）
```

新流程项目必须经过需求承接和 ERP 内部固定 PMO 审核，不得通过旧创建接口绕过。审核通过后以同一服务端时间创建项目、试标和审核事实。试标成功不会自动进入报价；失败必须先由 PM 填写完整复盘材料，再由 PMO 确认结束。历史兼容项目仍保留原有待试标与受限作废能力。

## 状态字典

| 编码 | 中文 | 语义 | 当前能力 |
| --- | --- | --- | --- |
| `WAITING_TRIAL` | 待试标 | 项目已建档，尚未进入试标作业 | V1 已开放 |
| `TRIAL` | 试标中 | PMO 审核通过，试标作业已开始 | P3/P4 已开放 |
| `TRIAL_SUCCEEDED` | 试标成功 | 结果已登记成功；后续报价尚未开放 | P4 已开放停止点 |
| `TRIAL_FAILED` | 试标失败 | 失败结果及三项复盘材料已登记，等待进入复盘 | P4 已开放 |
| `RETROSPECTIVE` | 项目复盘 | PMO 已开始复盘，尚未确认完成 | P4 已开放 |
| `ENDED` | 项目结束 | 失败复盘已完成，不允许重新试标 | P4 已开放终态 |
| `QUOTING` | 报价中 | 试标评审通过，进入报价过程 | 预留，未开放 |
| `ESTABLISHED` | 已立项 | 报价内审与客户确认均完成 | 预留，未开放 |
| `OPERATING` | 执行中 | 进入交付执行跟踪 | 预留，未开放 |
| `ACCEPTING` | 验收中 | 已提交交付结果，等待验收 | 预留，未开放 |
| `SETTLING` | 结算中 | 验收通过，仍需完成经营结清 | 预留，未开放 |
| `CLOSED` | 已结项 | 开票、回款、归档和权限回收等 G6 条件完成 | 预留终态 |
| `VOIDED` | 已作废 | 试标前作废，保留历史且不可恢复 | V1 已开放终态 |
| `CANCELLED` | 已取消 | 已进入正式生命周期后的经营取消 | 预留终态 |

`DRAFT` 不是新项目状态，只能作为历史 `is_legacy=true` 数据的存量值。`ACTIVE/INACTIVE` 属于客户、人员、需求等主数据的启用状态，不属于项目生命周期。`is_legacy` 是历史隔离标记，也不是状态。

`APPLYING` 不是项目状态。新流程在项目创建前由 `ProjectInitiationRequest` 保存 `EDITING / SUBMITTED / RETURNED / APPROVED / WITHDRAWN` 申请状态；只有审核通过才创建项目。历史兼容创建直接生成 `WAITING_TRIAL` 项目，不得伪造为新流程审核事实。

## 允许的状态转移

| 起点 | 终点 | 触发事件与条件 | 当前 |
| --- | --- | --- | --- |
| 无 | `WAITING_TRIAL` | 历史兼容入口创建；仅允许未进入新需求池流程的兼容需求 | 开放但不用于新流程 |
| 无 | `TRIAL` | 新申请经 PMO 审核通过；项目、试标、审核动作和历史原子写入 | 开放 |
| `WAITING_TRIAL` | `VOIDED` | PMO 作废；原因、版本、子项目和下游阻断检查通过 | 开放 |
| `WAITING_TRIAL` | `TRIAL` | 旧项目进入试标的命令尚未提供 | 预留 |
| `TRIAL` | `TRIAL_SUCCEEDED` | 当前 PM 或 PMO 首次登记成功；系统记录时间和不可变版本 | 开放 |
| `TRIAL` | `TRIAL_FAILED` | 当前 PM 或 PMO 登记失败，三项复盘材料完整 | 开放 |
| `TRIAL_SUCCEEDED` | `TRIAL_FAILED` | PMO 更正为失败，原因和失败材料完整 | 开放 |
| `TRIAL_FAILED` | `RETROSPECTIVE` | PMO 开始失败复盘；结果及材料完整 | 开放 |
| `TRIAL_FAILED` | `TRIAL_SUCCEEDED` | PMO 在复盘完成前纠正错误结果，保留版本历史 | 开放 |
| `RETROSPECTIVE` | `TRIAL_SUCCEEDED` | PMO 在复盘完成前更正为成功，保留首个结果时间和版本历史 | 开放 |
| `RETROSPECTIVE` | `ENDED` | PMO 确认失败复盘完成，系统写入结束日期 | 开放 |
| `TRIAL` | `CANCELLED` | 试标阶段确认经营取消并留存原因 | 预留 |
| `QUOTING` | `ESTABLISHED` | 报价内审和客户确认完成，满足 G4 | 预留 |
| `QUOTING` | `CANCELLED` | 报价阶段经营取消并留存原因 | 预留 |
| `ESTABLISHED` | `OPERATING` | 执行准备完成，进入交付跟踪 | 预留 |
| `ESTABLISHED` | `CANCELLED` | 已立项但尚未完成交付时取消 | 预留 |
| `OPERATING` | `ACCEPTING` | 交付结果提交，进入验收 | 预留 |
| `OPERATING` | `CANCELLED` | 执行阶段确认经营取消并留存影响 | 预留 |
| `ACCEPTING` | `OPERATING` | 验收驳回或要求返工 | 预留 |
| `ACCEPTING` | `SETTLING` | 验收通过；验收通过不等于结项 | 预留 |
| `ACCEPTING` | `CANCELLED` | 验收阶段终止经营并完成影响处理 | 预留 |
| `SETTLING` | `CLOSED` | G6 经营结清条件全部完成 | 预留 |

`ENDED`、`VOIDED`、`CANCELLED`、`CLOSED` 是终态，不允许编辑、改派或恢复。`TRIAL_SUCCEEDED` 是本期交付停止点，但不是最终经营终态；后续报价能力开放前不得自动推进。状态不能通过普通资料 PATCH 直接写入；当前试标转移只能调用登记结果、进入复盘、完成复盘或纠正结果命令，并校验数据范围、角色、版本和业务材料，追加状态历史与审计。

## 阶段门

阶段门是推进状态所需的证据和决策，不是状态本身，也不与状态一对一映射：

- 新流程的 PMO 审核通过直接创建 `TRIAL` 项目，不另建通用 G2 接口。
- P4 的成功结果停止在 `TRIAL_SUCCEEDED`，G3 与 `QUOTING` 尚未开放。
- G4 支持 `QUOTING → ESTABLISHED`。
- G5 覆盖验收决策，支持 `ACCEPTING → SETTLING`。
- G6 支持 `SETTLING → CLOSED`。

当前不实现阶段门表、报价、验收、结算或关闭入口。试标结果由 `ProjectTrial` 保存当前态，由 `ProjectTrialResultRevision` 追加保存首次结果和每次 PMO 更正；项目状态历史只记录生命周期变化，不能代替试标结果版本。

## 错误与历史规则

- 未登录或无对象权限：401/403；不可见对象按既有数据范围返回 404。
- 参数不合法：422。
- 当前状态、版本、子项目、下游关联或阶段证据不满足：409。
- 失败转移不修改项目、不增加状态历史，不写半条审计。
- 首次结果时间由服务器生成且永久保留；客户端提交时间字段会被拒绝。
- 失败结果必须同时填写失败原因、经验总结和改进措施；材料链接可选且仅接受 HTTP(S)。
- 当前 PM 只能首次登记，不能更正、开始或完成复盘；PMO 可代登记、在复盘完成前更正，并负责开始和确认复盘。
- 并发登记使用数据库行锁和版本校验，只允许一个请求成功；项目、试标、结果版本、状态历史和审计处于同一事务。
- 状态历史追加保存；创建的原状态为空值，前端显示为 `—`。
- legacy 数据不自动回填、不伪造项目状态；预检只报告问题类型、数量和记录 ID。
- 已完成失败复盘的旧 `TRIAL_FAILED` 记录通过新迁移转为 `ENDED`，追加系统迁移状态历史；旧 `RETROSPECTIVE` 待确认记录保持原状态，可直接完成复盘。
