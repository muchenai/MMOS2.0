# MMOS 组织、人员任职与飞书同步开发计划

**最新保存状态（2026-10-12）：** 第 17～23 节积累的组织同步改动按五个功能批次保存为本地提交，清单与剩余事项见升级说明第 24 节。尚未推送、合并、升级原库或部署 4175。下方执行日志里的“未提交”保留对应批次当时事实，当前状态以第 24 节为准；保存代码不等于 P2/P3 已整体完成。

> **给执行智能体：** 按任务使用 `executing-plans`；用户明确选择并行代理后才使用 `subagent-driven-development`。每项完成测试及评审后再进入下一项，使用下方勾选框记录进展。

**目标：** 在现有项目上交付单公司职位、可靠任职与历史、部门/人员范围权限、统一飞书同步中心、人事审批同步和受控回写，不盲合旧分支。

**2026-10-10 范围确认：** 全部部门与职位属一家企业，不建设多租户。公司主数据只是固定企业归属，不提供公司切换、多公司范围或跨公司业务。公司正式名称已确认：重庆沐晨人工智能科技有限公司。P0 已完成只读工具和本地盘点；发现历史迁移记录不一致，原库升级及 P1 尚未放行。实施代码位于隔离工作树 `codex/organization-sync-integration`，未影响 4175 服务。

**2026-10-12 执行进展：** P0/P1 累计代码本地提交 `dc15e45`；P2 读取首子批提交 `30452bf`，HR 局部写子批提交 `f9fab0d`，均未推送或合并。组织局部维护见升级说明第 17 节，同步授权基础见第 18 节，结构化模型/迁移及状态门槛见第 19 节。第 20 节交付批次/明细范围查询、三类稳定映射维护及旧 JSON 写入口封闭；第 21 节交付结构化只读预览；第 22 节交付逐项人工决策、审阅字段投影和只读确认准备检查。上述后续子批均未提交。view_sync/manage_mapping/preview_sync 三项已接入，其余五项仍 pending；真正导入确认、业务写 Worker、账号开通新链路及前端同步中心未交付，P2/P3 整体不标完成。原库未升级、真实公司和人员 ID 未回填；代码测试通过不是原库发布放行。

**架构：** React 管理端 + Django 模块化单体，复用现有模块与数据库。ERP 拥有业务主数据，飞书通过 `integration` 进入公开业务服务，所有外部写都具有确认、幂等、有限重试和审计。

**领域前置进展（2026-10-12）：** 本次新增 HR 单人导入服务及命令回执，见升级说明第 23 节。真实导入确认、Worker 与权威切换仍未实现；本次只是补齐 Worker 所需的 HR 原子写边界，不能将前述“下一批确认/Worker”自动标完成。原库、4175 和其他工作树均不改变，本次未提交或发布。

**技术栈：** React 19、TypeScript、Vite、Ant Design；Python 3.13、Django 5.2 LTS、Django Ninja、Django ORM；PostgreSQL 18、Redis、Celery；Session/CSRF、TOS、Docker Compose、Nginx；Pytest、Vitest、Playwright。

**设计依据：** [组织、人员任职与飞书同步重构设计](../specs/2026-10-10-organization-personnel-sync-design.md)。执行时必须先读该设计与仓库 `AGENTS.md`。

## 全局约束

- Node.js 22.22.2、pnpm 10.27.0；不主动升级依赖或改变技术栈。
- 运行时模块仍为 `iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`、`assistant`。
- 跨模块写操作只调用目标模块 `services.py`；接口层只做路由和 DTO。
- 新增 Django Migration，不修改已应用 Migration，不清库、不删表重建、不重绑用户。
- 不保留旧同步方案的接口兼容层、第二个导入入口或双重权限规则。
- 外部副作用在事务提交后投递 Celery；失败有限重试、可查询、可人工重试，不回滚已成功的 ERP 事务。
- 页面沿用当前统一组件、配色及搜索选择器；不增加手动刷新业务按钮。
- 每批后端运行 Ruff、Pytest、Django check、迁移漂移检查；前端运行 lint、typecheck、Vitest；契约改变生成客户端。
- 实际飞书权限、验签、通讯录可见范围与数据回写必须单独真实验证，mock 测试不能代替。
- 按勾选框记录实际进度；未勾选不代表失败，只代表未交付。P0 技术交付不代表已备份、已恢复或已升级原库，不启用审批入口。

---

## 1. 本次计划覆盖什么

这是针对剩余组织同步分支的替代开发方案，不是重新开发整个 ERP。项目登记、试标、报价、验收、开票等当前能力作为回归对象，只有关联人员职位查询发生必要调整。

| 阶段 | 交付 | 对真实飞书的依赖 | 放行条件 |
| --- | --- | --- | --- |
| P0 | 数据盘点、ID 归属清单、升级演练方案 | 无 | 明确现存数据和权限模式，无猜测归属 |
| P1 | 公司/部门/公司职位 + 任职统一服务与 UI | 无 | 数据约束、并发、历史、投影一致 |
| P2 | 单公司内部数据范围与独立同步权限 | 无 | 列表/对象/下拉/写操作均不越权 |
| P3 | 单一同步中心，首次导入和后续差异 | 只读通讯录验证 | 授权范围完整、人工确认、身份不被覆盖 |
| P4 | 转正/调岗/调部门/离职审批安全闭环 | 订阅、回调、详情读取 | 验签安全和真实测试审批通过；入职另补定义 |
| P5 | ERP→飞书受控回写 | 指定字段写权限 | 预览一致、幂等、失败重试及审计可追溯 |
| P6 | 机器人辅助、集成验收与正式切换 | 机器人及卡片能力 | 真实用户授权与全量回归通过 |

实施顺序：P0 → P1 → P2 → P3 → P4 → P5 → P6。先交付本地组织任职闭环，再逐步开外部能力，不把真实回写作为第一批。

一个开发人员串行实施，一批一个可评审提交；提交/推送/合并需用户授权。排期在 P0 后按实际异常量评估，不给未经盘点的固定工期承诺。

## 2. 现状清单与文件职责

### 2.1 已存在、部分存在和新增

| 能力 | 标记 | 依据/缺口 |
| --- | --- | --- |
| 组织与职位 CRUD、粒度操作权限 | 已存在 | `organization/api.py/services.py`；职位目前属部门 |
| 任职调整与当前主任职唯一约束 | 已存在 | `hr/use_cases/assignment.py`、`hr/models/people.py` |
| 当前任职投影与人员维护页面 | 已存在 | `Person`、`MasterDataPage.tsx`、`AssignmentButton.tsx` |
| 单公司职位库/任职归属 | 本次新增 | 职位尚未与部门解耦；公司名称已确认，归属字段和回填待实施 |
| 通讯录预览、确认与账号开通 | 部分存在 | 现有 `directory_review.py`；需解耦账号权限、结构化明细 |
| 审批字段映射与分发 | 部分存在 | 已有解析/HR 用例，但任务未实现详情闭环，回调仍 503 |
| 外部写预览、逐项执行与机器人 | 本次新增 | 不把旧分支源码视为主线已实现 |
| 真实公司、映射、凭证、应用权限 | 部分确认 | 公司名称和单公司范围已确认；公司 ID、映射、凭证及应用权限仍需核对，不读取或输出密钥 |

### 2.2 目录规划

以下是规划的文件组织，不要求在第一批预先建空文件；哪个任务需要哪个文件，就在该任务创建。

```text
apps/erp-server/src/modules/
├── organization/
│   ├── models.py                      # 复用：公司、部门、职位与组织映射
│   ├── types.py                       # 新增：组织公开命令和只读结果
│   ├── services.py                    # 复用：公开入口，复杂实现迁入 use_cases
│   ├── use_cases/
│   │   ├── structure.py               # 公司/部门维护、层级和启停保护
│   │   ├── positions.py               # 公司职位维护
│   │   └── mappings.py                # 外部组织/职位映射
│   └── management/commands/
│       ├── audit_organization_model.py # 只读盘点
│       └── apply_company_mapping.py    # 显式 ID 清单回填
├── hr/
│   ├── models/people.py               # 复用人员与任职
│   ├── models/lifecycle.py            # 复用异动与生命周期历史
│   ├── types.py                       # 新增人员异动公开命令
│   └── use_cases/
│       ├── assignment.py              # 原任职唯一写入口
│       ├── assignment_preview.py      # 任职/授权影响预览
│       └── personnel_changes.py       # 审批异动、生效和补偿待办
├── iam/
│   ├── models/authorization.py        # 扩展独立同步权限/集成主体约束
│   ├── types.py                       # 新增结构化范围结果
│   └── use_cases/
│       ├── organization_scope.py      # 公司 allow/deny 与受保护授权校验
│       └── integration_authorization.py # 受限集成主体，不伪装管理员
├── integration/
│   ├── models/sync.py                 # 扩展现有批次/失败，增加明细
│   ├── models/feishu.py               # 租户、配置、非登录人员映射
│   ├── types.py                       # 同步公开命令/结果
│   ├── dto/directory_review.py        # 复用批次 DTO，去除核心 JSON 依赖
│   ├── dto/writeback.py               # 新增回写 DTO
│   ├── feishu/
│   │   ├── contact_client.py          # 复用读取，修正完整性校验
│   │   ├── event_verifier.py          # 验签/解密/重放防护
│   │   ├── approval_client.py         # 读取当前审批实例
│   │   ├── writeback_client.py        # 白名单外部写
│   │   └── bot_client.py              # 最后接入消息/卡片
│   └── use_cases/
│       ├── directory_snapshot.py      # 完整快照读取与状态
│       ├── directory_preview.py       # 差异分类与预览哈希
│       ├── directory_resolution.py    # 人工逐项映射
│       ├── directory_confirmation.py  # 调公开业务服务确认
│       ├── directory_queries.py       # 范围约束查询
│       ├── approval_processing.py     # 审批详情→受控 HR 异动
│       ├── writeback_preview.py       # ERP→外部字段预览
│       ├── writeback_execution.py     # 租约、重试、对账
│       └── organization_bot.py        # 真实用户上下文确认
└── audit/services.py                  # 复用：动作白名单及脱敏
```

`services.py` 只显式导出公共入口，不导出执行器内部帮助函数。`api.py` 不堆业务校验；前端新同步模块放 `features/organization-sync/`，不是继续增加 `BusinessPages.tsx`。

## 3. 公开接口与 DTO 契约

以下是目标接口，不是当前已存在的方法。公共 Python 类型以不可变 dataclass 或 StrictSchema 定义；日期为 `date`，内部 ID 为正整数，版本为非负整数，外部标识是字符串。所有返回结果只含授权可见字段。

### 3.1 组织与权限

```python
# organization/types.py
@dataclass(frozen=True)
class CompanyCommand:
    name: str
    status: str
    expected_version: int | None = None

@dataclass(frozen=True)
class DepartmentCommand:
    name: str
    company_id: int
    parent_id: int
    status: str
    expected_version: int | None = None

@dataclass(frozen=True)
class PositionCommand:
    name: str
    company_id: int
    status: str
    expected_version: int | None = None

# IAM 复用部门/人员范围和操作权限；不引入 CompanyAccess 多公司集合。
```

目标公开服务：

```python
# organization/services.py，User 指 Django 当前用户类型
save_company(actor: User, command: CompanyCommand, company_id: int | None = None) -> Organization
save_department(actor: User, command: DepartmentCommand, department_id: int | None = None) -> Organization
save_position(actor: User, command: PositionCommand, position_id: int | None = None) -> Position
bind_feishu_department(actor: User, *, app_id: str, tenant_key: str,
                       external_id: str, organization_id: int,
                       expected_version: int | None) -> FeishuDepartmentMapping
bind_feishu_position(actor: User, *, app_id: str, tenant_key: str,
                     external_value: str, external_value_type: str,
                     position_id: int, expected_version: int | None) -> FeishuPositionMapping
# iam/services.py
# 复用现有 require_business_permission，领域服务同时限制部门/人员数据范围。
require_integration_operation(*, principal_user_id: int, app_id: str,
                              tenant_key: str,
                              company_id: int, operation: str,
                              expected_version: int) -> User
```

公司、部门、职位 DTO 均返回 version；职位入参由 organization_id 改为 company_id，同时更新所有仓库调用者，不增加旧字段兼容分支。目录导入的受限集成调用也只能使用公开服务，并由 IAM 校验其独立主体授权。

### 3.2 任职与异动

```python
# hr/types.py
@dataclass(frozen=True)
class AssignmentCommand:
    company_id: int
    department_id: int
    position_id: int | None
    manager_id: int | None
    expected_version: int
    idempotency_key: str
    reason: str

@dataclass(frozen=True)
class PersonnelChangeCommand:
    person_id: int
    change_type: str
    effective_date: date
    expected_version: int
    idempotency_key: str
    company_id: int | None
    department_id: int | None
    position_id: int | None
    manager_id: int | None
    reason: str

@dataclass(frozen=True)
class IntegrationChangeContext:
    principal_user_id: int
    app_id: str
    tenant_key: str
    inbox_id: int
    approval_code: str
    instance_code: str
    verified_payload_digest: str
```

```python
# hr/services.py
preview_assignment(actor: User, person_id: int, command: AssignmentCommand) -> dict
change_primary_assignment(actor: User, person_id: int, command: AssignmentCommand) -> EmploymentAssignment
apply_verified_personnel_change(context: IntegrationChangeContext,
                                command: PersonnelChangeCommand) -> PersonnelChange
apply_due_personnel_changes(*, limit: int = 100) -> dict[str, int]
```

`dict` 结果在路由边界定义完整 DTO，不暴露未声明结构；异动类型只允许当前已验证的入/转/调/离类型，不接受任意模型写入。`IntegrationChangeContext` 不允许由匿名 HTTP 直接构造：HR 执行前调用 IAM 的 `require_integration_operation` 检查配置主体、源/目标公司和操作，再只读核对 Inbox 的 app/tenant/instance/verified_at/hash；受保护服务上下文不能仅凭 `verified=True` 放行。

### 3.3 同步

```python
# integration/services.py
# 已实现：payload 由 StrictSchema 约束，决策及准备请求绑定版本/摘要。
request_directory_preview(actor: User, payload: dict) -> IntegrationSyncBatch
read_directory_preview(batch_id: int) -> None
resolve_directory_sync_item(actor: User, batch_id: int, item_id: int, payload: dict) -> dict
preflight_directory_import(actor: User, batch_id: int, payload: dict) -> dict
directory_batch(actor: User, batch_id: int) -> dict
# 下列为后续接口目标，不代表已实现；confirm/accounts 当前仍是退役 503。
confirm_directory_batch(actor: User, batch_id: int, *, expected_version: int,
                        preview_digest: str, idempotency_key: str) -> IntegrationSyncBatch
confirm_directory_accounts(actor: User, batch_id: int, *, expected_version: int,
                           preview_digest: str) -> IntegrationSyncBatch
preview_organization_writeback(actor: User, *, config_id: int,
                              company_id: int) -> IntegrationSyncBatch
confirm_organization_writeback(actor: User, batch_id: int, *, expected_version: int,
                               preview_digest: str, idempotency_key: str) -> IntegrationSyncBatch
execute_organization_writeback_item(item_id: int) -> IntegrationSyncItem
retry_organization_sync_item(actor: User, item_id: int, *, expected_version: int) -> IntegrationSyncItem
ingest_verified_personnel_event(envelope: VerifiedFeishuEnvelope) -> IntegrationInboxEvent
process_personnel_approval_event(inbox_id: int) -> IntegrationInboxEvent
```

`VerifiedFeishuEnvelope` 在 `integration/types.py` 定义 app_id、tenant_key、event_id、event_type、instance_code、occurred_at、payload_digest、verified_at 和脱敏后的规范化 payload；只能由 `event_verifier.py` 产生。原始载荷单独受控保存，普通列表不返回。

## 4. 分批执行任务

以下命令在仓库根目录运行，除明确写“后端目录”的代码块。拟新增文件用“新增”标记；实际迁移序号在开发开始时再核对迁移图，不能覆盖新出现的同号文件。

### P0 / 任务 1：只读盘点与安全基线

**文件：** 新增 `apps/erp-server/src/modules/organization/management/commands/audit_organization_model.py`、`apps/erp-server/src/modules/organization/tests/test_model_inventory.py`；新增 `docs/runbooks/organization-personnel-upgrade.md`。

**产出：** 命令 `audit_organization_model --output <路径>`，只读输出计数及稳定 ID，不输出秘密/完整人员敏感字段。报告公司节点、无公司部门/职位、部门环、任职投影冲突、无任职人员、重复职位名称、授权依赖、映射和迁移状态。报告实际启用的 LEGACY/GRANULAR 模式，不默默切换。

- [x] 读取 Git 状态、迁移图、现有工作树和现用服务；保留无关暂存与草稿，不直接在运行服务目录试合并旧分支。
- [x] 为只读命令写测试，再运行确认失败（缺失命令导致失败，之后实现）：

```python
@pytest.mark.django_db(transaction=True)
def test_inventory_does_not_create_company(tmp_path):
    department = Organization.objects.create(
        organization_code="D-INV", organization_name="待确认部门"
    )
    output = tmp_path / "inventory.json"
    call_command("audit_organization_model", output=str(output))
    assert Organization.objects.count() == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert department.pk in report["departments_without_company"]
```

- [x] 实现盘点查询/命令；独立 PostgreSQL 只读一致快照，不从根节点名称猜公司、创建补丁记录或更改人员状态。
- [x] 运行盘点测试及组织/任职/权限/模型归属/服务边界相关回归，参见 P0 操作说明。
- [x] 本地只读报告已生成于 `scratch/organization-upgrade/inventory-20261010-p0-verified-columns.json`；旧组织迁移未应用；权限模式 LEGACY。报告没有放行升级。
- [x] 用户确认全部部门、职位属于唯一公司：重庆沐晨人工智能科技有限公司。
- [ ] 运行盘点命令，报告放忽略目录 `scratch/organization-upgrade/`，获得管理员确认的内部 ID→公司 ID 清单；检查本地是否实际应用过旧分支迁移。发现旧迁移记录先停止自动升级，制定专门 state/数据调整，不能 fake 一笔带过。
- [x] 备份/恢复演练步骤写进 `docs/runbooks/organization-personnel-upgrade.md`；仅步骤，未备份/恢复，不宣称已确认备份快照。
- [x] 在专用恢复库执行备份恢复及历史迁移图对齐演练，核对 ID、序列值、权限关联及业务关键字段。恢复并核对 124 张表，只新增归并迁移记录及其技术序列递增 1；原库未升级。证据见操作说明第 6 节。

**P0 发现的升级门槛：** 本地存在已应用、但代码缺失的 `annotation.0026_customer_number_sequence`；原表与当前客户编号表字段不同，不能仅改迁移名称。28 部门、58 职位、1321 人员、1309 任职；无公司节点、12 人无当前主任职、8 组同名职位。公司名称已确认；保留数据，先验证迁移对齐方案及完整 ID 映射，不执行 P1 原库升级。

**2026-10-10 演练进展：** 已从 Git `b87d14c` 原样恢复旧 `0026`，新增 `0046_reconcile_customer_sequence_history`（仅 state 归并，不删除/复制序列表）。旧支线、当前支线、两支并存和全新空库验证已通过；原库只读一致快照已在独立 55432 实例恢复、升级和全表校验通过，临时实例已清理。备份/报告保留在实施工作树忽略目录。显式公司归属清单、P1 字段迁移与回填、原库发布授权尚未完成，不将演练通过写成已上线。

**验收：** 数据异常可定位且零写入；无法确定归属的 ID 有显式处理清单。此时不能宣布可自动升级原库。

### P1 / 任务 2：公司、部门、公司职位的安全迁移

**修改：** `organization/models.py`、`hr/models/people.py`。**新增：** `organization/management/commands/apply_company_mapping.py`、`organization/tests/test_company_migrations.py`、`hr/tests/test_assignment_company_migrations.py`；新增迁移，不引入旧分支 `0002_company_positions_and_permission.py`。

**迁移序列：** organization `0004_company_position_expand` → hr `0013_assignment_company_expand`；公司维护权限使用 organization `0005_company_permissions`（仅模型权限元数据，不初始化公司或自动授权）。新增 `0006_position_department_nullable` 允许新公司职位不填写旧部门外键，保留历史列及关联。新增 hr `0014_assignment_command_receipts` 扩展既有异动表的任职幂等结果。回填完成后拟发布 organization `0007_company_position_constraints` → hr `0015_assignment_company_constraints`，最终编号以实际迁移图为准。扩展与约束是分批受控发布，扩展阶段字段暂可空是升级工具需要，不是双运行时模型。每次发布完整执行该版本迁移图，不在同一迁移图中间启动服务。

- [x] 写扩展迁移测试：保留 Position/Person/EmploymentAssignment ID、主键外键及 ContentType/Permission ID；不猜根部门为公司，不合并同名职位。约束阶段另行验证。
- [ ] 使用 MigrationExecutor 在测试库演练旧状态→扩展→显式回填→约束；测试引用 exact ID，回填缺项报错且不部分写入。
- [ ] 增加 `Organization.company/version`、`Position.company/version`、`Person.company/assignment_version`、`EmploymentAssignment.company/名称快照`。复用现有当前主任职唯一约束，增加有效日期合法性约束。
  - [x] nullable 字段和版本已实现；旧名称快照保留 NULL；主任职唯一约束保持不变。
  - [ ] 日期合法性及公司必填约束在回填后约束版本发布，本批不执行。
- [x] `apply_company_mapping` 先 dry-run，清单包含 department_id/position_id/person_id/assignment_id/company_id、盘点哈希与确认人；全量验证公司节点类型/范围/重复行，确认后事务回填。已经正确的值不得重复改写；历史未知归属保留待核实，不伪造名称或日期。仅在测试库实际回填，原库尚未初始化公司或回填。

```json
{
  "inventory_digest": "盘点文件的 SHA-256",
  "departments": [{"department_id": 12, "company_id": 3}],
  "positions": [{"position_id": 8, "company_id": 3}],
  "people": [{"person_id": 21, "company_id": 3}],
  "assignments": [{"assignment_id": 19, "company_id": 3}]
}
```

- [ ] 约束迁移只在所有强制字段均有可证据回填后发布；移除 `Position.organization`，保留表名/记录；历史同名职位不自动删除。新空库同样从完整迁移图建立结构。
- [ ] 运行迁移专项测试、Django check、makemigrations check；原库升级按第 7 节人工部署门槛，不在测试步骤自动 migrate 原库。

**验收：** 同公司职位可被多个部门任职使用；跨公司错误关联在服务和迁移报告拒绝；现有人员和项目关联 ID 无变化。

**P1 第一批进展：** 仅完成扩展字段、默认 dry-run 的全量显式 ID 回填工具、原子审计及专项测试；旧职位部门关系暂时保留，尚未切换运行时 API/任职服务。公司初始化、真实清单、约束版本和原库发布未完成，因此 Task 2 / P1 整体不能标完成。历史归并演练工具已限定至 `0046`，不把未来 DDL 混入结构不变校验。

### P1 / 任务 3：组织公开服务与公司职位 API

**修改：** `organization/services.py/api.py/schemas.py`、现有组织测试、全部 `save_position/save_organization` 调用者。**新增：** `organization/types.py`、`use_cases/structure.py/positions.py`、`tests/test_company_structure.py`。

**接口：** 实现第 3.1 节组织服务。新增 `/api/v1/organization/companies` GET/POST/PATCH；既有 departments 增加公司字段；positions 使用 company_id 查询/创建/编辑。选项接口只返回当前动作可用公司/部门/职位，不暴露完整通讯录。

- [x] 公司维护后端子批次：唯一公司创建、查询、PATCH 版本校验、稳定编码、启停依赖保护、原子业务审计及真实 PostgreSQL 并发测试；OpenAPI/Client 已生成。四项公司权限只支持粒度授权，不从旧组织维护权限自动扩展；转换器显式区分原 86 项转换覆盖与 4 项独立授权操作。
- [x] 部门与公司职位的命令服务基础：`DepartmentCommand` / `PositionCommand`，公开 `save_department` / `save_position`；公司根、归属、层级环、版本、独立权限、启停依赖及原子审计已验证。旧部门外键只保留历史数据，新公司职位可无部门关联；回填工具只接受已经明确公司归属的无部门职位，不猜测孤立职位归属。
- [x] 组织 HTTP 与全局资格子批：部门/职位严格公司 DTO、版本 PATCH 和单写入口；移除旧 `save_organization` 与字典式职位写服务。公司职位不按部门过滤，部门选项包含显式公司根，组织页面使用生成客户端。全局 IAM 与任职预览统一资格，组合部门/职位绑定按同公司验证，不从历史部门列推断。具体验证见实施工作树操作说明第 14 节。
- [ ] Task 3 发布门槛：真实 ID 回填、约束收紧与原库升级仍未执行；局部数据范围和替代通讯录/可信审批仍按 P2–P4 独立交付。保留历史列不代表保留旧运行时写法，隔离代码不得直接发布。

上述子批次仅在隔离工作树验证，不初始化原库公司节点、不切换原库权限模式、不升级原库或重启 4175；无前端页面交付。详细命令与限制见实施工作树 `docs/runbooks/organization-personnel-upgrade.md` 第 8、9 节。

- [ ] 先写测试：公司节点下建部门、同公司跨部门共用职位、跨公司父子关系/成环拒绝、无版本更新 422、旧版本 409、启停依赖保护；使用真实 PostgreSQL 并发锁。
- [ ] 分解现有 services 实现到用例，公开导出保持模块边界；新调用使用命令类型，不增加旧组织字段的回退逻辑。

```python
# use_cases/positions.py 中的核心校验边界
if company.organization_type != "COMPANY" or company.status != "ACTIVE":
    raise HttpError(422, "请选择启用的公司")
if position is not None and position.version != command.expected_version:
    raise HttpError(409, "职位已更新，请重新加载后编辑")
```

- [ ] 创建/编辑/移层/停用分别校验粒度权限；保持单公司架构，P2 完善部门/人员范围和独立同步动作，不新增多公司隔离。
- [ ] 查询加合理过滤和 select_related，避免人员/职位名称逐行 N+1；公司和部门编码不因改名/迁移变化。
- [ ] 跑组织专项 + `test_organization_assignment_api.py`；生成 OpenAPI/Client，typecheck 所有调用者。

**验收：** 公司职位 CRUD 可用；API、客户端和既有人员调用均不再按部门过滤职位。

### P1 / 任务 4：统一任职事务、历史与编辑 UI

**修改：** `hr/models/people.py/models/lifecycle.py/use_cases/assignment.py/services.py/api.py/schemas.py`，`audit/services.py`，`apps/web-admin/src/features/projects/AssignmentButton.tsx/MasterDataPage.tsx/OrganizationPage.tsx/api.ts` 及对应测试。**新增：** `hr/types.py/use_cases/assignment_preview.py/tests/test_company_assignment.py`。

**接口：** 第 3.2 节任职服务；原 assignments POST 采用公司/部门/职位/版本/幂等键入参；新增 assignments/preview POST。人员列表返回 current_company/current_department/current_position/assignment_version 和异常提示。

- [x] 任职事务服务基础子批次：`AssignmentCommand` 严格校验、公司/部门/职位/主管关系、人员版本、幂等重放及冲突、同日历史与名称快照、投影冲突拒绝、原子审计、非超级管理员本人任职禁止、真实 PostgreSQL 并发及项目岗位/PM 数据范围不变测试。
- [x] 新增 `hr.0014_assignment_command_receipts`，复用 `PersonnelChange` 的人员/结果任职外键、人员级幂等键、请求摘要和结果版本；无变化仅追加 `UNCHANGED` 请求回执，不造新任职历史、不增加人员版本。旧 JSON 记录保持原值，新字段不按姓名或旧 JSON 自动回填。
- [x] 任职预览与只读基础子批次：公司级任职资格、公司范围部门/职位/主管选项、历史名称快照 DTO；只读权限影响预览、五分钟确认令牌、受保护目标/授权上限、命令和身份/主数据/授权有效期变化失效、真实变更授权版本递增。2026-10-12 已统一原 HTTP/全局 IAM 与公司任职资格，不保留旧部门职位资格回退；仍仅在隔离工作树，未发布。
- [x] 查询契约子批：实施工作树已对齐 `main` 的 `6bbe916` 并保留恢复快照；既有人员列表增加公司/部门/职位、任职版本和异常提示，批量计算公司任职资格并检测读取期间版本变化；部门/职位查询补充公司和版本，修复公司职位无旧部门外键时的序列化。OpenAPI/Client 已生成。详情及真实验证结果见实施工作树操作说明第 12 节；不代表写入入口或全局 IAM 已切换。
- [x] 任职 HTTP 与单写入口子批：公开写服务已统一到 `change_primary_assignment`，移除旧无版本写实现；既有 HTTP 接预览/确认、公司选项/快照历史及原始回执版本，生成客户端并适配任职弹窗。旧通讯录确认、未核验审批任职写入明确 503；账号绑定不再隐式建主档。真实测试结果及边界见实施工作树操作说明第 13 节。
- [ ] 任职服务整体仍未交付：组织部门/职位写 HTTP、全局 IAM 任职资格、P2 局部数据范围、结构化通讯录/可信审批闭环及原库显式回填/约束发布仍待完成；不得单独发布当前隔离基础。

原库、公司初始化及 4175 均未变更。人员的旧 `employment_status=NULL` 暂按既有 `ACTIVE+INTERNAL` 有效性规则处理，不补写就业状态；显式 `LEAVING/LEFT` 拒绝任职。完整状态约束在生命周期切换时统一核验。操作说明见实施工作树第 10、11 节。

- [x] 已补同公司跨部门保留职位、真实 API/SSO 夹具及任职预览确认测试；下例为当前公开调用方式：

```python
def test_assignment_same_company_different_departments(company_roster):
    r = company_roster
    command = AssignmentCommand(
        company_id=r.company.pk, department_id=r.other_department.pk,
        position_id=r.shared_position.pk, manager_id=None,
        expected_version=r.person.assignment_version,
        idempotency_key="move-department-1", reason="调部门",
    )
    preview = preview_assignment(r.admin, r.person.pk, command)
    assignment = change_primary_assignment(
        r.admin, r.person.pk, command, preview_token=preview["preview_token"]
    )
    assert assignment.position_id == r.shared_position.pk
    r.person.refresh_from_db()
    assert r.person.organization_id == r.other_department.pk
```

`company_roster` fixture 在本任务测试文件定义：使用组织服务创建一个公司、两个部门、一个公司职位，创建并预配置内部人员；admin 采用既有测试超级管理员 fixture，不引入真实身份或密钥。

- [x] 已验证跨公司职位 422、旧版本 409、并发唯一当前任职、幂等重放/冲突、无变化回执、同日有序历史、审计失败回滚、主管环与停用目标拒绝。
- [x] 手工任职已统一写入口；旧导入和未核验审批写明确 503，不把安全阻断当替代导入/审批已完成。不得跨模块保存 Person，也不从通用人员编辑修改任职投影；P3/P4 后续接同一入口。
- [x] 公司任职使用 `timezone.localdate()`；保存当时名称与 ID 快照，未知历史不伪造。
- [x] 隔离前端固定本公司、保留跨部门合法职位；公司范围主管搜索、原因、版本冲突及历史已接真实契约。局部范围待 P2，页面尚未部署至 4175。
- [x] 公司职位/项目岗位独立；已有真实数据库测试证明任职调整不自动改项目角色、PM 或项目数据范围，不代表后续权限规则无需单独验证。
- [x] HR/组织专项、前端 Vitest/lint/typecheck 和 organization-assignment Playwright 已执行；Playwright 为独立 4191 mock HTTP 验证，不是原库/真实飞书验收，详细范围见操作说明。

**验收：** 可本地完成“公司→部门→职位→人员任职→跨部门调整→历史”；整个闭环不依赖飞书。

### P2 / 任务 5：部门/人员范围、独立动作与授权防提权

**修改：** `iam/models/authorization.py/permission_catalog.py/use_cases/authorization.py/use_cases/business_authorization.py/services.py/schemas.py`，组织/HR 查询与服务，权限前端与 session capability 投影。**新增：** 组织范围查询和受限集成授权用例、独立同步权限迁移、测试 `tests/test_organization_scope.py/tests/test_sync_permissions.py`。实际迁移号开发时核对，不新增 companies M2M。

**接口：** 复用单公司内部门、职位、人员绑定与数据范围及操作权限；不直接扩大项目或薪资权限支持范围。新集成操作要求 GRANULAR 已完成切换；现有其他域的 LEGACY 模式回归保留，切换由现有授权预览工具单独进行。

- [ ] 写部门/人员数据范围、显式 deny、撤权即时失效、未知权限 fail-closed 测试；单公司不意味着人人全量访问。
  - [x] 读取首子批：新增 27 项真实数据库/HTTP 测试，覆盖本人、部门、部门树、指定部门/人员、禁止优先、空/坏范围、搜索分页计数、同一用户对象撤权与任职变化后的即时生效。
  - [x] HR 局部写子批：人员资料/启停独立范围，任职源/目标部门交集、主管选项、预览/确认/历史幂等重放即时校验；本轮未推送/部署，不扩大项目/薪资范围。
  - [x] 组织局部写入子批：新建按上级读写交集，编辑/启停独立范围；移层及启停检查完整子树、当前/未来授权影响与本人/超级管理员关联人员保护，不放宽授权上限。
  - [x] 独立同步动作注册与基础守卫专项：八项动作保持 pending；管理员不能通过守卫启用未接入动作。精确授予/禁止/过期/LEGACY 拒绝仅在测试中模拟后续 integrated 状态，不能称真实同步已实现。

```python
# 针对实际绑定写行为测试：有查看权不能确认导入、直接请求不能越部门范围。
```

- [x] 注册独立同步权限，不给现有角色自动全量新增写权限，不把旧大权限硬映射成新细权限；不新增多公司权限集合。新增 IAM `0016_register_sync_permissions`，逆向保留定义；八项独立动作列入 manual-only，预览仍显示 pending，不阻止原有已接入映射的等价转换；任一转换目标 pending 仍阻断。
- [ ] 部门/人员局部范围不能被压为 self/all 丢失限制；组织/任职/同步列表、下拉、摘要和计数统一限制范围。
  - [x] `hr.view_people`、`hr.view_assignment_history` 支持六类范围；`organization.view_departments` 支持部门、部门树、指定部门和全部。公开 `business_read_scope` 保留 allow/deny 集合，列表过滤在分页/计数前执行，历史对象范围外返回 404。
  - [x] 会话入口和权限说明新增 `restricted` 粗标签，不能代替实际对象过滤；任职影响预览保留局部范围类型。组织页面仅从已授权记录显示可见子树，不请求隐藏祖先或无权职位。
  - [x] HR 写选项与操作共用结构化范围，先筛范围后搜索/限制数量；源人员、目标部门和直接传入的主管 ID 均校验。指定人员授权只允许原部门内调整，不隐式授予跨部门权；旧公司级部门选项要求明确 all，局部任职改走按人员选项，不借读权扩大入口。
  - [x] 组织维护选项按 `create_department`/`reparent_department` 及源部门返回读写交集，排除源子树和隐藏目标；前端引用生成契约，不要求局部用户可选公司根。选项不是写入凭证，保存时重新检查权限和授权影响。
  - [ ] 未来同步列表/下拉仍待收口；职位操作继续公司级，不扩大项目/薪资范围。
- [ ] 同步确认需要独立动作权限和将要调用的领域动作权限交集；只有部门新增权不能借“同步确认”编辑任职/开账号。
- [x] 受限集成授权基础：真实 User 增加默认 false 的非交互标识，数据库禁止系统主体拥有密码/staff/superuser；新增 `IntegrationAuthorityGrant` 与 IAM `0015_integration_authority_foundation`。四项既有异动类型各自授权，强制有效期限、唯一约束与合法标识/版本。公开 `require_integration_operation` 每次核验主体、应用、租户、固定公司、动作和期望授权版本；拒绝人员身份/角色混入。未创建任何真实主体或授权；Worker、可信 Inbox 与 HR 业务执行接入仍待 P4，入职定义未确认不注册自动入职动作。
- [ ] 实现任职权限影响预览和受保护角色检查；禁止非超级管理员改本人任职获取权限；不能授权自己无权管理的高权限目标职位。更改任职/层级/映射后增加授权版本，让页面和 Worker 重检。
  - [x] P1 隔离服务和任职弹窗已实现预览、本人/超级管理员关联人员保护、部门/职位角色授权上限（含未开通账号及未来授权）、公司/部门/职位/任职真实变更版本失效；尚未部署，映射或 Worker 未接入，不标记整个 P2 完成。
- [ ] 权限页面复用部门/人员范围，增加独立同步动作；接口未实现范围前不可将 permission 标为 integrated。
- [ ] 运行粒度权限、SSO、person-link、组织/HR、权限迁移测试；保留 LEGACY/GRANULAR 独立测试数据库，权限迁移逆向保留的数据不可影响另一模式断言。
  - [x] 读取子批相关后端回归 539 项、SSO/身份/保留权限回归 64 项通过，使用随机独立测试库。契约已生成；实际前端及工程检查见升级说明第 15 节，不冒充 P2 全部功能或全平台验收。

**验收：** 直接请求不能越权，已打开页面撤权后保存被拒绝；同步执行不得突破操作者或配置主体可管理范围。

### P3 / 任务 6：复用批次并结构化同步明细

**修改：** `integration/models/sync.py/models/feishu.py/models/__init__.py`、`organization/models.py`、`integration/dto/directory_review.py`、服务及批次 API。**新增：** `integration/types.py`，查询/映射用例，实际组织 `0007_feishu_mapping_scope`、集成 `0005_structured_sync` 迁移。模型/迁移和无副作用状态门槛见第 19 节；受控查询、映射维护和旧 JSON 写入口关闭见第 20 节。第 21 节接入只读预览 Worker，导入确认与业务写 Worker 尚未接入。

- [x] 先测试稳定外键、同 app+tenant 重复外部人员 ID 拒绝、同 batch+item_key 唯一、历史 JSON 保留、新记录无 company=0/tenant 空串。
- [x] 按设计文档建立 FeishuSyncConfig、FeishuPersonMapping、FeishuPositionMapping、IntegrationSyncItem；扩展已有租户、部门映射、批次与失败，不另建第二套 batch/inbox。Batch 增加 config FK；历史 schema_version=1 可以为空，新结构化 schema_version=2 批次强制有 config，模型校验 tenant/app 与 config 一致；配置另有必填 company FK，不引入多公司权限。
- [ ] 映射增加 app_id 的旧记录只按盘点证据和当前应用确认回填；有多应用不猜。历史批次设 schema_version=1 只读；新批次 schema_version=2 使用 FK/结构化状态。
  - [x] 代码已封闭旧请求、JSON 明细/部门决策、导入确认、账号确认和旧预检任务；有效用户调用返回 503、零写入，旧任务不重试。历史记录保留，不创建伪造结构化明细；仅全量权限交集可看允许租户/应用的安全元数据，原库 app_id 回填仍未执行。
- [x] 状态定义：batch `PENDING/READING/PREVIEW/CONFIRMED/RUNNING/SUCCEEDED/PARTIAL_FAILED/FAILED/CANCELLED`；item `PENDING/CONFLICT/READY/SKIPPED/PROCESSING/SUCCEEDED/FAILED/UNKNOWN_RESULT`。`use_cases/sync_state.py` 无副作用校验合法变化、版本、确认非空及实际成功项；结果不明先核实，不能直接重试。第 21 节已接入只读预览的锁内授权、状态保存及摘要生成；实际确认和业务写 Worker 仍待后续，不能认为导入执行已完成。
- [x] 建索引 batch(config,direction,created_at)、item(batch,status)、item(status,next_attempt_at)，其余外键由 Django 建索引；快照 JSON 不作为主列表筛选源。
- [x] 批次/明细/映射查询在搜索、计数、分页前应用同步与 HR/组织的权限交集及 deny；未映射目标仅对应领域全量交集可见。明细分页/状态/类型过滤，查询不返回原始 JSON、错误正文或敏感快照。
- [x] 三类映射按明确本地主键维护，应用/租户/公司校验、目标/映射/配置版本冲突、行锁、原子审计；拒绝抢占身份及 SSO 标识冲突。组织映射写由组织公开服务拥有，改变授权版本；不创建人员、任职或账号。
- [ ] 0 项确认不是成功导入：无副作用状态门槛已拒绝零项确认，实际确认调用者和页面无可处理项提示随任务 7/8 实现。
- [x] 运行本子批模型/迁移/状态测试、API Client 生成与 typecheck；最终 199 项专项通过，重复生成契约 SHA-256 不变。新增查询/API 交付时仍须另行验证，任务 6 整体未完成。

**验收：** 单一批次有明细、重试与关系闭包；新数据不依赖 JSON 查身份，旧预览仍可只读追溯。

### P3 / 任务 7：首次导入、映射与差异处理

**修改：** `integration/feishu/contact_client.py/use_cases/directory_review.py/services.py/tasks.py/api.py`、`iam/use_cases/directory_accounts.py`。**新增：** 第 2.2 节五个 directory 用例、`organization/use_cases/mappings.py`；测试 `test_directory_completeness.py/test_directory_confirmation.py`。

**接口：** 第 3.3 节 directory 公共接口；保留既有 /feishu/directory/batches 单一入口，改用 config/version/digest/结构化明细。确认 import 和 accounts 是不同授权操作，不做旧 JSON 更新协议兼容。

- [x] 保留现有目录测试作为行为基线；新增分页重复/末页缺字段/显式授权用户漏回/身份冲突测试，实际红绿验证。不允许尚未展开的 group 授权或读取中变化的 scope 被当作完整快照。
- [x] 读取/映射/差异分类函数无外部写；映射按稳定 ID，不按姓名自动绑定。差异分类 `NEW/UNCHANGED/CHANGED/CONFLICT/NOT_VISIBLE`；缺工号、重号、未知公司、多个主任职候选都是冲突。生成全快照要求 preview/view/HR/组织全量读取交集，局部生成尚未支持；查看依旧按逐对象范围交集。
- [ ] 预览 hash 包含 app/tenant/config version、主数据版本、逐项 payload 和映射；修改映射或主数据使旧确认 409。
  - [x] 新预览固定配置/授权/主数据与映射内容和版本，Worker 领取前、外部读取前、原子保存前即时复核；变化使批次失败并留安全错误码。真正导入确认尚未实现，不能将预览测试当确认完成。
  - [x] 人工决策与只读 preflight 已复用同一批次证据校验：锁批次/配置/明细，旧版本、摘要或基础变化返回 409。摘要补充逐项版本、外部 ID、before 指纹、人工决策及操作者/时间；主库指纹包含业务日期，避免跨日任职生效导致旧依据仍有效。
  - [x] 每项 APPLY/KEEP/SKIP 有结构化操作者和时间、版本、审计及数据库完整性约束。冲突只可跳过或维护明确映射后重新预览，不接受自报姓名匹配、目标或载荷。受影响领域写权限即时相交；准备接口解释当前确认范围（保留局部 deny），但固定禁止执行，不把 confirm_import 标为 integrated。
- [ ] 确认前锁 batch/config，再逐项事务调用 organization/HR 公开服务；成功项不重复；业务服务权限重检；首次初始化两并发确认仅允许一个切换 ERP 权威。
  - [x] HR 单人导入领域前置服务：新增 `DirectoryPersonCommand`、`import_directory_person` 与独立结构化命令回执；在 HR 内原子完成新人员公司归属、主任职、审计及幂等。存量修改必须明确人员 ID/工号/旧值/任职版本，不按姓名匹配；姓名修改和任职修改分别检查权限，主任职仍经既有预览确认服务。见升级说明第 23 节。该服务尚无 HTTP/Worker 调用者，不开放 confirm_import，不代表批次执行已交付。
- [ ] 后续外部缺失仅标 NOT_VISIBLE，不停用/离职、不清空主档。已存在身份不被抢占；账号开通只能复用 IAM 公共服务并单独确认。
  - [x] 完整预览下已有映射但未读取到的对象标 NOT_VISIBLE/KEEP，无主库或账号写。账号确认与真正导入尚未实现，不勾选整项。
- [x] 默认无新增飞书写；`transaction.on_commit` 投递专用只读 Worker，队列失败写 FAILED/queue_unavailable；有限批量恢复关闭超时 PENDING/READING，旧 Worker 版本不能覆盖。真实 Broker/Beat 和飞书读取尚未验收。
- [ ] 运行目录+账号开通+任职+粒度范围专项。重新生成 Client 后切换同一页面，不保留第二个自动导入管理命令旁路。
  - [x] 本子批实际后端回归、工程检查和契约验证见升级说明第 21 节；前端同步页面未切换，不新增旧 JSON 兼容协议。

**验收：** 首次人工导入、重复确认、后续差异及冲突处置均可追踪，不改写主档或登录绑定之外的未知数据。

### P3 / 任务 8：同步中心前端与本地闭环

**修改：** `apps/web-admin/src/features/projects/DirectorySyncPage.tsx/api.ts`、`app/navigation.tsx/AppRoutes.tsx`。**新增：** `features/organization-sync/api.ts/SyncCenterPage.tsx/SyncBatchDetail.tsx/MappingEditor.tsx/SyncItemTable.tsx`、对应测试；原 DirectorySyncPage 路由组件换为新页面，不保留两个实现。

- [ ] Vitest 先覆盖：无确认权限仅能看预览、有映射权无账号权不能开通、冲突禁确认、过期版本展示 409、未完成批次不显示成功、分页和搜索不漏 scope。
- [ ] 用生成客户端，页面顶部统计只统计授权范围；批次/明细表展示类型、目标、差异、状态、尝试次数与错误码；点击行查看，按钮不触发行跳转。
- [ ] 首次导入必须展示源→目标公司/部门/职位；账号开通单独确认；企业职务和项目岗位标签区分。仍使用统一 EnumTag/EntityListPage/PersonSelect 风格。
- [ ] 修改旧测试到新需求断言，而不是删除失败测试；同任务生成契约。
- [ ] Playwright 在随机端口测试库完成公司→职位→任职→mock 通讯录预览→映射→确认→后续差异只读闭环；标注 mock 范围，不称真实飞书已验收。

**验收：** 页面只存在一个同步入口，不泄露原始敏感响应，核心操作有前后端一致权限。

### P4 / 任务 9：安全审批事件 Inbox 与详情任务

**修改：** `integration/api.py/tasks.py/use_cases/events.py/use_cases/approval_instances.py`、settings/env 示例、Compose/Nginx 接入规则。**新增：** `feishu/event_verifier.py/approval_client.py/use_cases/approval_processing.py`、`tests/test_personnel_event_verification.py/test_personnel_approval_processing.py`。

- [ ] 先写缺签名/错误签名/租户不符/app 不符/时间超窗/重复事件不同 hash/challenge 不可信/正文超限测试；每种拒绝断言 Inbox 与业务表零新增。
- [ ] 用官方当前验签/解密说明建立测试向量，不能猜算法；确认现有依赖是否足够，确有需要再评审密码依赖并更新 uv.lock。
- [ ] event verifier 只输出 VerifiedFeishuEnvelope；安全验证通过才持久化。允许可信 challenge 验证但不投递业务；默认入口关闭，不添加跳过验签开关。
- [ ] Inbox 增加 app_id、tenant FK、external_event_id、instance_code，以 provider/app/tenant/源 event_id 构造新记录规范化 event_id，保留既有 event_id 原值；同 scoped ID 不同 hash 冲突。instance 业务幂等另建于 HR，不沿用 `approval-instance:{code}` 导致第一次 PENDING 固化的问题。预览已使用 integration `0006_directory_preview_evidence`；此后新增 Inbox 迁移以实际迁移图核对下一可用序号，不覆盖或改写已有迁移。
- [ ] on_commit 投递详情任务；读取当前 APPROVED 状态及控件，不依赖卡片或通知的自报审批状态。PENDING/REJECTED/CANCELED 只留痕，REVERTED 已生效则转人工补偿。
- [ ] 网络类异常最多 3 次自动重试，权限缺失停止并可观测；队列中断可恢复，Worker 重复/过期租约不重复执行业务。
- [ ] 未通过验签评审前回调继续 503；通过后在测试环境显式开接入开关，生产默认关闭。

**验收：** 无签名或伪造事件不能写数据库；顺序乱序/重复事件和事件→详情任务链路经过测试。此阶段尚不声明人事状态已完成真实同步。

### P4 / 任务 10：人员异动、未来生效与访问撤销

**修改：** `hr/models/lifecycle.py/use_cases/assignment.py/use_cases/lifecycle.py/use_cases/probation.py/services.py/tasks.py`、`approval/services.py/dispatcher.py`、integration 字段解析/身份映射、IAM 公开撤权服务。**新增：** `hr/use_cases/personnel_changes.py`、迁移 `0016_structured_personnel_change`（实际序号实施时核对；P1 的 `0014` 已用于任职请求回执，约束迁移预留 `0015`）、测试 `test_verified_personnel_changes.py/test_personnel_effective_dates.py`。

- [ ] 测试模板：同实例多事件只一条异动；PENDING 后 APPROVED 可应用；跨部门/职位需明确映射；外部 ID 偶然等于内部 PK 也不直接信任；转正编号不变。

```python
def test_future_change_does_not_change_current_projection(approved_transfer):
    context, command, person = approved_transfer
    original_department = person.organization_id
    change = apply_verified_personnel_change(context, command)
    assert change.status == "WAITING_EFFECTIVE"
    person.refresh_from_db()
    assert person.organization_id == original_department
```

`approved_transfer` 在该测试文件创建 P2 受限集成主体和 P4 已验签 Inbox，以公司/部门/职位明确 ID 构造次日生效命令；不是任意 verified 字符串。

- [ ] PersonnelChange 结构化 person、来源、租户/实例/业务类型、expected_version、生效日期、状态、规范化 hash 与 inbox FK；唯一 app+tenant+instance+业务类型，变更版本改变进入冲突/补偿，不覆盖已生效记录。
- [ ] HR 按类型固定处理：转正调就业属性/历史；调岗/调部门走同一任职服务；离职关闭当前任职、更新明确生命周期并调用 IAM 撤销访问。入职先有主档，定义与控件确认后才启用。
- [ ] 等待生效用 Celery Beat 查询结构化日期/状态，limit=100；到期重查员工版本、最新审批结论、公司/职位状态和授权，不将保存时的旧预检当永久许可。
- [ ] 过去日期进入 NEEDS_REVIEW，不回写历史；离职日期按确认规则解释最后工作日边界，尚未确认时禁止自动到期处理。业务日期不使用审批通知到达时间。
- [ ] 离职不能因项目交接/主管依赖而延迟本地访问撤销；待转交项独立记录，项目记录不删除；Session 登录鉴权实际拒绝。状态技术启停与就业 EMPLOYED/LEAVING/LEFT 区分，避免旧 RESIGNED 与新就业状态矛盾。
- [ ] 审批自动动作采用受限集成主体与真实来源，审计记录申请人/核验来源/生效主体，而不是把申请人伪装成管理员。
- [ ] 跑 HR、approval、integration、IAM/SSO、项目范围和迁移回归；补有效日期、重试和离职撤权真实 HTTP 测试。

**验收：** 转正/调岗/调部门/离职能安全生效，未来不提前、过去不伪造、离职实际失权。每种真实审批定义分别验证，未提供入职定义不得称入职已接入。

### P5 / 任务 11：回写预览与异步执行

**新增：** `integration/dto/writeback.py/feishu/writeback_client.py/use_cases/writeback_preview.py/use_cases/writeback_execution.py`、测试 `test_organization_writeback.py/test_writeback_recovery.py`；修改同步服务、API、tasks、中心前端。

**API：** POST `/api/v1/integrations/feishu/writeback/previews`；GET 使用已有 batch 详情；POST `/feishu/writeback/batches/{id}/confirm`；POST `/feishu/sync-items/{id}/retry`。所有响应通过范围查询服务返回，操作必须 Session+CSRF。

- [ ] 先测试预览零外部写、confirm 仅 on_commit 投递、ERP 改版使旧预览 409、无写权限拒绝、失效授权 Worker 拒绝、同项两个 Worker 仅一次请求。
- [ ] 从 ERP 当前数据和稳定映射生成字段白名单及前后值，保存实际发送载荷摘要；缺外部 ID 标冲突。对于不支持写的 API/字段明确禁用，不用假成功适配器。
- [ ] 执行前比较目标当前值与预览 before；目标外部人工修改则冲突，不能覆盖。以期望值确认 PATCH 结果，处理响应超时 UNKNOWN_RESULT，再读取核对，不能直接重复创建对象。
- [ ] Worker 行锁领取，lease 时间与 attempt 原子增加；不把数据库事务跨整个外部 HTTP 请求持有；最终写结果用 version/token 条件更新，失去租约的旧 Worker 不覆盖新结果。
- [ ] 自动重试仅网络/429/5xx；遵循 Retry-After 上限，最多 3 次；失败记录脱敏。人工重试需重新授权、对账、判断是否重建预览。
- [ ] 队列投递失败及超时任务扫描恢复；重试不能变成绕过确认的直接写入口。异步失败不撤销 ERP 正确任职。
- [ ] 前端回写二次确认展示对象/字段/风险，失败逐项展示，不添加批量无人确认自动覆盖。
- [ ] 跑 mock HTTP 测试 + 真实允许写的测试对象灰度。未授权真实写时保留开关关闭，报告阻塞而不是标通过。

**验收：** 可用明确字段、明确对象完成预览→确认→执行→对账；失败与 ERP 事实分离；开关默认关闭。

### P6 / 任务 12：机器人受控辅助

**新增：** `integration/feishu/bot_client.py/use_cases/organization_bot.py`、`tests/test_organization_bot.py`；复用现有 integration event verifier、IAM 身份和服务入口。

- [ ] 先测试未绑定/停用用户无权限、账号 ID 类型不符拒绝、卡片用户不符/过期/重放/version 变化拒绝、只有看权限不能点写确认。
- [ ] 仅提供批次查询、差异摘要和 ERP 链接；需要卡片确认时令牌绑定 user/tenant/batch/version/action，短期单次消费并即时重检。
- [ ] 消息不得包含原始人员敏感响应；不使用机器人管理员身份代替用户授权；通知失败不标业务失败。
- [ ] 不引入模型运行时，不允许自然语言直接改人员；助手未来也只能调同一业务公共服务。
- [ ] mock 完成基础安全测试后，用已绑定测试用户进行真实机器人回执/卡片验证；权限与事件订阅未齐则此能力不启用。

**验收：** 机器人是已有闭环的受控入口，不成为第二套业务实现。

### P6 / 任务 13：回归、上线与旧分支处置

**修改：** `.github/workflows/baseline.yml`、`README.md`、`AGENTS.md`、`docs/runbooks/organization-personnel-upgrade.md`、生成契约；新增 `tests/e2e/specs/organization-sync.spec.ts`，修改现有 `organization-assignment.spec.ts` 和 owned-db 种子。

- [ ] 以实际脚本运行第 6 节全部门槛；先运行受影响专项，最终合并前一次全量回归，不在每个小步重复全平台 Playwright。
- [ ] 更新测试种子到公司职位模型；随机端口与随机 owned DB，不占用户 4175，不清本地业务库。
- [ ] 真实同步验收分记录通讯录读取、审批类型、回写字段、机器人，列出实际权限与测试对象，不输出秘密。
- [ ] 记录版本、备份、回填清单 hash、测试日志、开关、回滚/补偿结果；README 与实际命令一致，AGENTS 说明单公司内部数据范围接入情况，不把未实现模块写成完成。
- [ ] 用户授权后提交/推送/合并；替代能力验收完成后才处理旧分支。先保存来源 SHA/已复用和弃用清单；如需保留审计可加来源归档 tag，标签创建/分支删除另获授权。
- [ ] 不用 ours 合并掩盖未交付功能，也不以 merge 提交证明新功能完成。旧分支可被替代而不进入 main 历史，这是代码选择而非数据删除。

**验收：** 新能力及现有项目流程均通过；真实集成未放行项目明确阻塞，不将整个系统标“全部完成”。

## 5. 最小测试矩阵与 API 行为

| 场景 | 期望 | 主要覆盖 |
| --- | --- | --- |
| 两部门共用公司职位 | 成功，不复制职位 | P1 |
| 跨公司错误职位/主管 | 422，无部分写入 | P1 |
| 同日多次变更/并发变更 | 历史顺序明确，唯一当前任职 | P1 |
| 旧版本/幂等冲突 | 409；重放同载荷返回同结果 | P1/P3/P5 |
| 无权部门/人员直接请求 | 403，无越权读取或变更 | P2 |
| 只允许看/预览 | 不能映射、确认、开账号、回写 | P2/P3 |
| 已打开表单被撤权 | 保存/Worker 均拒绝 | P2/P5 |
| 通讯录缺分页/漏授权用户 | 批次失败，无部分确认 | P3 |
| 同名部门/职位、重复工号 | CONFLICT，必须人工明确 ID | P3 |
| 外部缺少本地人员 | 不自动离职 | P3 |
| 导入人员 | 不自动开登录、不扩大项目权限 | P3 |
| 未验签/伪造来源 | 401/403，事件与业务零写入 | P4 |
| 先 PENDING 再 APPROVED | 最终可生效且不重复 | P4 |
| 未来/过去生效日期 | 等待/人工复核，不提前或追溯改写 | P4 |
| 离职交接未完成 | 本地登录/Session 实际失效 | P4 |
| 外部改数据或响应超时 | 冲突或 UNKNOWN_RESULT，先对账 | P5 |
| 机器人重放/换用户确认 | 拒绝，不能借 bot 权限提权 | P6 |
| 原项目登记→试标→报价→验收→开票 | 不受组织模型变化破坏 | 全量回归 |

统一错误语义：401 未认证/失效；403 认证但无操作权限；对象不存在或不在对象数据范围用 404（避免枚举）；422 字段/业务关系不合法；409 版本、映射、状态或幂等冲突；503 外部入口未开放/必要依赖未就绪。前端必须真实展示失败，不伪装已提交。

## 6. 实际检查命令

本节脚本已从 `package.json`、`Taskfile.yml` 与 CI 读取；本文编写阶段未执行这些业务测试。新增专项文件必须先实现再运行，不将不存在的测试标为已通过。

### 6.1 开发批次

```powershell
pnpm install --frozen-lockfile
uv sync --project apps/erp-server --locked --dev
pnpm lint
pnpm typecheck
pnpm test:web
pnpm build:web
pnpm api-client:generate
pnpm contracts:check
```

后端目录 `apps/erp-server`：

```powershell
uv run ruff check .
uv run ruff format --check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest src/modules/organization/tests src/modules/hr/tests src/modules/integration/tests tests/test_granular_hr_organization.py tests/test_directory_accounts.py tests/test_organization_assignment_api.py -q
```

每个新增测试先用 `uv run --project apps/erp-server pytest <该任务测试文件绝对或根目录相对路径> -q` 得到行为失败，再实现再通过；失败必须是所测行为或缺少新能力，不接受数据库未启动/fixture 拼错作为有效红灯。

### 6.2 最终门槛

```powershell
pnpm verify:frontend
pnpm verify:backend
pnpm api-client:generate
pnpm contracts:check
pnpm --filter @mmos/api-client typecheck
docker compose -f deploy/compose/compose.yaml config --quiet
docker compose -f deploy/compose/compose.yaml build erp-server nginx
pnpm test:e2e
pnpm test:e2e:project
git diff --check
```

测试 runner 当前使用随机端口且避免用户 4175，隔离 LEGACY/GRANULAR 数据库。README 仍有固定 E2E 端口描述，P6 更新为实际行为。新同步功能只接粒度权限；保留项目既有 LEGACY 回归并不意味着新增旧同步接口兼容。

每次生成客户端后对照差异，只应包含本批 schema/API 变化。执行迁移验证使用明确的测试/演练库；不是随便对 `.env` 默认业务库执行 migrate。

## 7. 原库升级与回滚

1. P0 确认原库 host/port/dbname 与服务占用，不打印密码；检查服务器 PostgreSQL 18 和迁移记录。
2. 获得本次部署授权后，用 pg_dump 自定义格式生成备份到 `scratch/organization-upgrade/`，用 pg_restore --list 检查备份；另恢复到专用演练库验证可用。记录校验 hash。
3. 暂停业务写入口、Celery/Beat 和相关后端；4175 前端可展示维护提示。此前审批入口继续隔离。
4. 升级扩展版本完整迁移图；运行 dry-run 回填清单并审核，再执行显式回填；异常不跳过、不清库、不使用姓名修补。
5. 约束版本先在演练库验证，再完整执行迁移图；检查 PK/FK、任职唯一/投影一致、权限记录 ID、登录身份与项目人员关系。
6. 先关闭外部写和审批自动生效，启动新后端/Worker；验证 `/health/live`、`/health/ready`、API 根、登录和任职查询；前端开发使用 4175 热加载，生产使用构建产物。
7. 按公司灰度开只读同步；审批各类型真实通过后逐一放行；回写最后开启明确字段，不一次开所有操作。
8. 无新业务写入时可整体回到备份与匹配代码版本；有新业务写入后不能直接恢复旧备份丢数据，应停写、导出增量、前向修复/补偿后评审恢复方案。任何数据库恢复必须单独确认。
9. 删旧列是破坏性结构操作，必须回填完、演练完、代码全调用者切换后再发布；旧迁移历史不删除。外部动作无法由数据库回滚撤销，必须依据回写明细对账与补偿。

## 8. 开始开发前最少需要确认的内容

| 事项 | 当前建议 | 阻塞阶段 |
| --- | --- | --- |
| 公司与部门/职位归属 | 根据实际 ID 盘点确认，不猜公司根 | P0→P1 数据回填 |
| 无职位任职 | 可以为空，不能获得职位权限 | P1 |
| 主管是否允许跨公司 | 首版不允许，跨部门允许 | P1 |
| 工号范围 | 继续全局唯一，调动不变工号 | P1/SSO |
| 未来/过去审批生效 | 未来等到期，过去人工复核；最后工作日的结束时刻需确认 | P4 |
| 入职定义与人员档案规则 | 先有人员档案，无定义不启用自动入职 | P4 入职 |
| 实际飞书可见范围、回调密钥/地址、详情和写权限 | 官方与实际应用核验，密钥只入本地/部署秘密配置 | P3 真实读取、P4/P5/P6 放行 |

## 9. 本方案完成标准与下一步

- [ ] 公司职位不再绑定部门，当前主库与任职事实一致，历史可追溯。
- [ ] 明确单公司内部门/人员范围和 deny，任职不成为提权入口，选项也不泄露数据。
- [ ] 单一同步中心，按稳定标识映射，导入与账号开通分开。
- [ ] 审批安全事件→详情→HR→生效→权限撤销可验证，未授权入口保持隔离。
- [ ] 外部回写可预览、确认、执行、重试、对账，ERP 数据权威不改变。
- [ ] 新契约、客户端、页面、迁移、说明和真实验证证据一致。
- [ ] 现有项目/试标/报价/验收/开票/登录流程回归通过，不以删除测试掩盖失败。

**当前下一步：P3 / 任务 7 的受控导入确认及业务写 Worker。** 逐项人工决策与只读确认准备检查已在隔离工作树实施，见升级说明第 22 节；该检查绝不是导入授权，can_confirm/execution_enabled 固定 false，confirm_import 仍 pending。下一批接同一批次的严格确认协议、逐项领域服务写入、幂等与失败记录、首次初始化唯一权威切换；独立账号确认随后实现。任务 8 再替换同一前端同步页面，不恢复旧 JSON 写协议。view_sync/manage_mapping/preview_sync 三项已接入，其余五项 pending，P2/P3 整体不打勾。原库公司初始化、显式 ID 回填、约束及发布仍是独立门槛，不先启用飞书回写或强行合旧分支。

实施工作树保留 `6bbe916` 对齐基础和原改动恢复快照。本轮开始时主目录为 `main@4217ede`，收尾只读复核时其他工作已推进到 `main@b1caf41` 并有 SSO/配置等未提交改动；本轮没有写入、覆盖或对齐该主目录。累计 P0/P1、P2 读取与 HR 局部写已有本地提交；第 17～22 节子批仍未提交、推送、合并或发布，也不代表原库已升级或真实飞书集成验收。

执行方式可选：在当前会话逐任务串行执行（适合当前一人维护）；或用户明确授权后按独立任务使用代理并逐批评审。两种方式均保留数据、测试门槛和部署确认。

2026-10-12 补充：HR 受控单人导入领域前置已补齐，见升级说明第 23 节；公司归属、人员、任职、回执与审计原子执行，账号开通独立。第 17～23 节子批仍未提交或部署。下一批仍为批次确认与 Worker，不能将单人领域服务等同完整同步交付。
