import json
from urllib.parse import urlencode

import pytest

from modules.integration.models import IntegrationInboxEvent


@pytest.mark.django_db
@pytest.mark.parametrize("transport", ["json", "query"])
@pytest.mark.parametrize(
    "payload",
    [
        {"type": "url_verification", "challenge": "untrusted-challenge"},
        {"event": {"event_id": "untrusted-event", "type": "approval_instance"}},
    ],
)
def test_unverified_approval_callbacks_are_rejected_without_writes(client, transport, payload):
    before = IntegrationInboxEvent.objects.count()
    url = "/api/v1/integrations/feishu/approval/events"
    if transport == "query":
        url += "?" + urlencode({"payload": json.dumps(payload)})
    response = client.post(url, data=payload, content_type="application/json")

    assert response.status_code == 503
    assert "challenge" not in response.json()
    assert "accepted" not in response.json()
    assert IntegrationInboxEvent.objects.count() == before
