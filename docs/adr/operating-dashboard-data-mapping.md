# 经营工作台数据来源映射（T01）

审计日期：2026-10-26。代码基准：`f9f230687531d9af05a7c4c002f808f775879552`，工作树为 `project-flow-rev7`。本报告只做代码与需求映射，不查询数据库、不访问真实人员/薪资/财务数据，不修改业务代码、不创建表或迁移。

依据：[r27冻结原文](../superpowers/specs/2026-10-26-operating-dashboard-source-r27.md) §4.1、§4.7、§4.10、§4.11；[实施方案T01](../superpowers/plans/2026-10-26-operating-workbench.md)。冻结公式基线为 `MMOS1.0-WEEKLY-20261023-V1`。文档“上游字段均存在”的原文说的是1.0只读schema，**不是2.0这些字段均已落地**。

用户已批准实施；本次已确认第一版只新建本周周报，已有历史周记录可以修改。该确认覆盖早期计划的“历史周归属待定”中第一版开放范围，但不允许修改首次提交日期、任意新建历史周或猜测其迁移归属。新增维护入口与包月日/月范围仍待答复。字段未确认不得据候选建库。

## 1. 结论与计数

完整集合为 **91项 = 38周输出 + 52上游 + 1内部周期**；同名但不同来源的字段独立计数，未把日记账、公司日历、环比、确认状态等追加为第92项。机器可读明细见 [CSV](operating-dashboard-data-mapping.csv)，与下表逐项一致。

| 判定 | 周输出 | 上游 | 内部周期 | 合计 |
|---|---:|---:|---:|---:|
| 可直接复用 | 3 | 20 | 0 | 23 |
| 需派生 | 20 | 6 | 1 | 27 |
| 缺失 | 11 | 17 | 0 | 28 |
| 语义待确认 | 4 | 9 | 0 | 13 |

“可直接复用”只表示结构化字段和取得路径存在，**不代表生产已填齐、权限已覆盖经营角色或经营聚合已实现**。“需派生”表示业务推导可定位，依赖缺失时仍被阻断，不等于可上线。“缺失”包括仅有未约束JSON骨架而无业务字段/服务。“语义待确认”表示有相近候选但还不能证明与冻结输入相同。

52项上游分布：项目主库6、内部产出11、公司外部产出11、计价与绩效规则15、包月项目每月天数3、人员主库2、职位成本4。38项输出分布：11普通类型（系统2、PM8、PMO1）、6查找、1编号、20公式。内部周期另列。26公式=周输出20+上游5+内部1；10查找=周输出6+上游4。

## 2. 代码证据与边界

下表证据字母定位审计文件及行号；运行时只能经所属模块公开服务，不得跨模块直接导入这些use_cases。列出的现有服务用于证明候选可取得，不代表无需增设批量、受经营权限控制的查询投影。

| 证据 | 位置 |
|---|---|
| P | [annotation/models/projects.py:19](../../apps/erp-server/src/modules/annotation/models/projects.py)；[annotation/services.py:122](../../apps/erp-server/src/modules/annotation/services.py) |
| Q | [annotation/models/quotations.py:9](../../apps/erp-server/src/modules/annotation/models/quotations.py)；[annotation/use_cases/quotation_queries.py:391](../../apps/erp-server/src/modules/annotation/use_cases/quotation_queries.py)；[annotation/services.py:131](../../apps/erp-server/src/modules/annotation/services.py) |
| O | [annotation/models/output_facts.py:82](../../apps/erp-server/src/modules/annotation/models/output_facts.py)；[annotation/use_cases/output_normalization.py:18](../../apps/erp-server/src/modules/annotation/use_cases/output_normalization.py)；[annotation/services.py:454](../../apps/erp-server/src/modules/annotation/services.py) |
| N | [annotation/use_cases/output_normalization.py:110](../../apps/erp-server/src/modules/annotation/use_cases/output_normalization.py)；[annotation/use_cases/output_mapping.py:9](../../apps/erp-server/src/modules/annotation/use_cases/output_mapping.py)；[integration/dto/project_tables.py:8](../../apps/erp-server/src/modules/integration/dto/project_tables.py) |
| H | [hr/models/people.py:6](../../apps/erp-server/src/modules/hr/models/people.py)；[organization/models.py:40](../../apps/erp-server/src/modules/organization/models.py)；[hr/services.py:41](../../apps/erp-server/src/modules/hr/services.py) |
| C | [payroll/models.py:76](../../apps/erp-server/src/modules/payroll/models.py)；[payroll/services.py:1](../../apps/erp-server/src/modules/payroll/services.py)；[annotation/models/projects.py:405](../../apps/erp-server/src/modules/annotation/models/projects.py) |
| S | [annotation/use_cases/output_queries.py:254](../../apps/erp-server/src/modules/annotation/use_cases/output_queries.py)；[annotation/services.py:484](../../apps/erp-server/src/modules/annotation/services.py) |
| M | [annotation/models/monthly_attendance.py:4](../../apps/erp-server/src/modules/annotation/models/monthly_attendance.py)；[annotation/services.py:10](../../apps/erp-server/src/modules/annotation/services.py) |
| F | [annotation/models/settlement.py:30](../../apps/erp-server/src/modules/annotation/models/settlement.py)；[annotation/models/settlement.py:120](../../apps/erp-server/src/modules/annotation/models/settlement.py)；[annotation/models/legacy_finance.py:39](../../apps/erp-server/src/modules/annotation/models/legacy_finance.py)；[annotation/models/legacy_finance.py:93](../../apps/erp-server/src/modules/annotation/models/legacy_finance.py)；[annotation/services.py:145](../../apps/erp-server/src/modules/annotation/services.py) |

- **内外事实不能直接混算。** ProjectOutputFact共用一张事实表，normalization主要校验内部/外部身份。person_type为空、有细分名称、人员关联为空、SUMMARY覆盖明细及子项目归属均需明确；不能仅以“不是INTERNAL”全部归外部。现有output_summary按当前logical_source_id选择并处理SUMMARY覆盖，不提供经营岗位/人员类型拆分；不可把整项目汇总当内部或外部明细。W03是周人工确认量，与产出confirmation_status不同。
- **外部质检通过量尚未确证。** 标准列与NUMBERS只有“有效产出量”，没有“质检通过量”。每来源显式field_mapping能力存在，但不能据此宣布两个业务量等价；inspected_quantity是被抽检量，也不能作为通过量。
- **细分外部计价分类未证明完整。** “外部/EXTERNAL”身份类型与“兼职、旌渝、学校……”成本分类是不同语义。可存任意文本和raw_fields不能证明已具备规范分类及映射。
- **报价不是完整计价规则表。** ProjectQuote已具备project、pricing_method、unit_price、currency、状态和版本；ProjectRequirement也有pricing_method。应确认获准的有效报价及历史取价，不能用最近一条/草稿兜底。11个外部分类单价尚缺结构化维护。
- **JSON骨架不等于能力。** PositionCost/PositionCostHistory只有status/details/时间；payroll.services只有模块说明。ProjectCost、ProjectDailyOperation、ProjectDailyOutputSummary亦没有周经营定义。它们不能作为已实现成本、周记录或日归属的证据。
- **人员实时职位可以追溯。** Person.employee_no、Person.position与Position.position_name已结构化；EmploymentAssignment历史职位快照不能替换冻结公式要求的实时最新职位。项目角色即使来源别名为“职务”，也不能冒充人员主库实时职位。
- **缺失传播。** nullable数值、missing_columns、上游错误、无匹配/多匹配和无有效比例须保留来源与原因。原式IFERROR的0不是“资料已齐全”；服务/API不得以0补未知金额。
- **取数权限须重新验证。** 现有产出接口、人员详情、报价详情各自有权限；“能访问经营看板”不自动获得工资、人事或原台账明细。应提供所需最小投影，按真实Session和项目范围约束。

## 3. 91项明细

每项的责任人是文档已有业务归属或待指派责任角色，不把模块名当作已确定的自然人。代码候选为审计定位，不是新增字段DDL。表中的派生依赖可包含尚缺输入；请一并阅读备注及第4节阻断项。

### 周输出（38项）

| 编号 | 来源·字段 | 判定 | 真实候选 / 取得路径 | 责任人/模块 | 备注与缺失处理 | 证据 / 原文 |
|---|---|---|---|---|---|---|
| W01 | 周报 · 项目名称 | 可直接复用 | annotation.Project.project_name；annotation.services.project_detail / projects | 项目维护责任人 / annotation | 按当前项目上下文带入；以稳定项目ID关联，不能手填改名。 | P；r27 §4.1 |
| W02 | 周报 · 提交日期 | 缺失 | 无周报首次提交字段；Project.created_at不是候选业务值；无周报保存公开服务 | PM/PMO提交；系统 / annotation | 首次成功保存固化；仅新建本周，已有历史周可修改但不改提交日期。 | P；r27 §4.1；用户后续确认 |
| W03 | 周报 · 核对有效量 | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 数值；必填且0与空不同，不能以自动量代填；包月输入单位待裁决。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W04 | 周报 · 本周项目补贴发生费用（元） | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 数值；必填，无发生明确填0，不除1.06。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W05 | 周报 · 本周额外成本计算（元） | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 数值；必填，无发生明确填0，不除1.06。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W06 | 周报 · 关键偏差（人员、质量、交付、亏损维度上存在的问题） | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 文字必填；无风险也需说明，不复用项目级key_progress覆盖历史周。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W07 | 周报 · 针对性应对措施 | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 文字必填；与周偏差独立保存。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W08 | 周报 · 下周计划（完成量） | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 选填；数量单位待确认，不增加必填条件。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W09 | 周报 · 下周上人计划 | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 选填；周五提醒不使其变成必填。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W10 | 周报 · 补充备注 | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PM本人，PMO可代填 / annotation | 选填；不能复用Project.remarks承担全部周版本。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W11 | 周报 · 批注列（由PMO填写） | 缺失 | 无结构化周记录字段；ProjectDailyOperation.details / ProjectCost.details仅JSON骨架；无周报写入公开服务 | PMO / annotation | 仅PMO选填；独立权限/版本，不覆盖PM说明。 保存失败不得改变有效输入。 | P、C；r27 §4.1、§7.1 |
| W12 | 周报 · 主项目 | 语义待确认 | Project.parent.project_name；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 源是unique聚合；parent为一对一父关系，普通项目空父是否代表自身待确认，不自动补自身。 | P；r27 §4.11 |
| W13 | 周报 · 主项目名称 | 语义待确认 | Project.parent.project_name；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 源是raw_value，与主项目unique不是相同聚合；父项目空值与历史名称映射待确认。 | P；r27 §4.11 |
| W14 | 周报 · PM | 可直接复用 | Project.pm → hr.Person；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 真实负责人关系已存在；空值报缺项，不能用当前操作者冒充负责人。 | P；r27 §4.11 |
| W15 | 周报 · 带教PM | 可直接复用 | Project.mentor_pm → hr.Person；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 真实带教关系存在；是否为空依实际记录，不以deputy_pm兜底。 | P；r27 §4.11 |
| W16 | 周报 · 计价方式 | 语义待确认 | ProjectQuote.pricing_method；ProjectRequirement.pricing_method；annotation.services.quotation_detail / quotations（非经营生效价服务） | 项目/报价维护责任人 / annotation | 报价/需求均有字段，选择哪一生效报价及历史期间规则未对齐源主库唯一值。 | Q；r27 §4.11 |
| W17 | 周报 · 项目单价（元） | 需派生 | ProjectQuote.unit_price + pricing_method；annotation.services.quotation_detail / quotations（非经营生效价服务） | 项目/报价维护责任人 / annotation | 公式23包天除8，其他不变；先解决生效报价、币种/含税语义与匹配问题，不重复除8。 | Q；r27 §4.11 |
| W18 | 周报 · WEEK_ID | 缺失 | 无周报自动编号；ProjectCodeSequence仅项目编号；无周报编号服务 | 系统 / annotation | 不能用项目编号或产出记录ID冒充周报编号；编号格式与唯一规则需明确。 | P；r27 §4.1 |
| W19 | 周报 · 开始时间 | 需派生 | 提交日期 → 最近周五；无周经营公式公开服务；需周报首次提交上下文 | 系统 / annotation | 首次提交日期尚缺；历史已建周不能随修改日重新定位。 | P；r27 §4.10 公式01 |
| W20 | 周报 · 结束时间 | 需派生 | 开始时间 + 6天；无周经营公式公开服务；需周报首次提交上下文 | 系统 / annotation | 周五至周四；使用业务日期。 | P；r27 §4.10 公式02 |
| W21 | 周报 · 中级项目经理出勤人天 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按公式03职位过滤并合计/8；需内部身份分组及实时职位匹配。 | O、N、H；r27 §4.10 公式03 |
| W22 | 周报 · 项目经理出勤人天 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按公式04职位过滤并合计/8；不可用项目负责人字段代替职务。 | O、N、H；r27 §4.10 公式04 |
| W23 | 周报 · 项目助理出勤人天 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按公式05职位过滤并合计/8；项目角色列不等于人员实时职位。 | O、N、H；r27 §4.10 公式05 |
| W24 | 周报 · 高级项目助理 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按公式06职位过滤并合计/8；保留源列名称。 | O、N、H；r27 §4.10 公式06 |
| W25 | 周报 · 质控组长（QA）出勤人天 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按公式07职位过滤并合计/8。 | O、N、H；r27 §4.10 公式07 |
| W26 | 周报 · 全职（已缴社保）出勤人天 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 公式08仅按指定职位过滤；没有社保判断，不能宣称已验证缴费。 | O、N、H；r27 §4.10 公式08 |
| W27 | 周报 · 线下实习生出勤人天 | 需派生 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按公式09列明职位过滤并合计/8。 | O、N、H；r27 §4.10 公式09 |
| W28 | 周报 · 线上实习生出勤人天 | 语义待确认 | 内部产出.attendance_hours + Person.position.position_name；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 公式10的OR有连续逗号；空参数等价语义待裁决，不自行修复。 | O、N、H；r27 §4.10 公式10 |
| W29 | 周报 · 外部人员出勤时长 | 需派生 | 外部产出.attendance_hours；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按日期和项目合计小时；外部分类仍待证实，不改为人天。 | O、N、C、S；r27 §4.10 公式11 |
| W30 | 周报 · 本周外部人员作业发生费用（元） | 需派生 | 外部产出成本（U21；公式21，尚无实现）；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 需外包规则/分类/质检通过量；产出成本已经含试标。 | O、N、C、S；r27 §4.10 公式12 |
| W31 | 周报 · 本周外部试标成本（如有） | 需派生 | ProjectOutputFact.trial_cost；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 按外部事实合计；空列不能当作无费用，不在总成本重复加一次。 | O、N、C、S；r27 §4.10 公式13 |
| W32 | 周报 · 合计成本发生（元） | 需派生 | 内部计算成本 + 外部产出成本 + W04 + W05；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | ProjectCost.details不能证明成本闭环；内部/外部计算缺依赖时必须标不完整。 | O、N、C、S；r27 §4.10 公式14 |
| W33 | 周报 · 项目产出有效量级 | 需派生 | 内部effective_quantity / 外部质检通过量；双方settlement_hours；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 计件排除内部质检/质检/检查；外部质检通过量映射未确认，不以effective_quantity直接替代。 | O、N、C、S；r27 §4.10 公式15 |
| W34 | 周报 · 本周有效产值预估（元） | 需派生 | W03核对量、W17价格、自动量、客户当月天数、I01；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 遵循三分支；包月空核对不除1.06；天数、价格或单位缺失不得补造。 | O、N、C、S；r27 §4.10 公式16 |
| W35 | 周报 · 本周收支利润预估（元） | 需派生 | 本周有效产值预估 − 合计成本发生；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 两项依赖均有效才视为完整，不以现金净额替代。 | O、N、C、S；r27 §4.10 公式17 |
| W36 | 周报 · 利润率（%） | 需派生 | 本周收支利润预估 / 本周有效产值预估；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 零分母标无有效比例；汇总以总利润/总产值，不平均周比例。 | O、N、C、S；r27 §4.10 公式18 |
| W37 | 周报 · 现有作业人数 | 需派生 | 内外ProjectOutputFact.person_name + work_type=标注；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 两集合分别姓名去重后相加；不改为跨集合工号去重；需要明细不能从SUMMARY反推。 | O、N、C、S；r27 §4.10 公式19 |
| W38 | 周报 · 现有质检人数（包含项目助理） | 需派生 | 内外ProjectOutputFact.person_name + work_type in 质检/项目助理；无周经营公式公开服务；annotation.services.output_records / output_summary（非经营聚合） | 系统 / annotation | 严格按公式20过滤，两集合分别姓名去重相加；不自行加入内部质检/检查。 | O、N、C、S；r27 §4.10 公式20 |

### 上游（52项）

| 编号 | 来源·字段 | 判定 | 真实候选 / 取得路径 | 责任人/模块 | 备注与缺失处理 | 证据 / 原文 |
|---|---|---|---|---|---|---|
| U01 | 项目主库 · 项目名称 | 可直接复用 | Project.project_name；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 系统项目关联键；不按显示名称猜新项目。 | P、Q；r27 §4.7 |
| U02 | 项目主库 · 主项目名称 | 语义待确认 | Project.parent.project_name；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 空父/普通项目自身及unique/raw_value语义同W12/W13。 | P、Q；r27 §4.7 |
| U03 | 项目主库 · 计价方式 | 语义待确认 | ProjectQuote.pricing_method / ProjectRequirement.pricing_method；annotation.services.quotation_detail / quotations | 项目/报价维护责任人 / annotation | 来源优先级、有效报价及历史生效选择待确认。 | P、Q；r27 §4.7 |
| U04 | 项目主库 · PM | 可直接复用 | Project.pm；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 真实负责人；空关联标缺失。 | P、Q；r27 §4.7 |
| U05 | 项目主库 · 带教PM | 可直接复用 | Project.mentor_pm；annotation.services.project_detail / projects | 项目/报价维护责任人 / annotation | 带教与副PM分别存储，不混用。 | P、Q；r27 §4.7 |
| U06 | 项目主库 · 单价 | 语义待确认 | ProjectQuote.unit_price / currency / status；annotation.services.quotation_detail / quotations | 项目/报价维护责任人 / annotation | 报价已结构化；不能把最新创建或草稿价格当经营有效价，币种/含税及历史规则待确认。 | P、Q；r27 §4.7 |
| U07 | 内部产出记录 · 项目名称 | 可直接复用 | ProjectOutputFact.project → Project.project_name；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 按事实外键所属项目；子项目归属需保留subproject_identifier。 | O、N、H、C；r27 §4.7 |
| U08 | 内部产出记录 · 日期 | 可直接复用 | ProjectOutputFact.work_date；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 业务日期已规范化；不用created_at/updated_at。 | O、N、H、C；r27 §4.7 |
| U09 | 内部产出记录 · 职务 | 需派生 | ProjectOutputFact.employee_no → Person.employee_no → Person.position.position_name；hr.services.person_detail（需增加最小批量投影） | 产出维护/人事成本责任人 / annotation、hr、payroll | 原查找取实时最新职位；normalized_fields[项目角色]虽可映射职务列，但不替代人员主库查找。 | O、N、H、C；r27 §4.7 |
| U10 | 内部产出记录 · 出勤工时 | 可直接复用 | ProjectOutputFact.attendance_hours；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 可空Decimal；缺列/空值保留原因，不能补0。 | O、N、H、C；r27 §4.7 |
| U11 | 内部产出记录 · 计算成本 | 需派生 | 出勤工时 × 职位月份小时成本；ProjectCost.details不是计算结果；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 公式22；尚缺岗位周期成本，IFERROR=0与资料完整性分开。 | O、N、H、C；r27 §4.7 |
| U12 | 内部产出记录 · 工作类型 | 可直接复用 | ProjectOutputFact.work_type；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 文本已存；严格按冻结原文过滤，不自行合并质检与检查。 | O、N、H、C；r27 §4.7 |
| U13 | 内部产出记录 · 有效产出量 | 可直接复用 | ProjectOutputFact.effective_quantity；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 明确标准列有效产出量；不等同外部质检通过量。 | O、N、H、C；r27 §4.7 |
| U14 | 内部产出记录 · 项目结算工时 | 可直接复用 | ProjectOutputFact.settlement_hours；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 标准列项目结算工时；不以出勤工时填空。 | O、N、H、C；r27 §4.7 |
| U15 | 内部产出记录 · 姓名 | 可直接复用 | ProjectOutputFact.person_name；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 保留来源姓名/已有人员名称回退行为；人数依原式姓名去重，同名风险仍在。 | O、N、H、C；r27 §4.7 |
| U16 | 内部产出记录 · 员工编号 | 可直接复用 | ProjectOutputFact.employee_no；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 来源标准列是工号，身份按Person.employee_no匹配；不按姓名自动绑定。 | O、N、H、C；r27 §4.7 |
| U17 | 内部产出记录 · 周期 | 需派生 | ProjectOutputFact.work_date 格式化YYYY-MM；annotation.services.output_records / output_summary（非经营聚合） | 产出维护/人事成本责任人 / annotation、hr、payroll | 公式25，取记录日期月份，不取周报提交月份。 | O、N、H、C；r27 §4.7 |
| U18 | 公司外部产出记录 · 项目名称 | 可直接复用 | ProjectOutputFact.project → Project.project_name；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 同内部项目键；外部身份分组为前置条件。 | Q、O、N；r27 §4.7 |
| U19 | 公司外部产出记录 · 日期 | 可直接复用 | ProjectOutputFact.work_date；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 以产出业务日期归属；不能用同步时间。 | Q、O、N；r27 §4.7 |
| U20 | 公司外部产出记录 · 出勤工时 | 可直接复用 | ProjectOutputFact.attendance_hours；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 字段存在但外部覆盖率未核验；空值不补0。 | Q、O、N；r27 §4.7 |
| U21 | 公司外部产出记录 · 产出成本 | 需派生 | 人员类型、对应外包单价、质检通过量/出勤工时 + trial_cost；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 公式21无现成服务；缺规则/分类/质检量，当前不可计算完整金额；方案一计件引用台湾价；方案二默认0再加试标。 | Q、O、N；r27 §4.7 |
| U22 | 公司外部产出记录 · 试标成本 | 可直接复用 | ProjectOutputFact.trial_cost；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 标准数值列存在；保留null与缺列，不二次计入总成本。 | Q、O、N；r27 §4.7 |
| U23 | 公司外部产出记录 · 工作类型 | 可直接复用 | ProjectOutputFact.work_type；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 按原式不同用途过滤，不统一扩大排除范围。 | Q、O、N；r27 §4.7 |
| U24 | 公司外部产出记录 · 质检通过量 | 语义待确认 | 近似候选ProjectOutputFact.effective_quantity；无独立qc_pass_quantity字段/标准列；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | NUMBERS及OUTPUT_COLUMNS没有质检通过量；显式映射能力不证明语义相同。须确认来源与单位后独立规范，不能直接等同有效产出量。 | Q、O、N；r27 §4.7 |
| U25 | 公司外部产出记录 · 项目结算工时 | 可直接复用 | ProjectOutputFact.settlement_hours；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 与出勤工时分列；非计件参考量使用该列。 | Q、O、N；r27 §4.7 |
| U26 | 公司外部产出记录 · 姓名 | 可直接复用 | ProjectOutputFact.person_name；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 按外部集合姓名去重；无工号外部可按名称散列person_key，这不等于完整外部身份主库。 | Q、O、N；r27 §4.7 |
| U27 | 公司外部产出记录 · 计价方式 | 语义待确认 | ProjectOutputFact.project → ProjectQuote.pricing_method；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 原查找来自项目主库；事实没有专用计价方式列，生效报价待确认。 | Q、O、N；r27 §4.7 |
| U28 | 公司外部产出记录 · 人员类型 | 语义待确认 | ProjectOutputFact.person_type / Person.person_type、employment_type；annotation.services.output_records / output_summary（非经营聚合） | 产出/外部人员维护责任人 / annotation、hr | 产出身份主要处理内部/外部；字段可存任意文本不证明兼职/旌渝/学校等分类完整。无工号仅细分类型可能无法通过当前normalize_identity。 | Q、O、N；r27 §4.7 |
| U29 | 计价与绩效规则 · 用于公式计算的价格 | 需派生 | ProjectQuote.unit_price + pricing_method；无经营价格公开服务；quotation_detail提供报价候选 | 报价维护责任人 / annotation | 公式23包天/8，其余不变；依赖U06生效报价口径，不能重复换算。 | Q；r27 §4.7 |
| U30 | 计价与绩效规则 · 适用项目 | 语义待确认 | ProjectQuote.project；annotation.services.quotation_detail / quotations | 报价/外包规则责任人 / annotation | 客户报价有项目外键，但未发现统一外包价规则实体；不能认为一份客户报价覆盖所有外部规则。 | Q；r27 §4.7 |
| U31 | 计价与绩效规则 · 计价方式 | 语义待确认 | ProjectQuote.pricing_method；annotation.services.quotation_detail / quotations | 报价/外包规则责任人 / annotation | 原式按项目查找主库计价；需明确选择与历史生效，与U03一致。 | Q；r27 §4.7 |
| U32 | 计价与绩效规则 · 兼职单价（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U33 | 计价与绩效规则 · 旌渝单价（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U34 | 计价与绩效规则 · 学校单价（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U35 | 计价与绩效规则 · 大地单价（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U36 | 计价与绩效规则 · 洛阳拓启（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U37 | 计价与绩效规则 · 博智领才（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U38 | 计价与绩效规则 · 成都爱智（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U39 | 计价与绩效规则 · Kol嫉俗-方案2（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。方案二不能自动映射到本列。 | Q、C；r27 §4.7 |
| U40 | 计价与绩效规则 · 台湾晶赞（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U41 | 计价与绩效规则 · 智数（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。 | Q、C；r27 §4.7 |
| U42 | 计价与绩效规则 · 方案一（件单价/时薪） | 缺失 | 无对应结构化外包价字段；ProjectQuote.unit_price是客户报价候选；无外包计价规则公开服务 | 外包规则业务责任人待指派；模块归属待定 | 缺少规则维护、项目/计价匹配及有效版本；不从details猜键、不以客户价代替。冻结公式计件分支仍引用台湾价。 | Q、C；r27 §4.7 |
| U43 | 计价与绩效规则 · 单价 | 语义待确认 | ProjectQuote.unit_price；annotation.services.quotation_detail / quotations | 报价维护责任人 / annotation | 原查找取项目主库单价；客户有效报价选择、历史时点与币种需确认，不能使用外包价。 | Q；r27 §4.7 |
| U44 | 包月项目每月天数 · 项目名称 | 缺失 | Project.project_name / project_id仅关联目标候选；无客户月天数公开服务 | 客户/项目计价责任人待指派；模块归属待定 | 项目存在不代表有客户月天数记录。 | P、M；r27 §4.7 |
| U45 | 包月项目每月天数 · 适用周期 | 缺失 | 无包月天数周期字段；EffectiveMonthlyAttendance.month不是该事实；无客户月天数公开服务 | 客户/项目计价责任人待指派；模块归属待定 | 出勤月份不是客户要求天数有效周期，不复用出勤表推断。 | P、M；r27 §4.7 |
| U46 | 包月项目每月天数 · 当月客户要求出勤天数 | 缺失 | 无对应字段；月出勤明细不是客户要求天数；无客户月天数公开服务 | 客户/项目计价责任人待指派；模块归属待定 | 不可用自然天数/公司工作日数/实际出勤反推；项目+提交月份匹配，NTH(1)多匹配规则待确认。 | P、M；r27 §4.7 |
| U47 | 人员主库（责任人：肖顺） · 职位（实时最新） | 可直接复用 | hr.Person.position → organization.Position.position_name；hr.services.person_detail；需最小批量读取服务 | 源责任人肖顺（2.0责任待确认） / hr、organization | 实时职位明确存在；nullable不证明资料齐全，不能改用EmploymentAssignment历史快照。 | H；r27 §4.7 |
| U48 | 人员主库（责任人：肖顺） · 员工编号 | 可直接复用 | hr.Person.employee_no；hr.services.person_detail | 源责任人肖顺（2.0责任待确认） / hr | 唯一且可空；缺失需报错/核对，不使用姓名邮箱兜底。 | H；r27 §4.7 |
| U49 | 职位成本对照表 · 职位 | 缺失 | PositionCost.details仅JSON；organization.Position仅职位目录；payroll.services当前仅模块说明，无公开成本服务 | 岗位成本业务责任人待指派 / payroll | 没有PositionCost到Position结构化关系；不能凭同名模型认定已维护。 | H、C；r27 §4.7 |
| U50 | 职位成本对照表 · 适用周期 | 缺失 | PositionCost.details / PositionCostHistory.details仅JSON；payroll.services当前仅模块说明，无公开成本服务 | 岗位成本业务责任人待指派 / payroll | 未定义年月、生效范围、唯一约束或版本查询；created_at不是适用周期。 | H、C；r27 §4.7 |
| U51 | 职位成本对照表 · 小时成本 | 需派生 | 职位成本 / 8；无可执行成本服务；payroll.services当前仅模块说明，无公开成本服务 | 岗位成本业务责任人待指派 / payroll | 公式26可明确计算，但职位成本事实缺失，不能生成可用小时价。 | H、C；r27 §4.7 |
| U52 | 职位成本对照表 · 职位成本 | 缺失 | PositionCost.details仅JSON，无金额字段；payroll.services当前仅模块说明，无公开成本服务 | 岗位成本业务责任人待指派 / payroll | 原式小时成本=职位成本/8；日成本单位/维护权限与周期需确认，不能以薪资或人工平均数补齐。 | H、C；r27 §4.7 |

### 内部周期（1项）

| 编号 | 来源·字段 | 判定 | 真实候选 / 取得路径 | 责任人/模块 | 备注与缺失处理 | 证据 / 原文 |
|---|---|---|---|---|---|---|
| I01 | 周报内部 · 周期 | 需派生 | 首次成功提交日期格式化YYYY-MM；无周报内部周期服务 | 系统 / annotation | 公式24；不属于38输出。新建仅本周；历史记录修改不重定周期；包月客户天数按此周期匹配。 | P；r27 §4.10 公式24；用户后续确认 |

## 4. 上线阻断与最小配套范围

这些是对应功能实现前置，不是已批准的字段设计，也不表示必须扩成完整财务/薪资系统。

| 阻断 | 证据/影响 | 需要的裁决或最小事实 | 责任 |
|---|---|---|---|
| 周事实不存在 | W02–W11、W18；没有首次日期、人工值、PMO批注、编号和同项目周唯一事实 | 确认允许字段、金额/数量精度及范围、版本冲突策略；第一版仅新建本周，已存在历史周可改 | PMO业务负责人、annotation |
| 岗位成本不存在业务结构 | U49–U52及C；阻断内部成本与利润完整性 | 职位×周期成本、单位、唯一/多匹配处理、授权维护和最小批量读取 | 成本业务负责人待指派、payroll |
| 外包规则与分类不足 | U21、U24、U28–U43；11类单价缺失，外部质检通过量与有效量不等价 | 分类主源、单价维护、项目/计价匹配、质检通过量映射；保留方案一/方案二冻结分支 | 外部人员/报价责任人待指派、annotation/hr |
| 客户包月天数不存在 | U44–U46，月出勤事实不能替代 | 项目×月份客户要求天数、匹配顺序/重复、有效值；包月核对量单位与日/月跨月范围仍待答复 | 项目计价负责人待指派 |
| 公司工作日历尚无来源 | organization当前仅组织/职位/飞书映射；91项之外的日月扩展前置 | 节假日、调休、版本、零工作日、均摊尾差规则；不用自然日默认代替 | 公司日历责任人待指派、organization职责候选 |
| 主项目及报价语义未统一 | W12/13/16/17、U02/03/06等 | 普通项目空父处理、unique/raw_value、有效报价/币种/历史重算、多匹配NTH(1)取序 | PMO、报价业务负责人 |
| 公式10存在空OR参数 | W28；r27原式连续逗号 | 确认等价解释/黄金样例，不直接删除参数称等价 | 基线业务负责人 |
| 日记账并非已存在统一闭环 | F；只有项目结算、历史收付款与分配候选 | 真实业务日期、方向、金额、期初、摘要、收付款人、有效状态、分配类型/对象/金额及去重；新增维护入口等待确认 | 财务业务负责人、annotation既有财务责任域 |

公司日历、通用日记账、经营计算版本/状态、权限、待办和重算链均不属于91项冻结字段集合，仍必须单独实现/验证。只完成91项清单不能宣称T01整体完成或数据底座已就绪。

### 补充数据准备度证据

主任务代理于2026-10-26通过开发环境ORM对本地共用数据库做只读汇总并提供以下结果，本子任务未自行连接数据库：

| 汇总项 | 数量 |
|---|---:|
| PositionCost | 0 |
| ProjectCost | 0 |
| ProjectOutputFact | 1179 |
| ProjectOutputFact按person_type分组：空字符串 | 1179 |

这些汇总不含个人明细，仅证明该本地数据库在盘点时缺少上述成本行、产出类型全为空；不是生产环境对账。不能据此推断person外键为空、所有记录均为内部人员、所有记录有效，或成本为0。必须先按已批准的身份与分类来源补齐可追溯分组；即使23项基础字段可复用，也不能直接启动内外成本计算。成本模型即使以后出现JSON行，仍需结构化语义和维护闭环验证。

### 财务专项核验（不增加91项计数）

- `SettlementInvoice.issued_on`、`SettlementReceipt.received_on`、金额、状态和分配关联均已结构化，`annotation.services.settlement_invoices / settlement_receipts / project_settlement_summary`为现有公开入口；可继续原开票回款流程并新增受限项目汇总投影。
- `CollectionRecord.received_on`、`Payment.paid_on`及金额、客户/供应商关系是真实模型字段；**不能因文件名legacy或文件头统一说明而把这些已有结构化字段全称为JSON骨架**。
- 上述候选不能证明具备覆盖全部业务的统一日记账（摘要、任意收付款人、期初、收支方向、业务分类和所有分配语义），也不能直接合并新旧CollectionRecord/SettlementReceipt后累加收入。必须明确权威来源、迁移对应与去重键。
- 未开票金额须沿既有结算/验收语义核对，不自行设为周产值减已开票；开票日期、实际到账日期不能换成created_at。财务概览净额不等于经营利润或账户余额。

## 5. 验证记录与限制

### 盘点后的岗位成本进展（2026-10-26）

上文91项计数和旧JSON骨架结论是实施前盘点快照。用户此后提供7—10月65条岗位成本版本，并确认日成本÷8完整精度、按生效月份持续有效。已新增独立的`payroll.PositionCostVersion`模型、按月查询服务及受限管理导入命令，旧PositionCost/PositionCostHistory保持不变；详见[成本版本运行说明](../runbooks/position-cost-versions.md)。后续本地可见性任务已完成共享库迁移、65条导入及管理员维护页面。人员和产出尚未批量接入此来源，另有2条明确缺失的日成本。因此不能据本表导入宣称全体经营成本或工作台计算已就绪。

本子任务只读取本地源码和冻结文档，未启动Django、未自行查询数据库、未访问飞书或互联网；第4节另明确标注主任务提供的本地只读汇总。使用模型字段与公开services导出相互核对，并检索经营周记录、客户月天数、岗位成本、外部价、工作日历等缺口；“未发现”限定于该提交下当前运行时源码，并非对真实业务台账存在性的断言。

文档交付检查：CSV应恰有91条、编号唯一；W01–W38、U01–U52、I01完整；按组/状态汇总与本文一致；38输出、52上游与r27逐项集合一致；证据路径存在。此文不构成生产数据对账或完整远端CI通过记录。

共享知识检索命中的是ChirpFlow质检统计经验，提醒不能把“有效”“通过”“可结算”等指标名直接等同；没有把其他项目统计口径迁移成本项目规则。最终映射结论均以上述本树源码和r27为依据。
