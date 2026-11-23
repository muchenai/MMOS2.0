# 续签管理只读列表可行性核对

## 核对范围

对照 `MMOS 2.11.0 人员续签管理开发交付文档.md`，检查当前 `Person`、`EmploymentAssignment`、`EmploymentContract`、`ContractRenewal` 和已有合同查询服务。

## 结论

本轮不能安全实现续签列表查询，前端继续显示“续签数据待接入”。当前模型不足以把一条续签事实唯一、可审计地关联到人员和原合同。

## 已确认的现有能力

- `Person` 提供人员姓名、员工编号和人员范围过滤。
- `EmploymentAssignment` 提供当前任职和归属信息，但没有原合同关联。
- `EmploymentContract` 只有通用 `details` JSON。历史合同服务约定了 `source`、`person_id`、`contract_type`、`contract_number` 和 `terms.ends_on`，可用于历史合同页面。直接入职合同和正式签署合同使用不同来源结构。
- `ContractRenewal` 目前只有 `status`、`details`、时间戳，没有人员外键、原合同外键、续签状态、到期日、合同类型、办理人或轮次字段。
- 当前没有续签列表 API 或公开服务入口，前端 `ContractRenewalsPage` 仍是两个空页签。

## 不能直接复用的原因

- 不能把所有 `EmploymentContract.details` 当成同一种合同事实。不同来源的 JSON 结构和字段语义不同。
- 不能用合同结束日期推断“续签记录”，因为没有 `ContractRenewal` 与人员、原合同的明确关联，也没有当前主合同判定规则。
- 不能从 `EmploymentAssignment` 推断原合同、合同类型、续签状态或待处理人。
- 不能用通用 JSON 生成筛选结果后声称已满足 2.11.0 的人员范围、历史轮次和审计要求。

## 下一轮实现前置

需要先确认并落地续签事实的字段归属和来源，至少包括人员关联、原合同关联、当前原合同判定、原合同到期日、办理状态、合同类型、续签期限、待处理人、来源状态和轮次。字段确认后再设计查询 DTO、权限范围、分页和筛选接口，数据库变更必须走新的 Django Migration。

