# 系统审查定向修复与验证记录

## 范围与交付状态

基线：`759452a`；隔离分支：`codex/system-review-fixes`。

代码修复到 `327601c`。各任务审查及整批交叉审查均通过；最终审查无 Critical/Important，既有包体积警告非阻塞。本记录不是“全系统不存在 Bug”的保证，也不是线上部署或远端 CI 通过凭证。

方案见 [修复设计](../specs/2026-10-22-system-review-fixes-design.md) 和 [实施计划](../plans/2026-10-22-system-review-fixes.md)。

## 完成的五项修复

| 问题 | 修复 | 主要提交 |
| --- | --- | --- |
| 产出 SYNC 被当成 VIEW，可能读取产出、成本及异常原文 | 分离读取/同步授权；只保留本人脱敏回执，LEGACY/GRANULAR 均覆盖 | `6723e9d` |
| 无人员 link 的预开通账号遗漏离职截止与撤权 | 明确 link 或来源同租户、精确工号 LoginGrant；管理员同样受截止限制，冲突不自动绑定 | `d212442` |
| 截止后已确认后台人员关联任务仍能写入 | IAM 统一截止判断覆盖新鲜业务授权；既有 Worker 在执行及落库前重新授权 | `d212442` |
| V2 验收创建响应丢失后重试产生重复草稿 | 规范化请求指纹、actor/key 事务锁和数据库唯一约束，前端同意图重试保留键 | `a766f4d` |
| OPEN 报价差额下普通金额编辑破坏账务目标 | 修改金额返回 409；非金额资料仍可改，含合法修订到 0 元的过渡状态 | `a766f4d`、`327601c` |

## 实施中的两项裁决

1. OPEN 差额的金额变更必须走既有报价修订流程，不修改历史差额目标来掩盖不一致。代价是用户需切换操作入口；非金额编辑不受此限制。
2. V2 创建要求非空、最长 64 字符的 `idempotency_key`；V1 不强制，更新接口不要求创建键。代价是所有外部 V2 调用方和前后端部署需要配套升级；历史记录不伪造键。

## 验证结果与真实失败记录

全部数据库验证使用独立 PostgreSQL 测试库及独立 IPv4 Redis，不读取或修改原库业务记录。浏览器使用随机端口、合成账号和真实 Django HTTP/ORM；这不代表真实飞书或 TOS 集成验收。

| 检查 | 结果与边界 |
| --- | --- |
| 产出权限 | 覆盖回归 208 通过；早期 2 个不适用参数组合跳过，收窄后最终新增测试 20/20 通过、无跳过 |
| SSO、IAM、离职、人员关联及授权性能 | clean 测试库覆盖 231 通过；随后增加 staff 场景，最终边界测试 27/27 通过；未放宽 SQL 预算 |
| 验收、报价、账务、子项目 | 初始 438 通过/9 失败；失败源于新模块 SSO autouse 夹具被 Ruff 删除，修正显式引用后模块 10/10 通过；另两项重放强化测试通过 |
| 审查补修：V1 零金额过渡状态 | 新失败测试复现后修复；报价差额、V1/V2 验收共 50/50 通过 |
| 前端全量（仅一次） | 1066 通过/3 失败；3 个旧测试仍寻找已移入菜单的顶层按钮。修正定位器后，对两个失败文件及验收组件定向复测 78/78 通过；未再跑第二次全量 |
| Playwright | GRANULAR V2 验收 1/1、LEGACY V1 验收账务 2/2 通过；旧按钮定位器修正后复跑，没有增加超时或移除断言；临时数据库均已核验删除 |
| 静态与契约 | `pnpm verify:static`、`pnpm typecheck`、`pnpm api-client:generate`、`pnpm contracts:check` 通过 |
| 构建 | `pnpm build:web` 通过；保留既有大于 500 kB chunk 警告（主包约 835 kB），未关闭检查或扩大阈值 |
| Django | `manage.py check`、`makemigrations --check --dry-run` 通过；最终补修无新模型或契约变化 |

没有声称在最终提交上重跑全量后端、全部浏览器套件或完整远端 CI。各阶段准确命令、RED/GREEN、退出码及日志保留在本工作区 `.superpowers/sdd/2026-10-22-system-review-fixes/` 的三个 task report；该目录不进入 Git。

## 主要修改文件

- `annotation/use_cases/output_access.py`、`output_workspace.py`、`output_requests.py`：产出数据范围。
- `iam/use_cases/lifecycle_access.py`、`authorization.py`、`business_authorization.py`、`project_authorization.py`、`organization_scope.py`、`assignment_authorization.py`：截止、撤权和新鲜授权。
- `annotation/acceptance_schemas.py`、`models/acceptance.py`、`use_cases/acceptance_v2.py`、`use_cases/acceptances.py`、新增 `0070_acceptance_creation_idempotency.py`：幂等及金额护栏。
- `apps/web-admin/src/features/settlement/AcceptanceV2.tsx`：同意图重试。
- `contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts`：生成契约与客户端。
- 对应权限、撤权、验收、报价、财务、子项目测试及三份 Playwright 场景；`Projects.test.tsx` 和 `GranularSettlement.test.tsx` 仅维护当前菜单入口。
- `docs/runbooks/output-collection.md`、`hr-approval-execution.md`、`staged-acceptance-settlement.md`：操作与升级边界。

## 部署前提与未做事项

- 本轮未合并、推送、部署，未升级原库，未修改真实账号、飞书数据或审批开关；主目录并行改动未混入。
- 部署须先处理原库备份和完整迁移图，包含新增 annotation `0070`，再配套更新 API 与前端客户端。合并时重新核对主线迁移分支，不能改写历史迁移。
- 不自动删除历史重复草稿、修正历史票款或差额；存量修复需单独只读核对并确认。
- 浏览器重试键仅存在当前表单内存中；整页重载后须先查看已有验收再决定是否新建，不宣称跨重载重试仍是同一意图。
- 未启用的借调适配器竞态和未经确认的 V2 结项扩展不在本轮五项缺陷范围内。
