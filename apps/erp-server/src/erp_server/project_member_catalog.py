"""Shared project-member contract for annotation roles and the IAM delegation catalogue."""

from dataclasses import dataclass


@dataclass(frozen=True)
class MemberAction:
    label: str
    kind: str
    operations: tuple[str, ...]


ACTIONS = {
    "project_read": MemberAction("项目资料", "read", ("annotation.view_project",)),
    "trial_read": MemberAction("查看试标", "read", ("annotation.view_trial",)),
    "weekly_read": MemberAction("查看周报", "read", ("annotation.view_operating_reports",)),
    "output_read": MemberAction("查看产出", "read", ("annotation.view_project_output",)),
    "acceptance_read": MemberAction("查看验收", "read", ("annotation.view_acceptance",)),
    "recruitment_read": MemberAction("查看招聘", "read", ("hr.view_recruitment_requests",)),
    "training_assess": MemberAction(
        "项目培训评定",
        "write",
        ("hr.assess_onboarding_candidates",),
    ),
    "management_link": MemberAction(
        "维护管理文档链接",
        "write",
        ("annotation.edit_project_basics", "annotation.update_project_progress"),
    ),
    "trial_review": MemberAction(
        "试标复盘",
        "write",
        (
            "annotation.view_trial",
            "annotation.start_trial_retrospective",
            "annotation.complete_trial_retrospective",
        ),
    ),
    "output_config": MemberAction(
        "配置产出",
        "write",
        (
            "annotation.view_project_output_configuration",
            "annotation.manage_project_output_configuration",
        ),
    ),
    "acceptance": MemberAction(
        "发起验收",
        "write",
        (
            "annotation.view_acceptance",
            "annotation.create_acceptance",
            "annotation.edit_acceptance",
            "annotation.submit_acceptance",
            "annotation.withdraw_acceptance",
        ),
    ),
    "recruitment": MemberAction(
        "发起招聘",
        "write",
        (
            "hr.view_recruitment_requests",
            "hr.submit_recruitment_request",
            "annotation.request_trial_recruitment",
            "annotation.request_execution_recruitment",
        ),
    ),
    "quote": MemberAction("报价", "amount", ("annotation.view_quotation",)),
    "value": MemberAction("产值", "amount", ("annotation.view_operating_value",)),
    "cost": MemberAction("成本", "amount", ("annotation.view_operating_cost",)),
    "profit": MemberAction("利润", "amount", ("annotation.view_operating_profit",)),
    "invoice": MemberAction("开票", "amount", ("annotation.view_settlement_invoice",)),
    "receipt": MemberAction("回款", "amount", ("annotation.view_settlement_receipt",)),
    "signing_read": MemberAction("查看项目签单", "read", ("annotation.view_project_signing",)),
    "monthly_attendance_read": MemberAction(
        "查看项目月度出勤", "read", ("annotation.view_monthly_attendance",)
    ),
}

READS = frozenset(key for key, action in ACTIONS.items() if action.kind == "read")
AMOUNTS = frozenset(key for key, action in ACTIONS.items() if action.kind == "amount")
DELEGATION_PERMISSIONS = tuple(
    ("delegate_project_member_" + key, "可授权项目成员 · " + action.label)
    for key, action in ACTIONS.items()
    if action.kind != "read"
)
