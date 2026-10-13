# 飞书审批长连接仅观察接收实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans 在当前会话逐项执行；不派生子代理。Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 以官方 SDK 接收原生审批事件，持久化为不可执行的 OBSERVED 记录。

**Architecture:** 在 integration 模块增加管理命令和 SDK 适配器；受控线程调用本模块接收服务。复用 Inbox 表并显式隔离观察事件与业务执行，不开放 HTTP 入口。

**Tech Stack:** Python 3.13、Django 5.2、PostgreSQL 18、lark-oapi 1.7.4、现有 Celery。

**Spec:** `docs/superpowers/specs/2026-10-13-feishu-approval-websocket-design.md`

## Global Constraints

- 首批只接收并留存，不执行转正、调岗、离职，不撤权，不修改飞书数据，不进行首次目录权威切换。
- HTTP/Nginx 审批入口继续返回 503。
- 长连接不伪造 HTTP 签名，不借用 `verified=True` 绕过 HTTP 服务。
- SDK 回调不能直接在异步事件循环中执行 Django 同步 ORM，也不能开启 `DJANGO_ALLOW_ASYNC_UNSAFE`。
- 保留表名和已应用迁移；原库升级与真实平台配置需后续独立确认。
- 不保存完整表单、原始帧、Token、签名或员工敏感正文。

## 任务 1：来源模型与不可执行观察接收

**Files:**
- 新增 `apps/erp-server/tests/test_approval_observation.py`。
- 新增 `apps/erp-server/src/modules/integration/use_cases/approval_observation.py`。
- 修改 `models/sync.py`、`services.py`、`approval_inbox.py`、`approval_processing.py`、`approval_recovery.py`，以及 HR 现有最新事件只读查询。
- 新增 integration Migration；`tests/test_model_ownership.py` 仅授权新增 transport 字段。

**Interfaces:**
- 消费：SDK 适配器提供的经过通道校验的 v1 原始字节；不公开任意 dict 请求接口。
- 输出：`observe_approval_event(body: bytes) -> IntegrationInboxEvent`，校验绑定应用/允许租户/定义和结构，状态固定 OBSERVED，不投递。
- 配置预检：`check_approval_observation_config() -> FeishuSyncConfig`，只读；接收仍在事务内重新核验。

- [x] 写测试：合成允许租户、启用读取的 INITIALIZING 配置；调用真实 ORM 接收两次。

```python
event = observe_approval_event(body)
assert event.status == "OBSERVED"
assert event.transport == "SDK_WEBSOCKET"
assert observe_approval_event(body).pk == event.pk
assert IntegrationInboxEvent.objects.count() == 1
```

- [x] 运行 `uv run pytest tests/test_approval_observation.py -q`，确认缺少接收能力导致失败。
- [x] 添加 transport 和 OBSERVED、数据库来源约束、业务摘要校验、并发唯一冲突处理；通过 migration 添加字段，历史 HTTP 记录回填 HTTP_SIGNED。
- [x] 测试错误应用/租户/定义/时间/UUID/重复键/过大正文，配置禁用或公司无效时没有写入；摘要冲突不覆盖旧记录。
- [x] 测试直接 Worker 和恢复不能处理 OBSERVED；观察新事件不影响已有可执行事件的最新版本判断。
- [x] 在隔离 PostgreSQL 18 执行专项与现有 Inbox/生命周期回归；执行模型归属和漂移检查。

## 任务 2：SDK 生命周期、有界线程和管理命令

**Files:**
- 修改 `pyproject.toml`、`uv.lock`、`src/erp_server/settings/base.py`、`.env.example`。
- 新增 `src/modules/integration/feishu/approval_websocket.py`、`management/commands/listen_feishu_approvals.py`。
- 新增 `src/modules/integration/feishu/approval_websocket_client.py`：有界异步帧桥接，保留 SDK 分片/连接/ACK，防止同步回调等待阻塞心跳。
- 新增 `tests/test_approval_websocket.py`。

**Interfaces:**
- 消费：`observe_approval_event(body)`；SDK v1 处理器从上下文的原始请求字节提取最小证据，禁止 SDK 的 HTTP 分发入口公开复用。
- 输出：管理命令 `listen_feishu_approvals --check`（只读、不联网）与 `listen_feishu_approvals`（默认开关未开启时拒绝启动）。
- 输出：`ApprovalWebsocketReceiver.handle(data)`，有界线程提交事务后才返回；异常固定安全码。

- [x] 写测试：在真实 asyncio loop 中用合成 SDK 事件触发接收；断言真实 PostgreSQL 记录已提交且 OBSERVED。
- [x] 执行 `uv run pytest tests/test_approval_websocket.py -q` 验证失败。
- [x] 固定官方 SDK 依赖并运行 `uv sync --locked --dev`；阅读实际安装版本的自定义事件和 WebSocket 生命周期源码。
- [x] 使用单线程 executor + 在途限流；失败/超时抛出固定错误；关闭后拒绝新任务，安全关闭资源。SDK 自带重连，日志仅保留固定状态码。
- [x] 新开关默认 false；命令检查迁移、应用凭证、允许租户和有效配置，拒绝在嵌套事件循环或未满足条件时启动。
- [x] 覆盖接收超时/并发忙/入库异常/敏感 SDK 日志/关闭/启动失败；命令 --check 不调用网络，运行模式不使用 Encrypt Key/Verification Token。
- [x] 运行 SDK 适配与接收专项，旧 HTTP 验签测试保持通过。

## 任务 3：部署与完整专项验收

**Files:**
- 修改 `deploy/compose/compose.yaml`、`compose.dev.yaml`、`README.md`。
- 新增 `docs/runbooks/feishu-approval-websocket.md`。

**Interfaces:**
- 输出 Compose profile `feishu-events` 与服务 `feishu-approval-listener`；无入站端口，复用 ERP 镜像。
- 输出检查/启动/停止命令；说明监听器不是 Django 热加载进程。

- [x] 给监听器传递默认关闭的开关，开发配置仅挂载源代码，任务变更需要重启；监听器不执行 migrate。
- [x] 手册写明首次启用需备份升级本地库、配置当前 ERP 应用、启动 SDK、平台选择长连接、添加审批实例事件并核验定义订阅；禁止自动发布和业务写。
- [x] 执行实际命令：`uv run ruff check .`、`uv run ruff format --check .`、`uv run python manage.py check`、`uv run python manage.py makemigrations --check --dry-run`。
- [x] 执行新增专项与所有 `tests/test_approval_*.py`、模块原有审批测试、模型归属和服务边界测试。
- [x] 对仅本次隔离测试库执行迁移验证；Docker Compose 带 profile 解析并核对监听器无 ports/自动迁移，不输出含凭证的展开配置。
- [x] 做最终 diff 审查、历史迁移哈希和 secret 边界检查，更新本计划实际结果；未执行的真实飞书验收不标成功。

## 工作区与外部条件

隔离分支 `codex/feishu-approval-websocket`，本地主目录及原库保持不动。原生工作区工具返回 Git unavailable，已使用 Git worktree fallback。Docker 初始未运行；只使用新建无业务数据的 PostgreSQL 18 测试实例，不借用原库。

## 执行结果

### 已有证据

- 原始基线：Inbox、HTTP 隔离及未验证入口 23 项通过。
- TDD：观察接收缺失、混合 v2 被误接受、日志不可见、SDK 同步等待阻塞心跳分别先复现失败，再通过实现修复。
- 最新专项组合：所有审批测试、同步查询、SSO、模型归属、服务边界及原模块审批解析测试，共 421 项通过（26.44 秒）。包含新增观察/SDK、真实 PostgreSQL 事务和真实 SDK 内存帧；外部网络未调用。
- Ruff check/format、Django check、迁移漂移、Compose profile config 均通过。
- 在独立空 PostgreSQL 18 全图迁移成功，包含 integration 0016；`migrate --check` 通过。原库未升级。
- 独立 Docker 标签 `mmos-feishu-ws-test:20261013` 构建成功；实际 Linux 镜像在隔离合成配置执行 `listen_feishu_approvals --check` 成功，不联网、不写人事。
- 独立只读审查发现并修复 INFO 输出和 SDK 回调队头阻塞；复审未发现未解决 Critical/Important。真实 SDK 内存诊断验证并发、分片、取消、关闭和任务独立 ContextVar。
- 既有同步及部门 HTTP 测试隐含依赖私有 `.env` 开启 SSO；在公共合成测试人员夹具 `granular_helpers.create_ready_actor` 显式启用，不改生产认证。相同 401 在未修改 main 的独立空库复现，修复后相关 29 项通过。
- 新增回滚保护先复现缺失再通过；在独立空库产生合成 OBSERVED 后，实际执行反迁移被预期的 IrreversibleError 拒绝。`migrate --check` 及再次读取确认记录、0016 迁移状态和全部 Inbox 约束仍保留。
- SDK 内置 protobuf 的 `utcfromtimestamp`、导入时默认事件循环产生两项上游弃用警告，未屏蔽；不表示接收失败。
- 收尾扩展回归：所有 `tests/test_approval_*.py`、同步查询、SSO、模型归属、模块与服务边界、整个 integration/organization 模块和用户组专项，715 项通过、2 项上游警告，149.33 秒。包括全量 fail-fast 未执行到的末尾测试；这是扩展专项通过，不替代修订后全量从头执行的证据。
- 再次执行 `uv sync --locked --dev`、全后端 Ruff check/format、Django check、迁移漂移、`migrate --check`、Compose profile config 和 diff 检查均成功。没有新增 API/DTO，OpenAPI 与生成客户端无改动。

### 全量回归状态

首次扩大回归使用此前反复执行 transaction 测试的复用库，出现验收投影等失败；已中止这一次运行，不能标记成功。相同验收读取文件在 main 和本分支的两个全新隔离库均 26 项通过（32.00/30.78 秒）。干净库 fail-fast 又定位部门测试的 SSO 夹具前提缺失；main 中相同部门用例和审批映射用例也失败，已在公共测试夹具修复。

之后执行 `uv run pytest --reuse-db --create-db -x -o addopts='' -q`：2520 项通过、1 项跳过、1 项失败，1226.88 秒。失败是目录完整性旧测试要求末页必须返回所有空数组，与 main 已有的合法空末页、用户组授权实现不一致；在 main 也复现。只修正测试契约及用户组模拟，不修改生产目录读取逻辑；新增空授权结构、null 列表和不完整续页拒绝断言。目录与用户组专项 21 项通过；整个 integration 模块、新观察/SDK、用户组组合 214 项退出码 0。修订后的全量 2546 项尚未从头重跑，不把这些专项合称全量通过。

实现期间主目录 main 从基点 `24cc3c6` 前进至 `55b242d`（试标失败复核变更）。本批没有覆盖或合并这些变更；合并前必须对最新主线另行验证。

后续启用批次已在隔离分支同步 `55b242d`，并从全新测试库重新执行完整后端：2555 项通过、1 项条件跳过、2 项 SDK 上游弃用警告，1324.27 秒。原库一致备份及独立恢复升级预检也通过；部署进度见 [本地启用记录](../../runbooks/feishu-websocket-activation-2026-10-13.md)。前述失败记录保留，不用专项替代这次全量证据。

### 首批开发结束时的真实环境边界

未合并至 main、未部署原库、未启用真实 SDK 连接，未切换飞书控制台订阅、未发布权限，也未收到真实审批事件。全量目录导入、首次权威切换、人事写、账号新建、飞书回写和机器人发送均未包含在本批。

用户随后独立授权本地启用：原库备份恢复验证、0016 升级、本地提交合并、真实 SDK 通道连接、审批事件发布及三项定义订阅已执行。审批业务处理仍关闭，尚无真实 OBSERVED 回执，见本地启用记录；不将首批单元测试或通道连接视作人事处理验收。
