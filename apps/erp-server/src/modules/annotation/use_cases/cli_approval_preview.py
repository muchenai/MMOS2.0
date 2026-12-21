"""Pure domain preflight in the same parent-first order as browser decisions."""

import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from erp_server.command_contracts import SensitivePreview
from modules.approval import services as approval
from modules.organization.services import lock_structure_mutation

from ..models import (
    AcceptanceBatch,
    Customer,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectRequirement,
)
from .cli_sensitive_preview import _commercial_facts, _facts, _people_facts, _project_facts


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, cls=DjangoJSONEncoder).encode()
    ).hexdigest()


def _rows(model, lock):
    return model.objects.select_for_update() if lock else model.objects


def preview(actor, kind, object_id, params, *, decision, lock=False):
    if lock:
        lock_structure_mutation()
    impact = {"reason": params["reason"], "creates": []}
    if kind in {"application", "subproject"}:
        from ..project_roles import role_ids
        from .application_people import role_snapshots
        from .applications import validate_application_review
        from .creation import valid_pm
        from .project_names import validate_project_name

        row = get_object_or_404(_rows(ProjectInitiationRequest, lock), pk=object_id)
        if row.initiation_source:
            from ..schemas import ApplicationReview
            from .unified_initiation import prepare_review

            if (kind == "subproject") != (row.project_type == "SUBPROJECT"):
                raise HttpError(409, "审批命令与项目类型不匹配")
            payload = ApplicationReview.model_validate(
                {**{k: v for k, v in params.items() if k != "task_id"}, "decision": decision}
            )
            task, _, diff = prepare_review(
                actor, row, payload, task_id=params["task_id"], lock=lock
            )
            return SensitivePreview(
                dict(params),
                {
                    "version": row.version,
                    "snapshot": _digest(row.snapshot),
                    "task_round": task.round,
                },
                {
                    **impact,
                    "project_fields": list(diff),
                    "pm_id": row.responsible_pm_id,
                    "project_type": row.project_type,
                    "requires_trial": row.snapshot["requires_trial"],
                    "quotation_timing": row.snapshot["quotation_timing"],
                },
            )
        if params.get("business_changes") or params.get("edit_reason"):
            raise HttpError(422, "旧版申请须退回原申请人修改")
        if row.project_type != "ORDINARY":
            raise HttpError(409, "仅支持主项目立项审批")
        _, round_number = validate_application_review(
            actor,
            row,
            {"version": params["version"], "reason": params["reason"], "decision": decision},
        )
        task = approval.current_project_task(row.pk)
        if not task or task.pk != params["task_id"] or task.round != round_number:
            raise HttpError(409, "审批轮次已更新")
        requirement = get_object_or_404(_rows(ProjectRequirement, lock), pk=row.requirement_id)
        bindings = {
            "application": _facts(
                ProjectInitiationRequest.objects.filter(pk=row.pk),
                "id",
                "version",
                "status",
                "project_type",
                "responsible_pm_id",
                "requirement_id",
                "project_id",
                "flow_revision",
            ),
            "snapshot": _digest(
                {"snapshot": row.snapshot, "details": row.details, "quotation": row.quotation}
            ),
            "requirement": _facts(
                ProjectRequirement.objects.filter(pk=requirement.pk),
                "id",
                "version",
                "status",
                "is_legacy",
                "customer_id",
            ),
        }
        if decision == "APPROVE":
            if requirement.is_legacy or requirement.status != "CLAIMING":
                raise HttpError(409, "需求已不在可审核状态")
            role_snapshots(dict(row.snapshot), existing=row.snapshot, lock=lock)
            customer = get_object_or_404(
                _rows(Customer, lock), pk=row.snapshot.get("customer_id", requirement.customer_id)
            )
            if not customer.project_prefix:
                raise HttpError(409, "客户须已配置项目编号前缀")
            from .customer_contacts import validate_application_customer_fields

            bindings["customer_information"] = _digest(
                validate_application_customer_fields(actor, customer.pk, row.snapshot)
            )
            pm = valid_pm(row.responsible_pm_id, lock=lock)
            validate_project_name(row.snapshot.get("project_name", row.snapshot.get("name", "")))
            people = {
                pm.pk,
                *(
                    row.snapshot[key]
                    for key in ("deputy_pm_id", "mentor_pm_id")
                    if row.snapshot.get(key)
                ),
            }
            for role in ("pa", "qa_lead"):
                people.update(role_ids(row.snapshot, role))
            bindings.update(
                people=_people_facts(people),
                customer=_facts(
                    Customer.objects.filter(pk=customer.pk), "id", "status", "project_prefix"
                ),
            )
            impact.update(
                creates=[
                    "project",
                    "trial",
                    "trial_output_work",
                    "project_signing",
                    "project_customer_information",
                    "project_group_approval_event",
                ],
                project_status="TRIAL",
                requirement_status="CLAIMED",
            )
        impact.update(
            from_status=row.status,
            to_status="APPROVED" if decision == "APPROVE" else "RETURNED",
            quotation_policy_required=bool(task.quotation_policy_version_id),
            quotation_composite=bool(row.details.get("quotation_composite")),
            quotation_effect="主项目申请通过后进入试标，按原流程办理报价",
        )
        return SensitivePreview(dict(params), bindings, impact)

    from .access import project_for_actor

    model = ProjectQuote if kind == "quotation" else AcceptanceBatch
    pointer = get_object_or_404(model, pk=object_id)
    project = project_for_actor(actor, pointer.project_id, lock=lock)
    row = get_object_or_404(_rows(model, lock), pk=object_id, project_id=project.pk)
    row.project = project
    bindings = {
        "project": _project_facts(project),
        "commercial": _commercial_facts(project),
        "object": _digest(list(model.objects.filter(pk=row.pk).values())),
        "customer": _facts(
            Customer.objects.filter(pk=project.customer_id), "id", "status", "project_prefix"
        ),
    }
    if kind == "quotation":
        from ..quotation_schemas import QuotationReview
        from .quotation_reviews import validate_quotation_review

        if project.project_type != "ORDINARY" or row.source != "ORDINARY" or row.is_legacy:
            raise HttpError(409, "仅支持主项目报价审批")
        task = approval.current_business_task(approval_type="PROJECT_QUOTATION", object_id=row.pk)
        payload = validated(
            QuotationReview,
            {"version": params["version"], "decision": decision, "reason": params["reason"]},
        )
        validate_quotation_review(actor, project, row, payload, task, task_id=params["task_id"])
        impact.update(
            from_status=row.status,
            to_status="SUCCEEDED" if decision == "APPROVE" else "RETURNED",
            project_status=("WAITING_START" if project.flow_revision >= 7 else "OPERATING")
            if decision == "APPROVE"
            else "WAITING_QUOTE",
        )
    else:
        from ..acceptance_schemas import AcceptanceReview
        from .acceptance_v2 import _actor, _eligible, validate_acceptance_review

        if project.project_type != "ORDINARY" and project.flow_revision < 7:
            raise HttpError(409, "该历史子项目暂不支持命令行验收审批")
        actor = _actor(actor)
        payload = validated(
            AcceptanceReview,
            {
                "version": params["version"],
                "approve": decision == "APPROVE",
                "reason": params["reason"],
                "period_start": params.get("period_start"),
                "period_end": params.get("period_end"),
            },
        )
        _eligible(
            actor,
            project,
            review=True,
            operation="approve_acceptance" if decision == "APPROVE" else "return_acceptance",
        )
        if row.workflow_version != 2 or row.version != payload["version"]:
            raise HttpError(409, "验收记录已更新")
        task = approval.current_business_task(approval_type="PROJECT_ACCEPTANCE", object_id=row.pk)
        _, start, end, target_status = validate_acceptance_review(
            actor, row, payload, task, task_id=params["task_id"]
        )
        if not task or task.round != row.submission_number:
            raise HttpError(409, "审批轮次已更新")
        if (
            project.flow_revision >= 7
            and decision == "APPROVE"
            and (
                hasattr(row, "approval_group_member")
                or not row.acceptance_no
                or not row.period_start
                or not row.period_end
            )
        ):
            raise HttpError(409, "验收提交事实已更新")
        bindings["group"] = (
            _digest(list(row.approval_group_member.__class__.objects.filter(batch=row).values()))
            if hasattr(row, "approval_group_member")
            else None
        )
        impact.update(
            from_status=row.status,
            to_status=target_status,
            period_start=(start if decision == "APPROVE" else row.period_start).isoformat(),
            period_end=(end if decision == "APPROVE" else row.period_end).isoformat(),
            closes_project=decision == "APPROVE" and row.is_final and project.status != "CLOSED",
            creates=["billing_request"] if decision == "APPROVE" else [],
        )
    return SensitivePreview(dict(params), bindings, impact)
