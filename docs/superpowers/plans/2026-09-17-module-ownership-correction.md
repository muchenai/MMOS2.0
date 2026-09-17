# 模型归属与服务边界纠偏 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 用户选择委派执行时才使用 subagent-driven-development。

**Goal:** 将错放于 annotation 的模型迁入所属模块，保留物理数据和权限关联，通过测试约束公开服务边界。

**Architecture:** Django 九模块单体不变。模型按职责分文件；新增 state-only migrations，最终迁移统一移动 ContentType/Permission 标签。公开 services.py 隔离路由、任务、第三方适配与领域写入。

**Tech Stack:** Python 3.13、Django 5.2、PostgreSQL 18、Django ORM、Pytest、Ruff；不增加依赖。

**Spec:** `docs/superpowers/specs/2026-09-17-module-ownership-correction-design.md`

## Global Constraints

- 保留已有表、主键、业务数据、约束、索引和已应用迁移。
- 沿用现有九个 Django 模块、PostgreSQL 18 和现有部署方式，不增加微服务、事件总线、Agent 运行时或财务模块。
- 本次交付是结构纠偏，不是业务功能完成。
- JSON 空壳模型仍标记为未实现业务设计。
- 跨模块保存、创建、更新、删除禁止；写入调用目标模块 services.py。
- 无备份不执行存量升级；隔离测试库不得指向现有业务库。
- 不改飞书后台，不执行真实审批或人员变更，不提交敏感数据。
- 不将未执行的命令标记为通过。已有未提交代码和历史迁移不能清除或重写。

## 文件布局与接口

代码根路径 `apps/erp-server/src/modules`，测试根路径 `apps/erp-server/tests`。

| 文件 | 职责 |
| --- | --- |
| annotation/models/{__init__,partners,projects,execution,legacy_finance}.py | 仅保留设计清单规定的 annotation 模型；partners 放 Customer/Supplier，legacy_finance 放经营配套其余模型 |
| hr/models/{__init__,people,recruitment,lifecycle,attendance_benefits}.py | 原 Person/EmploymentAssignment 在 people；其余按设计清单搬迁 |
| payroll/models.py | 薪资、岗位成本七个模型 |
| approval/models.py | 四个审批模型 |
| integration/models/{__init__,files,feishu,sync}.py | 文件、租户、集成模型 |
| iam/models/{__init__,identity,legacy,scope}.py | 原登录模型原样进入 identity；legacy 隔离 LegacyFeishuIdentity；scope 保存 DataScopeRule |
| audit/models/{__init__,security,legacy}.py | 原 AuditEvent 及迁入历史审计模型分开 |
| hr/use_cases/{__init__,probation,assignment,lifecycle}.py | 原三个 HR 用例各自独立，签名、返回及事务语义保持 |
| integration/use_cases/{__init__,events,approval_instances}.py | 事件和实例处理拆分；services.py 统一公开 |
| approval/services.py | record_approval_instance 和 process_approval 公开入口，dispatcher 保持模块内部 |
| tests/architecture/{__init__,ownership_manifest,boundary_scan}.py | 完整归属常量与 AST 边界检查器，仅测试使用 |
| tests/test_model_ownership.py | 模型归属、表名、注册唯一性、历史迁移哈希检查 |
| tests/test_ownership_migrations.py | 双向迁移、权限关联、冲突、数据保持 |
| tests/test_service_boundaries.py | AST 检查器反例与真实代码扫描 |
| docs/runbooks/model-ownership-upgrade.md | 备份、隔离演练、升级、回退步骤及执行记录 |

组织模块不增加模型；旧 models.py 迁入包后删除该文件，但保留全部类实现，不生成同名包/文件并存。

## Task 1：固化基线和归属失败测试

**Files:** 新建 tests/architecture/ownership_manifest.py、tests/test_model_ownership.py；读取现有 tests/test_module_boundaries.py 并保留。

**Interfaces:** `OWNERSHIP: dict[str, tuple[str, str]]`，键为旧 annotation 模型名，值为新 app_label 和新类名；映射来自 spec 第三节，不漏任何类。`ORIGINAL_TABLES: dict[str, str]` 保存旧模型实际 db_table；`HISTORICAL_MIGRATION_HASHES: dict[str, str]` 保存当前历史文件摘要。

- [x] 记录 git status、所有 migration 叶节点、现有测试命令；执行后端 `uv sync --locked --dev`，不读取或打印 .env。
- [x] 使用当前 Django registry 读取表名和字段 deconstruct 结构，仅记录模型元数据；记录历史 migration SHA256。不得把人员行内容加入 fixture。
- [x] 按 spec 完整清单写归属测试，每个条目执行以下断言：

```python
import pytest
from django.apps import apps
from tests.architecture.ownership_manifest import OWNERSHIP, ORIGINAL_TABLES

@pytest.mark.parametrize("old_name", OWNERSHIP)
def test_model_owner_preserves_table(old_name):
    app_label, class_name = OWNERSHIP[old_name]
    model = apps.get_model(app_label, class_name)
    assert model._meta.app_label == app_label
    assert model._meta.db_table == ORIGINAL_TABLES[old_name]
    registrations = [m for m in apps.get_models() if m._meta.db_table == model._meta.db_table]
    assert registrations == [model]
```

- [x] 从后端目录执行 `uv run pytest tests/test_model_ownership.py`，记录因模型尚未归位的失败；另执行现有 Pytest 记录原有失败，不把既有问题误称新回归。
- [ ] 审查并只提交本任务新测试/元数据，不顺手提交用户工作树。此阶段失败测试是明确记录的中间状态。

## Task 2：模型迁移与权限兼容的原子交付

**Files:** 上述 models 文件；hr/migrations/0002_move_owned_models.py、payroll/migrations/0001_move_owned_models.py、approval/migrations/0001_move_owned_models.py、integration/migrations/0001_move_owned_models.py、iam/migrations/0003_move_owned_models.py、audit/migrations/0003_move_owned_models.py、annotation/migrations/0007_transfer_model_ownership.py；tests/test_ownership_migrations.py。

**Interfaces:** 原物理字段、索引、约束不变；新类名仅 LegacyFeishuIdentity 改名。所有运行时代码改为目标模块导入，不保留 annotation 别名。迁移只使用冻结的历史状态和迁移内常量，不能导入运行时归属清单。

- [x] 写 MigrationExecutor 测试：迁至 annotation 0006 和各模块旧叶节点，构造每个迁出模型的一条合成记录（含 JSON 和时间），记录其字段值；使用历史 registry 而非当前 models 创建。
- [x] 增加 ContentType 和 Permission 保留测试：在旧 app_label 下创建权限，为用户和组分配，Django admin LogEntry 作为实际 ContentType 引用；正向迁移后验证同一 ID 与目标 app_label，反向迁移恢复。加入 LegacyFeishuIdentity 默认 permission codename 变更和现有 IAM FeishuIdentity 不变断言。
- [x] 增加目标 ContentType 已存在、目标权限 codename 冲突两种失败测试，确认原子失败且源记录、权限和关联未变；测试使用 transaction=True，finally 恢复所有迁移叶节点，避免污染其他测试。
- [x] 在未实现迁移时运行上述测试，确认缺失 migration 的失败后再实现。
- [x] 原样移动类定义，显式固定 db_table；跨文件 ForeignKey 使用同 app 的字符串模型引用或局部明确 import，保持 deconstruct 后的关系目标不变。禁止改变模型字段默认值。
- [x] 目标模块 migration 均依赖 annotation 0006 和自身旧叶节点，以完整序列化字段创建 state：

```python
migrations.SeparateDatabaseAndState(
    database_operations=[],
    state_operations=[
        migrations.CreateModel(
            name="ApprovalDefinition",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("status", models.CharField(default="ACTIVE", max_length=32)),
                ("details", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "approval_definition"},
        ),
    ],
)
```

每个目标 migration 的 CreateModel 列表包含该模块全部迁入模型的冻结定义；不抽象成运行时模板。annotation 0007 依赖所有目标迁移，state-only DeleteModel 移除旧类；RunPython 在同一最终迁移内移动 ContentType 和默认权限标签，使用 schema_editor.connection.alias。

- [x] 权限迁移先检查全部映射冲突，再更新；迁移函数有真实 reverse_code。目标标签冲突抛 RuntimeError，只报告标签不报告业务内容；空库源 ContentType 不存在时跳过。默认权限按 add/change/delete/view 前缀更新，保留 PK；自定义权限 codename 不猜测替换。
- [x] 最终 migration 事务原子执行；中间 state 同表双注册只存在迁移图，不能运行部分迁移后启动服务。新代码 registry 不允许重复表注册。
- [x] `uv run python manage.py makemigrations --check --dry-run` 验证无漂移；`uv run python manage.py sqlmigrate annotation 0007` 和六个目标迁移的 sqlmigrate 确认无 CREATE/DROP/ALTER 业务表。
- [x] `uv run pytest tests/test_model_ownership.py tests/test_ownership_migrations.py` 验证迁移前后全字段值、行数、主键、约束、索引和序列不变。清空 ContentType/权限缓存后验证 user.has_perm 的新标签。
- [ ] 审查新迁移与模型对应；提交本次搬迁涉及的完整文件，历史 migration 不变，提交前明确列出哪些原有未提交文件被纳入。

## Task 3：公开服务入口和防回退检查

**Files:** hr/services.py 与 use_cases；integration/services.py、tasks.py 与 use_cases；approval/services.py、dispatcher.py；tests/test_service_boundaries.py、tests/architecture/boundary_scan.py；原 HR/approval/integration 测试导入。

**Interfaces:** 保留 `apply_probation_approval(payload)`、`apply_lifecycle_approval(payload)`、`apply_assignment_approval(payload)`、`ingest_feishu_approval_event(payload)`、`normalize_approval_instance(instance_payload, fetch_contact=None)`、`apply_feishu_approval_instance(instance_payload, fetch_contact=None)`。新增公开 `approval.services.process_approval(approval)` 代理现有 dispatcher；新增 `integration.services.mark_approval_event_processing(event_id: int) -> None` 封装现有任务写入，不声称完成同步。

- [x] 添加 mock 测试，确认 integration 经 approval.services 分发；任务经 integration.services 标记；审批 dispatcher 只调用 hr.services：

```python
def test_task_calls_own_service(mocker):
    from modules.integration import services, tasks
    mark = mocker.patch.object(services, "mark_approval_event_processing")
    tasks.sync_feishu_approval_event.run(17)
    mark.assert_called_once_with(17)
```

- [x] 写 AST 反例：`from modules.hr.models import Person as P; P.objects.create()`、通过 QuerySet update/delete、读取对象再 save、import 模块别名调用内部 dispatcher 都应失败；只读 FK/查询允许。检查器返回带路径/行号的违规列表，不输出代码中的数据值。
- [x] 运行 `uv run pytest tests/test_service_boundaries.py` 确认旧调用失败，再进行原样用例拆分。
- [x] hr/services.py 使用显式导出保持旧 API；不使用星号导入。integration 内改为模块级 `from modules.approval import services as approval_services` 并调用其公开函数。dispatcher 保持 approval 内部，不新增跨模块写。
- [x] integration.tasks 保留原 Celery task 名称、参数和重试配置，函数体调用本模块服务；现有仅标记 PROCESSING 的不完整行为在文档中保留警示。
- [x] 扫描全部九模块，已存在合法只读查询保留；每个静态例外具名记录原因，不设置整个模块的全量忽略。已有 audit.services 调用保持，不凭空把安全审计函数用作人事审计。
- [x] 回归原用例断言，补失败事务回滚测试，确认异常不会因公开入口包装被吞掉或变成成功；结构调整不改变审批有效日期等业务规则。
- [ ] `uv run pytest tests/test_service_boundaries.py tests/test_module_boundaries.py src/modules/hr src/modules/approval src/modules/integration`，复核并提交。

## Task 4：隔离演练与可控的存量升级

**Files:** docs/runbooks/model-ownership-upgrade.md；必要时 scripts/inspect_ownership_state.py（只读元数据检查，不输出行值）。

**Interfaces:** 演练返回仅表名、行数、元数据摘要、迁移标签和权限关联一致性结果；不存储敏感明文。

- [x] 在运行手册记录实际数据库连接目标的非敏感部分、PG 主版本、当前 migration 状态；先读取 Compose 服务名和可用 pg_dump/pg_restore 工具，不假设容器名。
- [x] 对明确命名的现有库制作受限本地备份，记录绝对路径、SHA256、访问限制；不提交 Git。先验证 pg_restore --list，再恢复到独立命名的演练数据库做真正恢复验证。仅查看归档目录不能算恢复通过。
- [x] 在演练库运行最新 migrate，验证数据、FK、索引、序列和权限关联；新建另一空演练库运行全量 migrate，执行 Django check。所有连接通过当前 settings 支持的 POSTGRES_DB 等环境配置指定，禁止误指现有业务库。
- [x] 对存量环境升级前停止 Web 写入及 Worker；用户已确认维护窗口和先隔离回调。最终备份已真实恢复校验；保留空闲 Navicat 连接并提示维护期间不要写入。
- [x] 通过新镜像执行 `python manage.py migrate --noinput`，原库应用完整 7 个新增迁移；业务摘要、索引/约束、权限映射核验后恢复服务，未 fake、未手工清表。
- [x] 回退演练按迁移图回退目标与最终 state，检查 SQL 后执行；ContentType 与权限标签一起恢复，再恢复旧代码。记录回退限制，保留备份，不自动递归删除临时目录或数据库。

## Task 5：综合验收、文档与交付

**Files:** README.md、AGENTS.md、上述设计/计划/运行手册；仅契约变化时更新 contracts/openapi/schema.json 与 packages/api-client/src/generated/schema.d.ts。

- [x] 更新模型包、services.py/use_cases 职责、历史结构未完成说明和迁移注意事项。
- [x] 从后端目录逐条执行并记录：

```powershell
uv run ruff check .
uv run ruff format --check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest
```

- [x] 从根目录执行 `pnpm contracts:check`。该命令真实导出 OpenAPI 并临时生成客户端后字节对比，不修改现有快照。若确实改变 API，执行 `pnpm api-client:generate`、`pnpm verify:frontend`；不将原有无关契约差异擅自接受。
- [x] `git diff --check`，核对历史 migration 哈希；审查同名文件/包、跨模块导入、迁移 SQL、ContentType 冲突路径和代码分拆后的字段定义。
- [x] 更新计划勾选项与实际证据；只将跑过的检查写为通过。列出本轮未解决的验签、调度、真实联调、权限及业务约束问题。
- [x] 最终交付分别说明“代码纠偏完成情况”和“现有数据库升级完成情况”，任何阻塞不得被测试库成功掩盖。

## 自检

设计归属、历史表例外、身份隔离→Task 1/2；服务边界与防回退→Task 3；备份、双路径与回退→Task 2/4；文档、契约、未完成事项→Task 5。执行时若发现新迁移叶节点，先核对其来源并修订依赖编号，禁止覆盖同名已有 migration。

## 本轮执行状态（2026-09-17）

- Task 1–3：测试、模型迁移代码和服务边界已完成；分任务 Git 提交未执行，保留原有未提交工作。
- Task 4：备份恢复、空库重放、恢复库升级/回退已通过；用户授权后先隔离回调，完成原库升级（30→37 条迁移记录、90 张物理表不变）并恢复服务。
- Task 5：代码与契约验收完成；详细命令、失败修复和遗留问题见 `docs/runbooks/model-ownership-upgrade.md`。
- 实施调整：以真实任务状态与事务结果测试配合 AST 检查替代仅验证 mock 调用次数的测试；补齐既有未导出回调的契约；历史迁移仅精确豁免格式，不修改内容，不豁免 Lint。
