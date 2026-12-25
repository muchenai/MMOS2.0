"""授权范围先于查询、计数和分页；不返回原始快照或旧 JSON 证据。"""

from collections import defaultdict
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Exists, F, OuterRef, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.hr.models import Person
from modules.organization.models import Organization, Position

from ..dto.directory_review import SyncBatchQuery, SyncQuery
from ..models import IntegrationSyncBatch, IntegrationSyncItem
from ..types import PREVIEW_ERROR_CODES
from .sync_access import full_scope, object_scope, structured_batches, sync_context


def _entity_scope(context, kind):
    sync = object_scope(context, "integration.view_sync")
    if kind == "PERSON":
        domain = object_scope(context, "hr.view_people")
        ids = Person.objects.filter(sync.people_filter(), domain.people_filter())
        allowed = Q(
            person_id__in=ids.values("pk"), person__company_id=F("batch__config__company_id")
        )
        return allowed, full_scope(sync) and full_scope(domain)
    if kind == "DEPARTMENT":
        domain = object_scope(context, "organization.view_departments")
        ids = Organization.objects.filter(
            sync.departments_filter(), domain.departments_filter(), organization_type="DEPARTMENT"
        )
        allowed = Q(
            organization_id__in=ids.values("pk"),
            organization__company_id=F("batch__config__company_id"),
        )
        return allowed, full_scope(sync) and full_scope(domain)
    unrestricted = full_scope(sync) and context["scopes"]["organization.view_positions"] == "all"
    return (
        Q(position__company_id=F("batch__config__company_id")) if unrestricted else Q(pk__in=[])
    ), unrestricted


def visible_items(context):
    condition = Q(pk__in=[])
    for kind, target in [
        ("PERSON", "person"),
        ("DEPARTMENT", "organization"),
        ("POSITION", "position"),
    ]:
        allowed, full = _entity_scope(context, kind)
        if full:
            allowed |= Q(**{f"{target}__isnull": True})
        condition |= Q(entity_kind=kind) & allowed
    return IntegrationSyncItem.objects.filter(condition, batch__in=structured_batches())


def _full(context):
    return all(_entity_scope(context, kind)[1] for kind in ("PERSON", "DEPARTMENT", "POSITION"))


def visible_batches(context):
    items = visible_items(context).filter(batch_id=OuterRef("pk"))
    rows = structured_batches()
    if not _full(context):
        rows = rows.filter(Exists(items))
    else:
        # 旧记录无法按 JSON 解析对象范围；仅全量交集可以看安全元数据。
        rows = IntegrationSyncBatch.objects.filter(
            Q(pk__in=rows.values("pk"))
            | (
                Q(schema_version=1, tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS)
                & (Q(app_id__isnull=True) | Q(app_id="") | Q(app_id=settings.FEISHU_CLIENT_ID))
            )
        )
    return rows


def _result(batch, summary, context):
    return dict(
        id=batch.pk,
        status=batch.status,
        mode=batch.mode,
        tenant_key=batch.tenant_key,
        requested_by_id=batch.requested_by_id,
        confirmed_by_id=batch.confirmed_by_id,
        confirmed_at=batch.confirmed_at,
        error_code=batch.error_code if batch.error_code in PREVIEW_ERROR_CODES else "",
        created_at=batch.created_at,
        scope={},
        summary=dict(summary),
        account_sync=None,
        departments=[],
        items=[],
        schema_version=batch.schema_version,
        config_id=batch.config_id,
        direction=batch.direction,
        version=batch.version,
        read_only=True,
        restricted=not _full(context),
        config_version=batch.config_version,
        preview_digest=batch.preview_digest if _full(context) else "",
    )


def recent_directory_batches(
    actor, *, limit=20, offset=0, q="", status=None, created_from=None, created_to=None
):
    data = validated(
        SyncBatchQuery,
        dict(
            limit=limit,
            offset=offset,
            q=q,
            status=status,
            created_from=created_from,
            created_to=created_to,
        ),
    )
    if data["created_from"] and data["created_to"] and data["created_from"] > data["created_to"]:
        raise HttpError(422, "同步开始日期不能晚于结束日期")
    context = sync_context(actor)
    rows = visible_batches(context)
    if data["status"]:
        rows = rows.filter(status=data["status"])
    if data["created_from"]:
        rows = rows.filter(
            created_at__gte=datetime.combine(
                data["created_from"], time.min, ZoneInfo("Asia/Shanghai")
            )
        )
    if data["created_to"]:
        rows = rows.filter(
            created_at__lte=datetime.combine(
                data["created_to"], time.max, ZoneInfo("Asia/Shanghai")
            )
        )
    if data["q"]:
        matches = _search(visible_items(context), data["q"])
        rows = rows.filter(pk__in=matches.values("batch_id"))
    batches = list(rows.order_by("-id")[data["offset"] : data["offset"] + data["limit"]])
    counts = defaultdict(dict)
    for count in (
        visible_items(context)
        .filter(batch__in=batches)
        .values("batch_id", "status")
        .annotate(total=Count("pk"))
    ):
        counts[count["batch_id"]][count["status"]] = count["total"]
    return [_result(batch, counts[batch.pk], context) for batch in batches]


def directory_batch(actor, batch_id):
    context = sync_context(actor)
    batch = get_object_or_404(visible_batches(context), pk=batch_id)
    counts = {
        r["status"]: r["total"]
        for r in visible_items(context)
        .filter(batch=batch)
        .values("status")
        .annotate(total=Count("pk"))
    }
    return _result(batch, counts, context)


def _search(rows, q):
    return rows.filter(
        Q(item_key__icontains=q)
        | Q(external_id__icontains=q)
        | Q(person__employee_no__icontains=q)
        | Q(person__name__icontains=q)
        | Q(organization__organization_name__icontains=q)
        | Q(position__position_name__icontains=q)
    )


def directory_items(actor, batch_id, **query):
    data = validated(SyncQuery, query)
    context = sync_context(actor)
    batch = get_object_or_404(visible_batches(context), pk=batch_id)
    rows = visible_items(context).filter(batch=batch)
    if data["q"]:
        rows = _search(rows, data["q"])
    for key in ("status", "entity_kind"):
        if data[key] is not None:
            rows = rows.filter(**{key: data[key]})
    total = rows.count()
    selected = list(
        rows.select_related("person", "organization", "position").order_by("id")[
            data["offset"] : data["offset"] + data["limit"]
        ]
    )
    expose = _full(context)
    org_names, pos_names = (
        _display_names(selected, batch.config.company_id)
        if expose and batch.config_id
        else ({}, {})
    )
    return dict(
        total=total,
        items=[
            _item_result(
                row,
                expose_proposed=expose,
                org_names=org_names,
                pos_names=pos_names,
            )
            for row in selected
        ],
    )


def _display_names(rows, company_id):
    org_ids = set()
    pos_ids = set()
    for row in rows:
        snapshots = (
            (row.before_snapshot, row.after_snapshot)
            if row.classification != "CONFLICT"
            else (row.before_snapshot,)
        )
        for snapshot in snapshots:
            if not isinstance(snapshot, dict):
                continue
            for key in ("department_id", "parent_id"):
                val = snapshot.get(key)
                if type(val) is int and val > 0:
                    org_ids.add(val)
            pos_val = snapshot.get("position_id")
            if type(pos_val) is int and pos_val > 0:
                pos_ids.add(pos_val)
    org_names = (
        dict(
            Organization.objects.filter(pk__in=org_ids)
            .filter(Q(pk=company_id) | Q(company_id=company_id))
            .values_list("pk", "organization_name")
        )
        if org_ids
        else {}
    )
    pos_names = (
        dict(
            Position.objects.filter(pk__in=pos_ids, company_id=company_id).values_list(
                "pk", "position_name"
            )
        )
        if pos_ids
        else {}
    )
    return org_names, pos_names


def _display_values(values, *, org_names, pos_names):
    if values is None:
        return None
    return dict(
        department_name=org_names.get(values["department_id"]) if values["department_id"] else None,
        position_name=pos_names.get(values["position_id"]) if values["position_id"] else None,
        parent_name=org_names.get(values["parent_id"]) if values["parent_id"] else None,
    )


def _values(snapshot, *, targets=True):
    # 显式字段级只读投影，不返回身份标识、联系方式或任意 JSON；局部审阅不暴露候选。
    result = dict.fromkeys(("name", "employee_no", "department_id", "position_id", "parent_id"))
    for key in ("name", "employee_no"):
        value = snapshot.get(key)
        if isinstance(value, str) and len(value) <= 128:
            result[key] = value
    if targets:
        for key in ("department_id", "position_id", "parent_id"):
            value = snapshot.get(key)
            if type(value) is int and value > 0:
                result[key] = value
    return result


def _item_result(row, *, expose_proposed=False, org_names=None, pos_names=None):
    target = {"PERSON": row.person, "DEPARTMENT": row.organization, "POSITION": row.position}[
        row.entity_kind
    ]
    name = (
        None
        if target is None
        else getattr(
            target,
            "name",
            getattr(target, "organization_name", getattr(target, "position_name", None)),
        )
    )
    before_values = _values(row.before_snapshot) if expose_proposed else None
    proposed_values = (
        _values(row.after_snapshot, targets=row.classification != "CONFLICT")
        if expose_proposed
        else None
    )
    if expose_proposed and (org_names is None or pos_names is None):
        company_id = row.batch.config.company_id if row.batch_id and row.batch.config_id else None
        org_names, pos_names = _display_names([row], company_id) if company_id else ({}, {})
    return dict(
        id=row.pk,
        batch_id=row.batch_id,
        entity_kind=row.entity_kind,
        item_key=row.item_key,
        target_id=target.pk if target is not None else None,
        target_name=name,
        employee_no=row.person.employee_no if row.person_id else None,
        external_id=row.external_id,
        action=row.action,
        status=row.status,
        version=row.version,
        expected_version=row.expected_version,
        attempt_count=row.attempt_count,
        error_code=row.error_code if row.error_code in PREVIEW_ERROR_CODES else "",
        created_at=row.created_at,
        updated_at=row.updated_at,
        classification=row.classification,
        decision=row.decision,
        decided_by_id=row.decided_by_id,
        decided_at=row.decided_at,
        before_values=before_values,
        proposed_values=proposed_values,
        before_display=(
            _display_values(before_values, org_names=org_names, pos_names=pos_names)
            if expose_proposed
            else None
        ),
        proposed_display=(
            _display_values(proposed_values, org_names=org_names, pos_names=pos_names)
            if expose_proposed
            else None
        ),
    )
