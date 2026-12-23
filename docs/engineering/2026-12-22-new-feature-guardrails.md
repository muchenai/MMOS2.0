# 新功能约束（2026-12-22 起执行）

2026-12-22 对全仓做了设计审查（基准 main `afceb77b`）。结论是：问题的根源在于“只加不删”。新需求经常另建表、字段或入口，旧的却不退役，于是同一个业务事实有 2 到 6 份存储，写入路径有多条，各处的读法也不一样。

本文是整改计划第 0 阶段 WP 0.2 的成文，用来防止新功能继续扩大这个问题。

- **适用范围**：本文生效后的新功能与改动。存量问题按整改计划分阶段收敛，不要求一次改完。
- **与 AGENTS.md 的关系**：AGENTS.md 仍是最高约束。本文只做补充，不放宽其中任何一条。如需把本文写入 AGENTS.md，须另行取得项目负责人同意。

## 1. 不再新建骨架表

- **规则**：不再新建只有 `status` 加一个 JSON 字段（如 `details`）的模型。业务字段还没确认时，按 AGENTS.md 只建立模块、接口边界、测试底座和文档，不建表。
- **新事实一律用结构化列**：JSON 只用来存确实没有固定结构的附属资料（例如外部系统的原文快照），并写明由谁写入、由谁读取。
- **为什么**：仓库里有约 33 张早期骨架表已经没有用处，同一概念后来又另建了结构化模型。例如人员合同的核心事实都放在 JSON 里，“已签”有 5 种判定写法。

## 2. 通知、后台作业、命令回执：先复用，不另建

- **新通知**：复用现有最接近的一份通知存储和投递方式，统一方案见整改 4.1。
- **新后台作业**：复用现有的租约、重试和失败视图写法，不要再复制一份 claim/recover，统一方案见整改 4.2。
- **新的命令幂等回执**：复用已有的回执表和服务，统一方案见整改 4.4。
- 确实需要新建时，PR 说明里要写清楚为什么不能复用。
- **为什么**：审查时，后台作业的租约和重试逻辑有 35 份，站内通知有 10 种存储，命令回执表有 17 份。

## 3. 飞书和其他外部系统只经 integration 调用

- 业务模块不直接请求 `open.feishu.cn` 或其他外部 API，也不自己获取 `tenant_access_token`，一律调用 integration 提供的服务。这一条 AGENTS.md 已有规定，这里重申。
- **为什么**：审查发现 annotation 的 3 个历史导入器绕开 integration 直连飞书，整改 2.5 会收口。

## 4. 前端只用生成的 API Client

- 所有请求都走 `apps/web-admin/src/shared/api`：
  - 生成的客户端 `erpApi`；
  - `request.ts` 里的辅助函数：`multipartBody`、`toFormData`、`blobResult`、`resultWithHeaders`、`saveBlob`。
- ESLint 已在 `src/**` 和 `packages/ui/src/**` 的生产代码中禁止以下写法：全局 `fetch`、`XMLHttpRequest`，以及 `window.fetch`、`globalThis.fetch`、`self.fetch`。`shared/api` 本身、测试文件和 `src/test` 浏览器夹具不受限制。
- 确需例外时（例如读取随前端打包的静态资源），用行内 `eslint-disable-next-line` 并注明原因。参考 `packages/ui/src/feedback/PdfPreview.tsx`。
- **为什么**：直接调用 `fetch` 会带来三个问题：
  - 遇到 403 不会刷新权限；
  - 遇到 422 不会把错误回显到表单字段；
  - 接口路径和方法在编译期得不到类型检查。

## 5. 同一事实新增读取方时，调用拥有方的服务

不要在本地另写一套判断，直接调用该事实所属模块的公开服务：

| 事实 | 使用 |
|---|---|
| 是否在职 | `hr.services.current_employee_q()`（查询集）、`hr.services.is_current_employee()`（单个对象）。不要只看 `status="ACTIVE"` |
| 合同签约主体 | `hr.services.payroll_latest_contract_companies`，按 `company_id` 解析，不按名称文本匹配 |
| 有效产出量 | annotation 模块内用 `use_cases/output_effective_quantity.py` 的 `apply_effective_quantities`；其他模块按 AGENTS.md 不能导入 `use_cases`，须经 annotation 的公开服务读取，不自行计算 |
| 状态文案 | `shared/presentation/enumPresentation.ts` 的 `enumLabel` / `enumOptions`，以及 `shared/presentation/EnumTag.tsx`；页面内不再自建标签表 |

找不到拥有方服务时，先请拥有方在它的 `services.py`（前端则是共享层）里提供，等合并后再切换，不要临时自己写一份。

**为什么**：例如在职判断在 37 个文件里有 42 处内联写法，各处口径不同，结果审批离职的人仍会出现在选人列表里。

## 6. 不再新增 LEGACY 权限分支

- 生产和 LAN 都已经是 GRANULAR，LEGACY 权限模式正在退役（整改 2.6）。新代码直接用 GRANULAR 判断（`iam.services` 中的 `business_permission_scope`、`business_has_permission` 等），不要新增：
  - `business_permissions_enabled()` 分支；
  - 业务判断里的 Django `has_perm` / `get_all_permissions`；
  - 前端对 `permissions_mode` 的判断。
- `scripts/static_checks.py` 会对这三类写法计数，基线在 `scripts/legacy_retirement_baseline.json`。计数超过基线时 `pnpm verify:static` 失败；删除 LEGACY 分支后，在同一个 PR 里把对应基线调低。不得为了通过检查而调高基线。
- **为什么**：开始退役时（main `dca7d77c`），`business_permissions_enabled()` 已有 208 处调用，分布在 109 个文件里，而且新功能还在继续增加。

## 评审检查清单

提交 PR 前逐项自查，评审时按此核对：

- [ ] 是否新建了只有 `status` + JSON 的表？
- [ ] 新增的通知、后台作业或命令回执是否复用了现有方案？如果没有，PR 说明里是否写明了原因？
- [ ] 是否在 integration 之外调用了飞书或其他外部系统？
- [ ] 前端是否绕过了生成的客户端？（ESLint 会拦截。）
- [ ] 同一事实是否在本地另写了判断，而没有调用拥有方的服务？
- [ ] 是否新增了 LEGACY 权限分支、Django `has_perm` 或前端 `permissions_mode` 判断？（静态检查计数会拦截增长。）
- [ ] 用新实现替代旧实现时，PR 说明里是否写了旧实现的退役安排（何时删除写入口、何时删表或删字段）？
