---
name: mmos-hr
description: Query and manage MMOS HR personnel profiles, assignments, attendance, recruitment requests, and personnel changes.
---

# mmos-hr — 人事档案、任职调动、考勤、招聘需求与人事异动

使用 `mmos-cli schema --domain hr` 查看全部人事域命令与精确参数定义；使用 `mmos-cli scopes list --domain hr` 查看细分权限范围。

## 快捷命令

- `mmos-cli hr +person-brief --id PERSON_ID`：聚合人员基础档案、任职历史与入职工作地点（绝不触碰受限银行卡 scope）。

## 核心命令分类

1. **花名册与人事看板（只读 `hr:person:read`）**
   - `hr person list`（支持 `--page-all` 偏移分页）、`hr person get --person-id ID`
   - `hr people-dashboard get`、`hr people-dashboard details`
   - `hr assignment options`、`hr person assignments list/preview`
   - `hr person historical-assignments list/options`、`hr historical-person check/options/preview`
   - `hr person monthly-cost-label get`、`hr person onboarding-work-locations`
   - `hr person attendance get/days/approvals`、`hr personnel-change list/get`
2. **招聘需求（`hr:recruitment:read` / `hr:recruitment:write` / `hr:recruitment:review`）**
   - `hr recruitment-request options/list/get`
   - 普通写（需显式 `--idempotency-key`）：`create`、`assign`、`resubmit`、`reassign`、`retry`
   - 审批写入（强制 ERP Session 确认）：`hr.recruitment-request.review`（或经 `approval.recruitment-request.approve/return`）
3. **单人刷新（普通写 `hr:person:write`）**
   - `hr person attendance sync`、`hr person feishu-source refresh`
4. **高危变更（强制 ERP Session 确认 `operation plan` -> 浏览器确认 -> `operation execute`）**
   - `hr.historical-person.apply`、`hr.person.assignments.submit`、`hr.person.historical-assignments.save`、`hr.person.monthly-cost-label.save`、`hr.personnel-change.release`
   - 全量同步与回填（`hr:person:sync`）：`hr.person.feishu-source.sync`、`hr.person.feishu-source.attachments.backfill`、`hr.person.feishu-employment.sync`、`hr.work-experience.backfill`

## 敏感 PII 隔离原则

- `hr:bank-account:read`（`hr.person.bank-accounts`）与 `hr:person:attachment:read`（`hr.person.feishu-source.attachment.download`）属于**受限只读 scope**，默认登录会申请，`all:read` 和 `hr:read-all` 预设均不包含。使用 `--scopes` 限制授权时按需单独列出。
- 下载人员飞书源附件必须通过 `--output PATH` 写入本地受控文件，不在终端日志输出证件号、银行卡号或完整简历。
