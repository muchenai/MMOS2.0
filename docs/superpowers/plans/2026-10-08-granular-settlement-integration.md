# Granular Settlement Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 接入 26 项验收、财务及生命周期独立操作权限，保留 main 和原权限分支的合法行为及等价转换，通过完整验证后仅合并本地 main。

**Architecture:** 沿用 IAM 的 Permission/角色/绑定/例外、有限 self/all 范围计算和签名转换，annotation 拥有操作、业务状态和事务。新增有限读取依赖元数据及同模块授权适配器，让查询、能力标志、写入和转换使用一致的交集；LEGACY 保留明确旧适配，GRANULAR 不以旧权限兜底。前端消费生成契约及当前对象标志，最小选项与完整业务查询分离。

**Tech Stack:** React 19、TypeScript、Vite、Ant Design；Python 3.13、Django 5.2 LTS、Django Ninja/ORM；PostgreSQL 18；Pytest、Vitest、Playwright、pnpm、uv。

**Spec:** `docs/superpowers/specs/2026-10-08-granular-settlement-integration-design.md`，用户 2026-10-08 已确认。原权限规格为 `docs/superpowers/specs/2026-09-30-granular-business-permissions-design.md`。

## Global Constraints

- 固定技术栈和模块约束遵循仓库 `AGENTS.md`：React 19、TypeScript、Vite、Ant Design；Python 3.13、Django 5.2 LTS、Django Ninja/ORM；PostgreSQL 18；不新增运行时模块、外部服务或策略表达式引擎。
- 工作在现有隔离目录 `.worktrees/granular-main-merge`，使用 `codex/granular-settlement-integration` 集成分支。
- 主工作区的 `codex/quotation-acceptance` 及其报价、审批、契约、迁移等未提交改动不纳入，不切换、暂存、修改或提交这些文件。
- 最终仅在集成结果完整验证后合并到本地 main；不推送、不创建 PR、不迁移或转换业务库、不重启用户服务。
- 数据库升级默认仍为 LEGACY。新增定义不等于授权或切换；GRANULAR 仅通过现有受保护的显式预览/应用流程启用。
- 两种模式按环境整体选择，单次请求不能“新拒绝、旧放行”。
- 以下代码均以 `annotation.` 为前缀；输入范围为 `self`、`all`，本人按关联项目当前 PM 判断。
- `all_except_self` 只作为明确禁止扣除后的计算结果，不作为可配置输入。
- 不缓存最终授权，不把当前员工权限快照固化成永久个人授权。
- 不保留旧 `manage_all_projects` 运行时门槛，不额外引入立项策略角色、自审禁令或新的审批流程。原立项申请的资格和禁止自审规则保持不变。
- 内部退回或客户退回最终批次时，仍按原规则将最终验收中的项目退回执行；这是成功退回动作的领域副作用，不额外要求手工“退回执行”权限。
- 迁移和启动不添加角色权限、绑定或人员例外。
- 被拒绝时业务记录、项目状态/版本、单据和事件、审计均不变；不能以返回 DTO 的读取错误掩盖事务结果。
- 不得重命名、改写或删除其中任一已存在迁移。
- 测试不能操作真实账号、飞书或业务库；独立端口排除 4175 和已有监听，不复用用户服务。
- 保留 source 与 main 的原回归，不以跳过用例、放宽断言/超时或警告抑制掩盖失败。

## 执行环境、文件边界和进度

本文只编写计划，不执行下列步骤。勾选代表实际完成且证据已记录，不代表计划存在。

命令的默认 cwd 为 `D:/project/Intelligent Business Analysis Platform/.worktrees/granular-main-merge`；后端命令在该目录的 `apps/erp-server` 执行。所有编辑使用 apply_patch；契约使用已有生成命令。仅精确列出的任务文件及该任务必要依赖可提交；发生设计范围外变更先停止解释。

集成文档提交为 `82c046e`；main 基线为 `ce2a27be7ad5f5f40d1cb459b9f68f08269643f3`；source 为 `6e8a4c37c5e69bc907ac84b32dc9e82427d2acfe`。任务 1 执行前检查两者未被别的工作改变；若 main/source 改变，重审新差异而不是重置引用。

测试使用 source 已有的 `erp_server.settings.test` 哈希隔离库规则。每次后端命令先设置独立 `POSTGRES_DB`，Pytest 不使用 `--reuse-db`，不启用部署配置：

```powershell
$env:DJANGO_SETTINGS_MODULE='erp_server.settings.test'
$env:POSTGRES_HOST='127.0.0.1'
$env:POSTGRES_DB='granular_settlement_task1_20261008'
```

每个任务将名字改为本任务及轮次，不将 shell 变量命名为 HOME/CODEX_HOME。Django check/drift 不执行业务迁移；完整图在测试数据库或 E2E 本次创建的库中验证。重型后端、前端、浏览器完整门禁串行运行，避免已有 15 秒前端测试因竞争资源误报；不提高超时。

文件职责：IAM 目录/依赖/转换只做授权；`annotation/use_cases/settlement_access.py` 做有限模式适配与操作范围；acceptances/settlements/delivery 分别保留领域写入；`settlement_options.py` 只返回最小候选；API/DTO/生成契约不承载用例；前端保持已有栏目组件，不重构无关 UI。

| 任务 | 可验收成果 | 依赖 |
| --- | --- | --- |
| 1 | 两条分支整合、完整迁移图和 69 项目录注册，尚未完成接入的项阻止转换 | 当前确认规格 |
| 2 | 验收 10 项独立读写及历史隔离 | 1 |
| 3 | 财务 10 项独立读写及最小选项 | 1 |
| 4 | 生命周期 6 项、跨入口投影及历史防旁路 | 2、3 |
| 5 | 69 项旧实际能力等价预览/应用 | 2、3、4 |
| 6 | 生成契约、逐动作 UI 与撤权行为 | 2、3、4、5 |
| 7 | 双模式真实浏览器、完整回归及发布证据 | 1—6 |
| 8 | 安全合并本地 main 并核验合并引用/结果 | 7 |

## Task 1: 集成、权限目录、依赖元数据及追加迁移

**Files:**

- Merge/modify: `apps/erp-server/src/modules/annotation/{schemas.py,services.py,use_cases/access.py,use_cases/projects.py,use_cases/trials.py}`；`apps/erp-server/src/modules/audit/services.py`；`apps/erp-server/src/modules/iam/{permission_catalog.py,services.py,use_cases/authorization.py,use_cases/business_authorization.py,use_cases/project_authorization.py}`。
- Merge/modify: `apps/web-admin/src/app/{App.test.tsx,AppRoutes.tsx,Projects.test.tsx,navigation.tsx,navigation.test.tsx}`；`apps/web-admin/src/features/permissions/{PermissionEditor.tsx,PermissionManagementPage.tsx,PermissionManagementPage.test.tsx}`；`apps/web-admin/src/features/projects/{BusinessPages.tsx,ProjectDetail.tsx,ProjectHistory.tsx,RequirementsPage.tsx,RequirementsPage.test.tsx,api.ts,projectStages.ts}`。
- Merge/modify: `docs/runbooks/permission-management-v1.md`；`tests/e2e/project-specs/project-workflow.spec.ts`；source 的测试设置、runner 和其安全测试；生成契约冲突在生成后解决。
- Modify: `apps/erp-server/src/modules/annotation/models/{projects.py,acceptance.py,settlement.py}`。
- Create: `apps/erp-server/src/modules/annotation/migrations/0036_merge_business_permission_branches.py`、`0037_granular_acceptance_settlement_permissions.py`；`apps/erp-server/src/modules/iam/migrations/0011_register_settlement_permissions.py`。
- Create/test: `apps/erp-server/tests/test_granular_settlement_catalog.py`、`test_granular_settlement_migrations.py`、`granular_settlement_helpers.py`。

**Interfaces:**

- Consumes: existing `PermissionDefinition`、`BUSINESS_CATALOG`、`catalog_items()`；IAM services 的 `business_permission_scope(actor, code)`；annotation 本模块 `use_cases/access.py` 的 `scoped_rows(actor, rows, code, owner_field)`；source `tests/granular_helpers.py` 的 `activate_granular_permissions()`、`create_ready_actor(settings, suffix=...)`、`grant_operation(person, code, scope='all', effect='allow', ...)`。
- Produces: IAM `SETTLEMENT_OPERATIONS`（26 个定义）、`SETTLEMENT_READ_DEPENDENCIES: dict[str, tuple[str, ...]]`，公开 `business_permission_dependencies(permission_code: str) -> tuple[str, ...]`；以下完整代码表；测试辅助 `create_settlement_context(settings, *, suffix='settlement') -> SimpleNamespace`。
- 原 43 项保持 integrated；本次 26 项先 pending。后续 owning task 完成实际校验才将本任务对应项标记 integrated，发布转换在任务 5 之前保持阻断。

- [ ] **Step 1: 记录干净基线及主工作区保护边界。** 执行以下只读命令，记录分支/引用和未提交路径（不输出 diff 内容、凭据或业务数据）。检测已有 linked worktree，不新建重复工作区。

```powershell
git rev-parse --git-dir --git-common-dir --show-superproject-working-tree
git branch --show-current
git status --short
git rev-parse HEAD main codex/granular-business-permissions
git merge-base main codex/granular-business-permissions
git -C 'D:/project/Intelligent Business Analysis Platform' status --short
```

先在 source 工作区用独立测试配置跑 Ruff/check、Pytest 和 `pnpm verify:frontend`，记录基线；已有源分支 Pytest 689 项证据只作历史参考，不冒充本次完整门禁。如果失败先区分基线与集成新增失败，再进入修复，不覆盖用户内容。

- [ ] **Step 2: 在集成分支发起可恢复合并并逐块保留两边行为。**

```powershell
git merge --no-commit --no-ff 6e8a4c37c5e69bc907ac84b32dc9e82427d2acfe
git diff --name-only --diff-filter=U
```

预期出现已审阅重叠冲突，不把非零当功能 RED。用 apply_patch 合并：服务导出并集、Schema 并集、main 栏目/需求优化与 source 独立表单/历史读取、权限分类批选与旧项只读、全部原测试。生成文件由合并后的真实 API 重新生成，不选择整份 ours/theirs。调用 Ruff/TS 找到结构错误时先修冲突，不削弱断言。不完成 main 合并。

- [ ] **Step 3: 新增合并迁移，写迁移图/定义守卫测试并运行 RED。** `0036` 的完整内容：

```python
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('annotation', '0035_granular_business_permissions'),
        ('annotation', '0035_staged_acceptance_settlement'),
    ]
    operations = []
```

定义守卫的最小 RED 如下；完整 owner 表由 Step 4 的 26 个代码表明确展开，不能只测数量。完整表中 acceptance10→acceptancebatch、summary/lifecycle6→project、invoice3→settlementinvoice、receipt4→settlementreceipt、receivable1→settlementreceivable、allocation1→receiptallocation。

```python
import pytest
from django.contrib.auth.models import Permission
from modules.iam.permission_catalog import BUSINESS_CATALOG


@pytest.mark.django_db
def test_catalog_extends_43_operations_without_automatic_grants():
    from modules.iam.models import AuthorizationBinding, BusinessPermissionCutover, PermissionScope
    assert len(BUSINESS_CATALOG) == 69
    for key, model_name in {
        'view_acceptance': 'acceptancebatch',
        'view_settlement_summary': 'project',
        'view_settlement_invoice': 'settlementinvoice',
        'view_settlement_receipt': 'settlementreceipt',
        'view_settlement_receivable': 'settlementreceivable',
        'reverse_settlement_allocation': 'receiptallocation',
    }.items():
        assert Permission.objects.filter(content_type__app_label='annotation',
            content_type__model=model_name, codename=key).count() == 1
    assert BusinessPermissionCutover.objects.get(pk=1).mode == 'LEGACY'
    assert AuthorizationBinding.objects.count() == PermissionScope.objects.count() == 0
```

升级测试明确区分两个已有分支起点；公共0034是准备状态，不冒充空库。最小真实迁移代码如下，在此基础上加旧角色权限/绑定/例外及 finance 起点批次/单据样本的 ID 和内容保留断言。历史模型只能取 old_apps，finally 恢复全图。

```python
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('annotation_start,iam_start', [
    ('0035_staged_acceptance_settlement', '0008_safe_pm_project_scope'),
    ('0035_granular_business_permissions', '0010_permission_conversion_state'),
])
def test_upgrade_from_each_existing_branch_keeps_project_and_permission_ids(
    annotation_start, iam_start,
):
    assert str(connection.settings_dict['NAME']).startswith('test_mmos_granular_')
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    common = [('annotation', '0034_requirement_code'), ('iam', '0008_safe_pm_project_scope')]
    origin = [('annotation', annotation_start), ('iam', iam_start)]
    try:
        executor.migrate(common)  # remove both siblings and their later dependants first
        executor = MigrationExecutor(connection)
        executor.migrate(origin)
        old_apps = executor.loader.project_state(origin).apps
        customer = old_apps.get_model('annotation', 'Customer').objects.create(
            customer_code='upgrade-branch', customer_name='迁移测试客户')
        project = old_apps.get_model('annotation', 'Project').objects.create(
            project_code='upgrade-project', project_name='迁移测试项目', customer_id=customer.pk)
        permissions = old_apps.get_model('auth', 'Permission').objects
        old_ids = dict(permissions.values_list('pk', 'codename'))
        MigrationExecutor(connection).migrate(latest)
        final_apps = MigrationExecutor(connection).loader.project_state(latest).apps
        kept = final_apps.get_model('annotation', 'Project').objects.get(pk=project.pk)
        assert (kept.project_code, kept.customer_id) == ('upgrade-project', customer.pk)
        assert dict(final_apps.get_model('auth', 'Permission').objects.filter(
            pk__in=old_ids).values_list('pk', 'codename')) == old_ids
        assert final_apps.get_model('iam', 'BusinessPermissionCutover').objects.get(pk=1).mode == 'LEGACY'
    finally:
        MigrationExecutor(connection).migrate(latest)
```

空库完整图由任务 7 的两个新建 owned E2E 数据库从零执行 migrate，并在 seed 前断言目录完整、无自动授予、模式 LEGACY；不能在已含数据的测试库执行“删库模拟”。上述新定义测试预期先因43≠69失败；迁移定义增加后，升级测试才能验证追加图。两者都不得连接业务数据库。

```powershell
uv run pytest tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py -o addopts='' -q
```

- [ ] **Step 4: 注册完整定义、追加模型 Meta/注册迁移和有限依赖。** 完整新代码/所属对象/动作表如下；每项 `supported_scopes=('self','all')`：

```python
# key, name, object, action; actual Permission ownership follows the spec.
SETTLEMENT_DEFINITIONS = (
    ('view_acceptance', '查看验收', 'acceptance', 'view'),
    ('create_acceptance', '新建验收', 'acceptance', 'create'),
    ('edit_acceptance', '编辑验收', 'acceptance', 'edit'),
    ('submit_acceptance', '提交验收', 'acceptance', 'submit'),
    ('approve_acceptance', '内部审核通过', 'acceptance', 'approve'),
    ('return_acceptance', '内部审核退回', 'acceptance', 'return'),
    ('confirm_acceptance', '登记客户通过', 'acceptance', 'confirm'),
    ('return_customer_acceptance', '登记客户退回', 'acceptance', 'customer_return'),
    ('void_acceptance', '作废验收', 'acceptance', 'void'),
    ('view_acceptance_history', '查看验收历史', 'acceptance', 'view_history'),
    ('view_settlement_summary', '查看财务汇总', 'settlement_summary', 'view'),
    ('view_settlement_invoice', '查看发票台账', 'settlement_invoice', 'view'),
    ('view_settlement_receipt', '查看回款台账', 'settlement_receipt', 'view'),
    ('view_settlement_receivable', '查看应收台账', 'settlement_receivable', 'view'),
    ('create_settlement_invoice', '登记发票', 'settlement_invoice', 'create'),
    ('reverse_settlement_invoice', '冲销发票', 'settlement_invoice', 'reverse'),
    ('create_settlement_receipt', '登记回款', 'settlement_receipt', 'create'),
    ('allocate_settlement_receipt', '分配回款', 'settlement_receipt', 'allocate'),
    ('reverse_settlement_receipt', '冲销回款', 'settlement_receipt', 'reverse'),
    ('reverse_settlement_allocation', '冲销回款分配', 'settlement_allocation', 'reverse'),
    ('establish_project', '确认立项', 'project', 'establish'),
    ('start_project_execution', '开始执行', 'project', 'start_execution'),
    ('request_final_acceptance', '发起最终验收', 'project', 'request_final_acceptance'),
    ('reopen_project_execution', '退回执行', 'project', 'reopen_execution'),
    ('start_project_settlement', '进入结算', 'project', 'start_settlement'),
    ('close_project', '结项', 'project', 'close'),
)
```

依赖生成算法必须明确而不是从 CRUD 名称猜测：

```python
def settlement_dependencies(key, object_name):
    reads = ['annotation.view_project']
    if object_name == 'acceptance' and key not in {'view_acceptance', 'create_acceptance'}:
        reads.append('annotation.view_acceptance')
    if key in {'create_settlement_invoice', 'reverse_settlement_invoice'}:
        reads.append('annotation.view_settlement_invoice')
    if key in {'create_settlement_receipt', 'allocate_settlement_receipt',
               'reverse_settlement_receipt', 'reverse_settlement_allocation'}:
        reads.append('annotation.view_settlement_receipt')
    return tuple(reads)


SETTLEMENT_OPERATIONS = {
    'annotation.' + key: PermissionDefinition(
        name, object_name, action, ('self', 'all'), integration_status='pending'
    )
    for key, name, object_name, action in SETTLEMENT_DEFINITIONS
}
SETTLEMENT_READ_DEPENDENCIES = {
    'annotation.' + key: settlement_dependencies(key, object_name)
    for key, _, object_name, _ in SETTLEMENT_DEFINITIONS
}
# Merge these definitions into BUSINESS_CATALOG before its integration-status pass.
BUSINESS_CATALOG.update(SETTLEMENT_OPERATIONS)


def business_permission_dependencies(permission_code: str) -> tuple[str, ...]:
    return SETTLEMENT_READ_DEPENDENCIES.get(permission_code, ())
```

该公开函数先覆盖新增26项，原43项当前在 owning callers 中的依赖规则不删除；若统一搬入元数据则完整迁移原映射，并为原43项逐项对照，而非以空tuple抹去旧依赖。IAM services 显式导出该函数，任务2—5调用同一元数据。目录保留并弃用 main 的旧财务三项，不触动其 ContentType 或 ID；LEGACY_CATALOG 及旧 `PROJECT_PERMISSIONS` 保留财务合法范围。PMO 初始化用明确的旧五项集合，不能切片或将新财务项加入种子。

`0037` 对 Project、AcceptanceBatch、SettlementInvoice、SettlementReceipt、SettlementReceivable、ReceiptAllocation 追加本规格 Meta permissions，保留原 permissions 和其他 Meta 属性。IAM `0011` 依赖 `iam.0010_permission_conversion_state` 与 `annotation.0037`，使用 historical models/当前 DB alias `get_or_create` 注册新 Permission，并 F 表达式递增 AuthorizationRevision；不改角色、绑定、身份、业务记录或模式。不得导入未来运行时目录到冻结迁移。

测试辅助完整最小实现（每项测试自行添加精确操作，不默认全量授权）：

```python
from decimal import Decimal
from types import SimpleNamespace
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import Customer, Project, ProjectRequirement
from modules.annotation.models.acceptance import AcceptanceBatch


def create_settlement_context(settings, *, suffix='settlement'):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=suffix)
    other, other_person = create_ready_actor(settings, suffix=suffix + '-other')
    customer = Customer.objects.create(
        customer_code='C-' + suffix, customer_name='测试客户', project_prefix='GSI'
    )
    requirement = ProjectRequirement.objects.create(
        name='测试需求', customer=customer, business_type='标注', pricing_method='按条',
        status='AVAILABLE', is_legacy=False,
    )
    project = Project.objects.create(
        project_code='P-' + suffix, project_name='测试项目', customer=customer,
        requirement=requirement, pm=person, status='OPERATING', is_legacy=False,
    )
    batch = AcceptanceBatch.objects.create(
        project=project, sequence=1, title='第一期', delivery_scope='测试交付范围',
        amount=Decimal('100.00'), recorded_by=actor,
    )
    grant_operation(person, 'annotation.view_project', 'all')
    return SimpleNamespace(actor=actor, person=person, other=other,
                           other_person=other_person, project=project, batch=batch)
```

只在测试模块使用直接模型建夹具；真实业务跨模块写入仍走 services。`activate_granular_permissions()` 原有精确测试库守卫必须保留。

- [ ] **Step 5: GREEN、完整图核验和集成提交。** 重跑 Step 3、Ruff、check、drift、原所有权/服务边界/安全日志守卫、前端 typecheck；最后生成 OpenAPI/API Client 解决生成冲突并检查全部冲突标记。

```powershell
pnpm api-client:generate
pnpm contracts:check
git diff --name-only --diff-filter=U
git diff --check
git status --short
```

列出全部已审阅的 merge 文件后精确 `git add -- <paths>`，不要 `git add .`。提交 `merge: integrate main workflows with granular permission foundation`。记录 pending 的 26 项导致转换拒绝是此阶段的发布保护；原转换成功回归必须在任务 5 再全部通过，不能提前发布本阶段。

## Task 2: 验收独立动作、历史隔离及最终退回联动

**Files:** Create `apps/erp-server/src/modules/annotation/use_cases/settlement_access.py`、`apps/erp-server/tests/test_granular_acceptance.py`；modify `annotation/use_cases/acceptances.py`、`acceptance_schemas.py`、`iam/permission_catalog.py`；extend `tests/test_staged_acceptance.py` 的双模式对照，不删除原 LEGACY 测试。

**Interfaces:** Consumes task 1 元数据和辅助；produces `operation_allowed(actor, project, permission_code: str) -> bool`、`require_operation(actor, project, permission_code: str) -> None`、`operation_rows(actor, rows, permission_code: str, owner_field: str) -> QuerySet`。均为 annotation 本模块内部适配，IAM 调用只经 services。验收公开 services 签名保持原有。

- [ ] **Step 1: 写精确 RED 和不写入断言。** 下列测试代表必须补齐的成对场景，另外参数化通过/退回及客户通过/退回、本人/他人范围、历史、撤权和业务状态：

```python
import pytest
from django.core.exceptions import PermissionDenied
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.audit.models import BusinessOperation


@pytest.mark.django_db
def test_return_only_cannot_approve_or_write(settings):
    ctx = create_settlement_context(settings)
    ctx.batch.status = 'SUBMITTED'
    ctx.batch.save(update_fields=['status'])
    grant_operation(ctx.person, 'annotation.view_acceptance')
    grant_operation(ctx.person, 'annotation.return_acceptance')
    counts = (AcceptanceEvent.objects.count(), BusinessOperation.objects.count())
    with pytest.raises(PermissionDenied):
        services.acceptance_review(ctx.actor, ctx.batch.pk,
            {'version': ctx.batch.version, 'approve': True, 'reason': ''})
    ctx.batch.refresh_from_db()
    assert (ctx.batch.status, ctx.batch.version) == ('SUBMITTED', 1)
    assert counts == (AcceptanceEvent.objects.count(), BusinessOperation.objects.count())
    result = services.acceptance_review(ctx.actor, ctx.batch.pk,
        {'version': ctx.batch.version, 'approve': False, 'reason': '需要整改'})
    assert result['status'] == 'NEEDS_CHANGES'
```

历史测试建立一个包含合成私有原因的 AcceptanceEvent，读取同批次但无历史权，断言 `revisions == []` 和 `can_view_history is False`；加历史权后才返回该事件，不能仅测试按钮缺失。新建者仅有项目查看+新建时可以合法创建，但不能随后读列表/详情。

- [ ] **Step 2: 跑 RED。** `uv run pytest tests/test_granular_acceptance.py -o addopts='' -q`。记录实际错误；夹具/初始化错误不是产品 RED，先修夹具使请求到达真实服务。

- [ ] **Step 3: 实现模式适配与精确动作。** GRANULAR 核心分支：

```python
def operation_allowed(actor, project, permission_code):
    if business_permissions_enabled():
        codes = (permission_code, *business_permission_dependencies(permission_code))
        return all(business_has_permission(actor, code, owner_person_id=project.pm_id)
                   for code in codes)
    return legacy_operation_allowed(actor, project, permission_code)
```

上述名称来自 IAM services；`legacy_operation_allowed` 在同文件定义，有限映射完整为：验收 view/history→旧项目 view；create/edit/submit/void→旧 change 且 view；approve/return/confirm/customer_return→前者且旧 manages_projects；财务四种 read→旧 view_settlement 且 project view，invoice write→旧 manage_settlement 且财务/project view，receipt 四种 write→旧 record_receipt 且财务/project view；六阶段普通三项→change/view，管理三项→change/view/manage。未知代码拒绝。该 legacy helper 只能在 LEGACY 调用。

`operation_rows` 在 GRANULAR 对 `(permission_code, *dependencies)` 连续调用本模块 access.scoped_rows，在 LEGACY 对应真实旧权限过滤；不能把无功能权限伪装成空成功。IAM 决策仍从 services 导入，不跨模块导入内部 use_cases。`require_operation` 失败抛 PermissionDenied；对应对象不存在/不可见使用现有 404。access.project_result 若需调用本授权适配器采用函数内导入，避免 access→settlement_access→access 的模块级循环。

验收 `_locked(..., operation=...)` 在 project_for_actor 的结构锁/项目锁之后取批次锁、检查精确操作及版本/状态。`acceptance_review` 由 `approve` 选 approve/return；`acceptance_confirm` 由 `accepted` 选 confirm/customer_return，不能只校验它们并集。`_result` 当前合法对象输出独立 flags，历史条件读取；新建响应使用明确 `created=True` 最小投影，不作为随后读取的权限后门。最终批次退回原联动必须保留，不加 REOPEN 授权依赖。将验收 10 项标记 integrated。

- [ ] **Step 4: 跑 GREEN 和 LEGACY 回归。** `uv run pytest tests/test_granular_acceptance.py tests/test_staged_acceptance.py -o addopts='' -q`；Ruff；断言两种模式金额/状态/序号/提交次数/历史不可覆盖约束相同，仅授权独立。提交 `feat: enforce independent acceptance permissions`，路径限本任务文件。

## Task 3: 财务台账、复合写入、冲销及最小选项

**Files:** Create `annotation/use_cases/settlement_options.py`、`tests/test_granular_settlement.py`、`tests/test_granular_settlement_options.py`；modify `annotation/use_cases/settlement_access.py`、`settlements.py`、`settlement_api.py`、`settlement_schemas.py`、`services.py`、`iam/permission_catalog.py`；extend `tests/test_settlements.py`。

**Interfaces:** Consumes task 2 helper；produces public `settlement_invoice_options(actor, *, project_id, search='', offset=0, limit=50)`、`settlement_allocation_options(actor, *, project_id, search='', offset=0, limit=50)`；Ninja GET `settlement/invoice-options`、`settlement/allocation-options`。返回 `{count, items}`，项目 ID 必填/正数。

- [ ] **Step 1: 写台账交集和嵌套分配 RED。** 用 fixture 实际 Model 或已授权服务创建同项目 invoice/receivable/receipt，不 mock 最终决策。下列测试最少断言：

```python
import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.settlement import ReceiptAllocation, SettlementReceipt
from modules.audit.models import BusinessOperation


@pytest.mark.django_db
def test_create_only_receipt_cannot_smuggle_allocation(settings):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, 'annotation.view_settlement_receipt')
    grant_operation(ctx.person, 'annotation.create_settlement_receipt')
    before = (SettlementReceipt.objects.count(), ReceiptAllocation.objects.count(),
              BusinessOperation.objects.count())
    data = {'project_id': ctx.project.pk, 'received_on': str(timezone.localdate()),
            'reference': 'nested-denied', 'amount': '10.00',
            'evidence_url': 'https://example.com/test-proof',
            'idempotency_key': 'nested-denied',
            'allocations': [{'receivable_id': 999999, 'amount': '10.00'}]}
    with pytest.raises(PermissionDenied):
        services.settlement_create_receipt(ctx.actor, data)
    assert before == (SettlementReceipt.objects.count(), ReceiptAllocation.objects.count(),
                      BusinessOperation.objects.count())
    data['allocations'] = []
    assert services.settlement_create_receipt(ctx.actor, data)['status'] == 'POSTED'
```

该测试必须在权限检查处拒绝，不能通过不存在 ID 的 404 或 FK 错误误认为授权正确。添加：4 种 read 单独授权不访问其他台账；all read/self write；all_except_self；三个冲销方向各自否定；到期/停用；已核销发票/已分配回款冲销阻塞；嵌套分配全部原子回滚；重复幂等及并发金额上限。import 使用真实 `SettlementReceipt`、`ReceiptAllocation`、`BusinessOperation`、`timezone`、task 1/2 helper。

选项 RED：只有项目+发票查看+登记发票，无验收查看，也能取得最小有效批次；只有项目+回款查看+分配，无应收查看也能取得最小余额。原完整列表仍拒绝，选项 keys 只能为下列 DTO 字段；scope、状态、搜索/count 均先过滤。

- [ ] **Step 2: 跑 RED。** `uv run pytest tests/test_granular_settlement.py tests/test_granular_settlement_options.py -o addopts='' -q`。

- [ ] **Step 3: 实现精确财务授权和最小 DTO。** `_list_rows(..., permission_code)` 接入 operation_rows；`_project(..., permission_code)` 在锁内 require_operation。所有复合权限先于任何财务保存、幂等返回或候选 ID 查询；幂等重试也必须满足当前授权，不能凭旧成功绕过撤权。保留原金额、币种、同项目、日期、凭证、冲销和锁规则。

```python
# At create-receipt entry, after validation and locked visible project resolution:
require_operation(actor, project, 'annotation.create_settlement_receipt')
if data['allocations']:
    require_operation(actor, project, 'annotation.allocate_settlement_receipt')
# Only then evaluate replay/create/_allocate; existing transaction wraps all writes.

class SettlementInvoiceOption(Schema):
    id: int
    sequence: int
    title: str
    available_amount: str

class SettlementAllocationOption(Schema):
    id: int
    label: str
    outstanding_amount: str
```

`SettlementInvoiceOptions`、`SettlementAllocationOptions` 各包含 `count: int` 和相应 `items: list[...]`。labels 限必要单据/批次识别信息，不含 URL、历史或其他台账正文。invoice options 必须 create_invoice+invoice view+project view；allocation options 必须 allocate_receipt+receipt view+project view。金额计算沿用原有效单据/分配规则，候选剔除已作废/无余额，limit 1—100，offset≥0；实际写入再次检查选定 IDs。

给 invoices、receipts、allocation行的 `can_reverse`、`can_allocate` 分别计算精确动作，不能使用旧 manage/record 或汇总权限。登记回款不带分配时无需 allocate；带分配则同时需要。注册两个公开 services 与只定义路由的 API，审计仍保留既有白名单，不写凭据或财务正文到安全日志。财务 10 项标记 integrated。

- [ ] **Step 4: GREEN 与原财务回归。** `uv run pytest tests/test_granular_settlement.py tests/test_granular_settlement_options.py tests/test_settlements.py -o addopts='' -q`；Ruff/check；生成契约快照并检查后提交 `feat: separate financial actions and minimal settlement options`，精确提交本任务及生成文件。

## Task 4: 六阶段动作、财务/验收投影及历史防旁路

**Files:** Create `tests/test_granular_project_delivery.py`、`tests/test_granular_settlement_projections.py`；modify `annotation/use_cases/delivery.py`、`projects.py`、`overview.py`、`access.py`、`delivery_schemas.py`、`delivery_api.py`、`schemas.py`、`iam/permission_catalog.py`、必要时 `audit/services.py` 的读取投影；extend `tests/test_project_delivery.py`。

**Interfaces:** Consumes task 2/3 helpers；produces `DELIVERY_PERMISSION_CODES: dict[str,str]`、`lifecycle_actions(actor, project) -> list[str]`；公开 `project_delivery_action` 返回新增 `DeliveryActionResult`；ProjectOut 新增 `lifecycle_actions`、`can_view_acceptance`、`can_view_settlement_summary`、`can_view_settlement_invoice`、`can_view_settlement_receipt`、`can_view_settlement_receivable`。原 `project_settlement_summary` 仍负责独立读权限投影。

- [ ] **Step 1: 写六动作、无额外查看依赖及反旁路 RED。** 用 helper 设置项目 ESTABLISHED，仅授予 start_project_execution、不授予 edit/progress/finance/acceptance：

```python
import pytest
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services


@pytest.mark.django_db
def test_start_needs_no_edit_or_financial_read(settings):
    ctx = create_settlement_context(settings)
    ctx.project.status = 'ESTABLISHED'
    ctx.project.save(update_fields=['status'])
    grant_operation(ctx.person, 'annotation.start_project_execution', 'self')
    data = {'version': ctx.project.version, 'action': 'START', 'reason': '开始交付'}
    result = services.project_delivery_action(ctx.actor, ctx.project.pk, data)
    ctx.project.refresh_from_db()
    assert ctx.project.status == 'OPERATING'
    assert set(result) == {'project_id', 'project_status', 'project_version', 'lifecycle_actions'}
    assert result['project_version'] == ctx.project.version
```

其他 5 项创建满足/不满足原条件的真实批次/单据；无指定权限均 PermissionDenied 且状态/history/audit不变，有权限但状态/凭证不满足仍 409/422。最终批次退回不需 REOPEN，手动 REOPEN 必须单独授权。投影测试在同一项目配置项目历史而不配验收历史/财务读，检查项目详情、汇总、history.operations、过滤/count不出现私有快照/金额/单据证据；财务汇总可看但批次不可看时 `batches == []`。

- [ ] **Step 2: 跑 RED。** `uv run pytest tests/test_granular_project_delivery.py tests/test_granular_settlement_projections.py -o addopts='' -q`。

- [ ] **Step 3: 精确选择动作、共享条件及最小结果。**

```python
DELIVERY_PERMISSION_CODES = {
    'ESTABLISH': 'annotation.establish_project',
    'START': 'annotation.start_project_execution',
    'FINAL_REVIEW': 'annotation.request_final_acceptance',
    'REOPEN': 'annotation.reopen_project_execution',
    'SETTLE': 'annotation.start_project_settlement',
    'CLOSE': 'annotation.close_project',
}

class DeliveryActionResult(Schema):
    project_id: int
    project_status: str
    project_version: int
    lifecycle_actions: list[str]
```

`lifecycle_actions` 从原状态候选中筛选当前精确授权；服务先在锁内检查对应权限，再执行原字段/金额/验收条件。不通过 action list 为空把无权误报 409；无权403、业务态冲突409/422，信息不泄露金额。推进成功后返回上述结果，不调用完整财务汇总作为操作返回前提；`delivery_api.py` 的 POST 200 改为 DeliveryActionResult，GET 仍用 ProjectSettlementSummary。

原 `project_progress` 的 acceptance_summary 以 view_acceptance 判断，财务金额/status以 view_settlement_summary 判断。`finance_project_filter` 改为精确汇总范围，acceptance_pending 等验收过滤同样用验收范围；筛选不可拿未授权数据影响可观察 count。overview 和 projects 两个查询入口同样修改。

项目历史中的 `settlement.*` 操作按 `record_type` 识别 invoice/receipt/allocation 并以对应读取判断；缺少可信类型时 fail closed，必要时追加审计投影中的非敏感记录类型，不修改历史记录。最终验收退回的项目状态可在项目历史看到状态变化，但验收材料/原因快照只能经验收历史读取；财务单据凭证不能混入项目历史。保留原申请快照按申请查看权裁剪、trial/project history权限边界。

capabilities 的 69 项 functional intersections 使用 task 1 依赖，接受 all read/self write，拒绝依赖互不相交；对象 flags 仍检查 actual PM。只可在单请求内复用范围映射，不引入跨请求授权缓存或 N×用户扫描。生命周期6项标记 integrated。

- [ ] **Step 4: GREEN、原阶段和过滤回归。** `uv run pytest tests/test_granular_project_delivery.py tests/test_granular_settlement_projections.py tests/test_project_delivery.py tests/test_project_status.py tests/test_granular_project_operations.py -o addopts='' -q`；Ruff/check；生成/检查契约；提交 `feat: authorize project lifecycle and protect settlement projections`。

## Task 5: 完整 69 项的等价转换、来源归档和升级安全

**Files:** Create `tests/test_permission_conversion_settlement.py`；modify `iam/use_cases/permission_conversion.py`、`authorization.py`、`project_authorization.py`、`project_roles.py`、必要 `permission_catalog.py`；extend `tests/test_permission_conversion.py`、`test_authorization_mixed_role.py`、`test_granular_authorization.py`；update `docs/runbooks/granular-permission-cutover.md`。

**Interfaces:** Consumes 69项目录、共同依赖、原 `preview_permission_conversion(actor)`、`apply_permission_conversion(actor, preview_token=..., reason=...)`；produces 相同签名/返回格式，含26项来源映射与比较及显式阻塞原因，不新增公开无保护应用入口。

- [ ] **Step 1: 写转换实际行为 RED。** 实际 LEGACY 普通 PM 的项目 view/change 可转换为验收本人动作和3普通阶段，不能取得审核/客户确认/3管理阶段或任何财务动作；有实际管理组合才能转换管理动作。有三项旧财务的人员转成4财务读/2发票写/4回款写，但 PMO 无旧财务不得取得新财务。真实 old Django Group 和 RoleProfile 来源分别覆盖，不使用 superuser 代替普通主体。

最小映射断言代码（源 helper `mapped_operations` 是内部单元测试，不作为跨模块业务调用）：

```python
def test_legacy_financial_view_maps_reads_not_writes():
    from modules.iam.use_cases.permission_conversion import mapped_operations
    assert set(mapped_operations('annotation.view_settlement', 'self', 'allow')) == {
        ('annotation.view_settlement_summary', 'self'),
        ('annotation.view_settlement_invoice', 'self'),
        ('annotation.view_settlement_receipt', 'self'),
        ('annotation.view_settlement_receivable', 'self'),
    }
```

数据库回归以既有测试的 valid-person/legacy grants/admin 夹具模式构造；记录预览前角色/绑定/身份/业务hash，preview不改变，apply后保存旧来源且新服务决策等价。旧管理资格不是立项策略角色：一个合法旧验收管理人员没有立项policy role仍保留原验收能力，原立项审核能力不能因此获得。

- [ ] **Step 2: 跑 RED。** `uv run pytest tests/test_permission_conversion_settlement.py -o addopts='' -q`。包括不表达交集的不同期限来源、manage或财务明确禁止、未关联旧合法用户、拟生效新授权、目录变化、source变更、超期/不同操作者签名。

- [ ] **Step 3: 实现有限映射及完整旧/新 domain projection。**

```python
# Extensions to existing tuples, not replacing original operations:
NEW_VIEW_ACTIONS = ('annotation.view_acceptance', 'annotation.view_acceptance_history')
NEW_CHANGE_ACTIONS = (
    'annotation.create_acceptance', 'annotation.edit_acceptance',
    'annotation.submit_acceptance', 'annotation.void_acceptance',
    'annotation.start_project_execution', 'annotation.request_final_acceptance',
    'annotation.reopen_project_execution',
)
NEW_MANAGER_ACTIONS = (
    'annotation.approve_acceptance', 'annotation.return_acceptance',
    'annotation.confirm_acceptance', 'annotation.return_customer_acceptance',
    'annotation.establish_project', 'annotation.start_project_settlement',
    'annotation.close_project',
)
FINANCIAL_MAPPINGS = {
    'annotation.view_settlement': (
        'annotation.view_settlement_summary', 'annotation.view_settlement_invoice',
        'annotation.view_settlement_receipt', 'annotation.view_settlement_receivable'),
    'annotation.manage_settlement': (
        'annotation.create_settlement_invoice', 'annotation.reverse_settlement_invoice'),
    'annotation.record_receipt': (
        'annotation.create_settlement_receipt', 'annotation.allocate_settlement_receipt',
        'annotation.reverse_settlement_receipt', 'annotation.reverse_settlement_allocation'),
}
```

VIEW_ACTIONS/CHANGE_ACTIONS/MANAGE_ACTIONS 追加相应项；CHANGE_DEPENDENT 追加新管理项用于旧 change 禁止传播。PROJECT_CODES 纳入旧 finance3；财务 scope 用旧 runtime 的 self/all实际集合，不因字典/tuple位置猜测。候选保持binding目标、范围、期限、allow/deny原来源；不认识/不表达的scope、条件性禁止和动态来源组合明确阻塞。

`compare_candidates` 旧 projection 用真实 `project_permission_scope` 计算 view/change/manage/finance，应用旧部门资格只在原立项业务，不加到验收；新 projection 以 shared read dependencies 交集计算69项。比较self/other的未来对象，不只枚举当前项目；有效期边界分别测试。不得通过复制 before 到 after 或关闭比较躲过不等价。

归档源集合覆盖旧finance3；保持未转换 customer/IAM/audit 的 liveGroup正常运作。catalog/deprecated输入守卫包含旧finance3：保留混合角色已有集合，不得通过edit增加/删除旧权限；不激活pending或已归档source。replay同token只能返回原批次，不重新materialize。所有69项此时 integrated，但就绪必须读实际 owning-module接入集合，不只检查总数。

预览apply保留结构锁、PG配置表锁、actor绑定300秒、目录fingerprint、revision、时段变化、身份/任职/旧Group变化拒绝，以及原子audit/rollback。只更新canonical cutover runbook的69项及财务阻塞/回退边界，不创建第二份冲突runbook。

- [ ] **Step 4: GREEN 全部转换与 IAM 安全回归。** `uv run pytest tests/test_permission_conversion_settlement.py tests/test_permission_conversion.py tests/test_granular_authorization.py tests/test_authorization_mixed_role.py tests/test_authorization_concurrency.py tests/test_pm_scope_repair.py -o addopts='' -q`；原场景不得因目录变多跳过；Ruff/check/drift；提交 `feat: preserve settlement abilities in explicit permission conversion`。

## Task 6: 生成契约、逐动作前端与撤权 UI

**Files:** Modify `contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts`（只生成）；`apps/web-admin/src/features/projects/{api.ts,permissions.ts,BusinessPages.tsx,ProjectDetail.tsx,ProjectLifecycle.tsx,ProjectHistory.tsx,ProjectHistoryPanel.tsx}`；`features/settlement/{api.ts,AcceptancePage.tsx,AcceptanceActions.tsx,ProjectAcceptances.tsx,ProjectSettlement.tsx,ProjectFinance.tsx,FinanceLedgers.tsx,FinanceEditor.tsx,SourceSelect.tsx,ProjectSelect.tsx}`；`features/permissions/{PermissionGroups.tsx,permissionCatalog.ts,PermissionEditor.tsx,PermissionManagementPage.tsx}`；`app/{navigation.tsx,AppRoutes.tsx}`；`src/test/fixtures.ts`；对应现有测试及 create `features/settlement/GranularSettlement.test.tsx`。

**Interfaces:** Consumes generated DTOs task2—4、`permissions.operations`；ProjectLifecycle props改为 `{projectId, projectVersion, actions: readonly Command[], onChanged, onDenied}` 不再自行GET财务汇总；settlementApi最小选项方法走新GET路径；保留生成ApiError401/403处理及源useResource防循环。

- [ ] **Step 1: 先生成真实契约、写前端 RED。**

```powershell
pnpm api-client:generate
pnpm contracts:check
```

单测通过真实生成client方法mock返回最小flag而不是mock最终权限计算；新增以下场景：return-only看不到通过，customer-return-only看不到客户通过，无history不渲染revisions，receipt-create-only无分配输入、无冲销，summary-only无台账请求，ledger-only无汇总请求且仍可合法显示，生命周期无需旧edit/readfinance。

```tsx
it('starts execution without loading settlement summary', async () => {
  render(<AppProviders><ProjectLifecycle projectId={7} projectVersion={1}
    actions={['START']} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '开始执行' }));
  fireEvent.change(screen.getByLabelText('操作说明'), { target: { value: '开始交付' } });
  post.mockResolvedValue({ data: { project_id: 7, project_status: 'OPERATING',
    project_version: 2, lifecycle_actions: [] }, response: new Response() });
  fireEvent.click(screen.getByRole('button', { name: /^确\s*定$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    '/api/v1/annotation-projects/projects/{project_id}/delivery-action',
    expect.objectContaining({ body: expect.objectContaining({ action: 'START', version: 1 }) })
  ));
  expect(get).not.toHaveBeenCalled();
});
```

该测试在 `ProjectLifecycle.test.tsx` 使用已有 vi.hoisted get/post mock、AppProviders及TestingLibrary imports。原“summary版本”断言改成等价的“传入当前项目版本”断言并保留证据必填/阶段边界测试，不能因删除GET而删除业务约束。权限分类回归覆盖搜索只改变可见codes、保留existing self、新旧混合role准确旧集、旧项禁选和MODE状态。打开操作确认后rerender撤权，提交不能发送POST；模拟API403后父页、抽屉、确认状态清除且不触发无穷重挂。使用当前Vitest/TestingLibrary选项，不抄Playwright的 `exact`。

- [ ] **Step 2: 跑 RED。** `pnpm --filter @mmos/web-admin test src/features/settlement/GranularSettlement.test.tsx src/features/projects/ProjectLifecycle.test.tsx src/features/permissions/PermissionManagementPage.test.tsx`；记录真正功能失败，TS/夹具错先修正确测试。

- [ ] **Step 3: 实现各入口的精确控制。** project详情给lifecycle传当前版本/actions，不以can_edit包装；删除lifecycle财务GET。验收按钮精确到四种review/confirm选项，通用can_review仅保留兼容展示，不作写入选择。新建无view不自动开drawer；history缺权不显示。

finance tabs由对象的4读flags决定，无summary仍可invoice/receipt/receivable；所有tab GET按需，无资格不发请求。FinanceEditor登记/分配/三个冲销选项分别消费serverflags，receipt-create无allocate时省略整个分配输入。SourceSelect用最小invoice-options/allocation-options，不再调用完整验收/应收列表。ProjectSelect候选仍取项目查看，具体目标动作由后端校验，不能靠options状态放行。

capabilities/deep-link按操作分组，旧big switches只进入LEGACY明确adapter。保留main overview/acceptances/finance/history布局和routes、source独立basics/progress/history保护。目录分组保留main分类搜索/批选与scope，说明catalog integrated与环境mode的区别。刷新/401/403行为仍走既有shared client/hooks，不另建缓存身份。

- [ ] **Step 4: GREEN 与完整前端门禁。** 独立运行 `pnpm verify:frontend`；`pnpm contracts:check`；所有既有fixture补齐精确默认false flags而非全true；API生成不得有手改diff。提交 `feat: expose independently authorized settlement and lifecycle actions`，只包含本任务文件与必要生成代码。

## Task 7: 双模式真实浏览器、完整验证和证据

**Files:** Modify `tests/e2e/run-project-e2e.py`、`playwright.project.config.ts`、`project-settings/project_e2e_settings.py`、`test_runner_safety.py`、`project-specs/staged-settlement.spec.ts`；create `project-specs/granular-settlement.spec.ts`、`docs/runbooks/granular-settlement-integration-verification.md`；update `docs/runbooks/{staged-acceptance-settlement.md,granular-permission-cutover.md,granular-permission-verification.md,permission-management-v1.md,project-management-v1.md}` 的真实现状。

**Interfaces:** Consumes public signedconversion、UI配置preview/save、generatedclients；runner保留 `main(mode, arguments)` 和 `run_modes(arguments)`；fixtures JSON新增 `financial_operator` 身份（普通人员，明确财务授权）、合成场景project IDs，与既有 `admin`/`permission_admin`/`pm1`/`pm2`/`pmo` 角色键共存。身份仅存忽略且受保护临时目录，不提交或打印Session。

- [ ] **Step 1: 写浏览器 RED 和安全守卫。** 保留source LEGACY project-workflow、GRANULAR pmo-todos/permission-management/granular-permissions全部原用例；main staged-settlement原断言在两种模式均执行，不按mode skip。其旧任意PM创建与普通新权限项目创建在测试setup分支采用各自合法路径，但共享验收/财务/生命周期断言不得删。

新增ordinary financial_operator和PMO无自动财务权场景。管理员通过权限页创建role/绑定、recipient录入合法未分配回款、管理员撤回登记权、recipient刷新按钮消失、直接POST403。精确浏览器API断言：

```ts
const csrf = (await recipient.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!;
const response = await recipient.request.post('/api/v1/annotation-projects/settlement/receipts', {
  headers: { 'X-CSRFToken': csrf.value },
  data: { project_id: projectId, reference: `revoked-${suffix}`, amount: '10.00',
    received_on: today, evidence_url: 'https://example.com/test-proof',
    idempotency_key: `revoked-${suffix}`, allocations: [] },
});
expect(response.status()).toBe(403);
```

recipient/projectId/today/suffix从本用例建立的合成身份/项目与本地日期取得；最初有权成功及撤权配置必须经实际页面及API响应完成，不用合成授权mock。浏览器再覆盖return-only审核/客户退回、独立生命周期、无summary合法ledger、最小选项、PM404/PMO200、撤销history以及加载中的确认撤权。等待真实写响应、状态变化和loaded heading再断言；源凭证trace/video禁用规则保留。

- [ ] **Step 2: 跑 RED。** `pnpm test:e2e:project -- granular-settlement.spec.ts` 由runner两种模式各建随机库；如果新fixture/来源未接入，记录真实失败并修fixture，不使用真实账号或直接把mode写进生产库。

- [ ] **Step 3: 修runner选择与合法引导。** seed在LEGACY配置明确old finance grant给独立金融人员，在GRANULAR调用已验证public preview/apply；普通PM/PMO不因初始化Group获得新finance。ProjectE2E动态ports、proxy/origin/CSRF/callback必须保持一致，reuseExistingServer=false；main staged-settlement 的 write helper 目前硬编码 Origin 4175，改为由 runner 所给 `PROJECT_E2E_FRONTEND_PORT` 组成的 `http://127.0.0.1:<port>`，不能放宽 CSRF 检查。保留 runner/config 对外部 `E2E_BASE_URL` 的拒绝，不使用该变量绕过 local-only 防护。两mode并入staged-settlement.spec.ts的默认testMatch，原case继续全部运行。`main(mode, arguments)`安全测试调用保持签名，并覆盖禁部署、禁remote、拒已有DB及精确ownedcleanup。

- [ ] **Step 4: 完整门禁串行运行，记录真实精确结果。**

```powershell
# Backend cwd apps/erp-server, unique DB settings as above
uv run ruff check .
uv run ruff format --check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest -o addopts='' -q
# Repository root
pnpm api-client:generate
pnpm contracts:check
pnpm verify:frontend
pnpm test:e2e
pnpm test:e2e:project
./apps/erp-server/.venv/Scripts/python.exe -B tests/e2e/test_runner_safety.py
git diff --check
```

`check/drift`基库未建立时只能视为定义检查；两个真实E2E库完整migrate后必须check/drift无问题。业务库不建立/迁移。验证精确ownedDB已删除、session目录不存在、4175及用户已存在服务未被停止。pytest只使用hashedtestDB并让其自行清理；不glob删除任意test库。记录warning、运行提交、失败重跑原因，不抹掉source历史证据。

独立代码审阅覆盖69项权限的owning caller、本次26项逐一对应的读取依赖交集、RoleProfile/legacy禁绕过、受保护转换、迁移字节和测试coverage。任何审阅问题先修复并重跑受影响完整门禁，再进入main合并；不能只依赖“所有测试通过”声明。按当前适用review skill进行审阅；没有用户或skill授权不主动新建其他用户任务。

- [ ] **Step 5: 更新runbooks/evidence并提交。** evidence记录当前功能边界、完整结果、不推送/部署的限制及未解决残余，canonical cutover明确三种迁移起点和69项。只提交runner/tests/docs及验证修复文件，信息不得含Session、Token、完整财务正文。提交 `test: verify granular settlement integration in both modes`。

## Task 8: 验证后的本地 main 合并与交付

**Files:** Git引用/已有隔离checkout；不修改主工作区任何报价文件。若无新代码变更不新建业务文件。

**Interfaces:** Consumes任务7全部完整门禁和审阅结果、精确integration HEAD、起始main SHA；produces local main包含source和main两个基线，用户主工作区仍quotation-acceptance，报告最终SHA及验证边界。

- [ ] **Step 1: 保存引用并确认没有并发改动。**

```powershell
git status --short
git rev-parse HEAD main
git merge-base --is-ancestor 6e8a4c37c5e69bc907ac84b32dc9e82427d2acfe HEAD
git merge-base --is-ancestor ce2a27be7ad5f5f40d1cb459b9f68f08269643f3 HEAD
git -C 'D:/project/Intelligent Business Analysis Platform' branch --show-current
git -C 'D:/project/Intelligent Business Analysis Platform' status --short
```

若main新增提交，先在integration合并新增main、审阅差异并重跑完整门禁，不能force main回旧SHA。未提交报价路径对比只能报告本次未改；其他并发任务新文件不能擅自删除。

- [ ] **Step 2: 仅在干净隔离checkout完成安全本地合并。** 优先fast-forward保留已经验证的确切树：

```powershell
git switch main
git merge --ff-only codex/granular-settlement-integration
git rev-parse HEAD
git status --short
```

不在dirty主工作区switch/stash，不push，不迁移业务库；若ff-only失败停止审查原因，不改用force或hard reset。

- [ ] **Step 3: 再验证实际main与集成测试树一致。** `git diff --exit-code main codex/granular-settlement-integration` 应exit0；在隔离main按任务7完整后端/前端/契约/双模式浏览器/safety门禁再执行，确认真实HEAD而不是历史分支结果。无必要不做新运行时修复；如需修复仍按TDD、提交、审阅与完整重跑。

- [ ] **Step 4: 交付并谨慎清理。** 报告main SHA、准确通过数量、已知warnings、实际main所在绝对目录、未推送/未业务迁移；原报价checkout保持原分支/改动。保留有用source/integration复查资料；删除工作区/分支仅按finishing skill验证归属及回收条件，不能强制删除含报告/用户内容的路径，更不能换工具绕过先前临时目录删除政策阻止。清理受阻时保留并如实告知。新经验有证据时写shared knowledge，避免把规划或测试预测记成已实现事实。

## 自检与验收覆盖

| 规格验收项 | 计划责任 |
| --- | --- |
| 1：26动作与deny/scope独立 | 1—4，5，7 |
| 2：PM本人/PMO全量、非自动财务 | 3、5—7 |
| 3：验收精确选择及历史 | 2、4、6、7 |
| 4：最终批次退回原联动 | 2、4、7 |
| 5：四财务读和最小选项 | 3、4、6、7 |
| 6：嵌套分配原子拒绝 | 3、6、7 |
| 7：冲销与财务不变量 | 3、7 |
| 8：六生命周期与最小反馈 | 4、6、7 |
| 9：即时撤权/到期/调岗 | 2—7 |
| 10：动态等价转换及预览安全 | 5、7 |
| 11：迁移3起点/ID/无自动授予 | 1、5、7 |
| 12：完整回归和真实业务浏览器 | 7、8 |

本计划所有任务都有明确文件、输入输出、RED/GREEN命令和回归边界；非运行时Git整合/交付步骤以实际引用和完整门禁验证，不伪造功能RED。目录注册和实际业务接入按阶段区分；任务1—4的未完成发布状态不能提前合并main或切换环境。文档阶段未执行任何上述代码或测试。
