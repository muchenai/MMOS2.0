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
    # ETA watchdogs require queued delivery; eager execution ignores countdown.
    settings.CELERY_TASK_ALWAYS_EAGER = False
    # Transaction-test flush removes migration-seeded catalog rows. Restore only
    # definitions here; actor grants remain explicit below, as in execution tests.
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.integration.models import IntegrationSyncBatch

    content_type = ContentType.objects.get_for_model(IntegrationSyncBatch)
    for code, definition in BUSINESS_CATALOG.items():
        if code.startswith("integration."):
            Permission.objects.get_or_create(
                content_type=content_type,
                codename=code.split(".", 1)[1],
                defaults={"name": definition.name},
            )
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
    state = SimpleNamespace(
        mode="ok",
        calls=[],
        during=None,
        scope_calls={},
        app_modes={},
        app_tenants={},
        user_modes={},
    )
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
        requested_id = request.url.path.rsplit("/", 1)[-1]
        mode = state.user_modes.get(requested_id, state.app_modes.get(app, state.mode))
        if mode == "timeout":
            raise httpx.ReadTimeout("synthetic", request=request)
        if request.url.path.endswith("/scopes"):
            if mode == "endless":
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
            departments = ["0"] if mode == "root" else []
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"department_ids": departments, "user_ids": [], "has_more": False},
                },
            )
        if request.url.path.endswith("/children"):
            return httpx.Response(200, json={"code": 0, "data": {"items": [], "has_more": False}})
        user = {
            "open_id": "ou_" + app,
            "user_id": "stable-one",
            "name": "Alice",
            "employee_no": "E-001",
            "tenant_key": state.app_tenants.get(app, "test-tenant"),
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
        if requested_id == "stable-two":
            user.update(
                user_id="stable-two",
                employee_no="E-002",
                name="Other",
                open_id="ou_" + app + "_two",
            )
        if mode == "name":
            user["name"] = "Bob"
        if mode == "employee":
            user["employee_no"] = "E-CHANGED"
        if mode == "tenant":
            user["tenant_key"] = "foreign"
        if mode == "stable" and app == "hr-tests":
            user["user_id"] = "other-person"
        users = [user]
        if mode == "duplicate":
            users.append({**user, "open_id": "ou_duplicate", "user_id": "duplicate"})
        if request.url.path.endswith("find_by_department"):
            data = {"items": users, "has_more": False}
            if mode == "incomplete":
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


def test_explicit_root_department_read_once_per_app_with_scope_recheck(case, upstream):
    upstream.mode = "root"
    assert read(case, create(case))["classification"] == "READY"
    paths = [req.url.path for req in upstream.calls]
    assert sum(p.endswith("find_by_department") for p in paths) == 2
    assert sum(p.endswith("/scopes") for p in paths) == 4


def test_two_apps_distinct_ids_and_no_account_or_mapping_writes(case, upstream):
    before = User.objects.count()
    batch = create(case)
    item = read(case, batch)
    assert item["classification"] == "READY"
    from modules.integration.models import PersonIdentityLinkBatch

    internal = PersonIdentityLinkBatch.objects.get(pk=batch["id"]).items.get().profiles
    assert internal["login"]["candidate"]["open_id"] == "ou_granular-tests"
    assert internal["hr"]["candidate"]["open_id"] == "ou_hr-tests"
    assert "technical" not in item["profiles"]["hr"]["candidate"]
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


def test_name_mismatch_with_matching_employee_no_is_ready_and_unchanged(case, upstream):
    upstream.mode = "name"
    item = read(case, create(case))
    assert item["classification"] == "READY"
    assert item["error_code"] == ""
    assert item["profiles"]["login"]["candidate"]["name"] == "Bob"
    assert item["profiles"]["hr"]["candidate"]["name"] == "Bob"
    for config in case.configs.values():
        FeishuPersonMapping.objects.create(
            app_id=config.app_id,
            tenant=case.tenant,
            person=case.person,
            open_id="ou_" + config.app_id,
            user_id="stable-one",
            employee_no_snapshot=case.person.employee_no,
        )
    second_batch = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="name-diff-unchanged",
    )
    unchanged = read(case, second_batch)
    assert unchanged["classification"] == "UNCHANGED"
    assert unchanged["error_code"] == ""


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


def test_selected_apps_in_two_allowed_tenants_reject_before_io(case, upstream, settings):
    second = FeishuTenant.objects.create(tenant_key="second-allowed")
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant", "second-allowed"]
    FeishuSyncConfig.objects.filter(pk=case.configs["hr"].pk).update(tenant=second)
    upstream.app_tenants["hr-tests"] = "second-allowed"
    batch = create(case)
    item = read(case, batch)
    assert item["classification"] == "BLOCKED"
    assert item["error_code"] == "TENANT_MISMATCH"
    assert not upstream.calls


def test_retry_retains_permanent_profile_result_and_retries_only_transient_profile(case, upstream):
    upstream.app_modes = {"granular-tests": "duplicate", "hr-tests": "timeout"}
    batch = create(case)
    first = read(case, batch)
    login_calls = sum(
        "granular-tests" in str(r.headers) or b"granular-tests" in r.content for r in upstream.calls
    )
    upstream.app_modes = {"granular-tests": "ok", "hr-tests": "ok"}
    second = read(case, batch)
    assert (
        sum(
            "granular-tests" in str(r.headers) or b"granular-tests" in r.content
            for r in upstream.calls
        )
        == login_calls
    )
    assert first["profiles"]["login"]["retryable"] is False
    assert first["profiles"]["hr"]["retryable"] is True
    assert second["profiles"]["login"]["error_code"] == "DUPLICATE_EMPLOYEE_NO"
    from modules.integration.models import PersonIdentityLinkBatch

    internal = PersonIdentityLinkBatch.objects.get(pk=batch["id"]).items.get().profiles
    assert internal["login"]["read_attempt"] == 1
    assert second["profiles"]["hr"]["classification"] == "READY"
    assert internal["hr"]["read_attempt"] == 2
    assert second["profiles"]["login"]["checked_at"] == first["profiles"]["login"]["checked_at"]


def test_persisted_candidates_retain_bounded_complete_read_provenance(case, upstream):
    from modules.integration.models import PersonIdentityLinkItem

    batch = create(case)
    read(case, batch)
    saved = PersonIdentityLinkItem.objects.get(batch_id=batch["id"])
    provenance = saved.source_versions["login"]["read_provenance"]
    assert provenance["app_id"] == "granular-tests"
    assert provenance["tenant_key"] == "test-tenant"
    assert provenance["source"] == "DIRECTORY"
    assert provenance["pagination_complete"] is True
    assert provenance["scope_rechecked"] is True
    assert provenance["pages_read"] == 3
    assert len(provenance["scope_digest"]) == 64
    assert "private" not in repr(provenance)
    assert len(json.dumps(provenance)) < 1024


def test_retry_retains_other_person_permanent_result_in_same_app(case, upstream):
    second = Person.objects.create(company=case.company, employee_no="E-002", name="Other")
    for person, user_id, open_id in (
        (case.person, "stable-one", "ou_login_one"),
        (second, "stable-two", "ou_login_two"),
    ):
        FeishuPersonMapping.objects.create(
            app_id=case.configs["login"].app_id,
            tenant=case.tenant,
            person=person,
            user_id=user_id,
            open_id=open_id,
            employee_no_snapshot=person.employee_no,
        )
    upstream.user_modes = {"stable-one": "employee", "stable-two": "timeout"}
    batch = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk, second.pk],
        profiles=["hr"],
        idempotency_key="two-retries",
    )
    services.read_person_link_preview(batch["id"])
    upstream.user_modes = {}
    services.read_person_link_preview(batch["id"])
    rows = services.person_link_preview_items(case.actor, batch["id"])["items"]
    from modules.integration.models import PersonIdentityLinkBatch

    internal = list(PersonIdentityLinkBatch.objects.get(pk=batch["id"]).items.order_by("pk"))
    assert rows[0]["error_code"] == "EMPLOYEE_NO_MISMATCH"
    assert internal[0].profiles["hr"]["read_attempt"] == 1
    assert rows[1]["classification"] == "READY"
    assert internal[1].profiles["hr"]["read_attempt"] == 2
    assert sum(r.url.path.endswith("/stable-one") for r in upstream.calls) == 1
    assert sum(r.url.path.endswith("/stable-two") for r in upstream.calls) == 2
    proof = internal[1].profiles["hr"]["read_provenance"]
    assert proof["source"] == "USER_ID"
    assert proof["pagination_complete"] is True
    assert proof["scope_rechecked"] is False
    assert proof["pages_read"] == 0
    assert len(proof["scope_digest"]) == 64


def test_source_change_before_retry_blocks_retained_and_retryable_profiles_without_io(
    case, upstream
):
    upstream.app_modes = {"hr-tests": "timeout"}
    batch = create(case)
    read(case, batch)
    calls = len(upstream.calls)
    Person.objects.filter(pk=case.person.pk).update(employee_no="CHANGED")
    assert read(case, batch)["error_code"] == "STALE_PREVIEW"
    assert len(upstream.calls) == calls


def test_delayed_retry_never_extends_retained_candidate_freshness(case, upstream, monkeypatch):
    from datetime import timedelta

    upstream.app_modes = {"hr-tests": "timeout"}
    batch = create(case)
    first = read(case, batch)
    shifted = timezone.now() + timedelta(minutes=11)
    monkeypatch.setattr(timezone, "now", lambda: shifted)
    upstream.app_modes = {}
    second = read(case, batch)
    assert second["profiles"]["login"]["checked_at"] == first["profiles"]["login"]["checked_at"]
    assert services.person_link_preview_detail(case.actor, batch["id"])["status"] == "EXPIRED"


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
