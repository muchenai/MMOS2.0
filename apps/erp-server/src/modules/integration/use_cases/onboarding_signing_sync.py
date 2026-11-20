"""Publish only a complete, tenant-verified signing view; external reads precede HR transactions."""

from collections import Counter

from django.conf import settings
from django.utils import timezone

from modules.hr import services as hr

from ..feishu.contract_client import ContractClientError
from ..feishu.onboarding_signing_reader import read_signing_view
from .candidate_sync_config import current_candidate_sync_config
from .onboarding_offer_sync import _sync_lock

SIGNING_LOCK = 245745862


def sync_onboarding_signatures(*, check_only=False, transport=None):
    config = settings.FEISHU_ONBOARDING_SIGNING_SOURCE
    if not settings.HR_ONBOARDING_ENABLED or not config:
        return {"state": "unconfigured"}
    with _sync_lock(SIGNING_LOCK) as acquired:
        if not acquired:
            return {"state": "busy"}
        candidate_config = current_candidate_sync_config()
        if config.get("tenant_key") != candidate_config.table["tenant_key"]:
            raise ContractClientError("signing_tenant_mismatch")
        observed_at = timezone.now()
        rows = read_signing_view(config, transport=transport)
        if (
            config != settings.FEISHU_ONBOARDING_SIGNING_SOURCE
            or candidate_config.digest != current_candidate_sync_config().digest
        ):
            raise ContractClientError("signing_configuration_changed")
        counts = {
            k: Counter(r[k] for r in rows if r[k])
            for k in ("task_id", "recruitment_number", "employee_no")
        }
        results = Counter()
        for row in rows:
            if not row["task_id"] or any(counts[k][row[k]] > 1 for k in counts):
                results["review"] += 1
            elif not check_only:
                outcome = hr.apply_formal_onboarding_signing_result(
                    candidate_source=candidate_config.source, observed_at=observed_at, **row
                )
                results[outcome] += 1
        return {
            "state": "validated" if check_only else "completed",
            "records": len(rows),
            "missing_recruitment_lookup": sum(not row["recruitment_number"] for row in rows),
            "results": dict(results),
        }
