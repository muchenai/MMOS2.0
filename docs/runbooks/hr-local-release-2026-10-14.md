# 人事展示本地发布记录（2026-10-14）

## 结论与边界

用户明确授权备份后合入本地 main、升级原库并重启开发后端、Worker、Beat。不推送远端，不自动授予账号权限，不启用审批业务处理或飞书回写。

- 本地 `main` 从 `74971aac318ddc03a46a959b97e55fb6a8c08f75` 快进到已审查的 `f4917b3d48afc04e8d8aadfcf62d67840691d6e6`。
- 原库 `enterprise_erp`，PostgreSQL 18；新增 integration 0017、0018、0019 展示缓存迁移，原有 137 张表保留，新增 `feishu_approval_display_metadata`。
- 所有原业务行、权限授权、身份绑定、任职记录在迁移前后指纹一致。仅新增三条迁移记录、一个 ContentType 及展示缓存结构；没有自动新增角色授权。
- 权限模式保持 GRANULAR。配置及运行时审批业务处理保持关闭，配置飞书回写保持关闭；长连接保持仅观察。公司/目录权威模式及导入、账号开通配置未变更。
- 未对正式人员执行导入、异动、离职撤权、账号开通、消息发送或飞书写回。身份关联仅移除独立前端入口，后台绑定/SSO能力保留。

## 备份与恢复演练

真实备份和指纹证据位于仓库外受限 ACL 目录，仅当前 Windows 用户和 SYSTEM 可访问；不要上传 Git 或公开云盘。

```text
D:/tmp/mmos-hr-display-release-d31ccca7e46d4967b6b413fd84daf690/
  database.dump
  report.json
  before.json
  rehearsal-after.json
  rehearsal-migrate.log
  original-after.json
  original-migrate.log
```

`database.dump` SHA256：

```text
e176b8be06b311ba38023bc78337d7ad628f157ad3f74b9abd2fc460cfb41c8e
```

流程：停止本项目 ERP/Worker/Beat/观察监听器 → PG18 custom dump → 独立、无宿主端口的任务专属 PG18 容器恢复 → 对比全部表行哈希、序列、列定义、索引及约束 → 演练完整新增迁移并检查原表数据不变 → 再核对原库未变 → 本地快进合并 → 原库执行完整迁移图 → 重建运行服务。PostgreSQL、Redis 未停止，未清库，也未改写历史迁移。

演练副本校验成功后，精确核对任务标签再删除本次恢复容器及其副本卷；上述私有备份保留。旧 ERP 镜像另有本地回退标签 `mmos-erp-rollback:d31ccca7e46d4967b6b413fd84daf690`。不得直接反向迁移、清库恢复或在新业务数据写入后盲目恢复旧备份；需要回退时先停写、另行备份并评估展示表/代码版本兼容性。

## 开发运行方式

- 前端：Vite 7.3.6、HMR、4175，监听 `0.0.0.0`，从本地 main 启动。
- 后端：Compose dev 覆盖中的 Django `runserver 0.0.0.0:8080`，绑定本地 main 的 src，支持代码自动重载。
- Celery Worker、Beat 和独立长连接观察器使用同一版本源码与新镜像；Celery/监听器不支持 Django 式热重载，修改相关代码后要手动重启。
- Nginx 已 reload，容器健康；本次业务入口使用 4175，不以宿主机 80 端口作为验收入口。

系统默认 Node 为 22.21.1，与仓库固定的 22.22.2 不同。本次从 Node 官方站点下载 22.22.2 Windows x64 压缩包并核对官方 SHASUMS256，在任务本地目录运行，不修改全局 Node：

```text
D:/tmp/mmos-node-22.22.2/node-v22.22.2-win-x64/node.exe
```

启动 Vite、前端检查及浏览器 runner 的子进程 PATH 已优先使用该运行时；pnpm 10.27.0。开发前端由隐藏窗口进程运行，日志在忽略的 `scratch/local-web-4175.*.log`，关闭机器后需重新启动，不是开机服务。

飞书回调仍为 `http://192.168.90.10:4175/api/v1/iam/feishu/callback`。需要 SSO 时应从 `http://192.168.90.10:4175/` 打开，避免 localhost 与 IP 的 Session Cookie 不同源。内置浏览器现有会话已失效，用户需要重新登录；未伪造 Session 或建立正式测试登录。

### 运行验证

| 检查 | 结果 |
| --- | --- |
| 8080 `/health/live`、`/health/ready` | HTTP 200 |
| localhost:4175 首页 | HTTP 200 |
| 192.168.90.10:4175 `/health/ready` | 代理 HTTP 200 |
| 新审批列表 API 未登录访问 | HTTP 401，未绕过认证 |
| Compose config --quiet | 通过 |
| Celery inspect ping | 一个 Worker 正常 pong |
| `listen_feishu_approvals --check` | receive_only 预检通过 |
| ERP/Nginx/PostgreSQL/Redis 容器 | healthy |
| Worker/Beat/独立监听器 | running |
| Beat 展示资料任务 | 每 60 秒调度 `queue_approval_display_reads_task` |

部署后真实 Worker 已通过飞书只读接口补读展示元数据，核验时 10 条为 READ，无错误码；审批编号 `202610130120` 对应安全元数据已读取。长连接继续收到观察回执，核验时 12 条均为 OBSERVED，ApprovalEvidence 数量仍为 0。这些是当时观测值，会随后续事件增加；不代表 HR 已生效，也不代表已补齐所有历史审批。

部署预检时 Windows 直连本机 Docker 5432 映射收到连接被关闭，而 ERP 容器内数据库连接正常。因此备份校验/迁移使用 Docker 内网和私有 stdin 参数，不更改数据库认证、密码或 ACL。该现象的宿主机根因未在本次查明，不宣称 Navicat 直连已验收；专属测试端口 55434 可正常运行回归。

## 合并后实际回归

以下均从合并后的 main 执行，不复用修改前结果；真实数据库仅用于迁移检查，测试写入使用专属 PG18 测试库，不触碰原库：

| 实际命令 | 结果 |
| --- | --- |
| `pnpm install --frozen-lockfile` | 通过，锁文件未变 |
| `pnpm typecheck` | 通过 |
| `pnpm lint` | 通过 |
| `pnpm contracts:check` | 通过，OpenAPI/生成客户端一致 |
| `pnpm build:web` | 通过；保留约 811kB 共享 chunk 警告 |
| `uv run ruff check . ../../tests/e2e/run-hr-e2e.py ../../tests/e2e/run-project-e2e.py` | 通过 |
| `uv run ruff format --check . ../../tests/e2e/run-hr-e2e.py ../../tests/e2e/run-project-e2e.py` | 640 文件通过 |
| `python manage.py migrate --noinput` | 隔离恢复库及原库分别通过 |
| `python manage.py check` | 隔离恢复库及原库分别通过 |
| `python manage.py makemigrations --check --dry-run` | 隔离恢复库及原库分别通过，无漂移 |
| `python manage.py migrate --check` | 隔离恢复库及原库分别通过 |
| `uv run pytest tests/test_hr_display.py tests/test_granular_settlement_catalog.py --create-db --junitxml=../../scratch/hr-display/merged-backend.xml` | 42 通过，36.54s |
| `pnpm --filter @mmos/web-admin exec vitest run src/features/hr/HrPages.test.tsx src/features/projects/MasterDataPage.test.tsx src/features/projects/GranularPermissions.test.tsx src/features/organization-sync/SyncCenterPage.test.tsx` | 4 文件、72 项通过，81.99s |
| `pnpm test:e2e:hr` | GRANULAR/LEGACY 两个真实 HTTP wrapper 通过，41.218s；每种模式只跳过另一模式的 Playwright 场景，两种目标场景均已执行通过 |

没有在本次部署后重跑全量后端、全量前端或全量项目端到端；此前覆盖范围及历史已修正的失败见主运行手册，不合并描述成全量通过。保留 NO_COLOR/FORCE_COLOR 提示，不删除测试或隐藏构建警告。

## 后续真实账号验收

重新登录后检查人员主库、人事审批、人事异动和统一同步中心。审批读取必须同时具备 `hr.view_people` 与 `integration.view_approval_events`；异动还需 `hr.view_assignment_history`，并服从数据范围交集。没有菜单或 403 时先核对这些实际授权，不可为了展示自动给全量权限。

本次不包含真实 HR 生效、离职撤权、飞书回写、账号自动开通或公网审批 HTTP 接入。OBSERVED 不释放为可执行事件；这些需要另行独立验收和授权。
