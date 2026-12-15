---
name: mmos-iam-audit
description: Query, preview, and govern MMOS fine-grained IAM authorization, user-person links, and security audit events.
---

# mmos-iam-audit — 细粒度权限治理、账号关联与安全审计

使用 `mmos-cli schema --domain iam` 和 `mmos-cli schema --domain audit` 查看精确参数定义；使用 `mmos-cli scopes list --domain iam` 查看独立 scope。

## 1. IAM 细粒度权限治理与账号关联（15 条命令）

- **只读查询（`iam:authorization:read`）**
  - `iam authorization state`：读取当前权限目录、角色、绑定与版本。
  - `iam authorization archives` / `events` / `legacy` / `people-options`（支持 `--page-all` 偏移分页）。
  - `iam authorization person explain --person-id ID`：解释指定人员全部有效权限来源与拒绝原因。
  - `iam authorization diagnosis` / `diagnosis options`：执行对象级权限归因诊断。
- **权限变更影响预览（受限只读 `iam:authorization:preview`）**
  - `iam authorization preview` / `delete-preview`：变更与删除前的无副作用影响预览（`all:read` 预设不包含，使用 `--scopes` 限制授权时需显式列出）。
- **账号与人员关联查询（`iam:person-link:read`）**
  - `iam person-link options`、`iam user options`（支持偏移分页）。
- **高危发布与绑定（强制 ERP Session 确认，禁止直接调用）**
  - `iam.authorization.save`、`iam.authorization.delete`（`iam:authorization:write`）
  - `iam.person-link.create`（`iam:person-link:write`）
- **明确排除**：飞书 SSO 登录/回调、浏览器 Session 退出与 `/api/v1/iam/cli/*` 凭据自管理路由不在业务命令清单中。

## 2. 安全审计（1 条命令）

- `audit security-events`（`audit:security-events:read`）：按操作人、动作、结果与日期范围查询安全审计事件日志，自动遵守服务端本人/全量审计可见范围。
