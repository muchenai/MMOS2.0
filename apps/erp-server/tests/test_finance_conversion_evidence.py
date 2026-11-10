"""Only formerly eligible originals can block a finance conversion."""

import json
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.iam.models import User
from modules.integration import services
from test_finance_approval_records import TENANT
from test_finance_approval_records import config as config
from test_finance_approval_records import configure as configure
from test_finance_source_review import normalized_record

pytestmark = pytest.mark.django_db


def test_proof_distinguishes_normal_unknown_and_previously_unavailable(settings, config):
    admin = User.objects.create(username="conversion-proof", is_superuser=True)
    row, _ = normalized_record(settings, config, project=True)
    result = services.finance_original_conversion_evidence(admin)
    fact = result["records"][0]
    assert fact["old_eligible"] and fact["known"]
    assert fact["company_id"] == config.company_id
    before = result["digest"]
    row.application["fields"].append({"id": "unknown", "type": "input", "value": "SECRET-RAW"})
    row.save()
    result = services.finance_original_conversion_evidence(admin)
    assert result["records"][0]["old_eligible"]
    assert not result["records"][0]["known"]
    assert result["digest"] != before
    rendered = json.dumps(result)
    assert "SECRET-RAW" not in rendered and "signature" not in rendered
    config.read_enabled = False
    config.save()
    assert not services.finance_original_conversion_evidence(admin)["records"][0]["old_eligible"]
    row.attachments = []
    row.save()
    assert services.finance_original_conversion_evidence(admin)["records"] == []


def test_proof_rejects_non_real_or_stale_admin(config):
    actor = User.objects.create(username="proof-ordinary")
    for candidate in (actor, SimpleNamespace(pk=actor.pk, is_superuser=True)):
        with pytest.raises(PermissionDenied):
            services.finance_original_conversion_evidence(candidate)


def test_unknown_old_original_blocks_converter_and_changed_proof_invalidates_preview(
    settings, config
):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam import services as iam
    from test_finance_field_conversion import snapshot

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="conversion-source-proof")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]
    grant_operation(person, "integration.view_finance_approval")
    row, _ = normalized_record(settings, config)
    value = iam.preview_finance_field_permissions(actor)
    assert value["can_apply"], value["blockers"]
    row.application["fields"].append({"id": "unmapped", "type": "input", "value": "PRIVATE"})
    row.save()
    before = snapshot()
    with pytest.raises(HttpError):
        iam.apply_finance_field_permissions(actor, value["fingerprint"])
    assert snapshot() == before
    current = iam.preview_finance_field_permissions(actor)
    assert any(b["kind"] == "original_content_unmapped" for b in current["blockers"])
    config.read_enabled = False
    config.save()
    assert not any(
        b["kind"] == "original_content_unmapped"
        for b in iam.preview_finance_field_permissions(actor)["blockers"]
    )
