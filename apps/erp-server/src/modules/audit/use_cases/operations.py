"""Trusted domain writes supply the business action. Freeze its participants before delivery."""

from uuid import uuid4

from django.db import transaction

from ..context import request_fields
from ..models import BusinessOperation

ACTION_LABELS = {
    "trial.cost_transferred": "试标成本转公司",
    "trial.cost_reversed": "冲回试标成本",
    "project.output_configured": "配置产出",
    "approval.decided": "办理审批",
    "approval.work_completed": "办结共享事项",
    "application.direct_initiated": "直接建项",
    "application.review_edited": "编辑审核稿",
    "application.submitted": "提交立项",
    "application.approved": "通过立项",
    "application.returned": "退回立项",
    "application.withdrawn": "撤回立项",
    "requirement.withdrawn": "撤回立项",
    "subproject.withdrawn": "撤回子项目",
    "project.updated": "维护项目资料",
    "project.reassigned": "改派责任人",
    "project.created": "创建项目",
    "project.created_from_application": "立项生效",
    "trial.failure_registered": "登记试标失败",
    "trial.failure_resubmitted": "重提试标失败",
    "trial.failure_approved": "确认外因",
    "trial.failure_returned": "驳回外因",
    "trial.failure_withdrawn": "撤回失败登记",
    "trial.failure_reviewed": "补充试标复盘",
    "trial.result_recorded": "登记试标结果",
    "acceptance.submit": "提交验收",
    "acceptance.create": "创建验收",
    "acceptance.update": "修改验收",
    "quotation.amend": "修改报价",
    "quotation.edit": "编辑报价",
    "quotation.submit": "提交报价",
    "attendance.month_submitted": "提报月度出勤",
    "attendance.month_confirmed": "确认月度出勤",
    "attendance.month_cancelled": "撤回月度出勤",
    "attendance.month_reviewed": "审核月度出勤",
    "operating_report.created": "填写周报",
    "operating_report.updated": "修改周报",
    "output_sync.request": "同步产出",
    "project.startup_link": "绑定项目资料",
    "hr.recruitment_request.submitted": "发起招聘",
    "project_training.assessed": "培训评定",
}
DELEGATED = {
    "project.output_configured": "output_config",
    "trial.failure_registered": "trial_fail",
    "trial.failure_reviewed": "trial_review",
    "trial.result_recorded": "trial_pass",
    "trial.retrospective_completed": "trial_review",
    "hr.recruitment_request.submitted": "recruitment",
    "hr.recruitment_request.resubmitted": "recruitment",
    "project_training.assessed": "training_assess",
    "output_sync.request": "output_operator",
    "project.startup_link": "output_config",
}
WITHDRAWALS = {"application.withdrawn", "requirement.withdrawn", "subproject.withdrawn"}
REVIEW = {"application.approved", "application.returned"}
INTERVENTIONS = {
    "application.direct_initiated",
    "application.review_edited",
    "project.updated",
    "project.reassigned",
    "operating_report.created",
    "operating_report.updated",
    "quotation.amend",
    "quotation.edit",
    "project.paused",
    "approval.task_reassigned",
}
FUNCTIONAL = (
    "hr.",
    "contract_renewal.",
    "person.",
    "onboarding.",
    "payroll.",
    "settlement.",
    "billing_application.",
    "finance.",
)


def actor_snapshot(actor):
    from modules.iam.models import UserPersonLink

    if actor is None:
        return None, "系统"
    link = (
        UserPersonLink.objects.filter(user_id=actor.pk)
        .values_list("person_id", "person__name")
        .first()
    )
    return link or (None, actor.get_full_name() or actor.get_username())


def _project_reference(object_type, object_id, after):
    from modules.annotation import models as annotation

    if object_type == "project":
        return object_id
    if object_type == "recruitment_request":
        from modules.hr.models import RecruitmentRequest

        return (
            RecruitmentRequest.objects.filter(pk=object_id)
            .values_list("project_id", flat=True)
            .first()
        )
    if after.get("project_id"):
        return after["project_id"]
    mapped = {
        "acceptance_batch": annotation.AcceptanceBatch,
        "project_trial": annotation.ProjectTrial,
        "project_quote": annotation.ProjectQuote,
        "quotation_amendment": annotation.QuotationAmendment,
        "project_signing": annotation.ProjectSigning,
        "project_output_sync_job": annotation.ProjectOutputSyncJob,
    }
    if object_type in mapped:
        return (
            mapped[object_type]
            .objects.filter(pk=object_id)
            .values_list("project_id", flat=True)
            .first()
        )
    return None


def _assignment(actor, actor_id, action, kind, pk, before, after, basis):
    from modules.annotation.models import Project, ProjectInitiationRequest, ProjectRoleAssignment
    from modules.iam.models import UserPersonLink

    project_id = _project_reference(kind, pk, after)
    application_id = (
        pk
        if kind == "project_initiation_request"
        else after.get("application_id")
        if kind in {"requirement", "approval_task"}
        else None
    )
    applicant = None
    owner = after.get("represented_pm_id") or after.get("owner_pm_id")
    if application_id:
        application = (
            ProjectInitiationRequest.objects.filter(pk=application_id)
            .values("responsible_pm_id", "actor_id", "project_id")
            .first()
        )
        if application:
            project_id = project_id or application["project_id"]
            applicant = (
                UserPersonLink.objects.filter(user_id=application["actor_id"])
                .values_list("person_id", flat=True)
                .first()
            )
            owner = before.get("pm_id") or application["responsible_pm_id"]
    label = ""
    if project_id:
        project = (
            Project.objects.filter(pk=project_id)
            .values("pm_id", "project_name", "member_permission_revision")
            .first()
        )
        if project:
            owner = owner or before.get("pm_id") or project["pm_id"]
            label = project["project_name"]
    if not owner and (action.startswith(FUNCTIONAL) or actor is None):
        owner = after.get("person_id") or before.get("person_id")
    mode = "SELF"
    if actor is None:
        mode = "SYSTEM_AUTOMATION"
    elif actor.is_integration_principal and (
        action.startswith(
            ("lifecycle.", "finance_approval.", "project_incentive.", "personal_information.")
        )
        or after.get("source_event_id")
    ):
        mode = "EXTERNAL_APPROVAL_SYNC"
        if after.get("source_event_id"):
            from modules.integration.models import IntegrationInboxEvent

            evidence = (
                IntegrationInboxEvent.objects.filter(pk=after["source_event_id"])
                .values("instance_code", "approval_code")
                .first()
            )
            if evidence:
                basis.update(evidence)
        owner = owner or after.get("person_id")
    elif action == "attendance.month_reviewed":
        mode = "SHARED_POOL_CLAIM"
    elif action in REVIEW and (
        after.get("edit_reason") or after.get("project_fields") or after.get("price_changed")
    ):
        mode = "PMO_INTERVENTION"
    elif action in REVIEW or action in {"approval.decided", "approval.work_completed"}:
        mode = "SHARED_POOL_CLAIM"
    elif (action in WITHDRAWALS and actor_id != (applicant or owner) and actor_id != owner) or (
        action in INTERVENTIONS and (actor_id != owner or action.startswith("application."))
    ):
        mode = "PMO_INTERVENTION"
    elif owner and actor_id and actor_id != owner:
        delegated = DELEGATED.get(action)
        if action in {
            "acceptance.submit",
            "acceptance.update",
            "acceptance.create",
            "acceptance.withdraw",
        }:
            delegated = "acceptance"
        if delegated and project_id:
            assignment = ProjectRoleAssignment.objects.filter(
                project_id=project_id, role="PA", person_id=actor_id
            ).first()
            if assignment:
                mode = "PA_DELEGATED"
                basis.update(
                    permission=delegated,
                    assignment_id=assignment.pk,
                    project_id=project_id,
                    permission_revision=project["member_permission_revision"],
                )
        if (
            kind == "attendance_month_change"
            and action
            in {
                "attendance.month_submitted",
                "attendance.month_confirmed",
                "attendance.month_cancelled",
            }
            and after.get("status") != "FAILED"
        ) or (kind == "personnel_schedule" and after.get("represented_pm_id")):
            mode = "PA_DELEGATED"
            basis.update(permission=kind, owner_pm_id=owner, source_id=pk)
        if mode == "SELF" and action.startswith(FUNCTIONAL):
            mode = "HR_FINANCE_OVERRIDE"
    elif action.startswith(FUNCTIONAL) and action.endswith(
        ("_corrected", "_reversed", "_overridden", "manual_result_recorded", "_completed_zero")
    ):
        mode = "HR_FINANCE_OVERRIDE"
    return project_id, application_id, owner, applicant, mode, label


def append_operation(*, actor, action, object_type, object_id, before, after, reason, attribution):
    from modules.hr.models import Person

    from .deliveries import queue_notices

    context = request_fields()
    actor_id, actor_name = actor_snapshot(actor)
    trusted = dict(attribution or {})
    basis = dict(trusted.pop("delegation_basis", {}))
    project_id, application_id, owner, applicant, mode, label = _assignment(
        actor, actor_id, action, object_type, object_id, before, after, basis
    )
    mode = trusted.pop("acting_mode", mode)
    owner = trusted.pop("on_behalf_of_person_id", owner) if mode != "SELF" else None
    project_id = trusted.pop("project_id", project_id)
    application_id = trusted.pop("application_id", application_id)
    if mode == "EXTERNAL_APPROVAL_SYNC":
        context["channel"] = "FEISHU_SYNC"
    elif mode == "SYSTEM_AUTOMATION":
        context["channel"] = "SYSTEM_JOB"
        context.setdefault("job_name", action)
    else:
        context.setdefault("channel", "WEB")
    if mode != "SELF" and not basis:
        basis = {"action": action, "object_type": object_type, "object_id": object_id}
    owner_name = (
        Person.objects.filter(pk=owner).values_list("name", flat=True).first() if owner else ""
    )
    event_id = uuid4()
    context.setdefault("request_id", event_id)
    fields = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    action_label = ACTION_LABELS.get(action) or (
        "办理人员调配" if action.startswith("personnel_schedule.") else action
    )
    domain = (
        "HR"
        if action.startswith(
            ("hr.", "onboarding.", "contract_renewal.", "person.", "project_training.")
        )
        else "FINANCE"
        if action.startswith(("finance.", "billing_application.", "settlement.", "payroll."))
        else "PROJECT"
        if project_id
        or application_id
        or object_type
        in ("requirement", "project_trial", "attendance_month_change", "personnel_schedule")
        else "APPROVAL"
        if action.startswith("approval.")
        else "SYSTEM"
    )
    fields_to_write = dict(
        **context,
        actor=actor,
        action=action,
        object_type=object_type,
        object_id=object_id,
        before=before,
        after=after,
        reason=reason,
        event_id=event_id,
        actor_person_id=actor_id,
        actor_name_snapshot=actor_name,
        on_behalf_of_person_id=owner,
        on_behalf_of_name_snapshot=owner_name or "",
        acting_mode=mode,
        delegation_basis=basis,
        domain=domain,
        project_id=project_id,
        application_id=application_id,
        round=after.get("round") if isinstance(after.get("round"), int) else None,
        object_label_snapshot=(label or f"{object_type} #{object_id}")[:255],
        action_label_zh=action_label,
        changed_fields=fields,
        summary_text=f"{actor_name} · {action_label}"[:512],
    )
    fields_to_write.update(trusted)
    if mode not in {"PMO_INTERVENTION", "PA_DELEGATED"} and action not in REVIEW:
        return BusinessOperation.objects.create(**fields_to_write)
    with transaction.atomic():
        if mode == "PMO_INTERVENTION" and action in REVIEW:
            # One request links a single decision to one grouped set of edits, also on return.
            BusinessOperation.objects.create(
                **{
                    **fields_to_write,
                    "event_id": uuid4(),
                    "acting_mode": "SHARED_POOL_CLAIM",
                    "before": {},
                    "after": {"decision": after.get("decision"), "round": after.get("round")},
                    "changed_fields": [],
                    "delegation_basis": {
                        "application_id": application_id,
                        "round": after.get("round"),
                    },
                }
            )
            fields_to_write.update(
                action="application.review_edited",
                action_label_zh="编辑审核稿",
                summary_text=f"{actor_name} · 编辑审核稿",
                reason=after.get("edit_reason") or reason,
            )
        event = BusinessOperation.objects.create(**fields_to_write)
        recipients = {owner}
        if application_id:
            recipients.update((applicant, after.get("pm_id")))
        recipients -= {actor_id, None}
        changed_price = after.get("price_changed") or bool(
            {"unit_price", "price", "quotation", "pricing_method"} & set(fields)
        )
        sensitive = (
            mode == "PA_DELEGATED"
            and action in {"trial.failure_registered", "acceptance.submit"}
            or mode == "PMO_INTERVENTION"
            and (action in WITHDRAWALS or changed_price)
        )
        queue_notices(event, recipients, sensitive=sensitive, batch_id=after.get("batch_id"))
        return event
