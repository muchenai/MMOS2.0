# 本地数据库连接基线

> 原自根目录 `AGENTS.md`「本地数据库连接基线（2026-11-23）」按需外置，并补充跨平台（Linux/WSL 与 Windows）加载说明。通用开发启动步骤另见 [本地开发手册](runbooks/local-development.md)。

## 连接基线与红线

- 【必须 MUST】本机开发连接以当前工作区根目录 `.env` 为准，不依赖 `base.py` 默认值。以下启动步骤仅用于开发服务。
- 【禁止 MUST NOT】将加载开发配置的会话直接用于 Pytest，单个用例也可能清空缓存。测试请另开干净终端，按 [隔离与预检](runbooks/test-gate.md#隔离执行与环境预检) 选择临时容器或专用服务。
- 本机默认 PostgreSQL 连接为 `127.0.0.1:15432`，数据库 `mmos12_local_dev`，用户 `mmos12_local`。Docker 容器 `mmos12-local-postgres-1` 将宿主机 `15432` 映射到容器 `5432`。
- `.env.example` 中的 `5432` 仅是示例默认值，不代表本机当前端口。
- **严禁**把数据库密码写入文档、提交记录或对话输出。
- **严禁**执行 `docker compose down -v`，严禁删除 `mmos12-local_postgres-data` 数据卷。

## 启动与环境变量加载（跨平台）

使用既有本机开发环境时，先核对 Compose 项目名、端口和卷归属。确认 Docker 已启动且目标正确，再在仓库根目录拉起依赖。以下为该环境的命令，新工作区不能据此接管其他实例。

```bash
docker compose --env-file .env -p mmos12-local -f deploy/compose/compose.yaml up -d --pull never --wait postgres redis
```

确认容器健康、地址和库名匹配后，仅向开发进程加载本地可信配置。在其他终端或 IDE 启动的服务需分别加载。

- **Linux / macOS / WSL（bash / zsh）**：
  ```bash
  set -a
  source .env
  set +a
  ```
- **Windows（PowerShell）**：
  通过 IDE 的环境文件功能将当前工作区根目录的 `.env` 注入开发进程，或从仓库根目录按 [宿主开发](runbooks/local-development.md#宿主开发) 为每条命令指定同一份环境文件。检查、迁移、服务启动各自加载，先排除终端已有同名变量覆盖，勿打印凭据。
