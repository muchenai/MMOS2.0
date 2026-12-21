"""迟到审批：区分启用前存量与运行期迟到，并支持人工放行。"""

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.hr.models import (
    EmploymentAssignment,
    Person,
    PersonnelChange,
    ProbationConversion,
)
from modules.hr.use_cases import approval_changes as changes
from modules.iam.models import IntegrationAuthorityGrant
from modules.integration.models import (
    ApprovalEvidence,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.organization.models import Organization

BJ = ZoneInfo("Asia/Shanghai")
PAST_EFFECTIVE = datetime(2026, 11, 10, tzinfo=BJ)


def _evidence(occurred_at, started_at):
    policy = SimpleNamespace(started_at=started_at)
    job = SimpleNamespace(policy=policy)
    event = SimpleNamespace(execution_job_id=1, execution_job=job, approval_created_at=occurred_at)
    return SimpleNamespace(event=event)


def test_runtime_late_arrival_is_rejudged():
    started = datetime(2026, 11, 1, tzinfo=BJ)
    evidence = _evidence(started + timedelta(hours=1), started)
    assert changes.classify_late_arrival(evidence) == "runtime_late"


def test_arrival_before_activation_stays_backfill():
    started = datetime(2026, 11, 1, tzinfo=BJ)
    evidence = _evidence(started - timedelta(minutes=1), started)
    assert changes.classify_late_arrival(evidence) == "backfill"


@pytest.mark.parametrize(
    "occurred_at,started_at",
    [
        (None, datetime(2026, 11, 1, tzinfo=BJ)),
        (datetime(2026, 11, 2, tzinfo=BJ), None),
    ],
)
def test_missing_boundary_evidence_is_unknown(occurred_at, started_at):
    assert changes.classify_late_arrival(_evidence(occurred_at, started_at)) == "unknown"


def test_missing_execution_job_is_unknown():
    event = SimpleNamespace(
        execution_job_id=None,
        execution_job=None,
        approval_created_at=datetime(2026, 11, 2, tzinfo=BJ),
    )
    assert changes.classify_late_arrival(SimpleNamespace(event=event)) == "unknown"


def test_late_change_is_superseded_only_for_assignment_effects():
    today = date(2026, 11, 26)
    assignment = SimpleNamespace(effective_from=date(2026, 11, 20))
    assert changes.late_change_superseded("RESIGNATION", date(2026, 11, 10), assignment, today)
    assert changes.late_change_superseded(
        "POSITION_TRANSFER", date(2026, 11, 10), assignment, today
    )
    assert not changes.late_change_superseded(
        "PROBATION_CONVERSION", date(2026, 11, 10), assignment, today
    )
    assert not changes.late_change_superseded("RESIGNATION", date(2026, 11, 25), assignment, today)


@pytest.fixture
def release_setup(db):
    actor = get_user_model().objects.create_superuser(username="hr-release", password="unused")
    company = Organization.objects.create(
        organization_code="RC", organization_name="放行公司", organization_type="COMPANY"
    )
    department = Organization.objects.create(
        organization_code="RD",
        organization_name="研发",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
    )
    person = Person.objects.create(
        employee_no="E-REL-1",
        name="迟到转正",
        company=company,
        organization=department,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        probation_status="PROBATION",
    )
    EmploymentAssignment.objects.create(
        person=person,
        company=company,
        organization=department,
        employment_type="FULL_TIME",
        effective_from=date(2026, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )
    tenant = FeishuTenant.objects.create(tenant_key="t-release", name="放行租户")
    config = FeishuSyncConfig.objects.create(
        app_id="cli-release",
        tenant=tenant,
        company=company,
        authority_mode="ERP",
        version=1,
    )
    mapping = FeishuPersonMapping.objects.create(
        app_id="cli-release",
        tenant=tenant,
        person=person,
        open_id="ou-release",
        employee_no_snapshot=person.employee_no,
        version=1,
    )
    authority_principal = get_user_model().objects.create_user(
        username="hr-release-authority", password=None, is_integration_principal=True
    )
    grant = IntegrationAuthorityGrant.objects.create(
        principal=authority_principal,
        app_id="cli-release",
        tenant_key="t-release",
        company=company,
        operation="PROBATION_CONVERSION",
        valid_until=timezone.now() + timedelta(days=30),
        version=1,
    )
    event = IntegrationInboxEvent.objects.create(
        config=config,
        config_version=1,
        app_id="cli-release",
        tenant=tenant,
        provider="FEISHU_APPROVAL_V1",
        external_event_id="ext-late-release",
        event_id="event-late-release",
        instance_code="inst-late-release",
        approval_code="code-late-release",
        approval_status="APPROVED",
        payload_hash="h" * 64,
        verified_at=timezone.now(),
        status="PROCESSING",
        correlation_key="late-release-correlation",
    )
    evidence = ApprovalEvidence.objects.create(
        event=event,
        person_mapping=mapping,
        mapping_version=1,
        authority=grant,
        authority_version=1,
        person=person,
        assignment_version=person.assignment_version,
        change_type="PROBATION_CONVERSION",
        subject_source="FORM_CONTACT",
        effective_at=PAST_EFFECTIVE,
        detail_digest="d" * 64,
    )
    change = PersonnelChange.objects.create(
        person=person,
        company=company,
        source_event=event,
        approval_evidence=evidence,
        source_key=event.correlation_key,
        request_digest=evidence.detail_digest,
        expected_version=person.assignment_version,
        change_type="PROBATION_CONVERSION",
        effective_at=PAST_EFFECTIVE,
        status="REVIEW_REQUIRED",
        error_code=changes.PAST_EFFECTIVE_ERROR,
        details={"late_kind": "backfill"},
    )
    return SimpleNamespace(
        actor=actor,
        person=person,
        change=change,
        evidence=evidence,
        company=company,
        department=department,
    )


@pytest.mark.django_db
def test_release_rejects_change_that_is_not_waiting_for_review(release_setup):
    change = release_setup.change
    change.status = "APPLIED"
    change.save(update_fields=["status"])
    with pytest.raises(HttpError) as error:
        changes.release_past_change(release_setup.actor, change.pk, reason="补录确认")
    assert error.value.status_code == 409


@pytest.mark.django_db
def test_release_requires_reason(release_setup):
    with pytest.raises(HttpError) as error:
        changes.release_past_change(release_setup.actor, release_setup.change.pk, reason=" ")
    assert error.value.status_code == 422


@pytest.mark.django_db
def test_release_applies_backfill_change_at_approved_date(release_setup):
    change = changes.release_past_change(
        release_setup.actor,
        release_setup.change.pk,
        reason="启用前存量，人事核对后补录",
    )
    assert change.status == "APPLIED"
    assert change.applied_at is not None
    assert change.details["past_release"]["reason"] == "启用前存量，人事核对后补录"
    assert change.details["past_release"]["original_effective_at"] == PAST_EFFECTIVE.isoformat()
    person = Person.objects.get(pk=release_setup.person.pk)
    assert person.probation_status == "REGULAR"
    conversion = ProbationConversion.objects.get(change=change)
    assert conversion.conversion_date == PAST_EFFECTIVE.date()
    assert BusinessOperation.objects.filter(action="lifecycle.past_released").exists()
    assert BusinessOperation.objects.filter(action="lifecycle.applied").exists()


@pytest.mark.django_db
def test_late_change_superseded_keeps_review_and_history(release_setup):
    change = release_setup.change
    change.change_type = "RESIGNATION"
    change.status = "WAITING"
    change.access_cutoff_at = change.effective_at
    change.save(update_fields=["change_type", "status", "access_cutoff_at"])
    EmploymentAssignment.objects.filter(person=release_setup.person).update(
        status="CLOSED", effective_to=date(2026, 11, 20)
    )
    later = EmploymentAssignment.objects.create(
        person=release_setup.person,
        company=release_setup.company,
        organization=release_setup.department,
        employment_type="FULL_TIME",
        effective_from=date(2026, 11, 20),
        is_primary=True,
        status="ACTIVE",
    )
    result = changes._apply_change(change, release_setup.evidence, release_setup.actor)
    assert result.status == "REVIEW_REQUIRED"
    assert result.error_code == changes.SUPERSEDED_ERROR
    assert result.access_cutoff_at is None
    assert result.details["superseded"]["current_assignment_from"] == "2026-11-20"
    later.refresh_from_db()
    assert later.status == "ACTIVE" and later.effective_to is None
    assert EmploymentAssignment.objects.filter(person=release_setup.person).count() == 2


@pytest.mark.django_db
def test_release_can_reschedule_effective_date(release_setup):
    new_date = date(2026, 11, 15)
    change = changes.release_past_change(
        release_setup.actor,
        release_setup.change.pk,
        effective_from=new_date,
        reason="按实际到岗日重定",
    )
    assert change.status == "APPLIED"
    assert ProbationConversion.objects.get(change=change).conversion_date == new_date


@pytest.mark.django_db
def test_release_rebuilds_access_cutoff_for_resignation(release_setup, monkeypatch):
    change = release_setup.change
    change.change_type = "RESIGNATION"
    change.save(update_fields=["change_type"])
    monkeypatch.setattr(changes, "_apply_change", lambda item, evidence, actor: item)
    result = changes.release_past_change(
        release_setup.actor, change.pk, reason="离职存量，核对后放行"
    )
    result.refresh_from_db()
    assert result.status == "WAITING"
    assert result.access_cutoff_at == result.effective_at


@pytest.mark.django_db
def test_release_rejects_future_effective_date(release_setup):
    tomorrow = timezone.now().astimezone(BJ).date() + timedelta(days=1)
    with pytest.raises(HttpError) as error:
        changes.release_past_change(
            release_setup.actor,
            release_setup.change.pk,
            effective_from=tomorrow,
            reason="提前放行",
        )
    assert error.value.status_code == 422


@pytest.mark.django_db
def test_release_enforces_granular_rbac_scope_and_evidence_validity(release_setup, settings):
    from django.contrib.auth.models import Permission
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.iam.models import BusinessPermissionCutover

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    other_dept = Organization.objects.create(
        organization_code="RD-OTHER",
        organization_name="其他部门",
        organization_type="DEPARTMENT",
        company=release_setup.company,
        parent=release_setup.company,
    )
    # 1) Legacy Django permission alone cannot bypass GRANULAR RBAC.
    legacy_actor, legacy_person = create_ready_actor(settings, suffix="rel-legacy")
    legacy_actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="change_primary_assignment")
    )
    with pytest.raises(PermissionDenied):
        changes.release_past_change(legacy_actor, release_setup.change.pk, reason="旧权限尝试")

    # 2) Granular HR scoped only to another department cannot release out-of-scope person.
    scoped_actor, scoped_person = create_ready_actor(settings, suffix="rel-scoped")
    scoped_person.company = release_setup.company
    scoped_person.organization = other_dept
    scoped_person.save(update_fields=["company", "organization"])
    scoped_person.assignments.update(company=release_setup.company, organization=other_dept)
    grant = grant_operation(scoped_person, "hr.change_primary_assignment", "departments")
    grant.departments.add(other_dept)
    with pytest.raises(PermissionDenied):
        changes.release_past_change(scoped_actor, release_setup.change.pk, reason="跨部门尝试")

    # 3) Reverted or rejected evidence cannot be released even by an interactive superuser.
    superuser = get_user_model().objects.create_superuser(
        username="hr-release-granular-su", password="unused"
    )
    release_setup.evidence.reverted = True
    release_setup.evidence.save(update_fields=["reverted"])
    with pytest.raises(HttpError) as error:
        changes.release_past_change(superuser, release_setup.change.pk, reason="撤销证据")
    assert error.value.status_code == 409
    release_setup.evidence.reverted = False
    release_setup.evidence.approval_status = "REJECTED"
    release_setup.evidence.save(update_fields=["reverted", "approval_status"])
    with pytest.raises(HttpError) as error:
        changes.release_past_change(superuser, release_setup.change.pk, reason="驳回证据")
    assert error.value.status_code == 409
    release_setup.evidence.approval_status = "APPROVED"
    release_setup.evidence.save(update_fields=["approval_status"])

    # 4) Missing target mappings for POSITION_TRANSFER fail cleanly with 409 instead of 500.
    release_setup.change.change_type = "POSITION_TRANSFER"
    release_setup.change.save(update_fields=["change_type"])
    with pytest.raises(HttpError) as error:
        changes.release_past_change(superuser, release_setup.change.pk, reason="缺映射")
    assert error.value.status_code == 409

    # 5) Authorized in-scope granular HR succeeds on valid evidence.
    release_setup.change.change_type = "PROBATION_CONVERSION"
    release_setup.change.save(update_fields=["change_type"])
    grant.departments.add(release_setup.department)
    released = changes.release_past_change(
        scoped_actor, release_setup.change.pk, reason="本部门合规放行"
    )
    assert released.status == "APPLIED"
