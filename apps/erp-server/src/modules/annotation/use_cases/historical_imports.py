"""Signed, actor-bound previews and atomic historical project intake."""

import hashlib
import json
import re
import unicodedata
from collections import Counter

from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink
from modules.organization.services import lock_structure_mutation

from ..historical_import_schemas import (
    HistoricalProjectImportConfirmInput,
    HistoricalProjectImportMetadata,
    HistoricalProjectImportPreviewInput,
)
from ..models import (
    Customer,
    HistoricalProjectImportBatch,
    Project,
    ProjectOrigin,
    ProjectStatusHistory,
)
from ..project_names import NAME_WHITESPACE, project_name_key
from ..project_status import ProjectStatus
from .pmo_initiation import pmo_initiation_allowed, require_pmo_initiator, selected_pm
from .project_read_authorization import ProjectReadAuthorization

SALT = "annotation.historical-project-import.v1"
MAX_AGE = 15 * 60
CONFLICT = "导入数据或资格已变化，请重新预检"


def historical_project_import_capabilities(actor):
    authority = ProjectReadAuthorization(actor)
    maintenance = "edit_project_basics" if authority.granular else "change_project"
    return {
        "allowed": bool(
            pmo_initiation_allowed(actor, authorization=authority)
            and authority.scopes.get("annotation.view_project") == "all"
            and authority.scopes.get("annotation." + maintenance) == "all"
        )
    }


def require_importer(actor):
    require_pmo_initiator(actor)
    if not historical_project_import_capabilities(actor)["allowed"]:
        raise PermissionDenied


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def customer_fact(customer):
    return {
        "id": customer.pk,
        "code": customer.customer_code,
        "name": customer.customer_name,
        "status": customer.status,
    }


def pm_fact(person):
    link = UserPersonLink.objects.select_related("user").get(person=person)
    return {
        "id": person.pk,
        "name": person.name,
        "employee_no": person.employee_no,
        "user_id": link.user_id,
        "auth_version": link.user.auth_version,
    }


def inspect_rows(data):
    """Run in a transaction: lock customer then PM rows in ascending identity order."""
    customer = Customer.objects.select_for_update().filter(pk=data["customer_id"]).first()
    customer_valid = customer is not None and customer.status == "ACTIVE"
    rows = [
        {**row, "project_name": row["project_name"].strip(NAME_WHITESPACE)} for row in data["rows"]
    ]
    code_counts = Counter(row["project_code"] for row in rows)
    # PostgreSQL computes both input and stored keys with the same frozen trim/lower
    # semantics as the unique constraint; the work stays bounded for all 500 rows.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT lower(btrim(input_name, %s)) FROM unnest(%s::text[]) AS supplied(input_name)",
            [NAME_WHITESPACE, [row["project_name"] for row in rows]],
        )
        name_keys = [value[0] for value in cursor.fetchall()]
    name_counts = Counter(name_keys)
    occupied_codes = set(
        Project.objects.filter(project_code__in=code_counts).values_list("project_code", flat=True)
    )
    occupied_names = set(
        Project.objects.annotate(name_key=project_name_key("project_name"))
        .filter(name_key__in=name_keys)
        .values_list("name_key", flat=True)
    )
    pms, facts = {}, {}
    for person_id in sorted({row["pm_id"] for row in rows if row["pm_id"] is not None}):
        try:
            person = selected_pm(person_id)
            pms[person_id] = person
            facts[str(person_id)] = pm_fact(person)
        except (Http404, HttpError, PermissionDenied):
            pms[person_id] = None
    output = []
    for row, name_key in zip(rows, name_keys, strict=True):
        issues = []
        if not customer_valid:
            issues.append("客户不存在或已失效")
        if row["hold_reason"]:
            issues.append("来源暂缓：" + row["hold_reason"])
        code, name = row["project_code"], row["project_name"]
        if (
            not code
            or code != code.strip()
            or code.startswith(("=", "+", "-", "@", "#"))
            or re.match(r"[A-Za-z_][A-Za-z0-9_.]*\s*\(", code)
            or any(unicodedata.category(char).startswith("C") for char in code)
        ):
            issues.append("项目编号为空、公式或错误值")
        if code_counts[code] > 1:
            issues.append("批内项目编号重复")
        if code in occupied_codes:
            issues.append("项目编号已存在")
        if name_counts[name_key] > 1:
            issues.append("批内项目名称重复")
        if not name:
            issues.append("项目名称不能为空")
        if name_key in occupied_names:
            issues.append("项目名称已存在，请使用其他名称")
        person = pms.get(row["pm_id"])
        if person is None:
            issues.append("请选择具有有效访问和本人项目查看资格的项目经理")
        if row["source_url"]:
            try:
                URLValidator(schemes=["https"])(row["source_url"])
            except ValidationError:
                issues.append("来源链接须为有效的HTTPS地址")
        output.append(
            {
                **row,
                "pm_label": f"{person.name} · {person.employee_no}" if person else "",
                "issues": issues,
            }
        )
    selected = [row for row in rows if row["selected"]]
    selected_pms = {str(row["pm_id"]) for row in selected}
    snapshot = {
        "customer": customer_fact(customer) if customer else None,
        "pms": {key: value for key, value in facts.items() if key in selected_pms},
        "rows": selected,
    }
    return output, snapshot


@transaction.atomic
def historical_project_import_preview(actor, data):
    require_importer(actor)
    data = validated(HistoricalProjectImportPreviewInput, data)
    rows, snapshot = inspect_rows(data)
    selected = [row for row in rows if row["selected"]]
    token = None
    if selected and all(not row["issues"] for row in selected):
        token = signing.dumps({"actor_id": actor.pk, **snapshot}, salt=SALT, compress=True)
    return {
        "rows": rows,
        "ready_count": sum(not row["issues"] for row in rows),
        "blocked_count": sum(bool(row["issues"]) for row in rows),
        "selected_count": len(selected),
        "confirmation_token": token,
    }


@transaction.atomic
def historical_project_import_confirm(actor, data):
    lock_structure_mutation()
    require_importer(actor)
    data = validated(HistoricalProjectImportConfirmInput, data)
    try:
        snapshot = signing.loads(data["confirmation_token"], salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:
        raise HttpError(409, "预检凭证失效，请重新预检") from None
    if snapshot["actor_id"] != actor.pk:
        raise HttpError(409, "预检凭证不属于当前用户")
    # Revalidate even already-signed previews, including tokens issued before an
    # input-validation upgrade, before encoding fingerprints or binding SQL text.
    preview_data = validated(
        HistoricalProjectImportPreviewInput,
        {"customer_id": snapshot["customer"]["id"], "rows": snapshot["rows"]},
    )
    fingerprint = digest(snapshot)
    lock_key = int.from_bytes(
        hashlib.sha256(f"historical-import:{actor.pk}:{data['idempotency_key']}".encode()).digest()[
            :8
        ],
        signed=True,
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
    previous = (
        HistoricalProjectImportBatch.objects.select_for_update()
        .filter(actor=actor, idempotency_key=data["idempotency_key"])
        .first()
    )
    if previous:
        if previous.fingerprint != fingerprint:
            raise HttpError(409, "幂等键已用于不同导入内容")
        # Full read and maintenance authority was rechecked before returning IDs.
        return {**previous.result, "replayed": True}
    rows, current = inspect_rows(preview_data)
    if any(row["issues"] for row in rows) or {"actor_id": actor.pk, **current} != snapshot:
        raise HttpError(409, CONFLICT)
    batch = HistoricalProjectImportBatch.objects.create(
        actor=actor, idempotency_key=data["idempotency_key"], fingerprint=fingerprint
    )
    items = []
    try:
        # Savepoint keeps the outer transaction usable while translating only uniqueness races.
        with transaction.atomic():
            for row in snapshot["rows"]:
                metadata = validated(
                    HistoricalProjectImportMetadata,
                    {
                        "batch_id": batch.pk,
                        "row_key": row["row_key"],
                        "source_url": row["source_url"],
                        "source_label": row["source_label"],
                        "original_project_code": row["project_code"],
                    },
                )
                project = Project.objects.create(
                    project_code=row["project_code"],
                    project_name=row["project_name"],
                    project_type="ORDINARY",
                    customer_id=snapshot["customer"]["id"],
                    pm_id=row["pm_id"],
                    status=ProjectStatus.OPERATING,
                    project_origin=ProjectOrigin.HISTORICAL_IMPORT,
                    historical_import_metadata=metadata,
                    is_legacy=False,
                    commercial_workflow_version=2,
                )
                from ..services import ensure_project_signing

                ensure_project_signing(project)
                ProjectStatusHistory.objects.create(
                    project=project,
                    from_status="",
                    to_status=ProjectStatus.OPERATING,
                    changed_by_id=actor.pk,
                    reason="历史项目导入；前序历史资料未提供",
                )
                record_business_operation(
                    actor=actor,
                    action="project.historical_imported",
                    object_type="project",
                    object_id=project.pk,
                    after={
                        "project_code": project.project_code,
                        "project_name": project.project_name,
                        "customer_id": project.customer_id,
                        "pm_id": project.pm_id,
                        "status": project.status,
                        "project_origin": project.project_origin,
                        "historical_import_metadata": metadata,
                    },
                )
                items.append(
                    {
                        "row_key": row["row_key"],
                        "project_id": project.pk,
                        "project_code": project.project_code,
                    }
                )
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "")
        if constraint in {"project_name_normalized_uq", "project_project_code_key"}:
            raise HttpError(409, CONFLICT) from None
        raise
    batch.result = {"created_count": len(items), "items": items}
    batch.save(update_fields=["result"])
    record_business_operation(
        actor=actor,
        action="historical_project_import.confirmed",
        object_type="historical_project_import_batch",
        object_id=batch.pk,
        after={"created_count": len(items), "fingerprint": fingerprint},
    )
    return {**batch.result, "replayed": False}
