"""Confirmed app identities commit per person, with fresh authorization and receipts."""

import uuid
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.models import LoginGrant, PermissionScope, User, UserPersonLink
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, PersonIdentityLinkBatch
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(request):
    # TransactionTestCase flush does not replay permission data migrations.
    # Restore catalog rows only; each test still grants its own actor explicitly.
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
    return request.getfixturevalue("preview_case")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("preview_upstream")


@pytest.fixture
def ready(case, upstream):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    batch = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="execution-preview",
    )
    services.read_person_link_preview(batch["id"])
    return PersonIdentityLinkBatch.objects.get(pk=batch["id"])


def confirm(case, batch, **kwargs):
    return services.confirm_person_link_preview(
        case.actor,
        batch.pk,
        version=batch.version,
        item_ids=list(batch.items.values_list("pk", flat=True)),
        idempotency_key="confirm-once",
        **kwargs,
    )


def test_confirm_does_not_provision_login_and_creates_verified_receipts(case, upstream, ready):
    before = (User.objects.count(), LoginGrant.objects.count(), UserPersonLink.objects.count())
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    assert (
        User.objects.count(),
        LoginGrant.objects.count(),
        UserPersonLink.objects.count(),
    ) == before
    assert set(FeishuPersonMapping.objects.values_list("open_id", flat=True)) == {
        "ou_granular-tests",
        "ou_hr-tests",
    }
    ready.refresh_from_db()
    assert ready.status == "SUCCEEDED"
    assert ready.items.get().execution_status == "APPLIED"
    status = services.person_link_status(case.actor, case.person.pk)
    assert status["links"]["hr"]["state"] == "LINKED"
    assert status["links"]["login"]["verified_at"]
    assert services.person_link_people(case.actor, hr_state="LINKED")["count"] == 1
    assert all(
        r.url.params.get("user_id_type") == "user_id"
        for r in upstream.calls
        if r.url.path.endswith("stable-one")
    )
    assert BusinessOperation.objects.filter(action="person_identity_link.applied").count() == 1


def test_confirm_and_execute_succeed_when_feishu_name_differs_from_local_name(case, upstream):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    upstream.mode = "name"
    preview = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="name-diff-exec",
    )
    services.read_person_link_preview(preview["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=preview["id"])
    assert batch.items.get().classification == "READY"
    confirm(case, batch)
    services.execute_person_link_batch(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "SUCCEEDED"
    assert batch.items.get().execution_status == "APPLIED"
    case.person.refresh_from_db()
    assert case.person.name == "Alice"
    status = services.person_link_status(case.actor, case.person.pk)
    assert status["links"]["login"]["state"] == "LINKED"
    assert status["links"]["hr"]["state"] == "LINKED"


@pytest.mark.parametrize("field,value", [("name", "Changed"), ("employee_no", "E-999")])
def test_confirm_rejects_changed_local_identity(case, ready, field, value):
    Person.objects.filter(pk=case.person.pk).update(**{field: value})
    with pytest.raises(HttpError) as error:
        confirm(case, ready)
    assert error.value.status_code == 409
    assert not FeishuPersonMapping.objects.exists()


def test_confirm_and_success_replay_are_idempotent_and_reauthorize(case, ready):
    confirm(case, ready)
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    services.execute_person_link_batch(ready.pk)
    confirm(case, ready)
    assert BusinessOperation.objects.filter(action="person_identity_link.confirmed").count() == 1
    assert BusinessOperation.objects.filter(action="feishu_mapping.saved").count() == 2
    PermissionScope.objects.filter(permission__codename="manage_mapping").delete()
    with pytest.raises(PermissionDenied):
        confirm(case, ready)


def test_revoke_before_worker_writes_nothing(case, ready):
    confirm(case, ready)
    PermissionScope.objects.filter(permission__codename="edit_person").delete()
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.exists()
    assert ready.items.get().error_code == "PERMISSION_CHANGED"


def test_second_app_conflict_rolls_back_first_app(case, upstream, ready):
    confirm(case, ready)

    def occupy():
        other = Person.objects.create(company=case.company, employee_no="OTHER", name="Other")
        FeishuPersonMapping.objects.create(
            app_id="granular-tests",
            tenant=case.tenant,
            person=other,
            open_id="ou_granular-tests",
            user_id="stable-one",
            employee_no_snapshot="OTHER",
        )

    upstream.during = occupy
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.filter(person=case.person).exists()
    assert not BusinessOperation.objects.filter(action="feishu_mapping.saved").exists()
    assert ready.items.get().execution_status == "FAILED"
    for config in case.configs.values():
        config.refresh_from_db()
        assert config.version == 1


@pytest.mark.parametrize("mode", ["name", "employee", "tenant", "stable"])
def test_execution_rechecks_exact_upstream_identity(case, upstream, ready, mode):
    confirm(case, ready)
    upstream.mode = mode
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.exists()
    assert ready.items.get().execution_status == "FAILED"


def test_worker_rechecks_permission_after_external_read(case, upstream, ready):
    confirm(case, ready)
    upstream.during = lambda: PermissionScope.objects.filter(
        permission__codename="edit_person"
    ).delete()
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.exists()


def test_expired_and_foreign_items_rejected(case, ready):
    with pytest.raises(HttpError):
        services.confirm_person_link_preview(
            case.actor, ready.pk, version=ready.version, item_ids=[999999], idempotency_key="other"
        )
    PersonIdentityLinkBatch.objects.filter(pk=ready.pk).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    with pytest.raises(HttpError):
        confirm(case, ready)


def test_history_checks_person_scope_before_pagination(case, ready):
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    data = services.person_link_history(case.actor, case.person.pk, limit=1)
    assert data["count"] == 3  # previewed, confirmed, applied
    assert len(data["items"]) == 1
    assert "stable-one" not in repr(data)
    with pytest.raises(Http404):
        services.person_link_history(case.actor, 999999)


def test_transient_failure_retries_are_bounded_and_recoverable(case, upstream, ready):
    confirm(case, ready)
    upstream.mode = "timeout"
    for _ in range(6):
        services.execute_person_link_batch(ready.pk)
    item = ready.items.get()
    assert item.attempt == 4
    assert item.execution_status == "FAILED"
    assert item.error_code == "READ_RETRIES_EXHAUSTED"
    assert not FeishuPersonMapping.objects.exists()


def test_linked_receipt_invalidated_by_mapping_or_person_change(case, ready):
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    FeishuPersonMapping.objects.filter(app_id="hr-tests").update(version=2)
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"]
        == "REVIEW_REQUIRED"
    )
    assert services.person_link_people(case.actor, hr_state="LINKED")["count"] == 0
    Person.objects.filter(pk=case.person.pk).update(name="Changed")
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["login"]["state"]
        == "LINKED"
    )
    Person.objects.filter(pk=case.person.pk).update(employee_no="E-CHANGED")
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["login"]["state"]
        == "REVIEW_REQUIRED"
    )


def test_existing_exact_mapping_is_unchanged_and_verified_without_mapping_audit(case, upstream):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    for config in case.configs.values():
        FeishuPersonMapping.objects.create(
            app_id=config.app_id,
            tenant=case.tenant,
            person=case.person,
            open_id="ou_" + config.app_id,
            user_id="stable-one",
            employee_no_snapshot="E-001",
        )
    batch = services.create_person_link_preview(
        case.actor, person_ids=[case.person.pk], profiles=["login", "hr"], idempotency_key="legacy"
    )
    services.read_person_link_preview(batch["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=batch["id"])
    confirm(case, batch)
    services.execute_person_link_batch(batch.pk)
    assert batch.items.get().execution_status == "UNCHANGED"
    assert set(FeishuPersonMapping.objects.values_list("version", flat=True)) == {1}
    assert not BusinessOperation.objects.filter(action="feishu_mapping.saved").exists()
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == "LINKED"
    )


def two_people(case):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    second = Person.objects.create(company=case.company, employee_no="E-002", name="Other")
    FeishuPersonMapping.objects.create(
        app_id="granular-tests",
        tenant=case.tenant,
        person=second,
        open_id="ou_granular-tests_two",
        user_id="stable-two",
        employee_no_snapshot="E-002",
    )
    data = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk, second.pk],
        profiles=["login", "hr"],
        idempotency_key="two-executions",
    )
    services.read_person_link_preview(data["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=data["id"])
    assert set(batch.items.values_list("classification", flat=True)) == {"READY"}
    return batch, second


@pytest.mark.parametrize("conflict", [False, True])
def test_each_person_commits_independently_and_own_revisions_do_not_expire_peers(
    case, upstream, conflict
):
    batch, second = two_people(case)
    baseline = (batch.authorization_revision, batch.config_versions)
    confirm(case, batch)
    if conflict:
        upstream.user_modes["stable-one"] = "employee"
    services.execute_person_link_batch(batch.pk)
    batch.refresh_from_db()
    assert batch.status == ("PARTIAL" if conflict else "SUCCEEDED")
    assert batch.items.get(person=second).execution_status == "APPLIED"
    assert FeishuPersonMapping.objects.filter(person=second).count() == 2
    assert (batch.authorization_revision, batch.config_versions) == baseline
    assert batch.execution_context["authorization_revision"] > batch.authorization_revision
    assert services.person_link_status(case.actor, second.pk)["links"]["hr"]["state"] == "LINKED"


@pytest.mark.parametrize("kind", ["config", "authorization", "actor"])
def test_external_revision_change_blocks_commit(case, upstream, ready, kind):
    confirm(case, ready)

    def change():
        if kind == "config":
            config = case.configs["hr"]
            config.version += 1
            config.save(update_fields=["version"])
        elif kind == "actor":
            User.objects.filter(pk=case.actor.pk).update(auth_version=case.actor.auth_version + 1)
        else:
            with transaction.atomic():
                iam.advance_authorization_revision()

    upstream.during = change
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.exists()
    assert ready.items.get().execution_status == "FAILED"


def test_same_app_alias_profiles_create_exactly_one_mapping(case, upstream, settings):
    settings.FEISHU_HR_APP_ID = settings.FEISHU_CLIENT_ID
    settings.FEISHU_HR_APP_SECRET = settings.FEISHU_CLIENT_SECRET
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    data = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="same-app",
    )
    services.read_person_link_preview(data["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=data["id"])
    confirm(case, batch)
    upstream.calls.clear()
    services.execute_person_link_batch(batch.pk)
    assert FeishuPersonMapping.objects.count() == 1
    assert len(upstream.calls) == 2  # one token and one exact stable-ID read
    case.configs["login"].refresh_from_db()
    assert case.configs["login"].version == 2
    item = batch.items.get()
    assert (
        item.execution_receipt["login"]["mapping_id"] == item.execution_receipt["hr"]["mapping_id"]
    )
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"] == "LINKED"
    )


def test_active_and_lost_leases_fence_duplicate_execution(case, upstream, ready):
    confirm(case, ready)
    item = ready.items.get()
    item.execution_status = "RUNNING"
    item.lease_token, item.lease_until = uuid.uuid4(), timezone.now() + timedelta(minutes=1)
    item.save()
    upstream.calls.clear()
    services.execute_person_link_batch(ready.pk)
    assert not upstream.calls
    item.lease_until = timezone.now() - timedelta(seconds=1)
    item.save()

    def steal():
        ready.items.update(lease_token=uuid.uuid4())

    upstream.during = steal
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.exists()
    ready.items.update(lease_until=timezone.now() - timedelta(seconds=1))
    services.execute_person_link_batch(ready.pk)
    assert FeishuPersonMapping.objects.count() == 2


def test_nested_worker_commits_peer_then_first_accepts_only_own_revision_advances(case, upstream):
    batch, _ = two_people(case)
    confirm(case, batch)
    upstream.during = lambda: services.execute_person_link_batch(batch.pk)
    services.execute_person_link_batch(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "SUCCEEDED"
    assert BusinessOperation.objects.filter(action="person_identity_link.applied").count() == 2


def test_commit_checks_local_identity_after_network(case, upstream, ready):
    confirm(case, ready)
    upstream.during = lambda: Person.objects.filter(pk=case.person.pk).update(name="Changed")
    services.execute_person_link_batch(ready.pk)
    assert not FeishuPersonMapping.objects.exists()


def test_confirmation_mismatched_replay_cannot_change_selection(case, ready):
    confirm(case, ready)
    with pytest.raises(HttpError) as error:
        services.confirm_person_link_preview(
            case.actor,
            ready.pk,
            version=ready.version,
            item_ids=list(ready.items.values_list("pk", flat=True)),
            idempotency_key="different",
        )
    assert error.value.status_code == 409


def test_lost_enqueue_is_terminal_and_requires_fresh_preview(case, ready, monkeypatch):
    from modules.integration.tasks import execute_person_link_batch_task

    def unavailable(*args, **kwargs):
        raise RuntimeError("synthetic broker outage")

    monkeypatch.setattr(execute_person_link_batch_task, "apply_async", unavailable)
    with transaction.atomic():
        confirm(case, ready)
        # Django test transaction does not commit callbacks; directly exercise the boundary.
    from modules.integration.use_cases.person_link_execution import _queue

    _queue(ready.pk)
    ready.refresh_from_db()
    assert ready.status == "FAILED"
    assert ready.error_code == "ENQUEUE_FAILED"
    services.execute_person_link_batch(ready.pk)
    ready.refresh_from_db()
    assert ready.status == "FAILED"
    assert ready.items.get().error_code == "ENQUEUE_FAILED"
    assert not FeishuPersonMapping.objects.exists()


@pytest.mark.parametrize("change", ["snapshot", "future_check"])
def test_receipt_requires_current_snapshot_and_trustworthy_check_time(case, ready, change):
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    if change == "snapshot":
        FeishuPersonMapping.objects.filter(app_id="hr-tests").update(employee_no_snapshot="WRONG")
    else:
        ready.items.update(checked_at=timezone.now() + timedelta(days=1))
    assert (
        services.person_link_status(case.actor, case.person.pk)["links"]["hr"]["state"]
        == "REVIEW_REQUIRED"
    )


def test_repeat_confirmation_does_not_requeue_active_lease(
    case, ready, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import execute_person_link_batch_task

    confirm(case, ready)
    ready.items.update(
        execution_status="RUNNING",
        lease_token=uuid.uuid4(),
        lease_until=timezone.now() + timedelta(minutes=1),
    )

    def no_duplicate(*args, **kwargs):
        raise AssertionError("Active lease must not be requeued")

    monkeypatch.setattr(execute_person_link_batch_task, "apply_async", no_duplicate)
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        confirm(case, ready)
    assert callbacks == []


def test_interrupted_final_attempt_is_finalized_by_expired_lease_recovery(
    case, upstream, ready, django_capture_on_commit_callbacks
):
    confirm(case, ready)
    ready.items.update(
        execution_status="RUNNING",
        attempt=4,
        lease_token=uuid.uuid4(),
        lease_until=timezone.now() + timedelta(minutes=1),
    )
    PersonIdentityLinkBatch.objects.filter(pk=ready.pk).update(status="RUNNING")
    upstream.calls.clear()
    services.execute_person_link_batch(ready.pk)  # immediate broker redelivery
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        confirm(case, ready)
    assert callbacks == []
    assert ready.items.get().execution_status == "RUNNING"
    assert not BusinessOperation.objects.filter(action="person_identity_link.failed").exists()
    ready.items.update(lease_until=timezone.now() - timedelta(seconds=1))
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        result = confirm(case, ready)
    assert result["status"] == "FAILED"
    assert callbacks == []
    item = ready.items.get()
    assert item.execution_status == "FAILED"
    assert item.error_code == "READ_RETRIES_EXHAUSTED"
    assert item.attempt == 4 and item.lease_token is None and item.lease_until is None
    services.execute_person_link_batch(ready.pk)
    confirm(case, ready)
    assert BusinessOperation.objects.filter(action="person_identity_link.failed").count() == 1
    assert not upstream.calls


@pytest.mark.parametrize("next_state", ["valid", "revoked", "expired"])
def test_worker_budget_continues_unclaimed_people_with_fresh_checks(
    case, upstream, monkeypatch, django_capture_on_commit_callbacks, next_state
):
    from modules.integration.feishu import person_link_client
    from modules.integration.tasks import execute_person_link_batch_task
    from modules.integration.use_cases import person_link_execution

    batch, second = two_people(case)
    confirm(case, batch)
    upstream.calls.clear()
    queued = []
    monkeypatch.setattr(
        execute_person_link_batch_task, "apply_async", lambda **kw: queued.append(kw)
    )

    def clock():
        return 91 if batch.items.filter(execution_status="APPLIED").exists() else 0

    monkeypatch.setattr(person_link_execution, "monotonic", clock)
    monkeypatch.setattr(person_link_client, "monotonic", clock)
    with django_capture_on_commit_callbacks(execute=True):
        services.execute_person_link_batch(batch.pk)
    assert batch.items.get(person=case.person).execution_status == "APPLIED"
    untouched = batch.items.get(person=second)
    assert untouched.execution_status == "PENDING" and untouched.attempt == 0
    assert len(queued) == 1 and queued[0]["countdown"] >= 1
    assert not any(r.url.path.endswith("stable-two") for r in upstream.calls)
    calls = len(upstream.calls)
    if next_state == "revoked":
        PermissionScope.objects.filter(permission__codename="edit_person").delete()
    elif next_state == "expired":
        PersonIdentityLinkBatch.objects.filter(pk=batch.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
    services.execute_person_link_batch(queued[0]["args"][0])
    batch.refresh_from_db()
    second_item = batch.items.get(person=second)
    if next_state == "valid":
        assert batch.status == "SUCCEEDED"
        assert second_item.execution_status == "APPLIED"
        assert second_item.attempt == 1
    else:
        assert batch.status == "PARTIAL"
        assert second_item.execution_status == "FAILED"
        assert second_item.error_code == (
            "PERMISSION_CHANGED" if next_state == "revoked" else "PREVIEW_EXPIRED"
        )
        assert len(upstream.calls) == calls
    assert batch.execution_context["continuation_count"] == 1


def test_mid_read_budget_exhaustion_defers_without_permanent_read_failure(
    case, upstream, ready, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.feishu import person_link_client
    from modules.integration.tasks import execute_person_link_batch_task
    from modules.integration.use_cases import person_link_execution

    confirm(case, ready)
    upstream.calls.clear()
    clock = [0]
    monkeypatch.setattr(person_link_execution, "monotonic", lambda: clock[0])
    monkeypatch.setattr(person_link_client, "monotonic", lambda: clock[0])
    queued = []
    monkeypatch.setattr(
        execute_person_link_batch_task, "apply_async", lambda **kw: queued.append(kw)
    )
    upstream.during = lambda: clock.__setitem__(0, 91)
    with django_capture_on_commit_callbacks(execute=True):
        services.execute_person_link_batch(ready.pk)
    item = ready.items.get()
    assert item.execution_status == "PENDING"
    assert item.attempt == 1 and item.lease_token is None
    assert not FeishuPersonMapping.objects.exists()
    assert not BusinessOperation.objects.filter(action="person_identity_link.failed").exists()
    assert len(queued) == 1
    services.execute_person_link_batch(queued[0]["args"][0])
    assert ready.items.get().execution_status == "APPLIED"
    assert ready.items.get().attempt == 2


def test_budget_continuations_are_durably_bounded_without_http_or_busy_loop(
    case, upstream, ready, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import execute_person_link_batch_task
    from modules.integration.use_cases import person_link_execution

    confirm(case, ready)
    upstream.calls.clear()
    ticks = iter(range(0, 10000, 91))
    monkeypatch.setattr(person_link_execution, "monotonic", lambda: next(ticks))
    queued = []
    monkeypatch.setattr(
        execute_person_link_batch_task, "apply_async", lambda **kw: queued.append(kw)
    )
    for _ in range(6):
        with django_capture_on_commit_callbacks(execute=True):
            services.execute_person_link_batch(ready.pk)
    assert len(queued) == 4
    assert all(q["countdown"] >= 1 for q in queued)
    saved = PersonIdentityLinkBatch.objects.get(pk=ready.pk)
    assert saved.status == "FAILED"
    assert saved.execution_context["continuation_count"] == 4
    assert ready.items.get().error_code == "EXECUTION_BUDGET_EXHAUSTED"
    assert ready.items.get().attempt == 0
    assert BusinessOperation.objects.filter(action="person_identity_link.failed").count() == 1
    assert not upstream.calls


def test_permanent_read_failed_is_not_retried_as_deadline_exhaustion(
    case, upstream, ready, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.feishu.person_link_client import FeishuPersonLinkClient

    confirm(case, ready)
    monkeypatch.setattr(FeishuPersonLinkClient, "MAX_REQUESTS", 1)
    with django_capture_on_commit_callbacks(execute=True):
        services.execute_person_link_batch(ready.pk)
    calls = len(upstream.calls)
    services.execute_person_link_batch(ready.pk)
    assert len(upstream.calls) == calls
    item = ready.items.get()
    assert item.execution_status == "FAILED"
    assert item.error_code == "READ_FAILED" and item.attempt == 1
    assert BusinessOperation.objects.filter(action="person_identity_link.failed").count() == 1


def test_budget_continuation_broker_failure_preserves_success_and_terminalizes_pending(
    case, upstream, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.feishu import person_link_client
    from modules.integration.tasks import execute_person_link_batch_task
    from modules.integration.use_cases import person_link_execution

    batch, second = two_people(case)
    expires_at = batch.expires_at
    confirm(case, batch)

    def clock():
        return 91 if batch.items.filter(execution_status="APPLIED").exists() else 0

    monkeypatch.setattr(person_link_execution, "monotonic", clock)
    monkeypatch.setattr(person_link_client, "monotonic", clock)

    def unavailable(**kwargs):
        raise RuntimeError("synthetic broker outage")

    monkeypatch.setattr(execute_person_link_batch_task, "apply_async", unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        services.execute_person_link_batch(batch.pk)
    saved = PersonIdentityLinkBatch.objects.get(pk=batch.pk)
    assert saved.status == "PARTIAL" and saved.error_code == "ENQUEUE_FAILED"
    assert saved.items.get(person=second).execution_status == "FAILED"
    assert saved.items.get(person=second).error_code == "ENQUEUE_FAILED"
    assert saved.items.get(person=second).attempt == 0
    assert saved.expires_at == expires_at
    queued = []
    monkeypatch.setattr(
        execute_person_link_batch_task, "apply_async", lambda **kw: queued.append(kw)
    )
    with django_capture_on_commit_callbacks(execute=True):
        confirm(case, batch)
    assert queued == []
    services.execute_person_link_batch(batch.pk)
    saved.refresh_from_db()
    assert saved.status == "PARTIAL" and saved.expires_at == expires_at
    assert saved.items.get(person=case.person).execution_status == "APPLIED"
    assert FeishuPersonMapping.objects.filter(person=case.person).count() == 2
    assert not FeishuPersonMapping.objects.filter(person=second, app_id="hr-tests").exists()
    assert BusinessOperation.objects.filter(action="feishu_mapping.saved").count() == 2
    assert BusinessOperation.objects.filter(action="person_identity_link.failed").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_apply_each_person_once(case, upstream, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock, get_ident

    import httpx
    from django.db import close_old_connections

    batch, _ = two_people(case)
    confirm(case, batch)
    gate, network_gate, lock = Barrier(2), Barrier(2), Lock()
    seen = set()
    original = httpx.Client

    def client(*args, **kwargs):
        instance = original(*args, **kwargs)
        send = instance.send

        def synchronized(request, **options):
            first = False
            if request.method == "GET" and request.url.path.rsplit("/", 1)[-1] in {
                "stable-one",
                "stable-two",
            }:
                with lock:
                    first = get_ident() not in seen
                    seen.add(get_ident())
            if first:
                network_gate.wait(timeout=10)
            return send(request, **options)

        instance.send = synchronized
        return instance

    monkeypatch.setattr(httpx, "Client", client)

    def run():
        close_old_connections()
        try:
            gate.wait(timeout=10)
            services.execute_person_link_batch(batch.pk)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: run(), range(2)))
    batch.refresh_from_db()
    assert batch.status == "SUCCEEDED"
    assert FeishuPersonMapping.objects.count() == 4
    assert set(batch.items.values_list("attempt", flat=True)) == {1}
    assert BusinessOperation.objects.filter(action="feishu_mapping.saved").count() == 3
    assert BusinessOperation.objects.filter(action="person_identity_link.applied").count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_confirmation_records_one_confirmation(case, upstream):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    data = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="threaded-confirm",
    )
    services.read_person_link_preview(data["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=data["id"])
    gate = Barrier(2)

    def run():
        close_old_connections()
        try:
            gate.wait(timeout=10)
            return confirm(case, batch)["id"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: run(), range(2))) == [batch.pk, batch.pk]
    assert BusinessOperation.objects.filter(action="person_identity_link.confirmed").count() == 1
