# Enterprise ERP

供公司内部使用的经营管理 ERP。当前采用 React 管理端、Django 模块化单体、PostgreSQL、Redis、Celery 和 Docker Compose，优先保证单人开发时的可理解性、数据正确性、权限和审计。

## 当前业务范围

- 人事管理：员工档案、入职、转正、调岗、调部门、离职、状态与历史变更。
- 标注类型项目：项目、成员、批次、工作分配、产量、工时、质检、返工和交付验收。
- 薪资管理：数据采集、试算、核算、复核、锁定和历史记录。
- 轻量审批：仅固定流程，不建设 BPMN、流程设计器、复杂会签/或签和表达式引擎。
- Assistant / Agent：后续提供查询和受控操作，始终复用 ERP 的身份、权限、数据范围、领域服务和审计。

明确不建设银行代发、个税申报、社保公积金申报、财务凭证或完整财务系统。

## 技术栈

| 层级 | 选型 |
| --- | --- |
| 管理端 | Node.js 22.21.1、pnpm 10.27.0、React 19.2、TypeScript 5.9、Vite 7.3.6、Ant Design 6 |
| ERP 后端 | Python 3.13、Django 5.2.17、Django Ninja 1.7、Django ORM |
| 数据与异步 | PostgreSQL 18、Redis 8、Celery 5.6 |
| 登录 | Django Session、HttpOnly Cookie、CSRF、飞书 OAuth/SSO |
| 文件 | 火山引擎 TOS，通过 Django Storage 访问 |
| 部署 | Gunicorn、Nginx、Docker Compose、单服务器 |
| 测试 | Pytest、pytest-django、Ruff、Vitest、Testing Library、Playwright |

## 工程结构

```text
enterprise-erp/
├── apps/
│   ├── web-admin/              # React 管理端
│   └── erp-server/             # Django 业务权威服务和 Assistant 入口
├── packages/                   # UI、TypeScript 配置、OpenAPI 客户端
├── contracts/                  # OpenAPI 与必要的异步消息契约
├── tests/                      # E2E 和性能测试
├── deploy/                     # Docker Compose 与 Nginx
└── docs/                       # ADR、领域、权限、数据库与运维资料
```

Django 运行时只保留九个模块：

```text
apps/erp-server/src/modules/
├── iam/                        # 用户、Session、飞书SSO、角色和权限
├── organization/               # 公司、部门、岗位
├── hr/                         # 员工档案和入转调离
├── annotation/                 # 标注项目全流程
├── payroll/                    # 薪资采集、计算、复核、锁定和历史
├── approval/                   # 固定轻量审批
├── integration/                # 飞书、TOS和其他外部适配
├── audit/                      # 操作、敏感访问和导出审计
└── assistant/                  # 受权限约束的Assistant/Agent入口
```

每个业务模块使用 `api.py`、`models.py` 或 `models/` 包、公开 `services.py`、`tasks.py`、`migrations/` 和 `tests/`。复杂用例按职责放入 `use_cases/`，不同时创建 `services.py` 和 `services/` 包。跨模块写操作必须调用目标模块 `services.py`，不能导入其他模块内部用例或直接保存其 Model。

模型归属纠偏已将 44 个错放于 annotation 的模型迁入 HR、薪资、审批、集成、IAM 和审计。
物理表名保持不变，annotation 中保留 28 个项目/经营配套模型，并按 partners、projects、execution、legacy_finance 分文件。
其中 JSON 骨架仍只是存量结构，不能据表数量判断业务已完成。

已有数据库不能随意删除旧模型 ContentType 或重建表。迁移需同时移动权限标签、保留权限 ID，
按[模型归属升级手册](docs/runbooks/model-ownership-upgrade.md)完成备份恢复验证和停写升级。

## 本地启动

前置条件：Node.js 22.21.1、pnpm 10.27.0、Python 3.13.13（由 uv 管理）、uv 0.11.14 和 Docker。

```bash
cp .env.example .env
pnpm install --frozen-lockfile
pnpm --filter @enterprise-erp/e2e exec playwright install chromium
(cd apps/erp-server && uv sync --locked --dev)
docker compose -f deploy/compose/compose.yaml up -d --build
```

分别启动开发进程：

```bash
cd apps/erp-server && uv run python manage.py runserver 0.0.0.0:8080
cd apps/erp-server && uv run celery -A erp_server worker -l INFO
pnpm dev:web
```

健康检查和 API 入口：

- 存活检查：`GET /health/live`
- 就绪检查：`GET /health/ready`，检查 PostgreSQL 和 Redis
- API 根入口：`GET /api/v1/`
- OpenAPI：`GET /api/v1/openapi.json`
- Swagger UI：`GET /api/v1/docs`

生成并检查 API 契约：

```bash
pnpm api-client:generate
pnpm contracts:check
```

执行工程检查：

```bash
pnpm verify
```

也可以分别执行：

```bash
pnpm lint
pnpm typecheck
pnpm test:web
pnpm build:web
cd apps/erp-server && uv run ruff check .
cd apps/erp-server && uv run ruff format --check .
cd apps/erp-server && uv run python manage.py check
cd apps/erp-server && uv run python manage.py makemigrations --check --dry-run
cd apps/erp-server && uv run pytest
pnpm test:e2e
```

## 工程边界

- Django 和 PostgreSQL 是业务事实与状态的唯一权威源。
- `assistant` 只能通过各领域模块公开服务查询或执行动作，不得绕过权限、数据范围、审批和审计直接修改其他模块数据。
- `approval` 只拥有固定审批实例、任务、动作和流转记录；领域状态由领域服务更新。
- Redis 只用于缓存、锁、限流和 Celery，不作为业务权威源。
- 外部副作用在数据库事务提交后投递 Celery；任务必须有幂等键、有限重试和失败记录。
- 浏览器使用 Django Session，长期凭据不得写入 `localStorage`。
- 业务字段未确认前，不创建猜测性的 Model、Migration、状态和审批节点。
- 本地未启用 TOS 时使用文件系统；生产使用私有 TOS Bucket 和短期签名 URL。

领域范围见 [docs/domain/README.md](docs/domain/README.md)，架构决策见 [docs/adr/README.md](docs/adr/README.md)。

## MMOS 复用落地

管理端已接入公共布局、主题、列表/详情容器、六类页面状态、飞书登录页、会话管理和安全审计。
Django 已接入 state/PKCE、工号授权匹配、身份绑定、Session/CSRF 和安全事件。
默认未配置飞书时显示“飞书登录暂未开放”，不会提供模拟登录或本地密码绕过。

员工无需注册 ERP 密码，但必须有内部技术身份和授权来源。当前由最小 LoginGrant 名单预开通，
现有 Person 和 EmploymentAssignment 已有基础表，但 LoginGrant 尚未被完整 HR 授权闭环替代；
自动离职同步、完整组织/薪资数据权限仍未完成。

飞书审批回调当前已在 Nginx 和 Django 双层隔离：统一返回 503，不解析事件、不回显 challenge、不写入收件箱。
验签、租户验证、重放防护、JSON 事件接收、可靠入队、详情拉取和业务生效闭环仍待实现；没有允许绕过安全实现的开关。
2026-09-17 已在保留原数据库和数据卷的前提下应用 7 个模型归属迁移并恢复服务，详见
[`docs/runbooks/model-ownership-upgrade.md`](docs/runbooks/model-ownership-upgrade.md)。审批同步暂停不影响飞书登录路由。

详见 [飞书 SSO 运维与联调](docs/runbooks/feishu-sso.md) 和
[MMOS 复用边界 ADR](docs/adr/0005-mmos-reuse-and-feishu-sso.md)。

所有上述命令默认从仓库根目录执行。PowerShell 首次准备环境使用
`Copy-Item .env.example .env`；依赖同步用 `uv sync --project apps/erp-server --locked --dev`。
Compose 读取根 `.env`，直接运行 Django 则需要在终端/IDE 注入环境变量。
运行后端测试前启动 PostgreSQL 18；Pytest 创建独立 `test_enterprise_erp` 测试库，
不要将测试连接指向生产。Playwright 默认自动启动 Django:18080 与 Vite:4173；
设置 `E2E_BASE_URL` 时使用已有部署，不另启动进程。
