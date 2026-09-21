# 试标资源集成 P6a 安全收件箱实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不开放公网回调、不假设真实外部协议的前提下，为推荐、借调和试标招聘建立可追踪、幂等、可识别乱序且可恢复的内部事件收件箱。

**Architecture:** 增量扩展现有 `integration_inbox_event`，由 integration 负责验证后事件的持久化、去重、顺序控制和 Celery 调度；annotation/hr 仅通过公开服务应用各自业务结果。P5 请求使用 `external_provider + external_request_id` 精确关联，所有跨域导入在运行时惰性解析，避免 Django 启动循环依赖。

**Tech Stack:** Python 3.13、Django 5.2、Django Ninja/Pydantic、PostgreSQL 18、Celery 5.6、Redis 8、Pytest、Ruff。

**Spec:** `docs/superpowers/specs/2026-09-21-trial-resource-inbox-design.md`

## Global Constraints

- 不新增或开放任何 `auth=None` 的试标资源公网回调；现有飞书审批入口继续返回 503。
- 不实现未经确认的 HMAC、RSA、JWT、IP 白名单、URL 或凭证配置。
- 保留现有数据库、表名和历史 Migration；所有变更使用新增 Django Migration。
- 事件按 `provider + event_key` 幂等，业务请求按 `external_provider + external_request_id` 精确关联。
- 同事件键不同载荷不得覆盖；旧事件版本不得回退业务状态。
- integration 不能直接保存 annotation/hr Model；跨模块写操作只能调用目标模块 `services.py`。
- 招聘到位必须使用人员主库稳定 `person_id` 和员工编号；禁止按姓名或邮箱兜底，也不能直接加入项目。
- 只保存规范化最小载荷；不得记录 Token、签名、完整 Header、完整原始响应或人员敏感正文。
- Celery 最多自动重试 3 次；`FAILED`、`CONFLICT`、`IGNORED_STALE` 不参与无限补偿。
- 每个行为改动先运行红灯测试，再写最小实现；不删除测试、关闭检查或使用真实业务库。

---

## 文件职责映射

| 文件 | 职责 |
| --- | --- |
| `modules/integration/models/sync.py` | Inbox 状态、结构化事件字段、约束和索引 |
| `modules/integration/dto/trial_resource_events.py` | 三类规范化事件的严格输入契约 |
| `modules/integration/use_cases/trial_resource_inbox.py` | 幂等入箱、冲突记录、事务提交后调度 |
| `modules/integration/use_cases/trial_resource_processing.py` | 行锁、乱序判断、业务路由、处理状态 |
| `modules/integration/tasks.py` | 消费任务、有限重试和补偿扫描任务 |
| `modules/integration/services.py` | integration 对外公开服务，不包含业务实现 |
| `modules/annotation/use_cases/trial_external_results.py` | 通过 provider/request ID 应用推荐和借调结果 |
| `modules/hr/use_cases/trial_recruitment_external.py` | 通过 provider/request ID 确认招聘到位人员 |
| `modules/annotation/models/trial_resources.py` | 推荐、借调请求保存 external provider |
| `modules/hr/models/recruitment.py` | 招聘请求保存 external provider |
| `modules/integration/tests/test_trial_resource_inbox.py` | 入箱、冲突、乱序、处理、重试和补偿行为测试 |
| `docs/runbooks/trial-resource-integration.md` | P6a 运维边界、状态排查和 P6b 所需资料 |

---

### Task 1: 建立 provider 命名空间和 Inbox 物理模型

**Files:**
- Modify: `apps/erp-server/src/modules/integration/models/sync.py`
- Modify: `apps/erp-server/src/modules/annotation/models/trial_resources.py`
- Modify: `apps/erp-server/src/modules/hr/models/recruitment.py`
- Create: `apps/erp-server/src/modules/integration/migrations/0002_trial_resource_inbox.py`
- Create: `apps/erp-server/src/modules/annotation/migrations/0025_external_provider_namespace.py`
- Create: `apps/erp-server/src/modules/hr/migrations/0008_external_provider_namespace.py`
- Modify: `apps/erp-server/tests/test_model_ownership.py`
- Create: `apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py`

**Interfaces:**
- Consumes: 现有 `IntegrationInboxEvent`、`TrialRecommendationRequest`、`TrialSecondmentRequest`、`RecruitmentDemand`。
- Produces: `IntegrationInboxEvent.InboxStatus`；三个请求模型的 `external_provider`；`provider + event_key` 和 `external_provider + external_request_id` 条件唯一约束。

- [ ] **Step 1: 写模型约束红灯测试**

```python
import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from modules.integration.models import IntegrationInboxEvent

pytestmark = pytest.mark.django_db


def _inbox(provider, event_key, external_request_id="EXT-1"):
    return IntegrationInboxEvent.objects.create(
        provider=provider,
        event_key=event_key,
        resource_kind="recommendation",
        external_request_id=external_request_id,
        correlation_key=f"recommendation:{external_request_id}",
        event_version=1,
        payload_hash="a" * 64,
        verified_at=timezone.now(),
        status="RECEIVED",
        details={"status": "SUCCEEDED", "candidates": []},
    )


def test_event_key_is_namespaced_by_provider():
    first = _inbox("talent-a", "evt-1")
    second = _inbox("talent-b", "evt-1")
    assert first.pk != second.pk

    with pytest.raises(IntegrityError), transaction.atomic():
        _inbox("talent-a", "evt-1")
```

在同一测试文件增加三个请求模型的断言：不同 provider 可使用相同外部请求号，同一 provider/request ID 组合触发 `IntegrityError`；空字符串历史值不参与唯一限制。

- [ ] **Step 2: 运行测试确认因字段不存在而失败**

Run:

```powershell
Set-Location apps/erp-server
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
```

Expected: FAIL，错误明确指向 `provider` 或 `external_provider` 字段不存在。

- [ ] **Step 3: 增量实现模型字段、状态和约束**

在 `IntegrationInboxEvent` 中加入：

```python
class InboxStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "历史记录"
    RECEIVED = "RECEIVED", "已接收"
    PROCESSING = "PROCESSING", "处理中"
    PROCESSED = "PROCESSED", "已处理"
    FAILED = "FAILED", "处理失败"
    IGNORED_STALE = "IGNORED_STALE", "已忽略旧版本"
    CONFLICT = "CONFLICT", "事件冲突"

provider = models.CharField(max_length=64, null=True, blank=True)
event_key = models.CharField(max_length=256, null=True, blank=True)
resource_kind = models.CharField(max_length=32, null=True, blank=True)
external_request_id = models.CharField(max_length=128, null=True, blank=True)
correlation_key = models.CharField(max_length=256, null=True, blank=True)
event_version = models.PositiveBigIntegerField(null=True, blank=True)
payload_hash = models.CharField(max_length=64, null=True, blank=True)
verified_at = models.DateTimeField(null=True, blank=True)
occurred_at = models.DateTimeField(null=True, blank=True)
attempt_count = models.PositiveIntegerField(default=0)
error_code = models.CharField(max_length=64, blank=True)
last_error_at = models.DateTimeField(null=True, blank=True)
processed_at = models.DateTimeField(null=True, blank=True)
```

增加条件唯一约束和索引：

```python
models.UniqueConstraint(
    fields=["provider", "event_key"],
    condition=models.Q(provider__isnull=False, event_key__isnull=False),
    name="inbox_provider_event_uq",
)
models.Index(fields=["status", "updated_at"], name="inbox_status_updated_idx")
models.Index(
    fields=["provider", "correlation_key", "event_version"],
    name="inbox_corr_version_idx",
)
```

三个业务请求模型加入：

```python
external_provider = models.CharField(max_length=64, blank=True)
```

并分别增加 `external_provider + external_request_id` 条件唯一约束：

```python
models.UniqueConstraint(
    fields=["external_provider", "external_request_id"],
    condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
    name="trial_rec_external_req_uq",
)
```

实际名称固定为 `trial_rec_external_req_uq`、`trial_sec_external_req_uq`、`trial_hire_external_req_uq`。不要修改已有 Migration；新 Migration 依赖当前工作区最新的 integration `0001`、annotation `0024`、hr `0007`。

- [ ] **Step 4: 登记模型归属允许的增量字段**

在 `tests/test_model_ownership.py` 的允许新增字段中，为 `IntegrationInboxEvent` 列出 Task 1 的全部新字段，并为 `RecruitmentDemand` 增加 `external_provider`。不能修改冻结基线 JSON 来掩盖模型变化。

- [ ] **Step 5: 运行模型、迁移和目标测试**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py tests/test_model_ownership.py -q
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py check
```

Expected: 全部 PASS，输出 `No changes detected`。

- [ ] **Step 6: 提交 Task 1**

```powershell
git add apps/erp-server/src/modules/integration/models/sync.py `
  apps/erp-server/src/modules/annotation/models/trial_resources.py `
  apps/erp-server/src/modules/hr/models/recruitment.py `
  apps/erp-server/src/modules/integration/migrations/0002_trial_resource_inbox.py `
  apps/erp-server/src/modules/annotation/migrations/0025_external_provider_namespace.py `
  apps/erp-server/src/modules/hr/migrations/0008_external_provider_namespace.py `
  apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py `
  apps/erp-server/tests/test_model_ownership.py
git commit -m "feat: add trial resource inbox storage"
```

---

### Task 2: 收紧外发响应并保存 provider/request ID

**Files:**
- Modify: `apps/erp-server/src/modules/integration/adapters/trial_resources.py`
- Modify: `apps/erp-server/src/modules/integration/use_cases/trial_resource_dispatch.py`
- Modify: `apps/erp-server/src/modules/annotation/use_cases/trial_dispatch.py`
- Modify: `apps/erp-server/src/modules/hr/use_cases/trial_recruitment_dispatch.py`
- Modify: `apps/erp-server/src/modules/integration/tests/test_trial_resource_dispatch.py`

**Interfaces:**
- Consumes: `send_trial_resource(kind, payload)`。
- Produces: 成功响应严格包含 `provider: str` 和 `external_request_id: str`；`complete_trial_resource_dispatch(kind, id, provider, external_request_id)`；`complete_trial_recruitment_dispatch(id, provider, external_request_id)`。

- [ ] **Step 1: 修改现有成功测试形成红灯**

将适配器 mock 改为：

```python
return_value={
    "provider": "talent-test",
    "external_request_id": "EXT-RECOMMENDATION-1",
}
```

并增加：

```python
assert row.external_provider == "talent-test"
assert result == {
    "status": "SENT",
    "provider": "talent-test",
    "external_request_id": "EXT-RECOMMENDATION-1",
}
```

为借调和招聘加入同样断言；另加 provider 缺失、空字符串或超过 64 字符时返回非重试 `FAILED`，且不得保存外部请求号。

- [ ] **Step 2: 运行派发测试确认 provider 尚未保存**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_dispatch.py -q
```

Expected: FAIL，断言显示 `external_provider` 仍为空或返回值缺少 provider。

- [ ] **Step 3: 实现严格外发结果验证**

在 integration 派发用例中提取并验证：

```python
provider = str(result.get("provider", "")).strip()
external_request_id = str(result.get("external_request_id", "")).strip()
if not provider or len(provider) > 64:
    raise TrialResourceDispatchError("INVALID_EXTERNAL_PROVIDER", retryable=False)
if not external_request_id or len(external_request_id) > 128:
    raise TrialResourceDispatchError("INVALID_EXTERNAL_REQUEST_ID", retryable=False)
```

完成函数在同一行锁事务内同时保存 provider 和请求 ID。适配器默认未配置行为保持不变，不新增假 provider。

- [ ] **Step 4: 运行派发与资源流程回归**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_dispatch.py `
  tests/test_trial_resources.py tests/test_trial_recruitment.py -q
```

Expected: PASS。

- [ ] **Step 5: 提交 Task 2**

```powershell
git add apps/erp-server/src/modules/integration/adapters/trial_resources.py `
  apps/erp-server/src/modules/integration/use_cases/trial_resource_dispatch.py `
  apps/erp-server/src/modules/annotation/use_cases/trial_dispatch.py `
  apps/erp-server/src/modules/hr/use_cases/trial_recruitment_dispatch.py `
  apps/erp-server/src/modules/integration/tests/test_trial_resource_dispatch.py
git commit -m "feat: namespace external resource requests"
```

---

### Task 3: 实现严格规范化事件和幂等入箱

**Files:**
- Create: `apps/erp-server/src/modules/integration/dto/__init__.py`
- Create: `apps/erp-server/src/modules/integration/dto/trial_resource_events.py`
- Create: `apps/erp-server/src/modules/integration/use_cases/trial_resource_inbox.py`
- Modify: `apps/erp-server/src/modules/integration/services.py`
- Modify: `apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py`

**Interfaces:**
- Consumes: 未暴露到 HTTP 的、已经过 provider 适配器验证的 Python dict。
- Produces: `ingest_verified_trial_resource_event(data: dict) -> dict`，返回 `inbox_id`、`status`、`duplicate`、`conflict`。

- [ ] **Step 1: 写严格载荷、幂等与冲突红灯测试**

使用如下完整事件：

```python
event = {
    "provider": "talent-test",
    "event_key": "evt-rec-1",
    "resource_kind": "recommendation",
    "external_request_id": "EXT-REC-1",
    "event_version": 1,
    "occurred_at": "2026-09-21T08:00:00Z",
    "normalized_payload": {
        "status": "SUCCEEDED",
        "error_code": "",
        "candidates": [],
    },
}
```

覆盖：

```python
first = services.ingest_verified_trial_resource_event(event)
second = services.ingest_verified_trial_resource_event(event)
assert first["inbox_id"] == second["inbox_id"]
assert second["duplicate"] is True
assert IntegrationInboxEvent.objects.count() == 1
```

复制事件并改变候选载荷，断言原 Inbox 的 `details` 和 `payload_hash` 不变、返回 `conflict=True`、`IntegrationSyncFailure` 新增一条且不含原始敏感正文。使用另一个 provider 和相同 event key 时应新增第二条 Inbox。向 `normalized_payload` 加入 `token` 或未知字段必须得到 422/领域校验异常且不写库。

- [ ] **Step 2: 运行测试确认入口不存在**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
```

Expected: FAIL，`ingest_verified_trial_resource_event` 不存在。

- [ ] **Step 3: 创建严格 DTO**

定义三个 `StrictSchema`：

```python
class RecommendationEventPayload(StrictSchema):
    status: Literal["SUCCEEDED", "FAILED"]
    error_code: str = Field(default="", max_length=64)
    candidates: list[RecommendationCandidateInput] = Field(default_factory=list, max_length=50)


class SecondmentEventPayload(StrictSchema):
    status: Literal["APPROVED", "REJECTED"]
    reason: str = Field(default="", max_length=1000)


class RecruitmentEventPayload(StrictSchema):
    person_id: PositiveId
```

`TrialResourceEventEnvelope` 使用 `model_validator(mode="after")` 根据 `resource_kind` 调用对应载荷 Schema，并将 `normalized_payload` 替换为其 `model_dump()`；顶层全部 `extra="forbid"`。`verified_at` 不允许由调用方传入，由服务端设置 `timezone.now()`。

- [ ] **Step 4: 实现确定性哈希和入箱**

规范化 JSON 使用：

```python
canonical = json.dumps(
    normalized_event,
    sort_keys=True,
    separators=(",", ":"),
    ensure_ascii=False,
    default=str,
)
payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
```

在事务内查询 `provider + event_key`。哈希一致直接返回既有行且不再次调度；哈希不同不修改原行，写入 `IntegrationSyncFailure(status="CONFLICT")` 后返回冲突结果。创建新事件时只把严格 DTO 产生的 `normalized_payload` 保存到 `details`。

并发插入使用嵌套 `transaction.atomic()` 捕获唯一约束 `IntegrityError`，随后重新读取和比较哈希。不要捕获所有 `IntegrityError` 并误报事件冲突。

- [ ] **Step 5: 运行 Inbox 测试**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
```

Expected: 入箱、幂等、冲突、provider 隔离和严格载荷测试全部 PASS。

- [ ] **Step 6: 提交 Task 3**

```powershell
git add apps/erp-server/src/modules/integration/dto `
  apps/erp-server/src/modules/integration/use_cases/trial_resource_inbox.py `
  apps/erp-server/src/modules/integration/services.py `
  apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py
git commit -m "feat: ingest verified trial resource events"
```

---

### Task 4: 建立业务模块外部结果公开服务

**Files:**
- Create: `apps/erp-server/src/modules/annotation/use_cases/trial_external_results.py`
- Modify: `apps/erp-server/src/modules/annotation/services.py`
- Create: `apps/erp-server/src/modules/hr/use_cases/trial_recruitment_external.py`
- Modify: `apps/erp-server/src/modules/hr/services.py`
- Modify: `apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py`

**Interfaces:**
- Produces: `annotation.services.apply_external_recommendation_result(provider, external_request_id, result_key, payload)`。
- Produces: `annotation.services.apply_external_secondment_result(provider, external_request_id, result_key, payload)`。
- Produces: `hr.services.confirm_external_trial_recruitment_person(provider, external_request_id, result_key, payload)`。

- [ ] **Step 1: 写精确关联红灯测试**

为推荐、借调和招聘分别建立两条相同 external request ID、不同 provider 的本地请求。调用公开服务时传 `talent-b`，断言只修改 `talent-b` 对应记录。

招聘测试必须断言：

```python
assert RecruitmentDemandPerson.objects.filter(demand=target, person=person).count() == 1
assert ProjectMember.objects.filter(project=target.project, person=person).count() == 0
```

未知 provider/request ID 返回 404；招聘 payload 只含 `person_id` 和由服务注入的 `result_key`，不接受姓名字段。

- [ ] **Step 2: 运行测试确认公开服务不存在**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
```

Expected: FAIL，三个公开服务尚未定义。

- [ ] **Step 3: 实现 annotation 公开服务**

在 annotation 内部按精确组合查询：

```python
row = get_object_or_404(
    TrialRecommendationRequest,
    external_provider=provider,
    external_request_id=external_request_id,
)
return apply_recommendation_result(
    row.pk,
    {"result_key": result_key, **payload},
)
```

借调使用同样模式调用 `apply_secondment_result`。不允许只按 request ID 查询，也不允许 integration 导入这两个 Model。

- [ ] **Step 4: 实现 HR 公开服务**

精确找到 `RecruitmentDemand` 后调用：

```python
return confirm_trial_recruitment_person(
    demand_id=row.pk,
    command={"person_id": payload["person_id"], "result_key": result_key},
)
```

人员状态、员工编号和人数上限继续由既有 HR 用例校验，不复制业务规则。

- [ ] **Step 5: 运行精确关联和既有资源测试**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py `
  tests/test_trial_resources.py tests/test_trial_recruitment.py -q
```

Expected: PASS。

- [ ] **Step 6: 提交 Task 4**

```powershell
git add apps/erp-server/src/modules/annotation/use_cases/trial_external_results.py `
  apps/erp-server/src/modules/annotation/services.py `
  apps/erp-server/src/modules/hr/use_cases/trial_recruitment_external.py `
  apps/erp-server/src/modules/hr/services.py `
  apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py
git commit -m "feat: apply external trial resource results"
```

---

### Task 5: 实现 Inbox 消费、乱序与确定性失败

**Files:**
- Create: `apps/erp-server/src/modules/integration/use_cases/trial_resource_processing.py`
- Modify: `apps/erp-server/src/modules/integration/services.py`
- Modify: `apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py`

**Interfaces:**
- Consumes: `inbox_id: int`。
- Produces: `process_trial_resource_inbox_event(inbox_id: int) -> dict`。
- Produces: `RetryableInboxProcessingError(code: str)`，只代表允许 Celery 重试的瞬时错误。

- [ ] **Step 1: 写成功处理与业务路由红灯测试**

分别构造三个已入箱事件，调用 `process_trial_resource_inbox_event` 后断言：

- 推荐请求进入既有 `SUCCEEDED/FAILED` 业务状态。
- 借调批准按既有事务创建唯一 `TRIAL_PARTICIPANT` 项目成员。
- 招聘到位只创建 `RecruitmentDemandPerson`，不创建项目成员。
- Inbox 状态为 `PROCESSED`，`attempt_count == 1`，`processed_at` 非空。

- [ ] **Step 2: 写乱序和冲突红灯测试**

先处理版本 2，再处理同 correlation 的版本 1，断言版本 1 为 `IGNORED_STALE` 且业务状态不变。再创建不同 event key、相同 correlation 和版本 2 的事件，断言新事件为 `CONFLICT`，并新增不含载荷正文的 `IntegrationSyncFailure`。

- [ ] **Step 3: 写确定性失败红灯测试**

覆盖未知外部请求、已结束试标、无效人员和业务字段冲突。断言状态为 `FAILED`，使用稳定错误码：

```text
UNKNOWN_EXTERNAL_REQUEST
BUSINESS_STATE_REJECTED
EVENT_VERSION_CONFLICT
```

这些路径不抛 `RetryableInboxProcessingError`。

- [ ] **Step 4: 运行测试确认处理器不存在**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
```

Expected: FAIL，处理器或状态流转不存在。

- [ ] **Step 5: 实现 prepare / route / complete 三段处理**

`prepare` 使用短事务锁 Inbox：终态直接幂等返回；查询同 provider/correlation 的最大 `PROCESSED` 版本；旧版本标记 `IGNORED_STALE`，同版本不同事件标记 `CONFLICT`，可处理事件改为 `PROCESSING` 并增加尝试次数。

业务路由使用函数内惰性导入，避免 `iam -> integration -> annotation -> iam` 循环：

```python
if event.resource_kind == "recommendation":
    from modules.annotation import services as business_services
    business_services.apply_external_recommendation_result(...)
elif event.resource_kind == "secondment":
    from modules.annotation import services as business_services
    business_services.apply_external_secondment_result(...)
elif event.resource_kind == "recruitment":
    from modules.hr import services as business_services
    business_services.confirm_external_trial_recruitment_person(...)
```

`result_key` 固定为 `f"{provider}:{event_key}"`。成功后单独事务标记 `PROCESSED`。Django `HttpError` 的 404、409、422 转为确定性错误码并标记 `FAILED`；未知异常标记 `FAILED/TRANSIENT_INTERNAL` 后抛 `RetryableInboxProcessingError`。日志不得包含 payload 或原异常文本。

- [ ] **Step 6: 运行处理、乱序和业务回归**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py `
  tests/test_trial_resources.py tests/test_trial_recruitment.py -q
```

Expected: PASS。

- [ ] **Step 7: 提交 Task 5**

```powershell
git add apps/erp-server/src/modules/integration/use_cases/trial_resource_processing.py `
  apps/erp-server/src/modules/integration/services.py `
  apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py
git commit -m "feat: process trial resource inbox events"
```

---

### Task 6: 增加 Celery 调度、有限重试和补偿扫描

**Files:**
- Modify: `apps/erp-server/src/modules/integration/use_cases/trial_resource_inbox.py`
- Modify: `apps/erp-server/src/modules/integration/use_cases/trial_resource_processing.py`
- Modify: `apps/erp-server/src/modules/integration/tasks.py`
- Modify: `apps/erp-server/src/erp_server/settings/base.py`
- Modify: `.env.example`
- Modify: `deploy/compose/compose.yaml`
- Modify: `apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py`

**Interfaces:**
- Produces: `process_trial_resource_inbox_event_task(inbox_id: int)`，`max_retries=3`。
- Produces: `recover_trial_resource_inbox_events(stale_seconds: int, limit: int) -> int`。
- Produces: `recover_trial_resource_inbox_events_task()`。

- [ ] **Step 1: 写事务提交后只入队一次的红灯测试**

使用 `django_capture_on_commit_callbacks(execute=True)` 和唯一允许的 Celery Broker 边界 mock：

```python
delay = mocker.patch(
    "modules.integration.tasks.process_trial_resource_inbox_event_task.delay"
)
with django_capture_on_commit_callbacks(execute=True):
    first = services.ingest_verified_trial_resource_event(event)
with django_capture_on_commit_callbacks(execute=True):
    second = services.ingest_verified_trial_resource_event(event)
delay.assert_called_once_with(first["inbox_id"])
assert second["duplicate"] is True
```

- [ ] **Step 2: 写有限重试红灯测试**

mock integration 处理服务持续抛 `RetryableInboxProcessingError`，使用 Celery eager `apply()` 执行，断言总调用次数为 4（首次 + 3 次重试），最终 Inbox 保持 `FAILED` 且 `error_code == "RETRY_EXHAUSTED"`。

- [ ] **Step 3: 写补偿扫描红灯测试**

建立一个超过 10 分钟的 `RECEIVED` 和一个超过 10 分钟的 `PROCESSING`，再建立 `FAILED/CONFLICT/IGNORED_STALE/PROCESSED` 各一条。调用补偿服务后断言前两条恢复为 `RECEIVED` 并各入队一次，其他四条不入队。

- [ ] **Step 4: 运行测试确认任务和补偿不存在**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
```

Expected: FAIL，任务或恢复服务不存在。

- [ ] **Step 5: 实现安全 on_commit 入队**

仅新建 Inbox 时注册 `transaction.on_commit`。Broker 异常只记录 provider、Inbox ID 和 resource kind，不输出异常文本或连接 URL；Inbox 保持 `RECEIVED`。

- [ ] **Step 6: 实现消费任务和补偿任务**

消费任务：

```python
@shared_task(bind=True, max_retries=3)
def process_trial_resource_inbox_event_task(self, inbox_id: int):
    try:
        return services.process_trial_resource_inbox_event(inbox_id)
    except RetryableInboxProcessingError as exc:
        if self.request.retries >= self.max_retries:
            services.mark_trial_resource_inbox_retry_exhausted(inbox_id)
            raise
        raise self.retry(exc=exc, countdown=min(2**self.request.retries, 60)) from exc
```

补偿查询只选择超时的 `RECEIVED/PROCESSING`，使用 `select_for_update(skip_locked=True)` 和 limit；`PROCESSING` 先恢复 `RECEIVED`。入队仍经安全 helper。

- [ ] **Step 7: 配置 Beat 和环境变量**

新增：

```text
TRIAL_RESOURCE_INBOX_STALE_SECONDS=300
TRIAL_RESOURCE_INBOX_SCAN_LIMIT=100
```

在现有 `CELERY_BEAT_SCHEDULE` 中增加每 60 秒执行 `recover_trial_resource_inbox_events_task`，保留 P5.3 原有资源外发补偿任务。Compose 复用已有 `celery-beat` 服务，不新增第二个 Beat 容器。

- [ ] **Step 8: 运行 Inbox、Celery 和 Compose 验证**

```powershell
uv run pytest src/modules/integration/tests/test_trial_resource_inbox.py -q
Set-Location ../..
docker compose -f deploy/compose/compose.yaml config -q
```

Expected: PASS，Compose exit code 0。

- [ ] **Step 9: 提交 Task 6**

```powershell
git add apps/erp-server/src/modules/integration/use_cases/trial_resource_inbox.py `
  apps/erp-server/src/modules/integration/use_cases/trial_resource_processing.py `
  apps/erp-server/src/modules/integration/tasks.py `
  apps/erp-server/src/erp_server/settings/base.py .env.example `
  deploy/compose/compose.yaml `
  apps/erp-server/src/modules/integration/tests/test_trial_resource_inbox.py
git commit -m "feat: recover trial resource inbox events"
```

---

### Task 7: 固化安全隔离、运维说明和完整验收

**Files:**
- Modify: `apps/erp-server/tests/test_approval_callback_isolation.py`
- Create: `docs/runbooks/trial-resource-integration.md`
- Modify: `docs/runbooks/project-management-v1.md`
- Generated if changed: `contracts/openapi/schema.json`
- Generated if changed: `packages/api-client/src/generated/schema.d.ts`

**Interfaces:**
- Consumes: Tasks 1–6 的模型、服务和任务。
- Produces: 可复核的 P6a 运维边界与完整验证证据。

- [ ] **Step 1: 扩展未验签入口隔离测试**

保留现有飞书审批 503 测试，并断言路由列表中不存在试标资源 webhook；向猜测路径 `/api/v1/integrations/trial-resources/events` POST 必须返回 404 且 Inbox 数量不变。不要为通过测试新增占位公开路由。

- [ ] **Step 2: 运行隔离测试**

```powershell
Set-Location apps/erp-server
uv run pytest tests/test_approval_callback_isolation.py -q
```

Expected: PASS；若猜测路径意外存在则先调查并移除未授权入口。

- [ ] **Step 3: 编写运维说明**

`docs/runbooks/trial-resource-integration.md` 必须明确：

- P6a 只接收内部已验证规范化事件，没有公网 URL。
- 三类事件字段、状态和错误码。
- 如何按 Inbox ID、provider、event key、external request ID 排查，不输出 details 正文。
- 补偿扫描只处理 `RECEIVED/PROCESSING`。
- `FAILED/CONFLICT/IGNORED_STALE` 需要人工调查，当前没有人工重试 API。
- P6b 恢复公网入口前必须取得测试 URL、签名算法、时间窗、Nonce、样例、人员稳定标识和对账机制。

同步更新 `project-management-v1.md`，把 P6a 标记为“本地安全收件箱完成”，真实外部联调继续未完成。

- [ ] **Step 4: 运行完整后端验证**

从仓库根目录执行：

```powershell
pnpm verify:backend
```

Expected: Ruff、格式、Django check、Migration 漂移和全部 Pytest 均通过。

- [ ] **Step 5: 重新生成并验证契约**

虽然 P6a 不新增 HTTP 路由，仍执行稳定性检查：

```powershell
pnpm api-client:generate
pnpm contracts:check
pnpm --filter @enterprise-erp/web-admin typecheck
```

Expected: 命令 exit code 0；如果 OpenAPI 变化，必须解释具体既有 schema 变化，不能把无关漂移一起提交。

- [ ] **Step 6: 验证部署配置和差异**

```powershell
docker compose -f deploy/compose/compose.yaml config -q
git diff --check
git status --short
```

确认没有真实密钥、历史 Migration 改写、公开回调或无关文件被纳入本阶段提交。不要执行开发者业务库的 `migrate`。

- [ ] **Step 7: 提交 Task 7**

```powershell
git add apps/erp-server/tests/test_approval_callback_isolation.py `
  docs/runbooks/trial-resource-integration.md `
  docs/runbooks/project-management-v1.md `
  contracts/openapi/schema.json packages/api-client/src/generated/schema.d.ts
git commit -m "docs: document trial resource inbox operations"
```

---

## 完成判定

P6a 只有在以下条件全部成立时才可标记完成：

- 三类 P5 请求均保存 provider/request ID 命名空间。
- 规范化事件严格校验，不接受未知字段和敏感原始载荷。
- 重复、冲突、不同 provider、乱序、同版本冲突均有自动化测试。
- 推荐、借调、招聘结果只通过业务模块公开服务应用。
- 招聘到位不会直接加入项目，也不会按姓名匹配。
- Celery 有限重试和补偿扫描通过测试。
- 未验签公网入口保持关闭。
- 全量后端、契约、类型检查和 Compose 验证通过。
- 文档明确 P6a 不等于真实系统联通，P6b 资料仍待外部提供。
