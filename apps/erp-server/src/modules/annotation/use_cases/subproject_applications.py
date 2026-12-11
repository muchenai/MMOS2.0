import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..flow_revision import new_flow_revision
from ..models import Customer, Project, ProjectInitiationRequest
from ..subproject_queries import (
    inheritance,
    parent_for_inheritance,
    require_subproject_parent,
    subproject_creator,
)
from ..subproject_schemas import SubprojectDraftInput
from .application_people import role_snapshots
from .applications import _application_result
from .pmo_initiation import (
    pmo_initiation_allowed,
    require_subproject_assignment_scope,
    selected_pm,
)
from .subproject_fields import editable_snapshot


def draft_initiator(actor, data, revision, *, saved_entry):
    person = subproject_creator(actor, flow_revision=revision)
    requested = data.get("initiation_entry")
    if saved_entry is not None and requested is not None and requested != saved_entry:
        raise HttpError(409, "立项入口不可更改")
    pmo_allowed = pmo_initiation_allowed(actor)
    entry = saved_entry or ("PMO" if pmo_allowed else requested or "PM")
    if entry == "PMO":
        if not pmo_allowed:
            raise PermissionDenied
    else:
        if data.get("pm_id") not in {None, person.pk}:
            raise PermissionDenied
        if revision >= 7:
            require_subproject_assignment_scope(actor, person.pk, quotation=False)
            if data.get("quotation") is not None:
                raise PermissionDenied("最终报价由有权限的 PMO 确认")
    return person, entry


def assigned_subproject_pm(actor, pm_id, *, quotation, lock):
    person = selected_pm(pm_id, lock=lock)
    require_subproject_assignment_scope(actor, person.pk, quotation=quotation)
    return person


@transaction.atomic
def save_subproject_application(actor, data):
    lock_structure_mutation()
    payload = validated(SubprojectDraftInput, data)
    existing = ProjectInitiationRequest.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if payload["application_id"]:
        existing = get_object_or_404(
            ProjectInitiationRequest, pk=payload["application_id"], project_type="SUBPROJECT"
        )
    revision = existing.flow_revision if existing else new_flow_revision()
    saved_entry = (
        (existing.details.get("initiation_entry") or "PM") if existing and revision >= 7 else None
    )
    person, effective_entry = draft_initiator(
        actor, {key: payload[key] for key in data}, revision, saved_entry=saved_entry
    )
    pmo_entry = effective_entry == "PMO"
    # exclude_unset preserves explicitly entered name/quote when parent changes.
    provided = set(data)
    canonical = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    fingerprint = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    application = None
    if payload["application_id"]:
        application = get_object_or_404(
            ProjectInitiationRequest.objects.select_for_update(),
            pk=payload["application_id"],
            project_type="SUBPROJECT",
        )
        if application.actor_id != actor.pk or (
            not pmo_entry and application.responsible_pm_id != person.pk
        ):
            raise PermissionDenied
    else:
        application = (
            ProjectInitiationRequest.objects.select_for_update()
            .filter(actor=actor, idempotency_key=payload["idempotency_key"])
            .first()
        )
        if application and application.project_type != "SUBPROJECT":
            raise HttpError(409, "幂等键已用于其他申请")
    parent = parent_for_inheritance(payload["parent_id"], lock=True)
    require_subproject_parent(parent, person_id=person.pk, pmo_entry=pmo_entry)
    if application:
        saved_entry = application.details.get("initiation_entry") or "PM"
        if saved_entry != "PMO" and revision < 7:
            raise PermissionDenied("旧 PM 子项目草稿仅可查看或撤回，请由 PMO 新建申请")
        if saved_entry != effective_entry:
            raise HttpError(409, "立项入口不可更改")
        entry = application.details["entry_source"]
        fixed = application.details.get("entry_parent_id")
        if payload["entry_source"] != entry or payload["entry_parent_id"] != fixed:
            raise HttpError(409, "申请入口来源不可更改")
    else:
        entry, fixed = payload["entry_source"], payload["entry_parent_id"]
    if entry == "PROJECT_DETAIL" and parent.pk != fixed:
        raise HttpError(409, "项目详情入口必须固定主项目")
    if application:
        previous = application.details.get("draft_commands", {}).get(payload["idempotency_key"])
        if pmo_entry:
            require_subproject_assignment_scope(
                actor,
                application.responsible_pm_id,
                quotation=revision < 7 or application.quotation is not None,
            )
        if previous:
            if previous != fingerprint:
                raise HttpError(409, "幂等键已用于其他草稿内容")
            # An older command may name a different parent from the current draft.
            # Authorize the state being returned as well as the requested parent.
            replay_parent = (
                parent
                if application.parent_id == parent.pk
                else get_object_or_404(
                    Project.objects.select_for_update(), pk=application.parent_id
                )
            )
            require_subproject_parent(replay_parent, person_id=person.pk, pmo_entry=pmo_entry)
            return _application_result(application, actor)
        if application.status not in {"EDITING", "RETURNED", "WITHDRAWN"} or application.project_id:
            raise HttpError(409, "当前申请不可编辑")
        if application.version != payload["version"]:
            raise HttpError(409, "申请已更新，请刷新后重试")
    preview = inheritance(parent)
    if (
        preview["parent_version"] != payload["parent_version"]
        or preview["inheritance_token"] != payload["inheritance_token"]
    ):
        raise HttpError(409, "主项目资料已更新，请刷新继承预览后重试")
    assigned = (
        assigned_subproject_pm(
            actor,
            payload.get("pm_id") or (application.responsible_pm_id if application else None),
            quotation=revision < 7 or payload.get("quotation") is not None,
            lock=True,
        )
        if pmo_entry
        else person
    )
    if application is None:
        application = ProjectInitiationRequest(
            project_type="SUBPROJECT",
            flow_revision=revision,
            actor=actor,
            responsible_pm=assigned,
            status="EDITING",
            idempotency_key=payload["idempotency_key"],
            request_hash=fingerprint,
            details={
                "entry_source": entry,
                "entry_parent_id": fixed,
                "initiation_entry": effective_entry,
            },
        )
    else:
        application.version += 1
    name = (
        (payload["project_name"] or "").strip()
        if "project_name" in provided
        else application.snapshot.get("project_name", "")
    )
    previous_pm_id = application.responsible_pm_id
    previous_customer = application.snapshot.get("customer_id")
    previous_quote_customer = application.details.get("quotation_customer_id")
    was_editable_contract = bool(application.details.get("editable_fields_version"))
    base = (
        application.snapshot
        if application.pk and application.parent_id == parent.pk
        else preview["snapshot"]
    )
    edits = {key: payload["project_fields"][key] for key in (data.get("project_fields") or {})}
    snapshot = editable_snapshot(base, edits)
    customer_id = snapshot.get("customer_id")
    if customer_id:
        customer = get_object_or_404(Customer.objects.select_for_update(), pk=customer_id)
        if customer.status != "ACTIVE":
            raise HttpError(409, "客户已停用，请选择启用的客户")
    from .customer_contacts import (
        sync_application_customer_references,
        validate_application_customer_fields,
    )

    snapshot.update(
        validate_application_customer_fields(actor, snapshot.get("customer_id"), snapshot)
    )
    # A parent's frozen assignments are new selections for a new child. Only the
    # child's already saved assignments qualify for historical retention.
    role_snapshots(snapshot, existing=application.snapshot if application.pk else {})
    application.responsible_pm = assigned
    application.snapshot = {
        **snapshot,
        "main_project_name": preview["snapshot"]["main_project_name"],
        "project_name": name,
        "pm_id": assigned.pk,
        "pm_name": assigned.name,
        "pm_employee_no": assigned.employee_no,
        "initiator_name": application.snapshot.get("initiator_name", person.name),
        "initiator_employee_no": application.snapshot.get(
            "initiator_employee_no", person.employee_no
        ),
        "project_type": "SUBPROJECT",
        "parent_id": parent.pk,
    }
    if "quotation" in provided:
        application.quotation = json.loads(json.dumps(payload["quotation"], cls=DjangoJSONEncoder))
    if "project_fields" in provided:
        application.details["editable_fields_version"] = 1
        if application.pk is None:
            application.details["ordinary_fields_required"] = True
    customer_id = application.snapshot.get("customer_id")
    if previous_customer != customer_id:
        application.details["quotation_customer_id"] = None
    if "quotation" in provided:
        confirmed_customer = payload.get("quotation_customer_id")
        if confirmed_customer is not None and confirmed_customer != customer_id:
            raise HttpError(422, "报价确认客户与当前客户不一致")
        initial_or_unchanged_legacy = application.pk is None or (
            previous_customer == customer_id
            and (not was_editable_contract or previous_quote_customer == customer_id)
        )
        if (
            "quotation_customer_id" not in provided
            and customer_id == parent.customer_id
            and initial_or_unchanged_legacy
        ):
            confirmed_customer = customer_id
        application.details["quotation_customer_id"] = confirmed_customer
    application.parent = parent
    application.parent_version = parent.version
    application.inheritance_snapshot = preview
    application.details = {
        **application.details,
        "quotation_policy_flow": revision < 7,
        "draft_commands": {
            **application.details.get("draft_commands", {}),
            payload["idempotency_key"]: fingerprint,
        },
    }
    if application.status == "WITHDRAWN":
        application.status = "EDITING"
    application.save()
    sync_application_customer_references(application, application.snapshot)
    if previous_pm_id != assigned.pk:
        record_business_operation(
            actor=actor,
            action="application.pm_assigned",
            object_type="project_initiation_request",
            object_id=application.pk,
            before={"pm_id": previous_pm_id},
            after={"pm_id": assigned.pk},
        )
    record_business_operation(
        actor=actor,
        action="subproject.draft_saved",
        object_type="project_initiation_request",
        object_id=application.pk,
        after={
            "parent_id": parent.pk,
            "version": application.version,
            "project_fields": json.loads(json.dumps(edits, cls=DjangoJSONEncoder)),
        },
    )
    return _application_result(application, actor)
