"""Immutable operation metadata, without domain state."""

from dataclasses import dataclass
from typing import Any

DOMAIN_CATALOG: tuple[dict[str, Any], ...] = (
    {"domain": "annotation", "label": "项目经营与财务", "order": 10},
    {"domain": "approval", "label": "审批待办与治理", "order": 20},
    {"domain": "organization", "label": "组织架构与日历", "order": 30},
    {"domain": "payroll", "label": "职位成本与薪资", "order": 40},
    {"domain": "hr", "label": "人事管理", "order": 50},
    {"domain": "integration", "label": "文件与外部集成", "order": 60},
    {"domain": "iam", "label": "权限与账号治理", "order": 70},
    {"domain": "audit", "label": "安全审计", "order": 80},
)

GROUP_CATALOG: tuple[dict[str, Any], ...] = (
    {"group": "project", "domain": "annotation", "label": "项目经营", "order": 10},
    {"group": "execution", "domain": "annotation", "label": "项目执行与调配", "order": 15},
    {"group": "output", "domain": "annotation", "label": "产出收集", "order": 20},
    {"group": "attendance", "domain": "annotation", "label": "出勤与兼职结算", "order": 25},
    {"group": "operating", "domain": "annotation", "label": "经营看板与核算", "order": 30},
    {"group": "settlement", "domain": "annotation", "label": "结算与财务", "order": 35},
    {"group": "customer", "domain": "annotation", "label": "客户管理", "order": 40},
    {"group": "approval", "domain": "approval", "label": "审批待办", "order": 45},
    {"group": "organization", "domain": "organization", "label": "组织架构", "order": 50},
    {"group": "payroll", "domain": "payroll", "label": "职位成本与薪资", "order": 55},
    {"group": "hr", "domain": "hr", "label": "人事管理", "order": 60},
    {"group": "file", "domain": "integration", "label": "受控文件", "order": 65},
    {"group": "integration", "domain": "integration", "label": "外部集成与飞书", "order": 70},
    {"group": "iam", "domain": "iam", "label": "权限与账号", "order": 75},
    {"group": "audit", "domain": "audit", "label": "安全审计", "order": 80},
)

DOMAIN_BY_KEY = {item["domain"]: item for item in DOMAIN_CATALOG}
GROUP_BY_KEY = {item["group"]: item for item in GROUP_CATALOG}

SCOPE_LABELS: dict[str, str] = {
    "requirement:unpublish": "下架需求",
    "application:direct-initiate": "直接立项",
    "project:reassign": "改派项目经理",
    "trial:result": "登记试标结果",
    "settlement:billing-request:complete-zero": "完成单项零额开票",
    "project:delivery:pause": "暂停项目",
    "project:delivery:resume": "恢复项目",
    "project:delivery:confirm-operating": "确认项目运营",
    "settlement:receipt:create": "旧回款登记（已停用）",
    "settlement:receipt:allocate": "旧回款分配（已停用）",
    "settlement:receipt:reverse": "回款冲销（未开放）",
    "settlement:allocation:reverse": "分配冲销（未开放）",
    "settlement:invoice:create": "创建旧版项目发票",
    "settlement:group-invoice:create": "创建验收组发票",
    "settlement:invoice:reverse": "冲销发票",
    "settlement:invoice:register-receipt": "登记累计回款",
    "settlement:income:create": "登记实际收入",
    "settlement:income:allocate": "追加收入分配",
    "settlement:group:complete-zero": "完成全组零额开票",
    "approval:application:approve": "通过立项审批",
    "approval:application:return": "退回立项审批",
    "approval:quotation:approve": "通过报价审批",
    "approval:quotation:return": "退回报价审批",
    "approval:acceptance:approve": "通过验收审批",
    "approval:acceptance:return": "退回验收审批",
    "file:write": "上传项目受控文件",
    "requirement:ocr": "识别本人上传的需求原图",
    "requirement:write": "创建和修改需求、承接需求",
    "requirement:submit": "提交需求",
    "application:write": "修改和撤回立项申请",
    "application:unified": "提交或确认统一立项申请",
    "application:submit": "提交立项申请",
    "quotation:write": "创建和修改报价",
    "quotation:submit": "提交报价",
    "acceptance:write": "创建、修改和撤回验收",
    "acceptance:submit": "提交验收",
    "project:write": "修改项目基础资料和进展",
    "project:read": "读取项目",
    "quotation:read": "读取报价",
    "requirement:read": "读取需求",
    "application:read": "读取立项申请",
    "trial:read": "读取试标",
    "acceptance:read": "读取验收",
    "settlement:read": "读取结算",
    "approval:read": "读取审批待办",
    "file:read": "查看和下载项目签单、利润、验收及发票文件",
    # Phase 1: Project core extra
    "trial:write": "维护试标复盘与资源借调",
    "project:manual-close": "手动结束项目",
    "acceptance:batch-approve": "批量通过验收",
    "project:create": "PMO直接创建项目",
    "project:member-permissions:write": "保存项目成员权限配置",
    "project:company:change": "变更项目开票客户主体",
    "project:signing:write": "维护项目签单状态",
    "application:force-withdraw": "强制撤回立项申请",
    "trial:correction": "更正试标结果",
    "quotation:signing:confirm": "确认报价签单",
    "quotation:amendment:submit": "提交或直接生效报价变更",
    "quotation:amendment:withdraw": "撤回报价变更申请",
    "quotation:adjustment:resolve": "处置报价差额调整",
    "acceptance:tax-correction:create": "更正验收税率与税额",
    "acceptance:group:approve": "合并审批通过验收组",
    # Phase 1: Project execution
    "subproject:read": "读取子项目与父项目继承",
    "subproject:write": "创建或修改子项目申请",
    "subproject:submit": "提交子项目立项申请",
    "subproject:direct-initiate": "直接立项子项目",
    "subproject:withdraw": "撤回子项目立项申请",
    "scheduling:read": "读取人员调配工作台与列表",
    "scheduling:write": "重试人员调配通知",
    "scheduling:action": "执行人员调配与归还",
    "project:personnel:read": "读取项目人员名册、脱敏用人画像与执行招聘需求",
    "project:personnel:education-attachment:read": "下载项目成员学历证明原件（敏感只读）",
    "external-person:read": "读取外部人员与产出事实",
    "external-person:manage": "核验、合并、拆分外部人员与对账",
    "incentive-plan:read": "读取项目激励计划",
    "incentive-plan:associate": "关联项目激励计划",
    "project:contract:read": "读取与下载项目合同及附件",
    "project:contract:write": "重试项目合同附件归档",
    "notification:read": "读取站内与项目通知",
    "notification:write": "标记通知已读",
    "reminder:read": "读取异常提醒",
    "reminder:write": "标记异常提醒已读",
    # Phase 1: Output, attendance & part-time settlement
    "output:read": "读取项目产出配置、记录与指标",
    "output:write": "维护产出数据源、口径与人员类型",
    "output:sync:submit": "发起历史产出批量补录同步",
    "output:reclassify:confirm": "确认执行历史产出人员类型重分类",
    "attendance:read": "读取PM月度出勤与责任范围",
    "attendance:write": "维护月度出勤草稿与责任范围",
    "attendance:submit": "提交、更正或取消月度出勤生效记录",
    "attendance:reconcile": "裁决月度出勤重复记录",
    "part-time-settlement:read": "读取兼职结算单与明细",
    "part-time-settlement:identity:read": "查看兼职结算证件号（敏感只读）",
    "part-time-settlement:write": "触发兼职结算同步与解析重试",
    "part-time-settlement:link": "确认关联兼职结算与外部人员",
    # Phase 1: Operating dashboard & cost-profit
    "operating:read": "读取经营看板、周报与项目成本利润",
    "operating:write": "提交、编辑与点评经营周报",
    "operating:sources:write": "维护项目外部单价与月度折算天数",
    # Phase 2: Finance, Billing Applications, Cash, Banking & Loan Offsets
    "billing-application:read": "读取开票申请与开票事项",
    "billing-application:write": "提交与撤销 PMO 开票申请",
    "billing-application:return": "退回开票申请",
    "billing-application:complete-zero": "确认零额开票申请办结",
    "billing-application:confirm-company": "确认开票申请客户主体",
    "billing-application:invoice:create": "按开票申请登记发票",
    "cash:read": "读取公司资金概览、日记账与余额",
    "cash:write": "登记资金日记账、业务关联与历史核对",
    "cash:adjust": "办理资金退款、还款、更正与关联调整",
    "cash:bank-account:assign": "归属资金日记账银行账户",
    "cash:legacy:write": "旧总账期初/核对/整行修改（已停用）",
    "bank:read": "读取银行与账户资料、余额与核对记录",
    "bank:write": "维护银行资料",
    "bank-account:write": "新增银行账户",
    "bank-account:manage": "修改或停用银行账户",
    "bank-account:opening": "确认或更正银行账户期初余额",
    "bank-account:reconcile": "登记银行账户余额核对",
    "bank-transfer:read": "读取银行内部转账候选与意向",
    "bank-transfer:write": "配对、取消银行内部转账与意向",
    "bank-import:read": "读取银行流水导入批次与明细",
    "bank-import:source:read": "下载银行对账单原件",
    "bank-import:write": "上传解析银行对账单预览",
    "bank-import:confirm": "确认银行对账单入账、匹配或排除",
    "bank-import:cancel": "撤销银行对账单导入批次",
    "expense-loan-offset:read": "读取报销冲抵借款明细与候选",
    "expense-loan-offset:write": "登记与冲销报销冲抵借款",
    # Phase 2: Customer CRM
    "customer:read": "读取客户档案与开票财务资料",
    "customer:summary:read": "读取客户基础摘要字段",
    "customer:write": "新增、修改客户与重试财务同步",
    "customer:delete": "删除客户档案",
    "customer-company:read": "读取客户公司主体与候选列表",
    "customer-company:write": "新增客户公司主体与重试财务同步",
    "customer-company:update": "变更或停用客户公司主体资料",
    "customer-company:delete": "删除客户公司主体",
    "customer-contact:read": "读取客户联系人与关联项目",
    "customer-contact:write": "新增与修改客户联系人",
    "customer-visit:read": "读取客户拜访记录、汇总与修改历史",
    "customer-visit:write": "新增与修改客户拜访记录",
    # Phase 3: Approval Governance & Extended Reviews
    "approval:routing:read": "读取项目审批路由策略与可改派任务",
    "approval:routing:write": "保存项目审批路由策略",
    "approval:reassign": "改派项目审批待办候选人",
    "approval:quotation-policy:read": "读取报价审批策略",
    "approval:quotation-policy:write": "保存报价审批策略",
    "approval:subproject:approve": "通过子项目立项审批",
    "approval:subproject:return": "退回子项目立项审批",
    "approval:output-backfill:approve": "通过产出历史补采审批",
    "approval:output-backfill:return": "退回产出历史补采审批",
    "approval:attendance-month:approve": "通过PM月度出勤审批",
    "approval:attendance-month:return": "退回PM月度出勤审批",
    "approval:quotation-amendment:approve": "通过报价变更审批",
    "approval:quotation-amendment:return": "退回报价变更审批",
    "approval:contract-renewal:approve": "通过合同续签审批",
    "approval:contract-renewal:return": "退回合同续签审批",
    "approval:recruitment-request:approve": "通过招聘需求审批",
    "approval:recruitment-request:return": "退回招聘需求审批",
    # Phase 3: Organization & Calendar
    "organization:read": "读取公司、部门、岗位与工作地点",
    "organization:write": "维护公司、部门、岗位与工作地点",
    "organization:delete": "删除部门、岗位或工作地点",
    "organization:initialize": "执行公司默认部门结构初始化",
    "organization:calendar:read": "读取公司工作日历、年度节假日预览与同步策略",
    "organization:calendar:write": "单日或批量维护公司工作日历",
    "organization:calendar:apply": "应用年度节假日日历与修改同步策略",
    # Phase 3: Payroll & Position Costs
    "payroll:cost-rate:read": "读取全局分级成本标准",
    "payroll:cost-rate:write": "调整全局分级成本标准",
    "payroll:position-cost:read": "读取岗位成本、变更记录、导入归档与批处理预览",
    "payroll:position-cost:write": "维护、导入与批量变更岗位成本",
    "payroll:entity:read": "读取公司发薪主体列表、下拉项与变更快照（受限）",
    "payroll:entity:write": "新增、编辑与启停公司发薪主体",
    "payroll:profile:read": "读取个人薪资档案、版本历史、成本定级与特殊方案（受限）",
    "payroll:profile:write": "新建与维护个人薪资档案、变动版本、同日冲突排序、线路分段与证件密文",
    "payroll:bank-card:read": "读取员工唯一发薪卡摘要与变更日志（受限）",
    "payroll:bank-card:write": "原子切换员工唯一当前发薪卡",
    "payroll:special-cost:write": "维护员工特殊成本方案与停用回退",
    "payroll:sensitive:export": "受控查看与导出员工薪资/银行卡/身份证明文并记录专属审计",
    "payroll:audit:read": "读取薪资模块专属敏感审计日志（受限）",
    "payroll:closing:retry-notice": "补发本人更正通知",
    "payroll:closing:read": "查看工资月归档与更正历史（受限）",
    "payroll:closing:calculate": "固化完整工资试算",
    "payroll:closing:collect": "核定补贴名单与培训应发",
    "payroll:closing:approval-link": "关联飞书审批单并同步终审归档",
    "payroll:closing:tax-waiver": "确认个税豁免",
    "payroll:closing:lock": "飞书终审后锁账",
    "payroll:closing:reopen": "反锁重算",
    "payroll:profit-commissions:read": "查看项目利润提成试算与确认历史（受限）",
    "payroll:profit-commissions:manage": "核对项目成本底表与项目利润提成试算",
    "payroll:profit-commissions:confirm": "确认项目利润提成过账、绩效补充发布并结转",
    "payroll:profit-commissions:export": "读取标准项目利润提成导出（受限）",
    "payroll:profit-commissions:template": "下载项目利润提成成本与绩效模板（受限）",
    "payroll:funding:read": "读取独立备资预估（受限）",
    "payroll:funding:generate": "生成备资快照",
    "payroll:funding:export": "导出备资快照",
    "payroll:funding:retry-notice": "补发本人备资提醒",
    "payroll:salary-approval:export": "导出审批核对附件",
    "payroll:coverage:read": "读取保障范围（受限）",
    "payroll:coverage:manage": "办理保障任务和底稿",
    "payroll:coverage:confirm": "归档责任险账单",
    "payroll:coverage:export": "导出受控保障名单",
    "payroll:payslips:read": "查看脱敏工资条（受限）",
    "payroll:payslips:summary": "仅查看工资条汇总（受限）",
    "payroll:payslips:manage": "管理核定工资条与送达",
    "payroll:payslips:reconcile-read": "读取内部核对差额（受限）",
    "payroll:payslips:export": "生成受控工资条文件",
    "payroll:payslips:export-read": "读取本人受控工资条导出（受限）",
    "payroll:settlement:export": "生成受控发薪表",
    "payroll:settlement:export-read": "读取本人受控发薪表（受限）",
    "payroll:tax-filings:read": "核对本月申报准备和任务状态（受限）",
    "payroll:tax-filings:confirm": "确认或更正收入分项与单报金额",
    "payroll:tax-filings:prepare": "按报税主体生成申报底表",
    "payroll:tax-filings:download": "按报税主体下载申报底表（受限）",
    "payroll:arrears:template": "下载标准补发表空模板（受限）",
    "payroll:arrears:import": "导入已核标准补发表",
    "payroll:monthly-trial:read": "读取月薪试算与对账（受限）",
    "payroll:monthly-adjustment:write": "受控登记草稿手工工资项",
    "payroll:statutory:read": "读取受限财务导入批次与复核信息",
    "payroll:statutory:review": "预检及复核财务导入草稿",
    "payroll:statutory:confirm": "经页面会话确认后将薪税导入记入代扣台账",
    "payroll:attendance-fusion:read": "读取双线考勤预检异常、核对差异、补导记录与融合底表（受限）",
    "payroll:attendance-fusion:write": (
        "执行双线考勤新版8条预检、推送异常、冻结基线、离职补导与融合封口"
    ),
    "payroll:attendance-fusion:export": "导出双线融合标准考勤底表并写入审计日志",
    "payroll:subsidies:read": (
        "读取专项补贴、内推奖励、见习与小语种资格、稳岗累计及培训补贴只读视图（受限）"
    ),
    "payroll:subsidies:write": "同步专项补贴审批、导入内推与稳岗期初、维护标准配置与按月稳岗核算",
    "payroll:subsidies:export": (
        "受控导出专项补贴、内推奖励、见习/通勤、稳岗或培训补贴标准清单并写入审计日志"
    ),
    "payroll:commissions:read": (
        "读取财务提成导入明细、PM历史亏损台账、Offer保底就高结果及有正提成经理样本池（受限）"
    ),
    "payroll:commissions:write": "导入财务提成汇总表、维护PM历史亏损台账并执行Offer保底就高核算",
    "payroll:commissions:export": (
        "受控导出PM保底就高最终提成表或有正提成经理样本池CSV并写入审计日志"
    ),
    "payroll:social-security:read": (
        "读取五险参保档案、两轮增减员回执、停保提醒、实缴对账台账与离职逾期费用（受限）"
    ),
    "payroll:social-security:write": (
        "维护五险参保档案、两轮增减员回执办结、双模板批量导入与对账预警核验"
    ),
    "payroll:social-security:export": (
        "受控导出五险增减员申报名单、权威月度台账或公司承担离职逾期费用CSV并写入审计日志"
    ),
    # Phase 4: HR Full Lifecycle
    "hr:recruitment:read": "读取招聘需求与配置选项",
    "hr:recruitment:write": "发起、重提、分配、改派与重试招聘需求",
    "hr:recruitment:review": "审批通过或退回招聘需求",
    "hr:candidate:read": "读取候选人名册、详情与到场列表",
    "hr:candidate:attachment:read": "下载候选人简历与证明附件（敏感只读）",
    "hr:candidate:write": "维护候选人确认、日期补录与范围设置",
    "hr:training:read": "读取项目培训周期策略、候选人培训详情与签退记录",
    "hr:training:write": "维护培训策略、记录培训评定、签退核销与重试同步",
    "hr:onboarding:read": "读取入职办理台账、准备资料、异常、交接与工作地点",
    "hr:onboarding:write": "维护入职准备、异常复检/处置、申请公司账号与保存地点",
    "hr:onboarding:register": "执行正式入职登记、重试建档、确认地点或离职退出",
    "hr:onboarding-material:read": "读取入职材料 Offer 源表列表",
    "hr:onboarding-material:sensitive:read": "读取已提交入职材料详情与更正记录（敏感只读）",
    "hr:onboarding-material:write": "同步 Offer 源表、发放材料链接、重试匹配与更正入职材料",
    "hr:contract:read": "读取入职合同、历史合同台账与变更记录",
    "hr:contract:original:read": "下载与批量导出员工签约合同原件（敏感只读）",
    "hr:contract:write": "补录或更正历史合同台账",
    "hr:contract:manage": "恢复/重发/终止入职合同及删除或恢复历史合同",
    "hr:contract-template:read": (
        "读取合同模板版本、白名单变量、发送规则、模拟匹配与签约主体电子签配置"
    ),
    "hr:contract-template:manage": (
        "上传发布停用合同模板、维护多维发送规则与签约主体电子签配置及连通性校验"
    ),
    "hr:contract-batch:read": (
        "查询批量发合同批次、逐人明细、已发布模板选项、发单预检、样例预览与名单解析"
    ),
    "hr:contract-batch:dispatch": (
        "确认并异步批量发送法大大电子合同、外部法大大认领与获取催签链接"
    ),
    "hr:contract-scenario:read": (
        "查询合同主体反查、跨公司换签预检、实习留任草稿、纯兼职例外、缺主合同提醒与社保专项确认书"
    ),
    "hr:contract-scenario:write": (
        "办理跨公司换签双文书、实习留任草稿核定、纯兼职例外提报审核、历史合同批量补录与社保专项确认书"
    ),
    "hr:renewal:read": "读取合同续签列表与详情",
    "hr:renewal:original:read": "下载合同续签原件 PDF（敏感只读）",
    "hr:renewal:write": "扫描发现续签与指派续签确认人",
    "hr:renewal:manage": "办理续签签署、员工/PM 决定、转交 HR、重启与人工办结",
    "hr:person:read": "读取人员花名册、脱敏详情、看板、任职、考勤与人事异动",
    "hr:person:write": "维护个人考勤同步与飞书源资料刷新",
    "hr:person:manage": "执行历史人员补录、调岗、历史任职、月度成本标签与放行异动",
    "hr:person:sync": "执行全量飞书花名册/在职状态同步与经历/附件回填",
    "hr:bank-account:read": "读取人员银行卡信息（敏感只读）",
    "hr:person:attachment:read": "下载人员飞书源附件（敏感只读）",
    # Phase 5: Integration, Feishu, IAM Governance & Security Audit
    "integration:runtime-status:read": "查看系统运行时集成状态",
    "integration:contract-source:read": "读取合同同步来源配置、预检与同步任务历史",
    "integration:contract-source:sync": "触发或重试合同来源异步同步任务",
    "integration:contract-source:manage": "创建、修改或删除合同同步来源配置",
    "integration:candidate-sync:read": "读取候选人同步任务与预检结果",
    "integration:candidate-sync:write": "发起或重试候选人同步任务",
    "integration:finance-approval:read": "读取飞书财务审批记录与汇总",
    "integration:finance-approval:attachment:read": (
        "下载飞书财务审批与兼职结算原始附件（敏感只读）"
    ),
    "integration:finance-approval:write": "重试飞书财务审批读取任务",
    "integration:project-group:read": "读取飞书项目群自动拉群配置与结果",
    "integration:project-group:write": "修改飞书项目群自动拉群配置",
    "integration:project-incentive:read": "读取项目激励审批来源、任务、回填预览与附件元信息",
    "integration:project-incentive:attachment:read": "下载项目激励审批与发放附件（敏感只读）",
    "integration:project-incentive:write": "发起项目激励回填预览或重试任务",
    "hr:certificate-template:read": "读取证明模板库、预盖章底板与变量目录",
    "hr:certificate-template:manage": "维护证明模板库、预盖章底板与发布停用",
    "hr:certificate-dispatch:read": "读取证明申请、批量预检与办理投递记录",
    "hr:certificate-dispatch:write": "登记证明申请、批量开具与单条重试飞书推送",
    "hr:school-document:read": "读取与下载学校原件归档记录",
    "hr:school-document:write": "上传绑定学校原件与更新盖章归档",
    "integration:project-incentive:manage": "维护项目激励来源配置与确认历史回填",
    "integration:feishu:read": "读取飞书同步配置、人事审批定义与对象映射",
    "integration:feishu:manage": "维护飞书组织/岗位/人员及审批目标映射",
    "integration:feishu:directory:read": "读取飞书通讯录同步批次、明细、预检与建号预览",
    "integration:feishu:directory:write": "发起通讯录预览批次、明细裁决与撤销批次",
    "integration:feishu:directory:confirm": "确认通讯录导入落库与批量开通企业登录账号",
    "integration:feishu:person-link:read": "读取飞书人员身份关联状态、历史与预览批次",
    "integration:feishu:person-link:write": "发起飞书人员身份关联预览任务",
    "integration:feishu:person-link:confirm": "确认生效飞书人员身份关联批次",
    "integration:feishu:approval:read": "读取飞书人事审批展示与执行配置/预检/任务",
    "integration:feishu:approval:write": "同步飞书人事审批与重试审批执行实例",
    "integration:feishu:approval:manage": "保存飞书审批执行策略与发起历史考勤审批回填",
    "integration:feishu:outing:read": "读取飞书外出审批记录、正式申请与预览",
    "integration:feishu:outing:write": "同步外出审批、重试读取、提交本地单与刷新状态",
    "integration:feishu:outing:submit": "提交正式飞书外出审批申请",
    "iam:authorization:read": "读取权限管理配置、历史事件与权限诊断",
    "iam:authorization:preview": "预览细粒度业务权限变更与删除影响（敏感只读）",
    "iam:authorization:write": "发布保存或删除细粒度业务权限配置",
    "iam:person-link:read": "查询系统登录账号与人员关联候选列表",
    "iam:person-link:write": "绑定系统登录账号与人员主档",
    "audit:operations:read": "查询业务操作与委托记录",
    "audit:operations:export": "导出脱敏业务操作记录",
    "audit:security-events:read": "查询安全审计事件日志",
    "payroll:cost-grade-center:read": (
        "读取成本等级标准、画像、岗位映射、重评批次、个人时间轴与重算状态"
    ),
    "payroll:cost-grade-center:sensitive:read": (
        "读取含薪资依据的成本等级试算明细与专员岗 M≠0 复核台账（敏感只读）"
    ),
    "payroll:cost-grade-center:write": "维护成本等级标准画像、校验岗位映射草案并发起改版试算预览",
    "payroll:cost-grade-center:publish": "高风险确认发布成本等级改版并批量重评全员标签",
    "payroll:cost-grade-center:retry": "重试失败的成本级别项目异步重算任务",
}


def infer_group(command_id: str, domain: str) -> str:
    prefix = command_id.split(".", 1)[0]
    if domain == "annotation":
        if prefix in {
            "settlement",
            "finance",
            "finance-group",
            "billing-application",
            "cash",
            "cash-journal",
            "cash-balance",
            "bank",
            "bank-account",
            "bank-transfer",
            "bank-import",
            "expense",
            "expense-loan-offset",
        }:
            return "settlement"
        if prefix in {
            "customer",
            "customer-company",
            "customer-contact",
            "customer-visit",
            "customer-projects",
        }:
            return "customer"
        if prefix in {"output"}:
            return "output"
        if prefix in {"attendance", "part-time-settlement"}:
            return "attendance"
        if prefix in {"operating"}:
            return "operating"
        if prefix in {
            "subproject",
            "scheduling",
            "external-person",
            "incentive",
            "incentive-plan",
            "notification",
            "reminder",
        }:
            return "execution"
        return "project"
    if domain == "integration":
        return "file" if prefix == "file" else "integration"
    return domain if domain in GROUP_BY_KEY else "project"


def resolve_scope_label(scope: str, explicit_label: str = "") -> str:
    if explicit_label:
        return explicit_label
    return SCOPE_LABELS.get(scope, scope)


@dataclass(frozen=True)
class OperationSpec:
    command_id: str
    cli_path: tuple[str, ...]
    scope: str
    input_schema: Any
    output_schema: Any
    http_reference: str
    domain: str = "annotation"
    group: str = ""
    title_zh: str = ""
    operation_revision: str = "1"
    pagination_mode: str = "none"
    risk: str = "read"
    idempotency_mode: str = "none"
    idempotency_key_schema: dict[str, Any] | None = None
    domain_idempotency_parameter: str | None = None
    transport: str = "json"
    availability: str = "available"
    reason_code: str | None = None
    reason: str | None = None
    confirmation_mode: str = "none"
    domain_idempotency_mapping: str = "identity"
    async_mode: str = "sync"
    binary_spec: dict[str, Any] | None = None
    # 仅用于发现正式入口，不转发旧命令的参数、授权或幂等键。
    replacement_commands: tuple[str, ...] = ()

    @property
    def resolved_group(self) -> str:
        return self.group or infer_group(self.command_id, self.domain)

    @property
    def resolved_title(self) -> str:
        return self.title_zh or resolve_scope_label(self.scope)

    @property
    def unavailable_hint(self) -> str:
        reason = self.reason or "命令未开放"
        if self.replacement_commands:
            return f"{reason} 正式入口：{'、'.join(self.replacement_commands)}"
        return reason

    def manifest(self):
        return {
            "command_id": self.command_id,
            **({"transport": self.transport} if self.transport != "json" else {}),
            "cli_path": list(self.cli_path),
            "domain": self.domain,
            "group": self.resolved_group,
            "title_zh": self.resolved_title,
            "scope": self.scope,
            "risk": self.risk,
            "availability": self.availability,
            "reason_code": self.reason_code,
            "reason": self.reason,
            **(
                {"replacement_commands": list(self.replacement_commands)}
                if self.replacement_commands
                else {}
            ),
            "operation_revision": self.operation_revision,
            "minimum_protocol_version": "1",
            "input_schema": self.input_schema.model_json_schema(),
            "output_schema": self.output_schema.model_json_schema(),
            "http_reference": self.http_reference,
            "idempotency_mode": self.idempotency_mode,
            "idempotency_key_schema": self.idempotency_key_schema,
            "domain_idempotency_key": {
                "parameter": self.domain_idempotency_parameter,
                "mapping": self.domain_idempotency_mapping,
                "must_match": True,
            }
            if self.domain_idempotency_parameter
            else None,
            "confirmation_mode": self.confirmation_mode,
            "audit_action": "cli_command",
            "pagination_mode": self.pagination_mode,
            **({"async_mode": self.async_mode} if self.async_mode != "sync" else {}),
            **({"binary_spec": self.binary_spec} if self.binary_spec is not None else {}),
        }


@dataclass(frozen=True)
class SensitivePreview:
    canonical_params: dict
    bindings: dict
    impact: dict
