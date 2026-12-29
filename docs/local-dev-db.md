# 本地数据库连接基线

> 原自根目录 `AGENTS.md`「本地数据库连接基线（2026-11-23）」按需外置，并补充跨平台（Linux/WSL 与 Windows）加载说明。通用开发启动步骤另见 [本地开发手册](runbooks/local-development.md)。

## 连接基线与红线

- 本仓库本机开发与定向测试以仓库根目录 `.env` 为准，不使用 `base.py` 的默认数据库值。
- 本机默认 PostgreSQL 连接为 `127.0.0.1:15432`，数据库 `mmos12_local_dev`，用户 `mmos12_local`。Docker 容器 `mmos12-local-postgres-1` 将宿主机 `15432` 映射到容器 `5432`。
- `.env.example` 中的 `5432` 仅是示例默认值，不代表本机当前端口。
- **严禁**把数据库密码写入文档、提交记录或对话输出。
- **严禁**执行 `docker compose down -v`，严禁删除 `mmos12-local_postgres-data` 数据卷。

## 启动与环境变量加载（跨平台）

执行后端 Django 命令或 Pytest 前，先确认 Docker 引擎（或 Docker Desktop）已启动，再在仓库根目录拉起本地 PostgreSQL 与 Redis 容器：

```bash
docker compose --env-file .env -p mmos12-local -f deploy/compose/compose.yaml up -d --pull never --wait postgres redis
```

确认容器处于健康状态且 `127.0.0.1:15432` 可连接后，加载仓库根目录 `.env` 再执行 Django 或 Pytest：

- **Linux / macOS / WSL（bash / zsh）**：
  ```bash
  set -a
  source .env
  set +a
  ```
- **Windows（PowerShell）**：
  从当前仓库根目录加载 `.env`（例如历史主工作目录 `C:\MMOS2.0\.env`），将非注释 `KEY=VALUE` 导入当前会话环境变量后再执行命令。
