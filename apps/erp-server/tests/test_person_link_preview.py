"""Persistent previews verify real app-specific HTTP identities, never write links."""

import json
from types import SimpleNamespace

import httpx
import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import Person
from modules.iam.models import PermissionScope, User
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig, FeishuTenant

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(settings):
    activate_granular_permissions()
    actor, owner = create_ready_actor(settings, suffix="preview")
    company = attach_company_fixture(owner)
    settings.FEISHU_CLIENT_SECRET = "synthetic-login"
    settings.FEISHU_HR_APP_ID = "hr-tests"
    settings.FEISHU_HR_APP_SECRET = "synthetic-hr"
    tenant = FeishuTenant.objects.create(tenant_key="test-tenant")
    configs = {
        profile: FeishuSyncConfig.objects.create(
            app_id=app_id, company=company, tenant=tenant, read_enabled=True
        )
        for profile, app_id in (("login", "granular-tests"), ("hr", "hr-tests"))
    }
    person = Person.objects.create(company=company, employee_no="E-001", name="Alice")
    for code in ("hr.view_people", "integration.view_sync", "integration.preview_sync"):
        grant_operation(owner, code)
    return SimpleNamespace(
        actor=actor, owner=owner, company=company, person=person, configs=configs, tenant=tenant
    )


@pytest.fixture
def upstream(monkeypatch):
    state = SimpleNamespace(mode="ok", calls=[], during=None, scope_calls={})
    real_client = httpx.Client

    def handle(request):
        state.calls.append(request)
        if state.during:
            callback, state.during = state.during, None
            callback()
        if request.method == "POST":
            app = json.loads(request.content)["app_id"]
            return httpx.Response(200, json={"code": 0, "tenant_access_token": app})
        app = request.headers["Authorization"].removeprefix("Bearer ")
        if state.mode == "timeout":
            raise httpx.ReadTimeout("synthetic", request=request)
        if request.url.path.endswith("/scopes"):
            if state.mode == "endless":
                state.scope_calls[app] = state.scope_calls.get(app, 0) + 1
                if state.scope_calls[app] > 1100:
                    raise AssertionError("Unbounded directory pagination")
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "department_ids": [],
                            "user_ids": [],
                            "has_more": True,
                            "page_token": f"next-{len(state.calls)}",
                        },
                    },
                )
            return httpx.Response(
                200,
                json={"code": 0, "data": {"department_ids": [], "user_ids": [], "has_more": False}},
            )
        user = {
            "open_id": "ou_" + app,
            "user_id": "stable-one",
            "name": "Alice",
            "employee_no": "E-001",
            "tenant_key": "test-tenant",
            "status": {
                "is_activated": False,
                "is_exited": False,
                "is_resigned": False,
                "is_frozen": True,
                "is_unjoin": False,
            },
            "email": "private@example.test",
            "mobile": "private",
        }
        if state.mode == "name":
            user["name"] = "Bob"
        if state.mode == "employee":
            user["employee_no"] = "E-CHANGED"
        if state.mode == "tenant":
            user["tenant_key"] = "foreign"
        if state.mode == "stable" and app == "hr-tests":
            user["user_id"] = "other-person"
        users = [user]
        if state.mode == "duplicate":
            users.append({**user, "open_id": "ou_duplicate", "user_id": "duplicate"})
        if request.url.path.endswith("find_by_department"):
            data = {"items": users, "has_more": False}
            if state.mode == "incomplete":
                data["has_more"] = True
            return httpx.Response(200, json={"code": 0, "data": data})
        return httpx.Response(200, json={"code": 0, "data": {"user": user}})

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: real_client(*a, **{**kw, "transport": httpx.MockTransport(handle)}),
    )
    return state


def create(case, **kwargs):
    return services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="preview-one",
        **kwargs,
    )


def read(case, batch):
    services.read_person_link_preview(batch["id"])
    return services.person_link_preview_items(case.actor, batch["id"])["items"][0]


def test_two_apps_distinct_ids_and_no_account_or_mapping_writes(case, upstream):
    before = User.objects.count()
    batch = create(case)
    item = read(case, batch)
    assert item["classification"] == "READY"
    assert item["profiles"]["login"]["candidate"]["open_id"] == "ou_granular-tests"
    assert item["profiles"]["hr"]["candidate"]["open_id"] == "ou_hr-tests"
    assert item["profiles"]["hr"]["candidate"]["status"] == "INACTIVE"
    assert "private" not in repr(item)
    assert not FeishuPersonMapping.objects.exists()
    assert User.objects.count() == before
    assert services.person_link_preview_detail(case.actor, batch["id"])["status"] == "READY"
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"]
        == "UNLINKED"
    )


@pytest.mark.parametrize(
    "mode,code",
    [
        ("duplicate", "DUPLICATE_EMPLOYEE_NO"),
        ("name", "NAME_MISMATCH"),
        ("tenant", "TENANT_MISMATCH"),
        ("incomplete", "READ_FAILED"),
        ("timeout", "READ_FAILED"),
        ("stable", "IDENTITY_CONFLICT"),
    ],
)
def test_upstream_failures_are_blocked_not_zero_matches(case, upstream, mode, code):
    upstream.mode = mode
    item = read(case, create(case))
    assert item["classification"] == "BLOCKED"
    assert item["error_code"] == code


def test_stable_mapping_is_reread_and_employee_change_blocked(case, upstream):
    FeishuPersonMapping.objects.create(
        app_id=case.configs["login"].app_id,
        tenant=case.tenant,
        person=case.person,
        open_id="ou_granular-tests",
        user_id="stable-one",
        employee_no_snapshot="E-001",
    )
    upstream.mode = "employee"
    item = read(case, create(case))
    assert item["error_code"] == "EMPLOYEE_NO_MISMATCH"
    assert any(r.url.params.get("user_id_type") == "user_id" for r in upstream.calls)


def test_missing_employee_number_never_reads_network(case, upstream):
    Person.objects.filter(pk=case.person.pk).update(employee_no=None)
    item = read(case, create(case))
    assert item["error_code"] == "MISSING_EMPLOYEE_NO"
    assert not upstream.calls


@pytest.mark.parametrize(
    "ids,profiles",
    [
        ([], ["login"]),
        ([1, 1], ["login"]),
        (list(range(1, 102)), ["login"]),
        ([1], []),
        ([1], ["hr", "hr"]),
        ([1], ["unknown"]),
    ],
)
def test_invalid_explicit_selection(case, ids, profiles):
    with pytest.raises(HttpError) as error:
        services.create_person_link_preview(
            case.actor, person_ids=ids, profiles=profiles, idempotency_key="bad"
        )
    assert error.value.status_code == 422


def test_idempotent_normalization_and_conflicting_key(case):
    first = create(case)
    second = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["hr", "login"],
        idempotency_key="preview-one",
    )
    assert first["id"] == second["id"]
    with pytest.raises(HttpError) as error:
        services.create_person_link_preview(
            case.actor, person_ids=[case.person.pk], profiles=["hr"], idempotency_key="preview-one"
        )
    assert error.value.status_code == 409


def test_revocation_prevents_worker_network_and_hides_results(case, upstream):
    batch = create(case)
    PermissionScope.objects.filter(person=case.owner, permission__codename="preview_sync").delete()
    services.read_person_link_preview(batch["id"])
    assert not upstream.calls
    assert services.person_link_preview_detail(case.actor, batch["id"])["status"] == "FAILED"
    PermissionScope.objects.filter(person=case.owner, permission__codename="view_sync").delete()
    with pytest.raises(PermissionDenied):
        services.person_link_preview_items(case.actor, batch["id"])


def test_other_actor_cannot_read_batch(case):
    batch = create(case)
    other = User.objects.create(username="another-admin", is_superuser=True)
    with pytest.raises(Http404):
        services.person_link_preview_detail(other, batch["id"])


def test_expired_preview_keeps_result_history(case, upstream):
    from datetime import timedelta

    from modules.integration.models import PersonIdentityLinkBatch

    batch = create(case)
    read(case, batch)
    PersonIdentityLinkBatch.objects.filter(pk=batch["id"]).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert services.person_link_preview_detail(case.actor, batch["id"])["status"] == "EXPIRED"
    assert services.person_link_preview_items(case.actor, batch["id"])["count"] == 1


def test_verification_gets_ten_minutes_after_success_even_when_queued(case, upstream):
    from datetime import timedelta

    from modules.integration.models import PersonIdentityLinkBatch

    batch = create(case)
    PersonIdentityLinkBatch.objects.filter(pk=batch["id"]).update(
        created_at=timezone.now() - timedelta(minutes=9),
        expires_at=timezone.now() + timedelta(seconds=30),
    )
    read(case, batch)
    saved = PersonIdentityLinkBatch.objects.get(pk=batch["id"])
    assert saved.expires_at >= timezone.now() + timedelta(minutes=9, seconds=50)


def test_changed_scope_during_directory_read_is_failure(case, upstream):
    original = httpx.Client
    scopes = 0

    # Keep real requests and mock only the external HTTP transport.
    def client(*args, **kwargs):
        instance = original(*args, **kwargs)
        original_send = instance.send

        def send(request, **options):
            nonlocal scopes
            if request.url.path.endswith("/scopes"):
                scopes += 1
                if scopes % 2 == 0:
                    return httpx.Response(
                        200,
                        request=request,
                        json={
                            "code": 0,
                            "data": {"department_ids": ["new-scope"], "has_more": False},
                        },
                    )
            return original_send(request, **options)

        instance.send = send
        return instance

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", client)
        item = read(case, create(case))
    assert item["error_code"] == "READ_FAILED"


def test_config_changed_during_io_discards_all_candidates(case, upstream):
    batch = create(case)
    upstream.during = lambda: FeishuSyncConfig.objects.filter(pk=case.configs["hr"].pk).update(
        version=2
    )
    read(case, batch)
    detail = services.person_link_preview_detail(case.actor, batch["id"])
    assert detail["status"] == "FAILED"
    assert detail["error_code"] == "CONFIG_CHANGED"
    assert services.person_link_preview_items(case.actor, batch["id"])["items"][0]["profiles"] == {}


def test_person_changed_during_io_cannot_produce_ready_candidate(case, upstream):
    batch = create(case)
    upstream.during = lambda: Person.objects.filter(pk=case.person.pk).update(employee_no="CHANGED")
    assert read(case, batch)["error_code"] == "STALE_PREVIEW"


def test_active_lease_prevents_duplicate_http_and_lost_lease_discards_writeback(case, upstream):
    import uuid
    from datetime import timedelta

    from modules.integration.models import PersonIdentityLinkBatch

    batch = create(case)
    PersonIdentityLinkBatch.objects.filter(pk=batch["id"]).update(
        lease_token=uuid.uuid4(), lease_until=timezone.now() + timedelta(minutes=1)
    )
    services.read_person_link_preview(batch["id"])
    assert not upstream.calls
    PersonIdentityLinkBatch.objects.filter(pk=batch["id"]).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    upstream.during = lambda: PersonIdentityLinkBatch.objects.filter(pk=batch["id"]).update(
        lease_token=uuid.uuid4()
    )
    services.read_person_link_preview(batch["id"])
    assert services.person_link_preview_items(case.actor, batch["id"])["items"][0]["profiles"] == {}


def test_transient_failures_stop_after_three_retries(case, upstream):
    from modules.integration.models import PersonIdentityLinkBatch

    upstream.mode = "timeout"
    batch = create(case)
    for _ in range(5):
        services.read_person_link_preview(batch["id"])
    saved = PersonIdentityLinkBatch.objects.get(pk=batch["id"])
    assert saved.attempt == 4
    assert saved.status == "FAILED"
    calls = len(upstream.calls)
    services.read_person_link_preview(batch["id"])
    assert len(upstream.calls) == calls


def test_one_directory_per_app_for_entire_batch(case, upstream):
    second = Person.objects.create(company=case.company, employee_no="E-002", name="Other")
    batch = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk, second.pk],
        profiles=["login", "hr"],
        idempotency_key="two",
    )
    services.read_person_link_preview(batch["id"])
    assert sum(r.url.path.endswith("find_by_department") for r in upstream.calls) == 2
    rows = services.person_link_preview_items(case.actor, batch["id"])["items"]
    assert rows[0]["classification"] == "READY"
    assert rows[1]["error_code"] == "APP_NOT_VISIBLE"


def test_endless_unique_pagination_is_bounded_read_failure(case, upstream):
    upstream.mode = "endless"
    item = read(case, create(case))
    assert item["classification"] == "BLOCKED"
    assert item["error_code"] == "READ_FAILED"


def test_same_server_app_profiles_share_one_complete_directory(case, upstream, settings):
    settings.FEISHU_HR_APP_ID = settings.FEISHU_CLIENT_ID
    settings.FEISHU_HR_APP_SECRET = settings.FEISHU_CLIENT_SECRET
    item = read(case, create(case))
    assert item["classification"] == "READY"
    assert sum(r.url.path.endswith("find_by_department") for r in upstream.calls) == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_creates_one_durable_batch(case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.integration.models import PersonIdentityLinkBatch

    gate = Barrier(2)

    def request():
        close_old_connections()
        try:
            actor = User.objects.get(pk=case.actor.pk)
            gate.wait(timeout=10)
            return services.create_person_link_preview(
                actor,
                person_ids=[case.person.pk],
                profiles=["login", "hr"],
                idempotency_key="concurrent",
            )["id"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda _: request(), range(2)))
    assert first == second
    assert PersonIdentityLinkBatch.objects.filter(actor=case.actor).count() == 1
