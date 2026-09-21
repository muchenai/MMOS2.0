# 试标资源集成 P6a 运维说明

## 当前边界

P6a 已完成 ERP 内部的安全收件箱，用于处理推荐、借调和试标招聘的“已由适配器验证并规范化”的事件。它不是公网 Webhook，也不代表任何真实人才系统已经联通。

- 当前没有试标资源公网回调 URL。
- `/api/v1/integrations/trial-resources/events` 未注册，访问返回 404。
- 飞书审批回调仍处于隔离状态，未验签请求返回 503。
- 默认试标资源适配器仍为 `NOT_CONFIGURED`，不会生成虚假的 provider 或外部请求号。
- 只有后续受控适配器可以调用 `integration.services.ingest_verified_trial_resource_event`；业务模块和 Agent 不得直接写 Inbox 或业务表。

## 规范化事件契约

所有事件共有以下字段：

| 字段 | 规则 |
| --- | --- |
| `provider` | 必填，1～64 字符；与外部请求的 provider 完全一致 |
| `event_key` | 必填，1～256 字符；在同一 provider 内唯一 |
| `resource_kind` | `recommendation`、`secondment` 或 `recruitment` |
| `external_request_id` | 必填，1～128 字符；与本地请求精确关联 |
| `event_version` | 大于 0 的整数；用于识别乱序和同版本冲突 |
| `occurred_at` | 带时区的事件发生时间 |
| `normalized_payload` | 严格的最小业务载荷；未知字段会被拒绝 |

三类载荷：

- 推荐：`status=SUCCEEDED/FAILED`、`error_code`、最多 50 个候选；候选只含稳定 `person_id` 和可选 `source_project_id`。
- 借调：`status=APPROVED/REJECTED`、可选 `reason`。
- 招聘到位：只含人员主库稳定 `person_id`。姓名、邮箱等兜底字段不接受。

禁止传入或保存 Token、签名、完整 Header、完整原始响应、姓名匹配正文及其他未声明字段。`verified_at` 由 ERP 服务端写入，调用方不能指定。

## Inbox 状态与错误码

| 状态 | 含义 | 后续动作 |
| --- | --- | --- |
| `RECEIVED` | 已入箱，等待消费 | Celery 消费；超时可由补偿扫描再次入队 |
| `PROCESSING` | 正在处理 | 超时可恢复为 `RECEIVED` 后再次入队 |
| `PROCESSED` | 已成功应用业务结果 | 终态，不重放 |
| `FAILED` | 确定性失败或重试耗尽 | 人工调查；当前没有人工重试 API |
| `IGNORED_STALE` | 版本早于已处理事件 | 终态，核对上游乱序原因 |
| `CONFLICT` | 同键异载荷或同版本异事件 | 终态，必须对账，不能覆盖原事件 |
| `ACTIVE` | 历史记录兼容状态 | 不属于 P6a 新事件流程 |

稳定错误码：

| 错误码 | 含义 |
| --- | --- |
| `UNKNOWN_EXTERNAL_REQUEST` | provider/request ID 无法精确关联本地请求 |
| `BUSINESS_STATE_REJECTED` | 试标已结束、人员无效、载荷业务规则冲突等确定性拒绝 |
| `EVENT_VERSION_CONFLICT` | 同一 provider/correlation/version 出现不同事件 |
| `TRANSIENT_INTERNAL` | 瞬时内部异常，允许 Celery 有限重试 |
| `RETRY_EXHAUSTED` | 首次执行加 3 次自动重试后仍失败 |

## 幂等、顺序与恢复

- 事件幂等键是 `provider + event_key`。同键同载荷返回原 Inbox；同键异载荷不覆盖原行，只写安全冲突摘要。
- 业务请求使用 `external_provider + external_request_id` 精确关联，不按姓名、邮箱或仅凭外部请求号匹配。
- 同一 `provider + resource_kind + external_request_id` 中，旧版本标记 `IGNORED_STALE`；已经处理的同版本出现另一事件时标记 `CONFLICT`。
- 新事件只在数据库事务成功提交后投入 Celery。Broker 暂时不可用时事件保持 `RECEIVED`，等待补偿扫描。
- 消费任务最多自动重试 3 次。Celery Beat 每 60 秒扫描超时的 `RECEIVED/PROCESSING`；默认阈值 300 秒、单批 100 条。
- `FAILED`、`CONFLICT`、`IGNORED_STALE` 和 `PROCESSED` 不参与补偿扫描，避免无限重放。

配置项：

```text
TRIAL_RESOURCE_INBOX_STALE_SECONDS=300
TRIAL_RESOURCE_INBOX_SCAN_LIMIT=100
```

## 安全排查

排查时只查询元数据，不打印 `details`。建议按以下顺序定位：

1. Inbox ID。
2. `provider + event_key`。
3. `provider + external_request_id`。
4. `provider + correlation_key + event_version`。
5. 状态、稳定错误码、尝试次数及时间字段。

在受控 Django Shell 中可以使用只读查询：

```python
from modules.integration.models import IntegrationInboxEvent

IntegrationInboxEvent.objects.filter(pk=123).values(
    "id",
    "provider",
    "event_key",
    "resource_kind",
    "external_request_id",
    "correlation_key",
    "event_version",
    "status",
    "error_code",
    "attempt_count",
    "verified_at",
    "occurred_at",
    "processed_at",
    "last_error_at",
).first()
```

不要输出 `details`、Token、签名、完整异常、连接 URL 或人员敏感信息。当前没有人工重试 API；不要通过直接更新数据库状态强制重放。`FAILED/CONFLICT/IGNORED_STALE` 应先完成上游事件、业务请求及版本对账，再设计受审计的恢复动作。

## P6b 前置资料

恢复或新增任何公网入口前，必须取得并评审：

- 外部系统测试 URL、provider 稳定编码和环境隔离方式；
- 签名算法、密钥轮换方式、时间窗及 Nonce/重放保护规则；
- 三类请求和回调的成功、失败、重复、乱序及冲突样例；
- 外部请求 ID、事件 ID、事件版本的稳定性与唯一范围；
- 招聘到位人员的稳定 `person_id`/员工编号映射规则，禁止姓名匹配；
- 主动查询与回调对账机制、超时约定、限流规则和故障演练方案。

这些资料未确认前，P6a 只能作为本地安全基础设施，不能标记为真实外部集成完成。
