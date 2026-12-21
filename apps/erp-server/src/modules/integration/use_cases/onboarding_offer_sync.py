"""Import complete, verified offer snapshots without exposing source data in logs."""

import logging
from contextlib import contextmanager

from django.conf import settings
from django.db import connection

from modules.hr import services as hr_services
from modules.iam import services as iam_services

from ..feishu.offer_compensation_reader import read_offer_compensation_snapshots
from ..feishu.onboarding_offer_client import read_onboarding_offers

logger = logging.getLogger("modules.integration.onboarding_offers")
SYNC_LOCK = 245745861
COMPENSATION_SYNC_LOCK = 245745862


@contextmanager
def _sync_lock(key=SYNC_LOCK):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def sync_onboarding_offer_sources(*, check_only=False, transport=None):
    config = settings.FEISHU_ONBOARDING_OFFER_SOURCE
    if not config:
        return {"state": "unconfigured"}
    with _sync_lock() as acquired:
        if not acquired:
            return {"state": "busy"}
        prefix, rows = read_onboarding_offers(config, transport=transport)
        users = iam_services.active_users_by_feishu_employee_number(
            config["tenant_key"], {issuer for _, issuer in rows.values() if issuer}
        )
        records = [
            (prefix + record_id, number, users.get(issuer))
            for record_id, (number, issuer) in rows.items()
        ]
        if check_only:
            return {
                "state": "validated",
                "records": len(records),
                "needs_review": sum(issuer is None for _, _, issuer in records),
            }
        result = hr_services.apply_verified_material_offer_snapshot(prefix, records)
        comp_cfg = _resolve_compensation_source_config(config)
        comp_result = None
        if comp_cfg:
            comp_records = read_offer_compensation_snapshots(comp_cfg, transport=transport)
            comp_result = hr_services.apply_offer_compensation_snapshots(comp_records)
        logger.info(
            "onboarding_offer_sync synced=%s needs_review=%s deactivated=%s comp_synced=%s",
            result["synced"],
            result["needs_review"],
            result["deactivated"],
            comp_result["synced"] if comp_result else 0,
        )
        output = {"state": "completed", **result}
        if comp_result is not None:
            output["compensation"] = comp_result
        return output


def _resolve_compensation_source_config(offer_config: dict | None = None) -> dict:
    explicit = getattr(settings, "FEISHU_OFFER_COMPENSATION_SOURCE", None)
    if isinstance(explicit, dict) and explicit.get("tenant_key") and explicit.get("base_id"):
        return explicit
    if isinstance(offer_config, dict):
        nested = offer_config.get("compensation_source")
        if isinstance(nested, dict) and nested.get("tenant_key") and nested.get("base_id"):
            return nested
        if offer_config.get("compensation_table_id") and offer_config.get("tenant_key"):
            return {
                "tenant_key": offer_config["tenant_key"],
                "base_id": offer_config.get("compensation_base_id") or offer_config.get("base_id"),
                "table_id": offer_config["compensation_table_id"],
                "view_id": offer_config.get("compensation_view_id") or "",
            }
    return {}


def sync_offer_compensation_snapshots(config=None, *, check_only=False, transport=None):
    """Sync approved Offer compensation snapshots from tblY0I2ZMgD6XbQ8 into HR."""

    resolved = (
        config if isinstance(config, dict) and config else _resolve_compensation_source_config()
    )
    if not resolved:
        return {"state": "unconfigured"}
    with _sync_lock(COMPENSATION_SYNC_LOCK) as acquired:
        if not acquired:
            return {"state": "busy"}
        records = read_offer_compensation_snapshots(resolved, transport=transport)
        if check_only:
            return {
                "state": "validated",
                "records": len(records),
                "parse_errors": sum(1 for item in records if item.get("salary_parse_error")),
            }
        result = hr_services.apply_offer_compensation_snapshots(records)
        logger.info(
            "offer_compensation_sync synced=%s parse_errors=%s mirrored=%s",
            result["synced"],
            result["parse_errors"],
            result["mirrored_onboardings"],
        )
        return {"state": "completed", **result}
