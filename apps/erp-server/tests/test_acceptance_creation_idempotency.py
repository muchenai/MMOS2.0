from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections
from django.test import Client
from tests import test_acceptance_v2 as acceptance_tests
from tests.test_acceptance_v2 import BASE, post, setup_v2

from modules.annotation.models import AcceptanceBatch, Project

pytestmark = pytest.mark.django_db
settings_override = acceptance_tests.settings_override


def test_same_creation_intent_replays_once_and_new_key_creates_new_batch():
    _, pm, project, _, payload = setup_v2()
    payload = {**payload, "idempotency_key": "create-1"}
    first = post(pm, BASE, payload)
    assert first.status_code == 200, first.content
    retry = post(pm, BASE, {**payload, "amount": "100.0"})
    assert retry.status_code == 200, retry.content
    assert retry.json()["acceptance_id"] == first.json()["acceptance_id"]
    assert AcceptanceBatch.objects.filter(project=project).count() == 2
    second = post(pm, BASE, {**payload, "idempotency_key": "create-2"})
    assert second.status_code == 200, second.content
    assert second.json()["acceptance_id"] != first.json()["acceptance_id"]
    assert AcceptanceBatch.objects.filter(project=project).count() == 3


def test_creation_key_cannot_be_reused_for_different_content_or_project():
    _, pm, project, _, payload = setup_v2()
    payload = {**payload, "idempotency_key": "create-conflict"}
    assert post(pm, BASE, payload).status_code == 200
    assert post(pm, BASE, {**payload, "remarks": "changed"}).status_code == 409
    other = Project.objects.get(pk=project.pk)
    other.pk = None
    other.project_code = "ACCEPTANCE-IDEMPOTENCY-OTHER"
    other.project_name = "跨项目创建键测试"
    other.save()
    assert post(pm, BASE, {**payload, "project_id": other.pk}).status_code == 409
    assert not AcceptanceBatch.objects.filter(project=other).exists()


@pytest.mark.parametrize("key", [None, "", " " * 3, "a" * 65])
def test_v2_requires_nonempty_bounded_creation_key(key):
    _, pm, project, _, payload = setup_v2()
    payload.pop("idempotency_key", None)
    if key is not None:
        payload["idempotency_key"] = key
    assert post(pm, BASE, payload).status_code == 422
    assert AcceptanceBatch.objects.filter(project=project).count() == 1


def test_failed_creation_does_not_reserve_key_and_replay_checks_current_authority():
    _, pm, project, _, payload = setup_v2()
    payload = {**payload, "idempotency_key": "create-recover"}
    assert post(pm, BASE, {**payload, "period_end": "2026-09-01"}).status_code == 422
    assert AcceptanceBatch.objects.filter(project=project).count() == 1
    created = post(pm, BASE, payload)
    assert created.status_code == 200, created.content
    from modules.iam.models import User

    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    assert post(pm, BASE, payload).status_code in {401, 403}
    assert AcceptanceBatch.objects.filter(project=project).count() == 2


def test_commercial_v1_project_creation_uses_v2_and_requires_key():
    _, pm, project, _, _ = setup_v2()
    project.commercial_workflow_version = 1
    project.save(update_fields=["commercial_workflow_version"])
    missing_key = post(
        pm, BASE, dict(project_id=project.pk, title="V1", delivery_scope="一期", amount="1")
    )
    assert missing_key.status_code == 422, missing_key.content
    response = post(
        pm,
        BASE,
        dict(
            project_id=project.pk,
            idempotency_key="v1-project-uses-v2",
            title="V2验收",
            delivery_scope="一期",
            amount="1",
            tax_basis="EXCLUSIVE",
        ),
    )
    assert response.status_code == 200, response.content
    assert response.json()["workflow_version"] == 2


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("cross_project", [False, True])
def test_concurrent_same_key_creates_only_one_batch(cross_project):
    _, pm, project, _, payload = setup_v2()
    payload = {**payload, "idempotency_key": "create-concurrent", "evidence_file_id": None}
    project_ids = [project.pk, project.pk]
    if cross_project:
        other = Project.objects.get(pk=project.pk)
        other.pk = None
        other.project_code = "CONCURRENT-OTHER"
        other.project_name = "并发创建键跨项目"
        other.save()
        project_ids[1] = other.pk
    barrier = Barrier(2)

    def create(project_id):
        close_old_connections()
        try:
            client = Client()
            client.cookies = pm.cookies.copy()
            barrier.wait(timeout=10)
            response = post(client, BASE, {**payload, "project_id": project_id})
            assert response.status_code in {200, 409}, response.content
            return response.status_code, response.json().get("acceptance_id")
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, project_ids))
    assert sorted(status for status, _ in results) == ([200, 409] if cross_project else [200, 200])
    if not cross_project:
        assert results[0][1] == results[1][1]
    assert AcceptanceBatch.objects.filter(project_id__in=project_ids).count() == 2
