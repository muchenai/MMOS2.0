"""Registered configuration and granular operations; no implicit role expansion."""

from dataclasses import dataclass, replace

from erp_server.payroll_permissions import COMPLETION_DEPS, PAYROLL_COMPLETION
from erp_server.person_sensitive_permissions import (
    PERSON_SENSITIVE_CODES,
    PERSON_SENSITIVE_PERMISSIONS,
)
from erp_server.project_member_catalog import DELEGATION_PERMISSIONS

from .finance_field_catalog import (
    FINANCE_MODEL_PERMISSIONS,
    FINANCE_PERMISSION_CODES,
    FINANCE_PERMISSION_FIELDS,
    FINANCE_WORKSPACE,
    finance_permission_dependencies,
)
from .permission_descriptions import permission_description
from .permission_guidance import permission_guidance
from .permission_locations import permission_location_fields
from .permission_refinements import REFINED_DEFINITIONS, REFINED_DEPENDENCIES


@dataclass(frozen=True)
class PermissionDefinition:
    name: str
    object: str
    action: str
    supported_scopes: tuple[str, ...]
    integration_status: str = "pending"
    deprecated: bool = False
    high_risk: bool = False
    finance_resource: str | None = None
    finance_field: str | None = None
    finance_action: str | None = None


LEGACY_CATALOG = {
    "annotation.reconcile_customer_companies": ("人工核对历史客户公司主体归属", ["all"]),
    "annotation.change_project_company": ("补填及更正项目公司主体", ["all"]),
    "annotation.view_customer_contacts": ("查看全部客户联系人", ["all"]),
    "annotation.manage_customer_contacts": ("维护客户联系人", ["all"]),
    "annotation.view_customer_visits": ("查看客户拜访", ["all"]),
    "annotation.manage_customer_visits": ("维护客户拜访", ["all"]),
    "annotation.manage_project_customers": ("维护全部项目客户信息", ["all"]),
    "annotation.manage_external_people": ("维护外部产出人员", ["all"]),
    "annotation.configure_output_person_types": ("配置产出人员类型", ["all"]),
    "annotation.view_project_signing": ("查看项目签单", ["self", "all"]),
    "annotation.manage_project_signing": ("维护项目签单", ["self", "all"]),
    "approval.configure_project_approval": ("配置项目审批", ["all"]),
    "approval.reassign_project_approval": ("转派项目审批", ["all"]),
    "annotation.bypass_quotation_review": ("报价免审提交", ["self", "all"]),
    "annotation.assign_application_pm": ("PMO发起立项并指定PM", ["all"]),
    "annotation.request_quotation_amendment": ("申请修改报价", ["self", "all"]),
    "annotation.review_quotation_amendment": ("审核报价修改", ["all"]),
    "annotation.apply_quotation_amendment": ("直接修改报价", ["all"]),
    "annotation.adjust_quotation_history": ("调整报价历史金额", ["self", "all"]),
    "annotation.resolve_quotation_adjustment": ("登记报价差额处理", ["all"]),
    "annotation.direct_create_project": ("直接立项", ["all"]),
    "annotation.view_project": ("查看本人项目", ["self", "all"]),
    "annotation.change_project": ("编辑本人项目", ["self", "all"]),
    "annotation.manage_all_projects": ("管理全部项目与立项", ["all"]),
    "annotation.manage_customers": ("管理客户", ["all"]),
    "annotation.view_settlement": ("查看开票回款进度", ["self", "all"]),
    "annotation.manage_settlement": ("登记和更正发票", ["all"]),
    "annotation.record_receipt": ("登记和分配回款", ["all"]),
    "annotation.view_quotation": ("查看报价", ["self", "all"]),
    "annotation.change_quotation": ("编辑提交报价", ["self", "all"]),
    "annotation.review_quotation": ("审核报价", ["all"]),
    "hr.manage_people": ("维护人员", ["all"]),
    "hr.manage_assignment": ("维护主任职", ["all"]),
    "organization.manage_structure": ("维护组织职位", ["all"]),
    "iam.manage_person_links": ("关联人员账号", ["all"]),
    "iam.view_permission_management": ("查看权限配置", ["all"]),
    "audit.view_auditevent": ("查看本人安全日志", ["self", "all"]),
    "audit.view_all_audit_events": ("查看全部安全日志", ["all"]),
}

# Granular integration remains pending until owning business callers are migrated.
BUSINESS_CATALOG = {
    **{
        "annotation." + code: PermissionDefinition(
            label, "project_member_delegation", code, ("self",), "integrated"
        )
        for code, label in DELEGATION_PERMISSIONS
    },
    **{
        f"annotation.{code}": PermissionDefinition(
            name, "bank_accounts", action, ("all",), "integrated"
        )
        for code, name, action in (
            ("view_bank_accounts", "查看银行账户", "view"),
            ("manage_banks", "维护银行机构", "manage"),
            ("manage_bank_accounts", "维护银行账户", "manage"),
            ("confirm_bank_opening", "确认账户期初", "confirm"),
            ("import_bank_statements", "预览银行流水", "import"),
            ("post_bank_statements", "入账银行流水", "post"),
            ("match_bank_statements", "关联银行流水", "match"),
            ("reconcile_bank_accounts", "核对银行余额", "reconcile"),
            ("cancel_bank_imports", "撤销银行导入", "cancel"),
            ("view_bank_sources", "查看银行原件", "export"),
            ("manage_bank_transfers", "管理内部转账", "manage"),
        )
    },
    "hr.view_recruitment_requests": PermissionDefinition(
        "查看招聘提报", "recruitment_request", "view", ("self", "all"), "integrated"
    ),
    "hr.submit_recruitment_request": PermissionDefinition(
        "提交招聘提报", "recruitment_request", "submit", ("self", "all"), "integrated"
    ),
    "hr.review_recruitment_request": PermissionDefinition(
        "审批招聘提报", "recruitment_request", "review", ("all",), "integrated"
    ),
    "hr.assign_recruitment_request": PermissionDefinition(
        "分配招聘HR", "recruitment_request", "assign", ("all",), "integrated"
    ),
    "hr.retry_recruitment_request": PermissionDefinition(
        "重试招聘回写", "recruitment_request", "retry", ("self", "all"), "integrated"
    ),
    "annotation.reconcile_customer_companies": PermissionDefinition(
        "人工核对历史客户公司主体归属", "company_history", "reconcile", ("all",), "integrated"
    ),
    "annotation.change_project_company": PermissionDefinition(
        "补填及更正项目公司主体", "project_company", "change", ("all",), "integrated"
    ),
    "iam.view_system_status": PermissionDefinition(
        "查看系统运行状态", "system_status", "view", ("all",), "integrated"
    ),
    "annotation.view_project_incentive_plans": PermissionDefinition(
        "查看项目专项激励方案", "project_incentive", "view", ("self", "all"), "integrated"
    ),
    "annotation.view_project_incentive_sensitive_attachments": PermissionDefinition(
        "查看专项激励敏感附件", "project_incentive", "view_sensitive", ("self", "all"), "integrated"
    ),
    "annotation.link_project_incentive_plans": PermissionDefinition(
        "关联项目专项激励方案", "project_incentive", "link", ("all",), "integrated"
    ),
    "integration.manage_project_incentive_sync": PermissionDefinition(
        "配置项目专项激励同步", "project_incentive_sync", "manage", ("all",), "integrated"
    ),
    "integration.retry_project_incentive_sync": PermissionDefinition(
        "重试项目专项激励同步", "project_incentive_sync", "retry", ("all",), "integrated"
    ),
    "annotation.configure_output_person_types": PermissionDefinition(
        "配置产出人员类型", "output_person_type", "configure", ("all",), "integrated"
    ),
    "annotation.view_customer_contacts": PermissionDefinition(
        "查看全部客户联系人", "customer_contact", "view", ("all",), "integrated"
    ),
    "annotation.manage_customer_contacts": PermissionDefinition(
        "维护客户联系人", "customer_contact", "manage", ("all",), "integrated"
    ),
    "annotation.view_customer_visits": PermissionDefinition(
        "查看客户拜访", "customer_visit", "view", ("all",), "integrated"
    ),
    "annotation.manage_customer_visits": PermissionDefinition(
        "维护客户拜访", "customer_visit", "manage", ("all",), "integrated"
    ),
    "annotation.manage_project_customers": PermissionDefinition(
        "维护全部项目客户信息", "project_customer", "manage", ("all",), "integrated"
    ),
    "annotation.manage_external_people": PermissionDefinition(
        "维护外部产出人员", "external_people", "manage", ("all",), "integrated"
    ),
    "annotation.view_project_signing": PermissionDefinition(
        "查看项目签单", "project_signing", "view", ("self", "all"), "integrated"
    ),
    "annotation.manage_project_signing": PermissionDefinition(
        "维护项目签单", "project_signing", "manage", ("self", "all"), "integrated"
    ),
    "approval.configure_project_approval": PermissionDefinition(
        "配置项目审批", "project_approval", "configure", ("all",), "integrated"
    ),
    "approval.view_project_team_history": PermissionDefinition(
        "查看项目团队已处理", "project_approval", "view_project_history", ("all",), "integrated"
    ),
    "approval.view_hr_team_history": PermissionDefinition(
        "查看人事团队已处理", "project_approval", "view_hr_history", ("all",), "integrated"
    ),
    "approval.view_finance_team_history": PermissionDefinition(
        "查看财务团队已处理", "project_approval", "view_finance_history", ("all",), "integrated"
    ),
    "audit.view_businessoperation": PermissionDefinition(
        "查看业务操作记录", "audit_event", "view_business", ("self", "all"), "integrated"
    ),
    "audit.export_businessoperation": PermissionDefinition(
        "导出脱敏业务操作记录", "audit_event", "export", ("all",), "integrated"
    ),
    "approval.reassign_project_approval": PermissionDefinition(
        "转派项目审批", "project_approval", "reassign", ("all",), "integrated"
    ),
    "annotation.bypass_quotation_review": PermissionDefinition(
        "报价免审提交", "quotation", "bypass", ("self", "all"), "integrated"
    ),
    "annotation.assign_application_pm": PermissionDefinition(
        "PMO发起立项并指定PM", "application", "assign_pm", ("all",), "integrated"
    ),
    "annotation.create_subproject": PermissionDefinition(
        "创建子项目申请", "application", "create_subproject", ("self", "all"), "integrated"
    ),
    "annotation.view_available_requirements": PermissionDefinition(
        "查看可承接需求", "requirement", "view_available", ("all",)
    ),
    "annotation.view_all_requirements": PermissionDefinition(
        "查看全部需求", "requirement", "view_all", ("all",)
    ),
    "annotation.create_requirement": PermissionDefinition(
        "新建需求", "requirement", "create", ("all",)
    ),
    "annotation.edit_requirement": PermissionDefinition(
        "编辑需求", "requirement", "edit", ("all",)
    ),
    "annotation.submit_requirement": PermissionDefinition(
        "提交需求", "requirement", "submit", ("all",)
    ),
    "annotation.claim_requirement": PermissionDefinition(
        "承接需求", "requirement", "claim", ("self",)
    ),
    "annotation.view_application": PermissionDefinition(
        "查看申请", "application", "view", ("self", "all", "assigned")
    ),
    "annotation.edit_application": PermissionDefinition(
        "编辑申请", "application", "edit", ("self", "all")
    ),
    "annotation.submit_application": PermissionDefinition(
        "提交审核", "application", "submit", ("self", "all")
    ),
    "annotation.withdraw_application": PermissionDefinition(
        "撤回本人申请", "application", "withdraw", ("self", "all")
    ),
    "annotation.force_withdraw_application": PermissionDefinition(
        "强制撤回申请", "application", "force_withdraw", ("self", "all")
    ),
    "annotation.approve_application": PermissionDefinition(
        "审核通过", "application", "approve", ("self", "all", "assigned")
    ),
    "annotation.return_application": PermissionDefinition(
        "审核退回", "application", "return", ("self", "all", "assigned")
    ),
    "annotation.direct_create_project": PermissionDefinition(
        "直接立项", "application", "direct_create_project", ("all",)
    ),
    "annotation.view_project": PermissionDefinition("查看项目", "project", "view", ("self", "all")),
    "annotation.view_project_history": PermissionDefinition(
        "查看项目历史", "project", "view_history", ("self", "all")
    ),
    "annotation.edit_project_basics": PermissionDefinition(
        "维护基础资料", "project", "edit_basics", ("self", "all")
    ),
    "annotation.update_project_progress": PermissionDefinition(
        "更新项目进展", "project", "update_progress", ("self", "all")
    ),
    "annotation.close_project_manually": PermissionDefinition(
        "手动结束项目", "project", "close_manually", ("all",)
    ),
    "annotation.reassign_project": PermissionDefinition(
        "改派 PM", "project", "reassign", ("self", "all")
    ),
    "annotation.view_trial": PermissionDefinition("查看试标", "trial", "view", ("self", "all")),
    "annotation.record_trial_result": PermissionDefinition(
        "登记试标结果", "trial", "record_result", ("self", "all")
    ),
    "annotation.start_trial_retrospective": PermissionDefinition(
        "启动试标复盘", "trial", "start_retrospective", ("self", "all")
    ),
    "annotation.complete_trial_retrospective": PermissionDefinition(
        "提交失败复盘", "trial", "complete_retrospective", ("self", "all")
    ),
    "annotation.correct_trial_result": PermissionDefinition(
        "更正试标结果", "trial", "correct_result", ("self", "all")
    ),
    "annotation.request_trial_recommendation": PermissionDefinition(
        "申请人员推荐", "trial", "request_recommendation", ("self", "all")
    ),
    "annotation.request_trial_secondment": PermissionDefinition(
        "申请人员借调", "trial", "request_secondment", ("self", "all")
    ),
    "annotation.request_trial_recruitment": PermissionDefinition(
        "申请人员招聘", "trial", "request_recruitment", ("self", "all")
    ),
    "hr.view_people": PermissionDefinition(
        "查看人员",
        "person",
        "view",
        ("self", "department", "department_tree", "departments", "people", "all"),
    ),
    "hr.view_people_dashboard": PermissionDefinition(
        "查看人事看板",
        "person_dashboard",
        "view",
        ("self", "department", "department_tree", "departments", "people", "all"),
    ),
    "hr.sync_person_attendance": PermissionDefinition(
        "人事同步及重读人员飞书考勤", "person", "sync_attendance", ("all",), "integrated"
    ),
    "hr.create_person": PermissionDefinition("新增人员", "person", "create", ("all",)),
    "hr.view_onboarding_candidates": PermissionDefinition(
        "查看候选人培训记录", "onboarding_candidate", "view", ("all",), "integrated"
    ),
    "hr.assess_onboarding_candidates": PermissionDefinition(
        "评定候选人培训", "onboarding_candidate", "assess", ("all",), "integrated"
    ),
    "hr.configure_project_training": PermissionDefinition(
        "配置项目培训工作日天数",
        "project_training_policy_revision",
        "configure",
        ("all",),
        "integrated",
    ),
    "hr.review_training_checkout": PermissionDefinition(
        "核对新人签退匹配异常", "training_checkout", "review", ("all",), "integrated"
    ),
    "hr.manage_onboarding_candidate_scope": PermissionDefinition(
        "核对候选人及培训归属", "onboarding_candidate", "manage", ("all",), "integrated"
    ),
    "hr.correct_onboarding_training": PermissionDefinition(
        "更正培训结果及补贴", "onboarding_candidate", "correct", ("all",), "integrated"
    ),
    "hr.view_training_subsidy_amount": PermissionDefinition(
        "查看培训补贴金额及更正历史",
        "onboarding_candidate",
        "view_subsidy_amount",
        ("all",),
        "integrated",
    ),
    "integration.view_candidate_sync": PermissionDefinition(
        "查看正式候选同步", "candidate_sync", "view", ("all",), "integrated"
    ),
    "integration.sync_candidates": PermissionDefinition(
        "执行正式候选同步", "candidate_sync", "sync", ("all",), "integrated"
    ),
    "integration.supplement_candidates": PermissionDefinition(
        "补采正式候选", "candidate_sync", "supplement", ("all",), "integrated"
    ),
    "integration.retry_candidate_sync": PermissionDefinition(
        "重试正式候选同步", "candidate_sync", "retry", ("all",), "integrated"
    ),
    "hr.view_onboarding_cases": PermissionDefinition(
        "查看入职办理", "onboarding_case", "view", ("all",), "integrated"
    ),
    "hr.manage_onboarding_cases": PermissionDefinition(
        "办理入职", "onboarding_case", "manage", ("all",), "integrated"
    ),
    "hr.view_employmentcontract": PermissionDefinition(
        "查看历史合同", "employment_contract", "view", ("all",), "integrated"
    ),
    "hr.add_employmentcontract": PermissionDefinition(
        "补录历史合同", "employment_contract", "add", ("all",), "integrated"
    ),
    "hr.change_employmentcontract": PermissionDefinition(
        "维护人员合同", "employment_contract", "change", ("all",), "integrated"
    ),
    "hr.view_employmentcontract_original": PermissionDefinition(
        "查看人员合同原件", "employment_contract", "view_original", ("all",), "integrated"
    ),
    "hr.view_person_sensitive_profile": PermissionDefinition(
        "查看人员证件资料",
        "person",
        "view_sensitive",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    "hr.view_person_material_attachments": PermissionDefinition(
        "查看人员资料附件",
        "person",
        "view_attachments",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    **{
        f"hr.{code}": PermissionDefinition(
            name,
            "person",
            code,
            ("self", "department", "department_tree", "departments", "people", "all"),
            "integrated",
        )
        for code, name in PERSON_SENSITIVE_PERMISSIONS
    },
    "hr.export_employmentcontracts": PermissionDefinition(
        "下载或导出人员合同原件", "employment_contract", "export", ("all",), "integrated"
    ),
    "hr.view_contract_templates": PermissionDefinition(
        "查看合同模板与规则", "contract_template", "view", ("all",), "integrated"
    ),
    "hr.manage_contract_templates": PermissionDefinition(
        "管理合同模板与规则", "contract_template", "manage", ("all",), "integrated"
    ),
    "hr.dispatch_contracts": PermissionDefinition(
        "批量发合同与外部认领", "contract_dispatch", "dispatch", ("all",), "integrated"
    ),
    "hr.view_certificate_templates": PermissionDefinition(
        "查看证明模板与预盖章底板", "certificate_template", "view", ("all",), "integrated"
    ),
    "hr.manage_certificate_templates": PermissionDefinition(
        "管理证明模板与预盖章底板", "certificate_template", "manage", ("all",), "integrated"
    ),
    "hr.issue_certificates": PermissionDefinition(
        "批量办理与推送证明", "certificate_dispatch", "issue", ("all",), "integrated"
    ),
    "hr.manage_school_documents": PermissionDefinition(
        "管理学校三类原件与用章", "school_document", "manage", ("all",), "integrated"
    ),
    "hr.issue_onboarding_material_links": PermissionDefinition(
        "发放Offer入职资料链接", "onboarding_material", "issue_link", ("all",), "integrated"
    ),
    "hr.review_onboarding_materials": PermissionDefinition(
        "核对已提交的入职资料", "onboarding_material", "review", ("all",), "integrated"
    ),
    "hr.provision_onboarding_accounts": PermissionDefinition(
        "办理企业飞书账号", "onboarding_case", "provision_account", ("all",), "integrated"
    ),
    "hr.correct_onboarding_material_contacts": PermissionDefinition(
        "更正未建档入职联系资料",
        "onboarding_material",
        "correct_contacts",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    "hr.correct_onboarding_material_education": PermissionDefinition(
        "更正未建档入职学历与能力资料",
        "onboarding_material",
        "correct_education",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    "hr.correct_onboarding_material_personal": PermissionDefinition(
        "更正未建档入职本人及证件资料",
        "onboarding_material",
        "correct_personal",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    "hr.correct_onboarding_material_bank": PermissionDefinition(
        "更正未建档入职银行资料",
        "onboarding_material",
        "correct_bank",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    "hr.correct_onboarding_material_attachments": PermissionDefinition(
        "更正未建档入职资料附件",
        "onboarding_material",
        "correct_attachments",
        ("department", "department_tree", "departments", "all"),
        "integrated",
    ),
    "hr.maintain_monthly_cost_label": PermissionDefinition(
        "维护人员月度成本标签",
        "person",
        "maintain_monthly_cost_label",
        ("self", "department", "department_tree", "departments", "people", "all"),
        "integrated",
    ),
    "hr.edit_person": PermissionDefinition(
        "编辑人员资料",
        "person",
        "edit",
        ("self", "department", "department_tree", "departments", "people", "all"),
    ),
    "hr.set_person_status": PermissionDefinition(
        "启停人员",
        "person",
        "set_status",
        ("self", "department", "department_tree", "departments", "people", "all"),
    ),
    "hr.view_assignment_history": PermissionDefinition(
        "查看任职历史",
        "assignment",
        "view_history",
        ("self", "department", "department_tree", "departments", "people", "all"),
    ),
    "hr.change_primary_assignment": PermissionDefinition(
        "变更主任职",
        "assignment",
        "change_primary",
        ("department", "department_tree", "departments", "people", "all"),
    ),
    "hr.import_assignment_history": PermissionDefinition(
        "依据材料补录历史任职", "assignment", "import_history", ("all",)
    ),
    "organization.view_companies": PermissionDefinition("查看公司", "company", "view", ("all",)),
    "organization.create_company": PermissionDefinition(
        "初始化公司", "company", "create", ("all",)
    ),
    "organization.edit_company": PermissionDefinition("编辑公司资料", "company", "edit", ("all",)),
    "organization.set_company_status": PermissionDefinition(
        "启停公司", "company", "set_status", ("all",)
    ),
    "organization.view_departments": PermissionDefinition(
        "查看部门", "department", "view", ("department", "department_tree", "departments", "all")
    ),
    "organization.create_department": PermissionDefinition(
        "新增部门", "department", "create", ("department", "department_tree", "departments", "all")
    ),
    "organization.edit_department": PermissionDefinition(
        "编辑部门资料",
        "department",
        "edit",
        ("department", "department_tree", "departments", "all"),
    ),
    "organization.delete_department": PermissionDefinition(
        "删除部门", "department", "delete", ("department", "department_tree", "departments", "all")
    ),
    "organization.delete_position": PermissionDefinition(
        "删除岗位", "position", "delete", ("all",)
    ),
    "organization.reparent_department": PermissionDefinition(
        "调整部门层级",
        "department",
        "reparent",
        ("department", "department_tree", "departments", "all"),
    ),
    "organization.set_department_status": PermissionDefinition(
        "启停部门",
        "department",
        "set_status",
        ("department", "department_tree", "departments", "all"),
    ),
    "organization.view_work_locations": PermissionDefinition(
        "查看工作地点", "work_location", "view", ("all",)
    ),
    "organization.create_work_location": PermissionDefinition(
        "新增工作地点", "work_location", "create", ("all",)
    ),
    "organization.delete_work_location": PermissionDefinition(
        "删除工作地点", "work_location", "delete", ("all",)
    ),
    "organization.edit_work_location": PermissionDefinition(
        "编辑工作地点", "work_location", "edit", ("all",)
    ),
    "organization.view_positions": PermissionDefinition("查看职位", "position", "view", ("all",)),
    "organization.create_position": PermissionDefinition(
        "新增职位", "position", "create", ("all",)
    ),
    "organization.edit_position": PermissionDefinition(
        "编辑职位资料", "position", "edit", ("all",)
    ),
    "organization.set_position_status": PermissionDefinition(
        "启停职位", "position", "set_status", ("all",)
    ),
}

SETTLEMENT_DEFINITIONS = (
    ("view_acceptance", "查看验收", "acceptance", "view"),
    ("create_acceptance", "新建验收", "acceptance", "create"),
    ("edit_acceptance", "编辑验收", "acceptance", "edit"),
    ("submit_acceptance", "提交验收", "acceptance", "submit"),
    ("manage_billing_applications", "安排和提交开票申请", "acceptance", "manage_billing"),
    ("approve_acceptance", "内部审核通过", "acceptance", "approve"),
    ("return_acceptance", "内部审核退回", "acceptance", "return"),
    ("view_acceptance_history", "查看验收历史", "acceptance", "view_history"),
    ("view_settlement_summary", "查看财务汇总", "settlement_summary", "view"),
    ("view_settlement_invoice", "查看发票台账", "settlement_invoice", "view"),
    ("view_settlement_receipt", "查看回款台账", "settlement_receipt", "view"),
    ("view_settlement_receivable", "查看应收台账", "settlement_receivable", "view"),
    ("create_settlement_invoice", "登记发票", "settlement_invoice", "create"),
    ("reverse_settlement_invoice", "冲销发票", "settlement_invoice", "reverse"),
    ("create_settlement_receipt", "登记回款", "settlement_receipt", "create"),
    ("allocate_settlement_receipt", "分配回款", "settlement_receipt", "allocate"),
    ("reverse_settlement_receipt", "冲销回款", "settlement_receipt", "reverse"),
    ("reverse_settlement_allocation", "冲销回款分配", "settlement_allocation", "reverse"),
)


# 2026-12-28 产品口径：财务「开票」「回款」台账与登记、冲销、分配独立于「查看项目」；
# 验收、项目财务汇总和开票申请仍以项目可见为前提。
PROJECT_INDEPENDENT_SETTLEMENT_OBJECTS = frozenset(
    {"settlement_invoice", "settlement_receipt", "settlement_receivable", "settlement_allocation"}
)


def settlement_ledger_operation(permission_code: str) -> bool:
    """Whether a code acts on the 开票/回款 ledgers, which no longer require 查看项目."""
    definition = BUSINESS_CATALOG.get(permission_code)
    return definition is not None and definition.object in PROJECT_INDEPENDENT_SETTLEMENT_OBJECTS


def settlement_dependencies(key, object_name):
    reads = (
        [] if object_name in PROJECT_INDEPENDENT_SETTLEMENT_OBJECTS else ["annotation.view_project"]
    )
    if object_name == "acceptance" and key not in {"view_acceptance", "create_acceptance"}:
        reads.append("annotation.view_acceptance")
    if key in {"create_settlement_invoice", "reverse_settlement_invoice"}:
        reads.append("annotation.view_settlement_invoice")
    if key in {
        "create_settlement_receipt",
        "allocate_settlement_receipt",
        "reverse_settlement_receipt",
        "reverse_settlement_allocation",
    }:
        reads.append("annotation.view_settlement_receipt")
    return tuple(reads)


SETTLEMENT_OPERATIONS = {
    "annotation." + key: PermissionDefinition(
        name, object_name, action, ("self", "all"), integration_status="pending"
    )
    for key, name, object_name, action in SETTLEMENT_DEFINITIONS
}
SETTLEMENT_READ_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "annotation." + key: settlement_dependencies(key, object_name)
    for key, _, object_name, _ in SETTLEMENT_DEFINITIONS
}
BUSINESS_CATALOG.update(SETTLEMENT_OPERATIONS)

# 仅已交付查询/映射调用者标记接入；其余同步动作保持 pending，由拥有者收口。
SYNC_DEFINITIONS = (
    ("integration.view_sync", "查看同步批次", "sync", "view"),
    ("integration.preview_sync", "生成同步预览", "sync", "preview"),
    ("integration.confirm_import", "确认人员组织导入", "sync", "confirm_import"),
    ("integration.manage_mapping", "维护飞书映射", "sync", "manage_mapping"),
    ("integration.confirm_writeback", "确认飞书回写", "sync", "confirm_writeback"),
    ("integration.retry_sync", "重试同步明细", "sync", "retry"),
    ("integration.view_approval_events", "查看人事审批事件", "approval_event", "view"),
    ("integration.configure_hr_approvals", "配置人事审批自动生效", "hr_approval", "configure"),
    ("iam.provision_directory_accounts", "开通通讯录人员登录", "directory_account", "provision"),
)
SYNC_OPERATIONS = frozenset(code for code, *_ in SYNC_DEFINITIONS)
INTEGRATED_SYNC_OPERATIONS = frozenset(
    {
        "integration.view_sync",
        "integration.manage_mapping",
        "integration.preview_sync",
        "integration.confirm_import",
        "iam.provision_directory_accounts",
        "integration.view_approval_events",
        "integration.configure_hr_approvals",
    }
)
BUSINESS_CATALOG.update(
    {
        code: PermissionDefinition(
            name, obj, action, ("department", "department_tree", "departments", "people", "all")
        )
        for code, name, obj, action in SYNC_DEFINITIONS
    }
)

RETAINED_DEFINITIONS = (
    (
        "annotation.request_quotation_amendment",
        "申请修改报价",
        "quotation",
        "request_quotation_amendment",
        (
            "self",
            "all",
        ),
    ),
    (
        "annotation.review_quotation_amendment",
        "审核报价修改",
        "quotation",
        "review_quotation_amendment",
        ("all",),
    ),
    (
        "annotation.apply_quotation_amendment",
        "直接修改报价",
        "quotation",
        "apply_quotation_amendment",
        ("all",),
    ),
    (
        "annotation.adjust_quotation_history",
        "调整报价历史金额",
        "quotation",
        "adjust_quotation_history",
        (
            "self",
            "all",
        ),
    ),
    (
        "annotation.resolve_quotation_adjustment",
        "登记报价差额处理",
        "quotation",
        "resolve_quotation_adjustment",
        ("all",),
    ),
    ("annotation.manage_customers", "管理客户", "customer", "manage", ("all",)),
    ("annotation.view_quotation", "查看报价", "quotation", "view", ("self", "all")),
    ("annotation.change_quotation", "编辑提交报价", "quotation", "change", ("self", "all")),
    ("annotation.review_quotation", "审核报价", "quotation", "review", ("all",)),
    ("iam.manage_person_links", "关联人员账号", "person_link", "manage", ("all",)),
    ("iam.view_permission_management", "查看权限配置", "authorization", "view", ("all",)),
    ("audit.view_auditevent", "查看本人安全日志", "audit_event", "view", ("self", "all")),
    ("audit.view_all_audit_events", "查看全部安全日志", "audit_event", "view_all", ("all",)),
)
EXECUTION_DEFINITIONS = (
    (
        "manage_project_output_configuration",
        "维护产出配置",
        "project",
        "manage_output_configuration",
    ),
    ("view_project_notifications", "查看项目通知", "project", "view_notifications"),
    ("request_execution_recruitment", "申请执行招聘", "project", "request_recruitment"),
    ("retry_execution_recruitment", "重试执行招聘", "project", "retry_recruitment"),
    ("withdraw_acceptance", "撤回验收", "acceptance", "withdraw"),
    ("retry_acceptance_billing", "重试验收财务交接", "acceptance", "retry_billing"),
    ("pause_project_execution", "暂停执行", "project", "pause_execution"),
    ("resume_project_execution", "恢复执行", "project", "resume_execution"),
)
BUSINESS_CATALOG.update(
    {
        code: PermissionDefinition(name, obj, action, scopes, "integrated")
        for code, name, obj, action, scopes in RETAINED_DEFINITIONS
    }
)
BUSINESS_CATALOG.update(
    {
        "annotation." + key: PermissionDefinition(name, obj, action, ("self", "all"), "integrated")
        for key, name, obj, action in EXECUTION_DEFINITIONS
    }
)
SETTLEMENT_READ_DEPENDENCIES.update(
    {
        "annotation." + key: settlement_dependencies(key, obj)
        for key, _, obj, _ in EXECUTION_DEFINITIONS
    }
)
SETTLEMENT_READ_DEPENDENCIES.update(
    {
        "annotation.view_quotation": ("annotation.view_project",),
        "annotation.request_quotation_amendment": (
            "annotation.view_project",
            "annotation.view_quotation",
        ),
        "annotation.review_quotation_amendment": (
            "annotation.view_project",
            "annotation.view_quotation",
        ),
        "annotation.apply_quotation_amendment": (
            "annotation.view_project",
            "annotation.view_quotation",
        ),
        "annotation.adjust_quotation_history": (
            "annotation.view_project",
            "annotation.view_quotation",
        ),
        "annotation.resolve_quotation_adjustment": (
            "annotation.view_project",
            "annotation.view_quotation",
        ),
        "annotation.change_quotation": ("annotation.view_project", "annotation.view_quotation"),
        "annotation.review_quotation": ("annotation.view_project", "annotation.view_quotation"),
    }
)


# Statement import is reached from the cash journal and changes journal entries.
BANK_JOURNAL_BOUND_CODES = (
    "annotation.import_bank_statements",
    "annotation.post_bank_statements",
    "annotation.match_bank_statements",
    "annotation.cancel_bank_imports",
)


def business_permission_dependencies(permission_code: str) -> tuple[str, ...]:
    """New settlement prerequisites; existing operations keep their owning rules."""
    if permission_code in COMPLETION_DEPS:
        return COMPLETION_DEPS[permission_code]
    if permission_code in FINANCE_PERMISSION_CODES:
        return finance_permission_dependencies(permission_code)
    if permission_code.startswith("hr.") and permission_code in {
        "hr.submit_recruitment_request",
        "hr.review_recruitment_request",
        "hr.assign_recruitment_request",
        "hr.retry_recruitment_request",
    }:
        return ("hr.view_recruitment_requests",)
    if permission_code == "hr.manage_contract_templates":
        return ("hr.view_contract_templates",)
    if permission_code == "hr.manage_certificate_templates":
        return ("hr.view_certificate_templates",)
    if permission_code == "hr.record_renewal_salary":
        return (
            "hr.view_people",
            "hr.view_employmentcontract",
            "hr.change_employmentcontract",
            "hr.view_employmentcontract_original",
        )
    if (
        permission_code in PERSON_SENSITIVE_CODES
        or permission_code == "hr.maintain_monthly_cost_label"
    ):
        return ("hr.view_people",)
    if permission_code == "payroll.maintain_cost_grade_rates":
        return ("payroll.view_position_costs",)
    if permission_code == "payroll.manage_cost_grade_standards":
        return ("payroll.view_cost_grade_standards",)
    if permission_code == "payroll.publish_cost_grade_reevaluation":
        return ("payroll.view_cost_grade_standards", "payroll.manage_cost_grade_standards")
    if permission_code == "payroll.manage_payroll_entities":
        return ("payroll.view_payroll_entities",)
    if permission_code in {
        "payroll.manage_monthly_salary_adjustments",
        "payroll.manage_statutory_imports",
        "payroll.confirm_statutory_imports",
    }:
        return ("payroll.view_monthly_salary_trial",)
    if permission_code == "payroll.manage_attendance_fusion":
        return ("payroll.view_attendance_fusion",)
    if permission_code == "payroll.manage_subsidy_ledgers":
        return ("payroll.view_subsidy_ledgers",)
    if permission_code == "payroll.manage_commission_ledgers":
        return ("payroll.view_commission_ledgers",)
    if permission_code == "payroll.manage_social_security":
        return ("payroll.view_social_security",)
    if permission_code in {
        "payroll.manage_salary_profiles",
        "payroll.manage_special_cost_plans",
        "payroll.export_sensitive_payroll",
    }:
        return ("payroll.view_salary_profiles",)
    if permission_code == "annotation.view_project_cost_details":
        return ("annotation.view_operating_cost",)
    if permission_code in REFINED_DEPENDENCIES:
        return REFINED_DEPENDENCIES[permission_code]
    if permission_code in {
        "annotation.view_project_incentive_plans",
        "annotation.close_project_manually",
    }:
        return ("annotation.view_project",)
    if permission_code == "annotation.view_project_incentive_sensitive_attachments":
        return ("annotation.view_project", "annotation.view_project_incentive_plans")
    if permission_code == "integration.read_finance_approval":
        return ("integration.view_finance_approval",)
    if permission_code == "annotation.manage_customer_contacts":
        return ("annotation.view_customer_contacts",)
    if permission_code == "annotation.manage_customer_visits":
        return ("annotation.view_customer_visits",)
    if permission_code in BANK_JOURNAL_BOUND_CODES:
        return ("annotation.view_cash_journal",)
    return SETTLEMENT_READ_DEPENDENCIES.get(permission_code, ())


# These operations are enforced by annotation/approval services in GRANULAR mode.
# New catalogue entries remain pending until their callers are explicitly integrated.
INTEGRATED_ANNOTATION_OPERATIONS = frozenset(
    {
        "annotation.view_available_requirements",
        "annotation.view_all_requirements",
        "annotation.create_requirement",
        "annotation.edit_requirement",
        "annotation.submit_requirement",
        "annotation.claim_requirement",
        "annotation.view_application",
        "annotation.edit_application",
        "annotation.submit_application",
        "annotation.withdraw_application",
        "annotation.force_withdraw_application",
        "annotation.approve_application",
        "annotation.return_application",
        "annotation.direct_create_project",
        "annotation.view_project",
        "annotation.view_project_history",
        "annotation.edit_project_basics",
        "annotation.update_project_progress",
        "annotation.reassign_project",
        "annotation.close_project_manually",
        "annotation.view_trial",
        "annotation.record_trial_result",
        "annotation.start_trial_retrospective",
        "annotation.complete_trial_retrospective",
        "annotation.correct_trial_result",
        "annotation.request_trial_recommendation",
        "annotation.request_trial_secondment",
        "annotation.request_trial_recruitment",
        "annotation.view_acceptance",
        "annotation.create_acceptance",
        "annotation.edit_acceptance",
        "annotation.submit_acceptance",
        "annotation.manage_billing_applications",
        "annotation.approve_acceptance",
        "annotation.return_acceptance",
        "annotation.view_acceptance_history",
        "annotation.view_settlement_summary",
        "annotation.view_settlement_invoice",
        "annotation.view_settlement_receipt",
        "annotation.view_settlement_receivable",
        "annotation.create_settlement_invoice",
        "annotation.reverse_settlement_invoice",
        "annotation.create_settlement_receipt",
        "annotation.allocate_settlement_receipt",
        "annotation.reverse_settlement_receipt",
        "annotation.reverse_settlement_allocation",
    }
)
INTEGRATED_HR_ORGANIZATION_OPERATIONS = frozenset(
    {
        "organization.view_companies",
        "organization.create_company",
        "organization.edit_company",
        "organization.set_company_status",
        "hr.view_people",
        "hr.view_people_dashboard",
        "hr.create_person",
        "hr.edit_person",
        "hr.set_person_status",
        "hr.view_assignment_history",
        "hr.change_primary_assignment",
        "hr.import_assignment_history",
        "organization.view_departments",
        "organization.create_department",
        "organization.edit_department",
        "organization.delete_department",
        "organization.delete_position",
        "organization.reparent_department",
        "organization.set_department_status",
        "organization.view_positions",
        "organization.create_position",
        "organization.edit_position",
        "organization.set_position_status",
        "organization.view_work_locations",
        "organization.create_work_location",
        "organization.edit_work_location",
        "organization.delete_work_location",
    }
)
BUSINESS_CATALOG = {
    code: replace(definition, integration_status="integrated")
    if code
    in INTEGRATED_ANNOTATION_OPERATIONS
    | INTEGRATED_HR_ORGANIZATION_OPERATIONS
    | INTEGRATED_SYNC_OPERATIONS
    else definition
    for code, definition in BUSINESS_CATALOG.items()
}

# Output access owns its PM/PA scope and deliberately has no project-read dependency.
BUSINESS_CATALOG["annotation.view_project_output_configuration"] = PermissionDefinition(
    "查看产出配置", "output_configuration", "view", ("self", "all"), "integrated"
)
BUSINESS_CATALOG["annotation.manage_project_output_configuration"] = PermissionDefinition(
    "维护产出配置",
    "output_configuration",
    "manage_output_configuration",
    ("self", "all"),
    "integrated",
)
SETTLEMENT_READ_DEPENDENCIES["annotation.view_project_output_configuration"] = ()
SETTLEMENT_READ_DEPENDENCIES["annotation.manage_project_output_configuration"] = ()

for _code, _name, _action in (
    ("view_project_output", "查看项目产出", "view"),
    ("sync_project_output", "同步项目产出", "sync"),
    ("review_project_output_backfill", "审核项目产出补采", "review"),
    ("bypass_project_output_backfill", "直接补采项目产出", "bypass"),
):
    BUSINESS_CATALOG[f"annotation.{_code}"] = PermissionDefinition(
        _name,
        "output_fact" if _action == "view" else "output_sync",
        _action,
        ("self", "all"),
        "integrated",
    )
    SETTLEMENT_READ_DEPENDENCIES[f"annotation.{_code}"] = ()

for _code, _name, _action in (
    ("view_monthly_attendance", "查看项目月度出勤", "view"),
    ("submit_monthly_attendance", "提交项目月度出勤", "submit"),
    ("review_monthly_attendance", "审核逾期项目月度出勤", "review"),
):
    BUSINESS_CATALOG[f"annotation.{_code}"] = PermissionDefinition(
        _name, "monthly_attendance", _action, ("self", "all"), "integrated"
    )
    SETTLEMENT_READ_DEPENDENCIES[f"annotation.{_code}"] = ()


BUSINESS_CATALOG["integration.configure_project_groups"] = PermissionDefinition(
    "配置项目飞书群", "project_groups", "configure", ("all",), "integrated"
)
BUSINESS_CATALOG["integration.submit_outing_approval"] = PermissionDefinition(
    "发起本人飞书外出申请", "hr_approval", "submit", ("self", "all"), "integrated"
)
BUSINESS_CATALOG["integration.configure_hr_approvals"] = PermissionDefinition(
    "配置人事审批自动生效", "hr_approval", "configure", ("all",), "integrated"
)

# Explicit operating permissions are registered without assigning existing users or roles.
for _code, _name, _action, _scopes in (
    ("view_operating_reports", "查看经营周报", "view", ("self", "all")),
    ("submit_operating_reports", "填写经营周报", "submit", ("self", "all")),
    ("comment_operating_reports", "PMO批注经营周报", "comment", ("all",)),
    ("view_operating_finance", "财务查看全部经营数据", "finance_view", ("all",)),
    ("manage_operating_sources", "维护经营计算来源与公司日历", "manage_sources", ("all",)),
    ("view_cash_journal", "查看财务日记账", "view_cash", ("all",)),
    ("manage_cash_journal", "维护财务日记账", "manage_cash", ("all",)),
):
    BUSINESS_CATALOG[f"annotation.{_code}"] = PermissionDefinition(
        _name, "operating_report", _action, _scopes, "integrated"
    )
    LEGACY_CATALOG[f"annotation.{_code}"] = (_name, list(_scopes))
    SETTLEMENT_READ_DEPENDENCIES[f"annotation.{_code}"] = ()


BUSINESS_CATALOG.update(
    {
        "integration.view_finance_approval": PermissionDefinition(
            "查看财务审批记录", "finance_approval", "view", ("all",), "integrated"
        ),
        "integration.read_finance_approval": PermissionDefinition(
            "读取财务审批", "finance_approval", "read", ("all",), "integrated"
        ),
    }
)


POSITION_COST_DEFINITIONS = (
    ("view_position_costs", "查看完整职位成本", "view"),
    ("view_current_position_costs", "查看当月职位成本摘要", "view_current"),
    ("create_position_costs", "新增职位成本", "create"),
    ("change_position_costs", "修改职位成本", "change"),
    ("maintain_cost_grade_rates", "维护全局分级成本标准", "maintain_grade_rates"),
    ("delete_position_costs", "删除职位成本", "delete"),
    ("import_position_costs", "导入职位成本", "import"),
    ("retry_position_cost_recalculation", "重试职位成本重算", "retry"),
)
BUSINESS_CATALOG.update(
    {
        "payroll." + code: PermissionDefinition(
            name,
            "position_cost",
            action,
            ("all",),
            "integrated",
        )
        for code, name, action in POSITION_COST_DEFINITIONS
    }
)

# 薪资体系一期独立权限：与普通人事、项目经理、PA、PMO 权限彻底隔离，严禁自动扩展。
PAYROLL_FOUNDATION_DEFINITIONS = (
    ("view_payroll_entities", "查看公司发薪主体", "payroll_entity", "view"),
    ("manage_payroll_entities", "维护公司发薪主体", "payroll_entity", "manage"),
    ("view_salary_profiles", "查看个人薪资档案", "salary_profile", "view"),
    ("manage_salary_profiles", "维护个人薪资档案", "salary_profile", "manage"),
    ("change_payroll_bank_card", "变更员工发薪卡", "payroll_bank_card", "change"),
    ("manage_special_cost_plans", "维护特殊成本方案", "special_cost_plan", "manage"),
    ("export_sensitive_payroll", "查看与导出薪资敏感明文", "salary_profile", "export_sensitive"),
    ("manage_monthly_salary_adjustments", "手动调整月薪", "monthly_salary_trial", "adjust"),
    ("manage_statutory_imports", "复核个税与公积金导入", "monthly_salary_trial", "review_import"),
    ("confirm_statutory_imports", "确认个税与公积金入账", "monthly_salary_trial", "confirm_import"),
    ("view_monthly_salary_trial", "查看月薪试算", "monthly_salary_trial", "view"),
    ("view_attendance_fusion", "查看双线考勤预检与融合", "attendance_fusion", "view"),
    ("manage_attendance_fusion", "执行双线考勤预检、补导与封口", "attendance_fusion", "manage"),
    ("view_subsidy_ledgers", "查看补贴资格台账与稳岗累计", "subsidy_ledger", "view"),
    ("manage_subsidy_ledgers", "维护补贴台账、导入与稳岗核算", "subsidy_ledger", "manage"),
    ("view_commission_ledgers", "查看提成与PM保底台账", "commission_ledger", "view"),
    ("manage_commission_ledgers", "维护提成导入与PM亏损台账", "commission_ledger", "manage"),
    (
        "view_social_security",
        "查看五险参保档案、两轮增减员与实缴对账台账",
        "social_security",
        "view",
    ),
    (
        "manage_social_security",
        "维护五险档案、回执办理、导入实缴明细与对账处理",
        "social_security",
        "manage",
    ),
    (
        "view_cost_grade_standards",
        "查看成本等级标准、区间与画像",
        "cost_grade_config",
        "view_standards",
    ),
    (
        "manage_cost_grade_standards",
        "维护成本等级标准、区间、画像与岗位映射",
        "cost_grade_config",
        "manage_standards",
    ),
    (
        "view_cost_grade_mappings",
        "查看交付范围与岗位成本映射",
        "cost_grade_config",
        "view_mappings",
    ),
)
BUSINESS_CATALOG.update(
    {
        "payroll." + code: PermissionDefinition(
            name,
            obj,
            action,
            ("all",),
            "integrated",
        )
        for code, name, obj, action in (
            *PAYROLL_FOUNDATION_DEFINITIONS,
            *(r[:4] for r in PAYROLL_COMPLETION),
        )
    }
)
BUSINESS_CATALOG["payroll.publish_cost_grade_reevaluation"] = PermissionDefinition(
    "发布成本等级改版并触发全员批量重评",
    "cost_grade_config",
    "publish_reevaluation",
    ("all",),
    "integrated",
    high_risk=True,
)


for _code, _name, _object, _action, _status in (
    ("annotation.view_contracts", "查看合同", "contract", "view", "integrated"),
    (
        "integration.configure_contract_sources",
        "配置合同来源",
        "contract_source",
        "configure",
        "integrated",
    ),
    ("integration.sync_contracts", "同步合同", "contract_sync", "sync", "integrated"),
    (
        "integration.delete_contract_sources",
        "删除合同同步配置",
        "contract_source",
        "delete",
        "integrated",
    ),
    ("integration.retry_contract_sync", "重试合同同步", "contract_sync", "retry", "integrated"),
    ("integration.view_contract_sync", "查看合同同步", "contract_sync", "view", "integrated"),
):
    BUSINESS_CATALOG[_code] = PermissionDefinition(_name, _object, _action, ("all",), _status)

# Explicit configuration only: deliberately absent from role/conversion expansions.
for _key, _name, _action in (
    ("manage_attendance_scope", "维护出勤责任范围", "manage_scope"),
    ("view_attendance_month_summary", "查看全量人员月度出勤汇总", "view_summary"),
    ("reconcile_attendance_duplicates", "核对跨 PM 疑似重复出勤", "reconcile"),
):
    BUSINESS_CATALOG["annotation." + _key] = PermissionDefinition(
        _name, "attendance_month", _action, ("all",), "integrated"
    )


BUSINESS_CATALOG.update(
    {
        code: PermissionDefinition(name, obj, action, scopes, "integrated")
        for code, name, obj, action, scopes in REFINED_DEFINITIONS
    }
)
BUSINESS_CATALOG["annotation.view_project_cost_details"] = PermissionDefinition(
    "查看项目人员成本明细",
    "operating_amount",
    "view_project_cost_details",
    ("self", "all"),
    "integrated",
)

BUSINESS_CATALOG[FINANCE_WORKSPACE] = PermissionDefinition(
    "访问财务模块", "finance_workspace", "access", ("all",), "integrated"
)
_finance_names = dict(FINANCE_MODEL_PERMISSIONS)
for _code, (_field, _action) in FINANCE_PERMISSION_FIELDS.items():
    BUSINESS_CATALOG[_code] = PermissionDefinition(
        _finance_names[_code.removeprefix("iam.")],
        "finance_field",
        _action,
        ("self", "all") if _field.resource in {"invoice", "receipt", "receivable"} else ("all",),
        "integrated",
        finance_resource=_field.resource,
        finance_field=_field.key,
        finance_action=_action,
    )

for _code, _name, _action in (
    ("view_part_time_settlements_all", "查看全部兼职付款", "view_all"),
    ("reveal_part_time_identity", "查看兼职完整证件", "reveal_identity"),
    ("link_part_time_settlement_person", "关联兼职付款人员", "link_person"),
):
    BUSINESS_CATALOG["annotation." + _code] = PermissionDefinition(
        _name, "part_time_settlement", _action, ("all",), "integrated"
    )

for _action, _name in (
    ("read", "查看人员调配"),
    ("release", "人员预释放"),
    ("request", "发起人员调配"),
    ("confirm", "确认人员调配"),
    ("change", "修改取消人员调配"),
    ("return", "归还借调人员"),
    ("leave", "安排人员调休"),
    ("extract", "提取调休人员"),
    ("recheck", "补办复核人员调配"),
):
    BUSINESS_CATALOG[f"annotation.{_action}_personnel_schedule"] = PermissionDefinition(
        _name, "personnel_schedule", _action, ("self", "all"), "integrated"
    )

PERMISSION_CATALOG = {
    "annotation.view_settlement": PermissionDefinition(
        "查看开票回款进度（历史）",
        "settlement_summary",
        "legacy_view",
        ("self", "all"),
        "integrated",
        True,
    ),
    "annotation.manage_settlement": PermissionDefinition(
        "登记和更正发票（历史）",
        "settlement_invoice",
        "legacy_manage",
        ("all",),
        "integrated",
        True,
    ),
    "annotation.record_receipt": PermissionDefinition(
        "登记和分配回款（历史）",
        "settlement_receipt",
        "legacy_record",
        ("all",),
        "integrated",
        True,
    ),
    "annotation.change_project": PermissionDefinition(
        "编辑本人项目（历史）", "project", "legacy_change", ("self", "all"), "integrated", True
    ),
    "annotation.manage_all_projects": PermissionDefinition(
        "管理全部项目与立项（历史）", "project", "legacy_manage_all", ("all",), "integrated", True
    ),
    "annotation.manage_customers": PermissionDefinition(
        "管理客户", "customer", "manage", ("all",), "integrated"
    ),
    # Retired V1 manual project lifecycle & V1 acceptance permissions: retained only
    # for historical audit display and auth.Permission ID stability.
    **{
        "annotation." + key: PermissionDefinition(
            name, obj, action, ("self", "all"), "historical", True
        )
        for key, name, obj, action in (
            ("confirm_acceptance", "登记客户通过（历史）", "acceptance", "confirm"),
            ("return_customer_acceptance", "登记客户退回（历史）", "acceptance", "customer_return"),
            ("void_acceptance", "作废验收（历史）", "acceptance", "void"),
            ("establish_project", "确认立项（历史）", "project", "establish"),
            ("start_project_execution", "开始执行（历史）", "project", "start_execution"),
            (
                "request_final_acceptance",
                "发起最终验收（历史）",
                "project",
                "request_final_acceptance",
            ),
            ("reopen_project_execution", "退回执行（历史）", "project", "reopen_execution"),
            ("start_project_settlement", "进入结算（历史）", "project", "start_settlement"),
            ("close_project", "结项（历史）", "project", "close"),
            (
                "update_project_execution_plan",
                "更新执行计划（历史）",
                "project",
                "update_execution_plan",
            ),
        )
    },
    "hr.manage_people": PermissionDefinition(
        "维护人员（历史）", "person", "legacy_manage", ("all",), deprecated=True
    ),
    "hr.manage_assignment": PermissionDefinition(
        "维护主任职（历史）", "assignment", "legacy_manage", ("all",), deprecated=True
    ),
    "organization.manage_structure": PermissionDefinition(
        "维护组织职位（历史）", "organization", "legacy_manage", ("all",), deprecated=True
    ),
    "iam.manage_person_links": PermissionDefinition(
        "关联人员账号", "person_link", "manage", ("all",)
    ),
    "iam.view_permission_management": PermissionDefinition(
        "查看权限配置", "authorization", "view", ("all",)
    ),
    "audit.view_auditevent": PermissionDefinition(
        "查看本人安全日志", "audit_event", "view", ("self", "all")
    ),
    "audit.view_all_audit_events": PermissionDefinition(
        "查看全部安全日志", "audit_event", "view_all", ("all",)
    ),
    **BUSINESS_CATALOG,
}

# Retain source records for explicit conversion/audit, but do not offer these
# coarse operations for new granular configuration.
for _retired in (
    "annotation.manage_customers",
    "annotation.manage_operating_sources",
    "annotation.manage_cash_journal",
    "annotation.manage_external_people",
    "payroll.export_salary_settlement",
):
    PERMISSION_CATALOG[_retired] = replace(PERMISSION_CATALOG[_retired], deprecated=True)

CATALOG = {
    key: (item.name, list(item.supported_scopes)) for key, item in PERMISSION_CATALOG.items()
}


def catalog_items():
    return [
        dict(
            code=key,
            name=item.name,
            module=key.split(".")[0],
            object=item.object,
            action=item.action,
            deprecated=item.deprecated,
            high_risk=item.high_risk,
            supported_scopes=list(item.supported_scopes),
            integration_status=item.integration_status,
            finance_resource=item.finance_resource,
            finance_field=item.finance_field,
            finance_action=item.finance_action,
            description=permission_description(key, item),
            **permission_location_fields(key, item),
            **permission_guidance(
                key, item, PERMISSION_CATALOG, business_permission_dependencies(key)
            ),
        )
        for key, item in PERMISSION_CATALOG.items()
    ]
