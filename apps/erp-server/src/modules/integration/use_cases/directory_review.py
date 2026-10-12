"""Reviewable Feishu organization snapshot; ERP remains authoritative after first import."""

from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.identity_preflight import IdentityRecord, validate_snapshot
from modules.integration.feishu.oauth_client import FeishuError
from modules.integration.models import IntegrationSyncBatch
from modules.organization import services as organization_services
from modules.organization.models import FeishuDepartmentMapping, Organization


def _require_hr_admin(actor):
    from modules.iam.services import directory_sync_eligible

    if not directory_sync_eligible(actor):
        raise PermissionDenied


def _tenant_key():
    tenants = settings.FEISHU_ALLOWED_TENANT_KEYS
    if len(tenants) != 1 or not settings.FEISHU_CLIENT_ID:
        raise HttpError(409, "请先配置唯一飞书租户和应用 ID")
    return tenants[0]


def request_directory_sync(actor, *, enqueue=True):
    _require_hr_admin(actor)
    tenant_key = _tenant_key()
    mode = (
        "DIFF"
        if IntegrationSyncBatch.objects.filter(
            tenant_key=tenant_key, mode="INITIAL", status="CONFIRMED"
        ).exists()
        else "INITIAL"
    )
    batch = IntegrationSyncBatch.objects.create(
        status="PENDING", mode=mode, tenant_key=tenant_key, requested_by=actor
    )
    if enqueue:
        from modules.integration.tasks import build_directory_preview_task

        def enqueue_task():
            try:
                build_directory_preview_task.delay(batch.pk)
            except Exception:
                IntegrationSyncBatch.objects.filter(pk=batch.pk).update(
                    status="FAILED", error_code="queue_unavailable"
                )
                batch.status = "FAILED"
                batch.error_code = "queue_unavailable"

        transaction.on_commit(enqueue_task)
    return batch


def _review_rows(snapshot, tenant_key):
    departments = snapshot["departments"]
    users = snapshot["users"]
    by_external = {row["external_id"]: row for row in departments}
    if len(by_external) != len(departments):
        raise ValueError("department_duplicate")
    mappings = {
        row.external_id: row.organization
        for row in FeishuDepartmentMapping.objects.filter(tenant_key=tenant_key).select_related(
            "organization"
        )
    }
    existing_names = set(Organization.objects.values_list("organization_name", flat=True))
    department_rows = []
    for row in departments:
        external_id, name = row["external_id"], row["name"]
        mapped = mappings.get(external_id)
        parent_external_id = row["parent_external_id"]
        expected_parent = mappings.get(parent_external_id) if parent_external_id != "0" else None
        if mapped:
            classification = (
                "MAPPED"
                if mapped.organization_name == name
                and mapped.parent_id == (expected_parent.pk if expected_parent else None)
                and mapped.status == "ACTIVE"
                else "DIFF"
            )
        else:
            classification = "CONFLICT" if name in existing_names else "NEW"
        department_rows.append(
            {
                **row,
                "classification": classification,
                "organization_id": mapped.pk if mapped else None,
                "decision": "KEEP"
                if mapped
                else "REVIEW"
                if classification == "CONFLICT"
                else "CREATE",
            }
        )
    employees = [row["employee_no"] for row in users if row["employee_no"]]
    duplicates = {key for key, count in Counter(employees).items() if count > 1}
    people = {
        row.employee_no: row
        for row in Person.objects.filter(employee_no__in=employees).select_related(
            "organization", "position"
        )
    }
    active = {
        row.person_id: row
        for row in EmploymentAssignment.objects.filter(
            person__employee_no__in=employees,
            is_primary=True,
            status="ACTIVE",
            effective_to__isnull=True,
        ).select_related("position")
    }
    items = []
    for user in users:
        dept_ids = user["department_ids"]
        person = people.get(user["employee_no"])
        current = active.get(person.pk) if person else None
        if user["status"] != "ACTIVE" or (person and person.status != "ACTIVE"):
            classification = "INACTIVE"
        elif not user["employee_no"] or not user["name"] or not user["job_title"] or not dept_ids:
            classification = "MISSING"
        elif (
            user["employee_no"] in duplicates
            or len(dept_ids) != 1
            or dept_ids[0] not in by_external
        ):
            classification = "CONFLICT"
        elif current or (person and (person.organization_id or person.position_id)):
            mapped = mappings.get(dept_ids[0])
            matches = (
                mapped is not None
                and person is not None
                and person.organization_id == mapped.pk
                and person.position is not None
                and person.position.position_name == user["job_title"]
                and person.name == user["name"]
                and person.status == user["status"]
            )
            classification = "MATCH" if matches else "DIFF"
        else:
            classification = "NEW" if person is None else "UNASSIGNED"
        items.append(
            {
                **user,
                "classification": classification,
                "person_id": person.pk if person else None,
                "decision": (
                    "IMPORT"
                    if classification in {"NEW", "UNASSIGNED"}
                    else "REVIEW"
                    if classification in {"MISSING", "CONFLICT"}
                    else "SKIP"
                ),
                "chosen_department_id": None,
                "chosen_position_id": None,
                "chosen_position_name": None,
            }
        )
    return department_rows, items


def build_directory_preview(batch_id):
    batch = get_object_or_404(IntegrationSyncBatch, pk=batch_id)
    if batch.status not in {"PENDING", "FAILED"}:
        return batch
    batch.status = "RUNNING"
    batch.error_code = ""
    batch.save(update_fields=["status", "error_code", "updated_at"])
    try:
        snapshot = FeishuContactClient().organization_snapshot()
        if snapshot.get("scope", {}).get("complete") is not True:
            raise ValueError("snapshot_incomplete")
        users = snapshot["users"]
        open_ids = [row["open_id"] for row in users]
        if len(set(open_ids)) != len(open_ids) or any(
            not isinstance(value, str) or not value.strip() or len(value) > 128
            for value in open_ids
        ):
            raise ValueError("identity_duplicate")
        unique_employees = {}
        for row in users:
            if row["employee_no"]:
                unique_employees.setdefault(row["employee_no"], row["open_id"])
        validate_snapshot(
            app_id=settings.FEISHU_CLIENT_ID,
            tenant_key=batch.tenant_key,
            records=[
                IdentityRecord(batch.tenant_key, open_id, employee_no)
                for employee_no, open_id in unique_employees.items()
            ],
            complete=True,
        )
        departments, items = _review_rows(snapshot, batch.tenant_key)
        summary = dict(Counter(row["classification"].lower() for row in items))
        batch.details = {
            "scope": snapshot["scope"],
            "departments": departments,
            "items": items,
            "summary": summary,
        }
        batch.status = "PREVIEW"
        batch.save(update_fields=["details", "status", "updated_at"])
        return batch
    except Exception as exc:
        batch.status = "FAILED"
        batch.error_code = (
            str(exc) if isinstance(exc, (FeishuError, ValueError)) else "snapshot_failed"
        )
        batch.save(update_fields=["status", "error_code", "updated_at"])
        raise


def _batch_result(batch):
    return {
        "id": batch.pk,
        "status": batch.status,
        "mode": batch.mode,
        "tenant_key": batch.tenant_key,
        "requested_by_id": batch.requested_by_id,
        "confirmed_by_id": batch.confirmed_by_id,
        "confirmed_at": batch.confirmed_at,
        "error_code": batch.error_code,
        "created_at": batch.created_at,
        "scope": batch.details.get("scope", {}),
        "summary": batch.details.get("summary", {}),
        "account_sync": batch.details.get("account_sync"),
        "departments": batch.details.get("departments", []),
        "items": batch.details.get("items", []),
    }


@transaction.atomic
def confirm_directory_accounts(actor, batch_id):
    """Bind complete Feishu snapshot identities to unique ERP employee numbers."""
    from modules.iam import services as iam_services

    organization_services.lock_structure_mutation()
    _require_hr_admin(actor)
    batch = get_object_or_404(
        IntegrationSyncBatch.objects.select_for_update(), pk=batch_id, tenant_key=_tenant_key()
    )
    if batch.details.get("account_sync"):
        return batch
    if (
        batch.status != "PREVIEW"
        or batch.mode != "DIFF"
        or batch.details.get("scope", {}).get("complete") is not True
    ):
        raise HttpError(409, "请先确认首次导入并读取最新飞书差异快照")
    if batch.created_at < timezone.now() - timedelta(hours=24):
        raise HttpError(409, "通讯录快照已过期，请重新读取")
    if IntegrationSyncBatch.objects.filter(tenant_key=batch.tenant_key, id__gt=batch.pk).exists():
        raise HttpError(409, "请使用最新通讯录批次")
    items = batch.details.get("items", [])
    if not items:
        raise HttpError(409, "通讯录快照没有人员")
    eligible = [
        item
        for item in items
        if item.get("classification") in {"MATCH", "DIFF", "NEW", "UNASSIGNED"}
        and (
            item.get("classification") not in {"NEW", "UNASSIGNED"}
            or item.get("decision") == "IMPORT"
        )
    ]
    # 账号确认只绑定已有主档，不隐式建人员、猜职位或调整任职。
    result = iam_services.sync_directory_accounts(
        actor,
        tenant_key=batch.tenant_key,
        app_id=settings.FEISHU_CLIENT_ID,
        records=eligible,
    )
    result["people_imported"] = 0
    result["assignment_pending"] = 0
    result["review_required"] = len(items) - len(eligible)
    details = batch.details
    details["account_sync"] = {**result, "at": timezone.now().isoformat(), "actor_id": actor.pk}
    batch.details = details
    batch.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="directory_accounts.synced",
        object_type="directory_account_sync",
        object_id=batch.pk,
        after={
            key: value
            for key, value in result.items()
            if key
            in {
                "ready",
                "accounts_created",
                "identities_bound",
                "people_linked",
                "people_imported",
                "assignment_pending",
                "review_required",
                "conflict",
                "person_missing",
                "disabled",
                "skipped_inactive_or_missing",
            }
        },
    )
    return batch


def directory_batch(actor, batch_id):
    _require_hr_admin(actor)
    return _batch_result(
        get_object_or_404(IntegrationSyncBatch, pk=batch_id, tenant_key=_tenant_key())
    )


def recent_directory_batches(actor):
    _require_hr_admin(actor)
    return [
        _batch_result(row)
        for row in IntegrationSyncBatch.objects.filter(tenant_key=_tenant_key()).order_by("-id")[
            :20
        ]
    ]


@transaction.atomic
def resolve_directory_item(
    actor, batch_id, open_id, *, action, department_id=None, position_id=None, position_name=None
):
    _require_hr_admin(actor)
    batch = get_object_or_404(
        IntegrationSyncBatch.objects.select_for_update(), pk=batch_id, tenant_key=_tenant_key()
    )
    if batch.status != "PREVIEW" or batch.mode != "INITIAL":
        raise HttpError(409, "当前批次不可调整")
    if action not in {"IMPORT", "SKIP"}:
        raise HttpError(422, "处理方式无效")
    details = batch.details
    items = details.get("items", [])
    item = next((row for row in items if row["open_id"] == open_id), None)
    if item is None:
        raise HttpError(404, "人员不在快照中")
    if action == "IMPORT":
        if item["status"] != "ACTIVE":
            raise HttpError(422, "飞书离职或停用人员不可导入当前任职")
        selected_department = department_id or (
            item["department_ids"][0] if len(item["department_ids"]) == 1 else None
        )
        if (
            not item["employee_no"]
            or not item["name"]
            or selected_department
            not in {row["external_id"] for row in details.get("departments", [])}
            or not (position_id or position_name or item["job_title"])
        ):
            raise HttpError(422, "请先确认员工编号、部门和职位")
        item["chosen_department_id"] = selected_department
        item["chosen_position_id"] = position_id
        item["chosen_position_name"] = position_name.strip() if position_name else None
    item["decision"] = action
    batch.details = details
    batch.save(update_fields=["details", "updated_at"])
    return _batch_result(batch)


@transaction.atomic
def resolve_directory_department(actor, batch_id, external_id, *, action, organization_id=None):
    _require_hr_admin(actor)
    batch = get_object_or_404(
        IntegrationSyncBatch.objects.select_for_update(), pk=batch_id, tenant_key=_tenant_key()
    )
    if batch.status != "PREVIEW" or batch.mode != "INITIAL":
        raise HttpError(409, "当前批次不可调整")
    if action not in {"CREATE", "USE"}:
        raise HttpError(422, "处理方式无效")
    details = batch.details
    department = next(
        (row for row in details.get("departments", []) if row["external_id"] == external_id), None
    )
    if department is None:
        raise HttpError(404, "部门不在快照中")
    if action == "USE":
        organization = get_object_or_404(Organization, pk=organization_id)
        if organization.status != "ACTIVE":
            raise HttpError(422, "只能映射启用部门")
        department["organization_id"] = organization.pk
    else:
        department["organization_id"] = None
    department["decision"] = action
    batch.details = details
    batch.save(update_fields=["details", "updated_at"])
    return _batch_result(batch)


@transaction.atomic
def confirm_directory_batch(actor, batch_id):
    """旧 JSON 批次只读；结构化映射与确认服务完成前禁止写入主数据。"""
    _require_hr_admin(actor)
    get_object_or_404(IntegrationSyncBatch, pk=batch_id, tenant_key=_tenant_key())
    raise HttpError(503, "通讯录导入确认升级中，请勿使用旧批次写入人员或任职")
