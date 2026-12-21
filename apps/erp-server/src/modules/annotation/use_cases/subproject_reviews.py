"""One PMO review; all writes follow structure -> application -> parent -> approval locks."""

import hashlib
import json
from functools import partial

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.dispatch import Signal
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval import services as approvals
from modules.audit.services import record_business_operation
from modules.iam.services import active_person_id
from modules.organization.services import lock_structure_mutation

from ..models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectQuoteEvent,
    ProjectStatusHistory,
    SubprojectApprovalEvent,
    SubprojectCommand,
)
from ..project_roles import MULTI_ROLES, role_ids, write_assignments
from ..schemas import ApplicationUpdate
from ..subproject_queries import (
    INHERITED_FIELDS,
    inheritance,
    parent_for_inheritance,
    require_subproject_parent,
    subproject_creator,
)
from ..subproject_schemas import (
    SubprojectAction,
    SubprojectQuotation,
    SubprojectReview,
    SubprojectWithdraw,
)
from .application_people import role_snapshots
from .applications import (
    _application_for_actor,
    _application_result,
    application_review_allowed,
    require_application_operation,
)
from .creation import next_code, valid_pm
from .pmo_initiation import (
    pmo_initiation_allowed,
    require_pmo_initiator,
    require_subproject_assignment_scope,
    selected_pm,
)
from .project_group_events import capture_group_submission, event_snapshot, queue_group_event
from .project_names import project_name_write, validate_project_name
from .subproject_fields import fields_complete, quote_confirmed

subproject_approved = Signal()


def _locked(actor, application_id, *, authorize=True):
    lock_structure_mutation()
    row = get_object_or_404(
        ProjectInitiationRequest.objects.select_for_update(),
        pk=application_id,
        project_type="SUBPROJECT",
    )
    # Existing read scope is required for both direct and Todo mutation entry points.
    if authorize:
        _application_for_actor(actor, application_id)
    return row


def _command(actor, row, payload, action):
    fingerprint = hashlib.sha256(
        json.dumps(
            {"application_id": row.pk, "action": action, **payload},
            cls=DjangoJSONEncoder,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    receipt = SubprojectCommand.objects.filter(actor=actor, key=payload["idempotency_key"]).first()
    if receipt:
        if (
            receipt.application_id != row.pk
            or receipt.action != action
            or receipt.request_hash != fingerprint
        ):
            raise HttpError(409, "幂等键已用于不同操作")
        return True, fingerprint
    return False, fingerprint


def _receipt(actor, row, payload, action, fingerprint):
    SubprojectCommand.objects.create(
        actor=actor,
        application=row,
        key=payload["idempotency_key"],
        action=action,
        request_hash=fingerprint,
    )


def _version(row, payload, states):
    if row.version != payload["version"] or row.status not in states or row.project_id:
        raise HttpError(409, "申请已更新或当前状态不可操作，请刷新后重试")


def _quote(row):
    if row.flow_revision >= 7 and row.quotation is None:
        return None
    if not quote_confirmed(row):
        raise HttpError(422, "客户已变更，请重新确认子项目报价适用于当前客户")
    quote = validated(SubprojectQuotation, row.quotation or {})
    if not quote["pricing_method"] or quote["unit_price"] is None or quote["unit_price"] <= 0:
        raise HttpError(422, "子项目提交须填写计价方式和正单价")
    return json.loads(json.dumps(quote, cls=DjangoJSONEncoder))


def _business_valid(row):
    if row.status != "SUBMITTED":
        validated(
            ApplicationUpdate,
            {"version": row.version, "start_date": row.snapshot.get("start_date")},
        )
    if (
        row.flow_revision >= 7
        and row.details.get("initiation_entry") != "PMO"
        and row.quotation is not None
    ):
        raise PermissionDenied("最终报价由有权限的 PMO 确认")
    if not fields_complete(row):
        raise HttpError(422, "请补充客户、任务类型及起始日期")
    # Frozen labels remain unchanged; current validity is independently checked.
    parent = parent_for_inheritance(row.parent_id, lock=True)
    pmo_entry = (
        row.details.get("initiation_entry") == "PMO"
        or row.flow_revision < 7
        and pmo_initiation_allowed(row.actor)
    )
    if pmo_entry:
        require_pmo_initiator(row.actor)
        if row.details.get("quotation_composite") or row.status != "SUBMITTED":
            require_subproject_assignment_scope(
                row.actor,
                row.responsible_pm_id,
                quotation=row.flow_revision < 7 or row.quotation is not None,
            )
        selected_pm(row.responsible_pm_id)
    elif active_person_id(row.actor) != row.responsible_pm_id:
        raise HttpError(409, "创建人ERP身份已失效，请退回修正")
    require_subproject_parent(parent, person_id=active_person_id(row.actor), pmo_entry=pmo_entry)
    valid_pm(row.responsible_pm_id)
    role_snapshots(row.snapshot, existing=row.snapshot)
    from .customer_contacts import validate_application_customer_fields

    validate_application_customer_fields(row.actor, row.snapshot.get("customer_id"), row.snapshot)
    customer = get_object_or_404(
        Customer.objects.select_for_update(), pk=row.snapshot.get("customer_id")
    )
    # Submission freezes the selected customer. Later deactivation must not
    # invalidate that pending approval, but drafts must select an active one.
    if row.status != "SUBMITTED" and customer.status != "ACTIVE":
        raise HttpError(409, "客户已停用，请选择启用的客户后重新提交")
    if not customer.project_prefix:
        raise HttpError(409, "客户须已配置项目编号前缀")
    return parent, customer


@transaction.atomic
def submit_subproject_application(actor, application_id, data):
    from ..flow_revision import unified_initiation_enabled

    row = _locked(actor, application_id)
    if row.initiation_source or row.flow_revision == 7 and unified_initiation_enabled():
        raise HttpError(409, "请从统一立项表单提交")
    person = subproject_creator(actor, flow_revision=row.flow_revision)
    if row.actor_id != actor.pk:
        raise PermissionDenied
    if row.flow_revision < 7 and row.details.get("initiation_entry") != "PMO":
        raise PermissionDenied
    if row.details.get("initiation_entry") == "PMO":
        require_pmo_initiator(actor)
    if row.details.get("initiation_entry") == "PMO" or row.flow_revision >= 7:
        require_subproject_assignment_scope(
            actor,
            row.responsible_pm_id,
            quotation=row.flow_revision < 7 or row.quotation is not None,
        )
    require_application_operation(actor, row, "submit_application")
    # Authorization must precede idempotent replay and use the current locked
    # parent, not the inheritance snapshot captured when the draft was saved.
    parent = get_object_or_404(Project.objects.select_for_update(), pk=row.parent_id)
    require_subproject_parent(
        parent,
        person_id=person.pk,
        pmo_entry=row.details.get("initiation_entry") == "PMO",
    )
    payload = validated(SubprojectAction, data)
    replay, fingerprint = _command(actor, row, payload, "SUBMIT")
    if replay:
        return _application_result(row, actor)
    _version(row, payload, {"EDITING", "RETURNED", "WITHDRAWN"})
    parent, _ = _business_valid(row)
    preview = inheritance(parent)
    if (
        preview["inheritance_token"] != row.inheritance_snapshot.get("inheritance_token")
        or parent.version != row.parent_version
    ):
        raise HttpError(409, "主项目资料已更新，请重新保存继承预览")
    if not str(row.snapshot.get("project_name") or "").strip():
        raise HttpError(422, "请填写子项目名称")
    validate_project_name(row.snapshot["project_name"])
    quote = _quote(row)
    policy = _quotation_decision(actor, row) if row.flow_revision < 7 else None
    if (policy and policy["direct"]) or (
        row.flow_revision >= 7 and row.details.get("initiation_entry") == "PMO"
    ):
        return _direct_locked(actor, row, payload, policy, fingerprint, action="SUBMIT")
    submissions = row.details.get("submissions", [])
    submission = {
        "round": len(submissions) + 1,
        "submitted_at": timezone.now().isoformat(),
        "version": row.version,
        "snapshot": row.snapshot.copy(),
        "group_audience": capture_group_submission(row, actor),
        "quotation": quote,
        "inheritance_snapshot": row.inheritance_snapshot,
        "quotation_policy": policy,
    }
    row.quotation = quote
    row.details = {
        **row.details,
        "submissions": [*submissions, submission],
        "quotation_policy": policy,
        "quotation_composite": row.flow_revision < 7,
    }
    row.status = "SUBMITTED"
    row.version += 1
    row.save(update_fields=["quotation", "details", "status", "version", "updated_at"])
    approvals.open_project_task(
        application_id=row.pk,
        initiator_id=actor.pk,
        round=submission["round"],
        snapshot={
            **row.snapshot,
            **({"flow_revision": row.flow_revision} if row.flow_revision >= 7 else {}),
            "quotation": quote,
            "application_id": row.pk,
            "quotation_composite": row.flow_revision < 7,
        },
        quotation_decision=policy,
    )
    _receipt(actor, row, payload, "SUBMIT", fingerprint)
    record_business_operation(
        actor=actor,
        action="application.submitted",
        object_type="project_initiation_request",
        object_id=row.pk,
        after={
            "status": row.status,
            "version": row.version,
            "round": submission["round"],
            "quotation_policy": {
                key: value for key, value in (policy or {}).items() if key != "candidates"
            },
        },
    )
    return _application_result(row, actor)


@transaction.atomic
def withdraw_subproject_application(actor, application_id, data):
    row = _locked(actor, application_id)
    if row.actor_id != actor.pk:
        raise PermissionDenied
    require_application_operation(actor, row, "withdraw_application")
    payload = validated(SubprojectWithdraw, data)
    replay, fingerprint = _command(actor, row, payload, "WITHDRAW")
    if replay:
        return _application_result(row, actor)
    _version(row, payload, {"EDITING", "RETURNED", "SUBMITTED"})
    approvals.finish_project_task(
        application_id=row.pk, actor_id=actor.pk, status="CANCELLED", at=timezone.now()
    )
    row.status = "WITHDRAWN"
    withdrawal = {
        "actor_id": actor.pk,
        "reason": payload["reason"].strip(),
        "at": timezone.now().isoformat(),
        "round": len(row.details.get("submissions", [])),
    }
    row.details = {
        **row.details,
        "withdrawal_history": [*row.details.get("withdrawal_history", []), withdrawal],
    }
    row.version += 1
    row.save(update_fields=["details", "status", "version", "updated_at"])
    _receipt(actor, row, payload, "WITHDRAW", fingerprint)
    record_business_operation(
        actor=actor,
        action="subproject.withdrawn",
        object_type="project_initiation_request",
        object_id=row.pk,
        after={"status": row.status, "version": row.version},
        reason=payload["reason"],
    )
    return _application_result(row, actor)


@transaction.atomic
def review_subproject_application(actor, application_id, data, *, task_id=None):
    row = _locked(actor, application_id, authorize=False)
    if row.initiation_source:
        from .unified_initiation import review_unified

        return review_unified(actor, row, data, task_id=task_id)
    payload = validated(SubprojectReview, data)
    from ..flow_revision import unified_initiation_enabled

    if (
        unified_initiation_enabled()
        and row.flow_revision == 7
        and row.status == "SUBMITTED"
        and payload["decision"] == "APPROVE"
        and row.details.get("initiation_entry") == "PM"
        and not row.requirement_id
    ):
        raise HttpError(422, "缺少原始需求，请退回补齐")
    if payload["business_changes"] or payload["edit_reason"]:
        raise HttpError(422, "旧版申请须退回原申请人修改")
    replay, fingerprint = _command(actor, row, payload, "REVIEW")
    operation = "approve_application" if payload["decision"] == "APPROVE" else "return_application"
    if replay:
        prior = row.details.get("review_commands", {}).get(str(payload["idempotency_key"]), {})
        if task_id is not None and prior.get("task_id") != task_id:
            raise HttpError(409, "待办已更新，请刷新后重试")
        if "result" in prior:
            if not approvals.project_review_replay_allowed(
                actor, prior["task_id"], row.pk, operation
            ):
                raise PermissionDenied
            return prior["result"]
    _application_for_actor(actor, application_id)
    if not replay:
        _version(row, payload, {"SUBMITTED"})
    if not application_review_allowed(actor, row, operation):
        raise PermissionDenied
    if replay:
        return _application_result(row, actor)
    task = approvals.current_project_task(row.pk)
    if not task or task.status != "PENDING" or task_id is not None and task.pk != task_id:
        raise HttpError(409, "待办已更新，请刷新后重试")
    reason = payload["reason"].strip()
    if payload["decision"] == "RETURN" and not reason:
        raise HttpError(422, "退回必须填写原因")
    submissions = row.details.get("submissions", [])
    if not submissions:
        raise HttpError(409, "申请缺少提交快照")
    if (
        task.instance.object_type != "project_initiation_request"
        or task.round != len(submissions)
        or task.round != task.instance.current_round
    ):
        raise HttpError(409, "审批对象或轮次不匹配")
    at = timezone.now()
    decision = "APPROVED" if payload["decision"] == "APPROVE" else "RETURNED"
    if decision == "APPROVED":
        try:
            _, customer = _business_valid(row)
        except PermissionDenied:
            raise HttpError(
                409, "发起人身份或报价权限已失效，请退回后由有资格的 PMO 重新发起"
            ) from None
        except HttpError as error:
            raise HttpError(409, error.message) from None
        project, quote, event = _create(actor, row, customer, at)
    review = {
        "decision": decision,
        "reason": reason,
        "reviewer_id": actor.pk,
        "round": len(submissions),
        "decided_at": at.isoformat(),
    }
    approvals.record_project_review(
        application_id=row.pk,
        actor_id=actor.pk,
        decision=decision,
        reason=reason,
        version=row.version,
        round=len(submissions),
        decided_at=at,
    )
    approvals.finish_project_task(application_id=row.pk, actor_id=actor.pk, status=decision, at=at)
    row.details = {
        **row.details,
        "last_review": review,
        "review_history": [*row.details.get("review_history", []), review],
        "review_commands": {
            **row.details.get("review_commands", {}),
            str(payload["idempotency_key"]): {"task_id": task.pk},
        },
    }
    if decision == "APPROVED":
        row.details.update(
            initiation={
                "method": "REVIEW",
                "actor_id": actor.pk,
                "at": at.isoformat(),
                "snapshot": row.snapshot.copy(),
            },
            approval_event_id=str(event.pk),
            confirmed_quote_id=quote.pk if quote and quote.status == "SUCCEEDED" else None,
        )
    row.status = decision
    row.version += 1
    row.save(update_fields=["project", "status", "version", "details", "updated_at"])
    if decision == "APPROVED":
        from ..services import sync_project_quotation_work

        sync_project_quotation_work(project)
    _receipt(actor, row, payload, "REVIEW", fingerprint)
    record_business_operation(
        actor=actor,
        action="application.approved" if decision == "APPROVED" else "application.returned",
        object_type="project_initiation_request",
        object_id=row.pk,
        after=review,
        reason=reason,
    )
    if decision == "APPROVED":
        queue_group_event("SUBPROJECT", row.pk, len(submissions))
        transaction.on_commit(
            partial(
                subproject_approved.send_robust,
                sender=SubprojectApprovalEvent,
                event_id=str(event.pk),
            ),
            robust=True,
        )
    result = _application_result(row, actor)
    if (
        task.routing_version_id
        or task.quotation_policy_version_id
        or task.details.get("snapshot", {}).get("quotation_composite")
    ):
        result = json.loads(json.dumps(result, cls=DjangoJSONEncoder))
        row.details["review_commands"][str(payload["idempotency_key"])]["result"] = result
        row.save(update_fields=["details", "updated_at"])
    return result


@transaction.atomic
def direct_initiate_subproject_application(actor, application_id, data):
    from ..flow_revision import unified_initiation_enabled

    row = _locked(actor, application_id)
    if row.initiation_source or (
        row.flow_revision == 7 and unified_initiation_enabled() and not row.project_id
    ):
        raise HttpError(409, "请从统一立项表单确认")
    require_pmo_initiator(actor)
    subproject_creator(actor, flow_revision=row.flow_revision)
    if row.actor_id != actor.pk:
        raise PermissionDenied
    if row.details.get("initiation_entry") != "PMO":
        raise PermissionDenied
    if row.details.get("initiation_entry") == "PMO":
        require_subproject_assignment_scope(
            actor,
            row.responsible_pm_id,
            quotation=row.flow_revision < 7 or row.quotation is not None,
        )
    require_application_operation(actor, row, "direct_create_project")
    payload = validated(SubprojectAction, data)
    replay, fingerprint = _command(actor, row, payload, "DIRECT")
    if replay:
        return _application_result(row, actor)
    if row.status == "SUBMITTED" and row.details.get("quotation_composite"):
        raise HttpError(409, "待审立项及报价须先撤回，再按当前策略重新提交")
    policy = _quotation_decision(actor, row) if row.flow_revision < 7 else None
    if policy and not policy["direct"]:
        raise HttpError(409, "当前报价策略要求提交立项及报价审核")
    return _direct_locked(actor, row, payload, policy, fingerprint, action="DIRECT")


def _direct_locked(actor, row, payload, policy, fingerprint, *, action):
    require_application_operation(actor, row, "direct_create_project")
    _version(row, payload, {"EDITING", "RETURNED", "WITHDRAWN", "SUBMITTED"})
    parent, customer = _business_valid(row)
    preview = inheritance(parent)
    if parent.version != row.parent_version or preview[
        "inheritance_token"
    ] != row.inheritance_snapshot.get("inheritance_token"):
        raise HttpError(409, "主项目资料已更新，请重新保存继承预览")
    row.quotation = _quote(row)
    row.details = {**row.details, "quotation_policy": policy}
    at = timezone.now()
    approvals.finish_project_task(
        application_id=row.pk, actor_id=actor.pk, status="CANCELLED", at=at
    )
    project, quote, event = _create(actor, row, customer, at, direct=True)
    row.status = "APPROVED"
    row.version += 1
    row.details = {
        **row.details,
        "initiation": {
            "method": "DIRECT",
            "actor_id": actor.pk,
            "at": at.isoformat(),
            "snapshot": row.snapshot.copy(),
        },
        "approval_event_id": str(event.pk),
        "confirmed_quote_id": quote.pk if quote and quote.status == "SUCCEEDED" else None,
    }
    row.save(update_fields=["project", "quotation", "status", "version", "details", "updated_at"])
    from ..services import sync_project_quotation_work

    sync_project_quotation_work(project)
    _receipt(actor, row, payload, action, fingerprint)
    record_business_operation(
        actor=actor,
        action="application.direct_initiated",
        object_type="project_initiation_request",
        object_id=row.pk,
        after={
            "project_id": project.pk,
            "pm_id": row.responsible_pm_id,
            "method": "DIRECT",
            "quotation_policy": {
                key: value for key, value in (policy or {}).items() if key != "candidates"
            },
        },
    )
    transaction.on_commit(
        partial(
            subproject_approved.send_robust, sender=SubprojectApprovalEvent, event_id=str(event.pk)
        ),
        robust=True,
    )
    return _application_result(row, actor)


def _quotation_decision(actor, row):
    from modules.iam.services import project_has_permission

    return approvals.quotation_policy_decision(
        actor,
        "SUBPROJECT_INITIAL",
        row.responsible_pm_id,
        has_bypass=project_has_permission(
            actor,
            "annotation.bypass_quotation_review",
            owner_person_id=row.responsible_pm_id,
        ),
        for_submission=True,
    )


def _create(actor, row, customer, at, *, direct=False):
    snapshot = row.snapshot
    policy_evidence = {
        key: value
        for key, value in (row.details.get("quotation_policy") or {}).items()
        if key != "candidates"
    } or None
    quote_data = _quote(row)
    target_status = "WAITING_QUOTE" if row.flow_revision >= 7 else "OPERATING"
    fields = {source: snapshot.get(name) for name, source in INHERITED_FIELDS.items()}
    fields.pop("customer_id")
    fields["started_on"] = fields.pop("started_on", None)
    for name in fields:
        if fields[name] is None and name not in {"started_on", "risk_level"}:
            fields[name] = ""
    name = validate_project_name(snapshot["project_name"])
    with project_name_write():
        project = Project.objects.create(
            **fields,
            project_name=name,
            project_code=next_code(customer.project_prefix),
            project_type="SUBPROJECT",
            parent_id=row.parent_id,
            customer=customer,
            pm_id=row.responsible_pm_id,
            status=target_status,
            flow_revision=row.flow_revision,
            is_legacy=False,
            commercial_workflow_version=2,
            **{role + "_id": snapshot.get(role + "_id") for role in ("deputy_pm", "mentor_pm")},
        )
    from ..services import ensure_project_signing

    ensure_project_signing(project)
    from .customer_contacts import initialize_project_customer_information

    initialize_project_customer_information(actor, project, row)
    write_assignments(
        project,
        {f"{role}_ids": role_ids(snapshot, role) for role in MULTI_ROLES},
        actor,
        retained=snapshot,
    )
    row.project = project
    ProjectStatusHistory.objects.create(
        project=project,
        to_status=target_status,
        changed_by_id=actor.pk,
        reason=(
            "子项目立项生效，待报价"
            if row.flow_revision >= 7
            else "PMO 直接立项，子项目运行"
            if direct
            else "子项目立项审核通过，直接运行"
        ),
    )
    quote = None
    if quote_data is not None:
        quote = ProjectQuote.objects.create(
            project=project,
            source="SUBPROJECT",
            source_application=row,
            status="SUCCEEDED",
            round=1,
            pricing_method=quote_data["pricing_method"],
            unit_price=quote_data["unit_price"],
            currency="CNY",
            project_plan=snapshot.get("execution_plan") or "",
            submitted_at=at,
            submitted_by_id=row.actor_id,
            created_by_id=row.actor_id,
            updated_by=actor,
            is_legacy=False,
            details={
                "quotation_policy": policy_evidence,
                "source": {
                    "project_type": "SUBPROJECT",
                    "project_id": project.pk,
                    "project_code": project.project_code,
                    "project_name": project.project_name,
                    "customer_id": customer.pk,
                    "customer_name": snapshot.get("customer_name", ""),
                    "pm_id": row.responsible_pm_id,
                    "pm_name": snapshot.get("pm_name", ""),
                    "requirement_id": None,
                    "requirement_name": "",
                    "requirement_code": None,
                    "requirement_pricing_method": "",
                    "initiation_id": row.pk,
                    "initiation_status": "APPROVED",
                    "trial_id": None,
                    "trial_result": "",
                    "trial_status": "",
                    "trial_result_revision_id": None,
                    "trial_result_revision": None,
                },
            },
        )
        ProjectQuoteEvent.objects.create(
            quote=quote,
            actor=actor,
            action="SUBPROJECT_DIRECT" if direct else "SUBPROJECT_APPROVED",
            after={
                "source_application_id": row.pk,
                "status": quote.status,
                "pricing_method": quote.pricing_method,
                "unit_price": str(quote.unit_price),
                "currency": "CNY",
                "quotation_policy": policy_evidence,
            },
        )
        if row.flow_revision >= 7:
            from .project_startup import mark_project_waiting_start

            mark_project_waiting_start(actor, project, quote, "子项目初始报价已确认")
    from .feishu_project_master_sync import schedule_project_feishu_master_sync

    schedule_project_feishu_master_sync(project.pk)
    event = SubprojectApprovalEvent.objects.create(
        application=row,
        project=project,
        quote=quote,
        actor=actor,
        snapshot={
            **event_snapshot(row, project),
            **({"group_feature": 0, "initiation_method": "DIRECT"} if direct else {}),
            "application_id": row.pk,
            "project_id": project.pk,
            "quote_id": quote.pk if quote else None,
            "project_type": "SUBPROJECT",
            "parent_id": row.parent_id,
            "creator_id": row.actor_id,
            "quotation_policy": policy_evidence,
        },
    )
    record_business_operation(
        actor=actor,
        action="project.created_from_application",
        object_type="project",
        object_id=project.pk,
        after={
            "status": project.status,
            "pm_id": project.pm_id,
            "parent_id": project.parent_id,
            "requirement_id": None,
            "version": project.version,
        },
    )
    return project, quote, event
