"""One current app/tenant/company boundary shared by projection reads and enrichment."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import F, Q

from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.apps import approval_app, approval_app_ids, business_app
from ..feishu.outing import OUTING_CODES
from ..models import ApprovalDisplayMetadata, FeishuSyncConfig, IntegrationInboxEvent


def approval_read_scopes(actor):
    from modules.iam.services import business_read_scope, require_sync_operation

    require_sync_operation(actor, "integration.view_approval_events")
    return (
        business_read_scope(actor, "integration.view_approval_events"),
        business_read_scope(actor, "hr.view_people"),
    )


def display_configs():
    local = FeishuSyncConfig.objects.none()
    if getattr(settings, "DEBUG", False) and getattr(
        settings, "LOCAL_APPROVAL_DISPLAY_ENABLED", False
    ):
        local = FeishuSyncConfig.objects.filter(
            app_id="local-approval-test",
            tenant__tenant_key="local-test",
            read_enabled=True,
        )
    if not approval_app_ids() or len(settings.FEISHU_ALLOWED_TENANT_KEYS) != 1:
        return local
    real = FeishuSyncConfig.objects.filter(
        app_id__in=approval_app_ids(),
        tenant__tenant_key=settings.FEISHU_ALLOWED_TENANT_KEYS[0],
        tenant__status="ACTIVE",
        read_enabled=True,
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        company__company_id__isnull=True,
        company__parent_id__isnull=True,
    )
    return real | local


def outing_configs():
    app = business_app("hr")
    if (
        settings.FEISHU_APPROVAL_APP_PROFILE != "hr"
        or not app.app_id
        or not app.app_secret
        or approval_app() != app
    ):
        return FeishuSyncConfig.objects.none()
    return display_configs().filter(app_id=app.app_id)


def display_events(*, include_outing=False):
    from ..feishu.attendance_forms import attendance_codes

    att_codes = set(attendance_codes())
    general_codes = [
        m.approval_code for m in DISPLAY_MAPPINGS.values() if m.approval_code not in att_codes
    ]
    types = Q(approval_code__in=general_codes) | Q(
        approval_code__in=att_codes,
        config__in=outing_configs(),
    )
    if include_outing:
        types |= Q(
            approval_code__in=OUTING_CODES,
            config__in=outing_configs(),
            transport__in=["SDK_WEBSOCKET", "API_POLL"],
        )
    return IntegrationInboxEvent.objects.filter(
        types,
        config__in=display_configs(),
        app_id=F("config__app_id"),
        tenant_id=F("config__tenant_id"),
        provider="FEISHU_APPROVAL_V1",
        verified_at__isnull=False,
        event_version__isnull=False,
        instance_code__isnull=False,
        transport__in=["HTTP_SIGNED", "SDK_WEBSOCKET", "API_CONFIRMED", "API_POLL"],
    ).exclude(instance_code="")


def display_metadata():
    return ApprovalDisplayMetadata.objects.filter(
        config__in=display_configs(),
        config_version=F("config__version"),
    )


def bound_metadata():
    return display_metadata().filter(
        Q(status="READ") | Q(status="FAILED", read_at__isnull=False),
        person_mapping__isnull=False,
        person_mapping__version=F("mapping_version"),
        person_mapping__app_id=F("config__app_id"),
        person_mapping__tenant_id=F("config__tenant_id"),
        person_mapping__person__company_id=F("config__company_id"),
        person_mapping__person__person_type="INTERNAL",
        person_mapping__employee_no_snapshot=F("person_mapping__person__employee_no"),
    )


def current_event(event_id, *, lock=False, include_outing=False):
    query = display_events(include_outing=include_outing).select_related(
        "config__tenant", "config__company"
    )
    if lock:
        # 仅锁定当前收件事件行，避免并发补读争用共享的 FeishuSyncConfig / Tenant / Company 行锁。
        query = query.filter(
            config__isnull=False, config__tenant__isnull=False, config__company__isnull=False
        ).select_for_update(of=("self",))
    row = query.filter(pk=event_id).first()
    if row:
        latest = (
            display_events(include_outing=include_outing)
            .filter(config_id=row.config_id, instance_code=row.instance_code)
            .order_by("-event_version", "-pk")
            .values_list("pk", flat=True)
            .first()
        )
        if latest != row.pk:
            return None
        try:
            row.config.full_clean()
        except ValidationError:
            return None
    return row


def full_scope(scope):
    return (
        scope.has_grant and scope.allow_all and not scope.deny_people and not scope.deny_departments
    )
