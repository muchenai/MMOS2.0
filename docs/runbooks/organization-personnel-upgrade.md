# 组织与人员任职升级操作说明

创建日期：2026-10-10；本次更新：2026-10-12。适用阶段：P0 / P1 开发与扩展批次、P2 读取范围首子批。P1 任职与部门/职位 HTTP、公开写服务、全局任职资格和页面已统一；P2 组织/人员/任职历史读取范围已实现。累计 P0/P1 已本地提交 `dc15e45`，本批 P2 尚未提交；未推送或合并、未升级原库、未执行真实公司回填。下方逐批记录按当时状态保留，不把历史未完成事项当作当前已发布事实。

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

随后串行开发本节；本节新增改动未提交、未推送/合并、未升级原库、未部署 4175，不创建真实公司、不执行 ID 回填。原主目录的两个未跟踪计划/spec 和恢复 stash 保留。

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
