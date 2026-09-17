import pytest

from modules.integration.services import ingest_feishu_approval_event


@pytest.mark.django_db
def test_feishu_event_ingest_is_idempotent():
    first = ingest_feishu_approval_event({"event_id": "evt-1", "event_type": "approval_instance"})
    second = ingest_feishu_approval_event({"event_id": "evt-1", "event_type": "approval_instance"})
    assert first.id == second.id
