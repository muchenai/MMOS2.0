# Local Development

1. 从 `.env.example` 创建 `.env` 并替换本地秘密。
2. 执行 `pnpm install --frozen-lockfile`，并在`apps/erp-server`执行`uv sync --locked --dev`。
3. 执行 `docker compose -f deploy/compose/compose.yaml up -d postgres redis`。本地保持 `TOS_ENABLED=false` 时使用文件系统存储。
   如果主机6379端口已被占用，同时调整`.env`中的`REDIS_PORT`和`REDIS_URL`，例如使用`6380`与`redis://localhost:6380/0`；容器内部仍使用6379。
4. 在 ERP 服务执行 `uv run python manage.py migrate` 和 `uv run python manage.py runserver 0.0.0.0:8080`。
5. 另开进程执行Celery Worker和`pnpm dev:web`；Assistant由Django进程统一提供。
6. API 变更后在仓库根目录执行`pnpm api-client:generate`，再执行`pnpm contracts:check`确认快照无漂移。

禁止把本地 `.env`、数据库快照或 TOS 测试凭据提交到仓库。

单机正式环境接入域名与 TLS 后，必须把 `DJANGO_SESSION_COOKIE_SECURE` 设为 `true`，并同步设置 HTTPS 的 `DJANGO_CSRF_TRUSTED_ORIGINS`。
