"""Controlled background auto-linking respects dual-app boundaries, checks, and cooldowns."""

import json
from datetime import timedelta
from threading import Barrier

import httpx
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr import services as hr_services
from modules.hr.models import Person
from modules.iam.models import LoginGrant, User, UserPersonLink
from modules.integration import services
from modules.integration.models import (
    FeishuPersonMapping,
    PersonIdentityLinkBatch,
    PersonIdentityLinkItem,
)
from test_person_link_api import ROOT, session_client
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(request):
    return request.getfixturevalue("preview_case")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("preview_upstream")


def _multi_directory_transport(users_by_app, calls):
    def handle(request):
        calls.append(request)
        if request.method == "POST":
            app = json.loads(request.content)["app_id"]
            return httpx.Response(200, json={"code": 0, "tenant_access_token": app})
        app = request.headers["Authorization"].removeprefix("Bearer ")
        users = users_by_app.get(app, [])
        if request.url.path.endswith("/scopes"):
            return httpx.Response(
                200,
                json={"code": 0, "data": {"department_ids": [], "user_ids": [], "has_more": False}},
            )
        if request.url.path.endswith("find_by_department"):
            return httpx.Response(
                200, json={"code": 0, "data": {"items": users, "has_more": False}}
            )
        requested_id = request.url.path.rsplit("/", 1)[-1]
        matched = next((u for u in users if u["user_id"] == requested_id), None)
        if matched is None:
            return httpx.Response(200, json={"code": 40003, "msg": "not found"})
        return httpx.Response(200, json={"code": 0, "data": {"user": matched}})

    return httpx.MockTransport(handle)


def _feishu_user(app_id, *, user_id, employee_no, name, open_id):
    return {
        "open_id": open_id,
        "user_id": user_id,
        "name": name,
        "employee_no": employee_no,
        "tenant_key": "test-tenant",
        "status": {
            "is_activated": True,
            "is_exited": False,
            "is_resigned": False,
            "is_frozen": False,
            "is_unjoin": False,
        },
    }


def _mark_linked(case, person):
    """Pre-link the test fixture admin actor so scan assertions isolate test employees."""
    now = timezone.now()
    batch = PersonIdentityLinkBatch.objects.create(
        actor=case.actor,
        company=case.company,
        profiles=["login", "hr"],
        status="SUCCEEDED",
        expires_at=now + timedelta(minutes=10),
        idempotency_key=f"fixture-linked-{person.pk}",
        request_digest=f"req-{person.pk}",
    )
    receipt = {}
    for profile, app_id in (("login", "granular-tests"), ("hr", "hr-tests")):
        mapping = FeishuPersonMapping.objects.create(
            person=person,
            app_id=app_id,
            tenant=case.tenant,
            open_id=f"ou_{app_id}_owner_{person.pk}",
            user_id=f"u_owner_{person.pk}",
            employee_no_snapshot=person.employee_no,
        )
        receipt[profile] = dict(
            mapping_id=mapping.pk,
            mapping_version=mapping.version,
            config_id=case.configs[profile].pk,
            app_id=app_id,
            tenant_id=case.tenant.pk,
            open_id=mapping.open_id,
            user_id=mapping.user_id,
            union_id=mapping.union_id,
            employee_no=person.employee_no,
            name=person.name,
            company_id=person.company_id,
            person_type=person.person_type,
        )
    PersonIdentityLinkItem.objects.create(
        batch=batch,
        person=person,
        old_value_digest=f"old-{person.pk}",
        classification="READY",
        error_code="",
        execution_status="APPLIED",
        checked_at=now - timedelta(seconds=5),
        executed_at=now,
        execution_receipt=receipt,
    )


def test_auto_scan_overlaps_independent_app_directories_and_keeps_failures_separate(
    case, settings, monkeypatch
):
    from modules.integration.feishu.person_link_client import (
        FeishuPersonLinkClient,
        PersonLinkBudgetExhausted,
    )

    settings.FEISHU_PERSON_AUTO_LINK_ENABLED = True
    _mark_linked(case, case.owner)
    started = Barrier(2, timeout=3)
    read = FeishuPersonLinkClient.directory

    def overlapping_read(client):
        started.wait()
        if client.app.app_id == "hr-tests":
            raise PersonLinkBudgetExhausted("READ_FAILED")
        return read(client)

    monkeypatch.setattr(FeishuPersonLinkClient, "directory", overlapping_read)
    calls = []
    result = services.scan_auto_person_links(transport=_multi_directory_transport({}, calls))
    assert result["blocked"] == 1
    profiles = PersonIdentityLinkItem.objects.get(person=case.person).profiles
    assert profiles["hr"]["error_code"] == "READ_FAILED"
    assert profiles["login"]["error_code"] == "APP_NOT_VISIBLE"
    assert not FeishuPersonMapping.objects.filter(person=case.person).exists()


def test_auto_link_respects_disabled_flag(case, upstream, settings):
    settings.FEISHU_PERSON_AUTO_LINK_ENABLED = False
    assert services.scan_auto_person_links() == {"state": "disabled"}
    assert services.request_auto_person_link([case.person.pk]) is False
    assert not upstream.calls
    assert not FeishuPersonMapping.objects.exists()


def test_scan_auto_links_unlinked_employee_without_provisioning_login(case, upstream, settings):
    settings.FEISHU_PERSON_AUTO_LINK_ENABLED = True
    _mark_linked(case, case.owner)
    before = (User.objects.count(), LoginGrant.objects.count(), UserPersonLink.objects.count())

    summary = services.scan_auto_person_links()

    assert summary["state"] == "completed"
    assert summary["applied"] == 1
    assert summary["blocked"] == 0
    assert (
        User.objects.count(),
        LoginGrant.objects.count(),
        UserPersonLink.objects.count(),
    ) == before
    assert dict(
        FeishuPersonMapping.objects.filter(person=case.person).values_list("app_id", "open_id")
    ) == {
        "granular-tests": "ou_granular-tests",
        "hr-tests": "ou_hr-tests",
    }
    status = services.person_link_status(case.actor, case.person.pk)
    assert status["links"]["login"]["state"] == "LINKED"
    assert status["links"]["hr"]["state"] == "LINKED"
    assert status["login_access"] == "NOT_PROVISIONED"

    # Subsequent scan sees both profiles LINKED and performs zero Feishu calls.
    calls_before = len(upstream.calls)
    with CaptureQueriesContext(connection) as queries:
        idle = services.scan_auto_person_links()
    assert idle["state"] == "idle"
    assert len(upstream.calls) == calls_before
    table = PersonIdentityLinkItem._meta.db_table
    assert not any(f'"{table}"."old_value_digest"' in q["sql"] for q in queries)

    # Auto batches remain isolated from human actor preview endpoints while audit is visible.
    auto_batch = PersonIdentityLinkBatch.objects.get(actor__isnull=True)
    client = session_client(case.actor)
    settings.SESSION_COOKIE_SECURE = False
    assert client.get(f"{ROOT}/previews/{auto_batch.pk}").status_code == 404
    history = services.person_link_history(case.actor, case.person.pk)
    assert [item["action"] for item in history["items"]] == [
        "person_identity_link.applied",
        "person_identity_link.confirmed",
        "person_identity_link.previewed",
    ]
    assert (
        BusinessOperation.objects.filter(
            action="feishu_mapping.saved",
            object_id__in=FeishuPersonMapping.objects.filter(person=case.person).values("pk"),
            actor__isnull=True,
        ).count()
        == 2
    )


def test_scan_auto_reconciles_review_required_without_mutating_conflict(case, settings):
    settings.FEISHU_PERSON_AUTO_LINK_ENABLED = True
    _mark_linked(case, case.owner)
    # Case 1: Alice has legacy mappings on both apps without receipts -> REVIEW_REQUIRED.
    login_map = FeishuPersonMapping.objects.create(
        person=case.person,
        app_id="granular-tests",
        tenant=case.tenant,
        open_id="ou_login_alice",
        user_id="stable-alice",
        employee_no_snapshot="E-001",
    )
    hr_map = FeishuPersonMapping.objects.create(
        person=case.person,
        app_id="hr-tests",
        tenant=case.tenant,
        open_id="ou_hr_alice",
        user_id="stable-alice",
        employee_no_snapshot="E-001",
    )
    # Case 2: Bob has a stale/conflicting HR open_id that must NOT be overwritten automatically.
    bob = Person.objects.create(company=case.company, employee_no="E-002", name="Bob")
    FeishuPersonMapping.objects.create(
        person=bob,
        app_id="granular-tests",
        tenant=case.tenant,
        open_id="ou_login_bob",
        user_id="stable-bob",
        employee_no_snapshot="E-002",
    )
    bob_hr = FeishuPersonMapping.objects.create(
        person=bob,
        app_id="hr-tests",
        tenant=case.tenant,
        open_id="ou_WRONG_bob",
        user_id="stable-bob",
        employee_no_snapshot="E-002",
    )

    assert services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == (
        "REVIEW_REQUIRED"
    )
    calls = []
    transport = _multi_directory_transport(
        {
            "granular-tests": [
                _feishu_user(
                    "granular-tests",
                    user_id="stable-alice",
                    employee_no="E-001",
                    name="Alice",
                    open_id="ou_login_alice",
                ),
                _feishu_user(
                    "granular-tests",
                    user_id="stable-bob",
                    employee_no="E-002",
                    name="Bob",
                    open_id="ou_login_bob",
                ),
            ],
            "hr-tests": [
                _feishu_user(
                    "hr-tests",
                    user_id="stable-alice",
                    employee_no="E-001",
                    name="Alice",
                    open_id="ou_hr_alice",
                ),
                _feishu_user(
                    "hr-tests",
                    user_id="stable-bob",
                    employee_no="E-002",
                    name="Bob",
                    open_id="ou_hr_bob",
                ),
            ],
        },
        calls,
    )

    summary = services.scan_auto_person_links(transport=transport)
    assert summary["unchanged"] == 1
    assert summary["blocked"] == 1

    login_map.refresh_from_db()
    hr_map.refresh_from_db()
    bob_hr.refresh_from_db()
    assert (login_map.version, hr_map.version) == (1, 1)
    assert bob_hr.open_id == "ou_WRONG_bob"
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == "LINKED"
    )
    assert services.person_link_status(case.actor, bob.pk)["links"]["hr"]["state"] == (
        "REVIEW_REQUIRED"
    )


def test_auto_link_isolates_duplicate_employee_no_applies_cooldown_and_retries_after_hr_edit(
    case, settings, django_capture_on_commit_callbacks
):
    settings.FEISHU_PERSON_AUTO_LINK_ENABLED = True
    _mark_linked(case, case.owner)
    case.person.employee_no = "E-DUP"
    case.person.save(update_fields=["employee_no"])
    charlie = Person.objects.create(company=case.company, employee_no="E-003", name="Charlie")

    calls = []
    transport = _multi_directory_transport(
        {
            "granular-tests": [
                _feishu_user(
                    "granular-tests",
                    user_id="u-alice",
                    employee_no="E-001",
                    name="Alice",
                    open_id="ou_l_alice",
                ),
                _feishu_user(
                    "granular-tests",
                    user_id="u-dup-1",
                    employee_no="E-DUP",
                    name="Dup One",
                    open_id="ou_l_dup1",
                ),
                _feishu_user(
                    "granular-tests",
                    user_id="u-dup-2",
                    employee_no="E-DUP",
                    name="Dup Two",
                    open_id="ou_l_dup2",
                ),
                _feishu_user(
                    "granular-tests",
                    user_id="u-charlie",
                    employee_no="E-003",
                    name="Charlie",
                    open_id="ou_l_charlie",
                ),
            ],
            "hr-tests": [
                _feishu_user(
                    "hr-tests",
                    user_id="u-alice",
                    employee_no="E-001",
                    name="Alice",
                    open_id="ou_h_alice",
                ),
                _feishu_user(
                    "hr-tests",
                    user_id="u-dup-1",
                    employee_no="E-DUP",
                    name="Dup One",
                    open_id="ou_h_dup1",
                ),
                _feishu_user(
                    "hr-tests",
                    user_id="u-dup-2",
                    employee_no="E-DUP",
                    name="Dup Two",
                    open_id="ou_h_dup2",
                ),
                _feishu_user(
                    "hr-tests",
                    user_id="u-charlie",
                    employee_no="E-003",
                    name="Charlie",
                    open_id="ou_h_charlie",
                ),
            ],
        },
        calls,
    )

    first = services.scan_auto_person_links(transport=transport)
    assert first["applied"] == 1
    assert first["blocked"] == 1
    assert services.person_link_status(case.actor, charlie.pk)["links"]["hr"]["state"] == "LINKED"
    assert services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == (
        "UNLINKED"
    )
    alice_item = PersonIdentityLinkItem.objects.filter(person=case.person).order_by("-pk").first()
    assert alice_item.classification == "BLOCKED"
    assert alice_item.error_code == "DUPLICATE_EMPLOYEE_NO"

    # Immediate second scan skips blocked Alice within cooldown (0 HTTP calls).
    calls_before = len(calls)
    second = services.scan_auto_person_links(transport=transport)
    assert second["state"] == "idle"
    assert len(calls) == calls_before

    # When HR fixes Alice's employee_no via save_person, on_commit queues auto-link.
    grant_operation(case.owner, "hr.edit_person")
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        hr_services.save_person(case.actor, {"employee_no": "E-001"}, person_id=case.person.pk)
    assert len(callbacks) == 1
    third = services.auto_link_people([case.person.pk], transport=transport)
    assert third["applied"] == 1
    assert services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == (
        "LINKED"
    )


def test_app_not_visible_uses_shorter_retry_cooldown(case, settings):
    settings.FEISHU_PERSON_AUTO_LINK_ENABLED = True
    _mark_linked(case, case.owner)
    settings.FEISHU_PERSON_AUTO_LINK_RETRY_SECONDS = 600
    calls = []
    users_by_app = {"granular-tests": [], "hr-tests": []}
    transport = _multi_directory_transport(users_by_app, calls)

    first = services.scan_auto_person_links(transport=transport)
    assert first["blocked"] == 1
    item = PersonIdentityLinkItem.objects.get(person=case.person)
    assert item.error_code == "APP_NOT_VISIBLE"

    # Within cooldown -> skipped.
    assert services.scan_auto_person_links(transport=transport)["state"] == "idle"

    # Once cooldown passes and Feishu scope exposes Alice, Beat scan auto-links her.
    PersonIdentityLinkItem.objects.filter(pk=item.pk).update(
        checked_at=timezone.now() - timedelta(minutes=15)
    )
    users_by_app["granular-tests"].append(
        _feishu_user(
            "granular-tests",
            user_id="u-alice",
            employee_no="E-001",
            name="Alice",
            open_id="ou_granular-tests",
        )
    )
    users_by_app["hr-tests"].append(
        _feishu_user(
            "hr-tests",
            user_id="u-alice",
            employee_no="E-001",
            name="Alice",
            open_id="ou_hr-tests",
        )
    )
    retried = services.scan_auto_person_links(transport=transport)
    assert retried["applied"] == 1
    assert services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == (
        "LINKED"
    )
