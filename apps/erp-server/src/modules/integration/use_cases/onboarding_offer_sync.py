"""Import complete, verified offer snapshots without exposing source data in logs."""

import logging
from contextlib import contextmanager

from django.conf import settings
from django.db import connection

from modules.hr import services as hr_services
from modules.iam import services as iam_services

from ..feishu.onboarding_offer_client import read_onboarding_offers

logger = logging.getLogger("modules.integration.onboarding_offers")
SYNC_LOCK = 245745861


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
        logger.info(
            "onboarding_offer_sync synced=%s needs_review=%s deactivated=%s",
            result["synced"],
            result["needs_review"],
            result["deactivated"],
        )
        return {"state": "completed", **result}
