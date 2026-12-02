"""Session HTTP boundary exercises real scoped services and durable evidence."""

from datetime import date, timedelta

import pytest
from django.test import Client
from django.utils import timezone

from granular_helpers import create_ready_actor, grant_operation
from modules.hr.models import PersonMonthlyCostLabel
from modules.iam.models import FeishuIdentity, PermissionScope
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, PersonIdentityLinkBatch
from test_person_link_execution import ready as execution_ready  # noqa: F401
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db
ROOT = "/api/v1/integrations/feishu/person-links"


@pytest.fixture
def case(request):
    return request.getfixturevalue("preview_case")


@pytest.fixture
def ready(request):
    return request.getfixturevalue("execution_ready")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("preview_upstream")


def session_client(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


@pytest.fixture
def http(case, settings):
    settings.SESSION_COOKIE_SECURE = False
    return session_client(case.actor)


def post(client, path, data):
    return client.post(ROOT + path, data, content_type="application/json")


def preview_payload(case):
    return dict(person_ids=[case.person.pk], profiles=["login", "hr"], idempotency_key="http")


def confirm_payload(batch):
    return dict(version=batch.version, item_ids=[batch.items.get().pk], idempotency_key="confirm")


def test_session_people_detail_preview_poll_and_items(http, case, upstream):
    people = http.get(ROOT + "/people", {"q": "E-001", "limit": 1})
    assert people.status_code == 200
    assert people.json()["count"] == 1
    person = people.json()["items"][0]
    assert person["person_id"] == case.person.pk
    assert person["links"]["login"]["state"] == "UNLINKED"
    assert person["login_access"] == "NOT_PROVISIONED"
    assert http.get(f"{ROOT}/people/{case.person.pk}").json() == person
    response = post(http, "/previews", preview_payload(case))
    assert response.status_code == 202
    assert response.json()["status"] == "READING"
    batch_id = response.json()["id"]
    services.read_person_link_preview(batch_id)
    detail = http.get(f"{ROOT}/previews/{batch_id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "READY"
    assert detail.json()["selected_item_ids"] == []
    items = http.get(f"{ROOT}/previews/{batch_id}/items")
    assert items.status_code == 200
    item = items.json()["items"][0]
    assert item["classification"] == "READY"
    assert item["profiles"]["hr"]["candidate"]["technical"] is None
    assert item["display_refresh_status"] == "NOT_REQUESTED"
    assert "read_provenance" not in repr(item)
    assert "private" not in items.content.decode()
    assert not FeishuPersonMapping.objects.exists()


@pytest.mark.parametrize("view", ["list", "detail"])
def test_people_without_employee_number_remain_readable(http, case, view):
    case.person.employee_no = None
    case.person.save(update_fields=["employee_no"])
    http.raise_request_exception = False
    response = (
        http.get(ROOT + "/people", {"q": "Alice"})
        if view == "list"
        else http.get(f"{ROOT}/people/{case.person.pk}")
    )
    assert response.status_code == 200
    person = response.json()["items"][0] if view == "list" else response.json()
    assert person["person_id"] == case.person.pk
    assert person["employee_no"] is None


def test_link_people_preserves_hr_directory_projection(http, case):
    PersonMonthlyCostLabel.objects.create(
        person=case.person, month=date(2026, 12, 1), manual_label="L0"
    )
    response = http.get(ROOT + "/people", {"q": case.person.employee_no})
    assert response.status_code == 200
    ordinary = http.get("/api/v1/hr/people", {"search": case.person.employee_no}).json()["items"][0]
    assert ordinary["person_id"] == case.person.pk
    assert ordinary["monthly_cost_label"]["label"] == "L0"
    assert response.json()["items"][0]["person"] == ordinary


def test_people_projection_has_bounded_queries_and_filters_scope(case):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.hr import services as hr
    from modules.hr.models import Person

    ids = [case.person.pk]
    for index in range(19):
        ids.append(
            Person.objects.create(
                name=f"Synthetic {index}", employee_no=f"P-{index}", company=case.company
            ).pk
        )
    with CaptureQueriesContext(connection) as one:
        assert len(hr.people_projection(case.actor, ids[:1])) == 1
    with CaptureQueriesContext(connection) as many:
        assert len(hr.people_projection(case.actor, ids)) == 20
    assert len(many) <= len(one) + 1
    PermissionScope.objects.filter(person=case.owner, permission__codename="view_people").update(
        scope="self"
    )
    assert hr.people_projection(case.actor, ids) == []


def test_link_people_fails_closed_if_hr_projection_loses_scope(http, case, monkeypatch):
    from modules.hr import services as hr

    monkeypatch.setattr(hr, "people_projection", lambda *args, **kwargs: [])
    response = http.get(ROOT + "/people")
    assert response.status_code == 403
    assert "Alice" not in response.content.decode()


def test_missing_employee_number_preview_remains_blocked_without_name_fallback(
    http, case, upstream
):
    case.person.employee_no = None
    case.person.save(update_fields=["employee_no"])
    response = post(http, "/previews", preview_payload(case))
    assert response.status_code == 202
    batch_id = response.json()["id"]
    services.read_person_link_preview(batch_id)
    items = http.get(f"{ROOT}/previews/{batch_id}/items")
    assert items.status_code == 200
    item = items.json()["items"][0]
    assert item["classification"] == "BLOCKED"
    assert item["error_code"] == "MISSING_EMPLOYEE_NO"
    assert set(item["profiles"]) == {"login", "hr"}
    assert all(profile["candidate"] is None for profile in item["profiles"].values())
    assert upstream.calls == []
    assert not FeishuPersonMapping.objects.exists()


def test_confirm_202_polls_selected_ids_and_safe_history(http, case, ready, monkeypatch):
    from modules.integration.tasks import refresh_person_link_approvals_task

    monkeypatch.setattr(refresh_person_link_approvals_task, "apply_async", lambda **kw: None)
    payload = confirm_payload(ready)
    response = post(http, f"/previews/{ready.pk}/confirm", payload)
    assert response.status_code == 202
    assert response.json()["status"] == "CONFIRMED"
    assert response.json()["selected_item_ids"] == payload["item_ids"]
    assert not FeishuPersonMapping.objects.exists()
    assert post(http, f"/previews/{ready.pk}/confirm", payload).status_code == 202
    assert (
        post(
            http, f"/previews/{ready.pk}/confirm", {**payload, "idempotency_key": "different"}
        ).status_code
        == 409
    )
    services.execute_person_link_batch(ready.pk)
    detail = http.get(f"{ROOT}/previews/{ready.pk}")
    assert detail.json()["status"] == "SUCCEEDED"
    assert detail.json()["selected_item_ids"] == payload["item_ids"]
    items = http.get(f"{ROOT}/previews/{ready.pk}/items")
    assert items.json()["items"][0]["execution_status"] == "APPLIED"
    history = http.get(f"{ROOT}/people/{case.person.pk}/history")
    assert history.status_code == 200
    assert history.json()["count"] >= 3
    assert "person_identity_link.applied" in {r["action"] for r in history.json()["items"]}
    for response in (detail, items, history):
        for forbidden in (
            "execution_context",
            "execution_receipt",
            "confirmation_digest",
            "lease_token",
            "display_refresh_context",
            "scope_digest",
            "tenant_access_token",
        ):
            assert forbidden not in response.content.decode()


@pytest.mark.parametrize(
    "path",
    [
        "/people",
        "/people/999999",
        "/previews/999999",
        "/previews/999999/items",
        "/people/999999/history",
    ],
)
def test_anonymous_routes_require_session(path):
    assert Client().get(ROOT + path).status_code == 401


def test_anonymous_writes_require_session(case):
    assert post(Client(), "/previews", preview_payload(case)).status_code == 401
    assert (
        post(
            Client(), "/previews/999999/confirm", dict(version=1, item_ids=[1], idempotency_key="x")
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"app_id": "forged"},
        {"tenant_key": "forged"},
        {"open_id": "forged"},
        {"user_id": "forged"},
        {"profiles": ["finance"]},
        {"profiles": ["login", "login"]},
        {"person_ids": [True]},
        {"person_ids": ["1"]},
        {"person_ids": [1.0]},
        {"person_ids": []},
        {"profiles": []},
        {"idempotency_key": 1},
        {"idempotency_key": "bad key"},
        {"idempotency_key": " padded "},
        {"person_ids": list(range(1, 102))},
    ],
)
def test_preview_rejects_untrusted_identity_and_scalar_coercion(http, case, changes):
    response = post(http, "/previews", {**preview_payload(case), **changes})
    assert response.status_code == 422
    assert not PersonIdentityLinkBatch.objects.exists()
    assert "forged" not in response.content.decode()


@pytest.mark.parametrize(
    "changes",
    [
        {"version": True},
        {"version": "2"},
        {"version": 2.0},
        {"version": 0},
        {"item_ids": [True]},
        {"item_ids": ["1"]},
        {"item_ids": []},
        {"open_id": "forged"},
        {"execution_context": {"item_ids": [1]}},
        {"idempotency_key": False},
    ],
)
def test_confirm_rejects_extra_fields_and_scalar_coercion(http, ready, changes):
    response = post(http, f"/previews/{ready.pk}/confirm", {**confirm_payload(ready), **changes})
    assert response.status_code == 422
    ready.refresh_from_db()
    assert ready.status == "READY"
    assert not FeishuPersonMapping.objects.exists()


@pytest.mark.parametrize(
    "query",
    [
        {"offset": -1},
        {"limit": 0},
        {"limit": 101},
        {"limit": "true"},
        {"login_state": "ENABLED"},
        {"q": "q" * 129},
    ],
)
def test_people_rejects_invalid_pagination_and_filters(http, query):
    assert http.get(ROOT + "/people", query).status_code == 422


def test_missing_and_hidden_people_and_batches_are_404(http, case, ready, settings):
    assert http.get(ROOT + "/people/999999").status_code == 404
    assert http.get(ROOT + "/previews/999999").status_code == 404
    other, other_person = create_ready_actor(settings, suffix="http-other")
    assert session_client(other).get(f"{ROOT}/previews/{ready.pk}").status_code == 403
    for code in (
        "hr.view_people",
        "integration.view_sync",
        "integration.preview_sync",
        "integration.manage_mapping",
        "hr.edit_person",
    ):
        grant_operation(other_person, code)
    foreign = session_client(other)
    assert foreign.get(f"{ROOT}/previews/{ready.pk}").status_code == 404
    assert post(foreign, f"/previews/{ready.pk}/confirm", confirm_payload(ready)).status_code == 404
    PermissionScope.objects.filter(person=case.owner, permission__codename="view_people").update(
        scope="self"
    )
    assert http.get(f"{ROOT}/people/{case.person.pk}").status_code == 404
    assert http.get(f"{ROOT}/people/{case.person.pk}/history").status_code == 404
    assert http.get(f"{ROOT}/previews/{ready.pk}/items").status_code == 404
    assert http.get(ROOT + "/people", {"q": "E-001"}).json()["count"] == 0


def test_revoked_permissions_and_foreign_selection_are_safe(http, case, ready):
    payload = confirm_payload(ready)
    response = post(http, f"/previews/{ready.pk}/confirm", {**payload, "item_ids": [999999]})
    assert response.status_code == 422
    assert "candidate" not in response.content.decode()
    PermissionScope.objects.filter(
        person=case.owner, permission__codename="manage_mapping"
    ).delete()
    assert post(http, f"/previews/{ready.pk}/confirm", payload).status_code == 403
    PermissionScope.objects.filter(person=case.owner, permission__codename="view_sync").delete()
    assert http.get(ROOT + "/people").status_code == 403
    assert http.get(f"{ROOT}/previews/{ready.pk}/items").status_code == 403


def test_expired_and_changed_preview_return_safe_conflict(http, ready):
    payload = confirm_payload(ready)
    assert (
        post(
            http, f"/previews/{ready.pk}/confirm", {**payload, "version": ready.version + 1}
        ).status_code
        == 409
    )
    PersonIdentityLinkBatch.objects.filter(pk=ready.pk).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    response = post(http, f"/previews/{ready.pk}/confirm", payload)
    assert response.status_code == 409
    assert "candidate" not in response.content.decode()
    assert http.get(f"{ROOT}/previews/{ready.pk}").json()["status"] == "EXPIRED"


def test_malformed_json_returns_400(http):
    assert http.post(ROOT + "/previews", "{", content_type="application/json").status_code == 400


def test_revoked_session_requires_login_again(http, case):
    type(case.actor).objects.filter(pk=case.actor.pk).update(
        auth_version=case.actor.auth_version + 1
    )
    assert http.get(ROOT + "/people").status_code == 401


def test_confirm_requires_current_person_write_scope(http, case, ready):
    PermissionScope.objects.filter(person=case.owner, permission__codename="edit_person").update(
        scope="self"
    )
    response = post(http, f"/previews/{ready.pk}/confirm", confirm_payload(ready))
    assert response.status_code == 403
    assert "open_id" not in response.content.decode()
    assert not FeishuPersonMapping.objects.exists()


def test_response_nested_allowlist_filters_unexpected_persisted_fields(http, ready):
    item = ready.items.get()
    item.profiles["login"]["raw_body"] = "secret-upstream-body"
    item.profiles["login"]["candidate"]["email"] = "private@example.test"
    item.profiles["login"]["candidate"]["tenant_access_token"] = "secret-token"
    item.display_refresh_context = {"token": "secret-lease"}
    item.execution_receipt = {"sensitive": "secret-receipt"}
    item.save()
    response = http.get(f"{ROOT}/previews/{ready.pk}/items")
    assert response.status_code == 200
    assert (
        response.json()["items"][0]["profiles"]["login"]["candidate"]["technical"]["open_id"]
        == "ou_granular-tests"
    )
    for forbidden in (
        "secret-",
        "private@",
        "raw_body",
        "read_provenance",
        "execution_receipt",
        "display_refresh_context",
    ):
        assert forbidden not in response.content.decode()


def test_preview_idempotency_conflict_and_unknown_person_are_safe(http, case):
    response = post(http, "/previews", preview_payload(case))
    assert response.status_code == 202
    replay = post(http, "/previews", preview_payload(case))
    assert replay.status_code == 202
    assert replay.json()["id"] == response.json()["id"]
    conflict = post(http, "/previews", {**preview_payload(case), "profiles": ["hr"]})
    assert conflict.status_code == 409
    assert (
        post(http, "/previews", {**preview_payload(case), "person_ids": [999999]}).status_code
        == 404
    )


@pytest.mark.parametrize("path", ["/previews/{batch_id}/items", "/people/{person_id}/history"])
@pytest.mark.parametrize("query", [{"offset": -1}, {"limit": 101}, {"limit": 0}])
def test_item_and_history_pagination_are_bounded(http, case, ready, path, query):
    assert (
        http.get(ROOT + path.format(batch_id=ready.pk, person_id=case.person.pk), query).status_code
        == 422
    )
