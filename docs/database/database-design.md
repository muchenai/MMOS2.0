# 企业经营管理 ERP 数据库模型设计说明书

> **状态：已被2026-09-03范围收敛决策替代。** 本文件保留为历史设计草案，包含当前不建设的CRM、合同、财务、考勤等范围，不得据此创建Model或Migration；当前范围以[`docs/domain/scope.md`](../domain/scope.md)和ADR-0003为准。

## 1. 文档基本信息

| 项目 | 内容 |
| --- | --- |
| 文档名称 | 企业经营管理 ERP 数据库模型设计说明书 |
| 系统名称 | MMOS / Enterprise ERP + Agent |
| 数据库 | PostgreSQL 18，托管平台不支持时使用17 |
| ORM与升级 | Django ORM + Django Migration |
| 文档版本 | v1.0-draft |
| 创建日期 | 2026-09-03 |
| 作者 | Codex（基于仓库证据与现有人员模型整理） |
| 评审状态 | 待产品、HR、财务、安全联合评审 |
| 人员模型基线 | https://zx6w57w0j34.feishu.cn/docx/HSRldA5YWo6rMCxIrX9cRIUan7f |

### 1.1 变更记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| v1.0-draft | 2026-09-03 | 以现有人员域26表和当前Django/PostgreSQL技术基线，扩展完整ERP目标模型 |

## 2. 结论与总体设计

本模型采用单体应用、单PostgreSQL数据库、按Django模块分域。共规划或引用101张数据库表（含Django权限框架表；主数据3张、组织4张、身份权限13张、人事17张、薪资11张、客户商机4张、项目7张、考勤工时10张、合同财务11张、审批5张、文件2张、通知2张、飞书集成7张、审计5张）。人员与ERP登录主体分离：全体员工进入人员主库，但只有获授权访问ERP的人才创建`iam_user`并通过飞书SSO登录。员工编号由`hr_employment`持有，在公司范围内唯一、不可复用，实习转全职保持不变；飞书`open_id`、`union_id`、`user_id`不得与员工编号混用。

项目资金主线为客户→商机→项目→合同→分批验收→分次开票→应收→回款核销。累计金额只能由业务明细汇总，不允许只在项目表保存无来源的累计值。审批模块只管理流转，领域状态仍由各模块服务更新。Agent不直连数据库，只调用受控Tool API。

## 3. 现状清单

| 对象 | 现状 | 证据/说明 |
| --- | --- | --- |
| Django/PostgreSQL技术骨架 | 已存在 | settings、Docker Compose、Celery、Redis、Ninja已配置 |
| iam_user | 已存在 | Django AbstractUser及0001_initial已落地；主键BIGINT |
| TOS存储适配 | 已存在 | TOSStorage与单元测试已存在，业务文件表尚未落地 |
| 人员主库相关设计26张表 | 原设计已存在 | ER设计存在，尚无Django Model/Migration |
| 其他ERP模块 | 部分存在 | 目录、api/services/models/tasks空壳存在，未建业务字段 |
| 飞书OAuth/组织/考勤同步 | 部分存在 | 环境变量存在，认证和同步模型/服务未落地 |
| 客户—项目—合同—资金链路 | 本次新增 | 本文件提出的目标模型，需产品评审 |
| 审批、权限范围、审计 | 本次新增 | 目标模型，具体权限矩阵和审批节点待确认 |

## 4. 建设范围与边界

本期设计覆盖组织权限、人员主库、人事生命周期、考勤、薪资台账、客户商机、项目生命周期、合同验收、开票应收回款、附件、通知、飞书集成和审计。经营看板从业务明细或可重建汇总读取，不单独建立不可追溯的指标事实。数据标注工作台、任务分发、逐条质检、返修作业、法定总账、税控开票、银行支付和正式发薪执行不纳入MMOS核心；如需要，通过受控集成接入。

## 5. 设计假设与待确认事项

| 编号 | 假设或问题 | 当前建议 | 影响范围 | 是否阻塞 |
| --- | --- | --- | --- | --- |
| A-001 | 数据库类型 | 以仓库实际PostgreSQL 17/18为准，不采用模板中的MySQL | 全局 | 否 |
| A-002 | 多组织策略 | 单租户、可管理多个法人主体；不做SaaS多租户 | 组织/权限 | 否 |
| A-003 | IAM主键冲突 | 已落地iam_user为BIGINT；原人员ER中的UUID引用统一修正为BIGINT | 全部审计人字段 | 否 |
| A-004 | 人员域主键 | 保留现有人员/组织域UUID，新增交易表使用BIGINT | 跨域外键 | 否 |
| Q-001 | 首期唯一闭环 | 建议先做飞书SSO→人员匹配→客户/项目→成员→里程碑 | 迭代计划 | 是 |
| Q-002 | 审批矩阵 | 仅先实现线性、条件、会签/或签；每类业务节点待确认 | 审批/领域状态 | 是 |
| Q-003 | 财务权威源 | ERP管理经营台账，法定总账/税控/银行支付是否外接待确认 | 财务 | 是 |
| Q-004 | 薪资范围 | 建议先做计算与工资单台账，不在首期直接执行银行发薪 | 薪资 | 是 |
| Q-005 | Inbox追溯FK | 建议hr_lifecycle_event.source_inbox_event_id可空外键；尚未批准 | 人事/集成 | 否 |
| Q-006 | HR附件归一化 | 目标模型让hr_document引用file_object；从原字段迁移前需确认切换与回滚方案，首期不得双写 | 文件/人事 | 是 |

## 6. 数据库总体规范

- **数据库与时区：** PostgreSQL 17/18，数据库统一UTC存储`timestamptz`，应用展示使用`Asia/Shanghai`；纯业务日使用`date`。
- **主键：** 已有组织/人员/飞书映射表保留UUID；已落地`iam_user`和全部新增业务表使用`BIGINT/BigAutoField`。混用是兼容现状的明确边界，不再扩散第三种策略。
- **公司与租户：** 不建设SaaS`tenant_id`。业务公司使用`company_id→organization_legal_entity.id`；飞书租户使用独立`integration_feishu_tenant`，两者不可混用。
- **物理外键：** 稳定关系默认建立物理FK并使用`PROTECT/RESTRICT`；仅审计对象、多态附件、多态审批对象和自定义数据范围使用`object_type+object_id`并由服务层校验。
- **逻辑删除：** 可变核心表使用`is_deleted`；历史、流水、日志、同步原始数据和薪资快照不可覆盖、不逻辑删除，只能追加冲销/更正记录。
- **唯一约束：** 逻辑删除表在PostgreSQL使用条件唯一索引`WHERE is_deleted=false`，避免软删除阻塞重建；Django使用`UniqueConstraint(condition=Q(is_deleted=False))`。
- **金额与工时：** 金额统一`numeric(19,4)`，税率`numeric(7,4)`，工时`numeric(8,2)`，严禁float/double；对外展示按币种规则舍入。
- **乐观锁：** 可变聚合根使用`version`，更新条件同时匹配`id+version`；锁定/关账后禁止覆盖。
- **JSONB边界：** 只保存外部原始载荷、审批配置快照和非查询扩展信息；员工状态、金额、权限、关联关系不得放入JSONB。

## 7. 命名规范

数据库使用`snake_case`；表名为`模块_实体`；主键统一`id`；外键统一`<实体>_id`；唯一约束`uq_<表>_<字段>`；普通索引`ix_<表>_<场景>`；检查约束`ck_<表>_<规则>`；历史/日志表以`_history`、`_log`或语义明确的事件名结尾。Django Model必须显式设置`db_table`和约束名称。

## 8. 公共字段规范

可变核心表完整包含`id、created_by、created_at、updated_by、updated_at、is_deleted、version`。子表的`company_id`可从不可变父外键唯一推导时不冗余保存；聚合根和独立查询主数据必须直接保存`company_id`。不可变表不含`updated_*、is_deleted、version`，使用发生时间、操作者和冲销链表达修正。

## 9. 权限和数据隔离

权限检查在Django服务层执行，数据库约束保障关系完整性，不依赖前端。角色与基础权限复用Django `auth_group/auth_permission`，`iam_role_profile`与`iam_permission_policy`只补充稳定编码、菜单、按钮、API、导出和风险元数据，避免建设两套RBAC。`iam_data_scope`表达全部公司、本公司、部门、部门及下级、本人、自定义范围。项目资源还必须叠加`project_member`或项目经理关系。工资、银行卡、证件、考勤明细需要专用权限，查看未脱敏值写`audit_sensitive_access_log`；所有导出必须具备独立权限并写`audit_export_log`。

## 10. 敏感数据与文件

身份证、手机号、邮箱、银行卡号使用应用层信封加密后的`bytea`保存，并另存HMAC-SHA-256摘要供精确匹配；日志不得记录明文。TOS Bucket必须私有，业务只经Django`default_storage`访问；数据库保存bucket/object_key/hash/密级，不保存永久URL和密钥。下载使用短期预签名URL并在服务层做对象权限校验。

## 11. 飞书SSO与人员匹配

SSO使用`app_id+tenant_key+open_id`定位飞书身份，再得到`employment_id`；找不到映射时只能在已配置公司范围内用规范化员工编号精确匹配，重复/缺失立即拒绝登录并进入同步异常，禁止按姓名或邮箱模糊合并。员工无需ERP账号；只有具备ERP权限的员工在首次授权登录时创建`iam_user`。离职审批成功后，集成事件先写Inbox，再由HR服务生成生命周期单据/事件、修改任职状态并停用相关用户会话。

## 12. 考勤与薪资专项设计

考勤链路严格分层：`time_punch_raw`保存飞书原始打卡且不可改；请假、加班和补卡保存审批事实；`time_daily_result`按规则版本计算每日结果；`time_exception`记录异常；`time_manual_adjustment`追加调整前后值；`time_monthly_summary`锁定后作为薪资输入。同步重跑以租户和飞书记录ID幂等，月汇总保存`source_hash`支持对账，锁定月份不能直接重算覆盖。

薪资链路为方案→薪资项目→员工有效期配置→薪资期间→计算批次→工资单版本→工资单项目。考勤扣款、奖金、补贴、社保和个税均作为`payroll_payslip_item`落明细并保存来源和公式快照；历史月份保存员工编号、姓名、部门和公式快照，不读取当前员工资料回写。`LOCKED/PAID`后只能通过`payroll_adjustment`和新`revision_no`修正，不能覆盖旧工资单。

## 13. 项目资金链路专项设计

一个项目允许关联多个合同；框架合同也允许通过`contract_project_link`分配到多个项目。一个合同允许多次、分批验收；一次验收允许多次开票申请并形成多张发票；一张发票可以形成一笔或多笔应收；一笔回款可以通过`finance_receipt_allocation`核销多笔应收，一笔应收也可被多笔回款分次核销。

跨表金额校验在结算服务的数据库事务中完成，并对合同、验收、应收和回款行使用`select_for_update`：合同项目分配总额不得超过有效合同版本金额；验收累计不得超过项目合同可验收余额；有效开票申请/发票累计不得超过验收可开票余额；核销金额不得超过回款未分配金额和应收未收金额。数据库同时设置非负数、币种一致性和日期范围`CHECK`约束。项目表不保存开票、回款等累计金额；经营看板从明细查询或可重建投影计算。

作废不物理删除原单；发票红冲新增负向发票并通过`original_invoice_id`关联原票；退款、坏账、核销撤回和冲销新增`finance_financial_adjustment`，反向调整通过`source_adjustment_id`形成链。所有终态变更记录操作人、审批和数据变更日志。

## 14. 安全、审计与数据生命周期

数据等级分为L1公开、L2内部、L3敏感、L4严格。工资、证件、银行卡和私人联系方式属于L4；读取明文需要专用权限、最小范围和`audit_sensitive_access_log`。操作日志记录谁在何时对哪个对象执行什么动作；数据变更日志保存非敏感前后值或敏感摘要；登录、导出、同步各有独立日志。Session、Token、密码、工资明细和完整证件号禁止进入应用日志。

可变业务单据遵循草稿→提交→审批→生效→锁定/归档；作废通过状态和反向单据表达。逻辑删除仅适用于尚未形成财务/薪资/审计后果的可变数据，并允许经审批恢复；历史、流水、快照和日志永久追加，不支持普通删除。离职员工停用任职与ERP访问，但人员档案、项目历史、考勤、薪资和审计关系继续保留。已结算、已关账和已发放数据禁止覆盖。

## 15. 表关系、索引与枚举

完整关系、外键、唯一约束和索引分别见配套文件。对范围字段建立联合索引时遵循“公司/主体等值列→状态→时间排序列”；不为每个低选择性字段机械建索引。核心状态枚举及流转在本文末尾给出；新增状态必须经领域评审并同步Migration、服务状态机、OpenAPI和测试。

## 16. 详细模型导航

- [全局与模块ER图](erd/global-erd.md)
- [数据表总清单](database-table-list.md)
- [完整数据字典](database-data-dictionary.md)
- [表关系与业务约束](database-relationships.md)
- [索引设计](database-indexes.md)
- [验收清单](database-review-checklist.md)

## 17. 数据字典与枚举

> 本节中的 `PROJECT_STATUS` 与 `project_project` 是历史全生命周期设计草案，不是当前已落地的项目表或状态契约。当前代码以 `project.status` 和 [项目生命周期与状态流转](../domain/project-lifecycle.md) 为准；未获批准的设计状态不得直接生成 Model、Migration 或 API。

| 字典类型 | 字典编码 | 字典项/存储值/中文含义 | 是否允许扩展 | 状态流转规则 |
| --- | --- | --- | --- | --- |
| employee_status | EMPLOYEE_STATUS | PENDING_ONBOARD待入职、ACTIVE在职、SUSPENDED停职、TERMINATING离职中、TERMINATED已离职 | 允许扩展 | PENDING_ONBOARD→ACTIVE→TERMINATING→TERMINATED；SUSPENDED可回ACTIVE |
| employment_type | EMPLOYMENT_TYPE | INTERN实习、FULL_TIME全职、PART_TIME兼职、CONTRACTOR外包/劳务 | 允许扩展 | 通过生命周期单据变更；员工编号不变 |
| project_status | PROJECT_STATUS | APPLYING申请中、TRIAL试标、QUOTING报价、ESTABLISHED已立项、OPERATING执行中、ACCEPTING验收中、SETTLING结算中、CLOSED已结项、CANCELLED已取消 | 不允许随意扩展 | 由G1-G6阶段门推进；验收通过不等于结项 |
| contract_status | CONTRACT_STATUS | DRAFT草稿、REVIEWING评审中、SIGNED已签署、EFFECTIVE生效、EXPIRED到期、TERMINATED终止、VOID作废 | 受控扩展 | DRAFT→REVIEWING→SIGNED→EFFECTIVE；终态不可覆盖历史 |
| acceptance_status | ACCEPTANCE_STATUS | DRAFT草稿、SUBMITTED已提交、CUSTOMER_REVIEW客户验收、ACCEPTED已通过、REJECTED驳回、VOID作废 | 受控扩展 | ACCEPTED后以新批次/调整记录修正 |
| invoice_status | INVOICE_STATUS | PENDING待开、ISSUED已开、VOID作废、RED_OFFSET红冲、PARTIALLY_PAID部分回款、PAID已回款 | 受控扩展 | 红冲新增红字发票并关联原票 |
| receivable_status | RECEIVABLE_STATUS | OPEN未收、PARTIALLY_SETTLED部分核销、SETTLED已核销、OVERDUE逾期、WRITTEN_OFF已核销坏账、VOID作废 | 受控扩展 | 由有效核销和调整明细驱动 |
| attendance_exception_type | ATTENDANCE_EXCEPTION_TYPE | LATE迟到、EARLY_LEAVE早退、MISSING_IN缺上班卡、MISSING_OUT缺下班卡、ABSENCE旷工、LOCATION异常地点 | 允许扩展 | OPEN→RESOLVED/WAIVED；处理必须留痕 |
| payroll_status | PAYROLL_STATUS | DRAFT草稿、CALCULATED已计算、REVIEWING复核中、APPROVED已批准、LOCKED已锁定、PAID已发放、VOID作废 | 不允许随意扩展 | LOCKED/PAID后不得覆盖，只能生成新修订或冲销 |
| approval_status | APPROVAL_STATUS | DRAFT草稿、RUNNING审批中、APPROVED通过、REJECTED驳回、WITHDRAWN撤回、CANCELLED取消 | 受控扩展 | 审批完成后由领域服务执行业务状态变更 |
| sync_status | SYNC_STATUS | PENDING待处理、PROCESSING处理中、SUCCESS成功、FAILED失败、QUARANTINED隔离、IGNORED忽略 | 受控扩展 | 失败按可重试性有限重试；数据冲突进入隔离 |

## 18. Migration方案

使用Django Migration，不生成或维护Flyway风格`V001__*.sql`。为消除跨应用循环依赖，按以下顺序拆Migration：`masterdata/organization`→`iam_user与Django auth扩展`→`integration_feishu_tenant、integration_inbox_event`→`file_object`→`hr核心表`→`iam_feishu_identity`→`approval`→`crm/project`→`contract/finance`→`time_tracking`→`payroll`→`notification/integration同步明细/audit`。`integration_source_record`和`hr_lifecycle_event.source_inbox_event_id`在依赖双方建成后用后续Migration补FK。

每个应用采用`0001_initial.py、0002_<可读动作>.py`命名；schema、数据回填、约束收紧分成独立Migration，先加可空字段并双读校验，再回填、验证、改非空，最后删除旧字段。已应用Migration不得改写。测试环境依次运行`makemigrations --check --dry-run`、`migrate --plan`、全量升级、目标版本回退和再次升级；预发布用脱敏生产规模数据验证时长与锁；生产在备份、维护窗和审批后执行。破坏性变更不依赖数据库向下回滚，采用expand-contract、功能开关和正向修复Migration；数据灾难使用已验证备份恢复。

## 19. 性能与容量

1～2人团队当前不分库分表，不默认分区。预计三年内项目/合同/薪资低于百万级，打卡、同步和审计日志可能达到千万级；先通过联合索引、键集分页、批量写入和归档解决。列表分页默认`created_at/id`或业务日期/id键集分页；导出走Celery分片生成TOS文件并限时下载。只有单表稳定超过3000万且时间范围查询为主时，再评估按月/年分区。

## 20. 初始化数据

首次部署初始化一个受控超级管理员（随后绑定飞书并关闭普通密码登录）、系统角色、最小权限目录、数据范围模板、业务字典、考勤异常类型、标准薪资项目和默认非密钥配置。生产初始化采用可重复执行的Data Migration或管理命令，禁止手工改生产库。

## 21. 可立即执行的下一步

先评审阻塞项Q-001～Q-006；随后第一批只落地组织、人员、飞书身份和权限表，打通SSO精确匹配与离职停权；第二批落地客户、项目、成员和阶段门；第三批落地合同—验收—开票—应收—回款。考勤和薪资必须在数据来源、算法口径、审批与关账规则确认后再建Migration。

### 组织同步当前落地补充

本文多数表名和数量属于目标设计，不应作为已迁移数据库事实。当前组织同步使用现有 `organization`、`position`、`hr_person` 和任职表，以及 `integration` 新增的 `organization_external_map`、`organization_sync_batch`、`organization_sync_item`、`organization_sync_config`。飞书顶层部门须显式映射到 ERP 公司；初始化读取飞书，切换后 ERP 权威，飞书侧差异只提示不回灌。现有职位迁移保留原表与主键，将归属调整到公司根节点；详见 [操作手册](../runbooks/organization-feishu-sync.md)。
