"""Verified HR receipts refresh only local observed subjects, without HR execution."""

import json
from datetime import timedelta

import httpx
import pytest
from django.utils import timezone

from modules.hr.models import PersonnelChange
from modules.integration import services
from modules.integration.feishu.approval_client import FeishuApprovalClient
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import ApprovalDisplayMetadata, ApprovalEvidence
from test_hr_display import event
from test_person_link_execution import case as execution_case  # noqa: F401
from test_person_link_execution import confirm
from test_person_link_execution import ready as execution_ready  # noqa: F401
from test_person_link_execution import upstream as execution_upstream  # noqa: F401
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db
CODE = MAPPINGS["RESIGNATION"].approval_code
REAL_HTTP_CLIENT = httpx.Client


@pytest.fixture
def case(request):
    return request.getfixturevalue("execution_case")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("execution_upstream")


@pytest.fixture
def ready(request):
    return request.getfixturevalue("execution_ready")


@pytest.fixture
def linked(case, ready, settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    case.config = case.configs["hr"]
    case.config.refresh_from_db()
    ready.refresh_from_db()
    return case, ready.items.get()


def approval_reads(monkeypatch, *, subjects=None, failure=False, during=None, code=CODE):
    subjects, reads = subjects or {}, []
    monkeypatch.setattr(httpx, "Client", REAL_HTTP_CLIENT)

    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        instance = request.url.path.rsplit("/", 1)[-1]
        reads.append(instance)
        if during:
            during()
        if failure:
            raise httpx.ReadTimeout("private", request=request)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": dict(
                    instance_code=instance,
                    approval_code=code,
                    status="APPROVED",
                    reverted=False,
                    open_id=subjects.get(instance, "ou_hr-tests"),
                    serial_number="202610190001",
                    form=json.dumps(
                        []
                        if code == CODE
                        else [
                            {
                                "id": MAPPINGS["POSITION_TRANSFER"].subject_widget_id,
                                "type": "contact",
                                "open_ids": subjects.get(instance, []),
                                "value": [],
                            }
                        ]
                    ),
                ),
            },
        )

    real_client = FeishuApprovalClient
    monkeypatch.setattr(
        "modules.integration.use_cases.approval_display_metadata.FeishuApprovalClient",
        lambda **kwargs: real_client(httpx.MockTransport(respond)),
    )
    return reads


def test_refresh_matches_verified_subject_once_and_never_executes_hr(linked, monkeypatch):
    r, item = linked
    matching = event(r)
    unrelated = event(r, instance="unrelated")
    reads = approval_reads(monkeypatch, subjects={"unrelated": "ou_other"})
    before = (ApprovalEvidence.objects.count(), PersonnelChange.objects.count())
    services.refresh_person_link_approvals(item.pk)
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.source_event_id == matching.pk
    assert projection.person_mapping.person_id == r.person.pk
    assert projection.person_mapping.person.name == "Alice"
    assert projection.person_mapping.person.employee_no == "E-001"
    assert not ApprovalDisplayMetadata.objects.filter(source_event=unrelated).exists()
    assert sorted(reads) == ["synthetic-instance", "unrelated"]
    assert (ApprovalEvidence.objects.count(), PersonnelChange.objects.count()) == before
    item.refresh_from_db()
    assert item.display_refresh_status == "SUCCEEDED"


def test_refresh_pages_twenty_and_keeps_cursor_high_watermark(linked, monkeypatch):
    r, item = linked
    for number in range(23):
        event(r, instance=f"page-{number}")
    reads = approval_reads(monkeypatch)
    services.refresh_person_link_approvals(item.pk)
    assert len(reads) == 20
    item.refresh_from_db()
    assert item.display_refresh_status == "PENDING"
    assert item.display_refresh_context["cursor"] > 0
    event(r, instance="arrived-after-start")
    services.refresh_person_link_approvals(item.pk)
    assert len(reads) == 23
    assert "arrived-after-start" not in reads
    item.refresh_from_db()
    assert item.display_refresh_status == "SUCCEEDED"
    services.refresh_person_link_approvals(item.pk)
    assert len(reads) == 23


def test_refresh_failure_is_durable_bounded_and_preserves_binding(linked, monkeypatch):
    r, item = linked
    event(r)
    reads = approval_reads(monkeypatch, failure=True)
    for _ in range(6):
        services.refresh_person_link_approvals(item.pk)
    item.refresh_from_db()
    assert item.display_refresh_status == "FAILED"
    assert item.execution_status == "APPLIED"
    assert len(reads) == 4
    assert item.display_refresh_context["error_code"] == "approval_read_unavailable"
    assert services.person_link_status(r.actor, r.person.pk)["links"]["hr"]["state"] == "LINKED"
    assert not ApprovalDisplayMetadata.objects.exists()


@pytest.mark.parametrize("change", ["mapping", "person", "config", "receipt"])
def test_refresh_rejects_stale_or_unverified_identity(linked, monkeypatch, change):
    r, item = linked
    event(r)
    if change == "mapping":
        mapping = r.person.feishu_mappings.filter(app_id="hr-tests").get()
        mapping.version += 1
        mapping.save()
    elif change == "person":
        r.person.employee_no = "E-CHANGED"
        r.person.save()
    elif change == "config":
        r.config.read_enabled = False
        r.config.save()
    else:
        item.executed_at = timezone.now() + timedelta(days=1)
        item.save()
    reads = approval_reads(monkeypatch)
    services.refresh_person_link_approvals(item.pk)
    assert reads == []
    assert not ApprovalDisplayMetadata.objects.exists()


def test_refresh_allows_local_name_change_when_employee_no_unchanged(linked, monkeypatch):
    r, item = linked
    matching = event(r)
    r.person.name = "Renamed Locally"
    r.person.save(update_fields=["name"])
    reads = approval_reads(monkeypatch)
    services.refresh_person_link_approvals(item.pk)
    assert reads == ["synthetic-instance"]
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.source_event_id == matching.pk
    assert projection.person_mapping.person_id == r.person.pk
    item.refresh_from_db()
    assert item.display_refresh_status == "SUCCEEDED"


def test_refresh_broker_failure_does_not_rollback_mapping(
    case, ready, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import refresh_person_link_approvals_task

    def fail(*args, **kwargs):
        raise RuntimeError("private broker failure")

    monkeypatch.setattr(refresh_person_link_approvals_task, "delay", fail)
    confirm(case, ready)
    with django_capture_on_commit_callbacks(execute=True):
        services.execute_person_link_batch(ready.pk)
    item = ready.items.get()
    assert item.execution_status == "APPLIED"
    assert item.display_refresh_status == "FAILED"
    assert item.display_refresh_context["error_code"] == "queue_unavailable"
    assert r"private" not in repr(item.display_refresh_context)


def test_legacy_put_with_exact_successful_receipt_is_noop(linked):
    from modules.audit.models import BusinessOperation
    from modules.integration.models import FeishuPersonMapping

    r, item = linked
    config = r.configs["login"]
    config.refresh_from_db()
    mapping = FeishuPersonMapping.objects.get(person=r.person, app_id=config.app_id)
    before = (mapping.version, config.version, BusinessOperation.objects.count())
    result = services.save_directory_mapping(
        r.actor,
        config.pk,
        "persons",
        r.person.pk,
        dict(
            preview_item_id=item.pk,
            preview_version=item.batch.version,
            target_version=r.person.assignment_version,
            config_version=config.version,
            expected_version=mapping.version,
            open_id=mapping.open_id,
            user_id=mapping.user_id,
            union_id=mapping.union_id,
            employee_no=r.person.employee_no,
        ),
    )
    mapping.refresh_from_db()
    config.refresh_from_db()
    assert result["id"] == mapping.pk
    assert (mapping.version, config.version, BusinessOperation.objects.count()) == before


@pytest.mark.parametrize("change", ["version", "identity", "owner", "permission", "config"])
def test_legacy_verified_noop_rechecks_receipt_identity_and_authority(linked, change):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from ninja.errors import HttpError

    from modules.iam.models import PermissionScope, User
    from modules.integration.models import FeishuPersonMapping

    r, item = linked
    config = r.configs["login"]
    config.refresh_from_db()
    mapping = FeishuPersonMapping.objects.get(person=r.person, app_id=config.app_id)
    data = dict(
        preview_item_id=item.pk,
        preview_version=item.batch.version,
        target_version=r.person.assignment_version,
        config_version=config.version,
        expected_version=mapping.version,
        open_id=mapping.open_id,
        user_id=mapping.user_id,
        union_id=mapping.union_id,
        employee_no=r.person.employee_no,
    )
    if change == "version":
        data["preview_version"] += 1
    elif change == "identity":
        data["open_id"] = "ou_replacement"
    elif change == "owner":
        item.batch.actor = User.objects.create_user(username="foreign")
        item.batch.save()
    elif change == "permission":
        PermissionScope.objects.filter(permission__codename="edit_person").delete()
    else:
        config.read_enabled = False
        config.save()
    with pytest.raises((HttpError, PermissionDenied, Http404)):
        services.save_directory_mapping(r.actor, config.pk, "persons", r.person.pk, data)
    mapping.refresh_from_db()
    assert mapping.open_id == "ou_granular-tests"


def test_refresh_lost_lease_cannot_write_metadata(linked, monkeypatch):
    r, item = linked
    event(r)

    def lose_lease():
        item.refresh_from_db()
        item.display_refresh_context["token"] = "replacement-worker"
        item.save()

    approval_reads(monkeypatch, during=lose_lease)
    services.refresh_person_link_approvals(item.pk)
    assert not ApprovalDisplayMetadata.objects.exists()


def test_refresh_rechecks_basis_after_read_and_does_not_write_stale_subject(linked, monkeypatch):
    r, item = linked
    event(r)

    def change_person():
        r.person.employee_no = "E-CHANGED"
        r.person.save()

    reads = approval_reads(monkeypatch, during=change_person)
    services.refresh_person_link_approvals(item.pk)
    assert len(reads) == 1
    assert not ApprovalDisplayMetadata.objects.exists()
    item.refresh_from_db()
    assert item.display_refresh_status == "FAILED"


def test_refresh_ambiguous_contact_never_falls_back_to_initiator(linked, monkeypatch):
    r, item = linked
    code = MAPPINGS["POSITION_TRANSFER"].approval_code
    event(r, approval_code=code)
    approval_reads(
        monkeypatch, code=code, subjects={"synthetic-instance": ["ou_hr-tests", "ou_other"]}
    )
    services.refresh_person_link_approvals(item.pk)
    assert not ApprovalDisplayMetadata.objects.exists()


def test_refresh_checks_only_latest_local_event_and_ignores_other_tenants(linked, monkeypatch):
    from modules.integration.models import FeishuTenant

    r, item = linked
    event(r)
    latest = event(r, version=200)
    event(r, instance="foreign-tenant", tenant=FeishuTenant.objects.create(tenant_key="foreign"))
    event(r, instance="foreign-app", app_id="unverified-app")
    reads = approval_reads(monkeypatch)
    services.refresh_person_link_approvals(item.pk)
    assert reads == ["synthetic-instance"]
    assert ApprovalDisplayMetadata.objects.get().source_event_id == latest.pk


def test_refresh_never_reads_preexisting_other_person_projection(linked, monkeypatch):
    from modules.hr.models import Person
    from modules.integration.models import FeishuPersonMapping

    r, item = linked
    row = event(r, instance="other-person")
    other = Person.objects.create(company=r.company, employee_no="OTHER", name="Other")
    mapping = FeishuPersonMapping.objects.create(
        person=other,
        app_id=r.config.app_id,
        tenant=r.tenant,
        open_id="ou_other",
        employee_no_snapshot="OTHER",
    )
    ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=row.instance_code,
        approval_code=row.approval_code,
        source_event=row,
        source_event_version=row.event_version,
        person_mapping=mapping,
        mapping_version=1,
        status="READ",
    )
    before = list(ApprovalDisplayMetadata.objects.values())
    reads = approval_reads(monkeypatch)
    services.refresh_person_link_approvals(item.pk)
    assert reads == []
    assert list(ApprovalDisplayMetadata.objects.values()) == before


def test_verified_refresh_rebuilds_previously_exhausted_metadata(linked, monkeypatch):
    r, item = linked
    row = event(r)
    ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=row.instance_code,
        approval_code=row.approval_code,
        source_event=row,
        source_event_version=row.event_version,
        status="FAILED",
        attempt_count=4,
        error_code="approval_read_unavailable",
    )
    reads = approval_reads(monkeypatch)
    services.refresh_person_link_approvals(item.pk)
    projection = ApprovalDisplayMetadata.objects.get()
    assert reads == ["synthetic-instance"]
    assert projection.status == "READ"
    assert projection.person_mapping.person_id == r.person.pk


def test_refresh_yields_before_lease_expiry_and_resumes_cursor(linked, monkeypatch):
    from modules.integration.use_cases import person_link_refresh

    r, item = linked
    for number in range(3):
        event(r, instance=f"budget-{number}")
    clock = [0]
    monkeypatch.setattr(person_link_refresh, "monotonic", lambda: clock[0], raising=False)
    reads = approval_reads(monkeypatch, during=lambda: clock.__setitem__(0, clock[0] + 91))
    services.refresh_person_link_approvals(item.pk)
    assert reads == ["budget-0"]
    item.refresh_from_db()
    assert item.display_refresh_status == "PENDING"
    services.refresh_person_link_approvals(item.pk)
    assert reads == ["budget-0", "budget-1"]


def test_refresh_no_progress_budget_cannot_enqueue_forever(linked, monkeypatch):
    from modules.integration.use_cases import person_link_refresh

    r, item = linked
    event(r)
    clock = [0]

    def elapsed_budget():
        clock[0] += 91
        return clock[0]

    monkeypatch.setattr(person_link_refresh, "monotonic", elapsed_budget)
    reads = approval_reads(monkeypatch)
    for _ in range(6):
        services.refresh_person_link_approvals(item.pk)
    item.refresh_from_db()
    assert reads == []
    assert item.display_refresh_status == "FAILED"
    assert item.display_refresh_context["attempt"] == 4


def test_login_only_confirmation_does_not_request_hr_refresh(
    case, upstream, monkeypatch, django_capture_on_commit_callbacks
):
    from granular_helpers import grant_operation
    from modules.integration.models import PersonIdentityLinkBatch
    from modules.integration.tasks import refresh_person_link_approvals_task

    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    result = services.create_person_link_preview(
        case.actor, person_ids=[case.person.pk], profiles=["login"], idempotency_key="login-only"
    )
    services.read_person_link_preview(result["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=result["id"])
    confirm(case, batch)
    queued = []
    monkeypatch.setattr(refresh_person_link_approvals_task, "delay", queued.append)
    with django_capture_on_commit_callbacks(execute=True):
        services.execute_person_link_batch(batch.pk)
    item = batch.items.get()
    assert item.execution_status == "APPLIED"
    assert item.display_refresh_status == "NOT_REQUESTED"
    assert queued == []


def test_selected_hr_alias_refreshes_once_from_explicit_hr_receipt(
    case, upstream, settings, monkeypatch
):
    from granular_helpers import grant_operation
    from modules.integration.models import PersonIdentityLinkBatch

    settings.FEISHU_HR_APP_ID = "granular-tests"
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    result = services.create_person_link_preview(
        case.actor,
        person_ids=[case.person.pk],
        profiles=["login", "hr"],
        idempotency_key="aliased-refresh",
    )
    services.read_person_link_preview(result["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=result["id"])
    confirm(case, batch)
    services.execute_person_link_batch(batch.pk)
    case.config = case.configs["login"]
    case.config.refresh_from_db()
    event(case)
    item = batch.items.get()
    assert (
        item.execution_receipt["hr"]["mapping_id"] == item.execution_receipt["login"]["mapping_id"]
    )
    reads = approval_reads(monkeypatch, subjects={"synthetic-instance": "ou_granular-tests"})
    services.refresh_person_link_approvals(item.pk)
    assert reads == ["synthetic-instance"]
    assert ApprovalDisplayMetadata.objects.get().person_mapping.person_id == case.person.pk


def test_binding_refreshes_existing_unmatched_projection_without_changing_observation(
    case, ready, settings, monkeypatch
):
    from modules.integration.models import IntegrationInboxEvent

    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    case.config = case.configs["hr"]
    row = event(case)
    ApprovalDisplayMetadata.objects.create(
        config=case.config,
        config_version=case.config.version,
        instance_code=row.instance_code,
        approval_code=row.approval_code,
        source_event=row,
        source_event_version=row.event_version,
        status="READ",
        read_at=timezone.now(),
    )
    observation = list(IntegrationInboxEvent.objects.values())
    confirm(case, ready)
    services.execute_person_link_batch(ready.pk)
    approval_reads(monkeypatch)
    services.refresh_person_link_approvals(ready.items.get().pk)
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.person_mapping.person_id == case.person.pk
    assert projection.config_version == 2
    assert list(IntegrationInboxEvent.objects.values()) == observation
    assert not ApprovalEvidence.objects.exists()
    assert not PersonnelChange.objects.exists()


def test_active_lease_redelivery_recovers_at_expiry_once_without_resetting_cursor(
    linked, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.audit.models import BusinessOperation
    from modules.integration.tasks import refresh_person_link_approvals_task
    from modules.integration.use_cases import person_link_refresh

    r, item = linked
    first = event(r, instance="already-inspected")
    second = event(r, instance="recover-subject")
    clock = [timezone.now()]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    claim = person_link_refresh._claim(item.pk)
    assert claim is not None
    item.refresh_from_db()
    item.display_refresh_context["cursor"] = first.pk
    item.save()
    original = dict(item.display_refresh_context)
    event(r, instance="received-after-claim")
    reads = approval_reads(monkeypatch)
    deliveries = []
    monkeypatch.setattr(
        refresh_person_link_approvals_task,
        "apply_async",
        lambda *, args, countdown: deliveries.append((args, countdown)),
    )
    before_audit = BusinessOperation.objects.count()
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(3):
            services.refresh_person_link_approvals(item.pk)
    assert len(deliveries) == 1
    assert deliveries[0][0] == [item.pk]
    assert deliveries[0][1] == 121
    assert reads == []
    item.refresh_from_db()
    assert item.display_refresh_context["attempt"] == 1
    assert item.display_refresh_context["cursor"] == original["cursor"]
    assert item.display_refresh_context["ceiling"] == original["ceiling"]
    assert item.display_refresh_context["check_version"] == original["check_version"]
    clock[0] += timedelta(seconds=121)
    refresh_person_link_approvals_task.apply(args=deliveries[0][0], throw=True)
    assert reads == ["recover-subject"]
    assert ApprovalDisplayMetadata.objects.get().source_event_id == second.pk
    item.refresh_from_db()
    assert item.display_refresh_status == "SUCCEEDED"
    assert item.display_refresh_context["attempt"] == 2
    assert BusinessOperation.objects.count() == before_audit


def test_recovery_publish_failure_is_observable_and_preserves_mapping(
    linked, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import refresh_person_link_approvals_task
    from modules.integration.use_cases import person_link_refresh

    r, item = linked
    event(r)
    person_link_refresh._claim(item.pk)
    reads = approval_reads(monkeypatch)

    def unavailable(**kwargs):
        raise RuntimeError("private broker text")

    monkeypatch.setattr(refresh_person_link_approvals_task, "apply_async", unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        services.refresh_person_link_approvals(item.pk)
    item.refresh_from_db()
    assert item.display_refresh_status == "FAILED"
    assert item.display_refresh_context["error_code"] == "queue_unavailable"
    assert item.execution_status == "APPLIED"
    assert "private" not in repr(item.display_refresh_context)
    assert reads == []
    assert services.person_link_status(r.actor, r.person.pk)["links"]["hr"]["state"] == "LINKED"


@pytest.mark.parametrize("change", ["exhausted", "config", "receipt"])
def test_delayed_recovery_keeps_attempt_cap_and_current_verified_basis(
    linked, monkeypatch, django_capture_on_commit_callbacks, change
):
    from modules.integration.tasks import refresh_person_link_approvals_task
    from modules.integration.use_cases import person_link_refresh

    r, item = linked
    event(r)
    clock = [timezone.now()]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    person_link_refresh._claim(item.pk)
    deliveries = []
    monkeypatch.setattr(
        refresh_person_link_approvals_task,
        "apply_async",
        lambda *, args, countdown: deliveries.append(args),
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.refresh_person_link_approvals(item.pk)
    assert len(deliveries) == 1
    item.refresh_from_db()
    if change == "exhausted":
        item.display_refresh_context["attempt"] = 4
        item.save()
    elif change == "config":
        r.config.read_enabled = False
        r.config.save()
    else:
        item.execution_receipt = {}
        item.save()
    reads = approval_reads(monkeypatch)
    clock[0] += timedelta(seconds=121)
    refresh_person_link_approvals_task.apply(args=deliveries[0], throw=True)
    item.refresh_from_db()
    assert item.display_refresh_status == "FAILED"
    assert reads == []
    assert item.display_refresh_context["attempt"] <= 4


def test_unpublished_recovery_callback_does_not_suppress_next_redelivery(
    linked, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import refresh_person_link_approvals_task
    from modules.integration.use_cases import person_link_refresh

    r, item = linked
    event(r)
    clock = [timezone.now()]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    person_link_refresh._claim(item.pk)
    deliveries = []
    monkeypatch.setattr(
        refresh_person_link_approvals_task,
        "apply_async",
        lambda *, args, countdown: deliveries.append(args),
    )
    # Simulate process loss after DB commit but before its on-commit publisher.
    with django_capture_on_commit_callbacks(execute=False) as discarded:
        services.refresh_person_link_approvals(item.pk)
    assert len(discarded) == 1
    assert deliveries == []
    item.refresh_from_db()
    assert "recovery_token" not in item.display_refresh_context
    with django_capture_on_commit_callbacks(execute=True):
        services.refresh_person_link_approvals(item.pk)
    assert len(deliveries) == 1
    reads = approval_reads(monkeypatch)
    clock[0] += timedelta(seconds=121)
    refresh_person_link_approvals_task.apply(args=deliveries[0], throw=True)
    item.refresh_from_db()
    assert item.display_refresh_status == "SUCCEEDED"
    assert reads == ["synthetic-instance"]


def test_worker_expiring_during_read_automatically_continues_after_lease(
    linked, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import refresh_person_link_approvals_task

    r, item = linked
    event(r)
    clock = [timezone.now()]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    expired = [False]

    def expire_first_read():
        if not expired[0]:
            clock[0] += timedelta(seconds=121)
            expired[0] = True

    reads = approval_reads(monkeypatch, during=expire_first_read)
    deliveries = []
    monkeypatch.setattr(
        refresh_person_link_approvals_task,
        "apply_async",
        lambda *, args, countdown: deliveries.append((args, countdown)),
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.refresh_person_link_approvals(item.pk)
    assert not ApprovalDisplayMetadata.objects.exists()
    assert deliveries == [([item.pk], 1)]
    clock[0] += timedelta(seconds=2)
    refresh_person_link_approvals_task.apply(args=deliveries[0][0], throw=True)
    item.refresh_from_db()
    assert item.display_refresh_status == "SUCCEEDED"
    assert item.display_refresh_context["attempt"] == 2
    assert reads == ["synthetic-instance", "synthetic-instance"]
    assert ApprovalDisplayMetadata.objects.count() == 1
