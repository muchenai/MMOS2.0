"""Plain-language purpose of a permission for the admin UI; text only, never grants access.

Moved verbatim from the former frontend overlay (web-admin permissionCatalog.ts) so
the backend catalogue is the single source of permission metadata.
"""

from .finance_field_catalog import FINANCE_WORKSPACE

DESCRIPTIONS = {
    "annotation.manage_attendance_scope": (
        "独立维护 PM、项目或标准部门、PA 代提与有效月份；不会自动授予出勤读取、提报或审核。"
    ),
    "annotation.view_attendance_month_summary": (
        "独立查看跨 PM 人员月度出勤汇总；还需全量出勤读取权限，合计仅使用当前有效出勤天数。"
    ),
    "annotation.reconcile_attendance_duplicates": (
        "核对跨 PM 同项目同员工疑似重复并记录结论；不修改出勤业务值，仍需全量读取和汇总权限。"
    ),
    "annotation.view_monthly_attendance": (
        "查看授权 PM 月表内项目/部门出勤、工资天数及金额和历史；读取、提报、HR 审核分别授权。"
    ),
    "annotation.submit_monthly_attendance": (
        "提报授权 PM 及对象范围内当前月或上个月出勤；不自动取得历史读取或 HR 审核权限。"
    ),
    "annotation.review_monthly_attendance": (
        "HR 审核固定出勤快照，只能通过或驳回；不授予项目出勤全量读取或修改权限。"
    ),
    "annotation.view_project_output": (
        "查看授权项目的产出事实、人员历史和同步任务；不包含来源链接或文件配置。"
    ),
    "annotation.sync_project_output": (
        "同步授权项目最近 15 个自然日的产出；历史日期需补采审核或独立直接补采权限。"
    ),
    "annotation.review_project_output_backfill": (
        "审核授权项目的历史补采申请；只能通过或退回，项目与日期不能修改。"
    ),
    "annotation.bypass_project_output_backfill": (
        "直接补采历史日期；仍须同步权限和对应项目数据范围。"
    ),
    "annotation.view_project": (
        "查看授权范围内的项目；本人范围按项目 PM 判断，不自动取得编辑能力。"
    ),
    "annotation.change_project": (
        "维护项目进展、管理文档和备注；基础资料维护还受全量管理资格限制，不包含改派 PM。"
    ),
    "annotation.manage_all_projects": (
        "现有粗粒度管理权限，涉及全量项目、需求维护及立项管理等能力；"
        "授予前请核对实际职责和影响预览。"
    ),
    "annotation.direct_create_project": (
        "直接立项；还须满足指定部门有效主任职、申请归属与状态等业务条件。"
    ),
    "annotation.manage_customers": "查询和维护客户资料，供需求与项目选择客户使用。",
    "integration.view_finance_approval": (
        "独立查看四类财务审批的来源事实、附件引用和读取结果；不授予重新读取、审批或付款。"
    ),
    "integration.read_finance_approval": (
        "重新读取已授权的飞书财务审批；仍需独立查看权限，"
        "不修改飞书审批结论，不产生实际付款或项目成本。"
    ),
    "annotation.view_settlement": "查看授权项目的开票及回款进度；不包含登记或更正。",
    "annotation.manage_settlement": ("登记和更正发票；仍须满足项目可见性、业务状态和金额校验。"),
    "annotation.record_receipt": ("登记回款并分配至发票；仍须满足业务范围、金额及重复登记校验。"),
    "annotation.view_settlement_summary": (
        "查看可见项目的财务汇总；不包含任何台账或凭证读取权限。"
    ),
    "annotation.view_settlement_invoice": (
        "查看授权项目的发票台账及必要分配信息；不授予回款、应收或验收详情读取。"
    ),
    "annotation.view_settlement_receipt": (
        "查看授权项目的回款与分配行；不授予发票、应收或整体财务汇总读取。"
    ),
    "annotation.view_settlement_receivable": (
        "查看授权项目的应收与余额；不授予完整发票或回款读取。"
    ),
    "annotation.create_settlement_invoice": (
        "登记发票；需项目及发票查看、合法批次、金额与到期日，候选仅含必要信息。"
    ),
    "annotation.reverse_settlement_invoice": (
        "冲销发票；需项目及发票查看，且无有效核销款，须填写原因和凭证。"
    ),
    "annotation.create_settlement_receipt": (
        "登记未分配回款；需项目及回款查看。包含分配行时还需独立分配权限。"
    ),
    "annotation.allocate_settlement_receipt": (
        "将回款分配至同项目应收；需项目及回款查看，不增加应收台账读取。"
    ),
    "annotation.reverse_settlement_receipt": (
        "冲销无有效分配的整笔回款；需项目及回款查看，不授予分配冲销。"
    ),
    "annotation.reverse_settlement_allocation": (
        "冲销一条有效回款分配；需项目及所属回款查看，不授予整笔回款冲销。"
    ),
    "annotation.establish_project": "已随旧版 V1 项目流程下线，仅供历史审计只读，不可新增授权。",
    "annotation.start_project_execution": (
        "已随旧版 V1 项目流程下线，仅供历史审计只读，不可新增授权。"
    ),
    "annotation.request_final_acceptance": (
        "已随旧版 V1 项目流程下线，仅供历史审计只读，不可新增授权。"
    ),
    "annotation.reopen_project_execution": (
        "已随旧版 V1 项目流程下线，仅供历史审计只读，不可新增授权。"
    ),
    "annotation.start_project_settlement": (
        "已随旧版 V1 项目流程下线，仅供历史审计只读，不可新增授权。"
    ),
    "annotation.close_project_manually": (
        "PMO 填写原因后提前结束项目，终止在途生产事项，保留已提交的验收和结算。"
    ),
    "annotation.close_project": (
        "已随旧版 V1 项目流程下线（新版最终验收通过自动结束项目），仅供历史审计只读，不可新增授权。"
    ),
    "annotation.update_project_execution_plan": (
        "已随旧版 V1 项目流程下线，仅供历史审计只读，不可新增授权。"
    ),
    "annotation.confirm_acceptance": ("已随旧版 V1 验收流程下线，仅供历史审计只读，不可新增授权。"),
    "annotation.return_customer_acceptance": (
        "已随旧版 V1 验收流程下线，仅供历史审计只读，不可新增授权。"
    ),
    "annotation.void_acceptance": ("已随旧版 V1 验收流程下线，仅供历史审计只读，不可新增授权。"),
    "annotation.view_project_cost_details": (
        "独立查看项目详情「成本与利润」中的人员成本明细及计算单价；"
        "还需对应项目的经营成本查看权限，不自动放行岗位成本维护或跨项目明细。"
    ),
    "hr.view_person_salary": "查看授权员工的实薪及计薪单位。候选资料须已核实关联到该员工。",
    "hr.record_renewal_salary": "按已签合同人工登记续签实薪。查看已存实薪需单独授权。",
    "hr.view_person_bank_summary": "查看授权员工的银行及开户行摘要，账号最多显示末四位。",
    "hr.view_person_bank_details": (
        "查看授权员工已有的完整收款资料。查看银行卡原件还须具备该员工的资料附件权限。"
    ),
    "payroll.view_payroll_entities": "独立查看公司发薪主体列表与变更快照；不授予新增、编辑或启停。",
    "payroll.manage_payroll_entities": (
        "独立维护公司发薪主体（新增、编辑名称/税号及启停）；与普通人事权限隔离。"
    ),
    "payroll.view_salary_profiles": (
        "独立查看员工个人薪资档案、生效期版本、发薪卡摘要与成本定级；"
        "不含卡号/身份证明文查看或导出。"
    ),
    "payroll.manage_salary_profiles": (
        "独立建档与录入转正/调岗/晋升/实习留任等薪资标准版本及同日冲突排序；与普通人事权限隔离。"
    ),
    "payroll.change_payroll_bank_card": (
        "独立在个人薪资档案与人员主库银行资料中原子切换员工唯一当前发薪卡并记录原因。"
    ),
    "payroll.manage_special_cost_plans": (
        "独立维护员工特殊成本方案标签与起止有效期（如魔鬼训练营阶梯成本），"
        "有效期内优先于常规自动定级。"
    ),
    "payroll.export_sensitive_payroll": (
        "高敏感独立权限：查看员工发薪卡/身份证号明文或导出薪资明文报表，"
        "每次操作强制写入专属不可变审计日志。"
    ),
    "payroll.manage_monthly_salary_adjustments": "考勤封口后，可逐人调整月薪并保留调整依据和记录。",
    "payroll.manage_statutory_imports": "检查并复核导入的个税和公积金数据。确认入账需另行授权。",
    "payroll.confirm_statutory_imports": "核对来源后确认代扣金额。修改工资、归档和导出需另行授权。",
    "payroll.view_monthly_salary_trial": (
        "查看根据已封口的考勤和薪资档案试算的月薪。归档、导出敏感信息和查看工资条需另行授权。"
    ),
    "payroll.view_attendance_fusion": (
        "独立查看双线考勤新版 8 条预检异常、4–8 日基线变动差异与融合标准底表；"
        "与普通人事及项目经理权限隔离。"
    ),
    "payroll.manage_attendance_fusion": (
        "独立执行双线考勤预检、推送异常/转正预警、冻结基线、重读与补导历史离职考勤、"
        "封口确认及导出核对底表。"
    ),
    "payroll.view_subsidy_ledgers": (
        "独立查看专项补贴（AK）、内推奖励、见习补贴（AP）、线下小语种通勤资格（AL）、"
        "稳岗 50 天累计出勤与培训补贴只读视图；与普通人事及项目角色隔离。"
    ),
    "payroll.manage_subsidy_ledgers": (
        "独立同步专项补贴飞书审批、维护补贴标准与门槛、批量导入内推奖励与稳岗期初、"
        "推送矛盾异常及执行按月稳岗累计入档。"
    ),
    "payroll.view_commission_ledgers": (
        "独立查看财务提成导入明细、PM 历史亏损月度台账、Offer 保底折算就高结果及"
        "有正提成经理合计样本池；与普通人事及项目角色彻底隔离。"
    ),
    "payroll.manage_commission_ledgers": (
        "独立预览并确认导入财务提成汇总表、维护 PM 历史亏损期初导入与月度抵扣台账、"
        "确认亏损核对提醒及执行当月 PM Offer 保底就高核算。"
    ),
    "payroll.view_social_security": (
        "独立查看员工五险（养老、基本医疗、大额医疗互助、失业、工伤）参保档案、调基历史、"
        "两轮增减员回执、停保提醒、重庆/成都实缴对账台账及离职逾期费用；与普通人事及项目角色彻底隔离。"
    ),
    "payroll.manage_social_security": (
        "独立维护五险参保档案与调基、同步两轮增减员待办、上传受控回执凭证确认办结、"
        "批量导入重庆/成都双模板实缴明细与税票、核验关闭 5 类对账预警及推送提醒。"
    ),
    "payroll.view_cost_grade_standards": (
        "查看按生效月版本化的 16 项成本等级标准（含薪资上下限、中位值、日成本、级档定位、人员画像）"
        "与交付范围/岗位映射；解耦财务模块门槛，不含日成本改价与项目重算重试。"
    ),
    "payroll.manage_cost_grade_standards": (
        "按生效月维护成本等级名称、中位值、级档定位与人员画像，配置交付部门范围与岗位成本映射，"
        "并发起规则/映射改版试算预览；不含日成本改价与全员批量重评发布。"
    ),
    "payroll.view_cost_grade_mappings": (
        "只读查看按生效月生效的交付部门范围与岗位成本路径映射规则（供 PMO 等协同核对，无编辑权）。"
    ),
    "payroll.publish_cost_grade_reevaluation": (
        "高风险权限：携试算指纹二次确认发布成本等级区间或岗位映射改版（含上线存量校准），"
        "批量重评目标生效月全员成本标签并触发下游项目成本异步重算。"
    ),
    "hr.view_contract_templates": (
        "独立查看合同模板不可变版本、发送规则与签约主体电子签配置；"
        "不包含员工敏感资料或员工合同列表查看权限。"
    ),
    "hr.manage_contract_templates": (
        "独立上传、体检、发布与停用合同模板版本，维护多维发送规则与签约主体电子签配置；"
        "不包含员工敏感资料或员工合同列表查看权限。"
    ),
    "hr.dispatch_contracts": (
        "用于批量发合同、外部合同认领及获取员工催签链接；"
        "需配合对应业务范围权限使用，不得绕过签约主体与防重校验。"
    ),
    "hr.view_certificate_templates": (
        "独立查看公司预盖章底板与证明模板不可变版本；"
        "不包含员工敏感资料、人员列表或空白底板对外发放权限。"
    ),
    "hr.manage_certificate_templates": (
        "独立上传、核准或停用预盖章公司底板，维护并发布证明模板与自定义字段映射；"
        "同一公司同证明类型同时仅允许一个启用版本，不包含员工敏感资料查看权。"
    ),
    "hr.issue_certificates": (
        "用于批量预检、样例预览、开具单方证明并经飞书机器人单聊推送给员工本人，"
        "以及查询投递结果与受控单条重试；需配合人员可见范围使用。"
    ),
    "hr.manage_school_documents": (
        "用于分类上传与绑定实习鉴定表、实习三方、就业三方原件并维护用章办理记录；"
        "上传绑定仅归档原件，不触发签署或改写主合同状态。"
    ),
    "hr.manage_people": "人员基础资料维护配置，不包含工资、薪资明细或完整简历权限。",
    "hr.manage_assignment": (
        "主任职维护配置，涉及部门、职位、主管及任职历史；不等于人员离职处理。"
    ),
    "organization.manage_structure": ("部门与职位结构维护配置；组织层级和启停仍受业务约束。"),
    "iam.manage_person_links": (
        "仅用于接口或 CLI 直接关联登录账号与同工号的内部人员，页面上没有对应按钮；"
        "授权本身不会创建登录身份。"
        "人员详情「身份与登录」入口需要「查看人员」和「查看同步批次」，核验关联还需「生成同步预览」，"
        "确认关联还需「维护飞书映射」和「编辑人员资料」。"
    ),
    "iam.view_permission_management": (
        "查看权限配置与授权来源，不授予发布权限；当前配置发布仍限有效超级管理员。"
    ),
    "approval.view_project_team_history": "查看项目团队共享历史，仍需单据查看权限和有效项目范围。",
    "approval.view_hr_team_history": "查看人事共享历史，仍按人员和单据范围过滤。",
    "approval.view_finance_team_history": "查看财务共享工作项，仍需财务及开票查看范围。",
    "audit.view_businessoperation": "在审计中心查阅业务操作与受控差异，另需审计入口权限。",
    "audit.export_businessoperation": "导出已获查看权限的业务操作摘要，敏感原值不导出。",
    "audit.view_auditevent": ("安全日志查看配置；具体可见范围以业务实际接入及授权校验为准。"),
    "audit.view_all_audit_events": ("全量安全日志查看配置，可能包含其他人员的安全操作记录。"),
}

FINANCE_DESCRIPTION = "字段权限独立配置，前置权限需另行授予。"
ACCEPTANCE_DESCRIPTIONS = {
    "view_history": "独立查看验收修订历史；还需项目及验收查看。",
    "create": ("新建执行中项目的验收批次；需项目查看，无验收查看时仅返回本次新建结果。"),
    "view": "查看可见项目范围内的验收批次；修订历史另需独立授权。",
}
ACCEPTANCE_DEFAULT = "此动作独立授权；还需项目及验收查看，并满足批次状态、版本与材料等业务条件。"


def permission_description(code, definition):
    from erp_server.payroll_permissions import COMPLETION_CODES

    if code in COMPLETION_CODES:
        return f"{definition.name}。此权限需单独授予，实际操作还需符合当前业务状态。"
    if definition.finance_resource or code == FINANCE_WORKSPACE:
        return FINANCE_DESCRIPTION
    if code in DESCRIPTIONS:
        return DESCRIPTIONS[code]
    if code.startswith("annotation.") and definition.object == "acceptance":
        return ACCEPTANCE_DESCRIPTIONS.get(definition.action, ACCEPTANCE_DEFAULT)
    return ""
