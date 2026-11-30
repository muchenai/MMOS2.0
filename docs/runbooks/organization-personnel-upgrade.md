# 组织与人员任职升级操作说明

创建日期：2026-10-10；本次更新：2026-10-12。适用阶段：P0/P1 扩展、P2 读取与局部维护、P3 结构化查询/映射、只读预览及 HR 导入前置。累计 P0/P1、P2 读取与 HR 局部维护已有本地提交 `dc15e45` / `30452bf` / `f9fab0d`；第 17～23 节后续子批现按第 24 节保存为本地分批提交，未推送或合并。原库未升级、真实公司/人员 ID 未回填，4175 未部署本批。下方逐批记录按当时状态保留，“未提交”是对应历史批次当时的状态；当前以第 24 节为准，不把已提交当作已发布。

## 1. 当前放行状态

用户已确认：系统只服务重庆沐晨人工智能科技有限公司，现有部门、职位全部属于这家公司，不建设多租户。公司节点是组织主数据，不是租户；保留公司关系用于公司职位与部门解耦，不开发公司切换、多公司数据范围或跨公司调动。

**原库升级暂不放行。** 公司名称已确认，历史迁移对齐已在独立恢复实例验证；P1 运行时服务代码已切换，但原库仍需公司节点初始化、显式 ID 清单、约束批次和发布演练，并取得原库发布授权。禁止按名称猜归属、合并同名职位、自动补人员任职、删除旧迁移记录或使用 `--fake` 掩盖差异。

## 2. 只读盘点命令

以下工作树复用当前 main 基线，避免影响 4175 开发服务。PowerShell 中进入：

```powershell
Set-Location 'D:/project/Intelligent Business Analysis Platform/.worktrees/organization-sync-integration/apps/erp-server'
uv sync --locked --dev
uv run --env-file ../../../../.env python manage.py audit_organization_model --output ../../../../scratch/organization-upgrade/inventory-20261010-p0-verified-columns.json
```

上述报告已生成，再执行须换新文件名。命令拒绝覆盖现有证据。`uv --env-file` 使用不含空格的相对路径，避免当前 Windows 环境的绝对路径解析错误。主仓库集成完成后，等价命令为后端目录下 `uv run --env-file ../../.env python manage.py audit_organization_model --output ../../scratch/organization-upgrade/新的报告名.json`。

命令建立 PostgreSQL `REPEATABLE READ / READ ONLY` 独立事务；数据库禁止其中的写入，不仅依赖编码约定。命令拒绝外层事务。不调用飞书、TOS、Celery，不生成业务审计记录，不迁移数据库。

报告包含：

- 公司/部门/职位稳定 ID、实际层级、祖先公司候选和需要确认的归属；候选不是回填依据。
- 当前主任职、无主任职、任职投影差异、非法日期、重复职位名称和组织环。
- 权限实际模式、组织/职位/人员授权依赖、结构化项目人员关联和登录关联 ID。
- 实际表数、逐表行数、主键/外键/唯一/检查约束、已应用/代码叶节点/待执行/未知迁移。
- 不输出姓名、工号、账号名、密码、令牌、会话、原始审批/同步 JSON、操作原因或薪资值。稳定内部 ID 与外部部门映射仍属内部资料，报告限制给升级负责人，不能公开上传。

`ready_for_company_backfill` 固定为 false：盘点工具不能批准升级。存在未知迁移时仍标记 `MIGRATION_REVIEW_REQUIRED`；只有实际模型所需表/列齐全、无待执行迁移、历史顺序正常且未应用旧组织同步迁移时，才继续只读模型采集。这不证明字段类型/索引/业务规则全部一致，更不放行迁移。否则只输出物理清单与迁移问题。

报告不是备份。行数相同不证明数据相同；线上业务持续写入时两次盘点可能不同，正式演练必须使用同一备份快照。

## 3. 本地盘点事实

数据库 `enterprise_erp`，PostgreSQL 18。证据位于主仓库忽略目录：

`scratch/organization-upgrade/inventory-20261010-p0-verified-columns.json`

SHA-256：`f5ab817e9430d9760332fb02905a619ed507344adc6566047eafd7ff19cbcccb`。

| 项目 | 结果 |
| --- | ---: |
| 实际表数（包含关联表、历史表及 Django 表，不等于业务实体数） | 124 |
| 公司节点 | 0 |
| 部门 | 28 |
| 职位 | 58 |
| 人员 | 1321 |
| 任职记录 | 1309 |
| 无当前主任职人员 | 12 |
| 任职投影冲突 | 0 |
| 部门环 | 0 |
| 重复职位名称组 | 8 |
| 授权绑定 / 数据范围 | 3 / 18 |
| 飞书身份 / 登录授权 / 用户人员关联 | 各 1308 |
| 当前模型缺失物理列 | 0 |
| 当前代码待执行迁移 | 0 |

实际权限模式：**LEGACY**。没有切换到 GRANULAR。没有应用 `organization.0002_company_positions_and_permission`。

### 3.1 历史迁移异常

本地存在 `annotation.0026_customer_number_sequence` 的已应用记录，而当前代码不存在该文件。

Git `b87d14c` 中可找到原文件：创建 `customer_number_sequence`，字段是 `id/code_value/prefix_value`。该历史表仍存在，盘点为 1 条记录。当前代码 `0027_customernumbersequence` 创建的是另一张 `annotation_customer_identifier_sequence`，字段为 `key/customer_code_value/project_prefix_value`。两者不只是迁移名不同，不能直接把记录改名当作等价升级。

本次从 Git `b87d14c` 原样恢复缺失文件，新增 `annotation.0046_reconcile_customer_sequence_history`，使用 `SeparateDatabaseAndState` 仅对齐 Django 模型状态到当前 `annotation_customer_identifier_sequence`。`database_operations=[]`，不删除旧表、不搬移计数、不重执行原库已应用 DDL、不改任何旧迁移记录。最新运行时只使用当前序列表，旧表保留为历史存储，不新增旧运行时模型。新空库会创建并保留两张表；迁移测试覆盖旧支线、当前支线及两支已应用的实际情形。

该修复仅在 `codex/organization-sync-integration` 工作树实施及验证，未应用到原库；不可直接合入旧组织同步分支。成功演练证据见第 6 节。

### 3.2 人工确认清单

1. 公司正式名称已确认：重庆沐晨人工智能科技有限公司；全部部门和职位属该公司，但公司 ID 要在受控初始化后确定，不能预先假设为 1。
2. 用报告中的 28 个 department_id、58 个 position_id、任职与人员 ID 生成完整回填清单；包含报告 hash、确认人及确认时间。公司初始化和回填独立审批/授权，不能由盘点命令执行。
3. 12 名无主任职人员需逐人复核当前状态和是否确实需要任职；不据“缺任职”推断离职或补造生效日期。
4. 8 组同名职位保留全部 ID，不合并、不新增名称唯一约束；将来如需清理，先评估人员、历史、权限及飞书关联。
5. 部分组织节点名称看似职位或人员分组，但名称不证明类型错误；保留结构，另由业务负责人确认，不能自动转成职位。

## 4. 备份与恢复演练流程

以下是通用发布模板。本轮数据库演练已按第 6 节受保护脚本执行；原库发布、附件对象存在性和正式停写备份仍未执行。

### 4.1 执行前核对

- 再次确认 main 提交、开发进程、实际库名/端口和完整迁移图；密码经本机受控配置提供，不写进命令、文档或日志。
- 确认只操作 `enterprise_erp` 的备份；演练库是新建的、专用的 PostgreSQL 18 实例，名称建议 `mmos_org_rehearsal_20261010`，使用不同端口如 55432。恢复前必须验证实际地址、库名和实例归属；不能让恢复工具指向 5432 原库。
- 正式升级前授权停写并暂停 Celery Worker/Beat，保留审批回调隔离；备份跨数据库与文件引用，TOS/本地附件需另外核对对象存在性。
- `.data/backups`、`scratch`、`.env` 均不得提交；数据库快照含真实人员与身份，采用受控加密存储和访问限制。

### 4.2 备份核验

使用 PostgreSQL 18 客户端。以下是核对后手工执行的命令模板，不代表已执行：

```powershell
pg_dump --host=127.0.0.1 --port=5432 --username=enterprise_erp --dbname=enterprise_erp --format=custom --file=已核对的绝对备份路径.dump
Get-FileHash -Algorithm SHA256 -LiteralPath '已核对的绝对备份路径.dump'
pg_restore --list '已核对的绝对备份路径.dump'
```

没有本机 PG18 客户端时，可在已核对的 `postgres:18` 容器内运行 `pg_dump` 到容器临时文件，再 `docker cp` 导出；不要通过 PowerShell 文本重定向传递二进制 dump。记录工具版本、库版本、开始/结束时间、文件大小、hash、退出码及 archive 目录。文件存在、`--list` 成功均不等于恢复成功。

### 4.3 恢复与对比

由运维确认并创建空白专用演练库后，执行模板：

```powershell
pg_restore --host=127.0.0.1 --port=55432 --username=演练专用用户 --dbname=mmos_org_rehearsal_20261010 --no-owner --no-acl --exit-on-error '已核对的绝对备份路径.dump'
```

不使用 `--clean`、不删除现有数据库、不向已有业务库恢复。通过只包含演练连接参数的受控 env 文件指向演练库，执行同一盘点命令。关闭外部凭据和网络写入、Celery 自动投递及审批入口。

逐项核对：

- 表数、所有表行数、主键值集合、序列当前值（包括两张客户序列表）、外键及唯一约束。
- Person/EmploymentAssignment/Position 的 ID；UserPersonLink/FeishuIdentity/LoginGrant 的 ID 和关联。
- ContentType/Permission/Group/RoleProfile/Binding/Scope 及所有权限关联表的 ID 与内容；LEGACY/GRANULAR 状态不变。
- 项目 PM/PA/QA/代理/带教、项目成员、试标借调人员及业务历史的 ID 关联未变；关键字段用受控比较脚本验证，不能仅比较行数。
- 已应用迁移记录原样保存；未知迁移按专门审查方案处理，不使用 fake 跳过。

之后在恢复库完整执行拟升级图，执行只读盘点和回归测试，再按新模型单独检查当前投影、主任职唯一性、名称快照、公司映射覆盖率和编号不重复。未通过不得发布原库。

### 4.4 原库发布及回退

原库发布需单独授权。停写后备份并验证，执行该发布完整迁移图后才能重启。不得在迁移中间状态启动热加载服务。验证 SSO/权限、人员/项目关系、health/ready；本期不打开未验签审批回调。

失败时先停止写入。新增 nullable 字段阶段可以在明确兼容性验证后回退应用代码；约束/移除旧列后的代码回退须单独评审。恢复备份会丢弃备份后的业务写入，必须明确补偿及授权，不能默认覆盖原库。保留原快照与故障证据，不把回滚等同于逆向所有数据迁移。

## 5. P0 验收与后续门槛

P0 技术验收：只读事务阻止意外 INSERT；无业务写入；无名称猜测；报告可追溯；不覆盖旧证据；实际迁移异常明确可见。未修改模型或 REST/OpenAPI，因此无需重新生成客户端，也未进行前端业务/视觉验收。

P1 当前门槛：公司正式名称已确认；历史迁移修复与数据库备份恢复已验证。显式归属清单、公司节点初始化、P1 新迁移和发布授权仍未完成。P0 演练通过不等于已经回填或可以直接升级原库。

### 5.1 实际验证记录

以下在隔离工作树的后端目录执行。

| 实际命令/范围 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 成功，未改变锁文件 |
| 盘点新测试首次运行 | 10 项按预期失败：命令不存在；然后实现 |
| 未知、非组织迁移的只读兼容列采集测试首次运行 | 按预期失败：未提供该采集能力；然后实现，仍不放行升级 |
| `uv run ruff check .` | 通过 |
| `uv run ruff format --check .` | 首次提示 services 导入格式；格式修复后 436 文件通过 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无模型漂移；不代表未知迁移记录已解决 |
| 下列 Pytest 回归 | 248 通过，39.13 秒 |
| 实际本地盘点命令 | 成功保存报告，结果为 MIGRATION_REVIEW_REQUIRED，非升级通过 |
| `git diff --check` | 通过 |

```powershell
$inventoryPreviousDb = $env:POSTGRES_DB
try {
    $env:POSTGRES_DB = 'mmos_organization_inventory_checks'
    uv run --env-file ../../../../.env pytest src/modules/organization/tests src/modules/hr/tests/test_assignment_service.py src/modules/hr/tests/test_assignment_maintenance.py tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py -q -o addopts=--strict-markers --tb=short --reuse-db
} finally {
    $env:POSTGRES_DB = $inventoryPreviousDb
}
```

测试使用真实 PostgreSQL 的专用 `test_mmos_granular_<hash>` 测试库；hash 来自此处的测试基准名称，不与现用原库的默认测试库混用。没有清空 `enterprise_erp`。这 248 项是相关回归，不是全后端、前端或端到端全量验收。

新文件：组织 management 命令、`use_cases/model_inventory.py`、`tests/test_model_inventory.py` 及必要包入口；`organization/services.py` 显式公开盘点服务。实现不增加 HTTP 接口或运行时模块。尚未提交、推送或合并。

## 6. 历史迁移修复与真实恢复演练（2026-10-10）

新增工具：`scripts/rehearse_customer_sequence_history.py`。在隔离工作树后端目录执行：

```powershell
uv run --env-file ../../../../.env python ../../scripts/rehearse_customer_sequence_history.py
```

工具只接受 `127.0.0.1:5432/enterprise_erp` 为来源，同时核对原 PostgreSQL 容器的发布端口。恢复目标必须是新建 PostgreSQL 18 容器、`127.0.0.1:55432` 和随机命名的 `mmos_org_rehearsal_*` 库；端口被占用即拒绝执行，不接管现有实例。密码随机生成并通过进程环境传入，不写入报告或命令参数。未启用飞书、TOS、审批回调或 Worker。

来源使用 `REPEATABLE READ READ ONLY` 导出快照并交给 `pg_dump --snapshot`；全表指纹来自同一快照。归并迁移只在恢复库执行。每张表按稳定排序计算完整行 SHA-256，核对列、约束、索引和所有序列；原迁移记录内容及 ID 原样保留，只允许新增一条归并记录和相应技术序列递增 1。

| 实际验证 | 结果 |
| --- | --- |
| 缺失迁移专项首次测试 | 3 项预期失败：历史迁移不在代码图中；之后修复 |
| 演练连接保护首次测试 | 5 项预期失败：工具不存在；之后实现 |
| 迁移三种起点与最终模型测试 | 4 项通过，包含两支并存、计数/编号/权限保留、无模型漂移 |
| 全新 PostgreSQL 库完整迁移 | 通过；Django check 和漂移检查通过；该精确临时库已清理 |
| 来源快照导出、真实恢复、完整迁移、全表比较 | 最后一轮通过，124 张表；仅 `django_migrations` 新增一行、其技术序列递增 1 |
| 原库 `migrate --plan`（只读） | 仍显示 `0046_reconcile_customer_sequence_history` 待执行，未升级原库 |
| Ruff check / format check（后端和演练脚本） | 通过，441 文件已符合格式 |
| Django check / `makemigrations --check --dry-run` | 通过，0 问题，无模型漂移 |
| 最终相关 Pytest 回归 | 260 项通过，96.46 秒；范围为下列命令，不是全后端或浏览器验收 |

最终回归在后端目录执行，`POSTGRES_DB` 仅用于确定独立测试库名称，pytest 使用保护前缀测试库，不迁移或清理原业务库：

```powershell
$env:POSTGRES_DB = 'mmos_organization_inventory_checks'
uv run --env-file ../../../../.env pytest tests/test_customer_sequence_history.py tests/test_sequence_rehearsal_safety.py src/modules/organization/tests src/modules/hr/tests/test_assignment_service.py src/modules/hr/tests/test_assignment_maintenance.py tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py -q -o addopts='--strict-markers --tb=short --reuse-db'
```

本轮未改 API、前端或依赖锁，不生成客户端、不运行前端/E2E，也不声称真实飞书、TOS 或原库上线验证完成。

首次恢复严格指纹比较失败，已保留失败证据：PG18 重新解析 DDL 后，10 个 CHECK 与 2 个部分唯一索引的 varchar 字面量数组→text 转换形式不同。校验工具只对已核实的两种字面量转换进行 SQL token 级规范化；不删除字段转换、字符串内容、条件或数组类型，回归测试证明真实变化仍被拒绝。随后一次比较因迁移技术序列从 113 到 114 被拦截；修正为只允许这一条技术序列精确递增 1，任何业务序列变化仍失败。以上失败轮次均不能视为通过。

成功证据位于实施工作树的 Git 忽略目录：

`scratch/organization-upgrade/rehearsal-5fb1d368098746e9bf7c6d294deff78d/report.json`

同目录 `database.dump` 的 SHA-256：`b1f5fc1b407a35e4940e80ebae777b367b4eb79e6b37560a567401ab57b4f247`。

备份包含真实身份与人员数据，Windows 目录 ACL 限当前用户和 SYSTEM，不提交、不上传。该工具没有实现备份加密或证明磁盘已加密；长期保存应由负责人另行采用受控加密存储。仅验证数据库，未验证 TOS/本地文件对象恢复；该备份不能替代正式停写发布备份。

本轮临时恢复容器均按本次随机 ID 和所有权标签清理，报告及备份保留；未清理原库或用户既有资源。未修改用户身份、任职、权限模式或公司归属，未提交、推送、合并或重启开发服务。

## 7. P1 第一批：扩展结构与显式回填工具

本批代码仍位于隔离工作树，未在 4175 对应的原库发布。

新增迁移：`organization.0004_company_position_expand` → `hr.0013_assignment_company_expand`。仅新增可空公司外键、初始为 0 的版本，以及可空任职名称快照；不建立公司节点、不修改旧外键、不复制或合并职位。保留主任职条件唯一约束。日期合法性约束、必填约束及删除旧 `Position.organization` 均留给回填后约束批次，不能提前发布。

公司名称已确认，但公司节点 ID 尚未创建。后续通过公司维护服务明确初始化；完成扩展迁移并创建公司节点后，必须重新盘点。之前无公司节点的 P0 文件不可用于直接回填。

### 7.1 清单格式

以下 ID 仅为示例，必须替换为同一数据库的完整实际 ID，不得照抄。所有部门、职位、人员和历史任职均逐行确认。新增 `people` 清单用于覆盖无任职人员，不替他们补造任职。

```json
{
  "inventory_digest": "新盘点文件实际字节的 SHA-256",
  "departments": [{"department_id": 12, "company_id": 3}],
  "positions": [{"position_id": 8, "company_id": 3}],
  "people": [{"person_id": 21, "company_id": 3}],
  "assignments": [{"assignment_id": 19, "company_id": 3}]
}
```

### 7.2 命令与保护

后端目录下，已明确指向**专用演练库**的环境中执行以下模板；不要直接带原库 `.env` 执行 `--apply`：

```powershell
uv run python manage.py apply_company_mapping --inventory 已核对的盘点路径.json --manifest 已核对的映射路径.json --confirmed-by 实际超级管理员ID
# 只有确认备份、停写及原库发布授权后，才能在对应环境增加 --apply。
```

默认 `DRY_RUN`，不更新业务字段或写审计；预检仍短暂获取结构锁及表锁，建议在维护窗口运行。`--apply` 在同一事务内更新组织与 HR；跨模块写调用 HR 公开服务。锁等待上限 5 秒，失败不能跳过重试写入。清单缺项/重复/未知字段/布尔 ID、公司类型错误、第二家公司、盘点过期或不同数据库、已有归属冲突、任职投影/日期冲突均拒绝。已有正确归属不重写，不递增版本、不新增审计；相同清单并发确认只写一次。

确认人必须是当前仍有效的超级管理员，本地命令不提供普通用户旁路。成功审计记录操作人、时间、公司 ID、盘点 SHA、规范化清单 SHA 与变更计数；完整清单及盘点作为受控证据保留在忽略目录，不提交或公开上传。不会改登录绑定、权限模式、人员状态、项目岗位、任职日期或历史名称。审计失败时全部回滚。

历史恢复工具现在固定迁移到 `annotation.0046_reconcile_customer_sequence_history`，防止后来新增的 P1 DDL 被纳入“全表结构不变”的历史归并演练。它不是 P1 全图升级工具；P1 发布必须另做完整图演练。该限定目标行为已用真实 PostgreSQL 验证，本批未重新执行来源数据库备份恢复。

### 7.3 后续顺序

1. 开发唯一公司维护、公司级职位服务与 API（Task 3），以及统一公司任职写入口（Task 4），切换全部调用者。
2. 专用恢复库验证完整扩展图，初始化公司、生成完整清单、dry-run 并人工确认；12 名无主任职人员仍单独复核。
3. 回填证据齐全后开发必填/日期约束，最后移除旧职位部门字段；不删旧迁移，不合并同名职位。
4. 用户单独授权后，正式备份、停写、升级与回填原库，再恢复服务。

本批无 API/前端变化，未生成客户端或运行浏览器验收；飞书真实接入、TOS 与审批回调均未启用。

### 7.4 实际验证记录

| 实际命令/场景 | 结果 |
| --- | --- |
| 新迁移及默认预检首次专项 | 因迁移/命令缺失预期失败，再实现通过 |
| 跨库盘点、遗漏属性的投影漂移、回填后盘点 | 3 项预期失败，再修复通过 |
| 历史归并限定目标首次专项 | 因缺少限定目标入口失败，再实现通过；实际 PostgreSQL schema 保持不变 |
| `uv sync --locked --dev` | 通过，锁文件未改 |
| `uv run ruff check . ../../scripts/rehearse_customer_sequence_history.py` | 通过 |
| `uv run ruff format --check . ../../scripts/rehearse_customer_sequence_history.py` | 通过，448 文件；中途格式检查曾失败，修正后重新检查 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无漂移 |
| `uv run --env-file ../../../../.env python manage.py migrate --plan` | 仅查看原库计划，0046 / 0004 / 0013 待执行，未升级原库 |
| `uv run --env-file ../../../../.env python ../../tests/e2e/verify-runtime-migrations.py --origins fresh` | 完整图通过，精确临时库已清理且验证不存在 |
| 下列相关回归 | 282 项通过，119.74 秒；不是全后端或真实外部服务验收 |
| `git diff --check` | 通过 |

回归命令（隔离工作树后端目录；POSTGRES_DB 仅确定独立 pytest 测试库名）：

```powershell
$env:POSTGRES_DB = 'mmos_company_expand_checks'
uv run --env-file ../../../../.env pytest tests/test_customer_sequence_history.py tests/test_sequence_rehearsal_safety.py src/modules/organization/tests src/modules/hr/tests/test_assignment_service.py src/modules/hr/tests/test_assignment_maintenance.py tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py -q -o addopts='--strict-markers --tb=short --reuse-db'
```

包含并发重复确认、零变更不重写、缺项/重复/错 ID/过期/权限拒绝、跨模块审计失败回滚，以及旧字段、历史迁移、权限 ID 和主键关系保留。未提交、推送或合并；未重启 4175 或后端服务。

## 8. P1 Task 3 第一子批：公司维护后端

本批仅在隔离工作树实施，原库公司节点仍未创建、迁移仍未执行。职位的运行时模型尚未改为公司级，部门、任职和通讯录调用方尚未切换，不能将此子批标为 P1 整体可发布。

### 8.1 接口与权限

| 接口 | 用途 | 权限 |
| --- | --- | --- |
| `GET /api/v1/organization/companies` | 查询唯一公司；多个公司节点报冲突 | `organization.view_companies` |
| `POST /api/v1/organization/companies` | 创建唯一公司，不自动回填人员或部门 | `organization.create_company`；创建停用状态还需 `organization.set_company_status` |
| `PATCH /api/v1/organization/companies/{company_id}` | 改名或启停，必须提供 `expected_version` | 查看权限 + 对应 `organization.edit_company` / `organization.set_company_status` |

这些新操作仅支持 GRANULAR，不以旧 `manage_structure` 或 LEGACY 权限兜底，不自动切换权限模式。转换器仍严格检查原 86 项已实现转换操作；新增 4 项明确列为 `manual_only_operations`，需独立授权。转换覆盖版本变为 `company-manual-grants.v4`，旧预览须重新生成，不能重放旧令牌。权限目录总数为 90，不代表所有后续部门/人员数据范围已实现。

公司编码稳定；版本为非负严格整数，缺失/布尔版本拒绝，旧版本返回 409。事务级结构锁串行化创建和更新；并发创建只成功一次，同版本并发修改只有一个成功。无变化不增版本、不新增审计。数据库单公司唯一/根结构约束仍留在回填后的约束批次，当前保证来自公开服务，不能宣称任意 SQL 写入也受唯一约束保护。

停用保护拒绝有效部门、职位、人员、当前任职和相关 IAM 授权；尚未确认公司归属的记录同样阻止停用，不按名称推断归属。业务审计与写入同事务，审计失败全部回滚。旧部门查询/选项只返回部门，不能借旧部门更新入口修改公司。

新增 `organization.0005_company_permissions` 只调整模型权限元数据，无初始化、回填或自动授权。其后的 `0006` 已用于第 9 节旧部门列可空扩展，最终公司职位约束拟用 `0007`，实际编号以迁移图为准；历史迁移未重写。

### 8.2 实际验证与失败记录

先写公司权限注册测试，因缺失权限观察到失败；实现后公司专项 25 项通过，包含独立 PostgreSQL 连接的两个并发测试。初期循环导入已通过延迟导入 IAM 公开服务修复。停用测试错误地撤销操作者自身人员资格，改为独立有效管理员验证依赖，不放宽生产权限。

首次完整空库验收因旧脚本固定权限数 86 而失败；修正为 90 项目录、原 86 项转换、4 项独立授权的明确集合关系，再执行通过。转换器新增独立授权测试先观察失败再实现；保留缺失任意旧转换操作时拒绝切换的检查，并验证旧组织管理员转换后未获得公司权限。

一次复用测试库的转换专项出现 44 项失败：此前 transaction 测试 flush 后该库缺少迁移初始化的权限切换单例；另有两个历史迁移测试未同步回退独立 HR 迁移分支，旧 ORM 插入遇到新必填列。已修正测试迁移目标，最终用独立随机测试库重跑，不清理或改写原库。不将失败轮次记为通过。

| 实际命令 | 最终结果 |
| --- | --- |
| `uv sync --locked --dev` | 通过，锁文件未改 |
| `pnpm install --frozen-lockfile` | 通过，锁文件未改；首次生成/类型检查因未安装前端依赖失败，安装后重跑通过 |
| `uv run ruff check . ../../scripts/rehearse_customer_sequence_history.py ../../tests/e2e/verify-runtime-migrations.py ../../tests/e2e/run-project-e2e.py` | 通过；首次 e2e runner 导入格式失败，修正后重新检查 |
| `uv run ruff format --check . ../../scripts/rehearse_customer_sequence_history.py ../../tests/e2e/verify-runtime-migrations.py ../../tests/e2e/run-project-e2e.py` | 通过，455 文件 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无漂移 |
| `uv run --env-file ../../../../.env python ../../tests/e2e/verify-runtime-migrations.py --origins fresh` | 完整图通过，精确 owned 临时库已清理并验证不存在；不是原库发布 |
| 下列组合 Pytest | 358 项通过，255.63 秒；相关回归，不是全后端或真实外部集成验收 |
| `pnpm api-client:generate` | 通过，已更新 OpenAPI 和生成的 TypeScript 契约 |
| `pnpm typecheck` | 所有工作区通过 |
| `pnpm contracts:check` | 通过，生成后无未预期契约差异 |

组合回归命令（隔离工作树后端目录）：

```powershell
$env:POSTGRES_DB = 'mmos_company_api_final_' + [guid]::NewGuid().ToString('N')
uv run --env-file ../../../../.env pytest tests/test_customer_sequence_history.py tests/test_sequence_rehearsal_safety.py src/modules/organization/tests src/modules/hr/tests/test_assignment_service.py src/modules/hr/tests/test_assignment_maintenance.py tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py tests/test_permission_converter_coverage.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_permission_conversion.py -q -o addopts='--strict-markers --tb=short --reuse-db'
```

本批没有改前端页面，未执行前端 ESLint/Vitest/build 或完整 Playwright。E2E runner 的权限验收检查已更新，但不能据此声明浏览器业务闭环通过。真实飞书、TOS 和审批回调未启用。原库未升级、4175 未重启，代码未提交/推送/合并。

### 8.3 下一批

统一实现公司级职位和部门服务、版本及停用保护，同时调整人员任职、选项和通讯录调用方。不能仅删除旧职位部门字段或只改一个外键。全部调用方验证后，再进入专用恢复库的公司初始化、完整 ID 清单回填与约束发布；原库升级仍需单独发布授权。

## 9. P1 Task 3 第二子批：部门与公司职位命令服务

### 9.1 本批实际范围

实现 `DepartmentCommand` / `PositionCommand`，通过组织公开服务 `save_department` / `save_company_position` 调用。用例分别放在 `use_cases/departments.py`、`positions.py`；共用公司根/归属/版本校验，未将实现继续堆入 API 文件。新服务只使用粒度权限，不接受旧字典或按旧部门字段猜公司。

新部门明确指定公司及上级，公司根下建部门、部门间移层都检查完整祖先链；拒绝自环、下级环、已存在的脏环、不同归属或断开公司根。名称、层级与启停分别检查权限，混合修改缺少任一权限时整个操作失败。编码和 ID 稳定；改名/移层不移动人员、不更换项目岗位或改写任职历史。

公司职位无需部门外键；允许同名不同 ID，不合并职位。更新必须提供严格非负整数版本，旧版本 409，无变化不写版本或审计。停用拒绝有效人员、当前任职和 IAM 绑定。部门停用不再把已明确公司归属的职位当作该部门的职位依赖；尚未回填公司归属的旧职位仍会阻止停用。所有变更使用同一事务级结构锁，审计失败回滚业务变更。

新增 `organization.0006_position_department_nullable`：只将旧 `Position.organization` 改为可空，保留列、历史 ID 和关系，不自动清空历史值。公司必填、旧字段删除及最终结构约束仍是回填后的后续批次。若已写入无旧部门关联的新职位，不能盲目反向迁移到非空列或运行旧应用；发布回退须按受控备份/恢复或前向修复方案处理，不能伪造部门。

回填工具允许“已经明确公司归属、没有旧部门关系”的公司职位保持原状；仍要求全量显式 ID 清单和同库盘点。公司/部门都未确认的孤立职位拒绝回填，已有正确值不重写、不增版本。公司职位 ID 集合一次批量读取，避免逐职位查询。

**当前不可单独发布。** 新命令服务尚未接 HTTP 或页面；旧部门/职位入口、任职、权限资格、通讯录和前端仍待统一切换。暂存的旧实现不是新服务的兼容分支，最终切换时移除旧创建/修改链路，不同时公开两套职位入口。这些代码只在隔离工作树内开发，本批不能描述为公司职位页面已完成、P1 已完成或原库已上线。

### 9.2 验证过程与已完成检查

公司部门与公司职位服务测试先因缺少公开服务失败，再实现；首轮实现 23 项通过、4 项失败，根因是测试为已有主任职人员重复创建当前主任职及误写权限反向关系名，已修正测试数据构造，未放宽数据库唯一约束或生产权限。随后 27 项专项通过。补充旧模式/撤权拒绝、独立移层权限、创建参数边界和真实并发测试。

回填专项首次验证“公司职位无部门外键”被旧预检误拒绝；修正仅允许已明确公司归属的情况，未知归属仍拒绝。初次 Ruff 检查发现循环 lambda 捕获和格式问题，均已修正并重新检查。

| 实际命令/场景 | 结果 |
| --- | --- |
| 既有公司维护及组织基线 | 通过，未忽略既有失败 |
| `uv run --env-file ../../../../.env pytest src/modules/organization/tests/test_company_resources.py src/modules/organization/tests/test_company_resource_concurrency.py src/modules/organization/tests/test_company_mapping.py -q -o addopts='--strict-markers --tb=short'` | 56 项通过，38.35 秒；之后另补一项无依赖职位启停正向测试 |
| `uv sync --locked --dev` | 通过，依赖锁未改 |
| `uv run ruff check . ../../scripts/rehearse_customer_sequence_history.py ../../tests/e2e/verify-runtime-migrations.py ../../tests/e2e/run-project-e2e.py` | 通过 |
| `uv run ruff format --check . ../../scripts/rehearse_customer_sequence_history.py ../../tests/e2e/verify-runtime-migrations.py ../../tests/e2e/run-project-e2e.py` | 通过，461 文件 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无模型漂移 |
| `uv run --env-file ../../../../.env python ../../tests/e2e/verify-runtime-migrations.py --origins fresh` | 完整迁移图通过，默认仍 LEGACY；精确 owned 临时库已清理且验证不存在 |
| `pnpm api-client:generate` / `pnpm typecheck` / `pnpm contracts:check` | 均通过，不等于部门/职位新 HTTP 接口已接入 |
| 下列组合回归 | 395 项通过，268.55 秒；相关回归，不是全后端验收 |
| `uv run --env-file ../../../../.env pytest src/modules/organization/tests/test_company_resources.py -k unused_company_position -q -o addopts='--strict-markers --tb=short'` | 后补正向测试 1 项通过，16.64 秒；32 项未选中，不计入本次单项命令通过数 |

组合回归实际命令（隔离工作树后端目录，随机库名独立于原库）：

```powershell
$env:POSTGRES_DB = 'mmos_company_resources_final_' + [guid]::NewGuid().ToString('N')
uv run --env-file ../../../../.env pytest tests/test_customer_sequence_history.py tests/test_sequence_rehearsal_safety.py src/modules/organization/tests src/modules/hr/tests/test_assignment_service.py src/modules/hr/tests/test_assignment_maintenance.py tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py tests/test_permission_converter_coverage.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_permission_conversion.py -q -o addopts='--strict-markers --tb=short'
```

最后一项职位启停测试在组合回归收集之后补充，以独立随机测试库单独执行；不是声称组合命令通过了 396 项。

测试均使用独立测试库；不清空原库、不猜测映射、不改真实人员状态。未执行前端页面测试、完整 Playwright 或真实飞书/TOS 验收，未启用审批回调、未重启 4175、未提交/推送/合并。

### 9.3 下一步与发布门槛

下一批按 Task 3/4 联动：公司级任职校验、人员版本/幂等/名称快照及主管环保护；同时调整 IAM 任职资格、通讯录、HTTP DTO、选项查询和前端调用方，移除部门专属职位假设。未完成统一切换前，新命令服务不能部署到现用库。

原公司回填工具只填写公司外键，不自动把原有顶层部门移动到公司根；该层级变更仍需明确 ID 清单或经授权的版本化部门操作。不能因为用户已确认公司名称就自动修改部门父节点。

## 10. P1 Task 4 第一子批：公司任职事务基础

### 10.1 实际交付与边界

新增不可变 `hr/types.py:AssignmentCommand` 和严格 DTO；内部 ID/版本拒绝布尔值、字符串数字或负数。实现隔离公开服务 `hr.services.change_company_assignment`，关系校验位于 `assignment_validation.py`，事务位于 `company_assignment.py`。不把复杂逻辑继续堆入原 API 或人员维护文件。

事务顺序为结构锁 → 即时粒度权限检查 → 人员/当前任职锁 → 目标资源锁 → 原子写入任职、当前投影、人员版本、请求回执与业务审计。公司根必须唯一、启用；部门必须连接该公司根且完整祖先链启用；职位只检查公司归属，不再要求属于目标部门。主管允许同公司跨部门，禁止本人、下属、脏环和无效主管链。职位和主管可以显式为空，不用姓名匹配。

人员要求已确认公司归属、技术状态 ACTIVE、内部人员。旧就业状态 NULL 暂按既有规则处理，不自动填 EMPLOYED；显式 LEAVING/LEFT 拒绝。人员投影与当前任职的公司/部门/职位/主管、就业类型和职级不一致，或当前事实为未来日期/多条未关闭主任职时返回 409，不择一修补。首次任职必须不存在遗留部门/职位/主管投影。

正常变更关闭旧主任职并新增事实，`effective_to` 是排他结束日；同日多次变更以任职 ID/创建时间及人员版本排序。日期使用 `timezone.localdate()`。新事实保存当时公司/部门/职位/主管名称；后续改名不重写已有快照，旧历史 NULL 不补造成当前名称。

复用 `PersonnelChange`，通过新迁移 `hr.0014_assignment_command_receipts` 增加人员 FK、结果任职 FK、幂等键、请求摘要、结果版本；唯一约束为 `(person, idempotency_key)`。旧 JSON 记录不回填、不改状态或内容，新字段为空/空摘要。FK 使用 PROTECT，自动建关联索引；幂等查询使用唯一联合索引，不另建重复主库或请求表。

同键同载荷且同操作人返回原任职 ID，不覆盖后续当前任职；同键不同载荷/操作人返回 409。重放仍即时检查操作者权限与人员有效性，不因已有回执绕过撤权；损坏或跨人员结果拒绝返回。结果版本保存在回执，未来 HTTP 重放响应必须使用该 `result_version`，不能拿当前人员版本冒充首次请求结果。

没有结构变化时，仅追加 `UNCHANGED` 技术请求回执以支持幂等，不新增任职、不增版本、不产生 `assignment.changed` 日志。该回执不是人事调动历史，后续异动统计不可把所有回执行数视为实际调动次数；实际调动为 APPLIED 且有对应任职事实。业务审计失败时，关闭旧事实、新事实、投影、版本和回执均回滚。

普通操作者禁止调整本人任职，以免借职位角色提权；使用实时数据库用户身份，而非旧 actor 对象标志。调岗不替换项目 PM/PA/QA/代理 PM，不修改现有 PM 本人项目范围。

**不是 P1 整体完成或可发布版本。** 新任职服务未接 HTTP，不增加第二个任职接口或旧字段回退。原任职、部门职位、通讯录与审批调用方尚未统一切换；公司级任职资格、权限影响预览/受保护目标/授权版本、范围查询及前端仍待实施。下一批统一到计划中的 `change_primary_assignment`，移除旧写链后才发布。新增服务当前不能单独部署给日常操作者。

### 10.2 验证过程

旧任职及 HTTP 基线 9 项通过；新增测试首先因缺少公司任职事务失败，再实现。启动检查发现 HR → IAM → HR 顶层导入循环，按既有用例模式改为调用时导入；不是改变模块边界或绕过权限。首轮 41 项任职测试通过。

补测先复现“有调整权限的普通用户可以改本人任职”，增加即时身份限制后通过；再复现损坏幂等回执可返回缺失版本或其他人员结果，增加结果完整性核对。项目范围测试初次为空是 fixture 使用默认历史项目，改为明确关联需求的非历史项目后回归通过，不放宽实际项目查询规则。

所有 Pytest 使用随机 `POSTGRES_DB`，由 Django 创建 `test_mmos_granular_*` 测试库。迁移测试使用历史 ORM 建记录，再完整升级；旧 PersonnelChange 内容/PK/时间、既有人员/任职/职位及 Permission/ContentType/角色关联保持原值。新旧历史迁移文件冻结验收仍保留，未删除测试或降低约束。

本批无前端页面修改，不执行前端 UI/Vitest/build 或完整 Playwright，也不将真实飞书/TOS或审批验签标为完成。原库未升级、公司未初始化、4175 未重启；代码未提交/推送/合并。

最终验证：

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 通过，61 包，未修改锁文件 |
| 下方组合 Pytest | 456 项通过，289.53 秒；含任职并发、幂等、历史、原子审计及项目范围专项 |
| `uv run ruff check .` / `uv run ruff format --check .` | 通过，464 文件已符合格式 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无模型漂移 |
| `uv run --env-file ../../../../.env python ../../tests/e2e/verify-runtime-migrations.py --origins fresh` | 完整迁移图通过，LEGACY 默认未改变；精确 owned 临时库已删除且核对不存在。此命令是迁移验证，不是 Playwright |
| 根目录 `pnpm api-client:generate` / `pnpm contracts:check` / `pnpm typecheck` | 通过；重生成前后 OpenAPI 与 Client 文件哈希相同，本批没有 HTTP 契约变更 |
| `git diff --check` | 通过 |

后端目录执行组合回归：

```powershell
$env:POSTGRES_DB = 'mmos_assignment_batch_' + [guid]::NewGuid().ToString('N')
uv run --env-file ../../../../.env pytest tests/test_customer_sequence_history.py tests/test_sequence_rehearsal_safety.py src/modules/organization/tests src/modules/hr/tests tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py tests/test_permission_converter_coverage.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_permission_conversion.py -q -o addopts='--strict-markers --tb=short'
```

代码复核范围为新命令、关系校验、任职事务、PersonnelChange 扩展/迁移、审计字段及专项测试。确认跨模块只读查询/公开服务调用、无真实身份匹配或权限自动授予、旧迁移字节冻结、无第二套 HTTP。发布阻塞仍是调用链切换、权限预览/目标保护和原库显式回填，不能用本批测试通过抹掉这些未交付项。

### 10.3 下一批

先做任职授权影响预览、受保护目标限制和公司级任职资格；再落实只读选项/历史 DTO，统一部门/职位/任职 HTTP、通讯录及前端调用方。不先移除旧职位列、不用当前姓名补造历史、不启用未验签审批回调。回填后的 HR 约束迁移暂预留 0015；后续结构化审批异动迁移暂预留 0016，实施时再次核对实际图。

## 11. P1 Task 4 第二子批：任职资格、只读查询与授权影响预览

### 11.1 实际交付

- IAM `company_qualification.py` 校验有效内部人员、唯一启用公司、部门完整启用祖先链、公司职位、同公司主管无环、唯一有效主任职及当前投影一致。公司字段缺失或事实冲突直接无资格，不按旧部门关联兜底，不自动修复。职位可以为空，不产生职位角色。
- HR `company_assignment_queries.py` 提供经过即时动作权限校验的选项与历史 DTO：职位在公司范围搜索，不再按部门筛选；主管搜索排除本人、下属、离职/外部/归属未确认人员及脏主管链。选项只返回必要 ID、编码、姓名和版本，最多 100 条；历史名称只读取当时快照，NULL 保留未知，不因主数据改名显示今天的名称。
- HR `assignment_preview.py` 提供零业务写入的候选任职权限模拟，返回 before/after、有效操作范围、登录资格和可能随岗位/部门获得的权限。五分钟签名令牌绑定操作人、人员、严格命令摘要、人员版本、授权版本及主数据/身份/角色/权限范围/配置摘要，不携带原始姓名、凭证或业务载荷。
- 新任职事务必须先预览再确认（包括超级管理员及无变化命令）；已有成功幂等回执重放不要求重做预览，但仍即时校验操作者权限与有效性，不改变原结果或版本。
- 普通维护人不能调整本人、超级管理员关联人员或可能产生超出自身有效 all 权限上限的任职。即使目标没有登录账号，也检查目标部门/职位的有效及未来角色授权；不通过“尚无账号”绕过提权保护。只做任职不自动创建账号、LoginGrant、身份绑定或项目权限。
- 公司、部门、职位及任职的真实变化在同一事务调用 IAM 公共服务增加 `AuthorizationRevision`；业务审计失败一起回滚，无变化和幂等重放不增版本。这是技术失效通知，不是自动授予业务权限。

本批使用现有 `self/all/all_except_self` 权限解释器；HR 操作目录目前只允许 all，不能因为 DTO 支持 self 就假装本人或部门/人员局部范围已接入。P2 会统一引入局部范围校验，当前不静默降级或放宽。

### 11.2 隔离边界与代码复核

本批没有新增模型字段或 Migration，也没有新的 HTTP 路由。`require_company_business_permission` 和显式 `company_assignments` 查询上下文仅供隔离的新公司用例；复用既有权限解释器，不根据 nullable company 字段选择两套运行规则。原 HTTP/全局 IAM 资格、部门职位调用方、通讯录导入、审批调用方及页面仍未切换，最终必须统一入口并移除旧写链和临时名称。**不能把该子批单独发布到现用库，也不能声称 P1 或 P2 已完成。**

依据 `code-reviewer` 流程进行本地代码复核，发现并先补失败测试后修复：

1. 已生效范围仅修改未来到期时间，active 布尔值不变，旧预览未失效；摘要现包含所有权限范围原始有效期和状态，并保留范围成员摘要。
2. 普通操作者能调整超级管理员关联人员；新增即时目标身份保护。
3. 预览/确认计算期间跨过授权生效时刻，影响结果可能与签名状态不一致；前后两次比较授权状态，不一致返回 409，要求重新预览。
4. 授权摘要逐个角色/范围加载关联记录：增加五组角色范围后 SQL 从 25 增到 65；改为批量预加载并增加查询数量不随角色增长的回归断言，不以跨请求缓存掩盖撤权或有效期变化。

新公司级 HR 动作准入采用同一公司任职资格；测试证明只通过公司职位角色取得维护权限的操作者能正确操作，不再被旧职位所属部门假设误拒绝。任职历史、预览和选项保持公开模块服务调用；跨模块 ORM 仅只读，没有 HR 保存 IAM/组织模型或 IAM 保存 HR 模型。

### 11.3 验证记录

所有 Pytest 使用随机、独立 `POSTGRES_DB`，不使用原业务库；先复现行为失败，再实现。此前组合回归 499 项通过（290.40 秒），随后补齐上述边界及 SQL 查询测试，以最终代码重新回归，不将此前结果冒充后补测试也通过。

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 通过，61 包，锁文件未改变 |
| `uv run --env-file ../../../../.env pytest src/modules/hr/tests/test_assignment_preview_boundaries.py src/modules/hr/tests/test_assignment_preview.py src/modules/hr/tests/test_company_assignment_queries.py src/modules/hr/tests/test_company_assignment.py src/modules/hr/tests/test_company_assignment_concurrency.py -q -o addopts='--strict-markers --tb=short'` | 98 项通过，34.52 秒；包括真实 PostgreSQL 并发 |
| `uv run ruff check .` / `uv run ruff format --check .` | 通过，471 文件符合格式 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无模型漂移 |
| 根目录 `pnpm api-client:generate` / `pnpm contracts:check` / `pnpm typecheck` | 通过，OpenAPI 和 Client 重生成前后哈希相同；不代表新 HR HTTP 已接入 |
| `git diff --check` | 通过 |

最终组合回归：503 项通过，313.92 秒。包括历史迁移对齐、组织/任职、权限、模型归属和服务边界；这是列明范围的组合回归，不是全平台后端/前端验收，也不是最新 main 合并版本验收。

最终组合回归实际命令：

```powershell
$env:POSTGRES_DB = 'mmos_assignment_company_final_' + [guid]::NewGuid().ToString('N')
uv run --env-file ../../../../.env pytest tests/test_customer_sequence_history.py tests/test_sequence_rehearsal_safety.py src/modules/organization/tests src/modules/hr/tests tests/test_organization_assignment_api.py tests/test_authorization.py tests/test_granular_hr_organization.py tests/test_module_boundaries.py tests/test_service_boundaries.py tests/test_model_ownership.py tests/test_permission_converter_coverage.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_permission_conversion.py -q -o addopts='--strict-markers --tb=short'
```

无前端改动，未执行 Vitest、前端 build、Playwright 或真实飞书/TOS验收。原库未升级、公司未初始化、4175 未重启、审批回调仍隔离；未提交、推送或合并。

复核时发现主目录 `main` 已更新至 `6bbe916`（授权批量查询和 ERP 投影性能优化），本实施工作树基础仍为 `79028e0`。上述检查仅证明本隔离版本，不等于已验证与最新主线合并；主线变化涉及 IAM/组织服务等重叠文件，不能自动覆盖或声称无冲突。

### 11.4 下一批

先对齐最新主线的授权查询优化并验证重叠调用链，保留当前未提交改动，不盲合覆盖；再统一后端公司级任职资格入口、部门/职位/任职 HTTP DTO、通讯录及审批调用方边界，移除部门专属职位假设和临时公司服务命名；之后接前端任职表单、权限影响确认、历史和端到端闭环。P2 部门/人员局部范围、真实 ID 回填清单、约束迁移、原库发布及真实飞书接入仍是独立门槛，不因本批预览完成而跳过。

## 12. P1 查询契约子批：对齐主线与人员任职投影

### 12.1 主线对齐与可恢复性

实施仍位于 `.worktrees/organization-sync-integration`，分支为 `codex/organization-sync-integration`，没有在服务目录或 `main` 直接开发。先执行 `git stash push -u -m 'organization-sync pre-main-alignment 2026-10-10'` 保存已跟踪及未跟踪改动，再执行 `git merge --ff-only main`，最后 `git stash apply 22e0677289abb5e125ad4e1ac9b13bf8f0036ac7` 恢复改动。

基础已由 `79028e0` 前进至 `6bbe916`；三个重叠文件自动合并后经差异复核和专项测试，保留了主线请求内授权批量计算和公司任职基础。没有未解决冲突。上述 stash 保留作为恢复快照，未 pop/drop，没有删除其他 stash。主目录 `main`、原库和 4175 均未变更。

### 12.2 本批查询能力

既有 `GET /api/v1/hr/people` 使用独立 `hr/use_cases/people_queries.py`，不把查询投影堆进人员写用例。`PeoplePage.items` 改用完整 `PersonnelDirectoryEntry` DTO，原有员工编号、姓名、状态、部门/职位/主管 ID 和职位名称保留，新增：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `current_company` | `{id, name, code}` 或 null | 已保存的公司引用；未知归属保持 null，不从部门推断 |
| `current_department` | `{id, name, code}` 或 null | 人员当前部门投影；与任职事实不一致时展示原值并标异常，不自动覆盖 |
| `current_position` | `{id, name, code}` 或 null | 当前公司职位引用，不依赖旧职位部门列 |
| `assignment_version` | integer | 人员当前任职版本，用于后续编辑的乐观锁，不在查询中修改 |
| `assignment_status` | enum | 只读任职资格/读取时效提示，不是员工生命周期状态 |
| `assignment_issue` | string 或 null | 异常原因；有效资格为 null |

`assignment_status` 明确区分 `VALID`、`PERSON_INELIGIBLE`、`COMPANY_UNCONFIRMED`、`NO_CURRENT_ASSIGNMENT`、`ASSIGNMENT_CONFLICT`、`PROJECTION_CONFLICT`、`STRUCTURE_INVALID` 和 `READ_CHANGED`。后者表示目录页读取与资格计算之间任职版本变化，需要重新查询，不保存为业务状态、不自动重试写入或修复数据。

任职资格通过 IAM 公开 `company_assignment_qualifications` 批量计算，只返回请求人员集合的状态，不返回其他人员或内部权限上下文；由 HR 在查询之前校验查看人员权限。关联名称批量查询、资格上下文只计算一次，没有逐行 SQL 或跨请求缓存。1→51 人员、1→21 部门/职位的实际 HTTP 测试验证查询数量不增长。搜索、人员 ID 稳定排序、总数、分页与原有行为一致。

`GET /api/v1/organization/departments` 和 `positions` 的既有响应补充 `company_id`、`company_name`、`version`。未知公司保持 null，公司名称用明确外键取得，查询不新增公司或审计记录。扩展阶段公司职位无旧部门外键时 `PositionOut.organization_id=null` 能正确序列化；此前旧响应要求整数导致 500，已用真实 HTTP 测试复现并修复。此 nullable 响应描述保留历史列的物理现状，不新增按旧部门推断公司或职位的兼容路径。

当前名称与历史快照有明确区别：目录使用当前主数据名称，任职历史继续使用当时快照；部门改名不改历史名称。接口仍不返回工资、原始同步响应、身份证件、权限解释或其他未声明档案字段。

### 12.3 验证记录

新增测试先验证行为缺失：人员查询首次 10 项失败，原因是缺少新字段和投影；组织查询缺少公司字段且公司职位序列化失败。修正测试 fixture 的实际账号查询和粒度模式后，再确认行为红灯，未通过放宽权限使测试通过。按已批准的串行计划进行本地代码复核，没有调度并行代理。复核时追加真实任职服务在两次读取之间发生调动的测试，先复现错误返回 `VALID`，再加入版本比对。

最终组合首次出现 1 项审核人候选排序失败（350 项通过）：`project_reviewer_candidates` 从主线引入的批量用户查询未指定顺序，PostgreSQL 物理行布局变化后不保证 ID 顺序。先补“更新用户名索引字段后顺序保持稳定”的真实数据库测试，LEGACY 和 GRANULAR 两种模式均复现倒序；再在同一批量查询增加 `order_by("pk")`。不对测试期望做排序以掩盖问题、不移除性能断言，不改变候选资格或权限范围。

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 通过，61 包；锁文件未改变 |
| 对齐后组织/HR/授权性能/组织权限/服务边界组合 | 328 项通过，89.88 秒；在本批查询修改之前建立主线对齐基线 |
| `uv run --env-file ../../../../.env pytest src/modules/hr/tests/test_people_company_projection.py src/modules/organization/tests/test_company_query_api.py -q -o addopts='--strict-markers --tb=short'` | 最终代码 19 项通过，25.64 秒 |
| 查询初版的扩大组合回归 | 559 项通过，331.73 秒；含历史迁移、授权和模型边界。运行后补充了查询时效保护，因此不把该结果冒充最终新增边界也已覆盖 |
| `uv run --env-file ../../../../.env pytest tests/test_iam_batch_authorization_performance.py -q -o addopts='--strict-markers --tb=short'` | 排序修复后 39 项通过，17.80 秒；包括两种模式的稳定排序及 SQL 数量上限 |
| 最终相关组合回归（下方命令） | 排序修复后 353 项通过，95.01 秒；包含最终读取时效保护和稳定排序测试 |
| `uv run ruff check .` / `uv run ruff format --check .` | 通过，489 个 Python 文件格式符合要求 |
| `uv run python manage.py check` | 通过，0 问题 |
| `uv run python manage.py makemigrations --check --dry-run` | 通过，无模型漂移；本批没有新增 Migration |
| `pnpm install --frozen-lockfile` | 通过，6 个工作区，pnpm 10.27.0；锁文件未改变 |
| `pnpm api-client:generate` / `pnpm contracts:check` / `pnpm typecheck` | 最终代码通过；重新生成并复核查询 DTO 差异，前端和共享包类型检查通过 |
| `git diff --check` | 通过；生成契约相比恢复快照只有预期的两个新增和三个更新 DTO，HTTP 路径不变 |

最终相关组合回归在后端目录执行：

```powershell
$env:POSTGRES_DB = 'mmos_company_query_final_fixed_' + [guid]::NewGuid().ToString('N')
uv run --env-file ../../../../.env pytest src/modules/organization/tests src/modules/hr/tests tests/test_organization_assignment_api.py tests/test_authorization_read_performance.py tests/test_iam_batch_authorization_performance.py tests/test_granular_hr_organization.py tests/test_service_boundaries.py tests/test_module_boundaries.py -q -o addopts='--strict-markers --tb=short'
```

Pytest 均使用随机测试库并执行迁移图，不升级原业务库。没有前端 UI 改动，未执行前端 Vitest/build、Playwright、真实飞书或 TOS 集成验收。未提交、推送、合并到 `main`，也未重启 4175。

### 12.4 尚未交付的切换边界

本批完成的是查询契约子批，**不是 P1 整体完成或可发布版本**。目录 `VALID` 只是公司任职资格，不能代替登录授权、项目数据范围、审批验签或写权限。全局 IAM 的任职资格、部门/职位/任职写入 HTTP 与调用方仍待一起切换，旧职位部门过滤和旧写服务在隔离开发中尚未移除；不把保留历史列或读取异常标记描述为新旧模型双运行方案。

下一批按依赖串行实施：先收敛部门、职位及任职写入 DTO 和公开服务入口，加入版本/预览确认/幂等 HTTP 验证；同时适配通讯录与审批内部调用方，缺少可信来源的调用明确拒绝，不伪装管理员；随后统一全局资格，移除临时公司服务命名和旧部门职位假设。全部后端边界稳定后再接前端公司职位表单和权限影响确认。真实 ID 回填、约束迁移、原库发布及后续 P2–P6 仍单独验收。

## 13. P1 任职 HTTP 子批：单写入口、确认回执与页面适配

### 13.1 实际交付及边界

本批继续在 `codex/organization-sync-integration` 隔离工作树串行实施，基础为 `6bbe916`。没有新增模型或迁移，没有升级原库、初始化公司或重启用户 4175 服务；未提交、推送或合并。前几批扩展迁移仍保留，不改写已应用历史。

- 任职事务统一为 HR 公开 `change_primary_assignment(actor, person_id, AssignmentCommand, preview_token=...)`；移除临时 `change_company_assignment` 和旧无版本参数写实现。任何新的任职写请求均要求公司命令、版本、幂等键及权限影响预览。
- 既有 assignments POST 改用新 DTO，并新增 preview POST；没有另建旧接口 fallback。HTTP 经 `submit_assignment` 调用唯一事务入口，事务内读取 `PersonnelChange` 回执，返回原请求的 `result_version`，不拿当前人员版本冒充历史重放结果。
- 幂等重放仍即时验证操作人权限；同载荷返回同一任职事实和原结果版本。之后的新任职可以关闭旧事实，因此重放响应不会把旧事实伪装成当前有效任职。
- 历史返回 `items` 包装，名称使用不可变 `*_name_snapshot`。未知历史保持 null，页面展示“历史未采集”，不按当前名称补造。
- 选项必须传人员 ID，按其公司提供部门、公司职位、主管及最新 `assignment_version`；每类最多 100 条，支持名称/编号搜索，职位不再受所选部门过滤。
- 未核验审批载荷的任职生效入口明确返回 503；即使外部数字 ID 恰好等于合法本地 ID，也不能直接调整任职。审批对外入口仍隔离。
- 旧 JSON 通讯录导入确认明确返回 503，不创建公司、部门、职位、人员或任职，不把旧 CONFIRMED 批次当可继续写入的授权。预览/差异证据保留；结构化导入在 P3 实现。
- 通讯录账号确认只为已有主档通过 IAM 公共服务绑定账号，不隐式建人、按职务名称猜职位或修改任职。不存在人员主档时返回缺失结果，不自动开通该人员；旧计数字段 `people_imported`、`assignment_pending` 为 0。

| 路由（前缀 `/api/v1/hr`） | 请求/响应 | 校验重点 |
| --- | --- | --- |
| `POST people/{id}/assignments/preview` | `CompanyAssignmentInput` → `CompanyAssignmentPreview` | 严格命令、即时权限、版本、目标保护；零业务写入 |
| `POST people/{id}/assignments` | `CompanyAssignmentSubmitInput` → `AssignmentSubmissionOut` | 预览令牌、事务、幂等及原始回执版本 |
| `GET people/{id}/assignments` | `CompanyAssignmentHistoryPage` | 数据范围、只读历史快照 |
| `GET assignment-options` | 必需 `person_id`，可选 `search/limit` → `CompanyAssignmentOptions` | 公司上下文、必要字段、最多 100 条 |

任职变更本身不自动创建登录授权、身份或项目权限。本批公司级 HR 操作仍要求 GRANULAR all 权限，P2 部门/人员局部范围未完成，不假装已经接入。组织写 HTTP、全局 IAM 任职资格及公司约束发布尚未统一，**本隔离版本不得单独发布，P1 整体未完成**。

### 13.2 现有任职弹窗与错误展示

复用现有 Ant Design 任职弹窗，不新建第二套维护页：固定显示人员所属公司，部门变化保留合法公司职位；支持有界搜索、先预览权限影响，再显式确认。影响说明区分有效权限与满足登录条件后可能生效的权限，不把后者显示为当前已授权。

网络失败保留原命令及幂等键；编辑或搜索会使预览失效，重新预览生成新命令。409 留在弹窗并提示重新读取，不调用成功回调；提交期间禁用输入及关闭，避免重复操作。请求使用生成 TypeScript Client 和 DTO，没有大量 any 或重复请求类型。

隔离 Playwright 发现通讯录确认失败提示原本在页面根部，被操作弹窗遮挡；已将错误提示放入正在操作的弹窗，避免失败后用户看不到反馈。没有把 503 改为成功，没有删除或跳过测试。

### 13.3 红绿验证与夹具迁移

新 HTTP 测试先出现 preview 404、旧 DTO 接受无版本写入、历史/选项缺少公司契约等行为失败，再实现通过。旧载荷防绕过测试使用合法部门/职位组合；审批安全测试使用恰好等于本地有效主键的外部数字，避免用关系不合法导致的 422 假装证明可信来源边界。新增 CSRF 缺失、撤权后确认、伪造预览、bool 版本、幂等重放原始版本及真实目录确认 503 测试。

旧测试中需要历史任职数据的 fixture 改为明确 ORM 创建测试事实与投影，而不是恢复旧生产写函数；新任职操作测试走严格命令和真实预览。公司职位跨部门合法，原“职位必须属于部门”测试改为停用职位等真实新约束；版本、权限、原子审计和并发断言保留。

### 13.4 实际验证记录

后端在工作树 `apps/erp-server` 执行，随机独立 `POSTGRES_DB`，不使用原业务库：

```powershell
$env:POSTGRES_DB = 'mmos_assignment_final_' + [guid]::NewGuid().ToString('N')
uv run --env-file ../../../../.env pytest src/modules/hr/tests src/modules/organization/tests src/modules/integration/tests tests/test_organization_assignment_api.py tests/test_granular_hr_organization.py tests/test_directory_accounts.py tests/test_project_v1.py tests/test_project_v1_concurrency.py tests/test_authorization_read_performance.py tests/test_iam_batch_authorization_performance.py tests/test_service_boundaries.py tests/test_module_boundaries.py tests/test_model_ownership.py -q -o addopts='--strict-markers --tb=short'
```

| 实际命令/范围 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 通过，61 包，未修改锁 |
| 上述扩大组合 Pytest | 640 项通过，156.46 秒；这是列明范围回归，不是后端全平台验收 |
| 随机测试库执行 `uv run --env-file ../../../../.env pytest src/modules/hr/tests/test_company_assignment_api.py src/modules/hr/tests/test_assignment_source_boundary.py -q -o addopts='--strict-markers --tb=short'` | 后补目录确认 HTTP 测试后 15 项通过，17.66 秒 |
| `uv run ruff check .` / `uv run ruff format --check .` | 最终代码通过，491 文件格式符合要求 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无模型漂移 |
| `pnpm api-client:generate` / `pnpm contracts:check` | 通过；schema/client 重生成前后 hash 相同，契约含预览、新 DTO 和目录 503 响应 |
| `pnpm lint` / `pnpm typecheck` / `pnpm build:web` | 最后修改后通过；build 3251 模块，6.97 秒 |
| `pnpm test:web` | 56 文件、486 项通过，219.98 秒；目录弹窗错误位置修复另用下行补验 |
| `pnpm --filter @mmos/web-admin test src/features/projects/DirectorySyncPage.test.tsx src/features/projects/AssignmentButton.test.tsx` | 最后页面修复后 11 项通过，11.55 秒 |
| `E2E_BASE_URL=http://127.0.0.1:4191` 下 `pnpm test:e2e organization-assignment.spec.ts --workers=1 --reporter=line` | 2 项通过，6.1 秒；**mock HTTP 交互测试**，不是后端联通或真实飞书验收 |
| `git diff --check` | 通过 |

扩大回归有第三方 TOS SDK SyntaxWarning；构建仍有既有约 807 KB chunk 警告。未屏蔽警告或调高阈值掩盖，不能据此声称真实 TOS 已验收。本批没有运行 Docker 镜像构建、后端联通 Playwright、真实飞书/TOS或原库升级演练；测试种子调整不等于已执行完整项目 E2E。

### 13.5 下一子批

按串行依赖继续组织部门/公司职位的 HTTP 与公开写服务收口，移除旧 `save_organization/save_position` 写假设，统一全局 IAM 公司任职资格，并适配组织维护页面。仍需独立完成 P2 局部数据范围和分离权限、P3 结构化导入、P4 可信审批、显式真实 ID 回填与约束迁移、部署及真实外部验收。不能因为本批阻断旧来源就把替代导入/审批闭环标为已交付。

## 14. P1 组织写入与全局任职资格统一子批（2026-10-12）

### 14.1 本批交付

仍在 `codex/organization-sync-integration` 隔离工作树串行实施，不提交、推送或合并，不对原库执行回填或本批 Migration。没有新增模型或迁移；既有扩展迁移不改写。旧分支不能因此直接合入。

- 组织部门与公司职位的 POST/PATCH 使用严格公司命令，PATCH 必须传 `company_id` 和非负整数 `expected_version`；省略业务字段在结构锁内合并，显式 null、bool 版本、旧字段和公司归属冲突均拒绝，不用请求隐式回填未知公司。
- 唯一公开写入口为 `save_department/update_department`、`save_position/update_position`。移除旧 `save_organization` 和字典式部门职位写法，临时 `save_company_position` 命名归并至 `save_position`。创建与部分更新经同一私有命令实现，保持层级环、启停依赖、乐观锁、无变化不递增版本与原子审计规则。
- 写事务取得结构锁后仅读取一次即时权限，随后逐字段检查独立操作。不能传入外部权限快照或跨请求缓存；公司级维护要求 GRANULAR all，局部范围仍待 P2。
- 公司职位列表不按部门过滤；部门选项包含明确公司根和合法公司部门。未知、停用或异常公司返回 409，不自动创建或猜测公司。历史 `Position.organization_id` 只作为 nullable 输出保留，不作为新职位所属部门或权限依据。
- 全局 IAM、任职预览、人员只读资格共同使用公司任职事实/投影校验：有效内部人员、唯一当期主任职、公司根及部门链、公司职位、主管链，及公司/部门/职位/主管/任职类型/职级的一致性。部门角色、职位角色不再依赖旧职位部门列。部门与职位组合绑定按同一合法公司校验。
- 组织维护页面保留平台样式，显示公司根下部门树；公司职位表单显示固定公司、取消所属部门及部门过滤，使用生成客户端。提交期间禁止编辑和关闭；409 保留错误而不是伪装成功，未知公司明确提示先回填。
- 旧 JSON 通讯录确认、未核验审批任职写入和审批回调仍隔离；本批没有替代结构化同步、真实飞书回写或审批验签闭环。

### 14.2 验证方法与边界

新增 HTTP/服务测试先出现真实行为失败，再收口生产入口。包括旧载荷拒绝、公司根选项、版本及 bool 校验、跨公司/未知归属拒绝、CSRF、防半成品审计回滚，以及公司职位角色资格与组合绑定。旧 fixture 用明确公司/部门/任职事实适配新语义，不新增生产兼容层，不恢复按姓名或部门推断。

多字段写性能测试直接计数权限上下文调用，要求结构锁之后恰好一次。部门重挂、版本、公司校验及授权版本审计增加固定 SQL，部门查询上限由 35 调整到 45（观测 41）；职位/人员上限仍 35，不放宽到重复查询时的 85/107，不删除性能断言。

验证 PostgreSQL 使用随机独立测试库并执行完整迁移图。Docker 引擎原先未运行，先恢复引擎，已有容器依重启策略自动启动；原 ERP 日志显示 `No migrations to apply`，未对原库执行本批迁移或公司初始化。4175 未重启、本批代码未部署。

Playwright 在独立 4191 Vite 上验证公司职位表单、任职预览确认和旧目录确认 503，使用 mock HTTP；不是后端联通、原库或真实飞书/TOS验收。

### 14.3 后续门槛

本批收口是 P1 代码子批，不是全方案或原库发布完成。后续先做 P2 部门/人员局部范围与同步操作分离，再逐批实现 P3 结构化导入、P4 可信审批。正式启用全局新资格前，必须完成明确真实 ID 回填、资格异常核对、约束迁移和发布演练；未确认公司任职的人员不应靠旧部门职位关系自动获得角色权限。保留现有身份、主键和历史，不清库或批量自动改写人员。

### 14.4 全平台回归发现与修复

首次后端全量运行 1799 项通过、11 项失败，929.43 秒。10 项失败的夹具仍只有旧部门/职位/任职、没有明确公司，涉及直接立项、部门授权转换和 PM 范围修复；按新规则补测试公司的显式事实/投影，不放宽生产资格或修改预期权限。另一项交付写后响应的 SQL 是 142（原上限 140），原因是公司资格上下文已批量取人员/主管，项目授权仍再次查询当前人员。改为复用本次上下文，写后仍建立新的授权上下文、不跨请求缓存，保留原 140 SQL 上限。

第一次扩大重跑 195 项通过、1 项失败，202.77 秒；原 11 项中的夹具失败已消失，交付 SQL 仍为 141。继续追踪到粒度单操作判断也先查人员、再读取同一即时人员上下文，改为共享该次上下文并保持原有身份检查。最终性能/全局资格/批量授权组合 47 项通过，15.26 秒，140 SQL 原预算不变。

另外加入真实数据库测试，验证单次项目授权和单操作判断各只有一次直接人员查询，主管停用后相同用户对象的下一次权限立即失效。未删除测试、跳过失败或伪装旧数据已经完成原库回填。

一次最终全量运行推进至约 79% 后执行会话丢失，无最终报告，因此不计为通过。随后重跑在建测试库阶段发生 PostgreSQL 连接超时；只读检查确认 Docker Linux 引擎管道及 5432 均不可用，主动停止环境错误的批量运行。恢复 Docker 引擎后 `pg_isready` 确认就绪，再以随机测试库重跑并保存 JUnit 报告；已有原 ERP 容器自动启动的日志仍为 `No migrations to apply`。环境中断与代码断言失败分别记录，不用旧通过结果替代最终验收。

### 14.5 实际验证记录

后端命令在隔离工作树 `apps/erp-server` 执行，Pytest 先设置随机独立的 `POSTGRES_DB=mmos_company_*_<UUID>`；由测试底座生成安全测试库名，不使用原业务库。

| 实际命令/范围 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 通过，61 包，锁文件未修改 |
| 组织写 API/全局资格/批量授权性能专项组合 | 初版 54 项通过，18.75 秒；后续全量发现及修复见 14.4，不冒充最终全量通过 |
| `uv run --env-file ../../../../.env pytest -x -q -o addopts='--strict-markers --tb=short' --durations=12 --junitxml=../../scratch/organization-sync/final-backend.xml` | **最终后端全量 1813 项通过，834.55 秒（13 分 54 秒）**；退出码 0，报告已落盘；随机独立测试库，完整迁移图 |
| `uv run ruff check .` / `uv run ruff format --check .` | 最后代码通过，494 文件格式符合要求 |
| `uv run --env-file ../../../../.env python manage.py check` | 最后代码通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 最后代码通过，无模型漂移；本批未新增 Migration |
| `pnpm api-client:generate` / `pnpm contracts:check` | 通过，重复生成前后 schema/client hash 相同 |
| `pnpm lint` / `pnpm typecheck` / `pnpm build:web` | 通过，最终 build 3251 模块、6.42 秒；保留既有约 807 KB chunk 警告 |
| `pnpm test:web` | 最终前端 57 文件、487 项通过，214.94 秒 |
| `E2E_BASE_URL=http://127.0.0.1:4191` 下 `pnpm test:e2e organization-assignment.spec.ts --workers=1 --reporter=line` | 最终 3 项通过，6.8 秒；mock HTTP，不是后端联通或真实飞书/TOS 验收；自建 4191 Vite 已停止 |
| `git diff --check` | 通过；保留原有未提交文件和恢复 stash |

本批未构建 Docker 镜像、未跑后端联通 Playwright、未执行真实飞书/TOS验收、未对原库备份/回填/升级、未重启 4175，未提交/推送/合并。原 Docker 容器因引擎恢复自动启动的情况见 14.2，不能描述成从未重启任何服务。

最终全量有 6 条 PytestWarning：现有性能测试使用 `record_property`，与本次 JUnit 默认 `xunit2` 格式不匹配；测试全部执行并通过，没有跳过或改写断言。报告总量/失败数/错误数已核对；若后续需要兼容自定义属性，运行命令增加 `-o junit_family=legacy`，不关闭测试或隐藏业务失败。本次报告保留实际原值，不后处理伪造结果。

`--durations=12` 的实际慢项主要是历史数据库升级验证：项目 V1 迁移 28.37 秒、双历史客户序列分支 22.00 秒、两条结算/权限迁移分支分别 20.69/19.85 秒，模型归属迁移 setup 约 19 秒。这些是迁移与权限关联保留测试，不是页面请求耗时；日常开发先跑相关专项，交付/升级前保留全量验收。

## 15. P2 第一子批：组织及 HR 读取范围（2026-10-12）

### 15.1 提交和交付范围

本次按用户“提交然后下一批”先把累计 P0/P1 修改本地提交为 `dc15e45`（`feat: unify single-company organization and personnel assignments`），再串行实施本节。保留原主目录未跟踪的计划/spec、恢复 stash 和正在运行的服务目录。本节读取改动随后于本轮复验后本地提交为 `30452bf`；未推送或合并，未执行原库升级或部署至 4175。

本批只开放以下 GRANULAR 读取范围，不等同 P2 全部完成：

| 操作 | 支持范围 | 实际入口 |
| --- | --- | --- |
| `hr.view_people` | 本人、本部门、本部门及下级、指定部门、指定人员、全部 | 人员列表、搜索、总数、分页；人员 PATCH 先检查可见目标，防无变化请求泄漏 |
| `hr.view_assignment_history` | 同上 | 任职历史，范围外目标与不存在目标统一 404 |
| `organization.view_departments` | 本部门、本部门及下级、指定部门、全部 | 部门列表与组织页面可见部门树 |

IAM 公共 `business_read_scope` 返回单次即时、不可变的 allow/deny 集合及 SQL 条件。允许集合取并集，减去所有明确禁止；指定部门不隐式包含下级，空指定集合不变全量，未知公司人员不能靠指定人员授予越过公司归属门槛。无法解释的相对部门禁止、归属错误或成环的指定部门禁止 fail closed，不悄悄忽略。相对部门允许基于合法当期主任职，不用冲突的人员投影扩大范围。

“全部”读取可以查看归属待确认的人员/部门，便于管理员处理回填异常；这不是授权这些目标任职、登录或外部同步。停用部门的查询可保留其记录，任职主体资格与可选资源仍要求有效结构。任职历史按**目标人员当前可见范围**决定是否可查，允许后返回其完整主任职历史快照，不按历史部门截断个人履历；本规则若未来涉及更严格人事隐私，应单独扩字段/历史访问策略。

`restricted` 只是功能入口及权限说明的粗标签，可能存在允许与禁止相减后没有实际可见记录的情况；不能把它转换为全量对象访问或可见数量。实际对象始终经过 SQL 条件过滤。人员编辑在结构锁内复用同次即时授权结果，不二次查询权限、不跨请求缓存；逐字段写权限仍独立检查。

前端任职预览正确显示限定范围和未满足登录条件的潜在范围。局部部门树只显示返回的授权记录，隐藏祖先不额外查询；只读部门用户不请求职位或维护选项。原页面样式与操作保留，没有新增刷新按钮。

### 15.2 红绿验证和回归修复

- 读取首轮有效红灯 14 项失败、2 项通过：局部读取原来被拒绝或禁止未减去。Session fixture 先补齐实际身份/auth_version；此前 401 不算功能红灯。
- 加入会话 capability 测试复现 `restricted` 导致异常；补标签映射，同时保留对象查询的实际范围校验。
- 使用两个模块的 spy 复现人员编辑授权求值重复（1 + 1 次），改为锁内一次摘要携带结构化结果。没有靠只 spy 单一导入点掩盖重复查询。
- 未开通人员的职位权限预览先因旧 DTO 只允许 self/all 而失败，再扩六类潜在范围、生成契约和客户端。
- 初次扩大回归 212 项通过、1 项失败：旧任职历史测试明确假定 self 未注册。按本批已批准规则更新为本人可查、其他人 404，保留无权写选项及即时撤权断言；没有删除或跳过测试。
- 部门页面新测试先复现“授权子部门有表格行但树为空”；调整可见子树根判断后通过，没有请求或拼造隐藏上级。

### 15.3 实际验证

后端在实施工作树 `apps/erp-server` 执行；每组 Pytest 先设置独立随机 `POSTGRES_DB=mmos_scope_<用途>_<UUID>`，测试底座生成安全测试库并执行迁移图，不使用原业务库。

```powershell
uv run --env-file ../../../../.env pytest tests/test_organization_scope.py src/modules/organization/tests src/modules/hr/tests src/modules/iam/tests tests/test_granular_authorization.py tests/test_granular_hr_organization.py tests/test_authorization.py tests/test_authorization_mixed_role.py tests/test_authorization_read_performance.py tests/test_iam_batch_authorization_performance.py tests/test_capability_evaluation_budget.py tests/test_permission_conversion.py tests/test_permission_converter_coverage.py tests/test_organization_assignment_api.py tests/test_directory_accounts.py tests/test_project_authorization_runtime.py tests/test_service_boundaries.py tests/test_module_boundaries.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p2-read-final-fixed.xml -o junit_family=legacy
uv run --env-file ../../../../.env pytest tests/test_sso.py tests/test_identity_preflight.py tests/test_granular_retained_permissions.py -q -o addopts='--strict-markers --tb=short'
```

| 实际命令 | 结果 |
| --- | --- |
| 上述相关后端组合 | 最终 539 项通过，196.70 秒；JUnit 报告位于忽略目录 `scratch/organization-sync/p2-read-final-fixed.xml` |
| 上述登录、身份及保留权限组合 | 64 项通过，32.96 秒 |
| `uv run --env-file ../../../../.env pytest tests/test_organization_scope.py -q -o addopts='--strict-markers --tb=short'` | 扩展范围边界 27 项通过，15.25 秒；均包含在最终 539 项，不重复累计 |
| `uv run ruff check .` / `uv run ruff format --check .` | 最终通过，497 文件格式符合要求；首次格式检查发现 4 个混合换行文件，已由 Ruff 修复后重检 |
| `uv run --env-file ../../../../.env python manage.py check` | 通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 通过，无漂移；本批没有新增模型/Migration |
| `pnpm api-client:generate` / `pnpm contracts:check` | 通过；差异仅权限说明/任职有效范围和潜在范围 DTO 的枚举扩展，无新增 HTTP 路由 |
| `pnpm lint` / `pnpm typecheck` | 最终代码通过 |
| `pnpm --filter @mmos/web-admin test src/shared/presentation/EnumTag.test.tsx src/features/projects/AssignmentButton.test.tsx src/features/projects/AssignmentImpact.test.tsx src/features/projects/OrganizationPage.test.tsx src/features/permissions/PermissionManagementPage.test.tsx` | 最终 5 文件、33 项通过，22.71 秒；前端为组件/mock HTTP，不是后端联通验收 |
| `pnpm build:web` | 通过；既有约 807 KB chunk 警告保留，不调阈值掩盖 |
| `git diff --check` | 通过 |

本批未重新执行前后端全平台测试、Playwright、Docker 镜像构建、真实飞书/TOS、原库备份或恢复、公司 ID 回填、部署；不把上一批全量结果当作本批全量结果。未启用审批回调、未恢复旧 JSON 导入确认，也未调用外部写 API。

### 15.4 下一批及发布门槛

继续 P2 局部写范围：人员基础维护、任职变更的源/目标部门交集、组织维护和必要写选项必须同时满足操作与范围；保留预览令牌、防提权、并发版本及事务锁内即时重检。随后单独加入独立同步权限和非交互受限集成主体，不给现有角色自动追加外部写权限。

第 15 节实施时，写操作及任职选项仍是原公司级限制，职位查询仍公司级 all。三项读取的局部范围不表示局部写、同步列表、映射、导入、账号开通或 Worker 已交付；项目和薪资支持范围未扩大。后续 HR 局部写进展见第 16 节；真实 ID 回填、公司初始化、约束迁移、完整发布回归和原库升级授权仍是独立门槛。

## 16. P2 下一子批：人员局部维护和任职范围（2026-10-12）

### 16.1 提交与范围

先按用户要求提交读取首批为 `30452bf`（`feat: enforce scoped organization and personnel reads`）。提交前本轮实际复验：Ruff/check/format、Django check、迁移漂移检查通过；读取/任职查询/求值预算专项 48 项通过（20.95 秒）；前端 lint/typecheck、3 文件 12 项专项（8.55 秒）及契约检查通过。没有把上一轮 539 项结果说成本轮重新全跑。

随后串行开发本节；本节改动于下一轮复验后本地提交 `f9fab0d`，未推送/合并、未升级原库、未部署 4175，不创建真实公司、不执行 ID 回填。原主目录的两个未跟踪计划/spec 和恢复 stash 保留。

| 操作 | 本批接入的范围 | 后端约束 |
| --- | --- | --- |
| `hr.edit_person` | 本人、本部门、部门树、指定部门、指定人员、全部 | 先与 `hr.view_people` 相交；可见但不可写的目标 403，不可见目标 404；人员基本字段不独立修改任职投影 |
| `hr.set_person_status` | 同上 | 独立于编辑权检查；仍禁止直接停用有当前任职的人员；组合修改必须全部授权，禁止部分保存 |
| `hr.change_primary_assignment` | 本部门、部门树、指定部门、指定人员、全部；不开放本人范围 | 源人员、目标部门和主管全部校验；普通维护人不得操作本人或超级管理员关联人员，预览/版本/幂等/事务锁及授权上限保持 |
| `/hr/assignment-options` | 对应任职动作的对象范围 | 先限制范围再搜索/限量；部门/主管只返回可选的必要标识；公司职位仍为单公司目录，选到职位不代表可取得其角色权限 |
| `/organization/department-options` | 公司级明确 all | 局部任职不能借该旧入口取得全量部门；局部维护改用按人员的 HR 选项接口 |

人员资料写入在结构锁内复用一次即时授权摘要的 `object_scopes`，不把粗标签 `restricted` 当成全量；读集合与写集合独立相交。新公共 `business_object_scope` 仅接受已完整接入的六项组织/HR 操作（原三项读取加三项 HR 写入）；不可作为跨请求或 Worker 的凭据。`business_read_scope` 仍只接受读操作。实际写用例不接受客户端传入范围，不跨请求缓存。

任职目标规则：部门/部门树/指定部门授权覆盖源人员并且覆盖目标部门；指定人员授权只允许该人在**原部门内**调整职位/主管，不隐含向任意部门调动的权利。允许并集仍减去全部禁止，另一个人员允许不能覆盖部门禁止。主管 ID 直接提交与搜索选项采用相同的任职动作人员范围；同公司跨部门主管仍允许，但需明确覆盖该主管。任职动作只暴露完成命令所需的资源，不因此授予全量人员/历史查看权。

创建人员仍只支持 all，因为新人员尚无已确认的部门；创建 INACTIVE 人员还必须有全量状态维护权，不能用局部状态授权作用于未归属的新档案。未放开组织局部写、不启用同步权限/集成主体，也没有修改项目或薪资支持范围。

目标职位/部门的角色授权上限仍采用保守规则：非超级管理员必须拥有相应操作的即时 **all** 权限，才可安排会带来该角色权限的任职（包括未来生效角色和未开通账号人员）。本批没有用相同范围标签推定真实集合包含关系、没有放宽上限、更没有自动开通登录。

幂等重放在查询旧回执前重新校验当前源人员、原请求目标部门和主管的访问范围。即使人员后来调到其他可见部门，也不能在原目标部门被禁止后回读旧请求结果。重放不改历史、不重复写任职/审计；本批没有回收旧请求键或覆盖回执。

### 16.2 红绿和复核记录

- 首轮真实数据库/HTTP 测试：14 项失败、2 项通过，确认局部允许原来不生效，以及 all 减人员/部门 deny 未用于写入和幂等重放。没有用 401 或错误 fixture 充当功能红灯。
- 修复后读取/写入/任职预览/查询组合 86 项通过（24.19 秒）。扩展了确认后撤权、字段组合原子性、历史回执目标重检、真实 HTTP 确认及重放等边界。
- 初次扩大回归 561 项通过（174.66 秒），另跑 SSO/身份/保留权限 64 项通过（28.56 秒）。这两个是旧部门选项遗漏修复前的中间验证，不替代最终结果。
- 串行按代码评审清单核对跨模块边界、所有注册写权限的消费者、其他选项旁路、保护本人/超级管理员、未来角色上限、写前读取范围、预览失效及新旧模式隔离。遵照用户串行实施的选择，未委派代理；这不是独立第三方评审。
- 复核发现旧部门选项用 `scope != none` 作为全量准入；新增 3 项测试全部因意外返回 200 而失败。改成明确 all 后重新跑包含登录回归的完整相关组合；没有删掉历史全量选项/查询预算测试。
- 初次 Ruff check 报长行；随后 formatter 修复，重检通过。没有关闭类型、格式或任何测试。

### 16.3 实际验证与边界

后端在实施工作树 `apps/erp-server`；每次先设置随机独立 `POSTGRES_DB=mmos_scope_write_<用途>_<UUID>`，由测试底座生成 `test_mmos_granular_*` 并执行完整迁移图。未使用原 ERP 库。

```powershell
uv run --env-file ../../../../.env pytest tests/test_organization_write_scope.py tests/test_organization_scope.py src/modules/organization/tests src/modules/hr/tests src/modules/iam/tests tests/test_granular_authorization.py tests/test_granular_hr_organization.py tests/test_authorization.py tests/test_authorization_mixed_role.py tests/test_authorization_read_performance.py tests/test_iam_batch_authorization_performance.py tests/test_capability_evaluation_budget.py tests/test_permission_conversion.py tests/test_permission_converter_coverage.py tests/test_organization_assignment_api.py tests/test_directory_accounts.py tests/test_project_authorization_runtime.py tests/test_service_boundaries.py tests/test_module_boundaries.py tests/test_sso.py tests/test_identity_preflight.py tests/test_granular_retained_permissions.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p2-write-final.xml -o junit_family=legacy
```

| 实际命令/范围 | 结果 |
| --- | --- |
| 上述最终相关后端组合 | **628 项通过，187.04 秒**，其中 25 项是本批新增边界；JUnit 为 628 tests / 0 errors / 0 failures / 0 skipped，位于忽略目录 `scratch/organization-sync/p2-write-final.xml` |
| `uv run ruff check .` / `uv run ruff format --check .` | 最终代码复验通过，498 文件格式符合要求 |
| `uv run --env-file ../../../../.env python manage.py check` | 最终代码复验通过，0 问题 |
| `uv run --env-file ../../../../.env python manage.py makemigrations --check --dry-run` | 最终代码复验通过，无漂移，本批无新增模型/Migration |
| `pnpm api-client:generate` / `pnpm contracts:check` / `pnpm typecheck` | 通过；Schema/生成 Client 没有差异，本批没有改变 HTTP DTO/路由 |
| `pnpm lint` | 通过，无前端生产文件变更 |
| `pnpm --filter @mmos/web-admin test src/features/permissions/PermissionManagementPage.test.tsx src/features/projects/AssignmentButton.test.tsx src/features/projects/AssignmentImpact.test.tsx` | 3 文件、23 项通过（16.08 秒）；组件/mock HTTP，不是联通浏览器验收 |
| `git diff --check` | 通过；只在隔离工作树新增本批源码、测试及进度文档，原主目录的两个未跟踪文档保持不变 |

本批没有重跑全平台后端/前端测试、build、Playwright、Docker 镜像、真实飞书/TOS、原库备份恢复/回填/升级，未重启开发服务。审批入口与旧 JSON 导入确认保持隔离。下一子批是组织局部维护和层级移动的完整子树范围/授权影响保护；之后才是独立同步动作与受限非交互主体。不能把本节完成描述为 P2 全部或同步已完成。

## 17. P2 组织局部维护与结构授权影响（2026-10-12）

### 17.1 提交与实际范围

本轮先复验第 16 节并本地提交 `f9fab0d`（`feat: enforce scoped personnel maintenance and assignment writes`）：55 项 HR/组织/任职专项、Ruff、Django check、迁移漂移、契约与 TypeScript 检查通过。随后串行实施本节；本节改动尚未提交、未推送/合并，不升级原库，不部署或重启 4175。

部门四个写动作均支持本部门、部门树、指定部门、全部。新增部门按**上级部门**的创建/读取范围交集校验；只有明确 all 可以在公司根下创建。编辑和启停权独立，混合请求所有字段均须授权。目标不可见返回 404，可见但无写权返回 403；无变化请求仍检查读取范围。没有增加本人范围或自动给已有角色授予权限。

移层必须覆盖完整源子树（包括停用下级）及目标上级；启停同样检查完整子树。保留循环、公司归属、有效上级、并发版本和停用依赖检查。所有检查、版本递增及审计处于结构锁和同一个事务内，失败不留下部分字段或审计。移层不改人员任职、项目角色或历史快照。

IAM 公共 `department_write_authorization` 在事务锁内即时获取一份完整上下文，返回对象范围摘要及仅供该次命令使用的模拟校验闭包。组织通过公开服务调用，不接收客户端范围/授权快照，不跨请求缓存。已确认存在的源记录/子树采用 `department_allowed` 集合检查，与列表 SQL 使用相同 allow 并集减 deny 规则，避免逐字段重复 SQL。

结构模拟同时包含新 parent 和 status，防止“移层+启用”漏检。普通维护人不得调整包含本人或超级管理员关联人员的子树，当前主任职和人员投影任一关联都受保护；本人即使不在子树，也不能通过挂入/移出部门扩大或改动自己的当前/未来授权范围。其他人员因结构变化获得的权限，必须在操作者即时 all 授权上限内。未来生效的部门/职位/人员角色及人员额外授权均检查；未开通登录的有效人员同样保护。每个授权源独立比较，未来禁止不能提前抵消另一个时期的授予。此为保守上限规则，某些实际范围不扩张但授权源变化的操作也可能被拒绝，需更高权限管理人处理；不以粗标签相同推定范围相同。

`GET /api/v1/organization/department-options` 增加 `operation=create_department|reparent_department` 和移层必需的 `department_id`。候选取读写交集，排除源子树、隐藏目标和无效结构；候选仅代表必要的范围/关系条件，不保证授权影响模拟通过，保存时仍重新检查。无 operation 的旧入口继续要求明确公司级 all，局部 HR 任职仍走按人员的专用选项。前端使用生成的 query 类型、搜索选择器和实际可选上级；局部用户无公司根选项时仍可在授权上级下新建。不新增刷新按钮。

### 17.2 红绿、回归修复与复核

- 先写真实数据库/HTTP 测试，复现局部部门写权无法使用、禁止/目标范围遗漏；角色测试先修正不存在的权限编码后，确认高权移层真实红灯。
- 数据库约束不允许角色绑定 scope 保存 deny：该错误前提的测试改成合法的“其他人员未来直接部门树授权”用例，没有放宽约束。本人未来直接授权、其他人员未来直接授权、未来人员角色三项均先因意外 200 而失败，再补齐全部授权来源模拟。
- 启用及“移层+启用”两项先因意外 200 而失败，增加完整候选状态模拟后通过。
- 两项前端测试先失败，修复局部用户没有公司根时表单不可用、移层选项缺操作/源部门 query 的问题。原有三项测试保持。
- 扩大回归发现旧创建测试只授权创建、没有查看上级；按读写交集补齐测试授权，保留原有启停独立断言，并新增仅有 all 创建权仍被拒绝、无数据/审计残留的反例。
- 查询预算测试发现组合写有两份上下文（65 次 SQL），改为单次上下文后仍有逐字段重复 SQL（51 次）；进一步共用纯集合范围检查。原 45 次预算和一次求值断言均保留，最终范围/预算组合 65 项通过（18.98 秒）。提取投影时曾出现局部变量错误，由 Ruff/测试检出并修复，没有忽略失败。
- 串行使用代码评审清单检查模块边界、直接 ID 旁路、未来授权、保护主体、组合状态、权限消费者和查询预算。依已批准的串行计划未委派代理，此记录不是独立第三方评审。

### 17.3 本轮实际验证

所有 Pytest 使用随机独立 `POSTGRES_DB=mmos_department_<用途>_<UUID>`，测试底座创建安全测试库并执行迁移图，不写原业务库。最终扩大回归命令：

```powershell
uv run --env-file ../../../../.env pytest tests/test_department_write_scope.py tests/test_organization_write_scope.py tests/test_organization_scope.py src/modules/organization/tests src/modules/hr/tests src/modules/iam/tests tests/test_granular_authorization.py tests/test_granular_hr_organization.py tests/test_authorization.py tests/test_authorization_mixed_role.py tests/test_authorization_read_performance.py tests/test_iam_batch_authorization_performance.py tests/test_capability_evaluation_budget.py tests/test_permission_conversion.py tests/test_permission_converter_coverage.py tests/test_organization_assignment_api.py tests/test_directory_accounts.py tests/test_project_authorization_runtime.py tests/test_service_boundaries.py tests/test_module_boundaries.py tests/test_sso.py tests/test_identity_preflight.py tests/test_granular_retained_permissions.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p2-department-verified.xml -o junit_family=legacy
```

| 实际命令/范围 | 结果 |
| --- | --- |
| 上述最终相关后端组合 | **654 项通过，199.96 秒**；JUnit 为 654 tests / 0 failures / 0 errors / 0 skipped，报告位于忽略目录 `scratch/organization-sync/p2-department-verified.xml`；包含本批 26 项部门边界及 SSO/身份/历史权限/模块边界回归，不重复累计专项 |
| `uv run ruff check .` / `uv run ruff format --check .` | 最终源码通过，502 文件格式符合要求 |
| `uv run --env-file ../../../../.env python manage.py check` / `makemigrations --check --dry-run` | 通过，0 问题、无漂移；本批没有新增模型/Migration |
| `pnpm api-client:generate` / `pnpm contracts:check` | 通过；重复生成前后 schema/client SHA-256 相同，契约差异仅部门选项新增两个 query 参数 |
| `pnpm lint` / `pnpm typecheck` | 最终代码通过 |
| `pnpm --filter @mmos/web-admin test src/features/projects/OrganizationPage.test.tsx src/features/projects/AssignmentButton.test.tsx src/features/projects/AssignmentImpact.test.tsx src/features/permissions/PermissionManagementPage.test.tsx` | 4 文件、28 项通过，17.49 秒；组件/mock HTTP |
| `pnpm build:web` | 通过，6.42 秒；保留既有约 807 KB chunk 警告 |
| `E2E_BASE_URL=http://127.0.0.1:4191` 下 `pnpm test:e2e organization-assignment.spec.ts --workers=1 --reporter=line` | 4 项通过，9.4 秒；独立 Vite + mock HTTP，不是后端联通或真实飞书/TOS；已核实并停止本批创建的 4191 进程 |
| `git diff --check` | 通过；主目录仍是 `main@6bbe916`，两个未跟踪计划/spec 及恢复 stash 保留 |

本批未运行全平台前后端测试、Docker 镜像、真实飞书/TOS、原库备份恢复/公司初始化/ID 回填/升级，未启用审批回调或旧 JSON 确认。下一子批为 P2 独立同步动作权限与受限非交互集成主体；之后再进入结构化同步批次、映射和导入，不能将本节描述为飞书同步已交付或 P2 全部完成。

## 18. P2 独立同步权限与受限主体基础（2026-10-12）

### 18.1 范围和安全边界

本批仍在 `codex/organization-sync-integration` 隔离工作树串行实施。第 17 节未提交改动完整保留，本批亦未提交/推送/合并。不升级原库、不创建真实系统主体/授权、不改公司归属、不切换原库权限模式、不启用回调或真实同步、不重启 4175。

新增八项独立操作：`integration.view_sync/preview_sync/confirm_import/manage_mapping/confirm_writeback/retry_sync/view_approval_events`、`iam.provision_directory_accounts`。注册配置但全部保持 **pending**；候选范围支持部门、部门树、指定部门、指定人员和全部，实际接口对象范围及与 HR/组织/IAM 写操作的交集尚待 P3 接入。`require_sync_operation` 在 pending 或 LEGACY 时拒绝，包括管理员；后续 integrated 模拟仅用于单元测试，不能证明同步业务已实现。现有旧账号开通服务只新增系统主体防混入检查，未将其错误标为新同步操作的完整实现。

新增 `User.is_integration_principal`，存量默认 false，不自动把已有员工或管理员改为系统主体；数据库约束要求标记主体无可用密码、无 staff/superuser。新增 `IntegrationAuthorityGrant`：principal、app_id、tenant_key、company、operation、is_active、必填 valid_until、version 及时间戳；每主体/应用/租户/公司/动作唯一，空白身份、未知动作和零版本在数据库拒绝。仅注册既有转正、调岗、调部门、离职类型；未确认入职定义不注册自动入职授权。

公开 `require_integration_operation` 显式接收 principal ID、app、tenant、company、operation、expected_version，每次查库核验 `GRANULAR` 模式、当前应用/租户白名单、启用唯一公司及合法公司根、启用主体、授权期限和版本。拒绝普通人员主体、密码/staff/superuser、LoginGrant/FeishuIdentity/UserPersonLink、人员组和直接 Django 权限混入；不使用管理员兜底。返回 User 只供后续审计，不能缓存为授权凭证；P4 HR 仍必须在执行事务内核验实际人员源/目标公司、可信 Inbox/app/tenant/hash、业务版本和状态，本批没有实现该执行链路。

登录和权限防旁路同步收口：飞书身份解析和 ERP Session 拒绝系统主体；有集成授权的账号即使误改标志仍不能取得该登录身份。普通业务/项目/组织权限即时查询和批量授权上下文排除系统主体；人员绑定和账号开通不会把它变成员工。旧主体停用/授权过期不会自动变成交互账号。使用既有用户/上下文查询过滤，未通过新增重复求值或放宽 SQL 预算来掩盖权限问题。

新增迁移：IAM `0015_integration_authority_foundation`、`0016_register_sync_permissions`；后者仅注册权限并使授权修订失效，逆向保留定义，不给现有用户/组/角色自动授予、不创建实际授权。八项同步操作与四项公司操作均为 manual-only，转换报告仍如实列出 pending；未参与旧权限映射的独立新操作不阻止已接入的原有权限等价转换，任何转换目标 pending 或转换覆盖缺失仍阻断。转换指纹和锁定配置包括系统主体标识及集成授权，避免配置变化后复用旧预览。

### 18.2 红绿与复核

- 新增动作注册及公开授权守卫先因缺少能力失败，随后实现模型/迁移/服务。首次新迁移引用了不存在的 integration 文件名，由 Loader 检出并修正为仓库实际 `0004_fileobject_checksum_fileobject_content_type_and_more`；该环境错误不算功能红灯。
- 人员绑定测试先发现可误绑系统主体；普通业务服务测试先发现误配登录身份/人员角色可取得项目权限，补齐公共入口与批量上下文过滤后通过。
- 集成授权/主体标识变更两项先发现转换指纹不变，账号开通一项先发现可创建系统主体的登录身份，补齐配置指纹与防混入后通过。
- 新目录从 90 项变为 98 项（90 integrated、8 pending）；调整旧“全目录零 pending”断言为实际同步 pending 集合，保留原映射目标 pending 阻断、精确授权集合、权限/身份 ID、迁移和作用域断言。未删除测试、放宽类型检查或伪造 integrated。
- 使用代码评审清单串行复核唯一/外键约束、有限授权、登录隔离、普通服务旁路、实际迁移依赖、即时撤权、版本、权限转换与性能。不是独立代理/第三方评审。

### 18.3 实际验证

所有 Pytest 使用随机 `POSTGRES_DB=mmos_granular_<用途>_<UUID>`；测试底座创建独立测试库，原业务库不执行迁移。最终命令在后端目录：

```powershell
uv run --env-file ../../../../.env pytest tests/test_sync_permissions.py tests/test_integration_authority.py tests/test_sync_permission_migrations.py tests/test_department_write_scope.py tests/test_organization_write_scope.py tests/test_organization_scope.py src/modules/organization/tests src/modules/hr/tests src/modules/iam/tests tests/test_granular_authorization.py tests/test_granular_hr_organization.py tests/test_authorization.py tests/test_authorization_mixed_role.py tests/test_authorization_read_performance.py tests/test_iam_batch_authorization_performance.py tests/test_capability_evaluation_budget.py tests/test_permission_conversion.py tests/test_permission_converter_coverage.py tests/test_organization_assignment_api.py tests/test_directory_accounts.py tests/test_project_authorization_runtime.py tests/test_service_boundaries.py tests/test_module_boundaries.py tests/test_sso.py tests/test_identity_preflight.py tests/test_granular_retained_permissions.py tests/test_granular_project_operations.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_model_ownership.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p2-sync-verified.xml -o junit_family=legacy
```

| 实际命令/范围 | 结果 |
| --- | --- |
| 上述最终相关后端组合 | **918 项通过，263.24 秒**；已解析 JUnit：918 tests / 0 failures / 0 errors / 0 skipped，含本批三个新增文件的 57 项，报告为忽略目录 `scratch/organization-sync/p2-sync-verified.xml` |
| 新迁移/转换/目录专项 | 97 项通过，130.20 秒；后来增加的三项防混入/指纹测试已在最终组合通过，不重复累加 |
| SSO/账号开通/主体/预算中间组合 | 122 项通过，18.07 秒；不是全平台集成或真实飞书验证 |
| `uv run ruff check .` / `uv run ruff format --check .` | 最终实现通过，509 文件格式符合要求；初始格式/导入问题已修复，未排除新迁移 |
| `uv run --env-file ../../../../.env python manage.py check` / `makemigrations --check --dry-run` | 通过，0 问题、无漂移；仅迁移测试库验证新增表和字段 |
| `pnpm api-client:generate` / `pnpm contracts:check` / `pnpm typecheck` | 通过；重复生成 schema/client SHA-256 不变，本批无新 HTTP DTO/路由；已有差异仍仅第 17 节部门选项参数 |
| `pnpm lint` | 通过 |
| `pnpm --filter @mmos/web-admin test src/features/projects/OrganizationPage.test.tsx src/features/projects/AssignmentButton.test.tsx src/features/projects/AssignmentImpact.test.tsx src/features/permissions/PermissionManagementPage.test.tsx` | 4 文件、28 项通过，18.85 秒；组件/mock HTTP，本批无前端生产文件新修改 |
| `git diff --check` | 通过；主目录保持 `main@6bbe916`，两个未跟踪计划/spec 及恢复快照保留 |

一次在根目录使用后端相对路径的 collect-only 命令报“file not found”，随后在后端目录重跑确认三文件分别 35、1、21 项；不把错误命令标成功。最终相关组合不是全平台后端/前端全量回归。本批未重跑 build、Playwright、Docker、真实飞书/TOS、原库备份/恢复/公司初始化/ID 回填/约束升级，不创建真实授权管理入口，不放行外部业务动作。

**下一批：P3 / 任务 6 结构化同步配置、稳定人员/职位映射、批次明细与关系约束。** P2 未完成的同步接口范围、操作/领域权限交集、确认与 Worker 即时校验将随着 P3/P4 对应调用者接入逐项验收；接入前权限保持 pending，不能宣称 P2 全部或同步中心已完成。

## 19. P3 Task 6 结构化模型与迁移基础（2026-10-12）

### 19.1 本批实际交付

仍在 `codex/organization-sync-integration` 隔离工作树串行开发；第 17/18 节改动完整保留。不提交/推送/合并，不升级原库，不重启 4175，不生成真实飞书调用或实际系统主体。本批不改 HTTP DTO/路由，不开放同步权限；这不是同步中心完整交付。

| 模型 | 实际字段与职责 |
| --- | --- |
| `integration.FeishuTenant`（扩展） | 增加可空且唯一的 tenant_key、name；历史 JSON/ID/状态保留，空壳 tenant_key 为 NULL，不从 details 提取或猜测 |
| `integration.FeishuSyncConfig`（新增） | app_id、tenant/company 保护外键、authority_mode、version、read_enabled/writeback_enabled/approval_enabled、时间戳；应用+租户唯一，默认开关全部关闭，明确指向本公司根节点 |
| `integration.FeishuPersonMapping`（新增） | app_id、tenant/person 保护外键、open_id、可空 user_id/union_id、employee_no_snapshot、version、时间戳；应用+租户内 open_id、非空 user_id、人员分别唯一；union_id 不作为默认匹配键，不创建登录授权 |
| `organization.FeishuDepartmentMapping`（扩展） | 增加可空 app_id、version；external_id 明确为 open_department_id；已知 app 下外部 ID 和本地部门分别唯一，未知 app 的历史记录仍受原两项唯一规则保护，不改原 mapping_id |
| `organization.FeishuPositionMapping`（新增） | app_id、tenant_key、position 保护外键、external_value、external_value_type、version、时间戳；职位/应用/租户唯一，JOB_TITLE 仅是文本映射类型，不假装为飞书职位资源 ID；不同本地职位可使用同一标题，不按标题自动解析 |
| `integration.IntegrationSyncBatch`（扩展） | 增加 schema_version、config/tenant 保护外键、app_id、direction、version、preview_digest、authorization_version、master_data_digest、completed_at；原 mode/tenant_key/details/操作者保留；schema_version=2 必须有 config/tenant、非空 app/tenant_key、合法方向和状态 |
| `integration.IntegrationSyncItem`（新增） | batch 保护外键、entity_kind、item_key、可空 person/organization/position 外键、external_id、action、status、version、expected_version、payload_digest、attempt_count、error_code、before/after_snapshot、last/next_attempt_at、processed_at、时间戳；batch+item_key 唯一，目标种类不能混填，目标外键允许未映射前为空 |
| `integration.IntegrationSyncFailure`（扩展） | 可空 batch/item/event 保护外键、attempt_no、error_code、retryable、occurred_at；历史 details 不补造 FK，明细与批次必须一致，关联事件必须已核验；新用例仅保存脱敏错误码/必要证据，不记录密钥或完整敏感响应 |

关系闭包：配置 → 批次 → 明细 → 失败；配置 → 租户及固定公司；人员映射 → 租户与人员；部门/职位映射 → 本地实体；失败可关联已核验 Inbox。复用原 batch/inbox 表，不引入第二套批次或事件总线。

新增索引为 batch(config,direction,created_at)、item(batch,status)、item(status,next_attempt_at)；其余外键使用 Django 默认索引。数据库负责单表 CHECK、唯一性与外键完整性；跨表应用/租户一致、人员工号快照、公司归属与核验事件关系由模型 `clean/full_clean` 校验。**Django save/update/bulk_create 不自动执行 full_clean**：后续写入服务必须在锁内执行完整关系与即时权限校验，禁止认为这些跨表规则已被数据库 CHECK 强制保证。

### 19.2 状态门槛及未启用边界

`integration/types.py` 定义批次、明细、方向、目标类型和动作；新状态入库有 CHECK，不接受任意拼写。`use_cases/sync_state.py` 是无副作用内部校验器，不导出为公共执行 API，不调用 SDK、不修改状态、不生成审计或发任务；需后续用例在持锁并完成动作权限/范围校验后调用。

- 批次需先读取、预览、确认再处理；旧 schema_version=1 不进入新状态机。
- 预览确认要求真实可处理 READY 项、无冲突/待分类项及格式有效 SHA-256 摘要；全跳过或 0 项不能变成成功导入。
- SUCCEEDED 必须存在实际成功项，其他项仅可成功或跳过；PARTIAL_FAILED 要求有成功项和失败/结果未明项，无处理中项。
- SUCCEEDED/SKIPPED 明细不能重新执行；UNKNOWN_RESULT 不能直接变 READY 盲重试，必须查询核实结果后再决策。
- 失败/部分失败批次仍可核实 UNKNOWN_RESULT；全部明细最终成功后可结束批次，无需重执行已有成功项。
- 校验预期版本为正整数（拒绝 bool/字符串/旧版本）；不代替配置版本、当前权限、digest 内容真实性和目标业务版本校验。

历史批次迁移设 schema_version=1，details/状态/操作者保持原值，不伪造同步明细；迁移不自动创建配置/映射、不从旧 JSON 填真实 tenant/app/company。为保留未替换目录预检代码，本批 ORM 默认 schema_version 仍为 1；下一子批替换请求服务时强制所有新中心批次使用 2，封闭旧 JSON 修改入口，并增加确认需要的配置版本快照。本批不能宣称历史 JSON 所有 API 已只读化。

八项同步权限仍 pending；分页搜索、实际对象范围、映射管理、确认与领域写权限交集、受限主体/Worker 和配置管理入口均未接入。没有向管理员或旧组织管理角色自动授予新增模型执行能力，新模型不注册默认 add/change/delete/view Django 权限。

### 19.3 迁移顺序与回退

新增 `organization.0007_feishu_mapping_scope` 和 `integration.0005_structured_sync`，按实际迁移图编号；不改任何原已应用迁移。集成迁移依赖组织 0007、HR 0014、集成 0004 和 swappable User。数据库升级必须完整执行图，不能只迁移 integration 而遗漏 IAM/HR/组织。

原库部署仍需独立确认、备份及恢复演练、显式公司/人员归属清单。扩展迁移不回填应用或公司；历史部门映射 app_id=NULL 不参与新应用稳定映射查询。首次启用配置前需确认真实 tenant_key/app_id 和固定公司 ID，不能靠环境变量猜旧行归属。

回退注意：开始写入结构化明细后，不能直接 reverse 迁移删新表；多应用部门映射也可能无法恢复旧跨应用唯一约束。优先关闭外部开关、停止 Worker 后修复前滚；确需回退应通过已验证备份恢复方案保存新数据，不在原库强制逆迁移或清空数据。测试中的逆迁移仅在受保护随机测试库执行。

### 19.4 红绿和实际验证

模型测试先明确失败于缺少 FeishuSyncConfig；状态测试先失败于缺少结构化校验器。新增约束之后一次测试将 PostgreSQL 延迟外键误认为立即约束：company_id=0 到 teardown 才失败；测试改为在受保护 savepoint 内显式 check_constraints 后正确捕获，没有放宽 FK。初始 Ruff 长行/模型方法顺序和 fixture 导入命名问题已修复。

串行代码复核额外发现 UNKNOWN_RESULT 在已失败批次会被状态门槛卡住，且仅检查摘要长度可接受非 hash 内容。五项新增测试先失败；修复核实路径及摘要格式后，完整状态文件 35 项通过。该路径只验证门槛，不代表真实外部结果核实已经实现。

| 实际命令/范围 | 结果 |
| --- | --- |
| 新模型、状态、完整图迁移保留和 ownership 首次组合 | 194 项通过，20.21 秒（当时状态文件 30 项） |
| 集成/组织/HR/IAM/SSO/权限/边界及迁移组合 | 835 项通过，281.50 秒；该组合在补充五项核实/摘要测试前启动，不假称覆盖新增五项；JUnit 为忽略目录 scratch/organization-sync/p3-models-regression.xml |
| 最终新模型、完整状态、迁移保留与 ownership 组合 | 199 项通过，21.43 秒；包含新增五项边界测试，JUnit 为 scratch/organization-sync/p3-models-final.xml；与上列重叠不累加 |
| 新增核实/摘要负向测试红灯 | 5 项失败、1 项通过，29 项 deselected；是预期功能失败，不标为成功 |
| `uv run --env-file ../../../../.env pytest src/modules/integration/tests/test_sync_state.py -q -x -o addopts='--strict-markers --tb=short'` | 最终状态文件 35 项通过，15.50 秒；随机测试库 |
| `uv run ruff check .` / `uv run ruff format --check .` | 通过，516 文件格式符合要求 |
| `uv run --env-file ../../../../.env python manage.py check` / `makemigrations --check --dry-run` | 通过，0 问题、无漂移；原库未 migrate |
| `pnpm api-client:generate` / `pnpm contracts:check` / `pnpm typecheck` | 通过；本批无新 HTTP DTO/路由，原部门选项契约差异保留 |

上述命令均在隔离工作树实际执行。Pytest 使用随机 POSTGRES_DB，仅迁移受保护测试库；完整迁移演练保留旧 JSON、ID、状态、部门映射、Permission/ContentType ID，不创建配置或人员映射。已解析两份 JUnit，分别 835 / 199 tests，failures/errors/skipped 均为 0。契约二次生成 SHA-256 无变化；最终 Ruff、Django check、迁移漂移、git diff --check 通过。主目录仍为 main@6bbe916，两个未跟踪计划/spec 保留。本批不重跑前端页面 Vitest、build、Playwright、Docker 或真实飞书/TOS；无前端生产文件新增修改，不宣称页面或真实同步已验收。

后端相关组合命令（工作目录 apps/erp-server；先设置随机 POSTGRES_DB）：

```powershell
uv run --env-file ../../../../.env pytest src/modules/integration/tests src/modules/organization/tests src/modules/hr/tests src/modules/iam/tests tests/test_sync_permissions.py tests/test_sync_permission_migrations.py tests/test_integration_authority.py tests/test_model_ownership.py tests/test_service_boundaries.py tests/test_module_boundaries.py tests/test_directory_accounts.py tests/test_permission_conversion.py tests/test_permission_converter_coverage.py tests/test_sso.py tests/test_identity_preflight.py tests/test_organization_scope.py tests/test_organization_write_scope.py tests/test_department_write_scope.py tests/test_granular_hr_organization.py tests/test_granular_settlement_migrations.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p3-models-regression.xml
uv run --env-file ../../../../.env pytest src/modules/integration/tests/test_structured_sync_models.py src/modules/integration/tests/test_sync_state.py src/modules/integration/tests/test_structured_sync_migrations.py tests/test_model_ownership.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p3-models-final.xml
```

**下一子批：受控批次/明细查询和映射维护，补齐操作范围、分页搜索及旧 JSON 写入口封闭；之后再做首次导入预览与逐项确认。** 原库、4175 和真实飞书均未部署，不把 P2/P3 整体标完成。

## 20. P3 受控查询、稳定映射与旧写入口退役（2026-10-12）

### 20.1 本批范围与接口

在 `codex/organization-sync-integration` 隔离工作树实现；不升级原库、不创建真实公司/配置、不重启 4175，不执行真实飞书读取、回写或审批。新增接口由 Ninja 生成契约，再生成 TypeScript Client；本批没有新增前端生产页面改动。当前工作树还包含第 17～19 节未提交改动，不能将累计 diff 都描述为本批新增。

路径统一前缀 `/api/v1/integrations/`：

| 方法与路径 | 行为 |
| --- | --- |
| GET `feishu/directory/batches` | 按可见明细过滤批次，`limit=20`（1～100）、`offset>=0`、`q<=128`；q 搜索可见明细标识/目标。保持原列表响应，不虚构全库 total |
| GET `feishu/directory/batches/{batch_id}` | 安全元数据、可见项状态计数、schema/config/version、read_only/restricted；无权限对象 404 |
| GET `feishu/directory/batches/{batch_id}/items` | items+total，范围在计数/分页前；支持 q、status、entity_kind。关联目标名称批量加载，不回传原始快照 |
| GET `feishu/configs/{config_id}/mappings/{kind}` | kind=persons/departments/positions；范围内映射搜索分页；返回明确目标、外部标识类型及映射/配置版本，不混用 user_id/open_id |
| PUT `feishu/configs/{config_id}/mappings/persons/{person_id}` | 必填 open_id、员工编号、config_version、target_version；可选 user_id/union_id；不是按姓名匹配，更不是开账号 |
| PUT `feishu/configs/{config_id}/mappings/departments/{department_id}` | 必填 external_id（open_department_id）、config_version、target_version |
| PUT `feishu/configs/{config_id}/mappings/positions/{position_id}` | 必填 external_value、config_version、target_version；external_value_type 固定 JOB_TITLE，允许不同职位保留同标题，但不自动选目标 |

三个 PUT 的 `expected_version`：新映射用 null，修改必须匹配现有映射版本。人员 target_version 是 assignment_version；部门/职位为 version。配置或目标/映射已变化返回 409；字段不合法 422，越界目标 404；保存后返回新的映射与配置版本。当前配置创建、候选目标选项和同步中心 UI 尚未交付，不能称已完成可操作的生产同步中心。

### 20.2 权限、数据范围与审计

- 只接入 `integration.view_sync`、`integration.manage_mapping`，其余六项保持 pending；目录现在 98 项，其中 92 integrated、6 pending。八项同步动作仍全部 manual-only，旧大权限等价转换不自动增加同步授权；管理员遵循既有粒度超级管理员规则，但 pending 动作也不能放行。
- 查看人员项/映射须 view_sync 与 hr.view_people 的范围交集；部门须 view_departments 交集。职位目前只有公司级领域权限，要求同步全量范围，任何同步对象 deny 都不能假装全量。
- 映射维护再叠加 manage_mapping 与对应 hr.edit_person / organization.edit_department / edit_position。每次读取即时授权，不接受调用者传入的旧范围快照；SQL allow 并集减 deny 在搜索、计数、分页前执行。
- 新结构化批次必须匹配当前有效配置的应用、允许租户和已确认单公司。未映射项不能按姓名、工号文本或 JSON 推断对象归属；只有该领域全量交集可见。历史 schema=1 无可靠结构化范围，仅全量交集读取允许应用/租户的安全元数据；NULL/空 app 只保留历史元数据，不据此确认应用或执行写入。显式其他应用不可见。
- 批次 summary 来自可见结构化项 GROUP BY，不使用历史 details.summary；原始 JSON、错误正文、手机号/凭证等快照不返回。当前公开 error_code 留空，安全错误码/逐项差异展示随后续预览和 Worker 补齐，不宣称诊断界面已完成。
- 映射不写人员主库、任职、LoginGrant、FeishuIdentity 或 UserPersonLink；已存在 SSO 的不同 open_id/user_id/union_id 或其他人员绑定冲突返回 409，不抢占身份。
- 部门/职位映射由 organization.services 公开写服务拥有，独立权限校验、版本及业务审计；integration 不跨模块保存组织模型。人员映射由 integration 拥有。结构锁、配置/目标/映射行锁和唯一约束防竞争，审计失败整体回滚。
- 审计 object_type 分别 feishu_person_mapping / feishu_department_mapping / feishu_position_mapping，避免三张表相同 PK 混淆；配置改版另记 feishu_sync_config。前后版本与身份标识摘要可追溯，人员摘要覆盖 open_id/user_id/union_id/员工编号，不保存标识明文或原始响应。
- 集成 PUT 同事务增加 config.version；组织独立公开服务增加授权版本。任务 7 的预览指纹必须同时包含配置版本、主数据/授权版本和各类映射版本/内容，不能只检查 config.version。

### 20.3 退役边界及回归调整

旧请求批次、JSON 人员/部门决策、导入确认、账号确认均返回 503，且不创建/修改批次、不派队列、不改主库/身份；无效或非交互主体拒绝。已排队旧 build_directory_preview_task 永久退役，不调用飞书、写 JSON 或重试。审批回调继续固定 503。保留历史记录和旧迁移，不伪造新明细、删除历史 JSON 或读取 JSON 决策当新写入证据。

原目录测试保留并转换为新约束：历史缺工号、重号、非活跃、任职差异的纯分类证据，以及旧入口/队列/上游调用零副作用。原账号 HTTP 测试不再期待旧 JSON 开通，改验 503、账号和批次均不变；IAM 内部既有开通核心规则仍有回归覆盖。**结构化新账号确认调用者仍未实现**，任务 7 必须以单独 provision 权限收口，不能从原广泛权限自动扩展。

TDD 已实际发现并修复：新查询缺权限接入；映射接口未实现；组织公开映射服务未独立审计；异常配置允许部门冒充公司；历史批次应用隔离缺失；SSO user_id/union_id 不一致仍能映射；仅更新可选身份标识时审计摘要未变化。测试 fixture/import 初始错误单独修正，不将 fixture 错误充作有效业务红灯。回归首轮 495 通过/2 失败，失败为权限接入状态旧断言和遗漏导入；修复后执行扩大范围组合及最终审计专项，不删除测试绕过失败。

### 20.4 实际验证与下一步

所有 Pytest 在隔离工作树使用随机 POSTGRES_DB，仅创建/迁移一次性受保护 PostgreSQL 测试库。完整组合：

```powershell
uv run --env-file ../../../../.env pytest tests/test_sync_queries.py tests/test_sync_mappings.py tests/test_sync_permissions.py tests/test_sync_permission_migrations.py tests/test_integration_authority.py tests/test_directory_accounts.py tests/test_granular_hr_organization.py tests/test_granular_project_operations.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_permission_conversion.py tests/test_permission_converter_coverage.py tests/test_organization_scope.py tests/test_organization_write_scope.py tests/test_department_write_scope.py tests/test_sso.py tests/test_identity_preflight.py tests/test_model_ownership.py tests/test_module_boundaries.py tests/test_service_boundaries.py src/modules/integration/tests src/modules/organization/tests src/modules/hr/tests src/modules/iam/tests -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p3-query-mapping-final.xml
uv run --env-file ../../../../.env pytest tests/test_sync_queries.py tests/test_sync_mappings.py tests/test_sync_permissions.py tests/test_service_boundaries.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p3-query-mapping-verified.xml
```

| 实际验证 | 结果 |
| --- | --- |
| 扩大范围后端组合 | 951 项通过，311.57 秒；含迁移保留、SSO、组织/人员范围、权限转换、模型归属和服务边界 |
| 最后身份标识审计及异常配置公司类型校验修正后专项 | 78 项通过，24.20 秒；与前者重叠，不累加。摘要变化、部门冒充配置公司的测试均实际先失败后通过 |
| Ruff check / format check | 通过；全量格式涉及 522 文件；未关闭规则或排除新文件 |
| Django check / makemigrations --check --dry-run | 通过，0 问题、无模型漂移；本批无新增 Migration，不改写旧迁移 |
| pnpm api-client:generate / contracts:check / typecheck / lint | 通过；契约与生成客户端相符，前端仍可以编译引用 |
| 串行代码复核 | 检查范围交集/否决、配置归属、身份不抢占、组织服务归属、版本锁、审计及退役任务；不是独立代理/第三方评审 |
| 未执行项 | 原库升级、4175 部署、前端页面 Vitest/build/Playwright、Docker 及真实飞书/TOS；不将上述标成通过 |

下一步：任务 7 先实现新 schema=2 的首次导入预览，增加配置版本快照、完整读取证明、稳定 ID 差异分类和预览摘要；再分批做人工逐项决策、导入确认/Worker和独立账号确认。随后任务 8 替换同一同步页面，继续原库显式回填与发布门槛。原库未建公司节点、未确认真实配置/映射、后续权限未接入，P2/P3 整体仍未完成。

本批未提交、推送或合并。主目录复核为 main@4217ede（其他工作的新提交），本批未覆盖其内容；原两个未跟踪计划/spec 保留。

## 21. P3 结构化只读首次预览子批（2026-10-12）

### 21.1 实际交付与不执行边界

在现有 `codex/organization-sync-integration` 隔离工作树实施，不升级原库、不写真实公司/员工数据、不重启 4175。本批只生成读取证据和差异预览，不执行导入、任职修改、账号开通、飞书回写或审批，不将配置从 INITIALIZING 切换为 ERP 权威。前端同步中心和导入确认未交付，旧 JSON 编辑/确认/账号入口及旧 build_directory_preview_task 仍退役；审批回调保持 503。

复用同一 POST `/api/v1/integrations/feishu/directory/batches`，Session + CSRF，严格结构化请求：

```json
{
  "config_id": 1,
  "config_version": 1,
  "idempotency_key": "directory-preview-20261012-1"
}
```

配置必须是当前应用、允许租户、已确认单公司、有效配置且 read_enabled=true；默认读取仍关闭。初始模式 INITIAL、已有 ERP 权威模式 DIFF。本子批没有配置管理 UI，也不自动创建、启用真实配置。客户端不能提交自报快照、公司或授权范围。

事务创建批次并记录配置版本、授权修订、主库/映射指纹；提交后投递 read_directory_preview_task。同配置、发起人、幂等键重放返回同批次且不重复投递，不同配置版本重用键返回 409。若前一次因队列失败已 FAILED，重放不会伪装成功或隐式重试，需创建新预览请求。

batch GET 新增 config_version 和 preview_digest，items GET 新增 classification 与固定白名单错误码。现有列表、详情和明细查询继续按同步与 HR/组织范围交集过滤，原始响应/快照/错误正文不返回。preview_digest 只在完整读取交集下公开；当前所有预览仍 read_only=true，不能据 READY 推断已导入或允许确认。

### 21.2 完整性、分类与性能

- 分页每页必须包含 items 列表及真正布尔 has_more；拒绝缺字段、错误类型、重复游标。scope 必须包含 department_ids/user_ids/has_more；显式授权人员批量回包必须完整对应请求，不能以其他部门查询中曾出现掩盖漏回。
- 两次读取授权集合必须一致；可选 user_id/union_id 在分页/详情间变化也拒绝。快照须部门父链闭合、无循环，人员部门指向已读取节点，显式授权用户不能漏回。尚未实现 group 展开，非空 group_ids 直接 snapshot_incomplete，而不是声称全量读取完成。
- 只保留人员和部门预览所需字段白名单，不保存手机号、Token 或完整响应。batch.details.scope_proof 仅保存完整性标记、授权与返回数量、规范化 scope SHA-256，纳入预览摘要；不保存原始 scope ID。该 JSON 是非权威追溯证据，不能用于查身份、授权或取代结构化映射。
- 分类为 NEW / UNCHANGED / CHANGED / CONFLICT / NOT_VISIBLE。按明确映射 ID，不按姓名绑定；工号缺失/重复、已有同工号无映射、身份标识冲突、未知公司、停用目标、多个部门或任职候选、职位标题多重映射都不能自动 IMPORT。已有 SSO 的 open_id/user_id/union_id 均检查冲突，union_id 单独相撞也不会误判新人员。
- 已有映射本次未出现仅 NOT_VISIBLE/KEEP，不停用、离职、删除或清空主档；外部 INACTIVE 单独冲突，不直接更新员工就业状态。待人工决策和后续领域服务处理。
- 生成全快照要求 preview_sync、view_sync、hr.view_people、organization.view_departments 全量范围且无 deny，以及 organization.view_positions=all。局部生成尚未支持，不能借飞书应用全量读取绕过操作者权限；现有查询仍支持局部范围。
- 分类和校验在结构锁内批量读取关系，标量逐项 clean_fields，数据库继续执行 FK/CHECK/唯一约束；不逐项 full_clean 反复加载同一批次/配置。性能测试比较 3 项与 33 项的 SQL 增长，不依赖与夹具无关的固定绝对阈值。

### 21.3 Worker、失败和恢复

专用 Worker 用短事务领取 PENDING→READING，在事务外调用只读飞书客户端，再短事务原子保存全部明细和 PREVIEW。外部读取前、保存前重新检查发起人 active、即时授权、配置版本/归属、权威模式、授权修订、主库及各类映射内容/版本。配置或主数据改变标 preview_expired，撤权或停用标 authorization_changed，不留下半批明细。重复 Worker 或过期版本不能重写已完成/失败批次。

投递异常在提交后将新批次标 FAILED/queue_unavailable 并记安全失败记录，不让 PENDING 永久悬挂，也不反向宣称创建事务回滚。未知异常仅 preview_failed，不将敏感正文和 traceback 写入批次/API。预览、请求和失败有独立业务审计；保存审计失败则整个明细保存事务回滚。

recover_directory_previews_task 已注册到 Celery Beat 每 60 秒扫描一次，每次最多 100 项，关闭超过 15 分钟的 PENDING/READING 新协议只读批次，标 preview_timeout。stale_seconds 最低 300 秒；扫描只关闭并留痕，不重发、不导入。Worker max_retries=0，避免失败读取悄悄生成新的确认依据；真实 Broker/Beat 调度尚未启动验证。恢复返回候选扫描数量，不是业务成功数量。

八项独立同步动作中 view_sync/manage_mapping/preview_sync 已接入；目录共 98 项，93 integrated、5 pending。其余 confirm_import/confirm_writeback/retry_sync/view_approval_events/provision_directory_accounts 仍 pending；八项均 manual-only，不从旧广泛权限自动扩展。

### 21.4 Migration 与验证

新增 integration `0006_directory_preview_evidence`：可空 config_version、可空 request_key，配置+发起人+请求键条件唯一；item.classification 枚举及 CHECK。历史字段保持 NULL/空分类，不伪造历史版本或来源。原迁移、原表名及历史基线不改写。原库未执行该迁移；隔离随机测试库已完整执行迁移图。未来 Inbox 迁移需按实际下一可用序号创建，不能覆盖已占用 0006。

TDD 先实际发现分页字段缺失仍被当末页、授权用户漏回、scope 变化、group 未展开、失效配置让批次悬挂、未知公司/停用目标未正确分类；后续审查再以失败测试确认 scope 证明未保存、缺部门 scope 被判完整、union_id 相撞被判 NEW。已针对原因修复，不删除测试、不关闭检查。

完整组合回归首轮 803 通过/1 失败：模型归属测试未登记本迁移两个已批准新增字段。只更新新增字段白名单，历史字段与迁移 hash 校验仍保留；修复后扩大组合 930 项全部通过。收尾补强后的最终受影响专项另跑 372 项全部通过，与扩大组合重叠，不累加为新覆盖数量。

| 实际检查 | 结果 |
| --- | --- |
| 扩大范围后端组合 | 930 项通过，289.46 秒；包含 SSO/身份、权限与转换、任职/组织范围、迁移和模块归属；日志 scratch/organization-sync/p3-preview-final.xml |
| 收尾修正后的最终受影响专项 | 372 项通过，55.21 秒；预览、范围查询、映射、模型归属、全部 integration tests；日志 scratch/organization-sync/p3-preview-reviewed.xml |
| Ruff check / format check | 最终均通过，526 文件格式一致；归属测试注释长度/换行曾被检查检出，修正后重新验证，没有忽略规则 |
| Django check / makemigrations --check --dry-run | 0 问题、无模型漂移；未执行原库 migrate |
| pnpm api-client:generate / contracts:check / typecheck / lint | 通过；内部完整性补强不改变对外 Schema，收尾再核对生成契约 |
| 代码复核 | 串行检查权限交集、配置/身份边界、完整性、指纹、状态/失败恢复、SQL 增长和审计；不是独立代理/第三方审计 |
| 未执行 | 真实飞书/TOS、真实 Broker/Beat、原库升级、4175 部署、前端同步页面、Vitest/build/Playwright/Docker；不标为已验收 |

最终专项实际命令（后端目录；POSTGRES_DB 为随机受保护测试库）：

```powershell
uv run --env-file ../../../../.env pytest tests/test_directory_preview.py tests/test_sync_queries.py tests/test_sync_mappings.py tests/test_model_ownership.py src/modules/integration/tests -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p3-preview-reviewed.xml
```

下一批：结构化逐项人工决策和确认前过期校验；再实现受控导入/业务写 Worker，首次初始化权威切换和独立账号确认。前端同步中心随后切换同一路由；P2/P3 整体仍不标完成。本批未提交、推送、合并或发布，不覆盖主目录其他任务改动。

## 22. P3 人工逐项决策与确认准备检查子批（2026-10-12）

### 22.1 实际交付与权限边界

继续在 `codex/organization-sync-integration` 隔离工作树实施。新增严格人工决策和只读准备接口，均处于同一 `/api/v1/integrations/feishu/directory/batches` 下；没有新增导入旁路，也没有真实业务导入。主目录、原 PostgreSQL、4175 服务不修改，不创建真实公司、人员、任职、LoginGrant 或账号，不切换 INITIALIZING 权威，不投递导入任务、不回写飞书。真正 confirm/accounts 与审批回调仍为 503，confirm_import 等五项权限仍 pending。

- `PATCH .../{batch_id}/items/{item_id}/decision` 使用结构化明细主键，不使用 open_id 改 JSON。旧 `items/{open_id}` 仅保留永久 503 的退役墓碑并标记 deprecated，不执行旧协议、不自动转换、不增加兼容导入逻辑。
- `POST .../{batch_id}/preflight` 是只读确认准备检查，**不是**真正导入确认或可缓存授权。即使 preparation_passed=true，execution_enabled/can_confirm 固定 false，仍明确返回 import_not_implemented；真正执行下一批再实现、再次鉴权并经 HR/组织公开服务。
- 两者要求 manage_mapping/view_sync/人员/部门完整读取交集且无 deny，以及公司职位读取 all。当前不支持局部目标决策；局部映射维护和查询保持原范围，不因应用全量授权而审阅未知对象。
- APPLY 检查对应创建/修改领域权限；人员姓名修改与跨部门/职位任职调整分别检查 edit_person/change_primary_assignment，部门编辑与父级调整分开检查，职位创建/编辑使用独立动作。保留/跳过不产生领域写，不要求无关创建权限。
- 准备检查额外解释当前配置的独立 confirm_import 范围和领域写交集。IAM 对 pending confirm_import 的对象范围只供解释，不开放执行；局部 people/department deny 不能被 all 标签压平。目录仍 98 项、93 integrated/5 pending，不因为检查 API 已交付而宣称导入已接入。

### 22.2 决策、审阅与过期行为

决策请求示例（全部值先从当前批次/明细读取，不可复制旧版本）：

```json
{
  "expected_version": 3,
  "item_version": 1,
  "preview_digest": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "decision": "APPLY"
}
```

`decision` 仅 APPLY（接受预览变更）、KEEP（保留本地，不处理上游差异）、SKIP（跳过）。客户端不能提供新姓名、员工编号、公司、部门、职位或自报载荷。未映射冲突须由既有稳定 ID 映射维护接口显式处理后重新预览，不按姓名猜测；冲突项只能 SKIP，不能 APPLY 或以 KEEP 伪装冲突解决。UNCHANGED/NOT_VISIBLE 只能保留或跳过，NOT_VISIBLE 不离职/停用。

每项一次决策，不允许静默覆盖；纠正选择需重新生成预览。操作记录 decision、decided_by、decided_at 并递增明细及批次 version、重新计算 preview_digest；同事务写安全业务审计，审计失败回滚全部。两并发使用相同旧版本提交只有一个成功，另一个 409；成功记录和审计均只有一次。

明细 GET 与决策结果新增 before_values/proposed_values 强类型投影：姓名、工号、部门 ID、职位 ID、上级部门 ID 白名单；供审阅待导入人员和字段差异，不返回原始快照、phone、user_id/union_id 或任意 JSON。只有完整领域读取交集获得候选投影；局部范围投影为 null，未知目标不可见。冲突项不返回不合法候选目标 ID。这里的投影是差异证据，不是身份绑定或业务主库。

在结构事务锁、批次/配置/明细行锁内复核：schema=2、INBOUND、PREVIEW、版本、摘要、配置/应用/租户/权威模式、发起人当前有效读取权限、授权修订、当前主数据和映射内容/版本、scope 完整性与逐项 payload。新的摘要还绑定 batch ID/direction、外部 ID、明细版本、before 指纹、决策操作者与时间；before/after/ID/version 任意变化拒绝 409。

主库摘要包括业务日期，因为主任职按 effective_from/effective_to 与业务时区的当前日期解释。跨业务日需要重新预览，不能用前一天的任职依据确认。每次决策返回新版本和摘要，下一项必须使用新值；旧项版本、旧 batch version、旧摘要或基础变更均返回 409，无法缓存为后续执行凭证。

准备检查请求仅 expected_version + preview_digest。阻塞码为 conflicts_unresolved、decisions_incomplete、no_changes、confirm_permission_missing、domain_permission_missing，并始终附加 import_not_implemented。READY 是分类器建议，不是人工确认；有变更项必须显式 APPLY，未决策不能通过准备检查。纯 KEEP、全 SKIP 或零变更返回 no_changes，不称成功导入。全批审阅版本只是技术前置检查，未来真正确认/Worker 仍须检验领域业务约束、自我提权、任职影响、幂等与目标版本。

### 22.3 Migration、代码边界与实际验证

新增 integration `0007_directory_item_decisions`：decision 默认空、可空 decided_by PROTECT FK 和 decided_at，CHECK 保证决策/操作人/时间同时为空或同时存在。不会把旧 READY 追认为人工同意；迁移测试保留已有明细 ID、版本、载荷和原字段值。历史 Migration 不改写，原库未执行迁移。

实现拆成 directory_guard（证据核验）、directory_write_scope（权限交集）、directory_resolution（决策和准备），API 只做 DTO/路由，services 显式公开；跨模块只读和公开服务调用，不跨模块写 Model。查询投影、指纹和审计白名单分别维护；没有把逻辑塞进巨大 API 文件。

TDD 先验证新协议缺失；补强测试先发现外部 ID 未纳入摘要、未知人员缺审阅字段、跨业务日未过期，修复后重新验证。首轮扩大专项 42 项通过但有线程连接清理警告；并发测试 finally 改为关闭本线程连接，后续扩大/最终专项均无该警告。格式检查曾检出两处混合换行，修复并重新跑全量 Ruff，不排除文件或关闭检查。

| 实际检查 | 结果 |
| --- | --- |
| 扩大后端组合（审阅字段/业务日期收尾补强之前） | 1,043 项通过，376.30 秒；含真实 PostgreSQL 并发决策、SSO、权限转换/范围、HR/组织、迁移/归属与服务边界；p3-decision-final.xml |
| 收尾补强后的最终受影响专项 | 417 项通过，93.39 秒；两组有重叠，不累计；包含本批 44 项决策测试、预览、查询、映射、模型归属、全部 integration tests 与决策迁移；p3-decision-reviewed.xml |
| Ruff check / format check | 最终均通过，535 文件格式一致 |
| Django check / makemigrations --check --dry-run | 0 问题、无模型漂移；只生成新迁移，不执行原库 migrate |
| pnpm api-client:generate / contracts:check / typecheck / lint | 最终均通过，已导出并重新生成所有新增 DTO/接口；既有前端可编译引用，未开发同步中心页面 |
| 串行代码审查 | 复核权限/deny、稳定标识、证据绑定、版本锁、零写入、审计回滚和保留迁移；不是独立代理或第三方审计 |
| 未执行 | 真正导入/账号确认、真实飞书/TOS/Broker/Beat、原库升级/4175 部署、前端 Vitest/build/Playwright/Docker，不标为通过 |

最后专项实际命令（后端目录，POSTGRES_DB 为随机受保护一次性测试库）：

```powershell
uv run --env-file ../../../../.env pytest tests/test_directory_resolution.py tests/test_directory_preview.py tests/test_sync_queries.py tests/test_sync_mappings.py tests/test_model_ownership.py src/modules/integration/tests -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/p3-decision-reviewed.xml
```

下一批：同一批次真正导入确认协议及受控 Worker，逐项调用 HR/组织公开服务、幂等、失败留痕和首次权威唯一切换；不能仅把 preflight 的 can_confirm 改 true 或直接写其他模块 Model。独立账号确认、同步中心前端随后实施。原库显式 ID 回填及发布仍须单独确认。本批未提交、推送、合并或发布。

## 23. P3 HR 受控单人导入前置（2026-10-12）

本批补齐 `hr.services.import_directory_person`，不是开放同步确认入口。明确公司、人员 ID、员工编号、旧值和任职版本；新增遇到既有工号直接拒绝，不按姓名匹配，不抢占身份。人员、公司归属、主任职、幂等回执与审计在同一事务内完成，失败整体回滚。

姓名变更检查人员编辑权限；实际部门/职位变更才检查调岗权限及授权影响预览，保留禁止自调岗等守卫。撤权后的幂等重放仍须重新授权；重放返回原执行结果，不恢复后来人工修改的任职。通讯录不覆盖主管、生命周期或就业类型，不创建登录用户、授权名单或飞书身份。

新增 `hr/0015_directory_person_import_receipt`，只建立技术回执表，不回填历史业务。迁移测试验证既有人事记录保留。仅在随机、受保护 PostgreSQL 测试库验证；原库未升级，4175 未重启。无新增 HTTP/DTO，契约检查通过；`confirm_import` 仍 pending，`can_confirm/execution_enabled` 仍 false，旧确认入口仍隔离。

验证：最终后端组合 804 项通过，178.81 秒，包含真实 PostgreSQL 并发、权限、任职、迁移、模型归属与服务边界。Ruff check、540 文件 format check、Django system check、迁移漂移检查和 contracts:check 通过。最终回归证据见 `scratch/organization-sync/p3-domain-reviewed-final.xml`；该文件为本地测试产物，不提交。回归中修复了姓名修改测试错误前提，以及事务测试 flush 后权限数据迁移不会重跑的夹具隔离问题；不删除失败测试、不放宽生产权限。未执行真实飞书/TOS、Broker/Beat、前端或部署验收，不将领域服务测试称为同步闭环通过。

下一批接入严格批次确认凭证和逐项 Worker，处理执行自身推进版本与初始证据的区别，保留成功项幂等、失败留痕和唯一权威切换。尚未提交、推送、合并或发布。

## 24. 本地分批提交与剩余工作（2026-10-12）

用户授权将积累的组织同步改动按依赖拆分提交，不推送、不合并、不升级原库。五批分别为：IAM 权限及受限集成主体基础；组织局部维护与结构化同步后端/契约；HR 单人导入服务；组织维护前端及测试；设计、开发与升级说明。提交属于同一依赖栈，不意味着每个中间提交可以独立部署；发布仍须完整迁移图和原库升级门槛。

| 批次 | 本地提交 | 内容 |
| --- | --- | --- |
| 1 | `332bc9f` | IAM 权限及受限集成主体，含历史权限迁移测试修复 |
| 2 | `00eae09` | 组织局部写、结构化同步模型/映射/预览/人工决策、旧入口隔离、契约及客户端 |
| 3 | `483b7d3` | HR 原子单人导入、不可变回执、并发与迁移测试 |
| 4 | `83a7034` | 组织维护前端的范围选项、组件和浏览器测试 |
| 5 | 本节所在的文档提交 | 设计、计划、升级证据及剩余事项；避免在文档中自引用未知提交 SHA |

### 24.1 还没完成的内容（按推荐顺序）

1. **P3 批次导入确认与业务写 Worker**：严格确认凭证、逐项领域服务调用、租约/有限重试/失败记录、成功项幂等和首次初始化唯一权威切换。现有 preflight 仍固定禁止执行；HR 单人服务没有 HTTP/Worker 调用者。
2. **P3 独立账号开通确认**：明确 IAM 授权、身份冲突及版本重检，不把导入人员等同开通账号。
3. **P3 单一同步中心页面**：批次/差异/映射/人工决策/确认/失败展示，替换旧 JSON 页面协议；补真实后端联通的完整闭环。组织维护 UI 已有，不等于同步中心已交付。
4. **P4 审批安全闭环**：验签/解密、防重放、可信 Inbox、当前审批详情读取、异动幂等、生效日期、离职访问撤销与补偿；入职定义和离职最后工作日边界仍需确认。未验签回调继续 503。
5. **P5 ERP→飞书受控回写**：字段白名单、预览/确认、外部旧值比对、结果未明核对、重试/对账、授权撤回与审计，不开放无人确认覆盖。
6. **P6 机器人与真实集成验收**：真实用户上下文、卡片单次凭证和即时授权，真实飞书读取/审批/允许字段回写、Broker/Beat 和发布回归分别验收。
7. **原库发布与 main 集成**：公司初始化、明确 ID 清单回填、历史 app_id 映射核对、约束收紧及权限切换；备份恢复/升级演练后另获授权，最后再推送合并并部署。不得把本地提交或测试库迁移当成原库升级。

当前同步权限只有 view_sync/manage_mapping/preview_sync 三项接入，confirm_import/provision_directory_accounts/confirm_writeback/retry_sync/view_approval_events 五项仍 pending。P2/P3 整体仍未验收，原库与 4175 不受本次提交影响。主目录 main 的其他任务改动不纳入本分支提交。

### 24.2 本次验证范围

前端 lint、typecheck、35 项相关 Vitest、build、OpenAPI/客户端重新生成与 contracts:check 通过。构建仍有既有大于 500 kB 的 chunk 警告，不隐去。组织页面 Playwright 4 项通过，使用独立临时端口和 mock API，不是完整真实集成验收；临时服务已关闭。默认 smoke 启动命令第一次因 Windows 保留 18080 端口失败，换独立入口后重跑，不修改系统端口保留规则。

后端提交前全量第一次到 945 项通过时发现旧 API 测试仍期望泄露历史 JSON。按新版安全协议保留测试并覆盖无权限拒绝、有权限安全元数据及原记录不变；修复后的接口/范围专项 25 项通过。第二次全量到 1,849 项通过时，历史归属迁移测试在旧结构上加载最新 User 全字段，因新列不存在而失败；改为只读取历史权限校验所需字段，保留原正反迁移、权限 ID、表和数据断言，不修改历史迁移或生产服务。

随后从实际 collect-only 顺序提取剩余 333 项所在的 49 个文件，并加入两处修复相关文件及 HR 导入测试重新验证。证据为 `scratch/organization-sync/p3-batch-commit-backend-final.xml`（第二次全量中断）和 `p3-batch-commit-tail.xml`（修复后尾部/相关验证）；不把中断日志标为全量通过，不累计有重叠的测试数、不提交测试产物。完整单轮全量仍需在最终合并前重新执行。Ruff、Django check、迁移漂移检查通过。真实飞书/TOS、同步执行、原库升级和完整后端联通浏览器闭环未执行。

修复后的尾部/相关组合实际 **556 项通过，508.04 秒**。两份 JUnit 按 `classname + name` 去重、后续结果覆盖前次结果，共覆盖当前 collect 的 **2,182 项，0 未通过项**；这是分段回归证据，不是完整单轮全量通过，也不以 1,849+556 相加夸大测试数量。未为测试速度跳过历史迁移、关闭校验或缩减断言。

## 25. 七步执行：主线对齐及导入确认 / Worker（2026-10-12，隔离开发）

主线对齐提交 `a88ee0d` 保留要求到期处理和目录预览恢复两项 Beat 任务；新增 annotation/0047 merge migration 连接两条 0046，未改历史迁移。对齐测试：后端 310 项、前端相关 93 项通过。

第 1 步增加 integration/0008 技术确认和逐项结果表，不新增人员/组织主库。确认接口要求版本、摘要和幂等键；不接受客户端快照、无参数旧请求或 schema=1。当前权限 `integration.confirm_import` 已有真实 HTTP/Worker 调用者，另外四项仍 pending。部署开关 `FEISHU_DIRECTORY_IMPORT_ENABLED` 默认为 false，原库未迁移前不得启用。

Worker 每项一个本地短事务，经 HR/organization 公开服务写入，再在相同事务维护明确映射与结果。初始同意摘要与可变执行检查点分开；自身写入推进配置/主库/授权修订，外部修改和撤权不能自动追认。批次租约防并发，成功项不重写。最后一项与唯一 ERP 权威切换共用事务；零项、失败、部分失败不切换。人员导入不创建 User/LoginGrant/登录身份。

Broker 请求位于提交后且不持数据库事务；每凭证最多投递四次。Beat 仅恢复排队故障或过期 Worker 租约，不自动重试永久业务冲突。失败/部分失败批次需显式取消后新建预览；取消不删除成功数据、不篡改原始同意，也不借旧版本继续导入。关闭导入开关后，具备完整当前权限的操作者仍能取消未完成批次。

已验证：后端扩大回归 348 项通过（85.23 秒），收尾专项另行记录于七步执行计划；两组有重叠，不累计。Ruff check/format、Django check、迁移漂移、OpenAPI 导出、TypeScript Client 生成、contracts:check、前端 typecheck/lint、旧页面 7 项 Vitest 通过。旧页面测试使用 mock，只说明既有组件未破坏；统一同步中心和真实后端 HTTP 浏览器闭环仍待第 3 步，不能称旧页面可以操作新协议。

未执行：真实飞书通讯录/审批/回写/机器人、真实 Broker/Beat 执行、原库升级及 4175 部署、全量单轮回归和最终 main 合入。用户已确认离职为最后工作日，次日北京时间零点撤权；暂无真实测试对象与公网 HTTPS 接入地址，事件密钥未配置，回调继续 503，回写保持关闭。本节不是发布放行证明。

## 26. 七步执行：独立账号确认（2026-10-12，隔离开发）

新增 iam/0017 账号命令回执、integration/0009 账号确认与回执关联，不增加重复人员主库或逗号拼接 ID。账号选择最多 100 个明确人员 ID，必须来自本批成功导入或本批一致映射；不存在、越权、跨租户和缺失映射拒绝。预览不写数据，确认绑定人员列表、批次版本、配置、主数据、授权修订及账号指纹；不接受客户端姓名、工号、open_id 等外部身份。

IAM 单人公开服务自行检查独立 `iam.provision_directory_accounts` 权限、人员读取范围、稳定映射、当前主任职及身份冲突。新 User 无可用密码、staff/superuser 或额外默认角色；账号、登录身份、人员关联与回执同事务，审计失败全部回滚。停用账号、离职/待离职人员和系统主体不自动恢复或转成员工。全选已开通项无新确认动作；同一请求幂等重放只返回原执行证据并标 replayed，不恢复后来变更的数据。

`FEISHU_DIRECTORY_ACCOUNTS_ENABLED` 默认为 false，IAM 命令与 HTTP 都检查该开关。GRANULAR 模式的旧 raw-records 开通服务明确退役，原粗粒度授权不得绕过独立确认。对应同步权限已有真实调用者；confirm_writeback/retry_sync/view_approval_events 仍 pending。旧 JSON 前端未替换，不能用旧按钮操作新协议。

回归：相关后端 394 项通过（81.41 秒），收尾账号专项 23 项通过（43.68 秒），两组重叠不累计；Ruff check/format（559 文件）、Django check、迁移漂移、生成契约/客户端、contracts:check、typecheck 通过。测试使用独立 PostgreSQL，包含真实事务/并发和 HTTP 路由；飞书和 Broker 在测试边界 mock，不称真实 SSO/消息验收。原库未升级、未启用账号开关、未修改正式人员和飞书。

## 27. 统一飞书同步中心（2026-10-12，隔离开发）

`/directory-sync` 保留路径，改为粒度授权的“飞书同步中心”。旧 JSON 人员选择/账号写界面退役；历史批次只显示安全元数据。配置查询不含凭证；差异支持安全字段前后对比、分页/搜索及版本化决策。导入准备证据在决策、配置变化和 409 时作废。执行批次短轮询，终态更新列表和权威源提示；撤权清空并停止轮询。不新增手动刷新按钮。

正式开关仍关闭。`pnpm test:e2e:sync` 使用 Pytest 自己的随机 PostgreSQL、随机本地端口和合成 Session，不操作 4175/原库；可用 `pnpm test:e2e:sync --env-file ../../.env` 在隔离 worktree 读取主 checkout 的本地连接配置，凭证不进入日志。拒绝外部 E2E_BASE_URL。飞书 HTTP 使用 MockTransport，缓存/队列使用本进程测试配置，不能算真实飞书、Redis、分布式 Worker 验收。测试会清理拥有的 Vite/临时会话；不要强停来代替正常退出。

验证：真实 HTTP/Playwright 1 项通过并复跑新入口；桌面与 393px 截图已检查。后端相关 315 项、前端 34 项通过，非总量累计；lint、强制 `tsc -b --force`、build、契约、Ruff、Django check/漂移通过。build 的既有大块警告仍存在。原库升级、真实 SSO/飞书、分布式 Worker 与全部单轮回归待后续，不是最终发布证明。

## 28. 第 4 步安全基础检查点（2026-10-12，未完成审批生效）

已核对官方 [事件接收与加密](https://open.feishu.cn/document/server-docs/event-subscription-guide/event-subscription-configure-/encrypt-key-encryption-configuration-case.md)、[审批 v1 实例事件](https://open.feishu.cn/document/server-docs/approval-v4/event/common-event/approval-instance-event.md) 和 [实例详情](https://open.feishu.cn/document/server-docs/approval-v4/instance/get.md)。不将 v1 外层 uuid/token/ts 误当 v2 header；采用原始字节签名、AES-CBC 官方解密向量及严格 PKCS7。提供签名时必须先验签后解密；无签名仅允许继续核验加密 URL challenge，不允许业务事件。App、租户、状态、时间窗、重复 JSON 键、体积、非法 Unicode 和类型均安全拒绝。解析器无入库副作用，语义摘要不等于持久化重放防护。

详情适配固定域名和 open_id 类型，核对实例/定义，限制表单和响应体积，不保留评论/附件，不记录表单或凭证。只有网络/429/5xx 为可重试分类；未实现 Worker 时不得称“重试闭环”。cryptography 50.0.1 已在锁文件中，本次仅声明直接依赖，未升级其版本。

旧原始 dict 入库/标准化实例写入、HR 转正/离职 raw payload 和占位任务已拒绝，不能以自报 verified 或同名/发起人推断改员工。保留旧场景测试，按退役协议改为无可信来源零写，新增安全正向/负向测试，不删除失败测试。历史数据和迁移未修改。

`FEISHU_EVENT_ENCRYPT_KEY`、`FEISHU_EVENT_VERIFICATION_TOKEN` 加入设置及空白模板，但真实 `.env` 没有生成/填入任意值。必须与飞书后台“事件与回调 > 加密策略”一致。Django/Nginx 回调仍强制 503；即使填写开发密钥也不能绕开未完成的接入。没有公网接入和真实测试对象，不修改正式飞书人员/部门，也不发机器人消息。

最后工作日次日北京时间零点的纯时间规则已实现并测试跨年/闰日。可信员工字段、调岗复合字段真实形状、Inbox 重放/租约、受限系统主体、HR 待生效记录和 IAM 定时/实时撤权尚未接通；不能把时间函数测试称为离职生效或撤权验收。当前 IAM 拒绝 LEAVING，不能提前写入此状态而违背最后工作日仍有访问权的规则。已向用户询问明确被变更员工字段，不按发起人猜测。

> 2026-11-28 更新：离职获批暂存为离职中（4da0fca2）后，对仍有已核验、未取消、未到访问截止的离职计划的人员保留现有权限：部门/岗位角色、数据范围、PMO 审核人、报价负责人、调岗操作人与招聘经理岗位资格持续到截止；本人发起新招聘需求所需的任职判断同样保留到截止，离职中的 PMO 截止前仍是新立项申请的审核人候选，截止后需重新分派（均经用户确认）。计划转人工核查（`REVIEW_REQUIRED`）不改变已接受的截止，同样保留。截止时由 `access_cutoff_at` 即时收回，不等定时任务。没有已核验离职计划的离职中仍按无效处理；新任职、开户、新主管、人员候选等新业务选择仍拒绝离职中；人员目录的任职状态也按新业务口径展示，离职中主管的在职下属截止前即为 `STRUCTURE_INVALID`（界面显示"组织结构待核对"）。用户选择保持现状，所选选项的说明是：借此提前提示调整这些下属的主管。其他模块按在职判断本人权限时使用 `iam.services.existing_rights_employment`。见 `apps/erp-server/tests/test_resignation_access_until_cutoff.py`。

> 2026-11-30 更新（用户决定，覆盖上一条中"开户"一项）：开户和账号就绪判断改按现有权限口径。有已核验离职计划的离职中人员，截止前可以开通首个账号，已有账号保持就绪；到 `access_cutoff_at` 即失效，开通返回 409。没有已核验离职计划的离职中人员仍不能开通。新任职、新主管、人员候选等其他新业务选择不变。见 `apps/erp-server/tests/test_directory_account_confirmation.py`。

### 实际验证记录

| 命令/范围 | 结果 |
| --- | --- |
| 依赖 `uv lock`、`uv sync --locked --dev` | 通过，锁仅增加直接依赖声明 |
| 安全基础最终组合（见执行计划） | 100 项通过，14.35 秒；非真实飞书调用 |
| 后端整轮首次 `pytest -q -x` | 890 通过后在过期 93 integrated 断言失败；修复为 95、明确剩余三项 pending |
| 后端整轮第二次 `pytest -q` | 2368 通过、4 失败、1 夹具错误、1 明确 opt-in 浏览器跳过；1013.19 秒，不记为通过 |
| 失败根因定向复跑 | 65 项通过，103.52 秒；含真实迁移路径/历史 ID 保留和独立账号并发，不改写 Migration |
| 前端整轮 `pnpm test:web` 首次 | 520 通过、1 异步断言失败；权限重读通知还未发生即断言次数 |
| 等待真实条件后 Vitest 整轮 | 59 文件、521 项通过，192.56 秒；仍断言恰好两次权限读取，不扩大超时或跳过测试 |
| Ruff check / format | 通过，573 文件符合格式；修复新测试导入顺序 |
| Django check / makemigrations --check --dry-run | 通过，0 问题、无漂移，本安全基础无新增 Migration |
| 根 lint / 强制 TypeScript 构建 / 契约生成检查 / Compose config | 通过；契约重生未出现差异 |

后端最后修复后尚未再次完整整轮执行，不能拼接专项结果称全量放行。项目 E2E 和独立迁移演练脚本仍有旧 90 项目录/旧公司任职夹具，未执行适配后的完整项目浏览器验收；同步中心验收不能代替它们。第 5～7 步未实施完毕，不推送/合 main，不升级原库，不改变 4175 服务；下一检查点需先确认审批变更员工来源。

可复跑的实际命令（以下在隔离后端 `apps/erp-server` 执行，env-file 指向主 checkout 的本地配置，不输出值）：

```powershell
uv run --env-file ../../../../.env pytest tests/test_approval_unverified_boundary.py tests/test_approval_callback_isolation.py tests/test_approval_event_verifier.py tests/test_approval_detail_client.py tests/test_resignation_timing.py src/modules/hr/tests/test_lifecycle_services.py src/modules/hr/tests/test_probation_service.py src/modules/integration/tests/test_approval_apply.py src/modules/integration/tests/test_event_ingest.py tests/test_service_boundaries.py -q -x -o addopts='--strict-markers --tb=short' --junitxml=../../scratch/organization-sync/step4-security-final.xml
uv run --env-file ../../../../.env pytest tests/test_directory_account_confirmation.py tests/test_sync_queries.py tests/test_granular_settlement_catalog.py tests/test_granular_settlement_migrations.py tests/test_sync_permission_migrations.py src/modules/hr/tests/test_company_assignment_api.py -q -x -o addopts='--strict-markers --tb=short' -o junit_family=legacy --junitxml=../../scratch/organization-sync/checkpoint-regression-fixes.xml
```

独立账号权限缺失回归在修复前确实失败，修复只恢复测试定义，不为任何人创建授权。已分批本地保存第 3 步 `ad9e0b2`、第 4 步安全基础 `e5911de`；不是全步骤发布或 main 放行。

## 29. 审批持久化、生效与真实读取（2026-10-13，隔离开发）

本节更新第 28 节的实现状态，不改写历史验收记录。增加 integration/0010～0015、hr/0016～0019 新迁移；保留原表、原 ID、登录绑定及历史任职。仅在拥有的测试库验证，原库未执行。部署必须完整迁移，不能在交叉模块迁移中间态启动服务。

### 身份及实际样本

- 转正使用表单唯一员工 contact；离职按用户明确确认的“申请人就是离职人员”取发起人。交接人不作为离职员工。拒绝多人、缺失、名称代替 ID 和不一致身份。
- 用户提供的“岗位变动申请”与旧“调岗”不是同一审批定义。当前配置使用 `BAAD6E8C-6B51-4F1A-A32D-A91499D2AC4F`，旧不明复合控件关闭自动解析。只处理“调岗”，其他申请类型需要另行确认。
- 依据官方查询按定义/时间范围查找实例，再核对用户指定流水号；链接数字 ID 不直接当原生实例编码。审批详情使用平铺控件模式，以获得明确的 open_ids 和 user_id，分别核对应用范围内稳定映射及工号。
- 部门、职位审批选项是文本，不能当部门/职位 ID。同步中心新增“审批选项映射”，由具备同步映射及对应组织编辑范围的操作者显式关联；修改检查配置、映射及目标版本，日志只保存来源指纹。
- 用户授权后已在 ERP 应用“司南测试”开通应用身份 `approval:approval:readonly`；后台显示已开通且当前修改均已发布。随后用 ERP 应用实际读取指定审批及通讯录成功，仅检查字段形状和稳定身份，不持久化样本正文，不对正式 HR 生效。

### 生效与失败处理

签名请求经公开接收服务自己核验，写入 scoped Inbox；事件去重与实例生效幂等独立。Worker 事务外读取，锁内复查当前实例、配置版本、人员映射、任职版本及受限主体。调岗共用 HR 任职写内核，跨部门还需部门转移权限，不通过 integration 直接更新 Person。

未来审批保留 WAITING，到期重新读取。转正保留员工编号；离职截止为最后工作日次日北京时间零点，IAM 每次请求及 SSO 都判断该边界，Worker 延迟不延长访问。到期执行关闭主任职、记录异动/历史，并通过 IAM 撤销账号与授权，保留身份关联。已到截止后反审进入 COMPENSATION_REQUIRED，包括 Worker 尚未应用的情况，不能自动恢复访问。首次收到已经过期的生效日期进入人工核查，不倒改历史。

每轮最多四次读取，成功接收与到期复核分别计数；累计尝试和失败回执仍保留。失败或过期租约可有限恢复；永久冲突/耗尽的 WAITING 由 HR 服务转 REVIEW_REQUIRED，保留离职截止，避免占满 100 条扫描窗口。系统人工核查审计使用专用动作，不冒充已撤权主体。

### 验证及仍关闭的入口

三项边界问题均先复现失败，再修复：截止后未运行 Worker 即撤回；100 条失败计划阻挡后续有效计划；第 4 次读取成功的未来审批到期无法再次领取。独立代码复核确认这三项已关闭。历史迁移测试改为逐项比较全部原有字段，另断言新证据字段为空且不伪造转正/离职记录，未删除测试或修改历史迁移。

已执行专项：安全/HR/映射/迁移组合 319 项通过（39.55 秒）；随后增加独立重试轮次，生命周期/模型归属 155 项通过（26.70 秒）。两组有重叠，不累计为全量结果。Ruff check、605 文件 format check、Django check、迁移漂移、OpenAPI/客户端重生和 contracts:check 均通过。

HTTP 回调及 Nginx 仍保持 503，`FEISHU_APPROVAL_PROCESSING_ENABLED` 默认 false；暂无公网 HTTPS 地址、与平台匹配的事件密钥及实际订阅接入验收。没有改写真实人员、发送机器人消息或进行 ERP→飞书回写。真实审批“读取成功”不等于平台回调和人事生效完整验收。第 5～7 步尚未完成，仍不得宣称七步全部完成或推送 main 放行。

### 本批整轮回归结果

| 实际命令 | 结果 |
| --- | --- |
| 后端 `uv run --env-file ../../../../.env pytest -q -o addopts="--strict-markers --tb=short" --durations=10` | 2447 通过、1 默认 opt-in 浏览器跳过，1333.39 秒；没有失败 |
| 根目录 `pnpm verify:frontend` | lint、typecheck、59 文件/523 项 Vitest、build 通过；Vitest 222.82 秒；保留既有大 chunk 警告及 jsdom 导航提示 |
| `pnpm test:e2e:sync --env-file ../../.env` | 真实 ERP HTTP/Playwright 1 项通过，8.0 秒；与后端整轮默认跳过项分开记录 |
| `pnpm api-client:generate`、`pnpm contracts:check` | 通过，重生结果一致 |
| `docker compose -f deploy/compose/compose.yaml config --quiet` | 通过；没有据此启动或升级原库 |
| Ruff check / format、Django check / makemigrations --check --dry-run | 通过，605 个格式检查文件、0 系统问题、无模型漂移 |

整轮通过后，将新增重试测试的合成时钟固定在最后工作日中午，避免夜间 CI 重试跨日；生命周期专项 22 项重新通过（25.55 秒），不改生产行为，Ruff 再次通过。桌面/393px 浏览器截图已查看，无页面横向溢出。主目录 main 此时存在另一项任务的试标/报价页面未提交改动，保留不纳入当前提交；本批仅在隔离分支本地保存：后端/迁移/契约 `809bce1`、映射 UI `af0e4f4`。未推送/合并、未升级原库或改动 4175。
