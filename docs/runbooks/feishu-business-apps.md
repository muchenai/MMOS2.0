# 飞书分板块应用接入（2026-10-15）

## 应用边界

| 用途 | 应用 | 当前接入 |
| --- | --- | --- |
| 项目机器人 | `cli_aaf81107c6389bcf` | 独立 `project` 发送适配器；既有权限已核验 |
| 财务机器人 | `cli_aa5af182afb81d2e` | 独立 `finance` 发送适配器；机器人 1.0.0 已发布，仅本人可用 |
| 人事机器人、审批监听和详情 | `cli_aa5af1d8857bdd17` | `hr` 适配器；1.0.2 已发布，SDK 长连接只观察 |
| SSO 登录、目录导入与账号开通 | 原项目应用 | 保持原 `FEISHU_CLIENT_ID/SECRET`，不改变登录身份 |

本次不是三个独立后端服务。凭据和适配器均留在 integration 模块；业务服务的权限与数据范围不由机器人替代。

## 配置

根目录 `.env`（已被 Git 忽略）设置 `FEISHU_PROJECT_APP_ID/SECRET`、
`FEISHU_FINANCE_APP_ID/SECRET`、`FEISHU_HR_APP_ID/SECRET`。缺失业务凭据必须报错，
禁止回退到登录应用。日志、运行手册及提交中不放 Secret 或 Token。

`FEISHU_APPROVAL_APP_PROFILE=hr` 表示新审批使用人事应用；`legacy` 是明确的部署回退模式。
历史审批按收件箱记录中的 app_id 选择凭据，不把旧事件当作新人事应用事件处理。
SDK 不需要 HTTP 验签密钥；隔离中的 HTTP 入口不会因此开放。
未来若启用 HR HTTP 接收，必须单独配置 `FEISHU_HR_EVENT_ENCRYPT_KEY` 和
`FEISHU_HR_EVENT_VERIFICATION_TOKEN`，不复用旧应用的密钥。

机器人最小发送权限为 `im:message:send_as_bot`，按 user_id 投递还需要
`contact:user.employee_id:readonly`。本次未增加聊天记录读取、群聊管理或外部群能力。

人事应用另外开通审批读取、审批定义订阅权限及通讯录基础/用户基本信息/工号读取权限。
`approval:definition` 权限本身包含审批定义写能力，但 ERP 只用于订阅现有三个定义，
没有修改任何定义或审批实例。人事范围经用户明确授权为全体员工；财务仍仅本人。

## 人事身份切换

不同应用的 open_id 不能复用。`prepare_feishu_hr_app` 从旧映射取得租户内稳定 user_id，
使用新人事凭据每批最多 50 人读取，并严格比对工号和完整覆盖；不按姓名、邮箱匹配。
网络请求不占数据库事务锁。应用前重新检查权限、配置版本、映射版本和人员关键字段，
遇到不完整返回、冲突或并发变更时整批拒绝，不覆盖已有映射。

要求明确的全量 `integration.manage_mapping`、`integration.view_sync`、
`hr.view_people` 和 `hr.edit_person` 权限交集。命令通过 integration 公开服务执行。

```powershell
# 先预览，无业务写入
python manage.py prepare_feishu_hr_app --confirmed-by <操作者ID> --source-config-id <旧配置ID>
# 确认后保存独立 HR 配置和身份映射；不启动监听、不开放业务处理
python manage.py prepare_feishu_hr_app --confirmed-by <操作者ID> --source-config-id <旧配置ID> --apply
```

新配置保持 `INITIALIZING`、`read_enabled=true`、`approval_enabled=false`、
`writeback_enabled=false`；只新建独立应用身份映射，保留原 LoginGrant、FeishuIdentity、
UserPersonLink 与任职资料。映射写入审计仅存稳定标识指纹，不记录外部身份正文。
新旧事件按租户和审批实例汇总，详情保留来源事件时间线；历史 ERP 状态按同一实例关联。

## 本地部署记录

- 根配置 ID 1 保留，新 HR 配置 ID 2 建立。
- 1,312 条映射全部通过目标应用重新核验并保存，旧映射未改写。
- 转正、岗位变动、离职三项定义读取及 subscribe 均返回 code=0。
- 飞书平台已发布 `approval_instance` 应用身份事件及 SDK 长连接。
- 独立监听进程报告 `config=2`、`receive_only`、`feishu_ws_connected`。
- `FEISHU_APPROVAL_PROCESSING_ENABLED=false`；HTTP 入口仍隔离，无 HR 自动写和撤权。
- 真实审批详情读取成功；切换后旧 33 条审批列表仍可查询。
- `/health/live`、`/health/ready`、4175 前端返回 200。
- 临时 HR 激活容器已停止并移除，当前仅保留正式 Compose 监听进程。
- 没有新增数据库 schema migration，本地迁移计划为空。
- 后端相关回归 450 项通过（审批接收/验签/处理、展示、应用隔离、映射迁移和既有 integration 测试）；Ruff check/format、Django check、迁移漂移检查、Compose config 均通过。
- SDK 有两项既有 Python 弃用警告，不影响本次通过结果；没有改写或隐藏警告。
- 独立审查发现的跨应用历史 ERP 状态和迁移写权限交集问题已修复并补回归。
- 未改 API DTO/路由和前端，无需重新生成 OpenAPI/TypeScript Client；未宣称执行前端全量回归。

```powershell
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events config --quiet
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events run --rm --no-deps -T feishu-approval-listener python manage.py listen_feishu_approvals --check
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml --profile feishu-events up -d --no-deps erp-server celery-worker celery-beat feishu-approval-listener
```

回退时将审批 profile 明确改回 `legacy` 并重新创建上述进程；保留新 HR 映射和证据，
不删除数据。不能单独修改接收进程而忘记 Worker/Beat/API 进程的环境配置。

## 消息发送的真实边界

当前主线原本没有通用飞书业务通知发送链路：项目通知是 ERP 本地记录，
试标资源外部协议适配器仍为占位。本次新增 `FeishuBotClient(domain)` 的应用隔离发送适配器，
并完成外部应用能力与最小权限配置；**没有将占位接口冒充真实推荐/借调协议，也没有自动群发**。

发送适配器只接受明确的 user_id，不接受其他应用的 open_id；消息键转换为应用隔离的 UUID。
飞书 UUID 只保证一小时内去重，不能替代后续业务通知的持久化幂等记录。
业务接入须由服务端确定领域、接收人、最小消息正文，并执行权限/数据范围/审计，
事务提交后交由有持久化状态、有限重试的 Celery 任务调用；不能让前端任意选择应用和接收人。

尚待验收/开发：

1. 一条迁移后新发生的真实审批事件：验证 HR app_id、OBSERVED、正确员工及重复消重。
2. 确认项目/财务各业务动作的通知触发点、接收人和敏感字段，再接入业务通知出站链路。
3. 三个机器人的真实投递验收尚未执行；当前授权仅开通能力、不发送真实业务消息。
4. 财务若需通知本人以外的人员，须先明确其可用范围；不自动扩大。

官方依据：[用户身份说明](https://open.feishu.cn/document/platform-overveiw/basic-concepts/user-identity-introduction/introduction)、
[审批定义订阅](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/approval/subscribe)、
[发送消息](https://open.feishu.cn/document/server-docs/im-v1/message/create)。
