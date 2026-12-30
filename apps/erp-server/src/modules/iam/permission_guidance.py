"""Human-readable scope and eligibility rules; these never grant access."""


def permission_guidance(code, definition, catalog, dependencies):
    required = list(dependencies)
    obj = definition.object
    if obj == "project_member_delegation":
        return dict(
            dependencies=[],
            dependency_names=[],
            scope_description="仅限本人担任现任项目经理的项目。",
            conditions=["允许现任项目经理按岗位或个人为本项目 PA、QA 分配此项权限。"],
        )
    if obj == "project" and code != "annotation.view_project":
        required = ["annotation.view_project"]
    elif obj == "application" and code != "annotation.view_application":
        required = ["annotation.view_application"]
    elif obj == "trial":
        required = ["annotation.view_project"] + (
            [] if code == "annotation.view_trial" else ["annotation.view_trial"]
        )
    elif code in {"annotation.edit_requirement", "annotation.submit_requirement"}:
        required = ["annotation.view_all_requirements"]
    elif code in {"hr.edit_person", "hr.set_person_status"}:
        required = ["hr.view_people"]
    elif code in {
        "organization.edit_department",
        "organization.reparent_department",
        "organization.set_department_status",
    }:
        required = ["organization.view_departments"]
    elif code in {"organization.edit_position", "organization.set_position_status"}:
        required = ["organization.view_positions"]
    if obj == "work_location" and definition.action != "view":
        required = ["organization.view_work_locations"]
    scope = "全部表示该业务权限的全量范围；授权对象所在部门不自动限制可访问数据。"
    conditions = []
    if "self" in definition.supported_scopes:
        scope = "本人范围按该业务归属判断；项目权限按当前 PM，经营周报按项目 PM。"
    if obj in {"output_fact", "output_sync", "output_configuration"}:
        scope = "本人范围按项目 PM/PA 操作身份判断，不自动取得其他项目或来源配置权限。"
    if obj in {"monthly_attendance", "attendance_month"}:
        scope = "本人范围按归属 PM 与明确 PA 代提责任判断；全部提报仍需实际负责或代提关系。"
    if code.startswith("payroll.") or obj in {
        "contract",
        "contract_source",
        "contract_sync",
        "finance_approval",
    }:
        if obj in {
            "payroll_entity",
            "salary_profile",
            "payroll_bank_card",
            "special_cost_plan",
            "attendance_fusion",
            "subsidy_ledger",
            "commission_ledger",
            "social_security",
        }:
            scope = (
                "独立薪资授权，与普通人事及项目角色彻底隔离；未单独授予时所有页面与接口均拒绝访问。"
            )
        else:
            scope = "普通人员的全部范围仍限定当前所属公司；超级管理员按系统规则查看跨公司范围。"
    if obj in {"person", "assignment", "department"}:
        scope = "本部门按接收授权人员的有效主任职部门确定；指定目标与授权对象分开计算。"
    if "assigned" in definition.supported_scopes:
        conditions.append("待我审批仅匹配当前待处理且分配给本人的对象；不是全部申请查看权。")
    if code == "annotation.close_project_manually":
        conditions.append("仅当前项目审批策略指定的 PMO 角色成员可手动结束项目。")
    if code == "annotation.edit_project_basics":
        conditions.append(
            "编辑项目前 8 项 PMO 基础字段仅限全量范围（all）；"
            "本人范围（self）不开放项目基础字段修改。"
        )
    if code in {
        "annotation.approve_application",
        "annotation.return_application",
        "annotation.manage_project_signing",
    }:
        conditions.append(
            "还需当前项目审批策略要求的审核人资格，业务状态及当前任务分配会继续校验。"
        )
    if code in {"annotation.change_quotation", "annotation.apply_quotation_amendment"}:
        conditions.append("V7 项目还需执行项目报价权限；不再要求发起立项或指定 PM 权限。")
    if code == "annotation.perform_project_quotation":
        conditions.append(
            "独立报价操作资格；还需对应项目、报价读取和具体编辑/直接修改权限及有效主任职。"
        )
    if code == "annotation.view_project_signing":
        conditions.append(
            "当前业务保留 PM 查看本人项目签单、签单维护人读取签单的规则；明确禁止仍优先扣除。"
        )
    if code == "annotation.assign_application_pm":
        conditions.append("还需有效主任职、直接立项、全部申请查看与编辑权限。")
    if code in {"annotation.view_operating_reports", "annotation.view_operating_finance"}:
        conditions.append(
            "提供报表读取范围；产值、成本、利润分别需要独立金额查看权限，不自动放行金额。"
        )
    if code in {
        "annotation.manage_operating_external_rates",
        "annotation.manage_operating_month_days",
    }:
        conditions.append("还需对应项目的经营读取范围；项目费率、计费天数和公司日历分别授权。")
    if obj == "operating_amount":
        conditions.append("还需经营周报或财务经营数据读取权限，并与项目范围取交集。")
        conditions.append("产值、成本、利润可相互推算；独立权限控制系统返回，不消除数学推导。")
    if code == "annotation.view_project_cost_details":
        conditions.append(
            "仅控制项目主库「成本与利润」中的人员成本明细，不影响经营周报；"
            "还需常驻经营成本查看权限，单项目成员临时授权不自动开放人员成本明细。"
        )
    if code == "annotation.view_operating_profit":
        conditions.append("利润率还需产值查看权限，避免仅由利润与利润率反推出未授权产值。")
    if code == "annotation.create_cash_entry":
        conditions.append("首次登记必须关联业务，因此还需分配关联权限；不开放整行修改或独立作废。")
    if code in {
        "annotation.import_bank_statements",
        "annotation.post_bank_statements",
        "annotation.match_bank_statements",
        "annotation.cancel_bank_imports",
    }:
        conditions.append(
            "入口位于日记账「导入流水」；还需查看财务日记账权限，账户详情导入记录同样受此限制。"
        )
    if code == "annotation.view_attendance_month_summary":
        required = ["annotation.view_monthly_attendance"]
        conditions.append("需全量出勤读取范围。")
    if code == "annotation.reconcile_attendance_duplicates":
        required = [
            "annotation.view_monthly_attendance",
            "annotation.view_attendance_month_summary",
        ]
        conditions.append("需全量读取和汇总范围；不允许修改出勤值。")
    if code == "iam.view_permission_management":
        conditions.append(
            "只读权限配置与授权解释；发布仍仅限有效超级管理员，普通禁止不能约束超级管理员。"
        )
    if code == "iam.access_finance":
        scope = "财务入口门槛。客户管理、客户台账和项目内已有金额权限独立授权。"
        conditions.append("仍需原页面及记录权限和具体字段授权；此权限不自行授予业务读取。")
    if definition.finance_resource:
        scope = "每个字段独立计算范围并与原业务记录范围相交；无可信归属仅支持全部。"
        if "self" in definition.supported_scopes:
            scope = "本人按领域提供的可信项目归属判断；归属未知时拒绝本人及排除本人范围。"
        conditions.extend(
            [
                "普通禁止查看需同时禁止完整查看与脱敏查看；仅禁止完整查看可保留明确脱敏授权。",
                "修改还需完整查看和原业务操作资格；原件访问需所有可能包含的字段完整可见。",
            ]
        )
    if definition.integration_status != "integrated":
        conditions.append("待接入项禁止新增授权，已有配置只读；目录中存在不代表当前可以执行。")
    return dict(
        dependencies=required,
        dependency_names=[catalog[k].name for k in required if k in catalog],
        scope_description=scope,
        conditions=conditions,
    )
