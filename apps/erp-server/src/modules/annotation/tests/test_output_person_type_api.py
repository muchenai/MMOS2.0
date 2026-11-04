"""Session-authenticated registry and reclassification contract round trips."""

from uuid import uuid4

import pytest

from modules.annotation import models
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db
ENDPOINT = "/api/v1/annotation-projects/output-person-types"


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def test_session_registry_and_preview_confirmation_round_trip(sync_fixture, client):
    f = sync_fixture
    f.actor.is_superuser = True
    f.actor.save(update_fields=["is_superuser"])
    login(client, f.actor)
    listed = client.get(ENDPOINT)
    assert listed.status_code == 200
    assert listed.json()["can_manage"] is True
    payload = {
        "name": "新供应商",
        "aliases": ["New Supplier"],
        "registry_version": listed.json()["revision"],
    }
    created = client.post(ENDPOINT, data=payload, content_type="application/json")
    assert created.status_code == 200
    item = created.json()
    assert item["updated_by_name"]
    assert item["updated_at"]
    assert client.post(ENDPOINT, data=payload, content_type="application/json").status_code == 409

    assert f.sync([f.row(工号="", 姓名="外部A", 人员类型="New Supplier")]).status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get(project=f.project)
    fact.person_type_snapshot = {}
    fact.save(update_fields=["person_type_snapshot"])
    projects = client.get(f"{ENDPOINT}/reclassification-projects")
    assert projects.status_code == 200
    assert f.project.pk in {row["id"] for row in projects.json()["items"]}
    preview = client.post(
        f"{ENDPOINT}/reclassifications/preview",
        data={"project_id": f.project.pk},
        content_type="application/json",
    )
    assert preview.status_code == 200
    result = preview.json()
    assert result["changed_count"] == 1
    assert result["expires_at"]
    assert result["items"][0]["work_date"]
    confirm_url = f"{ENDPOINT}/reclassifications/{result['id']}/confirm"
    confirm_payload = {"idempotency_key": str(uuid4())}
    confirmed = client.post(confirm_url, data=confirm_payload, content_type="application/json")
    assert confirmed.status_code == 200
    assert confirmed.json()["updated_count"] == 1
    repeated = client.post(confirm_url, data=confirm_payload, content_type="application/json")
    assert repeated.status_code == 200
    assert repeated.json() == confirmed.json()
    fact.refresh_from_db()
    assert fact.person_type_snapshot["billing_key"] == item["billing_key"]


def test_registry_http_authentication_and_mutation_denial(sync_fixture, client):
    assert client.get(ENDPOINT).status_code == 401
    f = sync_fixture
    login(client, f.actor)
    count = models.OutputPersonType.objects.count()
    response = client.post(
        ENDPOINT,
        data={"name": "越权配置", "registry_version": 1},
        content_type="application/json",
    )
    assert response.status_code == 403
    assert models.OutputPersonType.objects.count() == count
    preview = client.post(
        f"{ENDPOINT}/reclassifications/preview",
        data={"project_id": f.project.pk},
        content_type="application/json",
    )
    assert preview.status_code == 403
    assert not models.OutputPersonTypeReclassification.objects.exists()
