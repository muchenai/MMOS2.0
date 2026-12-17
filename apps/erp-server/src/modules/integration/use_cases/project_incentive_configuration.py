"""Explicit project application configuration; enabling requires live verification."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..feishu.apps import business_app
from ..feishu.project_incentive_client import configured_definition
from ..models import ProjectIncentiveSource

MANAGE = "integration.manage_project_incentive_sync"
RETRY = "integration.retry_project_incentive_sync"


def require_actor(actor, codes=(MANAGE,)):
    from modules.iam.services import project_permission_scope

    actor = (
        get_user_model()
        .objects.filter(
            pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
        )
        .first()
    )
    if actor is None:
        raise PermissionDenied
    allowed = any(project_permission_scope(actor, code) == "all" for code in codes)
    if not allowed:
        raise PermissionDenied
    return actor


def source_rows(actor):
    from modules.hr.models import Person
    from modules.iam.services import active_person_id

    rows = ProjectIncentiveSource.objects.select_related("company").all()
    if not actor.is_superuser:
        company = (
            Person.objects.filter(pk=active_person_id(actor))
            .values_list("company_id", flat=True)
            .first()
        )
        rows = rows.filter(company_id=company) if company else rows.none()
    return rows


def valid_source(source):
    from modules.organization.models import Organization

    app = business_app("project")
    return bool(
        settings.PROJECT_INCENTIVE_SYNC_ENABLED
        and settings.PROJECT_INCENTIVE_LIVE_VERIFIED
        and source.enabled
        and source.activated_at
        and source.app_id == app.app_id
        and app.app_secret
        and source.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
        and source.approval_code == configured_definition()
        and Organization.objects.filter(
            pk=source.company_id,
            status="ACTIVE",
            organization_type="COMPANY",
            parent_id__isnull=True,
            company_id__isnull=True,
        ).exists()
    )


def tenant_names(keys):
    from ..models import FeishuTenant

    clean = [key for key in keys if key]
    if not clean:
        return {}
    return {
        row.tenant_key: row.name
        for row in FeishuTenant.objects.filter(tenant_key__in=clean)
        if row.tenant_key and row.name
    }


def source_out(source, names=None):
    resolved = names if names is not None else tenant_names([source.tenant_key])
    return {
        key: getattr(source, key)
        for key in (
            "id",
            "company_id",
            "app_id",
            "tenant_key",
            "approval_code",
            "generation",
            "enabled",
            "activated_at",
            "poll_cursor",
            "last_poll_at",
            "last_error",
        )
    } | {
        "company_name": source.company.organization_name if source.company_id else "",
        "tenant_name": resolved.get(source.tenant_key, ""),
        "live_verified": bool(settings.PROJECT_INCENTIVE_LIVE_VERIFIED),
    }


def sources(actor):
    rows = list(source_rows(require_actor(actor)).order_by("pk"))
    names = tenant_names(row.tenant_key for row in rows)
    return [source_out(row, names) for row in rows]


def source_options(actor):
    from modules.hr.models import Person
    from modules.iam.services import active_person_id
    from modules.organization.models import Organization

    actor = require_actor(actor)
    companies = Organization.objects.filter(
        status="ACTIVE",
        organization_type="COMPANY",
        parent_id__isnull=True,
        company_id__isnull=True,
    )
    if not actor.is_superuser:
        company_id = (
            Person.objects.filter(pk=active_person_id(actor))
            .values_list("company_id", flat=True)
            .first()
        )
        companies = companies.filter(pk=company_id)
    allowed_keys = list(settings.FEISHU_ALLOWED_TENANT_KEYS)
    names = tenant_names(allowed_keys)
    return {
        "companies": [
            {"id": row.pk, "name": row.organization_name} for row in companies.order_by("pk")
        ],
        "tenant_keys": allowed_keys,
        "tenants": [{"tenant_key": key, "name": names.get(key, "")} for key in allowed_keys],
    }


def create_source(actor, values):
    from modules.audit.services import record_business_operation
    from modules.organization.models import Organization

    actor = require_actor(actor)
    app = business_app("project")
    if not app.app_id or values["tenant_key"] not in settings.FEISHU_ALLOWED_TENANT_KEYS:
        raise HttpError(422, "project_incentive_project_app_not_configured")
    company = Organization.objects.filter(
        pk=values["company_id"],
        status="ACTIVE",
        organization_type="COMPANY",
        parent_id__isnull=True,
        company_id__isnull=True,
    ).first()
    if not company:
        raise HttpError(422, "project_incentive_company_invalid")
    if not actor.is_superuser:
        from modules.hr.models import Person
        from modules.iam.services import active_person_id

        if not Person.objects.filter(pk=active_person_id(actor), company_id=company.pk).exists():
            raise PermissionDenied
    activated = values["activated_at"]
    if activated is None or timezone.is_naive(activated) or activated > timezone.now():
        raise HttpError(422, "project_incentive_activation_invalid")
    try:
        with transaction.atomic():
            source = ProjectIncentiveSource.objects.create(
                company=company,
                app_id=app.app_id,
                tenant_key=values["tenant_key"],
                approval_code=configured_definition(),
                activated_at=activated,
            )
            record_business_operation(
                actor=actor,
                action="project_incentive_source_created",
                object_type="project_incentive_source",
                object_id=source.pk,
                before={},
                after={
                    "source_id": source.pk,
                    "generation": 1,
                    "enabled": False,
                    "company_id": company.pk,
                },
            )
    except IntegrityError:
        raise HttpError(409, "project_incentive_source_exists") from None
    return source_out(source)


def update_source(actor, source_id, values):
    from modules.audit.services import record_business_operation

    actor = require_actor(actor)
    with transaction.atomic():
        source = source_rows(actor).select_for_update().filter(pk=source_id).first()
        if source is None:
            raise HttpError(404, "project_incentive_source_not_found")
        if source.generation != values["generation"]:
            raise HttpError(409, "project_incentive_source_changed")
        if values["enabled"] and not (
            settings.PROJECT_INCENTIVE_LIVE_VERIFIED and settings.PROJECT_INCENTIVE_SYNC_ENABLED
        ):
            raise HttpError(409, "project_incentive_live_verification_required")
        activated = values["activated_at"]
        if activated is None or timezone.is_naive(activated) or activated > timezone.now():
            raise HttpError(422, "project_incentive_activation_invalid")
        # A fresh generation cannot silently turn a settings toggle into historical ingestion.
        if values["enabled"] and activated < timezone.now() - timezone.timedelta(minutes=10):
            raise HttpError(409, "project_incentive_historical_preview_required")
        before = {
            "source_id": source.pk,
            "generation": source.generation,
            "enabled": source.enabled,
        }
        source.generation += 1
        source.enabled = values["enabled"]
        source.activated_at = activated
        source.poll_cursor = activated
        source.poll_end = source.poll_token = source.poll_lease_until = None
        source.poll_page_token = ""
        source.save()
        if source.enabled:
            from ..models import ProjectIncentiveJob

            # A routine toggle preserves the observation set: old pending instances must
            # still be re-read even when their creation time predates the new cursor.
            codes = (
                ProjectIncentiveJob.objects.filter(source=source)
                .values_list("instance_code", flat=True)
                .distinct()
            )
            ProjectIncentiveJob.objects.bulk_create(
                [
                    ProjectIncentiveJob(
                        source=source, generation=source.generation, instance_code=code
                    )
                    for code in codes
                ],
                batch_size=100,
                ignore_conflicts=True,
            )
        record_business_operation(
            actor=actor,
            action="project_incentive_source_updated",
            object_type="project_incentive_source",
            object_id=source.pk,
            before=before,
            after={
                "source_id": source.pk,
                "generation": source.generation,
                "enabled": source.enabled,
            },
        )
    return source_out(source)
