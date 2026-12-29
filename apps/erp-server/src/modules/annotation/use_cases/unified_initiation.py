"""One draft and one immutable submission per round, across both project types."""

import hashlib
import json
from copy import deepcopy
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.approval import services as approvals
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_direct_eligibility,
    project_has_permission,
)
from modules.organization.services import lock_structure_mutation

from ..initiation_schemas import (
    InitiationBusinessFields,
    ReviewBusinessFields,
    UnifiedApplicationInput,
)
from ..models import Customer, ProjectInitiationRequest, ProjectRequirement, SubprojectCommand
from ..schemas import RequirementInput
from ..subproject_queries import parent_for_inheritance, require_subproject_parent
from .access import check_dates, check_url
from .application_people import eligible_people, role_snapshots
from .applications import (
    _application_for_actor,
    _application_result,
    _pm_person,
    application_review_allowed,
    has_approver,
    require_application_operation,
)
from .catalog import _persist_requirement, _visible_requirements
from .creation import materialize_application
from .customer_contacts import (
    sync_application_customer_references,
    validate_application_customer_fields,
)
from .pmo_initiation import (
    pmo_initiation_allowed,
    require_pmo_initiator,
    require_subproject_assignment_scope,
    selected_pm,
)
from .project_group_events import emit_effective_group_event
from .project_names import validate_project_name
from .project_read_authorization import ProjectReadAuthorization
from .quotation_decisions import quotation_responsibility_decision


def new_initiation_people(actor, *, search="", offset=0, limit=20):
    if not pmo_initiation_allowed(actor):
        person = _pm_person(actor)
        require_application_operation(
            actor, ProjectInitiationRequest(responsible_pm=person), "edit_application"
        )
    people = (
        eligible_people()
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("pk")
    )
    return {
        "count": people.count(),
        "items": [
            {"id": p.pk, "label": f"{p.name} · {p.employee_no}"}
            for p in people[offset : offset + limit]
        ],
    }


def _parse(schema, data):
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        fields = [".".join(map(str, row["loc"])) or row["msg"] for row in exc.errors()]
        raise HttpError(422, "请核对字段：" + "、".join(fields)) from None


def referenced_source_readable(actor, pk):
    try:
        authority = ProjectReadAuthorization(actor)
        source = _visible_requirements(actor, authorization=authority).filter(pk=pk).first()
    except PermissionDenied:
        return False
    if not source:
        return False
    full = (
        "annotation.view_all_requirements"
        if authority.granular
        else "annotation.manage_all_projects"
    )
    if authority.has_permission(actor, full):
        return True
    return bool(
        authority.person_id
        and source.status == "CLAIMED"
        and source.initiation_requests.filter(
            status="APPROVED", responsible_pm_id=authority.person_id
        ).exists()
    )


def _read_source(actor, pk, version, *, lock=True):
    authority = ProjectReadAuthorization(actor)
    rows = _visible_requirements(actor, authorization=authority)
    if lock:
        rows = rows.select_for_update(of=("self",))
    source = rows.filter(pk=pk).first()
    if not source:
        raise PermissionDenied
    full = (
        "annotation.view_all_requirements"
        if authority.granular
        else "annotation.manage_all_projects"
    )
    if not authority.has_permission(actor, full) and not (
        authority.person_id
        and source.status == "CLAIMED"
        and source.initiation_requests.filter(
            status="APPROVED", responsible_pm_id=authority.person_id
        ).exists()
    ):
        raise PermissionDenied
    if source.version != version:
        raise HttpError(409, "原始需求已更新，请复核来源版本")
    if source.status not in {"CLAIMED", "CLAIMING", "OFFLINE", "AVAILABLE"}:
        raise HttpError(422, "该需求不可引用")
    return source


def _source_snapshot(source):
    from .requirement_attachments import requirement_files

    customer_code = source.customer.customer_code if source.customer_id and source.customer else ""
    customer_name = source.customer.customer_name if source.customer_id and source.customer else ""
    return json.loads(
        json.dumps(
            {
                **{key: getattr(source, key) for key in RequirementInput.model_fields},
                "customer_code": customer_code,
                "customer_name": customer_name,
                "attachment_file_ids": [file["file_id"] for file in requirement_files(source.pk)],
                "version": source.version,
                "id": source.pk,
            },
            cls=DjangoJSONEncoder,
        )
    )


def _bind_source(actor, row, data, *, submit):
    details = row.details
    if "requirement_supplement" in data:
        details["requirement_supplement"] = data["requirement_supplement"]
    if "append_attachment_file_ids" in data:
        details["pending_supplements"] = data["append_attachment_file_ids"]
    if "requirement_input" in data:
        if row.initiation_source == "REQUIREMENT_CLAIM":
            raise HttpError(422, "已承接原始需求只读，请填写本轮补充")
        details["requirement_input"] = data["requirement_input"]
    inline = details.get("requirement_input")
    source_id = data.get("source_requirement_id", row.source_requirement_id)
    source_version = data.get(
        "source_requirement_version", details.get("source_requirement_version")
    )
    if source_id and (inline is not None or row.requirement_id):
        raise HttpError(422, "请只选择一种原始需求来源")
    if source_id:
        row.source_requirement = _read_source(actor, source_id, source_version)
        details["source_requirement_version"] = source_version
        details["source_snapshot"] = _source_snapshot(row.source_requirement)
    elif row.requirement_id:
        source = ProjectRequirement.objects.select_for_update().get(pk=row.requirement_id)
        expected = details.get("source_requirement_version", row.snapshot.get("version", 0) + 1)
        if row.initiation_source == "REQUIREMENT_CLAIM":
            expected = data.get("source_requirement_version", expected)
        if source.status != "CLAIMING" or source.version != expected:
            raise HttpError(409, "原始需求已更新，请复核来源版本")
        row.requirement = source
        details["source_requirement_version"] = source.version
        details["source_snapshot"] = _source_snapshot(source)
    else:
        row.source_requirement = None
        details.pop("source_snapshot", None)
        details.pop("source_requirement_version", None)
    if not submit:
        return
    if inline is not None:
        files = inline.get("attachment_file_ids", details.get("original_file_ids", []))
        payload = {k: v for k, v in inline.items() if k != "attachment_file_ids"}
        missing = [
            label
            for key, label in (
                ("name", "需求名称"),
                ("customer_id", "需求客户"),
                ("business_type", "需求业务类型"),
            )
            if not payload.get(key)
        ]
        if missing:
            raise HttpError(422, "请补充原始需求：" + "、".join(missing))
        values = _parse(RequirementInput, payload).model_dump()
        if row.requirement_id:
            if files != details.get("original_file_ids", []):
                raise HttpError(422, "原始件只读，请另附补充件")
            values["version"] = row.requirement.version
        source = _persist_requirement(
            actor, values, requirement_id=row.requirement_id, claimed=True
        )
        row.requirement = source
        if files and not details.get("original_file_ids"):
            from .requirement_attachments import bind_requirement_files

            bind_requirement_files(actor, source, files, application=row)
            details["original_file_ids"] = files
        details["source_snapshot"] = _source_snapshot(source)
        details["source_requirement_version"] = source.version
    elif not row.requirement_id and not source_id and details["initiation_entry"] == "PM":
        raise HttpError(422, "请填写原始需求或引用有权使用的历史需求")
    if details.get("pending_supplements"):
        from .requirement_attachments import bind_requirement_files

        linked = row.requirement or row.source_requirement
        files = details.pop("pending_supplements")
        bind_requirement_files(actor, linked, files, application=row, supplement=True)
        details.setdefault("supplement_files", []).extend(files)


def _validate_project(actor, row, changes, *, submit, reviewing=False, lock=True):
    """Validate the merged effective values, including references after reassignment."""
    snapshot = row.snapshot
    child = row.project_type == "SUBPROJECT"
    entry = row.details["initiation_entry"]
    if row.details.get("entry_parent_id") and row.details["entry_parent_id"] != row.parent_id:
        raise HttpError(422, "项目详情入口不能变更所属主项目")
    if child:
        if not row.parent_id:
            raise HttpError(422, "请选择所属主项目")
        parent = parent_for_inheritance(row.parent_id, lock=lock)
        require_subproject_parent(
            parent, person_id=active_person_id(row.actor), pmo_entry=entry == "PMO"
        )
        require_subproject_assignment_scope(
            row.actor,
            active_person_id(row.actor) if entry == "PM" else row.responsible_pm_id,
            quotation=False,
        )
        if parent.version != row.parent_version:
            raise HttpError(409, "所属主项目已更新，请重新核对")
        row.parent = parent
        snapshot["main_project_name"] = parent.project_name
    elif row.parent_id:
        raise HttpError(422, "主项目不能设置上级")
    customer_id = snapshot.get("customer_id")
    if submit:
        required = {
            "project_name": "项目名称",
            "customer_id": "客户",
            "task_type": "任务类型",
            "start_date": "起始日期",
            "requires_trial": "是否跳过试标",
            "quotation_timing": "是否延迟报价",
        }
        if row.initiation_source == "DIRECT_INITIATION":
            required.update(
                pricing_method="计价方式", security_level="密级", plan_end_date="计划结束日期"
            )
        missing = [label for key, label in required.items() if snapshot.get(key) in (None, "")]
        if missing:
            raise HttpError(422, "请补充立项资料：" + "、".join(missing))
        validate_project_name(snapshot["project_name"])
    check_dates(snapshot.get("start_date"), snapshot.get("plan_end_date"))
    check_url(snapshot.get("rule_document_url", ""))
    pm = selected_pm(row.responsible_pm_id, lock=lock)
    row.responsible_pm = pm
    snapshot.update(
        pm_id=pm.pk,
        pm_name=pm.name,
        pm_employee_no=pm.employee_no,
        project_type=row.project_type,
        parent_id=row.parent_id,
    )
    snapshot.update(role_snapshots(snapshot, lock=lock))
    customer = None
    if customer_id:
        rows = Customer.objects.select_for_update() if lock else Customer.objects
        customer = get_object_or_404(rows, pk=customer_id)
        if customer.status != "ACTIVE" or not customer.project_prefix:
            raise HttpError(422, "请选择已配置项目编号前缀的有效客户")
        snapshot.update(customer_name=customer.customer_name, customer_code=customer.customer_code)
        snapshot.update(validate_application_customer_fields(actor, customer_id, snapshot))
    if row.quotation:
        if (
            not reviewing
            and entry != "PMO"
            or not quotation_responsibility_decision(actor).allowed
            or not all(
                project_has_permission(actor, "annotation." + code, owner_person_id=pm.pk)
                for code in ("change_quotation", "view_quotation")
            )
        ):
            raise PermissionDenied
        if snapshot.get("requires_trial") is not False:
            raise HttpError(422, "需要试标时请在试标通过后报价")
        if (
            not row.quotation.get("pricing_method")
            or Decimal(str(row.quotation.get("unit_price") or 0)) <= 0
        ):
            raise HttpError(422, "随单报价须选择计价方式并填写正单价")
        if "quotation" not in changes and row.details.get("quotation_customer_id") != customer_id:
            raise HttpError(422, "客户已变更，请重新确认报价")
        row.details["quotation_customer_id"] = customer_id
    return customer


def _merge_business(row, changes):
    old = row.snapshot
    snapshot = {
        **old,
        **{
            k: v
            for k, v in changes.items()
            if k in InitiationBusinessFields.model_fields
            and k not in {"quotation", "source_requirement_id", "source_requirement_version"}
        },
    }
    if snapshot.get("customer_id") != old.get("customer_id") or snapshot.get(
        "company_id"
    ) != old.get("company_id"):
        if "company_id" not in changes:
            snapshot["company_id"] = None
        snapshot.pop("company_snapshot", None)
        for key in ("customer_poc", "customer_pm", "resource_bp"):
            snapshot.pop(key, None)
            snapshot.setdefault(key + "_ids", [])
            if key + "_ids" not in changes:
                snapshot[key + "_ids"] = []
        if "customer_id" in changes:
            snapshot.update(customer_name="", customer_code="")
    if "quotation" in changes:
        row.quotation = changes["quotation"]
    row.project_type = snapshot.get("project_type", row.project_type)
    row.parent_id = snapshot.get("parent_id", row.parent_id)
    if not row.parent_id:
        row.parent_version = None
        snapshot.pop("main_project_name", None)
    elif "parent_version" in changes:
        row.parent_version = changes["parent_version"]
    elif row.parent_id != old.get("parent_id"):
        row.parent_version = parent_for_inheritance(row.parent_id).version
    row.snapshot = snapshot


def _effective(actor, row, customer, at, *, direct):
    evidence = {
        "method": "DIRECT" if direct else "REVIEW",
        "actor_id": actor.pk,
        "at": at.isoformat(),
        "snapshot": deepcopy(row.snapshot),
    }
    if direct:
        evidence["basis"] = project_direct_eligibility(actor)
        if not evidence["basis"]:
            raise PermissionDenied
    row.details["initiation"] = evidence
    row.save()
    project = materialize_application(actor, row, customer, at, direct=direct)
    emit_effective_group_event(row, actor)
    row.save(update_fields=["details", "updated_at"])
    return project


def _prepare(actor, payload, changes, row, *, lock):
    from ..flow_revision import unified_initiation_enabled

    if not unified_initiation_enabled() and (not row or not row.initiation_source):
        raise HttpError(409, "统一立项尚未启用")
    entry = payload.initiation_entry
    direct = entry == "PMO"
    if (direct and payload.action == "SUBMIT") or (not direct and payload.action == "DIRECT"):
        raise PermissionDenied
    if direct:
        require_pmo_initiator(actor)
        pm_id = changes.get("pm_id", row.responsible_pm_id if row else None)
    else:
        pm_id = _pm_person(actor).pk
        if changes.get("pm_id", pm_id) != pm_id:
            raise PermissionDenied
    if not row:
        row = ProjectInitiationRequest(
            actor=actor,
            responsible_pm_id=pm_id,
            flow_revision=7,
            status="EDITING",
            initiation_source="DIRECT_INITIATION",
            snapshot={},
            idempotency_key=str(payload.idempotency_key),
            details={
                "initiation_entry": entry,
                "entry_source": payload.entry_source,
                "entry_parent_id": payload.entry_parent_id,
            },
        )
    else:
        if row.actor_id != actor.pk or row.details.get("initiation_entry", "PM") != entry:
            raise PermissionDenied
        if (
            row.flow_revision != 7
            or row.version != payload.version
            or row.project_id
            or row.status not in {"EDITING", "RETURNED", "WITHDRAWN"}
        ):
            raise HttpError(409, "申请已更新或不能编辑，请刷新后重试")
        if not row.initiation_source:
            row.initiation_source = (
                "REQUIREMENT_CLAIM" if row.requirement_id else "DIRECT_INITIATION"
            )
        row.responsible_pm_id = pm_id
        row.version += 1
    require_application_operation(actor, row, "edit_application")
    if payload.action != "SAVE":
        require_application_operation(
            actor, row, "direct_create_project" if direct else "submit_application"
        )
    _merge_business(row, changes)
    for key in ("requires_trial", "quotation_timing", "auto_create_feishu_group"):
        if key in changes:
            if changes[key] is None:
                raise HttpError(422, "请明确选择流程选项")
            row.snapshot[key] = changes[key]
    row.snapshot.setdefault("auto_create_feishu_group", True)
    customer = _validate_project(actor, row, changes, submit=payload.action != "SAVE", lock=lock)
    return row, customer


def _current(actor, payload, *, lock):
    if not payload.application_id:
        return None
    if lock:
        get_object_or_404(
            ProjectInitiationRequest.objects.select_for_update(), pk=payload.application_id
        )
    return _application_for_actor(actor, payload.application_id)


def preview_unified(actor, data, *, lock):
    payload = _parse(UnifiedApplicationInput, data)
    changes = payload.model_dump(exclude_unset=True, mode="json")
    row, _ = _prepare(actor, payload, changes, _current(actor, payload, lock=lock), lock=lock)
    if payload.source_requirement_id:
        _read_source(
            actor, payload.source_requirement_id, payload.source_requirement_version, lock=lock
        )
    return {
        "application_id": row.pk,
        "version": payload.version,
        "pm_id": row.responsible_pm_id,
        "parent_id": row.parent_id,
        "parent_version": row.parent_version,
        "project_type": row.project_type,
        "initiation_entry": payload.initiation_entry,
        "operation": payload.action,
        "project_fields": sorted(set(changes) & set(InitiationBusinessFields.model_fields)),
        **{
            k: row.snapshot.get(k)
            for k in ("requires_trial", "quotation_timing", "auto_create_feishu_group")
        },
    }


@transaction.atomic
def write_unified_application(actor, data):
    lock_structure_mutation()
    payload = _parse(UnifiedApplicationInput, data)
    changes = payload.model_dump(exclude_unset=True, mode="json")
    digest = hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()
    receipt = SubprojectCommand.objects.filter(actor=actor, key=payload.idempotency_key).first()
    if receipt:
        if receipt.request_hash != digest or receipt.action != "UNIFIED":
            raise HttpError(409, "幂等键已用于其他操作")
        current = _application_for_actor(actor, receipt.application_id)
        require_application_operation(actor, current, "edit_application")
        if payload.action != "SAVE":
            require_application_operation(
                actor,
                current,
                "direct_create_project" if payload.action == "DIRECT" else "submit_application",
            )
        if payload.initiation_entry == "PMO":
            require_pmo_initiator(actor)
        if current.parent_id:
            require_subproject_parent(
                current.parent,
                person_id=active_person_id(actor),
                pmo_entry=payload.initiation_entry == "PMO",
            )
        return _application_result(current, actor)
    if (
        not payload.application_id
        and ProjectInitiationRequest.objects.filter(
            actor=actor, idempotency_key=str(payload.idempotency_key)
        ).exists()
    ):
        raise HttpError(409, "幂等键已用于其他申请")
    row, customer = _prepare(
        actor, payload, changes, _current(actor, payload, lock=True), lock=True
    )
    row.save()
    _bind_source(actor, row, changes, submit=payload.action != "SAVE")
    sync_application_customer_references(row, row.snapshot)
    at = timezone.now()
    if payload.action == "DIRECT":
        _effective(actor, row, customer, at, direct=True)
        action = "application.direct_initiated"
    elif payload.action == "SUBMIT":
        if not has_approver(row):
            raise HttpError(409, "没有可用的 PMO 审核人")
        rounds = row.details.setdefault("submissions", [])
        rounds.append(
            {
                "round": len(rounds) + 1,
                "version": row.version,
                "submitted_at": at.isoformat(),
                "actor_id": actor.pk,
                "snapshot": deepcopy(row.snapshot),
                "requirement": deepcopy(row.details.get("source_snapshot")),
                "requirement_supplement": row.details.get("requirement_supplement", ""),
                "supplement_files": list(row.details.get("supplement_files", [])),
                "original_file_ids": list(row.details.get("original_file_ids", [])),
            }
        )
        row.status = "SUBMITTED"
        row.save()
        approvals.open_project_task(
            application_id=row.pk,
            initiator_id=actor.pk,
            round=len(rounds),
            snapshot=row.snapshot,
        )
        action = "application.submitted"
    else:
        row.save()
        action = "application.draft_saved"
    SubprojectCommand.objects.create(
        actor=actor,
        key=payload.idempotency_key,
        application=row,
        action="UNIFIED",
        request_hash=digest,
    )
    record_business_operation(
        actor=actor,
        action=action,
        object_type="project_initiation_request",
        object_id=row.pk,
        after={
            "version": row.version,
            "status": row.status,
            "pm_id": row.responsible_pm_id,
            "project_id": row.project_id,
            "source_requirement_id": row.source_requirement_id,
            "requirement_id": row.requirement_id,
            "group_decision": row.details.get("group_decision", ""),
            **{
                k: row.snapshot.get(k)
                for k in ("requires_trial", "quotation_timing", "auto_create_feishu_group")
            },
        },
    )
    return _application_result(row, actor)


def _editable_fields(row, actor):
    fields = set(ReviewBusinessFields.model_fields)
    if row.details.get("entry_parent_id"):
        fields.difference_update({"project_type", "parent_id"})
    if not row.source_requirement_id:
        fields.difference_update({"source_requirement_id", "source_requirement_version"})
    if (
        not quotation_responsibility_decision(actor).allowed
        or not all(
            project_has_permission(actor, "annotation." + op, owner_person_id=row.responsible_pm_id)
            for op in ("view_quotation", "change_quotation")
        )
        or row.snapshot["requires_trial"]
    ):
        fields.discard("quotation")
    return sorted(fields)


def initiation_projection(row, actor, *, reviewable, quote_read, listing):
    if not row.initiation_source:
        return {}
    result = {
        "initiation_source": row.initiation_source,
        "source_requirement_id": row.source_requirement_id,
        "source_requirement_version": row.details.get("source_requirement_version"),
        "group_decision": row.details.get("group_decision", ""),
    }
    if listing:
        return result
    own = row.actor_id == actor.pk
    source = row.details.get("requirement_input") or row.details.get("source_snapshot")
    prices = {
        change["round"]: change
        for change in row.details.get("review_quotation_history", [])
        if quote_read
    }
    full = project_has_permission(
        actor,
        "annotation.view_all_requirements"
        if business_permissions_enabled()
        else "annotation.manage_all_projects",
    )
    materials_allowed = (
        own or row.responsible_pm_id == active_person_id(actor) or full or reviewable
    )

    def source_readable(req_id):
        if not req_id or req_id == row.requirement_id:
            return materials_allowed
        return materials_allowed and (
            full
            or referenced_source_readable(actor, req_id)
            or (reviewable and referenced_source_readable(row.actor, req_id))
        )

    current_originals_ok = source_readable(row.requirement_id or row.source_requirement_id)
    if source:
        source = dict(source)
        source_snapshot = row.details.get("source_snapshot") or {}
        same_customer = source.get("customer_id") in (None, source_snapshot.get("customer_id"))
        snapshot_keys = (
            ("requirement_code", "version", "id", "customer_code", "customer_name")
            if same_customer
            else ("requirement_code", "version", "id")
        )
        source.update(
            {
                key: source_snapshot[key]
                for key in snapshot_keys
                if key in source_snapshot and source_snapshot[key] not in (None, "")
            }
        )
        if not source.get("customer_code") and source.get("customer_id"):
            if row.snapshot.get("customer_id") == source.get("customer_id") and row.snapshot.get(
                "customer_code"
            ):
                source["customer_code"] = row.snapshot["customer_code"]
            else:
                customer_code = (
                    Customer.objects.filter(pk=source["customer_id"])
                    .values_list("customer_code", flat=True)
                    .first()
                )
                if customer_code:
                    source["customer_code"] = customer_code
        if not current_originals_ok:
            source.pop("source_text", None)
            source.pop("attachment_file_ids", None)
    result.update(
        has_application_files=materials_allowed
        and bool(
            (
                current_originals_ok
                and (row.details.get("source_snapshot") or {}).get("attachment_file_ids")
            )
            or row.details.get("supplement_files")
            or row.details.get("review_supplement_files")
        ),
        pending_attachment_file_ids=row.details.get("pending_supplements", []) if own else [],
        requirement_input=source,
        requirement_supplement=row.details.get("requirement_supplement", ""),
        submission_history=[
            {
                k: v
                for k, v in submitted.items()
                if k
                in (
                    "snapshot",
                    "submitted_at",
                    "round",
                    "version",
                    "actor_id",
                    "requirement_supplement",
                )
            }
            | {
                "quotation_change": prices.get(submitted.get("round")),
                "requirement_code": (submitted.get("requirement") or {}).get("requirement_code"),
                "source_version": (submitted.get("requirement") or {}).get("version"),
                "has_files": materials_allowed
                and bool(
                    (
                        source_readable((submitted.get("requirement") or {}).get("id"))
                        and (submitted.get("requirement") or {}).get("attachment_file_ids")
                    )
                    or submitted.get("supplement_files")
                ),
            }
            for submitted in row.details.get("submissions", [])
        ],
        review_editable_fields=_editable_fields(row, actor) if reviewable else [],
    )
    return result


def _locked_source_for_review(row, changes, actor, *, lock):
    if row.source_requirement_id:
        if "source_requirement_id" in changes and "source_requirement_version" not in changes:
            raise HttpError(422, "请选择历史需求及来源版本")
        source_id = changes.get("source_requirement_id", row.source_requirement_id)
        version = changes.get(
            "source_requirement_version", row.details["source_requirement_version"]
        )
        source = _read_source(row.actor, source_id, version, lock=lock)
        if "source_requirement_id" in changes:
            _read_source(actor, source_id, version, lock=lock)
        row.source_requirement = source
        row.details["source_requirement_version"] = source.version
        row.details["source_snapshot"] = _source_snapshot(source)
    elif row.requirement_id:
        rows = (
            ProjectRequirement.objects.select_for_update() if lock else ProjectRequirement.objects
        )
        row.requirement = rows.get(pk=row.requirement_id)
        if (
            row.requirement.status != "CLAIMING"
            or row.requirement.version != row.details["source_requirement_version"]
        ):
            raise HttpError(409, "原始需求已更新，请退回申请人核对")
    else:
        raise HttpError(422, "缺少原始需求，请退回补齐")


def prepare_review(actor, row, payload, *, task_id, lock):
    if row.actor_id == actor.pk:
        raise PermissionDenied
    approving = payload.decision == "APPROVE"
    operation = "approve_application" if approving else "return_application"
    task = approvals.current_project_task(row.pk)
    submissions = row.details.get("submissions", [])
    if (
        not task
        or task.status != "PENDING"
        or task_id is not None
        and task.pk != task_id
        or task.round != len(submissions)
        or task.round != task.instance.current_round
        or row.status != "SUBMITTED"
        or row.version != payload.version
        or row.project_id
    ):
        raise HttpError(409, "申请或审批轮次已更新，请刷新")
    if not application_review_allowed(actor, row, operation):
        raise PermissionDenied
    if not approving and not payload.reason:
        raise HttpError(422, "退回必须填写原因")
    fields = payload.business_changes or {}
    if set(fields) - set(_editable_fields(row, actor)):
        raise HttpError(422, "请退回申请，由项目经理修改试标或报价安排。只允许修改本轮开放字段")
    changes = _parse(ReviewBusinessFields, fields).model_dump(exclude_unset=True, mode="json")
    original = submissions[-1]["snapshot"]
    previous = {
        **original,
        "source_requirement_id": row.source_requirement_id,
        "source_requirement_version": row.details.get("source_requirement_version"),
        "quotation": row.quotation,
    }
    if not changes and payload.edit_reason:
        raise HttpError(422, "无修改时无需填写修改说明")
    if not changes and not approving:
        return task, None, {}
    if not active_person_id(row.actor):
        raise HttpError(409, "申请人已失效，请退回处理")
    row.snapshot = deepcopy(original)
    if "pm_id" in changes:
        row.responsible_pm_id = changes["pm_id"]
    _merge_business(row, changes)
    if any(
        row.snapshot[key] != original[key]
        for key in ("requires_trial", "quotation_timing", "auto_create_feishu_group")
    ):
        raise HttpError(422, "请退回申请，由项目经理修改试标或报价安排")
    _locked_source_for_review(row, changes, actor, lock=lock)
    customer = _validate_project(actor, row, changes, submit=True, reviewing=True, lock=lock)
    if approving:
        if not application_review_allowed(actor, row, operation):
            raise PermissionDenied
        if (
            original["pm_id"] != row.responsible_pm_id
            or original["project_type"] != row.project_type
        ):
            version, candidates = approvals.routing_for_submission(row)
            if (
                version
                and not any(c["user_id"] == actor.pk and c["can_approve"] for c in candidates)
                or not version
                and task.routing_version_id
            ):
                raise HttpError(409, "审批范围已变化，请重新分派或退回重提")
    effective = {
        **row.snapshot,
        "source_requirement_id": row.source_requirement_id,
        "source_requirement_version": row.details.get("source_requirement_version"),
        "quotation": row.quotation,
    }
    diff = {
        key: {"before": previous.get(key), "after": effective.get(key), "effective": approving}
        for key in InitiationBusinessFields.model_fields
        if previous.get(key) != effective.get(key)
    }
    if "append_attachment_file_ids" in changes:
        diff["append_attachment_file_ids"] = {
            "before": [],
            "after": changes["append_attachment_file_ids"],
            "effective": approving,
        }
    if bool(diff) != bool(payload.edit_reason):
        raise HttpError(422, "请仅在修改申请时填写修改说明")
    return task, customer, diff


def review_unified(actor, application, data, *, task_id):
    """Branch from both legacy review entry points under the application lock."""
    from ..schemas import ApplicationReview

    payload = _parse(ApplicationReview, data)
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "application_id": application.pk,
                "task_id": task_id,
                **payload.model_dump(mode="json"),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    if payload.idempotency_key:
        receipt = SubprojectCommand.objects.filter(actor=actor, key=payload.idempotency_key).first()
        if receipt:
            if receipt.action != "UNIFIED_REVIEW" or receipt.request_hash != fingerprint:
                raise HttpError(409, "幂等键已用于其他决定")
            return _application_result(_application_for_actor(actor, application.pk), actor)
    draft = deepcopy(application)
    task, customer, diff = prepare_review(actor, draft, payload, task_id=task_id, lock=True)
    approved = payload.decision == "APPROVE"
    decision = "APPROVED" if approved else "RETURNED"
    at = timezone.now()
    # A return preserves the submitter's draft and all of its FK relationships.
    row = draft if approved else application
    if "append_attachment_file_ids" in diff:
        from .requirement_attachments import bind_requirement_files

        file_ids = diff["append_attachment_file_ids"]["after"]
        bind_requirement_files(
            actor,
            row.requirement or row.source_requirement,
            file_ids,
            application=row,
            supplement=True,
        )
        # Returned proposals stay accessible as evidence without replacing the
        # submitter's previous attachments or taking effect as submitted values.
        key = "supplement_files" if approved else "review_supplement_files"
        row.details.setdefault(key, []).extend(file_ids)
    review = {
        "decision": decision,
        "reason": payload.reason,
        "reviewer_id": actor.pk,
        "round": task.round,
        "decided_at": at.isoformat(),
        "edit_reason": payload.edit_reason,
        "business_changes": {key: change for key, change in diff.items() if key != "quotation"},
        "review_snapshot": deepcopy(draft.snapshot),
        "task_id": task.pk,
    }
    row.details["last_review"] = review
    row.details.setdefault("review_history", []).append(review)
    if "quotation" in diff:
        row.details.setdefault("review_quotation_history", []).append(
            {"round": task.round, **diff["quotation"]}
        )
    approvals.record_project_review(
        application_id=row.pk,
        actor_id=actor.pk,
        decision=decision,
        reason=payload.reason,
        version=row.version,
        round=task.round,
        decided_at=at,
    )
    finished = approvals.finish_project_task(
        application_id=row.pk, actor_id=actor.pk, status=decision, at=at
    )
    if not finished or finished.pk != task.pk:
        raise HttpError(409, "待办已更新，请刷新")
    if approved:
        sync_application_customer_references(row, row.snapshot)
        _effective(actor, row, customer, at, direct=False)
    else:
        row.status = "RETURNED"
        row.version += 1
        row.save(update_fields=["details", "status", "version", "updated_at"])
    if payload.idempotency_key:
        SubprojectCommand.objects.create(
            actor=actor,
            key=payload.idempotency_key,
            application=row,
            action="UNIFIED_REVIEW",
            request_hash=fingerprint,
        )

    def changed_values(which):
        return {key: value[which] for key, value in diff.items() if key != "quotation"}

    record_business_operation(
        actor=actor,
        action="application.approved" if approved else "application.returned",
        object_type="project_initiation_request",
        object_id=row.pk,
        reason=payload.reason,
        before={"pm_id": application.responsible_pm_id, "project_fields": changed_values("before")},
        after={
            "pm_id": row.responsible_pm_id,
            "project_fields": changed_values("after"),
            "price_changed": approved and "quotation" in diff,
            "project_id": row.project_id,
            "decision": decision,
            "round": task.round,
            "edit_reason": payload.edit_reason,
            "group_decision": row.details.get("group_decision", ""),
        },
    )
    return _application_result(row, actor)
