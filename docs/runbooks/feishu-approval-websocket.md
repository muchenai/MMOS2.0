# 飞书审批 SDK 长连接：仅观察接收

日期：2026-10-13，北京时间。

## 范围

使用 ERP 应用的官方 Python SDK 长连接接收原生 `approval_instance` v1 事件。长连接无需公网入站地址；飞书登录仍使用原 OAuth 回调，二者不能混用。仅限企业自建应用。

事件在现有 Inbox 保存最小摘要、配置版本、业务哈希和 SDK_WEBSOCKET 来源，状态为 OBSERVED。不会修改人员、任职、登录权限或飞书通讯录，不投递 HR 业务任务。数据库约束和 Worker 均拒绝其自动转为可执行状态；日后正式处理需另行设计、确认和审计历史释放。

【禁止 MUST NOT】为长连接放开 HTTP 入口或用临时密钥冒充已完成验签。仓内 [Nginx 配置](../../deploy/compose/nginx.conf) 拒绝审批回调并返回 503。[Django 接收服务](../../apps/erp-server/src/modules/integration/use_cases/approval_inbox.py) 有独立验签和配置判断。部署时分别核对，不能由网关响应推断应用行为。

## 启用前条件

1. 合并代码、同步锁定依赖并构建 ERP 镜像。
2. 对目标本地库备份并验证可恢复；取得本次升级确认后执行全图迁移，包括 integration 0016。监听器自身不执行迁移，未升级时预检失败退出。
3. `FEISHU_CLIENT_ID/FEISHU_CLIENT_SECRET` 是当前 ERP 应用，不是 lark-cli 默认应用；`FEISHU_ALLOWED_TENANT_KEYS` 只配置已核实的单租户。
4. 同步配置绑定有效公司根节点、有效租户，`read_enabled=true`。仅观察允许 INITIALIZING，不要求也不改变首次权威切换。
5. 在私有 `.env` 设置 `FEISHU_APPROVAL_WEBSOCKET_ENABLED=true`，保持 `FEISHU_APPROVAL_PROCESSING_ENABLED=false`。不提交 `.env`，不在聊天中发送凭证。

本手册描述操作步骤，不凭命令示例宣称已执行。2026-10-13 本地实际升级、通道和订阅结果见 [启用记录](feishu-websocket-activation-2026-10-13.md)，其他环境仍需独立确认和验收。

## 本地原生进程

在仓库根目录执行，使用已经核实的本地数据库连接参数；根 `.env` 的连接若是 Compose 服务名 `postgres`，原生进程应显式改为本机实际地址，不输出密码：

```powershell
uv sync --project apps/erp-server --locked --dev
uv run --project apps/erp-server --env-file .env python apps/erp-server/manage.py listen_feishu_approvals --check
uv run --project apps/erp-server --env-file .env python apps/erp-server/manage.py listen_feishu_approvals
```

`--check` 只读迁移和配置、确认 SDK 可导入，不联网、不订阅、不写库。成功输出 `feishu_ws_preflight_ok receive_only` 不表示 SDK 已在线。

进程通过 Ctrl+C/SIGTERM 停止；不需开 4175 或其他监听端口。Django HTTP 可继续热加载；SDK 代码更改后需单独重启本进程。

## Docker Compose 开发进程

从仓库根目录执行；首次镜像构建不会迁移数据库：

```powershell
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events config --quiet
docker compose --env-file .env -f deploy/compose/compose.yaml build erp-server
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events run --rm --no-deps feishu-approval-listener python manage.py listen_feishu_approvals --check
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events up -d feishu-approval-listener
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events logs --tail 50 feishu-approval-listener
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events stop feishu-approval-listener
```

配置变化使用 `up -d --force-recreate feishu-approval-listener`；单纯代码变化用 `restart feishu-approval-listener`。镜像依赖变更先重新 build。监听器无 ports、无自动 migrate，容器启动失败最多由 Compose 重启三次；SDK 已运行时按官方协议自行重连。

## 飞书控制台与审批定义

1. 先启动监听进程，确认实际 `feishu_ws_connected`，这不是 `starting` 或预检成功。
2. 在当前 ERP 应用的“事件与回调 → 事件配置”选择“使用长连接接收事件”，保持原来权限和通讯录可见范围。正式切换/发布前另经管理员确认。
3. 添加原生审批实例状态事件；本批处理器仅注册 v1 `approval_instance`，不能以相近的 v2 事件名称替代。
4. 核对转正、岗位变动、离职三项审批定义，并按平台要求订阅这些定义。应用事件订阅与审批定义订阅不是同一件事；只建立 WebSocket 不保证收到审批事件。
5. 已授权的实例详情只读权限不等于已经订阅事件，也不等于 ERP 获得人事修改授权。

没有平台切换和真实事件回执前，不把单元测试或模拟消息计作真实集成成功。不能为验收擅自提交或通过正式员工的离职/调岗审批。

## 安全与故障

- SDK 的同步回调由有界分发线程执行，异步帧桥接让出事件循环；ORM 在另一条有界线程中执行。两组 executor 各一条线程，最多一条在途持久化，2 秒持久化等待预算；锁和语句采用短超时。繁忙帧快速失败，不阻塞心跳。
- 桥接使用已锁定 SDK 1.7.4 的片段缓存/分发/ACK 内部扩展点；SDK 升级必须重跑并发、分片、超时和关闭测试，不无条件放宽版本。
- 数据库提交完成才确认；失败/超时返回安全错误供平台重推。超时后的事务可能仍提交，重复事件由数据库唯一约束消重；不会因此执行 HR。
- 并发忙返回 `approval_receiver_busy`，不是正常成功。不吞掉失败以维持绿色状态。
- SDK 原始日志会输出带凭证的 URL 或原始帧，本适配器转译为固定安全状态码；禁止打印异常原文或开启额外网络抓包记录真实凭证。
- `feishu_ws_connected`：已建通道；`feishu_ws_reconnecting/disconnected`：连接中断；`feishu_ws_event_failed`：拒绝或持久化失败；`feishu_ws_observed receipt=<本地ID>`：事务已提交。
- `approval_migrations_required`：目标库缺迁移；不清空数据库，不自动升级原库。
- `approval_observation_not_configured`：开关/应用凭证/租户/公司/读取配置未满足；不得靠修改人员或权威状态来消除预检错误。
- 重连不保证补齐停机期间的所有事件。主动审批对账和观察事件释放不在本批交付内。
- 回滚优先停止监听器、保持审批业务处理关闭并向前修复。存在 OBSERVED 时，0016 拒绝反向迁移，不能删除留存记录或 fake 迁移来绕过；旧 Worker 不认识仅观察状态，禁止在含此状态的库部署旧处理代码。

## 验收层次

| 层次 | 证据 | 是否代表真实人事处理 |
| --- | --- | --- |
| 自动化 | 隔离 PostgreSQL 的观察持久化、SDK 分发/响应、有界线程、日志、关闭回归 | 否 |
| 配置预检 | 命令只读预检通过、目标迁移已升级 | 否 |
| 真实通道 | 当前 ERP 应用 SDK 实际连接，控制台确认在线 | 否 |
| 真实事件 | 经授权测试审批事件产生 OBSERVED 回执，身份/定义/摘要正确 | 否 |
| 正式业务 | 权威切换、授权、字段映射、审批详情和 HR 效果单独验收 | 本批未开启 |

自动化执行结果记录在[实施计划](../superpowers/plans/2026-10-13-feishu-approval-websocket.md)。首批不增加 HTTP API/DTO，不需要生成新的 TypeScript Client。
