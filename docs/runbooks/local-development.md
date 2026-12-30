# Local Development

先核对 [项目规则](../../AGENTS.md)、[开发与协作清单](../standards/common/change-delivery.md) 和 [工具版本](../../README.md#技术栈)。以下命令从仓库根目录执行。仅编辑文档无需启动应用。

1. 仅当根目录没有 `.env` 时，从 `.env.example` 创建本地副本，按本机填写连接。保留已有配置。本地文件系统开发保持 `TOS_ENABLED=false`。禁止提交密钥、快照或本地环境文件。
2. 执行 `pnpm install --frozen-lockfile` 和 `uv sync --project apps/erp-server --locked --dev`。需要 Playwright 自动化时再执行 `pnpm --filter @mmos/e2e exec playwright install chromium`。
3. 按下面一种方式启动。先查端口、运行中的容器、卷和目标库。迁移会写入目标库，只对已授权的开发库执行。有数据先核备份及恢复步骤。不要同时启动两套 API、Worker 或 Beat。

### 宿主开发

按 [本机连接基线](../local-dev-db.md) 仅启动 PostgreSQL 和 Redis。核实 `DJANGO_SETTINGS_MODULE=erp_server.settings.local`。使用自定义 Redis 端口时同步核对 `REDIS_PORT`、`REDIS_URL`、`CELERY_BROKER_URL`、`CELERY_RESULT_BACKEND`。先排除终端同名变量覆盖。以下每条命令分别从根目录加载配置，上一条的 `--env-file` 不会注入下一条命令。

1. 检查配置和迁移计划。先执行 `uv run --locked --project apps/erp-server --env-file .env python apps/erp-server/manage.py check`，再将末尾的 `check` 换成 `migrate --plan`。
2. 已确认开发库、授权和备份后才执行 `uv run --locked --project apps/erp-server --env-file .env python apps/erp-server/manage.py migrate`。
3. 分别在独立终端启动 API 与管理端。仅在需要本地任务且已隔离外部写入时启动 Worker。

```sh
uv run --locked --project apps/erp-server --env-file .env python apps/erp-server/manage.py runserver 127.0.0.1:8080
pnpm dev:web
uv run --locked --project apps/erp-server --env-file .env celery -A erp_server worker -l INFO
```

### 容器开发

[Compose](../../deploy/compose/compose.yaml) 默认项目名为 `enterprise-erp`，只换工作树仍可能使用同一实例和卷。先核对项目名、卷、端口与既有开发环境的归属。以下 `<项目名>` 要替换为已核实的独立项目名，依赖和应用使用同一名称。端口冲突先协调，不要停掉别人的服务。两种方式都会在 ERP 启动时迁移，已运行容器的热加载不会自动应用新增迁移。

- 容器后端热加载使用 `docker compose --env-file .env -p <项目名> -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml up -d erp-server celery-worker celery-beat`。核对宿主 8080，前端另起 `pnpm dev:web`。
- 整栈构建使用 `docker compose --env-file .env -p <项目名> -f deploy/compose/compose.yaml up -d --build`。核对宿主 80 及部署配置。该方式使用生产设置，首次开发优先选宿主开发。

### 核对结果

核对 [存活与就绪](../../README.md#本地启动) 以及所改入口。API 变化按 [契约流程](../../contracts/openapi/README.md) 处理。测试另按 [专用环境与预检](test-gate.md#隔离执行与环境预检) 操作，禁止复用业务连接和共享 Redis。

## Windows 局域网热加载入口（按需启用）

以下为特定机器的历史运行记录。实际目录、版本和端口须现场核对，不得据此切换服务。启用时前端使用 Vite 开发服务器，后端使用 Django `runserver` 自动重载，均读取本仓库当前工作目录（包含未提交修改）。当前配置由不入库的 `scratch/lan-runtime-env.ps1` 加载，保留原数据库、Redis、飞书登录和接口代理设置。

截至 2026-10-22，局域网按用户选择运行冻结版本：前端 `fce1a65`、后端 `685e26b`，不随工作目录修改更新。发布需先提交代码、验证、构建，再切换启动入口；恢复服务仅启动原产物。当前入口记录于 `D:/work/mmos-private-backups/output-row-release-20261022/` 和 `D:/work/mmos-private-backups/approval-routing-release-20261021/`。

仅在明确切换到热加载开发时，在两个终端分别执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scratch\run-lan-backend.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scratch\run-lan-frontend.ps1
```

- 前端访问地址：`http://192.168.90.16:4175`；API 代理到 `http://127.0.0.1:8080`。
- React、样式及前端源码保存后由 Vite 更新；已加载的 Python 文件修改后，Django 自动重启开发服务。
- 不使用 `vite preview` 或 `runserver --noreload`，它们不会按此方式自动加载源码变化。
- 启动前先检查端口占用，避免和旧发布版或另一个开发实例同时启动。
- 数据库模型变化仍需生成并完整应用迁移；依赖、环境变量变化需重新启动相应进程。Celery worker 不随 Django 自动重载，任务代码修改后需单独重启 worker。
- 这些本地启动脚本不入库；新机器先按上面的通用步骤准备环境。热加载不等于自动部署公网服务。

单机正式环境接入域名与 TLS 后，必须把 `DJANGO_SESSION_COOKIE_SECURE` 设为 `true`，并同步设置 HTTPS 的 `DJANGO_CSRF_TRUSTED_ORIGINS`。
