from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from granular_helpers import activate_granular_permissions
from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange, Resignation
from modules.iam.models import (
    FeishuIdentity,
    IntegrationAuthorityGrant,
    LoginGrant,
    User,
    UserPersonLink,
)
from modules.integration import services
from modules.integration.feishu.approval_client import ApprovalInstanceDetail, ApprovalReadError
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import ApprovalTargetMapping, FeishuPersonMapping
from modules.organization.models import Organization, WorkLocation
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request

pytestmark = pytest.mark.django_db


@pytest.fixture
def pipeline(settings, monkeypatch, request):
    config = request.getfixturevalue("approval_config")
    activate_granular_permissions()
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    principal = User(username="approval-worker", is_integration_principal=True)
    principal.set_unusable_password()
    principal.save()
    authority = IntegrationAuthorityGrant.objects.create(
        principal=principal,
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        company=config.company,
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=30),
    )
    department = Organization.objects.create(
        organization_code="approval-department",
        organization_name="合成部门",
        company=config.company,
        parent=config.company,
    )
    person = Person.objects.create(
        employee_no="APPROVAL-001",
        name="合成人员",
        company=config.company,
        organization=department,
        assignment_version=1,
        employment_status="EMPLOYED",
    )
    assignment = EmploymentAssignment.objects.create(
        person=person,
        company=config.company,
        organization=department,
        effective_from=timezone.localdate() - timedelta(days=100),
    )
    mapping = FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=config.tenant,
        person=person,
        open_id="ou_employee",
        user_id="employee-user",
        employee_no_snapshot=person.employee_no,
    )
    user = User.objects.create(username="approval-employee")
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    grant = LoginGrant.objects.create(
        user=user,
        tenant_key=authority.tenant_key,
        employee_no=person.employee_no,
        display_name=person.name,
    )
    identity = FeishuIdentity.objects.create(
        user=user,
        app_id=authority.app_id,
        tenant_key=authority.tenant_key,
        open_id=mapping.open_id,
        employee_no=person.employee_no,
    )
    detail = ApprovalInstanceDetail(
        "instance-1",
        MAPPINGS["RESIGNATION"].approval_code,
        "APPROVED",
        False,
        mapping.open_id,
        (
            {
                "id": MAPPINGS["RESIGNATION"].fields["last_workday"],
                "type": "date",
                "value": f"{timezone.localdate().isoformat()}T00:00:00+08:00",
            },
        ),
    )
    remote = {
        "detail": detail,
        "contact": {
            "open_id": mapping.open_id,
            "user_id": mapping.user_id,
            "union_id": "",
            "employee_no": person.employee_no,
        },
    }
    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance",
        lambda *args: remote["detail"],
    )
    monkeypatch.setattr(
        "modules.integration.feishu.contact_client.FeishuContactClient.fetch_contact",
        lambda *args, **kwargs: remote["contact"],
    )
    return dict(
        config=config,
        authority=authority,
        person=person,
        assignment=assignment,
        mapping=mapping,
        user=user,
        grant=grant,
        identity=identity,
        remote=remote,
    )


def process(event):
    worker = getattr(services, "process_approval_inbox_event", None)
    assert callable(worker), "缺少可信审批处理 Worker"
    worker(event.pk)
    event.refresh_from_db()
    return event


def test_approved_resignation_waits_until_next_midnight_and_is_idempotent(pipeline):
    event = process(ingest(*signed_request()))
    assert event.status == "PROCESSED"
    change = PersonnelChange.objects.get(source_event=event)
    assert change.status == "WAITING"
    assert change.effective_at == hr.resignation_effective_at(timezone.localdate())
    process(event)
    assert PersonnelChange.objects.filter(person=pipeline["person"]).count() == 1
    pipeline["person"].refresh_from_db()
    pipeline["grant"].refresh_from_db()
    # Future resignation approval immediately exposes the documented intermediate state.
    assert pipeline["person"].employment_status == "LEAVING"
    assert pipeline["grant"].is_active
    assert not Resignation.objects.exists()


def test_due_resignation_closes_assignment_revokes_access_and_keeps_employee_number(
    pipeline, monkeypatch
):
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    change.refresh_from_db()
    pipeline["person"].refresh_from_db()
    pipeline["assignment"].refresh_from_db()
    pipeline["user"].refresh_from_db()
    pipeline["grant"].refresh_from_db()
    assert change.status == "APPLIED"
    assert pipeline["person"].employment_status == "LEFT"
    assert pipeline["person"].employee_no == "APPROVAL-001"
    assert pipeline["assignment"].status == "CLOSED"
    assert pipeline["assignment"].effective_to == timezone.localdate(change.effective_at)
    assert not pipeline["user"].is_active
    assert not pipeline["grant"].is_active
    assert Resignation.objects.get(change=change).person_id == pipeline["person"].pk
    services.process_due_approval_changes()
    assert Resignation.objects.count() == 1


def test_existing_session_is_denied_at_boundary_even_when_worker_delayed(
    pipeline, client, settings, monkeypatch
):
    settings.FEISHU_SSO_ENABLED = True
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    client.force_login(pipeline["user"])
    session = client.session
    session["iam_identity_id"] = pipeline["identity"].pk
    session["iam_auth_version"] = pipeline["user"].auth_version
    session.set_expiry(2 * 24 * 60 * 60)
    session.save()
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at - timedelta(seconds=1))
    assert client.get("/api/v1/iam/session").json()["authenticated"]
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert not client.get("/api/v1/iam/session").json()["authenticated"]
    assert "_auth_user_id" not in client.session
    change.refresh_from_db()
    assert change.status == "WAITING"


@pytest.mark.parametrize("problem", ["employee_no", "open_id", "user_id", "mapping", "authority"])
def test_identity_or_authority_conflict_cannot_stage_hr(pipeline, problem):
    if problem == "mapping":
        pipeline["mapping"].delete()
    elif problem == "authority":
        pipeline["authority"].is_active = False
        pipeline["authority"].save()
    else:
        pipeline["remote"]["contact"][problem] = "mismatch"
    event = process(ingest(*signed_request()))
    assert event.status in {"CONFLICT", "FAILED"}
    assert not PersonnelChange.objects.exists()


def test_unavailable_detail_is_bounded_retry_not_hr_success(pipeline, monkeypatch):
    def unavailable(*args):
        raise ApprovalReadError("approval_read_unavailable", retryable=True)

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance",
        unavailable,
    )
    event = ingest(*signed_request())
    process(event)
    assert event.status == "FAILED"
    assert event.next_attempt_at is not None
    assert event.attempt_count == 1
    assert not PersonnelChange.objects.exists()


def test_past_first_arrival_requires_review_and_does_not_revoke(pipeline):
    from dataclasses import replace

    detail = pipeline["remote"]["detail"]
    control = {
        **detail.controls[0],
        "value": f"{timezone.localdate() - timedelta(days=10)}T00:00:00+08:00",
    }
    pipeline["remote"]["detail"] = replace(detail, controls=(control,))
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    assert change.status == "REVIEW_REQUIRED"
    assert change.access_cutoff_at is None
    assert not Resignation.objects.exists()


def test_cancel_before_due_removes_future_access_cutoff_without_changing_employee(pipeline):
    from dataclasses import replace

    from modules.iam.use_cases.lifecycle_access import access_ended_person_ids

    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    pipeline["person"].refresh_from_db()
    assert pipeline["person"].employment_status == "LEAVING"
    pipeline["remote"]["detail"] = replace(pipeline["remote"]["detail"], status="CANCELED")
    process(ingest(*signed_request(event_id="canceled", status="CANCELED")))
    change.refresh_from_db()
    pipeline["person"].refresh_from_db()
    assert change.status == "CANCELED"
    assert pipeline["person"].employment_status == "EMPLOYED"
    assert pipeline["person"].pk not in access_ended_person_ids(change.effective_at)
    assert not Resignation.objects.exists()


def test_revert_after_effect_requires_compensation_and_never_reactivates(pipeline, monkeypatch):
    from dataclasses import replace

    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    pipeline["remote"]["detail"] = replace(pipeline["remote"]["detail"], reverted=True)
    # 此事件通知使用当前真实签名时间；业务生效时钟仍为合成次日。
    process(ingest(*signed_request(event_id="reverted", status="REVERTED")))
    change.refresh_from_db()
    pipeline["user"].refresh_from_db()
    assert change.status == "COMPENSATION_REQUIRED"
    assert not pipeline["user"].is_active
    assert Resignation.objects.count() == 1


def test_changed_assignment_is_held_at_due_date(pipeline, monkeypatch):
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    Person.objects.filter(pk=pipeline["person"].pk).update(assignment_version=2)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    change.refresh_from_db()
    assert change.status == "CONFLICT"
    assert not Resignation.objects.exists()


def test_approved_detail_cannot_override_signed_revert_notice(pipeline):
    event = process(ingest(*signed_request(event_id="reverted", status="REVERTED")))
    assert event.status == "FAILED"
    assert event.error_code == "approval_detail_not_current"
    assert not PersonnelChange.objects.exists()


def test_contact_network_runs_outside_worker_database_transaction(pipeline, monkeypatch):
    from django.db import connection

    entry_depth = len(connection.savepoint_ids)

    def read(*args, **kwargs):
        assert len(connection.savepoint_ids) == entry_depth
        return pipeline["remote"]["contact"]

    monkeypatch.setattr(
        "modules.integration.feishu.contact_client.FeishuContactClient.fetch_contact", read
    )
    process(ingest(*signed_request()))


def test_probation_for_other_employee_preserves_number_and_login_binding(pipeline):
    from dataclasses import replace

    from modules.hr.models import ProbationConversion

    mapping = MAPPINGS["PROBATION_CONVERSION"]
    pipeline["authority"].operation = "PROBATION_CONVERSION"
    pipeline["authority"].save()
    pipeline["remote"]["detail"] = replace(
        pipeline["remote"]["detail"],
        approval_code=mapping.approval_code,
        initiator_open_id="ou_delegate",
        controls=(
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "open_ids": ["ou_employee"],
                "value": ["employee-user"],
            },
            {
                "id": mapping.fields["conversion_date"],
                "type": "date",
                "value": f"{timezone.localdate()}T00:00:00+08:00",
            },
        ),
    )
    event = process(ingest(*signed_request(approval_code=mapping.approval_code)))
    assert event.status == "PROCESSED"
    result = ProbationConversion.objects.get(person=pipeline["person"])
    assert result.status == "APPLIED"
    pipeline["person"].refresh_from_db()
    pipeline["identity"].refresh_from_db()
    assert pipeline["person"].employee_no == "APPROVAL-001"
    assert pipeline["identity"].user_id == pipeline["user"].pk
    assert not Resignation.objects.exists()


def test_permission_revoked_during_network_read_prevents_all_hr_writes(pipeline, monkeypatch):
    def revoke_during_read(*args):
        IntegrationAuthorityGrant.objects.filter(pk=pipeline["authority"].pk).update(
            is_active=False
        )
        return pipeline["remote"]["detail"]

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance",
        revoke_during_read,
    )
    event = process(ingest(*signed_request()))
    assert event.status == "CONFLICT"
    assert not PersonnelChange.objects.exists()


def test_hr_rejects_stale_evidence_without_worker_lease(pipeline):
    from django.core.exceptions import PermissionDenied

    from modules.integration.models import ApprovalEvidence

    process(ingest(*signed_request()))
    evidence = ApprovalEvidence.objects.get()
    with pytest.raises(PermissionDenied):
        hr.stage_approval_change(evidence.pk)


def test_retry_exhaustion_is_recorded_and_stops_external_reads(pipeline, monkeypatch):
    calls = []

    def unavailable(*args):
        calls.append(True)
        raise ApprovalReadError("approval_read_unavailable", retryable=True)

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance",
        unavailable,
    )
    event = ingest(*signed_request())
    start = timezone.now()
    for attempt in range(6):
        monkeypatch.setattr(
            timezone, "now", lambda attempt=attempt: start + timedelta(minutes=attempt * 5)
        )
        process(event)
    assert len(calls) == 4
    assert event.attempt_count == 4
    assert event.next_attempt_at is None
    assert event.status == "FAILED"


def test_revert_after_cutoff_without_worker_keeps_session_and_sso_denied(
    pipeline, client, settings, monkeypatch
):
    from dataclasses import replace
    from types import SimpleNamespace

    from modules.iam import services as iam

    settings.FEISHU_SSO_ENABLED = True
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    client.force_login(pipeline["user"])
    session = client.session
    session["iam_identity_id"] = pipeline["identity"].pk
    session["iam_auth_version"] = pipeline["user"].auth_version
    session.set_expiry(2 * 24 * 60 * 60)
    session.save()
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    pipeline["remote"]["detail"] = replace(pipeline["remote"]["detail"], reverted=True)
    process(ingest(*signed_request(event_id="late-revert", status="REVERTED")))
    change.refresh_from_db()
    assert change.status == "COMPENSATION_REQUIRED"
    assert change.applied_at is None
    assert not client.get("/api/v1/iam/session").json()["authenticated"]
    with pytest.raises(iam.LoginRejected):
        iam.resolve_identity(
            SimpleNamespace(
                tenant_key=pipeline["config"].tenant.tenant_key,
                employee_no=pipeline["person"].employee_no,
                open_id=pipeline["mapping"].open_id,
            )
        )
    pipeline["person"].refresh_from_db()
    # A revoked approval after the cutoff cannot silently reactivate the person.
    assert pipeline["person"].employment_status == "LEAVING"
    assert not Resignation.objects.exists()


def test_success_on_last_attempt_gets_fresh_due_verification_budget(pipeline, monkeypatch):
    from modules.integration.models import IntegrationSyncFailure

    calls = []

    def read(*args):
        calls.append(True)
        if len(calls) < 4:
            raise ApprovalReadError("approval_read_unavailable", retryable=True)
        return pipeline["remote"]["detail"]

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance", read
    )
    event = ingest(*signed_request())
    # 固定在最后工作日中午，夜间 CI 重试推进时钟也不会意外跨过生效边界。
    start = hr.resignation_effective_at(timezone.localdate()) - timedelta(hours=12)
    for attempt in range(4):
        monkeypatch.setattr(
            timezone, "now", lambda attempt=attempt: start + timedelta(minutes=attempt * 5)
        )
        process(event)
    change = PersonnelChange.objects.get(source_event=event)
    assert change.status == "WAITING"
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    change.refresh_from_db()
    event.refresh_from_db()
    assert change.status == "APPLIED"
    assert event.attempt_count == 5
    assert IntegrationSyncFailure.objects.filter(event=event).count() == 3


def test_terminal_due_events_do_not_starve_later_valid_change(pipeline, monkeypatch):
    from modules.integration.models import IntegrationInboxEvent

    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    # 100 条先到期的合成失败计划；不触碰真实人员或外部系统。
    for index in range(100):
        blocked = ingest(
            *signed_request(event_id=f"blocked-{index}", instance_code=f"blocked-instance-{index}")
        )
        IntegrationInboxEvent.objects.filter(pk=blocked.pk).update(
            status="CONFLICT" if index % 2 else "FAILED",
            attempt_count=4,
            error_code="approval_authority_denied",
        )
        PersonnelChange.objects.create(
            person=change.person,
            company=change.company,
            source_event=blocked,
            approval_evidence=change.approval_evidence,
            source_key=blocked.correlation_key,
            request_digest=change.request_digest,
            change_type="RESIGNATION",
            expected_version=1,
            effective_at=change.effective_at - timedelta(seconds=1),
            access_cutoff_at=change.effective_at - timedelta(seconds=1),
            status="WAITING",
        )
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    services.process_due_approval_changes()
    change.refresh_from_db()
    assert change.status == "APPLIED"
    assert PersonnelChange.objects.filter(status="REVIEW_REQUIRED").count() == 100
    assert not PersonnelChange.objects.filter(access_cutoff_at__isnull=True).exists()
    from modules.audit.models import BusinessOperation

    assert (
        BusinessOperation.objects.filter(
            action="lifecycle.processing_blocked", actor__isnull=True
        ).count()
        == 100
    )


def stage_location_change(
    pipeline, effective_day, authorize_location, kind, source_option, local_name, date_field
):
    config, person, assignment = (pipeline[key] for key in ("config", "person", "assignment"))
    base = pipeline["authority"]
    for operation in ["POSITION_TRANSFER"] + (
        ["WORK_LOCATION_CHANGE"] if authorize_location else []
    ):
        IntegrationAuthorityGrant.objects.create(
            principal=base.principal,
            app_id=base.app_id,
            tenant_key=base.tenant_key,
            company=base.company,
            operation=operation,
            valid_until=base.valid_until,
        )
    mapping = MAPPINGS["POSITION_TRANSFER"]
    old, target = [
        WorkLocation.objects.create(
            code=code,
            name=name,
            status="IN_USE",
            validity_mode="ALWAYS_ENABLED",
            creation_key=uuid4(),
            created_by=pipeline["user"],
        )
        for code, name in [("OLD", "原地点"), ("NEW", local_name)]
    ]
    person.work_location_ref = old
    person.save(update_fields=["work_location_ref"])
    assignment.work_location, assignment.work_location_name_snapshot = old, old.name
    assignment.save(update_fields=["work_location", "work_location_name_snapshot"])
    ApprovalTargetMapping.objects.create(
        config=config,
        approval_code=mapping.approval_code,
        widget_id=mapping.fields["work_location"],
        external_value=source_option,
        kind="WORK_LOCATION",
        work_location=target,
        updated_by=pipeline["user"],
    )
    pipeline["remote"]["detail"] = ApprovalInstanceDetail(
        "instance-1",
        mapping.approval_code,
        "APPROVED",
        False,
        "ou_employee",
        (
            {"id": mapping.subject_widget_id, "type": "contact", "open_ids": ["ou_employee"]},
            {"id": mapping.fields["application_type"], "type": "radioV2", "value": kind},
            {"id": mapping.fields["work_location"], "type": "radioV2", "value": source_option},
            {
                "id": mapping.fields[date_field],
                "type": "date",
                "value": f"{effective_day.isoformat()}T00:00:00+08:00",
            },
        ),
    )
    event = process(ingest(*signed_request(approval_code=mapping.approval_code)))
    person.refresh_from_db()
    assert person.work_location_ref_id == old.pk
    return event, old, target


@pytest.mark.parametrize("authorize_location", [True, False])
@pytest.mark.parametrize(
    "kind, source_option, local_name, date_field",
    [
        ("更换职场地点", "渝-渝中挑花厂", "渝-渝中桃花厂", "work_location_effective_date"),
        ("实习生工作地点变更", "线上", "线上", "effective_date"),
    ],
)
def test_work_location_approval_waits_and_applies_only_once(
    pipeline, monkeypatch, authorize_location, kind, source_option, local_name, date_field
):
    person, assignment = pipeline["person"], pipeline["assignment"]
    event, old, target = stage_location_change(
        pipeline,
        timezone.localdate() + timedelta(days=1),
        authorize_location,
        kind,
        source_option,
        local_name,
        date_field,
    )
    if not authorize_location:
        assert not PersonnelChange.objects.filter(person=person).exists()
        return
    assert event.status == "PROCESSED"
    change = PersonnelChange.objects.get(person=person, change_type="WORK_LOCATION_CHANGE")
    assert change.status == "WAITING"
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    services.process_due_approval_changes()
    change.refresh_from_db()
    person.refresh_from_db()
    assignment.refresh_from_db()
    assert change.status == "APPLIED"
    assert person.work_location_ref_id == target.pk and person.assignment_version == 2
    assert assignment.work_location_name_snapshot == old.name
    assert change.assignment.work_location_name_snapshot == target.name
    assert EmploymentAssignment.objects.filter(person=person).count() == 2
