# 项目管理 V1.0 操作与升级说明

## 交付范围

当前后端已完成 P4 本地试标闭环：维护人员和客户 → PMO 登记并提交需求 → PM 承接并维护独立申请 → PMO 审核 → 审核通过后创建项目并进入试标 → PM 登记结果 → 失败时 PMO 开始并确认复盘。申请承接、编辑、提交、撤回、PMO 强制撤回、审核退回、重新提交、审核通过、试标结果登记、结果纠正和复盘完成接口均已可用；前端试标详情提供结果登记、进入复盘和确认项目结束入口。

旧 `POST /api/v1/annotation-projects/projects` 仅为历史 V1 兼容入口：只有仍处于 `ACTIVE` 且未进入新需求池流程的兼容需求可以使用。进入 `AVAILABLE`、`CLAIMED` 或申请已提交等新流程状态的需求，调用旧入口会返回 409，且不会创建项目、申请或状态历史；不得用旧入口绕过承接和审核流程。

项目状态的冻结集合、完整转移矩阵和阶段门边界见 [项目生命周期与状态流转](../domain/project-lifecycle.md)。本手册只描述当前已开放的 V1 转移，不代表未来预留状态已经可操作。

历史兼容创建项目会直接进入「待试标」，不需要 PM 接单，也没有额外立项审批；新流程需求必须先承接、填写并提交独立申请，由 ERP 本地固定 PMO 审核通过后创建项目并进入「试标中」。当前仅实现试标资源推荐、借调和招聘的本地边界，不包含真实外部联调、产量、报价、验收、财务、薪资或 Agent 操作。飞书审批事件入口仍返回 503；飞书 SSO 登录入口不受影响。

密级仅记录和展示，**不构成保密分级访问控制**。不要因为填写了密级就上传只允许特殊人员查看的材料。

## 上线前检查

本次代码开发和测试不代表原数据库已经升级。升级须选择停写窗口，完成备份与恢复验证，按照以下顺序执行完整迁移图。

从仓库根目录进入后端，并确保终端注入的是已确认的目标数据库配置；不要输出含密码的连接配置。

```powershell
Set-Location apps/erp-server
uv sync --locked --dev
uv run python manage.py project_v1_preflight
uv run python manage.py migrate --plan
```

预检只输出表、问题类型、数量和记录 ID，不输出人员内容或原始 JSON：

- `schema_ready: false` 表示 V1 字段尚未安装，不等于数据已损坏。
- `issues: []` 只表示此次检查未发现已定义的回填问题，不等于迁移已经执行或业务验收通过。
- 存量项目和需求保留原记录，新加的 `is_legacy` 默认标记为历史数据。未完成明确回填前不进入新的项目闭环，不自动补造 PM、客户或需求。
- 无法确认项目归属的历史 JSON 下游记录会保守阻止作废；需先制定单独回填方案，不能通过删除历史记录解除阻断。

完成备份、停写和预检问题处理后，由发布操作者执行：

```powershell
uv run python manage.py migrate --noinput
uv run python manage.py initialize_project_roles
uv run python manage.py project_v1_preflight
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
```

新增迁移涉及 annotation、approval、hr、iam 和 audit，包含业务审计防 UPDATE/DELETE 的 PostgreSQL 触发器。不要只迁移单个模块后就恢复服务，也不要修改已经应用的历史迁移。

现有 Compose 的 ERP 启动命令自动执行 `migrate`；因此 `docker compose up --build` 属于实际升级，不应在没有升级准备时当作普通只读检查使用。

## 人员、登录和角色准备

员工不需要设置 ERP 密码。技术登录授权和人事档案仍是两个不同对象。

1. 按现有 [飞书 SSO 运维说明](feishu-sso.md) 预开通允许租户内的员工编号。
2. 员工完成真实飞书登录，建立有效的飞书身份。
3. 人员管理员维护员工编号、姓名、有效状态。
4. 身份关联管理员选择技术用户与对应人员。员工编号、允许租户及飞书身份必须一致；已占用的绑定不能覆盖，不按姓名或邮箱自动兜底。
5. 已有授权管理员在 Django 管理后台按职责分配角色。初始化命令只创建角色模板，不自动给任何用户提权。

| 角色模板 | 权限 | 用途 |
| --- | --- | --- |
| ERP Project PMO | `annotation.manage_all_projects` | 全部项目、需求、创建、改派、受限作废 |
| ERP Project PM | `annotation.view_project`、`annotation.change_project` | 已关联且有效人员查看自己当前负责的项目，编辑三个开放字段 |
| ERP Project Administrator | `hr.manage_people`、`iam.manage_person_links`、`annotation.manage_customers` | 人员、身份关联和客户基础资料维护 |

同一用户可以兼具角色。项目管理员模板不自动拥有全部项目管理权，PMO 模板也不自动拥有人员或客户维护权。

### PM 范围修复迁移

曾有名为 `PM` 的动态角色把 `annotation.manage_all_projects=all` 赋给整个部门，导致其成员虽有 `view_project=self`，实际仍可查看和修改全部项目。`iam.0008_repair_pm_project_scope` 修复已执行的本地库；尚未升级的库由 Django 选择 `iam.0008_safe_pm_project_scope` 替代迁移，只撤销 `PM` 的部门、职位等非个人“全部项目”绑定，保留 `PMO`、独立人员例外和明确的人员绑定。已应用的原迁移不得改写。

升级前完成备份，并检查 `PM` 角色下是否存在指定人员的 `manage_all_projects` 绑定；升级后用两名不同 PM 的真实有效身份分别核对项目列表、详情及修改权限，并核对 PMO 和指定人员仍可访问授权范围。权限解释中的单项 `view_project=self` 不足以证明隔离，应以业务接口计算出的最终项目范围为准。安全替代迁移不会恢复已被本地原 `0008` 删除的个人绑定；本地升级前检查结果是 0 条，其他已运行原迁移的环境必须结合升级前备份核对。

此修复是无登录操作人的数据迁移，不会伪造管理员身份写入 `BusinessOperation`。发布前必须把目标环境、执行人、时间、`PM` 角色 ID、受影响绑定与范围记录 ID、权限及作用范围、迁移前后数量和核验结果保存到受控发布记录；数据库的 `django_migrations` 记录与该发布记录共同提供追溯依据。此次运维变更不会出现在页面的“权限变更记录”中。后续通过权限管理页面调整授权仍按正常流程记录操作人、原因和变更前后配置。

指派 PM 不会自动创建账号、分配角色或建立用户人员关联。没有登录授权的有效内部人员可以被指派，但必须完成上述授权步骤后才能登录管理项目。

人员状态改为无效会取消普通 PM 的项目数据范围，**不等于注销该用户全部系统权限**。需要禁止登录时，还应按 IAM 停用授权流程执行；本期没有自动离职同步。

## 需求与项目使用规则

### 客户和编号

客户编号与项目编号前缀分别维护。前缀当前使用大写英文字母开头、随后可含大写字母和数字，最长 16 位，并且全局唯一。

项目编号由后端在创建事务内生成，例如 `ZJ202609170001`：客户前缀 + 上海业务日期 + 按前缀每日递增流水。流水至少四位，超过四位不截断；允许断号，不回收作废项目编号。修改客户前缀不会改变旧编号。

### 需求登记与创建项目

需求名称、客户、业务类型、密级必填；其余字段可选。人数为正整数，日期使用日期类型，是否接受兼职可为未确定。目标人效、目标准确率、每日工时等尚无统一计算口径的字段只作为描述，不自动核算。

一个需求允许创建多个项目。新流程的承接申请中，风险等级、创建用途和密级均可留空；原需求与申请快照仍须保留关联以追溯来源。历史兼容的直接创建项目接口仍要求填写用途。项目创建时选定需求和 PM，可选择一个一级父项目；不允许第三级项目。客户、业务类型和密级初始取自需求，申请中可调整密级。项目编号、需求来源、所属客户和父子归属创建后不能直接改写。

承接时保存独立申请和需求来源快照，快照不随之后的需求修改而变化。同一用户重复使用同一承接幂等键会返回同一申请；若该键用于其他需求，后端返回冲突。申请提交、审核和撤回由状态及版本共同防重，不会重复创建项目。

### 固定 PMO 审核

- 只有具备 `annotation.manage_all_projects` 的有效用户可以审核；申请发起人即使兼具 PMO 权限也不能审核自己的申请。
- 审核退回必须填写原因。PM 可在原申请上修改并重新提交；每轮提交快照和每次审核动作分别保留，不覆盖上一轮记录。
- 审核使用申请版本校验。旧页面或并发请求提交过期版本时返回 409，不能静默覆盖新数据。
- 审核通过、项目创建、项目状态历史、审核动作和唯一试标记录在同一事务中完成。试标开始时间与审核通过动作使用同一个服务端时间；任一步失败时全部回滚。
- 审核和撤回并发时只允许一个动作成功。审核通过后申请不可再撤回，重复审核不会重复创建项目或试标。
- 这是 ERP 内部固定单节点审核，不是飞书审批。当前未验签的飞书审批回调保持隔离，不会驱动项目状态。

PA、QA 负责人仍为可后补字段，但单人/多人及具体授权规则尚未确认，因此本批没有擅自增加人员字段或接口。

### 试标结果与复盘

- 当前负责 PM 必须具备项目查看、修改权限和有效人员关联，才能登记自己项目的首次试标结果；PMO 可管理全部项目并代为登记。
- 结果与时间由后端控制。客户端不能填写结束时间；首次结果时间在后续纠正时保持不变。
- 试标通过后项目进入 `QUOTING`，显示在报价管理列表；报价填报和审批尚未开放。
- 试标失败后项目直接进入 `RETROSPECTIVE`，继续显示在试标管理列表。当前 PM 或 PMO 提交必填的试标失败原因、失败复盘内容及可选的复盘资料链接后，项目进入不可重开的 `ENDED`，系统写入结束日期。
- PMO 可在失败复盘提交前纠正成功/失败结论，必须填写更正原因。每次结果都追加保存不可变版本，不覆盖首次结果事实；ORM 与 PostgreSQL 触发器共同拒绝版本记录的更新和删除。
- 接口使用乐观版本校验和数据库行锁；重复或并发登记只有一个成功。项目状态、试标当前态、结果版本、状态历史和业务审计在同一事务内提交。

当前后端接口：

```text
GET  /api/v1/annotation-projects/projects/{project_id}/trial
POST /api/v1/annotation-projects/trials/{trial_id}/result
POST /api/v1/annotation-projects/trials/{trial_id}/correction
POST /api/v1/annotation-projects/trials/{trial_id}/retrospective/start
POST /api/v1/annotation-projects/trials/{trial_id}/retrospective/complete
GET  /api/v1/annotation-projects/projects?status=QUOTING
```

`retrospective/start` 仅保留给未迁移的旧 `TRIAL_FAILED` 记录兼容使用；新流程无需此步骤。

### 试标资源 P6a 本地派发与安全收件箱

当前只开放资源请求的本地记录和校验，不代表真实人才系统已经联通：

- 推荐顺序固定为空闲人员池优先。只有空闲池返回“成功且零候选”后，才能请求其他项目人员；超时、失败或未配置不能当作无候选。
- 推荐候选只接受有效内部人员的稳定 `person_id`。跨项目候选必须同时验证其当前有效项目成员关系，不按姓名或邮箱匹配。
- 推荐结果默认有效 900 秒，可通过 `TRIAL_RECOMMENDATION_TTL_SECONDS` 调整；过期后不能发起借调，必须重新查询。
- 空闲人员和其他项目人员都必须建立借调请求，不能直接加入试标项目。借调批准结果会在同一数据库事务内写入批准状态和唯一内部项目成员；拒绝结果不会加人，重复结果不能重复关联。由于标注、质检等执行角色尚未冻结，批准时只写入无授权含义的 `TRIAL_PARTICIPANT` 技术角色，不擅自把所有借调人员归类为标注员。
- 试标招聘复用 HR 的 `recruitment_demand`，结构化关联项目、申请和试标。招聘人员必须先成为人员主库中具有员工编号的有效内部人员，再通过 `recruitment_demand_person` 明细按稳定 `person_id` 确认；禁止按姓名兜底，也不会在招聘确认时直接创建项目成员。
- 招聘到位人员与推荐候选使用同一套借调流程。创建借调请求时引用招聘到位明细，借调批准前不创建项目成员；批准后才以 `TRIAL_PARTICIPANT` 加入试标项目。
- 已配置的推荐、借调和招聘请求只在本地事务提交成功后投入 Celery。投递状态按 `PENDING → SENDING → SENT/FAILED` 记录，同时保存 provider 与外部请求 ID、尝试次数和最近失败时间；可重试异常最多自动重试 3 次，非重试异常直接保留失败事实。
- Celery Beat 每分钟扫描一次超过 300 秒仍为 `PENDING` 或卡在 `SENDING` 的请求，恢复并重新入队；单批默认最多 100 条。可分别通过 `TRIAL_RESOURCE_DISPATCH_STALE_SECONDS` 和 `TRIAL_RESOURCE_DISPATCH_SCAN_LIMIT` 调整。`FAILED` 不会被扫描器无限重放。
- Redis/Celery 暂时不可用不会回滚或伪装删除已提交的业务请求。请求保持 `PENDING`，等待补偿扫描；日志只记录请求类型和本地 ID，不记录人员内容或完整请求正文。
- P6a 本地安全收件箱已经完成：严格规范化事件按 `provider + event_key` 幂等，按 `external_provider + external_request_id` 精确关联业务请求，并处理同键异载荷、旧版本和同版本冲突。推荐、借调和招聘结果只通过 annotation/hr 的公开业务服务应用；招聘到位仍只形成招聘人员明细，不会直接加入项目。
- 新事件在事务提交后进入 Celery；消费异常最多自动重试 3 次。Beat 每分钟扫描超过 300 秒的 `RECEIVED/PROCESSING`，单批默认 100 条，可通过 `TRIAL_RESOURCE_INBOX_STALE_SECONDS` 和 `TRIAL_RESOURCE_INBOX_SCAN_LIMIT` 调整。`FAILED/CONFLICT/IGNORED_STALE/PROCESSED` 不会被无限补偿。
- 当前没有试标资源公网回调接口，猜测路径返回 404；只有后续完成验签的适配器才能调用内部入箱服务。状态、排查和 P6b 前置资料见 [试标资源集成 P6a 运维说明](trial-resource-integration.md)。
- 推荐、借调、招聘适配器在 P6 真实协议和鉴权完成前统一返回 `NOT_CONFIGURED`，且 `can_retry=false`，不能把占位实现描述为外部调用成功。

当前后端接口：

```text
POST /api/v1/annotation-projects/trials/{trial_id}/resource-recommendations
POST /api/v1/annotation-projects/trials/{trial_id}/secondment-requests
POST /api/v1/annotation-projects/trials/{trial_id}/recruitment-demands
```

尚未开放的动作：真实外部协议与鉴权、验签公网回调、人工手动重试。当前仓库提供的是可测试的本地派发、安全 Inbox 和补偿基础设施；默认适配器仍未配置，不能据此声称真实人才系统已经接通。

### 权限和日常维护

- PMO 可以管理全部项目。普通 PM 仅能访问当前由自己负责的项目，没有父子项目的隐式权限继承。
- 普通 PM 仅能修改备注、管理文档链接和关键进展。
- 子项目 PM 只能看到父项目编号与名称，不能访问父项目详情或其他子项目。
- PMO 改派必须填写原因，提交后原 PM 即失去该项目访问权，新 PM 可查看项目和历史；原 PM 若兼具 PMO 则仍有全量权限。
- 编辑遇到版本冲突应先刷新并核对他人的修改，不应自动覆盖。
- 文档链接仅接受 HTTP(S)。外部文档自身的权限仍由外部平台控制，ERP 可见性不自动授予飞书文档权限。

### 作废

只有 PMO 可以作废，且项目必须处于待试标、没有有效子项目和下游业务，必须填写原因。作废后不能再编辑或改派，本期不提供恢复入口；编号、申请及历史记录保留。

发现无法归属的历史下游记录时，作废可能被保守阻断。应按预检报告核实，而不是直接删除记录或修改数据库状态。

## 开发验证

从仓库根目录运行前端与契约检查：

```powershell
pnpm verify:frontend
pnpm api-client:generate
pnpm contracts:check
```

后端使用独立 PostgreSQL 测试库；不要把测试环境指向生产数据库。

```powershell
pnpm verify:backend
```

真实飞书 OAuth、TOS 和审批事件联调不由合成身份测试替代。测试报告必须分别注明真实 ERP 请求、合成外部身份，以及未执行的真实外部集成。

### 真实浏览器验收

从仓库根目录运行，先确认本机 PostgreSQL 18 可用、开发依赖及 Chromium 已安装：

```powershell
pnpm --filter @mmos/e2e exec playwright install chromium
pnpm test:e2e
uv run --project apps/erp-server python tests/e2e/test_runner_safety.py
pnpm test:e2e:project
```

`test:e2e` 保留五个 Smoke；安全检查验证部署模式/远程库拒绝及已存在数据库不被覆盖或删除；`test:e2e:project` 的两个浏览器测试通过真实 Django/PostgreSQL 验证合成管理员维护客户和人员、PMO 登记需求和创建父子项目、普通 PM 三字段编辑、父摘要和越权保护、改派后旧 PM 详情/历史失权、新 PM 深链接刷新、作废后历史保留及 401 清屏。写请求保留 CSRF 校验，并断言不带 CSRF 的写请求被拒绝、带正确 CSRF 的 PM 越权改名仍被拒绝。测试没有生产登录后门，不伪造业务 API 响应。

专项脚本只接受本机 `POSTGRES_HOST`，使用 `POSTGRES_USER/PASSWORD/PORT` 连接 `postgres` 维护库，需要建库/删库权限。每次创建全新 `erp_e2e_<32位随机十六进制>` 库，若名称已存在则拒绝覆盖；迁移仅作用于这个新库。`POSTGRES_DB` 即使原先指向业务库，也会在导入 Django 前替换为本次新库。测试使用 18082/4175 端口，若已有服务占用则失败，不复用它们。Redis 使用进程内测试缓存；不修改现有 Redis 或 Compose。

数据库和 Session 由离线脚本建立。所有测试角色均为非超级用户，权限来自真实 Django Group/Permission；PMO 和主数据管理员分别授权。没有真实飞书 OAuth/TOS 网络调用，不能用这套结果替代外部联调。设置 `E2E_BASE_URL` 时专项命令明确报错；现网 Smoke 使用 `pnpm test:e2e`。

合成会话文件位于忽略的 `.tmp/erp_e2e_<UUID>/sessions.json`，不要上传或打印。专项禁用 trace/video，合成数据截图位于 `tests/e2e/test-results/project/`，HTML 报告位于 `tests/e2e/playwright-report/project/`。Smoke 的产物分别位于对应目录的 `smoke/` 子目录，避免两套报告相互清理。CI 实际运行专项命令，不上传会话或网络 trace。

正常退出、断言失败和可处理的中断会进入 `finally`，结束本次子进程并删除精确的本次数据库，随后查询确认不存在。操作系统强杀、断电或 PostgreSQL 不可用可能绕过/阻塞清理，此时：

1. 读取本次 `.tmp/erp_e2e_<UUID>/owner.json`，核对完整数据库名、运行进程 ID 与命令输出中的创建记录。
2. 只终止确认属于该次测试的进程树；不要按 Python/Node 名称批量杀进程。确认 18082/4175 不再运行该次服务。
3. 用本机维护连接核对精确数据库名，确认符合完整 `erp_e2e_` + 32 位十六进制格式，并且属于失败的本次运行。由操作者对这个完整标识符执行 `DROP DATABASE "erp_e2e_完整UUID" WITH (FORCE)`，然后查询 `pg_database` 确认已删除。不要批量删除 `test_*` 或所有 `erp_e2e_*` 数据库。
4. 仅删除本次目录下的 `sessions.json`、`owner.json` 和空目录，保留其他运行和业务资源。数据库名不明确或缺少所有权记录时，先调查，不猜测清理目标。

## 项目总览统一列表

项目中心 → 项目管理 → 项目总览的“全部”采用一张列表，不再拆分待审核申请和已创建项目。
待审核且未关联项目的申请显示“立项申请”阶段，详情进入申请页面；审核通过后只展示项目，详情进入项目页面。
草稿、退回和撤回的申请仍在立项申请页面管理，不加入总览。项目编号尚未生成时显示空值，不伪造编号。

`GET /api/v1/annotation-projects/projects/overview` 支持 `search`、`stage`、`status`、`offset`、`limit`；
后端对两个数据来源分别执行既有权限过滤，通过 PostgreSQL 联合查询按更新时间倒序统一分页。
页面默认使用账号权限范围：普通 PM 查看本人负责的项目和待审申请，PMO 使用全量授权；显式授权或禁止仍按权限系统生效。
页面不再显示“我承接的项目”。阶段与状态筛选在后端分页前执行，可与搜索组合使用；变更筛选返回第一页。
阶段下拉框与卡片、标签页联动，切换阶段清除状态条件；状态选项仅列出该阶段的合法状态。
`projects/overview-summary` 使用同一来源、搜索及状态条件统计各阶段，阶段筛选只收窄列表；原有 `mine` API 参数保留兼容。
开票数据尚未接入，仍显示未接入提示，不伪装为零或提供虚假的开票状态筛选。
不修改数据表、历史迁移或业务审批流程。

## 回滚和审计边界

发生问题时先停写、保留故障现场，再决定修复或按已验证备份恢复。上线后已有新业务数据时，不应直接反向迁移删除字段或新表；优先前向修复，恢复备份须明确备份后的数据损失范围。

业务审计独立于登录安全事件，通过允许的业务服务记录操作人、对象、前后值和原因。应用及数据库触发器拒绝业务审计 UPDATE/DELETE；数据库超级用户的 TRUNCATE/DDL 等特权操作仍需要运维权限和外部审计控制，不能声称应用触发器能防住数据库管理员。
