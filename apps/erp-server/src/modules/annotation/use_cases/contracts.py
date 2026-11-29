"""Internal projection writer and permission-scoped read-only contract queries."""

import builtins
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, F, Q
from django.db.models.fields.json import KT
from django.db.models.functions import Length, Trim
from django.utils import timezone

from modules.iam.services import finance_field_access, require_finance_workspace
from modules.integration.models import ContractSource
from modules.integration.services import (
    CONTRACT_FIELDS,
    authorize_contract,
    contract_field_status,
    filter_contract_fields,
    validate_contract_mapping,
)

from ..models import ContractReadRecord
from .contract_projection import project_contract

_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,256}\Z", re.ASCII)
_DATE_FIELDS = {
    "signing_date": "签订日期",
    "start_date": "合同开始日期",
    "end_date": "合同到期日期",
    "procurement_date": "采购发生月份",
}
_TEXT_FIELDS = {
    "number": "合同编号",
    "name": "合同名称",
    "contract_type": "合同类型",
    "status": "合同状态",
    "party_a": "甲方名称",
    "party_b": "乙方名称",
}


def _calendar(value):
    if value is None:
        return None
    if len(value) == 10:
        return date.fromisoformat(value)
    return (
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        .astimezone(ZoneInfo("Asia/Shanghai"))
        .date()
    )


def _timestamp(value):
    if value is None or len(value) == 10:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@transaction.atomic
def apply_contract_source_row(source_id, source_record_id, generation, values, field_status):
    """Validate every writer input, serialize by source, reject stale/conflicting writes."""
    if not isinstance(source_record_id, str) or not _IDENTIFIER.fullmatch(source_record_id):
        raise ValueError("contract_row_invalid")
    if type(generation) is not int or generation < 1 or type(values) is not dict:
        raise ValueError("contract_row_invalid")
    source = (
        ContractSource.objects.select_for_update()
        .select_related("company")
        .filter(pk=source_id)
        .first()
    )
    if (
        source is None
        or source.deleted_at is not None
        or source.company.organization_type != "COMPANY"
    ):
        raise ValueError("contract_source_invalid")
    mapping = validate_contract_mapping(source.field_mapping)
    if (
        not mapping
        or any(
            not _IDENTIFIER.fullmatch(value)
            for value in (
                source.tenant_key,
                source.app_id,
                source.base_id,
                source.table_id,
                source.view_id,
            )
        )
        or re.fullmatch(r"[0-9a-f]{64}", source.schema_digest) is None
        or source.app_profile != "finance"
        or source.timezone != "Asia/Shanghai"
        or generation != source.generation
        or field_status != contract_field_status(mapping)
        or set(values) - set(mapping)
    ):
        raise ValueError("contract_source_invalid")
    normalized = filter_contract_fields({mapping[k]: v for k, v in values.items()}, mapping)
    if normalized != values:
        raise ValueError("contract_row_invalid")
    snapshot = {key: normalized.get(key) for key in CONTRACT_FIELDS}
    row = (
        ContractReadRecord.objects.select_for_update()
        .filter(source=source, source_record_id=source_record_id)
        .first()
    )
    if row and (row.company_id != source.company_id or row.generation > generation):
        raise ValueError("contract_source_invalid")
    if row and row.generation == generation:
        if row.snapshot != snapshot or row.field_status != field_status:
            raise ValueError("contract_generation_conflict")
        from modules.integration.services import prepare_contract_attachments

        prepare_contract_attachments(row.pk)
        return row
    now = timezone.now()
    if row is None:
        row = ContractReadRecord(
            company_id=source.company_id, source=source, source_record_id=source_record_id
        )
    else:
        row.version += 1
    row.generation = generation
    row.mapping_version = source.mapping_version
    row.snapshot = snapshot
    row.field_status = field_status
    for attr, key in _TEXT_FIELDS.items():
        setattr(row, attr, (normalized.get(key) or "")[:512])
    for attr, key in _DATE_FIELDS.items():
        setattr(row, attr, _calendar(normalized.get(key)))
    people = normalized.get("负责人") or []
    row.owner = (people[0].get("name", "") if people else "")[:512]
    row.amount = normalized.get("合同总金额")
    row.source_created_at = _timestamp(normalized.get("创建时间"))
    row.source_updated_at = _timestamp(normalized.get("最后更新时间"))
    row.last_seen_at = row.last_success_at = now
    row.missing_from_scan = False
    row.save()
    from modules.integration.services import prepare_contract_attachments

    prepare_contract_attachments(row.pk)
    return row


def _rows(actor):
    _, company_id = authorize_contract(actor, "annotation.view_contracts")
    rows = ContractReadRecord.objects.filter(
        company__organization_type="COMPANY", source__company_id=F("company_id")
    )
    return rows if company_id is None else rows.filter(company_id=company_id)


def _safe_value(value):
    if isinstance(value, str) and value[:8].lower().startswith(("http://", "https://")):
        parts = urlsplit(value)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    if isinstance(value, list):
        return [_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _safe_value(item) for key, item in value.items()}
    return value


def _result(row, *, detail=False):
    result = dict(
        id=row.pk,
        company_id=row.company_id,
        number=row.snapshot.get("合同编号"),
        name=row.snapshot.get("合同名称"),
        contract_type=row.snapshot.get("合同类型"),
        status=row.snapshot.get("合同状态"),
        party_a=row.snapshot.get("甲方名称"),
        party_b=row.snapshot.get("乙方名称"),
        owner=row.snapshot.get("负责人"),
        amount=row.snapshot.get("合同总金额"),
        signing_date=row.signing_date,
        start_date=row.start_date,
        end_date=row.end_date,
        source_updated_at=row.source_updated_at,
        last_success_at=row.last_success_at,
        missing_from_scan=row.missing_from_scan,
    )
    if detail:
        values = dict(row.snapshot)
        for key in (
            "申请编号",
            "合同附件（超链接）",
            "双签合同附件",
            "合同扫描件",
            "合同扫描件附件",
        ):
            values[key] = _safe_value(values[key])
        for key in ("合同扫描件", "合同扫描件附件"):
            if values[key] is not None:
                values[key] = [
                    {
                        name: value
                        for name, value in item.items()
                        if name in {"name", "mime", "size"}
                    }
                    for item in values[key]
                ]
        verified = (row.source.base_id, row.source.table_id, row.source.view_id) == (
            "GaUpbLz8hafuY5s71boc2u3XnZg",
            "tblqjsAQLyMg0oaC",
            "vewQdMYTvy",
        )
        entry = (
            (
                "https://zx6w57w0j34.feishu.cn/wiki/OionweTE9iW7pBkxwj5cAIPinIe"
                "?table=tblqjsAQLyMg0oaC&view=vewQdMYTvy"
            )
            if verified
            else None
        )
        result.update(values=values, field_status=row.field_status, source_entry_url=entry)
    return result


def list_contracts(actor, *, search="", type="", status="", offset=0, limit=50):
    if (
        not all(isinstance(v, str) and len(v) <= 1024 for v in (search, type, status))
        or builtins.type(offset) is not int
        or builtins.type(limit) is not int
        or offset < 0
        or not 1 <= limit <= 100
    ):
        raise ValueError("contract_query_invalid")
    rows = _rows(actor)
    context = require_finance_workspace(actor)
    access = finance_field_access(actor, "contract", context=context)
    if any(
        value and access[key]["read"] != "full"
        for value, key in ((type, "contract_type"), (status, "status"))
    ):
        raise PermissionDenied
    if search:
        query = Q(pk__in=[])
        for key, slot in (("number", "合同编号"), ("name", "合同名称")):
            if access[key]["read"] == "full":
                query |= Q(**{f"snapshot__{slot}__icontains": search})
        rows = rows.filter(query)
    if type:
        rows = rows.filter(snapshot__合同类型=type)
    if status:
        rows = rows.filter(snapshot__合同状态=status)
    rows = rows.order_by("pk")
    return dict(
        items=[project_contract(_result(row), access) for row in rows[offset : offset + limit]],
        field_access=access,
        count=rows.count(),
        offset=offset,
        limit=limit,
    )


EXPIRING_DAYS = 90


def contract_summary(actor):
    """Counts by the contract dates; 合同状态 is free source text and is not interpreted."""
    rows = _rows(actor)
    context = require_finance_workspace(actor)
    access = finance_field_access(actor, "contract", context=context)
    today = timezone.localdate()
    # A record missing from the latest scan is no longer confirmed by its source.
    counts = rows.filter(missing_from_scan=False, end_date__gte=today).aggregate(
        active=Count("pk", filter=Q(start_date__lte=today)),
        expiring=Count("pk", filter=Q(end_date__lte=today + timedelta(days=EXPIRING_DAYS))),
    )

    def readable(*keys):
        return all(access[key]["read"] == "full" for key in keys)

    return {
        "active_count": counts["active"] if readable("start_date", "end_date") else None,
        "expiring_count": counts["expiring"] if readable("end_date") else None,
        "expiring_days": EXPIRING_DAYS,
        "as_of": today,
    }


_FILTER_SLOTS = {"contract_type": "合同类型", "status": "合同状态"}


def contract_filter_options(actor, kind, *, search="", offset=0, limit=50):
    """Distinct values the ledger filter accepts, within the actor's visible contracts."""
    if (
        kind not in _FILTER_SLOTS
        or not isinstance(search, str)
        or len(search) > 1024
        or builtins.type(offset) is not int
        or builtins.type(limit) is not int
        or offset < 0
        or not 1 <= limit <= 100
    ):
        raise ValueError("contract_query_invalid")
    rows = _rows(actor)
    context = require_finance_workspace(actor)
    access = finance_field_access(actor, "contract", context=context)
    if access[kind]["read"] != "full":
        raise PermissionDenied
    # Read the snapshot, not the indexed column: the list filter matches the snapshot
    # exactly, while the column keeps only the first 512 characters.
    values = (
        rows.annotate(
            option=KT(f"snapshot__{_FILTER_SLOTS[kind]}"),
            option_length=Length("option"),
            option_trimmed=Trim("option"),
        )
        .filter(option__isnull=False, option_length__lte=1024)
        .exclude(option_trimmed="")
    )
    term = search.strip()
    if term:
        values = values.filter(option__icontains=term)
    choices = values.order_by().values_list("option", flat=True).distinct().order_by("option")
    return {
        "count": choices.count(),
        "items": [{"value": value, "label": value} for value in choices[offset : offset + limit]],
    }


def get_contract(actor, contract_id):
    row = _rows(actor).filter(pk=contract_id).first()
    if row is None:
        raise PermissionDenied
    from modules.integration.services import contract_attachment_metadata

    access = finance_field_access(actor, "contract")
    result = project_contract(_result(row, detail=True), access)
    result["attachments"] = contract_attachment_metadata(actor, contract_id)
    return result


def authorize_contract_attachment(actor, contract_id):
    row = _rows(actor).select_related("source").filter(pk=contract_id).first()
    if row is None:
        raise PermissionDenied
    return {
        "source_id": row.source_id,
        "source_record_id": row.source_record_id,
        "company_id": row.company_id,
        "source_identity": {
            key: getattr(row.source, key)
            for key in ("tenant_key", "app_id", "base_id", "table_id", "view_id", "company_id")
        },
    }


@transaction.atomic
def apply_contract_sync_row(job_id, lease_token, source_record_id, values, field_status):
    """Fence publication under source → job locks, in the projection transaction."""
    from modules.integration.models import ContractSyncJob

    source_id = (
        ContractSyncJob.objects.filter(pk=job_id).values_list("source_id", flat=True).first()
    )
    source = ContractSource.objects.select_for_update().filter(pk=source_id).first()
    job = ContractSyncJob.objects.select_for_update().filter(pk=job_id, source=source).first()
    if (
        source is None
        or job is None
        or job.state != "RUNNING"
        or job.lease_token is None
        or job.lease_token != lease_token
        or job.lease_until is None
        or job.lease_until <= timezone.now()
        or job.generation != source.generation
        or job.mapping_version != source.mapping_version
    ):
        raise ValueError("contract_lease_invalid")
    return apply_contract_source_row(
        source.pk, source_record_id, job.generation, values, field_status
    )


@transaction.atomic
def mark_contract_sync_missing(job_id, lease_token):
    """Mark absent projections only while the caller still owns the scan lease."""
    from modules.integration.models import ContractSyncJob

    source_id = (
        ContractSyncJob.objects.filter(pk=job_id).values_list("source_id", flat=True).first()
    )
    source = ContractSource.objects.select_for_update().filter(pk=source_id).first()
    job = ContractSyncJob.objects.select_for_update().filter(pk=job_id, source=source).first()
    if (
        source is None
        or job is None
        or job.state != "RUNNING"
        or job.lease_token != lease_token
        or job.lease_token is None
        or job.lease_until is None
        or job.lease_until <= timezone.now()
        or job.generation != source.generation
        or job.mapping_version != source.mapping_version
    ):
        raise ValueError("contract_lease_invalid")
    return (
        ContractReadRecord.objects.filter(source=source, company_id=source.company_id)
        .exclude(generation=job.generation)
        .update(missing_from_scan=True)
    )
