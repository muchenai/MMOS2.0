---
name: mmos-integration
description: Inspect MMOS runtime status, manage controlled files, and operate Feishu and external integrations.
---

# mmos-integration — 受控文件、系统运行状态与飞书/外部集成

使用 `mmos-cli schema --domain integration` 查看全部集成域 95 条命令（92 可用 + 3 明确停用）；使用 `mmos-cli scopes list --domain integration` 查看独立 scope。

## 1. 运行状态与受控文件

- `integration runtime-status`（`integration:runtime-status:read`）：只读查看系统组件心跳与后台任务状态。
- `file info --file-id ID`、`file download --id ID --output PATH`、`file preview --file-id ID --output PATH`、`file upload --project-id ID --purpose PURPOSE --file PATH --idempotency-key KEY`。

## 2. 合同同步、候选人同步、财务审批、项目群与项目激励

- **合同来源**：`integration contract-source list/capabilities/companies/preset/preflight/sync-options/retry-options/history sources/history list/job get`；异步同步/重试（退出码 `11`）：`sync`、`job retry`；配置创建/修改/删除均强制 ERP Session 确认。
- **候选人同步**：`integration candidate-sync list/get/preview`；异步发起/重试（退出码 `11`）：`create`、`retry`。
- **财务审批**：`integration finance-approval list/summary/get`、附件下载 `attachment download --output PATH`、异步重试 `retry`（退出码 `11`）。
- **项目群**：`integration project-group configs list/options`、`project get`；修改拉群配置 `configs update` 强制 ERP Session 确认。
- **项目激励**：`integration project-incentive options/sources list/jobs list/backfill get/attachment info/download/preview`；异步操作 `jobs retry`、`backfill preview`；来源维护与 `backfill confirm` 强制 ERP Session 确认。

## 3. 飞书通讯录、人员身份关联、人事审批与外出审批

- **飞书配置与映射**：`integration feishu hr-approval-definitions/configs list/mappings list/approval-mappings list`；4 类映射保存强制 ERP Session 确认。
- **通讯录同步**：`integration feishu directory batches list/get/preflight/create/cancel`、`items list/decide`、`departments resolve`、`accounts preview`；落库确认 `batches confirm` 与批量开号 `accounts confirm` 强制 ERP Session 确认；旧协议 `items legacy-resolve` 明确标注 `not_enabled`（`DEPRECATED_PROTOCOL`）。
- **人员身份关联**：`integration feishu person-links people/person get/person history/preview get/preview items`；异步预览 `preview create`（退出码 `11`）；确认绑定 `preview confirm` 强制 ERP Session 确认（退出码 `11`）。
- **人事审批与执行**：`integration feishu approvals list/get/sync`、`approval-execution configs list/jobs list/preflight/targets list/retry`；策略保存 `configs save` 与历史考勤回填 `approvals attendance-backfill` 强制 ERP Session 确认。
- **外出审批**：`integration feishu outing-approvals list/get/sync/retry-read/requests list/requests preview/requests refresh`；提交正式外出申请 `requests submit` 强制 ERP Session 确认；本地调试旧入口 `preview` 与 `local-submissions create` 明确标注 `not_enabled`（`LOCAL_DEBUG_ONLY`，测试入口 `test-requests*` 与外部 webhook 回调均已排除）。
