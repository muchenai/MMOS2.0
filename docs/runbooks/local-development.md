# Local Development

1. 从 `.env.example` 创建 `.env` 并替换本地秘密。
2. 执行 `pnpm install --frozen-lockfile`，并在`apps/erp-server`执行`uv sync --locked --dev`。
3. 执行 `docker compose -f deploy/compose/compose.yaml up -d postgres redis`。本地保持 `TOS_ENABLED=false` 时使用文件系统存储。
   如果主机6379端口已被占用，同时调整`.env`中的`REDIS_PORT`和`REDIS_URL`，例如使用`6380`与`redis://localhost:6380/0`；容器内部仍使用6379。
4. 在 ERP 服务执行 `uv run python manage.py migrate` 和 `uv run python manage.py runserver 0.0.0.0:8080`。
5. 另开进程执行Celery Worker和`pnpm dev:web`；Assistant由Django进程统一提供。
6. API 变更后在仓库根目录执行`pnpm api-client:generate`，再执行`pnpm contracts:check`确认快照无漂移。

禁止把本地 `.env`、数据库快照或 TOS 测试凭据提交到仓库。

## Windows 局域网热加载入口（按需启用）

以下是热加载开发方式，不代表当前局域网运行方式。启用时前端使用 Vite 开发服务器，后端使用 Django `runserver` 自动重载，均读取本仓库当前工作目录（包含未提交修改）。当前配置由不入库的 `scratch/lan-runtime-env.ps1` 加载，保留原数据库、Redis、飞书登录和接口代理设置。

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
