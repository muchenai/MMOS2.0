"""Where each grantable permission is used in the admin UI; display metadata only.

This registry never grants or checks access. It maps catalogue entries to the
left navigation (section > page) so administrators can find a permission by the
page they are looking at. Menu `entry` groups mirror the frontend navigation
rules in disjunctive normal form (any group, every code in it) and are
informational: the running menu remains the source of truth.
"""

from dataclasses import dataclass

from .finance_field_catalog import (
    ACTION_LABELS,
    FINANCE_PERMISSION_FIELDS,
    FINANCE_WORKSPACE,
    RESOURCE_LABELS,
)

UNMAPPED_PAGE = "unmapped"


@dataclass(frozen=True)
class MenuPage:
    key: str
    path: tuple[str, ...]
    route: str | None
    labels: tuple[str, ...] = ()
    entry: tuple[tuple[str, ...], ...] = ()
    note: str = ""
    in_navigation: bool = True


@dataclass(frozen=True)
class Placement:
    page: str
    area: str = ""
    also: tuple[str, ...] = ()


FIN = FINANCE_WORKSPACE

# Same order as apps/web-admin/src/app/navigation.tsx; non-menu entries last.
MENU_PAGES = (
    MenuPage("workbench", ("工作台",), "/", note="登录后默认可见；各页签按对应权限显示。"),
    MenuPage(
        "finance_home",
        ("工作台", "财务首页"),
        "/?tab=finance",
        entry=(
            (FIN, "annotation.view_cash_journal"),
            (FIN, "annotation.view_bank_accounts"),
            (FIN, "annotation.view_settlement_invoice"),
            (FIN, "annotation.view_settlement_receipt"),
            (FIN, "annotation.view_settlement_receivable"),
            (FIN, "integration.view_finance_approval"),
        ),
        note=(
            "工作台中的财务首页页签；汇总各财务台账的金额与待办，每张卡片按对应台账的权限显示，"
            "账户余额随日记账收支分析显示。"
        ),
        in_navigation=False,
    ),
    MenuPage(
        "requirements",
        ("项目中心", "需求列表"),
        "/requirements",
        entry=(("annotation.view_available_requirements",), ("annotation.view_all_requirements",)),
    ),
    MenuPage(
        "projects", ("项目中心", "项目主库"), "/projects", entry=(("annotation.view_project",),)
    ),
    MenuPage(
        "applications",
        ("项目中心", "项目管理", "立项申请"),
        "/applications",
        entry=(("annotation.view_application",),),
    ),
    MenuPage(
        "trials",
        ("项目中心", "项目管理", "试标管理"),
        "/trials",
        entry=(("annotation.view_trial",),),
    ),
    MenuPage(
        "quotations",
        ("项目中心", "项目管理", "报价管理"),
        "/quotations",
        entry=(("annotation.view_quotation",),),
        note="LEGACY 模式下按「查看项目」显示。",
    ),
    MenuPage(
        "output_attendance",
        ("项目中心", "项目管理", "产出出勤"),
        "/output-attendance",
        entry=(
            ("annotation.view_project_output_configuration",),
            ("annotation.manage_project_output_configuration",),
            ("annotation.view_project_output",),
            ("annotation.sync_project_output",),
            ("annotation.view_monthly_attendance",),
            ("annotation.submit_monthly_attendance",),
            ("annotation.manage_attendance_scope",),
            ("annotation.view_attendance_month_summary",),
            ("annotation.reconcile_attendance_duplicates",),
        ),
    ),
    MenuPage(
        "acceptances",
        ("项目中心", "项目管理", "验收管理"),
        "/acceptances",
        entry=(
            ("annotation.manage_billing_applications",),
            ("annotation.view_project", "annotation.view_acceptance"),
            ("annotation.view_project", "annotation.create_acceptance"),
        ),
    ),
    MenuPage(
        "billing_arrangement",
        ("项目中心", "项目管理", "开票安排"),
        "/billing-applications",
        entry=(("annotation.manage_billing_applications",),),
        note="PMO 从已通过的验收安排开票申请，并查看已提交的申请。",
    ),
    MenuPage(
        "project_people",
        ("项目中心", "项目管理", "在项人员"),
        "/project-people",
        entry=(("annotation.read_personnel_schedule",), ("annotation.view_project",)),
        note=(
            "「人员调配」按人员调配查看权限显示。"
            "「项目人员名册」按项目查看权限显示，获授「项目资料」的项目成员也可查看。"
        ),
    ),
    MenuPage(
        "intern_pool",
        ("项目中心", "可用人员"),
        "/project-intern-pool",
        entry=(("annotation.read_personnel_schedule",),),
    ),
    MenuPage(
        "project_settings",
        ("项目中心", "项目配置"),
        "/project-group-settings",
        entry=(
            ("annotation.configure_output_person_types",),
            ("annotation.view_project_output",),
            ("integration.manage_project_incentive_sync",),
            ("integration.retry_project_incentive_sync",),
            ("annotation.link_project_incentive_plans",),
            ("integration.configure_project_groups",),
            ("approval.configure_project_approval",),
            ("hr.configure_project_training",),
        ),
    ),
    MenuPage(
        "customers",
        ("客户管理",),
        "/finance/customers",
        labels=("客户台账",),
        entry=(
            ("annotation.view_customers",),
            ("annotation.create_customer",),
            ("annotation.view_project",),
            ("annotation.view_acceptance",),
            ("annotation.approve_acceptance",),
            ("annotation.view_customer_contacts",),
            ("annotation.manage_customer_contacts",),
            ("annotation.view_customer_visits",),
            ("annotation.manage_customer_visits",),
            ("annotation.manage_project_customers",),
        ),
        note="可查看完整资料或新增客户时显示「客户管理」，仅有摘要权限时显示「客户台账」。",
    ),
    MenuPage(
        "recruitment",
        ("招聘", "招聘提报"),
        "/recruitment-requests",
        entry=(
            ("hr.view_recruitment_requests",),
            ("hr.submit_recruitment_request",),
            ("hr.review_recruitment_request",),
        ),
    ),
    MenuPage(
        "candidates",
        ("人事管理", "候选人库"),
        "/hr/candidates",
        entry=(("hr.view_onboarding_candidates",),),
    ),
    MenuPage(
        "onboarding",
        ("人事管理", "人事变动", "入职清单"),
        "/hr/onboarding",
        entry=(("hr.view_onboarding_cases",),),
    ),
    MenuPage(
        "onboarding_materials",
        ("人事管理", "人事变动", "入职资料表"),
        "/hr/onboarding-materials",
        entry=(("hr.issue_onboarding_material_links",), ("hr.review_onboarding_materials",)),
    ),
    MenuPage(
        "renewals",
        ("人事管理", "人事变动", "续签管理"),
        "/hr/renewals",
        entry=(("hr.view_employmentcontract", "hr.change_employmentcontract"),),
    ),
    MenuPage(
        "hr_contracts",
        ("人事管理", "人员合同管理"),
        "/hr/contracts",
        entry=(
            ("hr.view_onboarding_cases",),
            ("hr.view_employmentcontract",),
            ("hr.view_contract_templates",),
            ("hr.dispatch_contracts",),
            ("hr.view_certificate_templates",),
            ("hr.issue_certificates",),
            ("hr.manage_school_documents",),
        ),
    ),
    MenuPage("people", ("人事管理", "人员主库"), "/people", entry=(("hr.view_people",),)),
    MenuPage(
        "external_people",
        ("人事管理", "外部人员库"),
        "/external-people",
        entry=(("annotation.view_external_people", "annotation.view_project"),),
    ),
    MenuPage(
        "hr_approvals",
        ("人事管理", "人事审批"),
        "/hr-approvals",
        entry=(("hr.view_people", "integration.view_approval_events"),),
        note="仅 GRANULAR 模式显示；子菜单按已配置的审批类型生成。",
    ),
    MenuPage(
        "directory_sync",
        ("人事管理", "飞书同步中心"),
        "/directory-sync",
        entry=(("integration.view_sync",), ("integration.configure_hr_approvals",)),
    ),
    MenuPage(
        "cash_journal",
        ("财务", "资金", "日记账"),
        "/workbench/cash",
        entry=((FIN, "annotation.view_cash_journal"),),
    ),
    MenuPage(
        "banking",
        ("财务", "资金", "银行账户"),
        "/finance/banking",
        entry=((FIN, "annotation.view_bank_accounts"),),
    ),
    MenuPage(
        "invoices",
        ("财务", "开票与回款", "开票"),
        "/invoices",
        entry=((FIN, "annotation.view_settlement_invoice"),),
    ),
    MenuPage(
        "receipts",
        ("财务", "开票与回款", "回款"),
        "/receipts",
        entry=(
            (FIN, "annotation.view_settlement_receipt"),
            (FIN, "annotation.view_settlement_receivable"),
        ),
    ),
    MenuPage(
        "finance_approvals",
        ("财务", "审批与付款"),
        "/finance/approvals",
        labels=("审批记录",),
        entry=(
            (FIN, "integration.view_finance_approval"),
            ("annotation.view_part_time_settlements_all",),
        ),
        note="可完整查看审批类型字段时按审批类型显示子菜单，否则显示「项目付款」和「审批记录」。",
    ),
    MenuPage(
        "contracts",
        ("财务", "公司合同"),
        "/contracts",
        entry=(
            (FIN, "annotation.view_contracts"),
            (FIN, "integration.configure_contract_sources"),
            (FIN, "integration.delete_contract_sources"),
            (FIN, "integration.sync_contracts"),
            (FIN, "integration.retry_contract_sync"),
            (FIN, "integration.view_contract_sync"),
        ),
    ),
    MenuPage(
        "position_costs",
        ("财务", "岗位成本"),
        "/position-costs",
        entry=(
            (FIN, "payroll.view_position_costs"),
            (FIN, "payroll.view_current_position_costs"),
            ("payroll.view_cost_grade_standards",),
            ("payroll.view_cost_grade_mappings",),
        ),
    ),
    MenuPage(
        "payroll_entities",
        ("薪资管理", "公司发薪主体"),
        "/payroll/entities",
        entry=(("payroll.view_payroll_entities",),),
    ),
    MenuPage(
        "payroll_profiles",
        ("薪资管理", "个人薪资档案"),
        "/payroll/profiles",
        entry=(("payroll.view_salary_profiles",),),
    ),
    MenuPage(
        "monthly_salary_trial",
        ("薪资管理", "月薪试算"),
        "/payroll/monthly-trial",
        entry=(
            ("payroll.view_monthly_salary_trial",),
            ("payroll.prepare_tax_filing",),
            ("payroll.export_tax_filing",),
        ),
    ),
    MenuPage(
        "salary_closing",
        ("薪资管理", "月薪核对归档"),
        "/payroll/closing",
        entry=(("payroll.view_monthly_salary_trial",),),
    ),
    MenuPage(
        "funding_estimates",
        ("薪资管理", "发薪备资预估"),
        "/payroll/funding",
        entry=(
            ("payroll.view_funding_estimates",),
            ("payroll.export_salary_approval_attachment", "payroll.view_monthly_salary_trial"),
        ),
    ),
    MenuPage(
        "profit_commissions",
        ("薪资管理", "项目利润提成"),
        "/payroll/profit-commissions",
        entry=(("payroll.view_profit_commissions",),),
    ),
    MenuPage(
        "benefit_coverage",
        ("薪资管理", "公积金与责任险"),
        "/payroll/coverage",
        entry=(("payroll.view_housing_fund",), ("payroll.view_intern_liability",)),
    ),
    MenuPage(
        "payslip_desk",
        ("薪资管理", "每月工资条"),
        "/payroll/payslips",
        entry=(
            ("payroll.view_payslips",),
            ("payroll.view_payslip_summary",),
            ("payroll.export_salary_bank",),
        ),
    ),
    MenuPage(
        "payroll_attendance_fusion",
        ("薪资管理", "月度考勤核对"),
        "/payroll/attendance-fusion",
        entry=(("payroll.view_attendance_fusion",),),
    ),
    MenuPage(
        "payroll_subsidies",
        ("薪资管理", "补贴与稳岗"),
        "/payroll/subsidies",
        entry=(("payroll.view_subsidy_ledgers",),),
    ),
    MenuPage(
        "payroll_commissions",
        ("薪资管理", "提成与保底"),
        "/payroll/commissions",
        entry=(("payroll.view_commission_ledgers",),),
    ),
    MenuPage(
        "payroll_social_security",
        ("薪资管理", "社保五险管理"),
        "/payroll/social-security",
        entry=(("payroll.view_social_security",),),
    ),
    MenuPage(
        "finance_module",
        ("财务", "财务模块入口"),
        None,
        note="财务菜单的共同门槛，本身不显示任何页面或数据。",
        in_navigation=False,
    ),
    MenuPage(
        "organization",
        ("组织管理", "组织与职位维护"),
        "/organization",
        entry=(
            ("organization.view_companies",),
            ("organization.view_departments",),
            ("organization.view_positions",),
            ("organization.view_work_locations",),
        ),
    ),
    MenuPage(
        "company_calendar",
        ("组织管理", "公司工作日历"),
        "/company-calendar",
        entry=(("organization.manage_operating_calendar",),),
    ),
    MenuPage("account", ("账号与系统", "我的账号"), "/account", note="所有登录用户可见。"),
    MenuPage(
        "system_status",
        ("账号与系统", "运行状态"),
        "/system-status",
        entry=(("iam.view_system_status",),),
    ),
    MenuPage(
        "audit",
        ("账号与系统", "安全审计"),
        "/audit",
        entry=(("audit.view_auditevent",), ("audit.view_all_audit_events",)),
    ),
    MenuPage(
        "permissions",
        ("账号与系统", "权限管理"),
        "/permissions",
        entry=(("iam.view_permission_management",),),
        note="发布权限配置仍仅限有效超级管理员。",
    ),
    MenuPage(
        "todos",
        ("页头入口", "待办"),
        "/todos",
        note="页面右上角的待办入口，不在左侧菜单中。",
        in_navigation=False,
    ),
)
PAGES = {page.key: page for page in MENU_PAGES}

PROJECT_DETAIL = "项目详情"
OPERATING = "经营周报页签"

OBJECT_PLACEMENTS = {
    "acceptance": Placement("acceptances", also=("projects",)),
    "application": Placement("applications"),
    "approval_event": Placement("hr_approvals"),
    "assignment": Placement("people", "人员详情 · 任职"),
    "attendance_month": Placement("output_attendance", "出勤"),
    "audit_event": Placement("audit"),
    "authorization": Placement("permissions"),
    "bank_accounts": Placement("banking"),
    "candidate_sync": Placement("candidates", "正式候选同步"),
    "cash_balance": Placement("finance_home", "收支分析", ("cash_journal",)),
    "cash_journal": Placement("cash_journal"),
    "company": Placement("organization", "公司"),
    "company_calendar": Placement("company_calendar"),
    "company_history": Placement("customers", "历史公司主体核对"),
    "contract": Placement("contracts"),
    "contract_source": Placement("contracts", "合同来源配置"),
    "contract_sync": Placement("contracts", "合同同步"),
    "customer": Placement("customers"),
    "customer_contact": Placement("customers", "客户联系人"),
    "customer_visit": Placement("customers", "客户拜访"),
    "department": Placement("organization", "部门"),
    "directory_account": Placement("directory_sync", "同步批次 · 开通登录"),
    "employment_contract": Placement("hr_contracts", also=("renewals",)),
    "external_people": Placement("external_people"),
    "finance_approval": Placement("finance_approvals"),
    "finance_workspace": Placement("finance_module"),
    "hr_approval": Placement("hr_approvals"),
    "monthly_attendance": Placement("output_attendance", "出勤"),
    "onboarding_candidate": Placement("candidates"),
    "onboarding_case": Placement("onboarding"),
    "onboarding_material": Placement("onboarding_materials"),
    "operating_amount": Placement("workbench", OPERATING, ("projects",)),
    "operating_report": Placement("workbench", OPERATING, ("projects",)),
    "operating_source": Placement("projects", f"{PROJECT_DETAIL} · 规则与经营"),
    "organization": Placement("organization"),
    "output_configuration": Placement("output_attendance", "产出"),
    "output_fact": Placement("output_attendance", "产出", ("project_settings",)),
    "output_person_type": Placement("project_settings", "产出人员类型"),
    "output_sync": Placement("output_attendance", "产出"),
    "part_time_settlement": Placement("finance_approvals", "项目付款"),
    "person": Placement("people"),
    "person_dashboard": Placement("workbench", "人事看板页签"),
    # 独立的身份关联页已于 5b74d55e 下线；页面上的关联走「身份与登录」，由同步权限控制。
    "person_link": Placement("people", "无页面按钮 · 仅接口或 CLI 关联账号"),
    "personnel_schedule": Placement("project_people", also=("intern_pool",)),
    "position": Placement("organization", "职位"),
    "position_cost": Placement("position_costs"),
    "cost_grade_config": Placement("position_costs", "成本级别与岗位映射配置"),
    "payroll_entity": Placement("payroll_entities"),
    "salary_profile": Placement("payroll_profiles", also=("people",)),
    "payroll_bank_card": Placement("payroll_profiles", "发薪卡变更", ("people",)),
    "special_cost_plan": Placement("payroll_profiles", "特殊成本方案"),
    **{
        k: Placement(k)
        for k in (
            "salary_closing",
            "funding_estimates",
            "profit_commissions",
            "benefit_coverage",
            "payslip_desk",
        )
    },
    "monthly_salary_trial": Placement("monthly_salary_trial"),
    "attendance_fusion": Placement("payroll_attendance_fusion"),
    "subsidy_ledger": Placement("payroll_subsidies"),
    "commission_ledger": Placement("payroll_commissions"),
    "contract_template": Placement("hr_contracts", "合同模板与规则"),
    "contract_dispatch": Placement("hr_contracts", "批量发合同"),
    "certificate_template": Placement("hr_contracts", "证明模板库"),
    "certificate_dispatch": Placement("hr_contracts", "证明办理与推送", also=("people",)),
    "school_document": Placement("hr_contracts", "学校原件", also=("people",)),
    "social_security": Placement("payroll_social_security", also=("people",)),
    "project": Placement("projects"),
    "project_approval": Placement("project_settings", "项目审批"),
    "project_company": Placement("projects", f"{PROJECT_DETAIL} · 基础资料"),
    "project_customer": Placement("projects", f"{PROJECT_DETAIL} · 客户信息", ("customers",)),
    "project_groups": Placement("project_settings", "项目飞书群"),
    "project_incentive": Placement("projects", f"{PROJECT_DETAIL} · 专项激励"),
    "project_incentive_sync": Placement("project_settings", "专项激励同步"),
    "project_member_delegation": Placement("projects", f"{PROJECT_DETAIL} · 成员权限"),
    "project_signing": Placement("projects", f"{PROJECT_DETAIL} · 签单", ("todos",)),
    "project_training_policy_revision": Placement(
        "projects", f"{PROJECT_DETAIL} · 项目人员 · 培训周期配置"
    ),
    "quotation": Placement("quotations"),
    "recruitment_request": Placement("recruitment"),
    "requirement": Placement("requirements"),
    "settlement_allocation": Placement("receipts"),
    "settlement_invoice": Placement("invoices", also=("projects",)),
    "settlement_receipt": Placement("receipts", also=("projects",)),
    "settlement_receivable": Placement("receipts"),
    "settlement_summary": Placement("projects", f"{PROJECT_DETAIL} · 财务", ("acceptances",)),
    "sync": Placement("directory_sync"),
    "system_status": Placement("system_status"),
    "training_checkout": Placement("candidates", "已签退人员"),
    "trial": Placement("trials"),
    "work_location": Placement("organization", "工作地点"),
}

CODE_PLACEMENTS = {
    "hr.view_person_salary": Placement(
        "people", "人员详情 · 薪资与保障", ("renewals", "candidates", "hr_contracts")
    ),
    "hr.record_renewal_salary": Placement("renewals", "按已签合同登记实薪"),
    "hr.view_person_bank_summary": Placement(
        "people", "人员详情 · 银行资料", ("renewals", "onboarding_materials")
    ),
    "hr.view_person_bank_details": Placement(
        "people", "人员详情 · 银行原件", ("renewals", "onboarding_materials", "hr_contracts")
    ),
    "annotation.view_project": Placement("projects", also=("project_people",)),
    "annotation.view_cash_journal": Placement("cash_journal"),
    "annotation.manage_cash_journal": Placement("cash_journal"),
    # Statement import starts from the journal toolbar; history and opening stay on the account.
    "annotation.import_bank_statements": Placement("cash_journal", "导入流水", ("banking",)),
    **{
        code: Placement("cash_journal", "导入流水 · 预览审核", ("banking",))
        for code in ("annotation.post_bank_statements", "annotation.match_bank_statements")
    },
    **{
        code: Placement("banking", "账户详情 · 导入记录", ("cash_journal",))
        for code in ("annotation.cancel_bank_imports", "annotation.view_bank_sources")
    },
    "annotation.confirm_bank_opening": Placement("banking", "账户详情 · 期初", ("cash_journal",)),
    "annotation.manage_billing_applications": Placement(
        "billing_arrangement", also=("acceptances",)
    ),
    "annotation.manage_operating_sources": Placement(
        "projects", f"{PROJECT_DETAIL} · 规则与经营", ("company_calendar",)
    ),
    "annotation.close_project_manually": Placement("projects", f"{PROJECT_DETAIL} · 项目结束"),
    "annotation.view_project_cost_details": Placement("projects", f"{PROJECT_DETAIL} · 成本与利润"),
    "annotation.view_project_notifications": Placement("todos", "项目通知"),
    "annotation.link_project_incentive_plans": Placement(
        "project_settings", "专项激励同步", ("projects",)
    ),
    "approval.view_project_team_history": Placement("todos", "团队已处理 · 项目"),
    "approval.view_hr_team_history": Placement("todos", "团队已处理 · 人事"),
    "approval.view_finance_team_history": Placement("todos", "团队已处理 · 财务"),
    "audit.view_businessoperation": Placement("audit", "业务操作与代操作审计"),
    "audit.export_businessoperation": Placement("audit", "业务操作与代操作审计"),
    "approval.reassign_project_approval": Placement(
        "applications", "审批任务转派", ("quotations", "todos")
    ),
    "integration.configure_hr_approvals": Placement(
        "directory_sync", "人事审批自动生效", ("hr_approvals",)
    ),
    "integration.submit_outing_approval": Placement("hr_approvals", "外出申请"),
}

FINANCE_RESOURCE_PLACEMENTS = {
    "customer": Placement("customers", "客户字段"),
    "cash": Placement("cash_journal", "日记账字段"),
    "bank": Placement("banking", "银行账户字段"),
    "cash_overview": Placement("finance_home", "收支分析"),
    "cash_balance": Placement("finance_home", "收支分析"),
    "invoice": Placement("invoices", "发票字段"),
    "receipt": Placement("receipts", "回款字段"),
    "receivable": Placement("receipts", "应收字段"),
    "contract": Placement("contracts", "合同字段"),
    "finance_approval": Placement("finance_approvals", "审批字段"),
    "position_cost": Placement("position_costs", "岗位成本字段"),
}

KIND_LABELS = {
    "entry": "页面入口",
    "operation": "业务操作",
    "field": "字段权限",
    "module_gate": "模块门槛",
    "scope_extension": "范围扩展",
    "delegation": "项目成员授权上限",
}
SCOPE_EXTENSION_ACTIONS = frozenset({"view_all"})


def placement_for(code, definition):
    if code in CODE_PLACEMENTS:
        return CODE_PLACEMENTS[code]
    if definition.finance_resource:
        return FINANCE_RESOURCE_PLACEMENTS.get(
            definition.finance_resource, Placement(UNMAPPED_PAGE)
        )
    return OBJECT_PLACEMENTS.get(definition.object, Placement(UNMAPPED_PAGE))


def _is_entry(code, page):
    return page is not None and any(code in group for group in page.entry)


def permission_kind(code, definition, placement=None):
    placement = placement or placement_for(code, definition)
    if definition.object == "project_member_delegation":
        return "delegation"
    if code == FINANCE_WORKSPACE:
        return "module_gate"
    if definition.finance_resource:
        return "field"
    if definition.action in SCOPE_EXTENSION_ACTIONS:
        return "scope_extension"
    if _is_entry(code, PAGES.get(placement.page)):
        return "entry"
    return "operation"


def permission_location_fields(code, definition):
    placement = placement_for(code, definition)
    kind = permission_kind(code, definition, placement)
    field_action = FINANCE_PERMISSION_FIELDS.get(code)
    return dict(
        kind=kind,
        kind_label=KIND_LABELS[kind],
        page_key=placement.page,
        page_area=placement.area,
        also_on_pages=list(placement.also),
        finance_resource_label=RESOURCE_LABELS.get(definition.finance_resource)
        if definition.finance_resource
        else None,
        finance_field_name=field_action[0].name if field_action else None,
        finance_action_label=ACTION_LABELS[field_action[1]] if field_action else None,
    )


def menu_pages():
    return [
        dict(
            key=page.key,
            section=page.path[0],
            menu_path=list(page.path),
            route=page.route,
            labels=list(page.labels),
            entry=[list(group) for group in page.entry],
            note=page.note,
            in_navigation=page.in_navigation,
            order=index,
        )
        for index, page in enumerate(MENU_PAGES)
    ]
