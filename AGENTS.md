# MMOS Engineering Rules

适用于开发者和编程 Agent。用户最新明确要求优先。约束等级见 [规范索引](docs/standards/README.md#规则效力)。技术基线变化必须同步 README、依赖配置和 ADR。

## 长期原则与按需查阅文档

- 架构取舍与量化标尺：[项目级原则与量化成功标尺](docs/principles-and-goals.md)
- 新功能补充约束：[新功能约束（2026-12-22）](docs/engineering/2026-12-22-new-feature-guardrails.md)
- 【必须 MUST】先按 [变更与协作清单](docs/standards/common/change-delivery.md) 核实目标、分支、现有修改、复用入口和验收范围。常规开发用 `codex/develop`，`main` 串行集成。并行需求隔离，公共文件协调到人。
- 【禁止 MUST NOT】越权改动、覆盖他人工作、降低检查或伪造验证。提交、合并、推送、部署和破坏性操作分别核实授权。
- 前端开发前必须阅读 [前端工程规范](docs/standards/frontend/development.md) 和 [UI 与交互规范](docs/standards/frontend/ui-standards.md)，调整 UI 时对照 [正反例图册](docs/standards/frontend/ui-examples.md)，交付前核对 [提测自查清单](docs/standards/frontend/ui-checklist.md)。
- 后端开发前必须阅读 [后端开发规范](docs/standards/backend/development.md)，交付前核对 [后端清单](docs/standards/backend/checklist.md)。
- 涉及模型、索引、迁移或存量数据时，遵循 [数据库开发规范](docs/standards/database/development.md) 和 [迁移与恢复规范](docs/standards/database/migration.md)，核对 [数据库清单](docs/standards/database/checklist.md)。
- 多端联动时同时遵循相关规范，按 [跨端验收清单](docs/standards/common/integration-checklist.md) 检查契约、权限、非空数据及失败重试。
- 本地数据库与容器启动：[本地数据库连接基线](docs/local-dev-db.md)（通用步骤另见 [本地开发手册](docs/runbooks/local-development.md)）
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
- 自动化测试使用 Pytest、Vitest 和 Playwright，实页验收按下文执行。

## Django 模块边界

- ERP 业务模块位于 `apps/erp-server/src/modules/<module>`。
- 运行时模块固定为`iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`和`assistant`；新增模块必须先证明不能并入现有职责。
- `api.py` 和拆分路由只处理 HTTP 契约、身份传递和服务调用；`services.py` 是公开服务入口，复杂用例放在本模块 `use_cases/`；`models.py` 或 `models/` 包只定义本模块数据，禁止同名文件和包并存；`tasks.py` 承载可重试的 Celery 入口。
- `models/__init__.py` 显式导出本模块模型；其他模块不能导入 `use_cases`、`dispatcher` 或外部适配器内部实现。路由和任务经本模块服务发起操作。跨模块模型导入仅用于关系定义和明确的只读查询。
- 跨模块写操作必须调用目标模块 `services.py` 的公开服务，不得跨模块直接保存对方 Model。
- 查询若跨多个模块，先建立明确的查询服务或只读投影，不把复杂业务逻辑塞进 API 层。
- 领域拥有业务状态。审批分派、候选和操作授权按 [ADR-0008](docs/adr/0008-configurable-project-approval.md) 区分。
- 数据库变更必须使用 Django Migration；已应用 Migration 不得改写。
- 模型归属搬迁保留原 `db_table`，以新增 state-only migration 调整归属，并保留 ContentType/Permission 的 ID 与关联；禁止删表重建、自动合并身份或执行 `remove_stale_contenttypes` 清理搬迁中的权限。升级必须完整执行迁移图，不能在中间状态运行服务。
- `iam.FeishuIdentity` 是现有登录绑定；`iam.LegacyFeishuIdentity` 仅隔离历史 JSON 结构，不得加入登录或自动匹配。现有 JSON 骨架不代表业务字段、权限或审批闭环已完成。

## Assistant 与集成边界

- `assistant`必须使用真实Django用户上下文并调用目标模块`services.py`，不得直接保存其他模块Model。
- Assistant执行操作必须做身份、权限、数据范围、参数、幂等和审计校验；只生成建议时要与执行动作明确区分。
- 飞书、TOS 和其他外部系统经 `integration` 模块适配；业务模块只使用 Django `default_storage`，不得直接调用 TOS SDK。提交触发的异步副作用通过 `transaction.on_commit` 投递 Celery。受控上传按 [ADR-0006](docs/adr/0006-controlled-commercial-files.md) 预留、存储、复核授权及补偿。
- Celery 任务必须具备幂等键、有限重试和失败可观测性。外部通知失败不能反向判定 ERP 事务失败。
- Redis 只用于缓存、锁、限流、Celery Broker/Backend 和短期状态。

## 交付约束

- 字段未确认时只建立模块、接口边界、测试底座与文档，不猜测数据库字段和审批流程。
- 后端改动至少运行 Ruff、`pytest`、`python manage.py check` 和 Migration 漂移检查。
- 前端改动至少运行 ESLint、TypeScript、Vitest；关键业务闭环补 Playwright。
- API 路由或 OpenAPI 变化必须执行 `pnpm api-client:generate` 和 `pnpm contracts:check`，核对契约、生成类型和 CLI 清单，获准提交时一并纳入相关变化。
- 日志不得包含 Session、Token、密码、工资明细、身份证件或完整简历正文。
- 飞书身份首次匹配只能使用允许租户内已预开通的员工编号；不得按姓名、邮箱自动兜底或抢占已有绑定。LoginGrant 是技术授权名单，不是 HR 人员主库。
- 公共页面组件放在 `packages/ui`，请求使用生成的 API Client；401 撤销前端身份，非成功退出不能伪装为退出成功。
- 按入口、角色、对象和字段验证权限，不从模块完成度推定授权。通讯录预检不得代替生产同步或据列表缺失自动离职。

## 本地与 CI 静态检查一致性

- 提交前执行 `pnpm verify:static`；改动检查工具时额外执行 `pnpm verify:test-tools`。
- Python 静态检查统一由 `scripts/static_checks.py` 定义范围，使用锁定依赖版本；workflow 与本地复用，不维护两套名单。
- 新增 Python 工具目录时同时扩展共享检查入口和范围测试；不得通过关闭规则或放宽历史迁移豁免绕过失败。
- `scripts/static_checks.py` 仅允许 `pnpm-lock.yaml` 与 `apps/erp-server/uv.lock`，要求根 `AGENTS.md` ≤16384 B 且仓内文档指针有效。规范链接、图例、示例及历史迁移另按 [检查范围](docs/standards/README.md#本地检查) 核对，不从基础检查推断通过。
- 报告需区分局部验证、本地验证与指定提交的完整远端 CI 结果；未完成的 CI 不得声明通过。

## 本地数据库连接基线（摘要）

- 开发连接以根目录 `.env` 为准。定向与全量测试均须先按 [测试隔离手册](docs/runbooks/test-gate.md) 核实专用服务。禁止直接继承业务库或共享缓存。
- 严禁将数据库密码写入文档、提交记录或对话输出；严禁执行 `docker compose down -v` 或删除 `mmos12-local_postgres-data` 数据卷。完整跨平台启动与加载步骤见 [本地数据库连接基线](docs/local-dev-db.md)。

## 浏览器验收约定（2026-11-12）

- 需要浏览器进行页面展示、交互或响应式验收时，统一使用 ChatGPT 内置浏览器。
- 不以外部 Chrome、Edge 或独立 Playwright 浏览器替代内置浏览器验收；内置浏览器不可用时明确报告阻塞，不擅自切换。
- 单元测试、接口测试、类型检查和静态检查继续通过命令执行。
- 验证报告区分自动化测试与内置浏览器实际验收，不将其他方式的结果描述为内置浏览器验收。

## 独立审查与进度协同（按需加载）

- 执行独立代码审查时，必读 [独立审查质量规则](docs/review-quality-rules.md) 与 [长期需求文档依据与三方共享进度协议](docs/delivery-and-progress-protocol.md)，按固定提交、权限全链路、完整数据链与四路径闭环出具独立结论。
- 三方协作进度唯一主记录位于 **Git 主工作区** 的 `<主工作区>/docs/project-progress.md`（通过 `git worktree list` 首项主工作区路径或 `MMOS_PRIMARY_REPO_DIR` 定位）；其他 worktree 严禁将各自检出副本当作独立可写主记录，写入前重读主工作区文件并仅追加本角色记录，完整交接协议见 [长期需求文档依据与三方共享进度协议](docs/delivery-and-progress-protocol.md)。
