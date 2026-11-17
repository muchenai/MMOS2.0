"""Source provisioning and optimistic configuration with server metadata proof."""

import re
from datetime import time
from types import SimpleNamespace

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.organization.models import Organization

from ..feishu.contract_client import ContractClient
from ..feishu.contract_values import metadata_digest
from ..models import ContractAttachment, ContractSource, ContractSyncJob
from .contract_access import authorize_contract, authorize_contract_configuration_read
from .contract_fields import validate_contract_mapping

_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)


def _company(actor, company_id):
    actor, allowed = authorize_contract(actor, "integration.configure_contract_sources")
    company = Organization.objects.filter(
        pk=company_id, organization_type="COMPANY", status="ACTIVE"
    ).first()
    if company is None or (allowed is not None and allowed != company.pk):
        raise PermissionDenied
    return actor, company


def _options(mapping, enabled, weekday, scheduled_time):
    mapping = validate_contract_mapping(mapping)
    if (
        not mapping
        or type(enabled) is not bool
        or (weekday is not None and (type(weekday) is not int or not 0 <= weekday <= 6))
        or (
            scheduled_time is not None
            and (type(scheduled_time) is not time or scheduled_time.tzinfo is not None)
        )
        or (enabled and (weekday is None or scheduled_time is None))
    ):
        raise ValueError("contract_configuration_invalid")
    return mapping


def provision_contract_source(
    actor,
    *,
    company_id,
    tenant_key,
    app_id,
    base_id,
    table_id,
    view_id,
    field_mapping,
    sync_enabled=False,
    weekday=None,
    scheduled_time=None,
):
    _company(actor, company_id)
    mapping = _options(field_mapping, sync_enabled, weekday, scheduled_time)
    if not all(
        isinstance(x, str) and _ID.fullmatch(x)
        for x in (tenant_key, app_id, base_id, table_id, view_id)
    ):
        raise ValueError("contract_configuration_invalid")
    coordinates = SimpleNamespace(
        tenant_key=tenant_key,
        app_id=app_id,
        app_profile="finance",
        base_id=base_id,
        table_id=table_id,
        view_id=view_id,
    )
    digest = metadata_digest(ContractClient(coordinates).metadata(mapping))
    with transaction.atomic():
        actor, company = _company(actor, company_id)
        # Serialize provisioning per company, including reactivation of old identities.
        Organization.objects.select_for_update().get(pk=company.pk)
        if ContractSource.objects.filter(company=company, deleted_at__isnull=True).exists():
            raise ValueError("contract_source_exists")
        error = None
        try:
            with transaction.atomic():
                row, created = ContractSource.objects.select_for_update().get_or_create(
                    company=company,
                    tenant_key=tenant_key,
                    app_id=app_id,
                    app_profile="finance",
                    base_id=base_id,
                    table_id=table_id,
                    view_id=view_id,
                    defaults={
                        "field_mapping": mapping,
                        "schema_digest": digest,
                        "sync_enabled": sync_enabled,
                        "weekday": weekday,
                        "scheduled_time": scheduled_time,
                    },
                )
                if not created:
                    row.deleted_at = None
                    row.field_mapping = mapping
                    row.schema_digest = digest
                    row.sync_enabled = False
                    row.weekday = None
                    row.scheduled_time = None
                    row.mapping_version += 1
                    row.generation += 1
                    row.save()
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            error = (
                "contract_source_exists"
                if constraint == "contract_source_identity_uq"
                else "contract_configuration_invalid"
            )
        if error:
            raise ValueError(error)
        record_business_operation(
            actor=actor,
            action="contract_source.configured",
            object_type="contract_source",
            object_id=row.pk,
            before={},
            after={
                "mapping_version": row.mapping_version,
                "generation": row.generation,
                "sync_enabled": row.sync_enabled,
            },
        )
        return row


def configure_contract_source(
    actor,
    source_id,
    *,
    expected_version,
    field_mapping,
    sync_enabled,
    weekday,
    scheduled_time,
    schema_digest=None,
):
    # Legacy digest parameter is ignored: only server-fetched metadata is evidence.
    actor, company_id = authorize_contract(actor, "integration.configure_contract_sources")
    source = ContractSource.objects.filter(pk=source_id, deleted_at__isnull=True).first()
    if source is None or (company_id is not None and source.company_id != company_id):
        raise PermissionDenied
    mapping = _options(field_mapping, sync_enabled, weekday, scheduled_time)
    if (
        type(expected_version) is not int
        or expected_version != source.mapping_version
        or source.app_profile != "finance"
        or source.timezone != "Asia/Shanghai"
    ):
        raise ValueError("contract_configuration_invalid")
    identity = (
        source.company_id,
        source.tenant_key,
        source.app_id,
        source.app_profile,
        source.base_id,
        source.table_id,
        source.view_id,
        source.timezone,
    )
    digest = metadata_digest(ContractClient(source).metadata(mapping))
    with transaction.atomic():
        actor, company_id = authorize_contract(actor, "integration.configure_contract_sources")
        row = (
            ContractSource.objects.select_for_update()
            .filter(
                pk=source_id,
                company__organization_type="COMPANY",
                company__status="ACTIVE",
                deleted_at__isnull=True,
            )
            .first()
        )
        if row is None or (company_id is not None and row.company_id != company_id):
            raise PermissionDenied
        current_identity = (
            row.company_id,
            row.tenant_key,
            row.app_id,
            row.app_profile,
            row.base_id,
            row.table_id,
            row.view_id,
            row.timezone,
        )
        if row.mapping_version != expected_version or current_identity != identity:
            raise ValueError("contract_configuration_invalid")
        before = {
            "mapping_version": row.mapping_version,
            "generation": row.generation,
            "sync_enabled": row.sync_enabled,
        }
        row.field_mapping = mapping
        row.schema_digest = digest
        row.sync_enabled = sync_enabled
        row.weekday = weekday
        row.scheduled_time = scheduled_time
        row.mapping_version += 1
        row.generation += 1
        row.save(
            update_fields=[
                "field_mapping",
                "schema_digest",
                "sync_enabled",
                "weekday",
                "scheduled_time",
                "mapping_version",
                "generation",
                "updated_at",
            ]
        )
        record_business_operation(
            actor=actor,
            action="contract_source.configured",
            object_type="contract_source",
            object_id=row.pk,
            before=before,
            after={
                "mapping_version": row.mapping_version,
                "generation": row.generation,
                "sync_enabled": row.sync_enabled,
            },
        )
        return row


def list_contract_sources(actor, *, offset=0, limit=100):
    from .contract_fields import field_status

    _, company_id = authorize_contract_configuration_read(actor)
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise ValueError("contract_query_invalid")
    rows = ContractSource.objects.filter(
        company__organization_type="COMPANY", company__status="ACTIVE", deleted_at__isnull=True
    ).order_by("pk")
    if company_id is not None:
        rows = rows.filter(company_id=company_id)
    return [
        {
            "id": row.pk,
            "company_id": row.company_id,
            "tenant_key": row.tenant_key,
            "app_id": row.app_id,
            "app_profile": row.app_profile,
            "base_id": row.base_id,
            "table_id": row.table_id,
            "view_id": row.view_id,
            "field_mapping": row.field_mapping,
            "field_status": field_status(row.field_mapping),
            "schema_digest": row.schema_digest,
            "mapping_version": row.mapping_version,
            "sync_enabled": row.sync_enabled,
            "weekday": row.weekday,
            "scheduled_time": row.scheduled_time,
            "timezone": row.timezone,
            "last_success_at": row.last_success_at,
        }
        for row in rows[offset : offset + limit]
    ]


@transaction.atomic
def delete_contract_source(actor, source_id, *, expected_version, reason=""):
    actor, company_id = authorize_contract(actor, "integration.delete_contract_sources")
    source = (
        ContractSource.objects.select_for_update()
        .filter(pk=source_id, company__organization_type="COMPANY", company__status="ACTIVE")
        .first()
    )
    if source is None or (company_id is not None and source.company_id != company_id):
        raise PermissionDenied
    if not isinstance(reason, str) or len(reason) > 1000:
        raise ValueError("contract_configuration_invalid")
    if source.deleted_at is not None:
        return source
    if type(expected_version) is not int or expected_version != source.mapping_version:
        raise ValueError("contract_configuration_changed")
    if (
        ContractSyncJob.objects.filter(source=source, state__in=["PENDING", "RUNNING"]).exists()
        or ContractAttachment.objects.filter(
            source=source, status__in=["PENDING", "RUNNING"]
        ).exists()
    ):
        raise ValueError("contract_source_busy")
    before = {"sync_enabled": source.sync_enabled, "mapping_version": source.mapping_version}
    source.deleted_at = timezone.now()
    source.sync_enabled = False
    source.mapping_version += 1
    source.generation += 1
    source.save(
        update_fields=["deleted_at", "sync_enabled", "mapping_version", "generation", "updated_at"]
    )
    record_business_operation(
        actor=actor,
        action="contract_source.deleted",
        object_type="contract_source",
        object_id=source.pk,
        before=before,
        reason=reason,
        after={
            "deleted_at": source.deleted_at.isoformat(),
            "mapping_version": source.mapping_version,
            "sync_enabled": False,
        },
    )
    return source


def preflight_contract_source(
    actor, *, company_id, tenant_key, app_id, base_id, table_id, view_id, field_mapping
):
    from .contract_fields import field_status

    _company(actor, company_id)
    mapping = _options(field_mapping, False, None, None)
    if not all(
        isinstance(x, str) and _ID.fullmatch(x)
        for x in (tenant_key, app_id, base_id, table_id, view_id)
    ):
        raise ValueError("contract_configuration_invalid")
    coordinates = SimpleNamespace(
        tenant_key=tenant_key,
        app_id=app_id,
        app_profile="finance",
        base_id=base_id,
        table_id=table_id,
        view_id=view_id,
    )
    schema = ContractClient(coordinates).metadata(mapping)
    return {"schema_digest": metadata_digest(schema), "field_status": field_status(mapping)}


def contract_configuration_companies(actor):
    _, company_id = authorize_contract(actor, "integration.configure_contract_sources")
    rows = Organization.objects.filter(organization_type="COMPANY", status="ACTIVE").order_by(
        "organization_name", "pk"
    )
    if company_id is not None:
        rows = rows.filter(pk=company_id)
    return [{"id": row.pk, "name": row.organization_name} for row in rows]
