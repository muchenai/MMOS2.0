# MMOS 复用首期实施与验收记录

日期：2026-09-07。范围：本仓库工程基线、页面框架、飞书登录、最小安全审计和只读同步预检。

## 结论

首期复用代码已落地，工程检查通过，可以继续开发已确认的业务用例。
这不等于飞书生产联调通过：本机没有启用真实飞书凭证，不具备自动同步员工或离职审批的能力。
没有迁移 MMOS 的 Fastify/MySQL 后端，也没有复制其密钥或业务数据。

| 顺序 | 工作 | 本次结果 |
| --- | --- | --- |
| 1 | Git 基线 | `f4ae95f` 保存修改前工程快照；原业务数据库资料/图片保持原状 |
| 2 | 管理端布局和复用组件 | 侧栏、移动导航、主题、列表/详情/筛选容器、页面状态 |
| 3 | 登录 UI 和会话 | 飞书入口、配置状态、登录状态检查、失败重试、退出及 401 处理 |
| 4 | Django SSO | state/PKCE、浏览器绑定、单次消费、工号匹配、身份绑定、CSRF、撤权 |
| 5 | 同步/权限/Assistant 基础 | 完整快照预检、重复身份拒绝、审计本人/全量范围、Assistant 模块边界测试 |

## 核心文件

| 分类 | 路径 | 职责 |
| --- | --- | --- |
| 前端 | `packages/ui/src/layout/AppShell.tsx` | 响应式管理端框架 |
| 前端 | `packages/ui/src/pages/PageTemplates.tsx` | 页头、筛选、列表与详情容器 |
| 前端 | `packages/ui/src/feedback/PageState.tsx` | 加载/空/失败/无权/冲突/部分完成 |
| 前端 | `packages/ui/src/theme/tokens.ts`、`styles.css` | 统一主题与布局 |
| 前端 | `apps/web-admin/src/app/App.tsx` | 页面装配和导航 |
| 前端 | `apps/web-admin/src/features/auth/` | 登录页、会话 Hook、错误文案 |
| 前端 | `apps/web-admin/src/features/audit/SecurityEventsPage.tsx` | 安全审计列表 |
| 前端 | `apps/web-admin/src/features/system-overview/WorkspacePage.tsx` | 真实模块建设状态，不展示假业务指标 |
| 前端 | `apps/web-admin/vite.config.ts` | 同源代理、IPv4 后端地址、E2E 代理覆盖 |
| 后端 | `apps/erp-server/src/modules/iam/models.py`、`services.py`、`api.py` | 技术授权、绑定、登录流程 |
| 后端 | `apps/erp-server/src/modules/iam/authentication.py`、`admin_login.py`、`admin.py` | 统一会话与管理员登录边界 |
| 后端 | `apps/erp-server/src/modules/iam/management/commands/` | 可信开通与过期尝试清理 |
| 后端 | `apps/erp-server/src/modules/integration/feishu/oauth_client.py` | 官方 OAuth/通讯录 HTTP 适配 |
| 后端 | `apps/erp-server/src/modules/integration/feishu/identity_preflight.py` | 只读同步前置校验，零数据库写入 |
| 后端 | `apps/erp-server/src/modules/audit/` | 安全事件、访问权限和范围 |
| 后端 | `apps/erp-server/src/erp_server/{api.py,urls.py,middleware.py,logging.py,settings/base.py}` | 路由、请求追踪、会话校验与日志处理 |
| 迁移 | `apps/erp-server/src/modules/iam/migrations/0002_oauthattempt_user_auth_version_feishuidentity_and_more.py` | 追加技术身份表；原 0001 保持不变 |
| 迁移 | `apps/erp-server/src/modules/audit/migrations/0001_initial.py`、`0002_auditevent_target_user_alter_auditevent_actor.py` | 安全事件与操作者/目标主体区分 |
| 契约 | `contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts` | 由 Ninja 导出和自动生成 |
| 契约 | `packages/api-client/src/index.ts`、`apps/web-admin/src/shared/api/` | Cookie、CSRF、401 中间件 |
| 部署 | `.env.example`、`deploy/compose/compose.yaml`、`nginx.conf` | SSO 环境配置、管理入口、登录限流与日志脱敏 |
| 测试 | `apps/erp-server/tests/test_sso.py`、`test_feishu_client.py`、`test_safe_logging.py` | 真实 PG 事务/唯一性/并发及 mock 上游 |
| 测试 | `apps/erp-server/tests/test_identity_preflight.py`、`test_assistant_boundaries.py` | 同步前置规则和 Agent 边界 |
| 测试 | `apps/web-admin/src/app/App.test.tsx`、`features/auth/useAuthSession.test.tsx`、`shared/api/client.test.ts`、`test/setup.ts` | UI、会话竞争、CSRF/401 与 jsdom 适配 |
| 测试 | `tests/e2e/playwright.config.ts`、`specs/smoke.spec.ts` | 独立服务端口、真实匿名 API 与合成会话页面验证 |
| 文档 | `README.md`、`AGENTS.md`、`apps/erp-server/README.md`、`docs/adr/0005-mmos-reuse-and-feishu-sso.md`、`docs/runbooks/feishu-sso.md` | 命令、边界与真实联调步骤 |

同时更新了 UI/管理端的 package.json、UI tsconfig、pnpm-lock、后端 pyproject 和 uv.lock；
新增依赖 httpx，用于明确超时、不跟随重定向且便于 mock 的外部 HTTP 适配。

## 实际执行命令

除标注外均在仓库根目录执行；后端目录为 `apps/erp-server`。

| 实际命令 | 最终结果 | 说明 |
| --- | --- | --- |
| `pnpm install --frozen-lockfile` | 通过 | 锁文件一致 |
| `uv sync --project apps/erp-server --locked --dev` | 通过 | 锁文件一致 |
| `pnpm verify:frontend` | 通过 | 实际包含 lint、typecheck、Vitest、build |
| `pnpm lint` | 通过 | 未关闭规则 |
| `pnpm typecheck` | 通过 | UI、API Client、Web 均通过 |
| `pnpm test:web` | 通过 | 9 个测试 |
| `pnpm build:web` | 通过，有体积警告 | 主 JS 约 1,044.85 kB，gzip 约 337.24 kB |
| `pnpm verify:backend` | 通过 | Ruff、格式、Django check、迁移漂移、Pytest |
| `uv run ruff check .`（后端） | 通过 | 全部检查通过 |
| `uv run ruff format --check .`（后端） | 通过 | 114 个 Python 文件符合格式 |
| `uv run python manage.py check`（后端） | 通过 | 0 issues |
| `uv run python manage.py makemigrations --check --dry-run`（后端） | 通过 | No changes detected |
| `uv run python manage.py migrate --noinput`（后端） | 通过 | 已应用新增 3 个迁移，未删除历史迁移 |
| `uv run python manage.py migrate --check`（后端） | 通过 | 无待应用迁移 |
| `uv run pytest`（后端） | 通过 | 51 个测试；使用 PG18 独立测试库 |
| `pnpm api-client:generate` | 通过 | 导出 OpenAPI 并重新生成 TS |
| `pnpm contracts:check` | 通过 | 重新导出与生成，无非预期差异 |
| `docker compose -f deploy/compose/compose.yaml config --quiet` | 通过 | Compose 配置合法 |
| `docker compose -f deploy/compose/compose.yaml build erp-server nginx` | 通过 | 两个主要镜像实际构建 |
| `docker compose -f deploy/compose/compose.yaml up -d` | 通过 | 本机保留原 Redis 主机端口 6380；命令前设置 `$env:REDIS_PORT='6380'` |
| `docker compose -f deploy/compose/compose.yaml exec -T nginx nginx -t` | 通过 | 实际容器 Nginx 配置验证 |
| `pnpm test:e2e` | 通过 | 默认自动启动 Django:18080、Vite:4173，4 个测试 |
| `$env:E2E_BASE_URL='http://localhost'; pnpm test:e2e` | 通过 | Compose 实际部署，4 个测试 |

飞书 HTTP 用 mock 验证，未执行真实 OAuth/TOS 凭证联调；不将 mock 标记为真实租户成功。
已有 CI 会执行以上检查，新测试已纳入其发现范围；本次没有远程触发 GitHub Actions。

## 发现的问题与处理

1. 本机 Docker Linux 引擎中途停止，PG 连接超时，导致首轮后端/E2E 失败。
   恢复 Docker Desktop 后重跑通过；没有重置 Docker、删除卷或清空业务库。
2. 页面引入真实表格后，jsdom 缺 ResizeObserver；补测试环境适配，实际布局由浏览器测试验证。
3. Session Hook 的 effect 触发同步状态更新被 lint 拒绝；改为异步请求完成时更新，没有关闭规则。
4. Vite 原先代理 localhost:8080，在本机可能走其他项目 IPv6 服务，真实匿名 API 返回 404。
   改为明确 IPv4 后端；E2E 用独立端口且不复用未知服务。保留 Host 以保证 CSRF 同源判断。
5. Nginx 原始错误日志会包含 callback 查询参数；只对 callback 禁用该错误日志，仍保留状态码、耗时、追踪编号的脱敏访问日志。

## 未完成项与业务开发边界

| 项目 | 是否阻塞当前开发 | 上线前要求 |
| --- | --- | --- |
| 真实飞书应用、通讯录字段权限、回调联调 | 不阻塞 mock 驱动开发；阻塞真实 SSO 发布 | 配置凭证、租户白名单、允许工号并按 SSO runbook 验证 |
| 人员主库接管 LoginGrant | 不阻塞工程开发；阻塞人员自动维护 | 确认字段、唯一工号及人员生命周期服务 |
| 离职审批/通讯录定时同步 | 尚未实现，不宣称完成 | 确认事件、幂等/重试/撤权 SLA 后实现 |
| 公司/部门/项目/薪资数据范围 | 尚未实现 | 每个业务接口开发时强制补服务层权限及越权测试 |
| 完整业务变更/导出审计 | 当前仅安全事件 | 随写用例和导出用例设计，不开放未审计接口 |
| 初始 JS 包体积 | 不阻塞内网首期开发 | 后续按页面懒加载、评估首屏预算；未调高阈值隐藏警告 |
| 生产 HTTPS 与独立密钥 | 不阻塞本地开发；阻塞生产上线 | 当前 Compose 默认值仅适合本地演示 |

可信 CLI 开通的事件 actor 为空、target_user 指向新用户，不伪造员工自授权；
CLI 实际运维执行人还需依靠主机/运维审计记录。人事、项目、薪资、审批均未生成完整业务模型。

下一步：先配置本 ERP 独立飞书应用完成真实登录联调，再确认 HR 主库如何接管登录授权；
不要先导入 MMOS 真实用户或开放 Agent 写权限。
