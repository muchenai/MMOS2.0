"""Permission refinement definitions and explicit, source-preserving conversion edges."""

# Keep this plain metadata: migrations freeze their own registration definitions.
REFINED_DEFINITIONS = (
    (
        "annotation.view_cash_balance",
        "查看公司总余额",
        "cash_balance",
        "view_cash_balance",
        ("all",),
    ),
    (
        "annotation.confirm_cash_opening",
        "确认公司资金期初",
        "cash_balance",
        "confirm_cash_opening",
        ("all",),
    ),
    (
        "annotation.correct_cash_opening",
        "更正公司资金期初",
        "cash_balance",
        "correct_cash_opening",
        ("all",),
    ),
    (
        "annotation.review_cash_history",
        "核对历史资金流水",
        "cash_balance",
        "review_cash_history",
        ("all",),
    ),
    (
        "annotation.correct_cash_entry",
        "更正资金流水",
        "cash_balance",
        "correct_cash_entry",
        ("all",),
    ),
    (
        "annotation.reconcile_cash_balance",
        "核对公司资金余额",
        "cash_balance",
        "reconcile_cash_balance",
        ("all",),
    ),
    (
        "annotation.view_operating_value",
        "查看经营产值",
        "operating_amount",
        "view_value",
        ("self", "all"),
    ),
    (
        "annotation.view_operating_cost",
        "查看经营成本及明细",
        "operating_amount",
        "view_cost",
        ("self", "all"),
    ),
    (
        "annotation.view_operating_profit",
        "查看经营利润及利润率",
        "operating_amount",
        "view_profit",
        ("self", "all"),
    ),
    ("annotation.view_customers", "查看客户完整资料", "customer", "view", ("all",)),
    ("annotation.create_customer", "新增客户", "customer", "create", ("all",)),
    ("annotation.edit_customer", "编辑客户资料", "customer", "edit", ("all",)),
    ("annotation.set_customer_status", "启停客户", "customer", "set_status", ("all",)),
    ("annotation.delete_customer", "删除客户", "customer", "delete", ("all",)),
    (
        "annotation.manage_operating_external_rates",
        "维护外部人员费率",
        "operating_source",
        "manage_rates",
        ("all",),
    ),
    (
        "annotation.manage_operating_month_days",
        "维护项目计费天数",
        "operating_source",
        "manage_month_days",
        ("all",),
    ),
    (
        "organization.manage_operating_calendar",
        "维护公司工作日历",
        "company_calendar",
        "manage",
        ("all",),
    ),
    ("annotation.create_cash_entry", "登记日记账流水", "cash_journal", "create", ("all",)),
    ("annotation.allocate_cash_entry", "分配日记账业务关联", "cash_journal", "allocate", ("all",)),
    ("annotation.perform_project_quotation", "执行项目报价", "quotation", "perform", ("all",)),
    (
        "annotation.view_external_people",
        "查看外部人员档案",
        "external_people",
        "view",
        ("self", "all"),
    ),
    (
        "annotation.verify_external_person",
        "核实外部人员身份",
        "external_people",
        "verify",
        ("all",),
    ),
    ("annotation.merge_external_people", "合并外部人员档案", "external_people", "merge", ("all",)),
    ("annotation.split_external_person", "拆分外部人员档案", "external_people", "split", ("all",)),
)

# Copy each source, including deny, target, validity, inactive/future status. Never
# infer grants from role names, nor replace bindings with a current-person snapshot.
REFINEMENT_MAPPINGS = {
    **{
        source: (
            "annotation.view_operating_value",
            "annotation.view_operating_cost",
            "annotation.view_operating_profit",
        )
        for source in ("annotation.view_operating_reports", "annotation.view_operating_finance")
    },
    "annotation.manage_customers": tuple(
        code for code, _, obj, _, _ in REFINED_DEFINITIONS if obj == "customer"
    ),
    "annotation.manage_operating_sources": (
        "annotation.manage_operating_external_rates",
        "annotation.manage_operating_month_days",
        "organization.manage_operating_calendar",
    ),
    "annotation.manage_cash_journal": (
        "annotation.create_cash_entry",
        "annotation.allocate_cash_entry",
    ),
    "annotation.view_project": ("annotation.view_external_people",),
    "annotation.manage_external_people": (
        "annotation.verify_external_person",
        "annotation.merge_external_people",
        "annotation.split_external_person",
    ),
}

REFINED_DEPENDENCIES = {
    **{
        code: ("annotation.view_customers",)
        for code in (
            "annotation.edit_customer",
            "annotation.set_customer_status",
            "annotation.delete_customer",
        )
    },
    "annotation.create_cash_entry": (
        "annotation.view_cash_journal",
        "annotation.allocate_cash_entry",
    ),
    "annotation.allocate_cash_entry": ("annotation.view_cash_journal",),
    "annotation.view_external_people": ("annotation.view_project",),
    **{
        code: ("annotation.view_project", "annotation.view_external_people")
        for code in (
            "annotation.verify_external_person",
            "annotation.merge_external_people",
            "annotation.split_external_person",
        )
    },
}
