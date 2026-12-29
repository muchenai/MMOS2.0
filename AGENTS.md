# MMOS Engineering Rules

本文件是本仓库后续开发的工程约束。用户最新明确要求优先于本文件；技术基线变更时必须同步 README、依赖配置和 ADR。

## 长期原则与按需查阅文档

- 架构取舍与量化标尺：[项目级原则与量化成功标尺](docs/principles-and-goals.md)
- 新功能补充约束：[新功能约束（2026-12-22）](docs/engineering/2026-12-22-new-feature-guardrails.md)
- 本地数据库与容器启动：[本地数据库连接基线](docs/local-dev-db.md)（通用步骤另见 [本地开发手册](docs/runbooks/local-development.md)）
- 独立代码审查（审查窗口必读）：[独立审查质量规则](docs/review-quality-rules.md)
- 需求基线与三方交接（按需必读）：[长期需求文档依据与三方共享进度协议](docs/delivery-and-progress-protocol.md)
- 验证与 CI 核心入口：`pnpm verify`、`pnpm verify:static`、`pnpm verify:test-tools`，流水线说明见 [CI 运行手册](docs/runbooks/ci-pipeline.md)

## 固定技术栈

- 管理端：React 19 + TypeScript + Vite；页面统一使用 Ant Design，不再引入 HiUI。
- ERP：Python 3.13 + Django 5.2 LTS + Django Ninja + Django ORM。
- 数据与异步：PostgreSQL 18 + Redis + Celery；所有环境统一主版本。
- 登录：Django Session + 飞书 OAuth/SSO；长期令牌不得存入 localStorage。
- 审批：Django 内部固定轻量审批模块，不引入 BPMN、可视化设计器、复杂会签/或签、动态分支或表达式引擎。
- Assistant/Agent：位于Django `assistant`模块；当前不引入独立Agent服务或模型运行时，形成明确用例后再评审依赖。
- 文件：火山引擎 TOS，通过 Django Storage 统一访问。
- 部署：单服务器 Docker Compose + Nginx；未经明确需求不得引入 Kubernetes。
- 测试：后端与 Agent 使用 Pytest，关键用户流程使用 Playwright。

## Django 模块边界

- ERP 业务模块位于 `apps/erp-server/src/modules/<module>`。
- 运行时模块固定为`iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`和`assistant`；新增模块必须先证明不能并入现有职责。
- `api.py` 仅定义 Django Ninja 路由和 DTO；`services.py` 是公开服务入口，复杂用例放在本模块 `use_cases/`；`models.py` 或 `models/` 包只定义本模块数据，禁止同名文件和包并存；`tasks.py` 承载可重试的 Celery 入口。
- `models/__init__.py` 显式导出本模块模型；其他模块不能导入 `use_cases`、`dispatcher` 或外部适配器内部实现。路由和任务经本模块服务发起操作。跨模块模型导入仅用于关系定义和明确的只读查询。
- 跨模块写操作必须调用目标模块 `services.py` 的公开服务，不得跨模块直接保存对方 Model。
- 查询若跨多个模块，先建立明确的查询服务或只读投影，不把复杂业务逻辑塞进 API 层。
- 业务状态由领域模块拥有；`approval` 只拥有审批定义、实例、任务、动作和流转记录。
- 数据库变更必须使用 Django Migration；已应用 Migration 不得改写。
- 模型归属搬迁保留原 `db_table`，以新增 state-only migration 调整归属，并保留 ContentType/Permission 的 ID 与关联；禁止删表重建、自动合并身份或执行 `remove_stale_contenttypes` 清理搬迁中的权限。升级必须完整执行迁移图，不能在中间状态运行服务。
- `iam.FeishuIdentity` 是现有登录绑定；`iam.LegacyFeishuIdentity` 仅隔离历史 JSON 结构，不得加入登录或自动匹配。现有 JSON 骨架不代表业务字段、权限或审批闭环已完成。

## Assistant 与集成边界

- `assistant`必须使用真实Django用户上下文并调用目标模块`services.py`，不得直接保存其他模块Model。
- Assistant执行操作必须做身份、权限、数据范围、参数、幂等和审计校验；只生成建议时要与执行动作明确区分。
- 飞书、TOS 和其他外部系统经 `integration` 模块适配；业务模块只使用 Django `default_storage`，不得直接调用 TOS SDK；外部副作用通过 `transaction.on_commit` 投递 Celery。
- Celery 任务必须具备幂等键、有限重试和失败可观测性。外部通知失败不能反向判定 ERP 事务失败。
- Redis 只用于缓存、锁、限流、Celery Broker/Backend 和短期状态。

## 交付约束

- 字段未确认时只建立模块、接口边界、测试底座与文档，不猜测数据库字段和审批流程。
- REST 契约由 Django Ninja 生成并快照到 `contracts/openapi`，再生成 `packages/api-client`。
- 后端改动至少运行 Ruff、`pytest`、`python manage.py check` 和 Migration 漂移检查。
- 前端改动至少运行 ESLint、TypeScript、Vitest；关键业务闭环补 Playwright。
- OpenAPI 或 API 路由变更必须重新执行 `pnpm api-client:generate` 并提交契约与生成代码。
- 日志不得包含 Session、Token、密码、工资明细、身份证件或完整简历正文。
- 飞书身份首次匹配只能使用允许租户内已预开通的员工编号；不得按姓名、邮箱自动兜底或抢占已有绑定。LoginGrant 是技术授权名单，不是 HR 人员主库。
- 公共页面组件放在 `packages/ui`，请求使用生成的 API Client；401 撤销前端身份，非成功退出不能伪装为退出成功。
- 当前已提供安全审计本人/全量及项目 V1 的 PM 本人/PMO 全量数据范围样板，组织和薪资权限仍未完成。通讯录预检不是生产同步，不得据列表缺失自动离职。

## 本地与 CI 静态检查一致性

- 提交前执行 `pnpm verify:static`；改动检查工具时额外执行 `pnpm verify:test-tools`。
- Python 静态检查统一由 `scripts/static_checks.py` 定义范围，使用锁定依赖版本；workflow 与本地复用，不维护两套名单。
- 新增 Python 工具目录时同时扩展共享检查入口和范围测试；不得通过关闭规则或放宽历史迁移豁免绕过失败。
- `scripts/static_checks.py` 同时强卡两项规则门禁：禁止仓内出现竞争锁文件（仅允许 `pnpm-lock.yaml` 与 `apps/erp-server/uv.lock`），以及根 `AGENTS.md` 体积 ≤16384 B 且其引用的仓内 `docs/*.md` 指针全部有效。
- 报告需区分局部验证、本地验证与指定提交的完整远端 CI 结果；未完成的 CI 不得声明通过。

## 本地数据库连接基线（摘要）

- 本机开发与定向测试以仓库根目录 `.env` 为准（不使用 `base.py` 默认值），PostgreSQL 默认映射 `127.0.0.1:15432`（库 `mmos12_local_dev`、用户 `mmos12_local`）。
- 严禁将数据库密码写入文档、提交记录或对话输出；严禁执行 `docker compose down -v` 或删除 `mmos12-local_postgres-data` 数据卷。完整跨平台启动与加载步骤见 [本地数据库连接基线](docs/local-dev-db.md)。

## 浏览器验收约定（2026-11-12）

- 需要浏览器进行页面展示、交互或响应式验收时，统一使用 ChatGPT 内置浏览器。
- 不以外部 Chrome、Edge 或独立 Playwright 浏览器替代内置浏览器验收；内置浏览器不可用时明确报告阻塞，不擅自切换。
- 单元测试、接口测试、类型检查和静态检查继续通过命令执行。
- 验证报告区分自动化测试与内置浏览器实际验收，不将其他方式的结果描述为内置浏览器验收。本约定优先于上文通用 Playwright 要求。

## 独立审查与进度协同（按需加载）

- 执行独立代码审查时，必读 [独立审查质量规则](docs/review-quality-rules.md) 与 [长期需求文档依据与三方共享进度协议](docs/delivery-and-progress-protocol.md)，按固定提交、权限全链路、完整数据链与四路径闭环出具独立结论。
- 三方协作进度唯一主记录位于 **Git 主工作区** 的 `<主工作区>/docs/project-progress.md`（通过 `git worktree list` 首项主工作区路径或 `MMOS_PRIMARY_REPO_DIR` 定位）；其他 worktree 严禁将各自检出副本当作独立可写主记录，写入前重读主工作区文件并仅追加本角色记录，完整交接协议见 [长期需求文档依据与三方共享进度协议](docs/delivery-and-progress-protocol.md)。
