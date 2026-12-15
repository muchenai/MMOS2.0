---
name: mmos-hr-contracts
description: Query and manage MMOS onboarding contracts, historical contract ledgers, and contract renewals.
---

# mmos-hr-contracts — 入职合同、历史合同台账与合同续签

使用 `mmos-cli schema --domain hr --search contract` 或 `--search renewal` 查看精确参数与响应结构。

## 1. 入职合同台账（`hr:contract:read` / `hr:contract:manage`）

- 查询：`hr onboarding-contract list`、`hr onboarding-contract page`
- 下载/批量导出（须提供 `--output PATH`）：
  - `hr onboarding-contract pdf --onboarding-id ID --output contract.pdf`
  - `hr onboarding-contract export --data @ids.json --output contracts.zip`
- 高危操作（强制 ERP Session 确认）：`hr.onboarding-contract.recover-task`、`hr.onboarding-contract.verify-retry`、`hr.onboarding-contract.relaunch`、`hr.onboarding-contract.termination`、`hr.onboarding-contract.terms`

## 2. 历史合同台账（`hr:contract:read` / `hr:contract:write` / `hr:contract:manage`）

- 查询与原件下载：`hr historical-contract list/people/changes`、`hr historical-contract pdf --output ...`、`hr historical-contract export --output ...`
- 新增与更正（multipart 协议，**PDF 附件可选**，上限 10 MB）：
  - `hr historical-contract create --data @contract.json [--file scanned.pdf] --idempotency-key KEY`
  - `hr historical-contract update --contract-id ID --data @update.json [--file new.pdf] --idempotency-key KEY`
- 删除与恢复（强制 ERP Session 确认）：`hr.historical-contract.delete`、`hr.historical-contract.restore`

## 3. 合同续签（`hr:renewal:read` / `hr:renewal:write` / `hr:renewal:manage`）

- 只读与下载：`hr renewal list`（支持 `--page-all`）、`hr renewal get --renewal-id ID`、`hr renewal pdf --renewal-id ID --output renewal.pdf`
- 普通写：`hr renewal discover`、`hr renewal confirmer assign`
- 高危决策与签署（强制 ERP Session 确认，计划摘要自动脱敏不展示薪资金额）：
  - `hr.renewal.signing`、`hr.renewal.transfer-to-hr`、`hr.renewal.employee-decision`、`hr.renewal.pm-decision`、`hr.renewal.restart`、`hr.renewal.manual-result`、`hr.renewal.manual-complete`
