"""Seek latest receipts per config with the existing ordered history index."""

from django.db import connection

from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.attendance_forms import attendance_codes
from ..feishu.outing import OUTING_CODES
from ..models import IntegrationInboxEvent
from .approval_display_access import display_configs, outing_configs


def _latest_recursive_rows(rows):
    table = connection.ops.quote_name(rows.model._meta.db_table)
    following = rows.extra(where=[f'{table}."instance_code" > previous.instance_code'])
    first_sql, first_params = rows[:1].query.sql_with_params()
    next_sql, next_params = following[:1].query.sql_with_params()
    sql = f"""
        WITH RECURSIVE latest_receipts AS (
            ({first_sql}) UNION ALL
            SELECT following.* FROM latest_receipts previous
            CROSS JOIN LATERAL ({next_sql}) following
        ) SELECT id, instance_code, event_version FROM latest_receipts
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, (*first_params, *next_params))
        return cursor.fetchall()


def latest_display_ids():
    att_codes = set(attendance_codes())
    hr_config_ids = set(outing_configs().values_list("pk", flat=True))
    general_codes = [
        m.approval_code for m in DISPLAY_MAPPINGS.values() if m.approval_code not in att_codes
    ]
    all_codes = [m.approval_code for m in DISPLAY_MAPPINGS.values()]
    selected = {}
    for config in display_configs().values("pk", "tenant_id", "app_id"):
        codes = all_codes if config["pk"] in hr_config_ids else general_codes
        if not codes:
            continue
        rows = (
            IntegrationInboxEvent.objects.filter(
                config_id=config["pk"],
                tenant_id=config["tenant_id"],
                app_id=config["app_id"],
                provider="FEISHU_APPROVAL_V1",
                verified_at__isnull=False,
                event_version__isnull=False,
                instance_code__isnull=False,
                approval_code__in=codes,
                transport__in=[
                    "HTTP_SIGNED",
                    "SDK_WEBSOCKET",
                    "API_CONFIRMED",
                    "API_POLL",
                ],
            )
            .exclude(instance_code="")
            .order_by("instance_code", "-event_version", "-pk")
            .values("id", "instance_code", "event_version")
        )
        # Configs are only candidate bounds. Caller rechecks current config,
        # visibility and newer receipts before returning any business facts.
        for pk, instance, version in _latest_recursive_rows(rows):
            key = (config["tenant_id"], instance)
            selected[key] = max(selected.get(key, (-1, -1)), (version, pk))
    return [selected[key][1] for key in sorted(selected)]


def latest_outing_ids():
    """Seek latest outing receipts per config using the approval_code-prefixed latest index."""
    selected = {}
    for config in outing_configs().values("pk", "tenant_id", "app_id"):
        for approval_code in OUTING_CODES:
            rows = (
                IntegrationInboxEvent.objects.filter(
                    config_id=config["pk"],
                    tenant_id=config["tenant_id"],
                    app_id=config["app_id"],
                    provider="FEISHU_APPROVAL_V1",
                    verified_at__isnull=False,
                    event_version__isnull=False,
                    instance_code__isnull=False,
                    approval_code=approval_code,
                    transport__in=["SDK_WEBSOCKET", "API_POLL"],
                )
                .exclude(instance_code="")
                .order_by("instance_code", "-event_version", "-pk")
                .values("id", "instance_code", "event_version")
            )
            for pk, instance, version in _latest_recursive_rows(rows):
                key = (config["pk"], instance)
                selected[key] = max(selected.get(key, (-1, -1)), (version, pk))
    return [selected[key][1] for key in sorted(selected)]
