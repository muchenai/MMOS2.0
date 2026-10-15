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

from ..models import ProjectInitiationRequest
from ..subproject_queries import inheritance, parent_for_inheritance, subproject_creator
from ..subproject_schemas import SubprojectDraftInput
from .applications import _application_result


@transaction.atomic
def save_subproject_application(actor, data):
    lock_structure_mutation()
    person = subproject_creator(actor)
    payload = validated(SubprojectDraftInput, data)
    # exclude_unset preserves explicitly entered name/quote when parent changes.
    provided = set(data)
    canonical = json.loads(
        json.dumps({key: payload[key] for key in provided}, cls=DjangoJSONEncoder)
    )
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
        if application.actor_id != actor.pk or application.responsible_pm_id != person.pk:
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
    if application:
        entry = application.details["entry_source"]
        fixed = application.details.get("entry_parent_id")
        if payload["entry_source"] != entry or payload["entry_parent_id"] != fixed:
            raise HttpError(409, "申请入口来源不可更改")
    else:
        entry, fixed = payload["entry_source"], payload["entry_parent_id"]
    if entry == "PROJECT_DETAIL":
        if parent.pm_id != person.pk:
            raise PermissionDenied
        if parent.pk != fixed:
            raise HttpError(409, "项目详情入口必须固定主项目")
    if application:
        previous = application.details.get("draft_commands", {}).get(payload["idempotency_key"])
        if previous:
            if previous != fingerprint:
                raise HttpError(409, "幂等键已用于其他草稿内容")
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
    if application is None:
        application = ProjectInitiationRequest(
            project_type="SUBPROJECT",
            actor=actor,
            responsible_pm=person,
            status="EDITING",
            idempotency_key=payload["idempotency_key"],
            request_hash=fingerprint,
            details={"entry_source": entry, "entry_parent_id": fixed},
        )
    else:
        application.version += 1
    name = (
        (payload["project_name"] or "").strip()
        if "project_name" in provided
        else application.snapshot.get("project_name", "")
    )
    application.snapshot = {
        **preview["snapshot"],
        "project_name": name,
        "pm_id": person.pk,
        "pm_name": person.name,
        "pm_employee_no": person.employee_no,
        "project_type": "SUBPROJECT",
        "parent_id": parent.pk,
    }
    if "quotation" in provided:
        application.quotation = canonical.get("quotation")
    application.parent = parent
    application.parent_version = parent.version
    application.inheritance_snapshot = preview
    application.details = {
        **application.details,
        "draft_commands": {
            **application.details.get("draft_commands", {}),
            payload["idempotency_key"]: fingerprint,
        },
    }
    if application.status == "WITHDRAWN":
        application.status = "EDITING"
    application.save()
    record_business_operation(
        actor=actor,
        action="subproject.draft_saved",
        object_type="project_initiation_request",
        object_id=application.pk,
        after={"parent_id": parent.pk, "version": application.version},
    )
    return _application_result(application, actor)
