import pytest
from ninja.errors import HttpError

from modules.integration.models import IntegrationInboxEvent
from modules.integration.services import ingest_feishu_approval_event


@pytest.mark.django_db
def test_repeated_raw_feishu_event_does_not_create_trusted_inbox():
    for _ in range(2):
        with pytest.raises(HttpError) as error:
            ingest_feishu_approval_event({"event_id": "evt-1", "event_type": "approval_instance"})
        assert error.value.status_code == 503
    assert not IntegrationInboxEvent.objects.exists()
