import json
from urllib.parse import urlencode

import pytest
from django.urls import Resolver404, resolve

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


@pytest.mark.django_db
def test_trial_resource_webhook_is_not_publicly_routed(client):
    path = "/api/v1/integrations/trial-resources/events"
    before = IntegrationInboxEvent.objects.count()

    with pytest.raises(Resolver404):
        resolve(path)
    response = client.post(
        path,
        data={"provider": "unverified", "event_key": "untrusted"},
        content_type="application/json",
    )

    assert response.status_code == 404
    assert IntegrationInboxEvent.objects.count() == before
