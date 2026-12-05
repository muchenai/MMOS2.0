"""Trusted resignation deadlines fence sessions, fresh decisions and deferred writes."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from granular_helpers import grant_operation
from modules.audit.models import AuditEvent
from modules.hr.models import Person, PersonnelChange
from modules.iam import services as iam
from modules.iam.models import LoginGrant, User, UserPersonLink
from modules.integration import services
from modules.integration.feishu.person_link_client import FeishuPersonLinkClient
from modules.integration.models import FeishuPersonMapping, PersonIdentityLinkBatch
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_approval_lifecycle_pipeline import process

pytestmark = pytest.mark.django_db


@pytest.fixture
def pipeline(request):
    # Transactional regression tests flush data-migration catalog rows on reuse-db.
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
    return request.getfixturevalue("lifecycle_pipeline")


def login_session(client, state):
    client.force_login(state["user"])
    session = client.session
    session["iam_identity_id"] = state["identity"].pk
    session["iam_auth_version"] = state["user"].auth_version
    session.set_expiry(2 * 24 * 60 * 60)
    session.save()


@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("administrator", ["ordinary", "staff", "superuser"])
@pytest.mark.parametrize("apply_due_worker", [False, True])
def test_deadline_denies_session_and_sso_without_waiting_for_worker(
    pipeline, client, settings, monkeypatch, linked, administrator, apply_due_worker
):
    settings.FEISHU_SSO_ENABLED = True
    if not linked:
        UserPersonLink.objects.filter(user=pipeline["user"]).delete()
    User.objects.filter(pk=pipeline["user"].pk).update(
        is_staff=administrator != "ordinary", is_superuser=administrator == "superuser"
    )
    login_session(client, pipeline)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at - timedelta(seconds=1))
    assert client.get("/api/v1/iam/session").json()["authenticated"] is True
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    if apply_due_worker:
        services.process_due_approval_changes()
        change.refresh_from_db()
        assert change.status == "APPLIED"
        pipeline["user"].refresh_from_db()
        pipeline["grant"].refresh_from_db()
        assert not pipeline["user"].is_active
        assert not pipeline["grant"].is_active
        assert pipeline["user"].auth_version == 2
        pipeline["identity"].refresh_from_db()
        assert pipeline["identity"].user_id == pipeline["user"].pk
        assert pipeline["identity"].is_active
        assert UserPersonLink.objects.filter(user=pipeline["user"]).exists() is linked
        assert (
            AuditEvent.objects.filter(
                action="access_disabled",
                actor=pipeline["authority"].principal,
                target_user=pipeline["user"],
            ).count()
            == 1
        )
        services.process_due_approval_changes()
        pipeline["user"].refresh_from_db()
        assert pipeline["user"].auth_version == 2
    assert client.get("/api/v1/iam/session").json()["authenticated"] is False
    with pytest.raises(iam.LoginRejected):
        iam.resolve_identity(
            SimpleNamespace(
                tenant_key=pipeline["grant"].tenant_key,
                employee_no=pipeline["person"].employee_no,
                open_id=pipeline["identity"].open_id,
            )
        )


@pytest.mark.parametrize("granular", [False, True])
@pytest.mark.parametrize("linked", [False, True])
def test_deadline_overrides_fresh_admin_permissions(pipeline, monkeypatch, granular, linked):
    from modules.iam.models import BusinessPermissionCutover

    if not linked:
        UserPersonLink.objects.filter(user=pipeline["user"]).delete()
    User.objects.filter(pk=pipeline["user"].pk).update(is_staff=True, is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    BusinessPermissionCutover.objects.update(mode="GRANULAR" if granular else "LEGACY")
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at - timedelta(seconds=1))
    assert iam.project_permission_scope(pipeline["user"], "annotation.view_project") == "all"
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.project_permission_scope(pipeline["user"], "annotation.view_project") == "none"
    assert not iam.project_reviewer_eligible(pipeline["user"])
    summary = iam.project_authorization_summary(pipeline["user"], granular=granular)
    assert set(summary["scopes"].values()) == {"none"}
    assert not summary["reviewer_eligible"]
    if granular:
        assert iam.business_permission_scope(pipeline["user"], "hr.edit_person") == "none"
        assert set(iam.business_authorization_summary(pipeline["user"])["scopes"].values()) == {
            "none"
        }
        assert iam.audit_permission_scope(pipeline["user"]) == "none"
        with pytest.raises(PermissionDenied):
            iam.business_read_scope(pipeline["user"], "hr.view_people")
        with pytest.raises(PermissionDenied):
            iam.require_company_business_permission(pipeline["user"], "hr.edit_person")


def test_deadline_denies_superuser_position_cost_access(pipeline, monkeypatch):
    from modules.payroll import services as payroll

    User.objects.filter(pk=pipeline["user"].pk).update(is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.person_access_ended(pipeline["user"].pk)
    with pytest.raises(PermissionDenied):
        payroll.position_cost_options(pipeline["user"])


def test_pending_resignation_retains_scoped_permissions_until_cutoff(pipeline, monkeypatch):
    grant_operation(pipeline["person"], "hr.view_people", "department")
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    pipeline["person"].refresh_from_db()
    assert pipeline["person"].employment_status == "LEAVING"
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at - timedelta(seconds=1))
    scope = iam.business_read_scope(pipeline["user"], "hr.view_people")
    assert set(scope.allow_departments) == {pipeline["person"].organization_id}
    assert Person.objects.filter(scope.people_filter(), pk=pipeline["person"].pk).exists()
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.business_permission_scope(pipeline["user"], "hr.view_people") == "none"
    with pytest.raises(PermissionDenied):
        iam.business_read_scope(pipeline["user"], "hr.view_people")
    change.refresh_from_db()
    assert change.status == "WAITING"


def test_deadline_denies_superuser_position_cost_mapping_preview_and_apply(pipeline, monkeypatch):
    from modules.payroll import services as payroll

    User.objects.filter(pk=pipeline["user"].pk).update(is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at - timedelta(seconds=1))
    preview = payroll.preview_position_cost_mapping(actor=pipeline["user"])
    payroll.apply_position_cost_mapping(actor=pipeline["user"], preview_digest=preview["digest"])
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.person_access_ended(pipeline["user"].pk)
    assert User.objects.get(pk=pipeline["user"].pk).is_active
    with pytest.raises(PermissionDenied):
        payroll.preview_position_cost_mapping(actor=pipeline["user"])
    with pytest.raises(PermissionDenied):
        payroll.apply_position_cost_mapping(
            actor=pipeline["user"], preview_digest=preview["digest"]
        )


@pytest.mark.parametrize("linked", [False, True])
def test_canceled_plan_does_not_end_access(pipeline, monkeypatch, linked):
    from dataclasses import replace

    if not linked:
        UserPersonLink.objects.filter(user=pipeline["user"]).delete()
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    pipeline["remote"]["detail"] = replace(pipeline["remote"]["detail"], status="CANCELED")
    process(ingest(*signed_request(event_id="canceled", status="CANCELED")))
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert not iam.person_access_ended(pipeline["user"].pk)


@pytest.mark.parametrize("conflict", ["tenant", "employee", "linked_person"])
def test_identity_conflict_blocks_revocation_without_cross_account_writes(
    pipeline, monkeypatch, conflict
):
    from modules.hr.models import Resignation

    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    if conflict == "linked_person":
        other = Person.objects.create(company=change.company, employee_no="OTHER", name="Other")
        UserPersonLink.objects.filter(user=pipeline["user"]).update(person=other)
    else:
        field = "tenant_key" if conflict == "tenant" else "employee_no"
        LoginGrant.objects.filter(pk=pipeline["grant"].pk).update(**{field: "CONFLICT"})
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.person_access_ended(pipeline["user"].pk)
    services.process_due_approval_changes()
    pipeline["user"].refresh_from_db()
    pipeline["person"].refresh_from_db()
    assert pipeline["user"].is_active
    assert pipeline["user"].auth_version == 1
    assert pipeline["person"].employment_status == "LEAVING"
    assert LoginGrant.objects.get(pk=pipeline["grant"].pk).is_active
    assert not Resignation.objects.exists()


def test_exact_tenant_employee_deadline_does_not_revoke_unrelated_accounts(pipeline, monkeypatch):
    UserPersonLink.objects.filter(user=pipeline["user"]).delete()
    others = []
    for index, (tenant, employee) in enumerate(
        [("another-tenant", "APPROVAL-001"), (pipeline["grant"].tenant_key, "OTHER")]
    ):
        user = User.objects.create(username=f"unrelated-{index}")
        LoginGrant.objects.create(user=user, tenant_key=tenant, employee_no=employee)
        others.append(user)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.person_access_ended(pipeline["user"].pk)
    assert all(not iam.person_access_ended(user.pk) for user in others)
    services.process_due_approval_changes()
    assert all(User.objects.get(pk=user.pk).is_active for user in others)
    assert all(LoginGrant.objects.get(user=user).is_active for user in others)


def test_unlinked_new_sso_is_denied_at_deadline(pipeline, monkeypatch):
    UserPersonLink.objects.filter(user=pipeline["user"]).delete()
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    with pytest.raises(iam.LoginRejected):
        iam.resolve_identity(
            SimpleNamespace(
                tenant_key=pipeline["grant"].tenant_key,
                employee_no=pipeline["person"].employee_no,
                open_id=pipeline["identity"].open_id,
            )
        )


def test_deadline_reloads_person_qualification_and_batch_reviewer_candidates(pipeline, monkeypatch):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    grant_operation(pipeline["person"], "hr.edit_person")
    assert iam.business_permission_scope(pipeline["user"], "hr.edit_person") == "all"
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.business_permission_scope(pipeline["user"], "hr.edit_person") == "none"
    assert iam.company_assignment_qualifications([pipeline["person"].pk]) == {
        pipeline["person"].pk: "PERSON_INELIGIBLE"
    }
    User.objects.filter(pk=pipeline["user"].pk).update(is_superuser=True)
    with CaptureQueriesContext(connection) as initial:
        assert iam.project_reviewer_candidates() == []
    for index in range(5):
        User.objects.create(username=f"ordinary-{index}")
    with CaptureQueriesContext(connection) as expanded:
        assert iam.project_reviewer_candidates() == []
    assert len(expanded) <= len(initial)


@pytest.mark.parametrize("during_read", [False, True])
def test_confirmed_worker_reauthorizes_at_deadline(pipeline, settings, monkeypatch, during_read):
    _person_link_at_deadline(pipeline, settings, monkeypatch, during_read=during_read)


def test_confirmed_worker_before_deadline_still_applies(pipeline, settings, monkeypatch):
    _person_link_at_deadline(pipeline, settings, monkeypatch, before_deadline=True)


def _person_link_at_deadline(
    pipeline, settings, monkeypatch, *, during_read=False, before_deadline=False
):
    settings.FEISHU_CLIENT_SECRET = "synthetic-test-only"
    settings.CELERY_TASK_ALWAYS_EAGER = False
    config = pipeline["config"]
    config.read_enabled = True
    config.save(update_fields=["read_enabled"])
    for code in (
        "hr.view_people",
        "hr.edit_person",
        "integration.view_sync",
        "integration.preview_sync",
        "integration.manage_mapping",
    ):
        grant_operation(pipeline["person"], code)
    target = Person.objects.create(company=config.company, employee_no="TARGET-001", name="Target")
    from modules.hr.services import resignation_effective_at

    cutoff = resignation_effective_at(timezone.localdate())
    monkeypatch.setattr(timezone, "now", lambda: cutoff - timedelta(minutes=1))
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    assert change.access_cutoff_at == cutoff
    candidate = dict(
        name=target.name,
        employee_no=target.employee_no,
        user_id="stable-target",
        open_id="ou_target",
        union_id=None,
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        department_labels=[],
        status="ACTIVE",
    )

    def response():
        return dict(
            candidates=[candidate],
            candidate=candidate,
            read_provenance=dict(
                pagination_complete=True,
                app_id=config.app_id,
                tenant_key=config.tenant.tenant_key,
                source="DIRECTORY",
                scope_digest="a" * 64,
                scope_rechecked=True,
                pages_read=1,
                requests_made=1,
                read_at=timezone.now().isoformat(),
            ),
        )

    monkeypatch.setattr(FeishuPersonLinkClient, "directory", lambda self: response())

    def read(self, user_id):
        result = response()
        if during_read:
            monkeypatch.setattr(timezone, "now", lambda: cutoff)
        return result

    monkeypatch.setattr(FeishuPersonLinkClient, "person", read)
    result = services.create_person_link_preview(
        pipeline["user"],
        person_ids=[target.pk],
        profiles=["login"],
        idempotency_key="deadline-preview",
    )
    services.read_person_link_preview(result["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=result["id"])
    assert batch.status == "READY"
    services.confirm_person_link_preview(
        pipeline["user"],
        batch.pk,
        version=batch.version,
        item_ids=list(batch.items.values_list("pk", flat=True)),
        idempotency_key="deadline-confirm",
    )
    if not during_read and not before_deadline:
        monkeypatch.setattr(timezone, "now", lambda: cutoff)
    services.execute_person_link_batch(batch.pk)
    batch.refresh_from_db()
    if before_deadline:
        assert batch.status == "SUCCEEDED"
        assert FeishuPersonMapping.objects.filter(person=target).exists()
    else:
        assert batch.status == "FAILED"
        assert batch.items.get().error_code == "PERMISSION_CHANGED"
        assert not FeishuPersonMapping.objects.filter(person=target).exists()
    change.refresh_from_db()
    assert change.status == "WAITING" and change.applied_at is None


@pytest.mark.parametrize(
    "kind,identity", [("MAPPING", "a" * 64), ("CUTOVER", "00000000-0000-0000-0000-000000000001")]
)
def test_deadline_denies_superuser_position_cost_identity_retry(
    pipeline, monkeypatch, kind, identity
):
    from modules.payroll import services as payroll

    User.objects.filter(pk=pipeline["user"].pk).update(is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert iam.person_access_ended(pipeline["user"].pk)
    with pytest.raises(PermissionDenied):
        payroll.retry_position_cost_identity_job(
            actor=pipeline["user"], kind=kind, identity=identity
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"status": "INACTIVE"},
        {"employment_status": "LEFT"},
        {"employment_status": "PENDING_ONBOARDING"},
        {"employment_status": "LEAVING"},
    ],
)
def test_inactive_or_non_employed_linked_person_blocked_from_session_sso_and_granular_perms(
    pipeline, client, settings, updates
):
    from modules.iam.models import BusinessPermissionCutover

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    settings.FEISHU_SSO_ENABLED = True
    grant_operation(pipeline["person"], "hr.view_people", "all")
    login_session(client, pipeline)
    assert client.get("/api/v1/iam/session").json()["authenticated"] is True
    assert iam.business_permission_scope(pipeline["user"], "hr.view_people") == "all"

    Person.objects.filter(pk=pipeline["person"].pk).update(**updates)
    assert client.get("/api/v1/iam/session").json()["authenticated"] is False
    with pytest.raises(iam.LoginRejected):
        iam.resolve_identity(
            SimpleNamespace(
                tenant_key=pipeline["grant"].tenant_key,
                employee_no=pipeline["person"].employee_no,
                open_id=pipeline["identity"].open_id,
            )
        )
    assert iam.business_permission_scope(pipeline["user"], "hr.view_people") == "none"

    # Linked superuser also loses access when its Person is deactivated / left.
    User.objects.filter(pk=pipeline["user"].pk).update(is_superuser=True)
    assert iam.business_permission_scope(pipeline["user"], "hr.view_people") == "none"
