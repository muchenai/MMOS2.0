# 试标资源集成 P6a 安全收件箱设计

## 1. 文档信息

- 适用系统：企业经营管理 ERP
- 阶段：项目管理 V1.0 / P6a
- 日期：2026-09-21
- 状态：已确认
- 范围：推荐、借调、试标招聘结果的安全接收与可靠处理基础

## 2. 背景与结论

P5.3 已完成推荐、借调和招聘请求的本地持久化、事务提交后 Celery 投递、有限重试和补偿扫描，但默认外部适配器仍为 `NOT_CONFIGURED`。当前尚未取得真实人才系统的测试 URL、鉴权或验签协议、回调样例、事件版本语义和稳定人员标识映射规则。

P6a 因此只建设协议无关的安全收件箱和规范化事件处理能力，不开放公网回调，不把模拟事件描述为真实联调完成。现有未验签飞书审批入口继续返回 503。

核心结论：

1. 复用 `integration.IntegrationInboxEvent`，采用新增字段和新增 Migration，不另建重复收件箱。
2. 新事件必须经过未来的 provider 适配器完成认证、验签、时效和重放检查后，才能调用内部收件服务。
3. 事件身份使用 `provider + event_key`，不能依赖不同外部系统可能重复的裸 `event_id`。
4. 同一事件键同一载荷幂等返回；同一事件键不同载荷记录冲突，禁止静默覆盖。
5. 同一外部请求按 `event_version` 控制乱序；旧版本只保留事实，不修改业务状态。
6. 业务处理继续调用 `annotation.services` 或 `hr.services`，integration 不直接保存业务模块 Model。
7. 招聘到位仍要求人员先进入人员主库并具备稳定 `person_id` 和员工编号；禁止按姓名、邮箱自动匹配。
8. P5.3 的推荐、借调和招聘请求同时保存 `external_provider + external_request_id`，避免不同系统请求号重号时错误关联。

## 3. 建设边界

### 3.1 本期建设

- 通用试标资源事件 Envelope 和严格字段校验。
- 收件箱结构化字段、唯一约束和查询索引。
- 验证后事件的幂等入箱。
- 相同事件键载荷冲突检测。
- 事件版本乱序检测。
- Celery 异步消费、有限重试和卡住任务补偿。
- 推荐结果、借调结果、招聘到位三个规范化处理器。
- 错误状态、错误码、尝试次数和处理时间记录。
- 单元测试、集成测试、Migration、运维说明。

### 3.2 本期不建设

- 真实外部系统 HTTP Client、URL 和凭证配置。
- 任何未经确认的 HMAC、RSA、JWT 或 IP 白名单方案。
- 公网 Webhook 路由和 Nginx 放行。
- 飞书审批回调恢复。
- 按姓名、显示名或邮箱匹配人员。
- 自动创建人员主库记录。
- 前端人工重试页面。
- 试标资源算法、招聘系统或借调审批流。

## 4. 方案选择

### 4.1 采用方案：现有收件箱增量扩展

在 `integration_inbox_event` 上增加通用结构化字段，历史 `event_id` 和 `details` 保留兼容。新试标资源事件写入 `provider`、`event_key`、`payload_hash`、`correlation_key` 和 `event_version`。

优点：单库单体内职责清晰，复用现有模型归属，不增加重复基础设施，适合一人维护。缺点是表中同时保留历史飞书事件和新结构化事件，因此所有新增约束必须允许历史行为空。

### 4.2 未采用方案

- 为试标资源单独新建 Inbox：隔离更强，但重复状态机、任务和运维逻辑，当前规模没有收益。
- 现在定义通用公网 Webhook：缺少真实协议，容易形成不可验证的伪安全接口，后续还需重写。
- 让业务模块直接接收回调：会绕过 integration 的认证、幂等和审计边界，不符合模块规则。

## 5. 数据模型

在现有 `IntegrationInboxEvent` 上增量增加以下字段：

| 字段 | 类型 | 规则 | 用途 |
| --- | --- | --- | --- |
| `provider` | `varchar(64)` | 新事件必填，历史可空 | 外部系统命名空间 |
| `event_key` | `varchar(256)` | 新事件必填，历史可空 | provider 内稳定事件 ID |
| `resource_kind` | `varchar(32)` | 新事件必填；recommendation / secondment / recruitment | 路由处理器 |
| `external_request_id` | `varchar(128)` | 新事件必填，历史可空 | 关联 P5.3 已发送请求 |
| `correlation_key` | `varchar(256)` | 新事件必填，历史可空 | `resource_kind:external_request_id` |
| `event_version` | `bigint` | 新事件为正整数，历史可空 | 同一关联对象的顺序版本 |
| `payload_hash` | `char(64)` | 新事件必填，历史可空；SHA-256 | 幂等和冲突判断 |
| `verified_at` | `datetime` | 新事件必填，历史可空 | 上游适配器完成验证的时间 |
| `occurred_at` | `datetime` | 可空 | 外部系统事件时间，仅作证据 |
| `attempt_count` | `positive int` | 默认 0 | 实际处理尝试次数 |
| `error_code` | `varchar(64)` | 默认空 | 可检索错误分类 |
| `last_error_at` | `datetime` | 可空 | 最近处理失败时间 |
| `processed_at` | `datetime` | 可空 | 成功或终止处理时间 |

`details` 只保存已规范化、处理所需的最小载荷，不保存 Token、签名密钥、完整 HTTP Header、完整候选隐私或未知原始正文。为兼容存量记录，除计数和错误码外的新增字段在数据库层允许为空，但内部入箱服务必须校验新试标资源事件的必填字段。历史已有数据不回写、不伪造 provider。

约束与索引：

- 条件唯一约束：`provider + event_key`，仅对两者非空的新事件生效。
- 查询索引：`status + updated_at`，支持补偿扫描。
- 顺序索引：`provider + correlation_key + event_version`，支持乱序判断。
- 保留历史 `event_id` 唯一约束，避免破坏已有飞书审批事件。

P5.3 的 `TrialRecommendationRequest`、`TrialSecondmentRequest` 和 `RecruitmentDemand` 增加可空的 `external_provider`。三个模型分别建立 `external_provider + external_request_id` 条件唯一约束，只有两个字段均非空且非空字符串时生效。外发适配器的成功结果必须同时返回 provider 和外部请求 ID；历史空值不回填。

## 6. 规范化事件契约

内部事件 Envelope：

```text
provider
event_key
resource_kind
external_request_id
event_version
occurred_at（可空）
normalized_payload
```

Inbox 处理器使用 `provider + external_request_id` 精确查找对应业务请求。只匹配到请求号但 provider 不一致时视为未知关联，不允许退化为裸请求号查询。

业务载荷：

- 推荐结果：结果状态、错误码、候选人的本地稳定 `person_id`、可选来源项目 ID。
- 借调结果：批准或拒绝、原因。
- 招聘到位：人员主库中的 `person_id`。

真实 provider 适配器必须负责把外部字段转换成上述契约。若对方只返回员工编号，适配器只能精确匹配有效人员主库员工编号；未知、重复或无效编号必须失败，禁止退化为姓名匹配。

P6a 测试直接构造“已经验证且规范化”的内部事件，不代表任何真实 provider 已完成验签或联通。

## 7. 入箱与处理流程

```text
未来 Provider 回调
    ↓ 认证 / 验签 / 时效 / 重放检查（P6b）
Verified Normalized Event
    ↓
Integration Inbox
    ├─ 同键同载荷：返回原事件
    ├─ 同键不同载荷：CONFLICT + 同步失败记录
    └─ 新事件：RECEIVED
             ↓ transaction.on_commit
          Celery Consumer
             ↓
       PROCESSING（行锁）
             ├─ 旧版本：IGNORED_STALE
             ├─ 关联未知：FAILED
             ├─ 业务终态：FAILED
             └─ 调用业务服务：PROCESSED
```

处理状态：

- `RECEIVED`：已持久化，等待消费。
- `PROCESSING`：消费者已取得处理权。
- `PROCESSED`：业务服务已成功应用或同业务结果幂等确认。
- `FAILED`：可观测失败，保留错误码和时间。
- `IGNORED_STALE`：版本低于或等于已生效版本，未修改业务数据。
- `CONFLICT`：同事件键不同载荷，或同一关联和版本出现不一致事件。

## 8. 幂等、乱序和并发

### 8.1 事件幂等

载荷先做确定性 JSON 序列化再计算 SHA-256。数据库事务内按 `provider + event_key` 查询并锁定：

- 哈希一致：返回既有事件，不重复入队。
- 哈希不同：不覆盖原事件，在独立可提交事务中写 `IntegrationSyncFailure`，随后返回冲突；不能因抛出异常把失败记录一起回滚。

唯一约束作为并发最终防线；并发插入冲突后重新读取并比较哈希。

### 8.2 业务幂等

使用 `provider:event_key` 生成业务服务 `result_key`。现有推荐、借调和招聘服务继续负责最终业务幂等，Inbox 幂等不能替代业务层约束。

### 8.3 乱序

消费者在事务内锁定当前事件，并查询同一 `provider + correlation_key` 已成功处理的最大版本：

- 小于最大版本：`IGNORED_STALE`。
- 等于最大版本且不是同一事件：`CONFLICT`。
- 大于最大版本：允许进入业务处理。

只有 `PROCESSED` 事件参与最大生效版本判断，单纯到达时间不能决定业务顺序。

## 9. 模块职责

### integration

- 保存和调度外部事件。
- 提供验证后事件入箱服务。
- 处理幂等、冲突、版本和失败重试。
- 根据 `resource_kind` 调用目标模块公开服务。
- 不直接保存 annotation/hr Model。

### annotation

- 拥有推荐请求、借调请求、试标和项目成员状态。
- 验证外部请求 ID、试标状态和候选归属。
- 应用推荐或借调结果。

### hr

- 拥有招聘需求、到位人员和人员主库。
- 精确验证 `person_id`、员工编号和人员状态。
- 招聘确认不直接创建项目成员。

## 10. 重试与补偿

- Celery 消费任务最多自动重试 3 次，只重试数据库瞬时错误或明确标记为可重试的内部异常。
- 缺字段、未知请求、人员不合法、状态已结束、版本冲突属于确定性失败，不自动重试。
- Beat 每分钟扫描超过 300 秒仍为 `RECEIVED` 或 `PROCESSING` 的事件，恢复并重新入队；单批默认 100 条。
- `FAILED`、`CONFLICT` 和 `IGNORED_STALE` 不参与无限补偿。
- Broker 入队失败不回滚已经提交的 Inbox，事件保持 `RECEIVED` 等待补偿。

## 11. 安全设计

- P6a 不新增 `auth=None` 的公网入口。
- 现有飞书审批回调继续 fail-closed 返回 503。
- 未来 P6b 路由必须先验证签名、时间窗、租户/provider 和重放，再调用入箱服务。
- 验签只证明请求来源，不代表其有权修改任意项目；业务服务仍校验外部请求关联和业务状态。
- 日志只记录 provider、Inbox ID、resource kind、错误码，不记录密钥、签名、完整载荷和人员隐私。
- 未配置验签密钥或 provider 配置时必须拒绝，不能降级为匿名接收。

## 12. 测试与验收

必须覆盖：

1. 同 provider、同事件键、同载荷只产生一条 Inbox 和一次业务效果。
2. 同事件键不同载荷进入冲突，不覆盖原始记录。
3. 不同 provider 使用相同 event key 可以分别入箱。
4. 低版本晚到记录为 `IGNORED_STALE`，业务状态不倒退。
5. 同一关联和版本出现不同事件时记录冲突。
6. 未知外部请求 ID、缺字段、无效人员和已结束试标不推进业务。
7. 招聘到位人员未进入人员主库时失败，不按姓名匹配。
8. 招聘确认不会直接创建项目成员，后续仍须标准借调批准。
9. 可重试故障最多重试 3 次，确定性失败不重试。
10. Broker 故障后 Inbox 保持 `RECEIVED`，补偿扫描可重新入队。
11. 未验签公网入口仍返回 503 且不写 Inbox。
12. Migration 漂移为零，历史 Inbox 数据和原有飞书隔离测试保持通过。

工程验收继续执行 Ruff、Pytest、Django check、Migration 漂移检查、OpenAPI/Client 稳定性、TypeScript typecheck 和 Compose config。

## 13. P6b 所需外部资料

P6a 完成后，要恢复真实回调和外发适配器，仍需外部系统提供：

- 推荐、借调、招聘分别由哪个系统负责。
- 测试与生产 URL。
- 认证方式和密钥安全交付渠道。
- 请求、响应和回调完整样例。
- `event_key` 唯一范围和事件版本规则。
- 外部请求 ID 的生成与查询方式。
- 人员稳定标识及其与 ERP 员工编号的关系。
- 签名原文、时间戳、Nonce、签名算法和允许时钟偏差。
- 超时、限流、重试、补拉和故障对账机制。

以上资料未提供前，P6b 保持阻塞，但不影响 P1～P5 本地闭环继续验收。
