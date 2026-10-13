# 飞书审批 SDK 长连接接入设计

日期：2026-10-13，北京时间。状态：用户已确认书面规格，进入实现。

## 1. 本次交付

本地采用飞书官方 Python SDK WebSocket 长连接接收原生人事审批事件。无需公网入站端口、域名或内网穿透。首批只接收并留存，不执行转正、调岗、离职，不撤权，不修改飞书数据，不进行首次目录权威切换。

HTTP/Nginx 审批入口继续返回 503。SSO OAuth 回调配置保持原样；登录回调与审批接收不是同一种入口。

## 2. 现状与方案取舍

已检查当前 `main`（起始提交 `8fe7afb`），工作区干净：

- `integration/feishu/event_verifier.py` 支持原生审批 v1 的加密 HTTP 验签。
- `integration/use_cases/approval_inbox.py` 负责可信 HTTP 接收、幂等持久化、提交后投递。
- `approval_processing.py` 和 `approval_recovery.py` 实现租约、有限重试、详情复核及 HR 服务调用。
- 接收和业务处理目前均要求同步配置为 ERP 权威、审批已开启；不能为了长连接测试放宽现有入口。
- `IntegrationInboxEvent` 已具备事件摘要、配置版本、应用、租户、幂等键和失败状态；当前没有独立的传输来源与仅观察状态。
- 依赖中尚无 `lark-oapi`，没有常驻长连接命令。

可选方案：

| 方案 | 取舍 |
| --- | --- |
| 既有 Django integration 模块 + 官方 SDK 常驻管理命令 | 采用；复用数据库和业务链路，职责清晰，无新业务服务 |
| lark-cli 常驻转发到 ERP | 不采用；CLI 身份可能与 ERP 应用不同，增加生产运行依赖和信任边界 |
| 在 Django AppConfig/runserver/Celery Worker 内自动启动 SDK | 不采用；重载和多 Worker 会重复建立连接，进程生命周期难以控制 |

## 3. 组件与数据流

```text
现有 ERP 应用凭证 → 官方 SDK 长连接
                          ↓
                 仅注册 approval_instance v1
                          ↓
             校验应用、允许租户、审批定义和字段
                          ↓
                有界线程执行同步 ORM 事务
                          ↓
            integration_inbox_event：OBSERVED
                          ↓
           数据库提交成功后返回，SDK 确认接收

本批不投递审批业务任务、不调用 HR/IAM 写服务。
```

后续批次经独立确认后，才实施观察事件的显式释放：重新核验配置、授权和实时审批详情，交给现有 Worker。不能因为开启一个环境开关就自动释放历史观察事件。

## 4. 接收与信任边界

1. 使用 ERP 的 `FEISHU_CLIENT_ID/FEISHU_CLIENT_SECRET`；不使用 lark-cli 默认应用凭证。
2. 官方 SDK 负责长连接建立、鉴权、心跳和重连。长连接不伪造 HTTP 签名，不借用 `verified=True` 绕过 HTTP 服务。
3. 注册 v1 `approval_instance` 的专用处理器；不把 v2 审批或消息事件悄悄转换为 v1。
4. 从 SDK 事件上下文读取事件 UUID、类型、应用和租户；验证字段类型、长度、状态枚举、操作时间、允许的审批定义。配置必须绑定真实租户和有效公司根节点。
5. 新接收服务只能由长连接适配器通过本模块 `services.py` 使用；不新增可接受任意字典的 HTTP 接口。调用方自报来源或已验签不能成为证据。
6. 对通过通道鉴权和应用校验的记录，`verified_at` 表示来源已核验，不表示审批已获 ERP 业务执行授权。HTTP 和 WebSocket 的来源必须可区分。
7. 不保存完整表单、原始帧、Token、签名或员工敏感正文。仅保存处理所需的既有事件结构化摘要、摘要哈希与接收元数据；业务详情后续通过受控接口重新读取。

## 5. 数据与隔离

- 保留 `integration_inbox_event` 表名和全部历史迁移，新增 Django Migration。
- 增加可空的 `transport` 来源字段，限定 `HTTP_SIGNED` 与 `SDK_WEBSOCKET`；旧审批记录按已实现的 HTTP 验签路径回填来源，不改业务事实和事件标识。
- 增加 `OBSERVED` 状态，表示事件已留存但未获执行许可。首批长连接只能写此状态。
- 继续使用应用 + 租户 + 外部事件 UUID 生成稳定幂等键；相同 UUID 和相同业务摘要仅保留一条，不重新投递；相同 UUID、不同摘要视为冲突，原记录不覆盖。
- 并发重复接收由数据库唯一约束兜底，需处理唯一冲突后读取和比对，不能只使用先查询再创建。
- Worker 领取、队列投递、恢复扫描和到期复核必须显式拒绝 `OBSERVED`，不能单靠本地环境开关阻止执行。
- “最新可执行事件”查询必须排除仅观察记录，避免观察事件使已有可执行事件被误标为旧版本；跨传输来源的重复事件保留原接收状态和来源，不自动升级执行许可。
- 本批不增加历史观察事件释放接口。后续释放需要单独设计、权限确认及审计。

## 6. 执行进程与配置

拟新增管理命令：`python manage.py listen_feishu_approvals`。支持 `--check`：只验证配置、迁移、有效公司租户及依赖，不联网、不写库、不订阅。

- 新增 `FEISHU_APPROVAL_WEBSOCKET_ENABLED`，默认 false；只控制接收进程启动。
- `FEISHU_APPROVAL_PROCESSING_ENABLED` 保持 false。数据库 `approval_enabled` 保持原值，不能由监听命令自动开启。
- 仅观察接收允许有效的 `INITIALIZING` 配置，要求已启用受控读取；不能据此改变 authority_mode。
- Compose 增加带专用 profile 的长连接服务，复用 ERP 镜像与代码。不暴露端口，不使用 runserver 自动重载来启动监听器；代码变化后单独重启监听器。
- 配置变化需重建监听容器；停止时释放连接和线程资源，不依赖强制杀死。
- 不修改 `.env` 或运行库，不自动切换飞书控制台订阅方式。真实连接启动和平台配置在代码测试通过后执行，并在记录中区分“启动进程”“平台确认长连接在线”“真实事件入库”。

## 7. 失败、响应与日志

- SDK 回调不能直接在异步事件循环中执行 Django 同步 ORM，也不能开启 `DJANGO_ALLOW_ASYNC_UNSAFE`。
- SDK 1.7.4 的同步 callback 会阻塞其事件循环，实际实现增加锁定版本的异步帧桥接：有界分发线程处理 SDK callback，异步等待不占住心跳；原 SDK 保留分片缓存、连接与 200/500 ACK。完成结果仅绑定当前 dispatcher 和原始帧，不能跨帧复用。
- 使用有界执行线程及在途限制；回调等待持久化完成，数据库事务采用短锁/语句超时，接收预算应小于飞书事件处理时限。
- 入库失败或接收超时不得返回成功，转为固定安全错误，由平台重推；在途线程不得无限增长。超时后可能提交的事务仍依赖唯一键实现幂等。
- 不在接收事务里调用审批详情接口、通讯录、TOS、HR 服务或 Celery Broker。
- 未通过来源/结构/定义校验及摘要冲突抛出固定拒绝错误，不创建可信回执；数据库暂时失败抛出可重推的接收错误。只记录这两类脱敏错误码，不输出异常原文，不把 SDK 的通道鉴权错误吞成正常在线。
- SDK 默认日志可能含长连接 URL、查询凭证或原始帧；适配器必须建立日志屏蔽/安全转译，不能仅以关闭 DEBUG 代替防泄露。
- 进程状态输出采用固定启动、断连、重连、接收成功和失败标识；只含安全计数/本地回执标识，不输出完整 URL、Token 或原始事件。
- 断线后的补偿能力不以“SDK 重连”冒充；本批只覆盖断线重连和平台重推。停机漏事件的主动对账在后续单独建设。

## 8. 文件职责

| 文件或目录 | 改动职责 |
| --- | --- |
| `apps/erp-server/pyproject.toml`、`uv.lock` | 固定官方 SDK 可验证依赖，确认 Python 3.13 兼容性 |
| `src/modules/integration/feishu/approval_websocket.py` | SDK 生命周期、事件上下文适配、有界线程和安全日志 |
| `src/modules/integration/feishu/approval_websocket_client.py` | 锁定 SDK 版本的异步帧桥接、繁忙拒绝、分片及原 ACK 路径 |
| `src/modules/integration/use_cases/approval_observation.py` | 校验、事务和只观察幂等入库 |
| `src/modules/integration/services.py` | 导出本模块专用公开服务 |
| `src/modules/integration/management/commands/listen_feishu_approvals.py` | 显式启动及无副作用预检 |
| `src/modules/integration/models/sync.py`、新增迁移 | 来源字段、状态及数据库约束 |
| `approval_processing.py`、`approval_recovery.py` | 防止仅观察事件进入执行链路 |
| `src/erp_server/settings/base.py`、`.env.example` | 默认关闭的接收开关 |
| `deploy/compose/compose.yaml`、`compose.dev.yaml` | 单独 profile 与监听进程部署，不开放入站端口 |
| `tests/test_approval_websocket.py`、`tests/test_approval_observation.py` | SDK 适配、真实 ORM、幂等及安全隔离回归 |
| `README.md`、`docs/runbooks/feishu-approval-websocket.md` | 启停、平台步骤、故障与真实验收边界 |

表中 `src/`、`tests/` 均相对 `apps/erp-server/`。如不改 HTTP API/DTO，无需为新增管理命令生成 API Client。

## 9. 验收

先写失败测试，再实现并回归：

- 配置不完整、未授权租户、错误应用、未知定义、格式错误均不写人员、不制造可信业务事件。
- 合法事件在 INITIALIZING/审批处理关闭时只产生一条 OBSERVED；不改变同步权威、不创建账号、不写 HR。
- 即使后续人为打开所有处理开关，现有投递、直接 Worker 调用及恢复任务仍不能处理 OBSERVED。
- 重复、并发重复和相同 UUID 不同摘要有明确结果；事务失败不留半条记录。
- SDK 回调在异步循环中可安全调用 ORM；超时、入库失败不能成功确认；线程数与排队有界。
- 断连/重连、停止、日志含敏感 URL/原始帧、运行配置预检、Compose profile 均有专项覆盖。
- 已有 HTTP 验签、拒绝原始字典、审批详情读取、调岗、转正、离职和撤权测试不回归。
- 执行 Ruff check/format、Pytest 专项组合、Django check、迁移漂移、Compose config；测试使用独立数据库。
- 原库 migration 必须另经备份与升级确认；本批不凭历史授权直接升级原库。
- 真实验收按“连通 → 控制台订阅确认 → 授权测试事件入库”分步记录。Mock 成功不能称真实飞书事件已接入；本批也不能称人事审批闭环已启用。

## 10. 依据

- 仓库当前 `integration/feishu/event_verifier.py`、`use_cases/approval_inbox.py`、`approval_processing.py`、`approval_recovery.py`、`models/sync.py` 和隔离测试。
- [官方 Python SDK](https://github.com/larksuite/oapi-sdk-python)：SDK 分发器具备 v1 自定义事件注册；长连接源码明确由通道入口进入事件分发。
- [飞书使用长连接接收事件](https://open.feishu.cn/document/server-docs/event-subscription-guide/event-subscriptions/event-subscription-configure-/choose-a-subscription-mode/request-url-configuration-case)：无需公网入站地址，企业自建应用使用 SDK；平台订阅配置和真实兼容性仍需逐项核验。
- [审批身份与实时详情核验经验](D:/work/agent_knowledge/wiki/experiences/2026-10-13-飞书审批以真实实例核验定义与身份.md)：不按姓名匹配，不混用数字实例 ID 与 instance_code，不因接收事件而绕过 HR 执行授权。

## 11. 待书面确认

确认本规格后编写逐项执行计划并进入 TDD。此次书面确认只覆盖代码、测试和运行手册，不包含全量目录导入、数据权威切换、真实人员变更、飞书写回或机器人发送。
