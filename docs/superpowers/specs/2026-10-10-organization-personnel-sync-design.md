# MMOS 组织、人员任职与飞书同步重构设计

**最新执行状态（2026-10-13）：** 七步计划第 1～2 步代码和第 3 步本地 ERP HTTP/浏览器闭环已交付。第 4 步已实现验签持久化、当前审批读取、显式主体/目标映射、HR 待生效/任职/离职和 IAM 截止检查，正在回归；ERP 应用审批读取权限已开通并真实只读核验。见升级说明第 25～29 节及 `../plans/2026-10-12-organization-sync-completion.md`。旧 raw dict 入口及公网 HTTP 回调仍隔离，运行开关默认关闭，原库未升级。下文旧进度段保留为当时记录，当前交付以上述执行记录为准。平台事件接入、回写、机器人真实验收及原库发布未完成，不能称七步完成。

**本地保存更新（2026-10-12）：** 已按五批保存本地组织同步改动；提交清单、分段回归证据和未交付事项见 `docs/runbooks/organization-personnel-upgrade.md` 第 24 节。未推送、合并或升级原库，设计范围及下方功能边界不因提交而改变。

日期：2026-10-10，进度更新：2026-10-12。版本：1.8。状态：P0 已验证；P1 扩展字段、显式 ID 回填工具、公司/部门/公司职位命令与 HTTP、任职预览确认及组织维护页面已实施于隔离工作树。P2 组织/HR 范围与 P3 稳定映射、结构化只读预览、逐项人工决策、确认准备检查及 HR 单人导入领域服务已分批实现；真正导入确认与业务 Worker、新账号确认、同步中心 UI 未交付，不能称整体同步闭环完成。全局 IAM 已使用同一公司任职资格；旧组织写入口已收口，旧通讯录确认和未核验审批任职写仍隔离为 503。公司权限必须独立粒度授权，不从旧管理权限扩展。公司初始化、真实 ID 回填、约束批次与原库升级仍未完成，不能把隔离代码当成已发布版本。验证记录见实施工作树 `docs/runbooks/organization-personnel-upgrade.md`。

用户最新确认：仅一家企业，正式名称为重庆沐晨人工智能科技有限公司，现有部门及职位全部属于该企业，不建设多租户。保留一个公司主数据节点及公司职位归属用于与部门解耦；不建设多公司权限、公司切换、跨公司任职或关联租户。飞书 tenant_key 只表示接入身份边界，不是 ERP 租户模型。

## 1. 结论与边界

推荐在当前 `main` 上重建组织同步能力，而不是直接合入 `codex/organization-feishu-sync` 的旧运行时实现。旧分支只作为客户端、交互及测试用例参考。

目标是“ERP 主数据 → 统一人员任职服务 → 统一同步中心 → 飞书受控接入/回写”。公司职位库与部门解耦，公司职位和项目岗位分开；一次任职调整同时维护当前投影、历史、权限依据及审计。

不保留旧同步方案的接口兼容层、第二个导入入口或双重权限规则。但保留现有数据库记录、主键、业务关系、登录身份、已应用迁移和历史证据。本次范围不包括重写全平台权限引擎、项目流程、产量、薪资计算、完整财务或独立 Agent 服务。

## 2. 当前事实与差距

代码核对基线：`main` / `79028e01b3194d8d1f555f2c5c8e2f6e8d755e32`。以下属于代码事实，不代表已核实本地数据库实际记录或真实飞书权限。

| 项目 | 当前事实 | 本次调整 |
| --- | --- | --- |
| 公司与部门 | `Organization` 已有 `organization_type`，维护 API 主要面向部门 | 复用同一组织表，明确公司节点和部门的公司归属 |
| 公司职位 | `Position.organization` 指向部门 | 新增明确 `company` 外键，完成回填后移除旧部门外键 |
| 人员 | `Person.employee_no` 当前全局唯一且允许空；姓名不唯一 | 保留编号稳定性，不改成姓名匹配；无工号不得进入同步写入 |
| 任职 | `EmploymentAssignment` 有部门、职位、主管、有效日期及当前主任职条件唯一约束 | 增加公司、版本/来源和历史名称快照；统一任职校验 |
| 人员列表 | 当前公司职位来自 `Person.position` 任职投影 | 继续使用投影，但只允许 HR 任职服务修改 |
| 项目岗位 | 已有项目人员和职责配置 | 与公司职位分开，不因调岗自动改项目角色或 PM |
| 权限 | 组织、人事已有粒度操作；业务范围决策主要支持 `self/all` | 完善单公司内部门/人员范围和独立同步动作，不新增多公司范围 |
| 通讯录 | 已有 `directory_review.py`、批次及确认、单独账号开通能力 | 扩展并拆分现有流水线，不增加竞争导入入口 |
| 身份 | 已有 `FeishuIdentity`、`LoginGrant`、`UserPersonLink` | 保留原身份，不将导入等同于登录开通 |
| 人事审批 | 已有字段映射、详情解析与 HR 分发基础 | 实现验签、详情读取、稳定映射、生效日期和幂等闭环 |
| 回调 | `/api/v1/integrations/feishu/approval/events` 当前固定返回 503 | 安全门槛通过前继续隔离 |
| 同步模型 | 批次已存在；较多预检结果及失败信息仍在 JSON 中 | 核心批次明细、身份、状态、幂等及映射结构化 |
| 旧分支 | 与主线模型、权限和导入逻辑存在冲突；试合并已撤销 | 不直接合并，不复制旧迁移、不自动上提职位到猜测的公司 |

## 3. 技术与架构约束

- React 19 + TypeScript + Vite + Ant Design；Node.js 22.22.2、pnpm 10.27.0。
- Python 3.13 + Django 5.2 LTS + Django Ninja + Django ORM。
- PostgreSQL 18 + Redis + Celery；Redis 不保存权威人员状态。
- Django Session + HttpOnly Cookie + CSRF + 飞书 OAuth/SSO。
- TOS 经 Django Storage；Docker Compose + Nginx；不引入 Kubernetes。
- 运行时模块仍为 `iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`、`assistant`。
- 跨模块写操作只调用目标模块 `services.py`；接口层只做路由和 DTO。
- 新增 Django Migration，不修改已应用 Migration，不清库、不删表重建、不重绑用户。
- 外部副作用在事务提交后投递 Celery；失败有限重试、可查询、可人工重试，不回滚已成功的 ERP 事务。
- OpenAPI 与 TypeScript Client 同步生成；页面沿用当前统一组件、配色及搜索选择器。

## 4. 目标实体关系

```mermaid
erDiagram
    ORGANIZATION ||--o{ ORGANIZATION : "公司包含部门或部门包含子部门"
    ORGANIZATION ||--o{ POSITION : "公司提供职位目录"
    PERSON ||--o{ EMPLOYMENT_ASSIGNMENT : "保留任职历史"
    ORGANIZATION ||--o{ EMPLOYMENT_ASSIGNMENT : "公司与部门分别关联"
    POSITION o|--o{ EMPLOYMENT_ASSIGNMENT : "公司职位"
    PERSON o|--o{ EMPLOYMENT_ASSIGNMENT : "直属上级"
    PERSON ||--o{ PROJECT_MEMBER : "参加项目"
    PROJECT ||--o{ PROJECT_MEMBER : "项目岗位独立"
    PERSON ||--o| USER_PERSON_LINK : "可选登录关联"
    USER ||--o| USER_PERSON_LINK : "身份绑定"
    USER ||--o{ FEISHU_IDENTITY : "已有登录身份"
    FEISHU_TENANT ||--o{ SYNC_BATCH : "租户批次"
    SYNC_BATCH ||--o{ SYNC_ITEM : "逐项处理"
    ORGANIZATION ||--o{ FEISHU_DEPARTMENT_MAPPING : "稳定部门 ID 映射"
    POSITION ||--o{ FEISHU_POSITION_MAPPING : "职位映射"
    PERSON ||--o{ FEISHU_PERSON_MAPPING : "同步身份非登录授权"
    INBOX_EVENT o|--o{ PERSONNEL_CHANGE : "审批事件来源"
    PERSON ||--o{ PERSONNEL_CHANGE : "生效与历史"
```

图中的 `SYNC_ITEM`、`FEISHU_POSITION_MAPPING`、`FEISHU_PERSON_MAPPING` 为拟新增实体；其余复用/扩展现有实体。图不是当前数据库已建表清单。

### 4.1 公司和部门

复用 `Organization`，公司节点 `organization_type=COMPANY`，部门为 `DEPARTMENT`。新增 `company` 自关联外键：部门必须指向所属公司，公司节点该字段为空；公司节点第一版不支持跨公司父子关系。部门 `parent` 为同公司部门或公司节点，禁止成环。

跨部门移动只变父节点，不改变部门 ID。不提供第二家公司、跨公司搬部门或公司切换。创建/编辑、层级移动、启停分别授权。

### 4.2 公司职位

`Position.company` 指向唯一配置公司，不再指向部门；编码继续全局唯一且稳定，名称不作为身份或自动合并依据。同一职位可用于多个部门。存量同名不同 ID 保留，先提示重复，不强行合并或新增名称唯一约束。

停用职位前检查有效任职与权限绑定；有人员使用不得直接停用。职位改名不调动人员，已有历史显示保存时的名称快照。

### 4.3 人员和任职

`Person` 是稳定人员主档；`EmploymentAssignment` 是任职事实。第一版只新增主任职能力，不扩建多重兼职任职体系。

任职保存公司、部门、公司职位、主管、有效日期、操作者、原因、来源、名称快照。人员主档的部门/职位/主管及新增公司字段为当前投影，不允许人员普通编辑 API 独立修改。职位暂允许为空，空值展示“未配置职位”，不推断权限。

核心校验：

1. 公司和部门启用，部门属于公司；所选职位启用且属于同一公司。
2. 任职人员是有效内部人员；上级必须有效、不能是自己、不能形成汇报环。第一版建议上级同公司，可跨部门。
3. 至多一条 `is_primary=True/status=ACTIVE/effective_to=NULL` 的主任职；保留现有数据库条件唯一约束。
4. `effective_to` 是排他结束日期；同日多次变更按结构化变更序号/时间排序，不能仅靠日期重建历史。
5. 当前有效主任职与人员投影不一致时提示冲突，阻止依赖任职的新增授权，不自动择一覆盖。
6. 变更使用人员级版本和幂等键；并发旧版本返回 409；一次事务维护任职、投影、变更记录和审计。
7. 主管关系、人员任职、组织启停及授权调整使用一致锁顺序；沿用现有结构变更事务锁作为首版安全基线。

手工任职调整首版立即生效，使用 `timezone.localdate()`。审批未来生效记录等待到期，届时再次检查人员状态、版本与目标有效性；不提前写入主档。历史日期进入人工复核，首版不追溯重写历史权限、薪资或报表。

### 4.4 公司职位与项目岗位

公司职位如“项目经理、项目助理、质检专员”，来自当前任职；项目岗位如“PM、PA、QA、标注员”，来自该项目的人员关联。项目详情人员表继续展示员工编号、姓名、公司职位、项目岗位。

调部门/调职位不自动替换 PA、QA，不改项目归属、不转移 PM。不因拥有公司职位自动获得项目权限；原有项目数据范围保持原规则。

## 5. 统一同步中心

**2026-10-12 领域写前置子批（未发布）：** HR 新增受控 `import_directory_person(actor, DirectoryPersonCommand)`，解决普通新增人员未设置公司归属、任职服务却要求明确公司归属的前置缺口。人员创建/显式 ID 修改、公司归属、主任职与审计在 HR 同一事务，主任职变更仍复用既有权限影响预览及单写服务。只改姓名需 edit_person，不额外索要调岗权限；新增或改任职仍检查对应权限、本人保护及未来职位授权上限。新增 `DirectoryPersonImportReceipt` 仅为命令幂等技术回执（actor+key 唯一、请求摘要、person/assignment PROTECT FK、原始结果版本、实际变更布尔、创建时间），不是重复人员主库；不追认历史记录、不创建登录授权或映射。尚未接入同步确认或 Worker，原确认入口和权限 pending 保持不变。

### 5.1 主数据权威和单一入口

| 数据 | 权威来源 | 接入策略 |
| --- | --- | --- |
| 人员编号/姓名/生命周期/任职 | ERP HR | 首次导入确认后归 ERP，后续差异人工决策 |
| 公司/部门/职位目录 | ERP organization | 外部数据只产生候选映射或差异 |
| 飞书外部 ID | 飞书，经稳定 ID 核验 | 保存明确类型，不用姓名/邮件兜底 |
| 账号与可登录资格 | IAM | 单独授权，不随人员导入自动创建 |
| 已通过的人事审批结论 | 已核验的飞书实例 | 作为业务输入，经 HR 校验生效 |
| 项目和工资数据 | ERP 对应业务模块 | 不由通讯录同步改写 |

现有 `/directory-sync` 页面逐步成为“飞书同步中心”。保留账号开通的独立受控动作，但不得借导入按钮一并执行。旧 `directory_review.py` 分批拆成快照、映射、预览、确认、查询；只存在一套公开服务入口。

### 5.2 数据结构

| 模型与归属 | 拟调整字段/约束 |
| --- | --- |
| `integration.FeishuTenant` | 增加 `tenant_key` 唯一、租户名称；现有历史空壳记录需盘点，不能臆造 tenant_key |
| `integration.FeishuSyncConfig`（隔离模型已实现） | app_id、tenant FK、必填 company FK、authority_mode(INITIALIZING/ERP)、version、读/回写/审批开关；app+tenant 唯一；开关默认全部关闭；company 固定指向本公司，不增加多公司权限 |
| `organization.FeishuDepartmentMapping` | 增加 app_id；明确 external_id 为 open_department_id；app+tenant+external 及 app+tenant+organization 唯一；保留原 ID |
| `organization.FeishuPositionMapping`（新增） | app_id、tenant_key、position FK、外部职位值及类型、version；每个公司职位/应用/租户唯一；不强制不同公司同名职位映射为不同外部标题 |
| `integration.FeishuPersonMapping`（新增） | app_id、tenant FK、person FK、open_id、user_id、union_id、员工编号校验快照、version；app+tenant+open_id 唯一，app+tenant+person 唯一；不直接授予登录 |
| `integration.IntegrationSyncBatch` | 扩展 config FK、tenant FK、app_id、direction(INBOUND/OUTBOUND)、schema_version、version、config_version、request_key、preview_digest、授权/主数据版本、完成时间；请求幂等唯一 config+requested_by+request_key；历史 JSON 只读保留，新预览 details 仅存非权威完整性计数及摘要 |
| `integration.IntegrationSyncItem`（新增） | batch FK、entity_kind、稳定 item_key、person/organization/position 可空 FK、external_id、classification、action、status、version、expected_version、payload_digest、decision(APPLY/KEEP/SKIP/未决策)、decided_by FK、decided_at、attempt_count、错误码、前后快照、last/next_attempt_at、处理时间；batch+item_key 唯一，人工决策与操作者/时间须同时存在或同时为空 |
| `integration.IntegrationSyncFailure` | 补充 batch/item/event 可空 FK、attempt_no、error_code、可重试标志和时间；错误正文脱敏；不作为权威业务实体 |
| `hr.PersonnelChange` | 结构化 person/company、类型、source/provider、tenant、approval_code、instance_code、版本/哈希、生效日期、状态、序号、来源 inbox FK；幂等唯一键，不仅 JSON 查询 |
| `hr.PersonLifecycleHistory` | 增加 person/change FK 和变更前后状态；历史记录追加，不回填虚构事件 |
| `iam.IntegrationAuthorityGrant`（隔离实现基础） | principal User FK、app_id、tenant_key、company FK、operation、is_active、必填 valid_until、version；主体+app+tenant+company+operation 唯一；本批注册转正/调岗/调部门/离职四种类型，入职定义未确认不启用；只核验配置，不替代可信 Inbox 和 HR 业务约束 |
| `integration.IntegrationInboxEvent` | 补充 app_id、tenant FK、external_event_id、instance_code；新 event_id 为应用/租户/源事件 ID 的规范化唯一键，既有 event_id 保留；核验时间/hash 与来源用于 HR 校验 |

新同步记录必须结构化；历史 `schema_version=1` 的批次只读，不伪造明细。`details`/快照 JSON 用于原始响应、差异证据或扩展字段，不能承载唯一身份、当前状态约束或范围授权。失败行不能 FK 到未验签请求。

**2026-10-12 受控接口子批（隔离实现，未部署）：** 批次/明细/映射查询先应用同步权限与领域权限的 SQL 交集及 deny，再搜索、计数和分页。未知本地目标不能从 JSON 推断归属，只有对应领域和同步全量交集可见；旧 schema=1 仅全量交集可看安全元数据，显式其他应用/租户不可见，不回传原始 JSON。新映射 PUT 按明确 person/department/position 主键，检查目标、映射及配置版本，拒绝与既有 SSO 的 open_id/user_id/union_id 和人员绑定冲突，组织写通过组织公开服务；操作与配置改版同事务审计，摘要覆盖完整身份标识但不记录明文。旧 JSON 请求/编辑/确认/账号确认/预检任务均退役，历史纯分类器仅保留测试证据，不给新 Worker 使用；已有批次 POST 已换为严格结构化预览请求，不接受无配置和版本的旧请求。view_sync/manage_mapping/preview_sync 三项已接入，其余五项同步权限仍 pending。实际导入/回写/审批/新账号确认和同步中心 UI 均待后续交付。

**结构化预览子批：** 同一 POST `/api/v1/integrations/feishu/directory/batches` 要求 config_id、config_version、idempotency_key；事务后投递专用只读 Worker。生成全快照要求同步预览/查看、人员/部门全量读取及公司职位 all 的明确交集，不借飞书应用全量权限为局部操作者提权；局部生成待后续评审，现有查看仍按对象范围。快照拒绝分页缺字段、显式授权用户漏回、重复/变化身份、读取中变化的授权集合、部门不闭合，以及尚未展开的 group 授权。scope 完整性计数和 SHA-256 摘要纳入预览 hash，不保存原始 scope ID；JSON 证明只用于追溯，绝不作为身份或权限依据。Worker 在外部读取前、原子保存前重新检查用户、配置、授权版本、主数据及完整映射内容/版本；变化则失败，不写部分明细。缺失对象仅 NOT_VISIBLE/KEEP，不自动离职或停用。新旧身份的 union_id 也参与冲突判断，不因 open_id/工号不同而忽略已绑定身份。queue_unavailable 和 preview_timeout 固定错误码可查询；恢复只关闭过期只读批次，不重发、不导入、不开账号、不切换 ERP 权威。配置读取默认关闭，真实飞书、Broker/Beat 和原库发布仍须独立验收。

飞书“职位”是通讯录 job_title 字段还是独立职位资源，需要实施前核实接口与应用许可。默认以通讯录 job_title 文本作为展示映射，不假装它等同于 ERP 职位主键。若只有文本且同公司多个职位同名，审批无法唯一解析时进入冲突，不任选一个。

### 5.3 首次导入和后续差异

流程：读取完整授权范围 → 预览 → 指定公司/部门/职位映射 → 检查工号/外部身份冲突 → 逐项确认 → 调目标模块服务 → 留痕。

- tenant_key 是飞书租户，不是公司 ID；本系统只有重庆沐晨人工智能科技有限公司，同步配置必须明确关联本公司的实际 ID，不支持多公司映射或多租户业务隔离。
- 读取只承诺“应用授权范围完整”，不能称“全公司完整”。分页中断、重复游标或授权用户缺失使批次失败，禁止提交部分结果。
- 不按同名部门/同名职位自动抢占映射。自动建议可展示，但用户必须确认真实内部 ID。
- 人员必须有员工编号，现有全局唯一规则不变；缺号、重复工号、已绑定其他人、身份变化均冲突。
- 多部门人员需明确主任职部门，不把多部门列表拼进字段。
- 外部没有出现的人不自动离职；差异不是离职审批。
- 首次确认成功后配置切换到 ERP 权威；后续批次是差异预览，不自动覆盖。
- 确认绑定 batch version、digest、记录版本和最新权限；变更过期返回 409，不能写入预览之外字段。
- 每个确认项一个事务；批次允许 PARTIAL_FAILED，成功项不可重复写，失败项可定位重试；不承诺跨整个租户的原子事务。

人工决策接口位于同一批次路径 `PATCH /api/v1/integrations/feishu/directory/batches/{batch_id}/items/{item_id}/decision`；按结构化明细主键，不按 open_id 直接改 JSON。决策必须绑定 batch/item 版本与预览摘要，一次决策后不可静默覆盖；修正需新预览。冲突必须显式维护稳定映射后重新预览或跳过；NOT_VISIBLE/UNCHANGED 只能保留或跳过。明细查询提供强类型 before_values/proposed_values 白名单投影供审阅（未知目标展示候选姓名/工号），仅完整领域读取交集可见，局部查询不泄露候选或原始快照；冲突不暴露不合法目标 ID。

只读 `POST .../{batch_id}/preflight` 检查最新配置、权限修订、含业务日期的主库/映射指纹、完整性及逐项证据，并解释独立确认与领域写权限交集。检查通过不构成授权凭证：can_confirm/execution_enabled 固定 false，import_not_implemented 明确阻塞；confirm_import 仍 pending，实际 confirm/accounts 和旧 JSON 处理墓碑仍 503。当前仅支持全量审阅交集的决策与准备检查，局部映射/查看保持已实现范围。真正写入将在后续批次再次鉴权并经 HR/组织公开服务执行，不把本批称为导入完成。

### 5.4 受控回写

首版人工生成回写预览：目标外部 ID、字段级前后值、ERP 版本、目标公司、实际会发送的载荷完全一致。确认后 on_commit 投递，Worker 执行前再次检查授权、开关和版本。

首版白名单仅考虑部门名称/父子关系、人员部门、职位展示、主管关系；每个字段必须先核实当前飞书 API 与应用权限。租户权限未开放的字段标记不可回写，不能宣称支持。第一版不自动新建飞书账号、不回写工号、不删除飞书部门、不自动停用飞书账号，也不回写薪资/身份证/银行卡。

超时不能直接重发“创建”操作：先按稳定外部 ID/本地映射查询判定结果。HTTP 429/5xx/超时有限重试（初次 + 最多 3 次自动重试），业务冲突/鉴权失败不盲重试。人工重试必须重新校验当前值，版本变化重建预览。批次唯一项、状态条件更新及租约避免两个 Worker 同时重复执行。

## 6. 人事审批与机器人

既有转正、调岗、离职映射作为代码材料，需要用当前审批定义及脱敏真实实例重新验证；代码里存在 definition/widget ID 不代表外部授权已完成。入职定义尚需确认，不猜控件。

安全路径：验签/解密/应用与租户白名单/时间窗口/重放检查 → Inbox 持久化 → 异步读取当前实例详情 → 校验 APPROVED → 显式外部 ID 映射 → HR 预检 → 生效或等待 → 审计。

不得将复合控件的 `new_department_id/new_position_id` 直接当本地数据库 PK；必须记录标识类型，经映射转换。实例先 PENDING 后 APPROVED 的通知不能因为同一 instance_code 已建 Inbox 而永远跳过；事件幂等与业务变更幂等分开。已生效后撤销/反审进入人工补偿，不自动恢复旧任职或旧权限。

HR 执行上下文区分“真实操作用户”与“受限集成主体”。审批申请人不是系统操作者；Webhook 无 Session，不伪造管理员 Session。集成主体在 IAM 配置允许的应用、飞书租户、固定公司和操作类型；没有授权不生效。机器人确认必须解析已绑定真实用户，再用其即时权限和部门/人员范围执行，不能借机器人应用权限提升用户权限。

P2 隔离基础使用 `User.is_integration_principal`（存量默认 false）显式区分系统主体。数据库要求系统主体无可用密码、无 staff/superuser；即时守卫额外拒绝人员绑定、LoginGrant、飞书登录身份和人员角色混入。SSO、Session、人员绑定、账号开通及普通项目/组织权限查询不把系统主体当员工。授权过期/停用不使其自动变成交互账号；有集成授权的账号即使误改标志也仍拒绝交互身份。公开守卫必须显式提供公司 ID 和授权版本，逐次检查；返回 User 只是审计主体，不是可缓存的执行凭证。原库未新增该字段或授权表，真实主体、管理入口、HR/Worker 接入仍未创建或启用。

离职生效后调用 IAM 公开服务撤销本地登录/Session 资格，并关闭有效任职；交接未完成不能保留访问权限，只产生待处理清单。历史项目归属和工资不删除；项目转交仍由项目业务服务处理。转正保持员工编号与登录绑定不变。

机器人放在同步中心和审批链路完成后：只提供查询批次、查看差异、打开 ERP 确认页/受控确认。卡片采用短期一次性确认令牌，绑定用户、批次、版本与动作；本期不允许自然语言直接改任职，不新增独立 Agent 运行时。

## 7. 权限模型

新增权限：`organization.view_companies/create_company/edit_company/set_company_status`；`integration.view_sync/preview_sync/confirm_import/manage_mapping/confirm_writeback/retry_sync/view_approval_events`；`iam.provision_directory_accounts`。沿用已有部门、职位、人员和任职操作权限。

复用单公司内现有部门、职位、人员绑定与数据范围，不新增 `PermissionScope.companies`、多公司 allow/deny 或租户隔离。所有列表、详情、下拉、预览、确认、重试按对应操作共享后端范围校验，显式 deny 优先；不能只隐藏按钮。任职可带来职位角色授权，增加授权影响预览；非超级管理员不能修改自己的任职来获取管理角色，也不能将人员放入超出其可管理授权上限的职位。

有预览权限不等于有导入权限；有导入权限不等于有账号开通/回写权限。预览快照和计数也必须限制在可管理的部门/人员范围。新同步能力仅接粒度权限，不复制旧分支 broad manage 权限；其他模块现有权限模式不能在本次被暗中切换。

## 8. 界面与交付

| 页面 | 本期变化 |
| --- | --- |
| 组织与职位维护 | 单公司/部门树；公司职位列表；影响预览和启停保护；不提供公司筛选 |
| 人员主库 | 当前部门/职位/任职状态；任职表单固定本公司；历史与异常提示 |
| 飞书同步中心 | 批次、导入预览、映射、差异、回写、失败重试、审批事件；权限分开 |
| 权限管理 | 部门/人员范围、独立同步动作与授权影响；不复用宽泛默认授权 |
| 项目详情 | 保持已有公司职位与项目岗位展示，确保调岗后展示准确、不改项目权限 |

按批交付：P0 盘点与迁移演练方案；P1 单公司职位与任职基础；P2 部门/人员权限与独立同步动作；P3 统一导入和差异；P4 人事审批安全闭环；P5 受控回写；P6 机器人与最终验收。P1/P2 可以先独立上线，真实飞书环节另设放行门槛。

## 9. 推荐默认规则与产品确认门槛

已确认方向：ERP 权威、公司职位解耦、统一同步入口、无需旧同步运行时兼容、保留现有业务数据。

| 事项 | 建议 | 何时确认 |
| --- | --- | --- |
| 真实公司和部门/职位归属 | 已确认全属重庆沐晨人工智能科技有限公司；完整 ID 清单待生成确认 | 回填前必须核对显式归属清单，公司 ID 尚未创建 |
| 工号唯一范围 | 保留当前全局唯一，不随跨公司调动改变 | P1 前；未来放宽需单独改 SSO 设计 |
| 无职位任职 | 允许留空但不授予职位权限 | P1 前 |
| 跨部门主管 | 同公司跨部门允许；不建设跨公司主管 | P1 前 |
| 同名职位去重 | 不自动合并；以后专门处理有权限的合并和授权迁移 | P0/P1，不阻塞保留不同 ID |
| 审批未来日期 | 等待到期再检查并应用；过去日期人工复核 | P4 前 |
| 入职是否自动建人员 | 先有人事主库档案；审批只激活/补任职，不按姓名新建 | P4 入职上线前 |
| 写飞书范围 | 指定应用、租户、公司、对象和字段白名单 | P5 开启外部写之前 |
| 审批与机器人凭证 | 定义编码、事件订阅、Encrypt Key/Verification Token、详情权限及通讯录可见范围 | P4/P6，凭证不得写进文档或 Git |

以上未确认的业务项阻塞相应功能启用，不阻塞此前已验证批次。开发估时应在 P0 盘点后给出，不能据分支存在推定功能已经完成。

## 10. 来源与验证说明

当前代码依据：`organization/models.py/api.py/services.py`、`hr/models/people.py/use_cases/assignment.py/use_cases/lifecycle.py`、`integration/models/sync.py/use_cases/directory_review.py/use_cases/approval_instances.py/api.py/tasks.py`、`iam/models/authorization.py/use_cases/business_authorization.py/use_cases/directory_accounts.py`、`erp_server/api.py`；路径均相对 `apps/erp-server/src/`。

历史设计中“部门职位”的规则由本方案替代，但历史文件不改写；实际当前代码与本方案状态要明确区分。

知识依据：[任职主库投影](D:/work/agent_knowledge/wiki/experiences/2026-09-28-人员主库列表职位来自当前任职快照.md)、[同步完整性与人工映射](D:/work/agent_knowledge/wiki/experiences/2026-09-24-飞书组织同步的完整性与人工映射闭环.md)、[记录键/业务键/身份键分离](D:/work/agent_knowledge/wiki/experiences/2026-07-29-人员主库同步需分离记录键业务键和身份键.md)。其他项目的姓名匹配经验不适用本项目 SSO。

官方核验入口：[更新通讯录用户](https://open.feishu.cn/document/server-docs/contact-v3/user/patch)、[审批实例状态事件](https://open.feishu.cn/document/server-docs/approval-v4/event/common-event/approval-instance-event)、[订阅审批事件](https://open.feishu.cn/document/server-docs/approval-v4/event/event-interface/subscribe)。本次网页仅返回标题，没有可读字段正文，故不声称已核实具体 scope、载荷或租户能力；实施时需官方完整文档与实际应用配置双重核验。
