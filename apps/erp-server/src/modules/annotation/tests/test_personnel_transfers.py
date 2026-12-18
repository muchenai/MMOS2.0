from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from threading import Barrier, Event
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.db import close_old_connections, connections
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    PersonnelScheduleRequest,
    Project,
    ProjectMember,
    ProjectRoleAssignment,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases import personnel_releases, personnel_transfers, projects
from modules.audit.models import BusinessOperation
from modules.hr.models import (
    Candidate,
    PendingOnboarding,
    Person,
    ProjectTrainingEnrollment,
    TrainingCheckout,
)
from modules.iam.models import PermissionScope

pytestmark = pytest.mark.django_db
TODAY = date(2026, 11, 18)
TOMORROW = TODAY + timedelta(days=1)


def set_date(monkeypatch, day):
    instant = datetime.combine(day, time(10), ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(timezone, "now", lambda: instant)


@pytest.fixture
def roster(output_fixture, settings, monkeypatch):
    set_date(monkeypatch, TODAY)
    original = output_fixture
    activate_granular_permissions()
    receiver, receiver_person = create_ready_actor(settings, suffix="transfer-receiver")
    pa, pa_person = create_ready_actor(settings, suffix="transfer-pa")
    for person, actions in (
        (original.person, ("read", "release", "request", "change", "confirm")),
        (receiver_person, ("read", "request", "change", "confirm")),
        (pa_person, ("release", "confirm")),
    ):
        for action in actions:
            grant_operation(person, f"annotation.{action}_personnel_schedule", scope="self")
    original.project.status = "OPERATING"
    original.project.save(update_fields=["status"])

    def project(code, pm):
        return Project.objects.create(
            project_code=code,
            project_name=code,
            customer=original.project.customer,
            pm=pm,
            status="OPERATING",
        )

    child = project("TRANSFER-LOCAL", original.person)
    target = project("TRANSFER-TARGET", receiver_person)
    extra = project("TRANSFER-EXTRA", original.person)
    pa_role = ProjectRoleAssignment.objects.create(
        project=original.project, person=pa_person, role="PA"
    )
    worker = Person.objects.create(
        employee_no="WORKER-1",
        name="调配员工",
        employment_status="EMPLOYED",
        manager=original.person,
    )
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="roster", source_key="worker-1", source_version="2026", verified=True
    )
    period = PersonnelManagementPeriod.objects.create(
        person=worker,
        manager=original.person,
        starts_on=TODAY - timedelta(days=30),
        classification="FULL_TIME",
        evidence=evidence,
        confirmed_by=original.actor,
    )
    for old_project in (original.project, extra):
        ProjectMember.objects.create(
            project=old_project,
            member_type="INTERNAL",
            person=worker,
            project_role="ANNOTATOR",
            work_type="OFFICIAL",
            status="ACTIVE",
            joined_at=timezone.now() - timedelta(days=10),
            name_snapshot=worker.name,
        )
        PersonnelArrangement.objects.create(
            project=old_project,
            person=worker,
            actor=original.actor,
            manager=original.person,
            kind="WORK",
            status="ACTIVE",
            starts_on=TODAY - timedelta(days=10),
        )
    return SimpleNamespace(
        worker=worker,
        period=period,
        original=original.actor,
        original_person=original.person,
        source=original.project,
        target=target,
        extra=extra,
        local=child,
        pa=pa,
        pa_role=pa_role,
        receiver=receiver,
        receiver_person=receiver_person,
        evidence=evidence,
    )


def release(f, key="release", **updates):
    row = dict(
        person_id=f.worker.pk,
        project_id=f.source.pk,
        represented_pm_id=f.original_person.pk,
        starts_on=TOMORROW.isoformat(),
    )
    row.update(updates)
    return services.publish_personnel_releases(f.original, request_key=key, rows=[row])[0]


def request_row(f, release_result=None, **updates):
    row = dict(
        person_id=f.worker.pk,
        original_project_id=f.source.pk,
        project_id=f.target.pk,
        represented_pm_id=f.receiver_person.pk,
        starts_on=TOMORROW.isoformat(),
    )
    if release_result:
        row["release_id"] = release_result["result"]["arrangement_id"]
    row.update(updates)
    return row


def request(f, published, key="request", **updates):
    return services.request_personnel_transfers(
        f.receiver, request_key=key, rows=[request_row(f, published, **updates)]
    )[0]


def decision_row(f, pending, **updates):
    row = dict(
        person_id=f.worker.pk,
        arrangement_id=pending["result"]["arrangement_id"],
        version=pending["version"],
        project_id=f.source.pk,
        represented_pm_id=f.original_person.pk,
        approved=True,
    )
    row.update(updates)
    return row


def decide(f, pending, key="decide", actor=None, **updates):
    return services.decide_personnel_transfers(
        actor or f.original, request_key=key, rows=[decision_row(f, pending, **updates)]
    )[0]


def edit_row(f, confirmed, **updates):
    row = dict(
        person_id=f.worker.pk,
        arrangement_id=confirmed["result"]["arrangement_id"],
        version=confirmed["version"],
        project_id=f.target.pk,
        represented_pm_id=f.receiver_person.pk,
    )
    row.update(updates)
    return row


def pool(f):
    return services.available_personnel_releases(
        f.receiver, project_id=f.target.pk, represented_pm_id=f.receiver_person.pk
    )


def test_cross_pm_release_preserves_memberships_and_pa_confirmation_ends_all_old_projects(
    roster, monkeypatch
):
    f = roster
    published = release(f)
    assert published["status"] == "SUCCEEDED"
    assert len(pool(f)) == 1
    pending = request(f, published)
    assert pending["result"]["status"] == "PENDING"
    assert len(pool(f)) == 1
    confirmed = decide(f, pending, actor=f.pa)
    assert confirmed["result"]["status"] == "CONFIRMED"
    assert not pool(f)
    pk = confirmed["result"]["arrangement_id"]
    assert (
        services.activate_personnel_transfer(pk, version=confirmed["version"])["status"]
        == "NOT_DUE"
    )
    assert f.worker.project_members.filter(status="ACTIVE").count() == 2
    f.period.refresh_from_db()
    assert f.period.ends_on is None

    set_date(monkeypatch, TOMORROW)
    assert (
        services.activate_personnel_transfer(pk, version=confirmed["version"])["status"] == "ACTIVE"
    )
    assert list(
        f.worker.project_members.filter(status="ACTIVE").values_list("project_id", flat=True)
    ) == [f.target.pk]
    target_member = ProjectMember.objects.get(person=f.worker, project=f.target, status="ACTIVE")
    assert (target_member.project_role, target_member.work_type) == ("", "")
    assert set(
        f.worker.project_members.filter(status="EXITED").values_list("project_id", flat=True)
    ) == {f.source.pk, f.extra.pk}
    assert BusinessOperation.objects.filter(
        action="personnel_schedule.transfer_activated", object_id=pk
    ).exists()
    assert PersonnelScheduleEvent.objects.filter(
        action="transfer_confirmed", actor=f.pa, represented_pm=f.original_person
    ).exists()
    f.period.refresh_from_db()
    assert f.period.ends_on == TODAY
    period = PersonnelManagementPeriod.objects.get(person=f.worker, starts_on=TOMORROW)
    assert period.manager_id == f.receiver_person.pk
    assert period.evidence_id != f.evidence.pk
    # 换项生效时人员类型取人员主库员工类型的当前值，并记下这份证据。
    assert period.classification == "FULL_TIME"
    assert period.evidence.snapshot["classification"] == "FULL_TIME"
    employment = PersonnelScheduleEvidence.objects.get(
        pk=period.evidence.snapshot["classification_evidence_id"]
    )
    assert (employment.source_system, employment.source_key, employment.source_version) == (
        "hr_employment_type",
        str(f.worker.pk),
        "FULL_TIME",
    )
    assert employment.snapshot == {
        "employment_source_value": "FULL_TIME",
        "classification": "FULL_TIME",
    }
    assert period.evidence.snapshot["transfer_id"] == pk
    assert period.evidence.snapshot["project_id"] == f.target.pk
    assert period.evidence.snapshot["confirmed_at"]
    assert period.evidence.snapshot["activated_at"]
    assert set(
        PersonnelArrangement.objects.filter(
            person=f.worker, kind="WORK", ends_on=TODAY
        ).values_list("project_id", flat=True)
    ) == {f.source.pk, f.extra.pk}
    target_work = PersonnelArrangement.objects.get(person=f.worker, kind="WORK", project=f.target)
    assert target_work.starts_on == TOMORROW
    assert target_work.source["evidence_id"] == period.evidence_id
    assert (
        services.activate_personnel_transfer(pk, version=confirmed["version"])["status"] == "STALE"
    )


@pytest.mark.parametrize("work_only", [False, True])
def test_transfer_keeps_passed_training_only_in_original_project_history(
    roster, monkeypatch, settings, work_only
):
    f = roster
    if work_only:
        pmo, manager = create_ready_actor(settings, suffix="roster-pmo")
        grant_operation(manager, "annotation.view_project", scope="all")
        grant_operation(manager, "annotation.confirm_personnel_schedule", scope="all")
        f.worker = Person.objects.create(
            employee_no="VERIFIED",
            name="已确认",
            employment_status="EMPLOYED",
            manager=f.original_person,
            employment_type="全职",
        )
        row = initial_roster_row(f, starts_on=TODAY - timedelta(days=3))
        row["projects"][0]["manager_starts_on"] = row["starts_on"]
        [result] = services.confirm_personnel_roster(pmo, request_key="initial", rows=[row])
        assert result["status"] == "SUCCEEDED"
        assert not ProjectMember.objects.filter(person=f.worker).exists()
    grant_operation(f.original_person, "annotation.view_project", "all")
    Project.objects.filter(pk__in=[f.source.pk, f.target.pk]).update(
        is_legacy=False, project_origin="HISTORICAL_IMPORT"
    )
    candidate = Candidate.objects.create(training_project=f.source, source_key="transfer-training")
    case = PendingOnboarding.objects.create(
        person=f.worker, details={"local_training_candidate_id": str(candidate.pk)}
    )
    candidate.details = {
        "training_flow": "project_v1",
        "local_training": {"day_2": {"outcome": "passed", "onboarding_id": case.pk}},
    }
    candidate.save(update_fields=["details"])
    day = TODAY - timedelta(days=14)
    checkout = TrainingCheckout.objects.create(
        candidate=candidate,
        identity_key="transfer-training",
        name=f.worker.name,
        intention="participate",
        business_date=day,
        match_state="matched",
    )
    ProjectTrainingEnrollment.objects.create(
        candidate=candidate,
        project=f.source,
        checkout=checkout,
        state="passed",
        started_on=day,
        assessed_by=f.original,
        assessed_at=timezone.now() - timedelta(days=12),
    )

    def summary(*projects):
        return services.project_personnel_summary(
            f.original, project_ids=[p.pk for p in projects], search=f.worker.employee_no
        )

    confirmed = decide(f, request(f, release(f)))
    assert summary(f.source)["count"] == 1
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    assert summary(f.source)["count"] == 0
    combined = summary(f.source, f.target)
    assert (combined["people_count"], combined["count"]) == (1, 1)
    assert combined["items"][0]["project_id"] == f.target.pk
    [history] = [
        row
        for row in services.project_personnel(f.original, f.source.pk)
        if row.get("person_id") == f.worker.pk
    ]
    assert history["current_member"] is False
    assert history["training_stage"] == "passed"
    assert "候选人培训" in history["sources"]
    assert ("项目成员" in history["sources"]) is not work_only


def test_same_pm_transfer_requires_withdrawing_own_release(roster):
    f = roster
    published = release(f)
    payload = request_row(f, project_id=f.local.pk, represented_pm_id=f.original_person.pk)
    assert (
        services.request_personnel_transfers(f.original, request_key="blocked", rows=[payload])[0][
            "status"
        ]
        == "FAILED"
    )
    assert (
        services.withdraw_personnel_releases(
            f.original,
            request_key="withdraw",
            rows=[dict(decision_row(f, published), approved=False)],
        )[0]["status"]
        == "SUCCEEDED"
    )
    planned = services.request_personnel_transfers(f.original, request_key="same", rows=[payload])[
        0
    ]
    assert planned["result"]["status"] == "CONFIRMED"


def test_same_day_transfer_preserves_prior_evidence_and_existing_target_membership(roster):
    f = roster
    f.period.starts_on = TODAY
    f.period.save(update_fields=["starts_on"])
    retained = ProjectMember.objects.create(
        project=f.target,
        person=f.worker,
        member_type="INTERNAL",
        status="ACTIVE",
        project_role="QA",
        work_type="REVIEW",
        joined_at=timezone.now(),
        name_snapshot=f.worker.name,
    )
    published = release(f, starts_on=TODAY.isoformat())
    confirmed = decide(f, request(f, published, starts_on=TODAY.isoformat()))
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    assert result["target_member_id"] == retained.pk
    retained.refresh_from_db()
    assert (retained.project_role, retained.work_type) == ("QA", "REVIEW")
    f.period.refresh_from_db()
    assert f.period.manager_id == f.receiver_person.pk
    assert f.period.evidence.snapshot["prior_management_evidence_id"] == f.evidence.pk
    audit = BusinessOperation.objects.get(
        action="personnel_schedule.transfer_activated", object_id=result["arrangement_id"]
    )
    assert audit.actor_id is None
    assert audit.before["original_pm_id"] == f.original_person.pk
    assert audit.before["evidence_id"] == f.evidence.pk


def test_withdraw_keeps_application_and_rejection_requires_reason(roster):
    f = roster
    published = release(f)
    pending = request(f, published)
    services.withdraw_personnel_releases(
        f.original, request_key="withdraw", rows=[decision_row(f, published)]
    )
    assert not pool(f)
    assert decide(f, pending, key="no-reason", approved=False)["status"] == "FAILED"
    rejected = decide(f, pending, approved=False, reason="原项目仍需安排")
    assert rejected["result"]["status"] == "REJECTED"
    published = release(f, key="republish")
    assert request(f, published, key="resubmit")["result"]["status"] == "PENDING"


def test_changed_plan_invalidates_old_task_and_cancel_releases_pool(roster, monkeypatch):
    f = roster
    initial = decide(f, request(f, release(f)))
    replacement = Project.objects.create(
        project_code="TRANSFER-REPLACEMENT",
        project_name="Replacement",
        customer=f.target.customer,
        pm=f.receiver_person,
        status="OPERATING",
    )
    changed = services.change_personnel_transfers(
        f.receiver,
        request_key="change",
        rows=[
            edit_row(
                f,
                initial,
                new_project_id=replacement.pk,
                starts_on=(TOMORROW + timedelta(days=1)).isoformat(),
            )
        ],
    )[0]
    assert changed["result"]["status"] == "CONFIRMED"
    set_date(monkeypatch, TOMORROW)
    pk = initial["result"]["arrangement_id"]
    assert services.activate_personnel_transfer(pk, version=initial["version"])["status"] == "STALE"
    assert (
        services.cancel_personnel_transfers(
            f.receiver, request_key="cancel", rows=[edit_row(f, changed, project_id=replacement.pk)]
        )[0]["result"]["status"]
        == "CANCELLED"
    )
    assert len(pool(f)) == 1
    assert services.activate_personnel_transfer(pk, version=changed["version"])["status"] == "STALE"


def test_original_pm_change_rechecks_replay_and_activation(roster, monkeypatch):
    f = roster
    pending = request(f, release(f))
    confirmed = decide(f, pending, actor=f.pa)
    assert confirmed["status"] == "SUCCEEDED"
    f.source.pm = f.receiver_person
    f.source.save(update_fields=["pm"])
    assert decide(f, pending, actor=f.pa)["error_code"] == "FORBIDDEN"
    set_date(monkeypatch, TOMORROW)
    activation = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert activation["status"] == "BLOCKED"
    assert f.worker.project_members.filter(status="ACTIVE").count() == 2


@pytest.mark.parametrize("lifecycle", ["LEAVING", "LEFT"])
def test_activation_rechecks_lifecycle(roster, monkeypatch, lifecycle):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    Person.objects.filter(pk=f.worker.pk).update(employment_status=lifecycle)
    set_date(monkeypatch, TOMORROW)
    assert (
        services.activate_personnel_transfer(
            confirmed["result"]["arrangement_id"], version=confirmed["version"]
        )["status"]
        == "BLOCKED"
    )
    assert f.worker.project_members.filter(status="ACTIVE").count() == 2


def test_loan_inclusive_end_and_future_ownership_block_conflicting_transfers(roster):
    f = roster
    published = release(f)
    overlapping = request(f, published)
    next_day = TOMORROW + timedelta(days=1)
    pending = request(f, published, key="request-day-after", starts_on=next_day.isoformat())
    loan = PersonnelArrangement.objects.create(
        person=f.worker,
        project=f.extra,
        actor=f.original,
        manager=f.original_person,
        kind="SECONDMENT",
        status="CONFIRMED",
        starts_on=TODAY,
        ends_on=TOMORROW,
    )
    assert decide(f, overlapping, key="loan-conflict")["error_code"] == "SECONDMENT_OVERLAP"
    # 借调归还前，计划截止日之后的长期使用也不能确认。
    assert decide(f, pending, key="loan-not-returned")["error_code"] == "LOAN_NOT_RETURNED"
    overlapping_req = request(f, published, key="request-while-held-overlap")
    assert overlapping_req["error_code"] == "SECONDMENT_OVERLAP"
    assert overlapping_req["conflict"] == {
        "kind": "SECONDMENT",
        "project_name": f.extra.project_name,
        "starts_on": TODAY.isoformat(),
        "ends_on": TOMORROW.isoformat(),
        "status": "CONFIRMED",
    }
    post_loan_req = request(f, published, key="request-while-held", starts_on=next_day.isoformat())
    assert post_loan_req["error_code"] == "LOAN_NOT_RETURNED"
    assert post_loan_req["conflict"] == {
        "kind": "SECONDMENT",
        "project_name": f.extra.project_name,
        "starts_on": TODAY.isoformat(),
        "ends_on": TOMORROW.isoformat(),
        "status": "CONFIRMED",
    }
    loan.status = "RETURNED"
    loan.save(update_fields=["status"])
    assert decide(f, overlapping, key="returned-conflict")["error_code"] == "SECONDMENT_OVERLAP"
    f.period.ends_on = next_day
    f.period.save(update_fields=["ends_on"])
    future = PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.receiver_person,
        starts_on=next_day + timedelta(days=1),
        classification="FULL_TIME",
        evidence=f.evidence,
        confirmed_by=f.original,
    )
    assert decide(f, pending, key="ownership-conflict")["status"] == "FAILED"
    future.delete()
    f.period.ends_on = None
    f.period.save(update_fields=["ends_on"])
    assert decide(f, pending, key="free-day")["status"] == "SUCCEEDED"


@pytest.mark.parametrize(
    ("employment_type", "status", "error_code"),
    [
        ("实习生", "FAILED", "CLASSIFICATION_INELIGIBLE"),
        ("兼职劳务", "NEEDS_VERIFICATION", "CLASSIFICATION_UNVERIFIED"),
        ("", "NEEDS_VERIFICATION", "CLASSIFICATION_UNVERIFIED"),
        ("全职", "SUCCEEDED", ""),
    ],
)
def test_release_follows_person_master_employment_type_not_period(
    roster, employment_type, status, error_code
):
    f = roster
    # 期间里记的是全职；当前办理只看人员主库员工类型。
    f.worker.employment_type = employment_type
    f.worker.save(update_fields=["employment_type"])
    result = release(f)
    assert (result["status"], result["error_code"]) == (status, error_code)
    assert PersonnelArrangement.objects.filter(kind="RELEASE").exists() == (not error_code)


def test_transfer_request_rechecks_person_master_employment_type(roster):
    f = roster
    published = release(f)
    f.worker.employment_type = "实习生"
    f.worker.save(update_fields=["employment_type"])
    # 跨 PM 申请先复核释放记录；员工类型变了，原释放不再成立，申请方不可见该人员。
    cross = request(f, published)
    assert (cross["status"], cross["error_code"]) == ("FAILED", "FORBIDDEN")
    # 同一 PM 内换项直接由办理校验员工类型。
    payload = request_row(f, project_id=f.local.pk, represented_pm_id=f.original_person.pk)
    same = services.request_personnel_transfers(f.original, request_key="same", rows=[payload])[0]
    assert (same["status"], same["error_code"]) == ("FAILED", "CLASSIFICATION_INELIGIBLE")
    assert not PersonnelArrangement.objects.filter(kind="TRANSFER").exists()


def test_transfer_activation_records_current_employment_type_in_new_period(roster, monkeypatch):
    f = roster
    # 旧期间是待核实；人员主库为全职时可以办理，新期间记下当时的员工类型。
    f.period.classification = "UNKNOWN"
    f.period.save(update_fields=["classification"])
    f.worker.employment_type = "全职"
    f.worker.save(update_fields=["employment_type"])
    confirmed = decide(f, request(f, release(f)))
    assert confirmed["status"] == "SUCCEEDED"
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    f.period.refresh_from_db()
    assert f.period.classification == "UNKNOWN"
    period = PersonnelManagementPeriod.objects.get(person=f.worker, starts_on=TOMORROW)
    assert period.classification == "FULL_TIME"
    employment = PersonnelScheduleEvidence.objects.get(source_system="hr_employment_type")
    assert employment.source_version == "全职"
    assert period.evidence.snapshot["classification_evidence_id"] == employment.pk


def test_employment_type_evidence_is_idempotent_per_source_value(roster):
    from modules.annotation.use_cases.personnel_scheduling import (
        SchedulingConflict,
        SchedulingVerificationRequired,
    )
    from modules.annotation.use_cases.personnel_scheduling_state import (
        employment_type_evidence,
    )

    f = roster
    first = employment_type_evidence(f.worker)
    assert employment_type_evidence(f.worker).pk == first.pk
    f.worker.employment_type = " 实习生 "
    second = employment_type_evidence(f.worker)
    assert second.pk != first.pk
    assert (second.source_version, second.snapshot["classification"]) == (" 实习生 ", "INTERN")
    assert PersonnelScheduleEvidence.objects.filter(source_system="hr_employment_type").count() == 2
    # 同一原值的证据被改动过时不能沿用。
    PersonnelScheduleEvidence.objects.filter(pk=first.pk).update(
        snapshot={"employment_source_value": "FULL_TIME", "classification": "INTERN"}
    )
    f.worker.employment_type = "FULL_TIME"
    with pytest.raises(SchedulingConflict, match="CLASSIFICATION_EVIDENCE_CONFLICT"):
        employment_type_evidence(f.worker)
    f.worker.employment_type = "PART_TIME"
    with pytest.raises(SchedulingVerificationRequired, match="CLASSIFICATION_UNVERIFIED"):
        employment_type_evidence(f.worker)


def test_release_batch_keeps_success_and_returns_missing_classification(roster):
    f = roster
    unclassified = Person.objects.create(
        employee_no="NO-EVIDENCE", name="未知", employment_status="EMPLOYED"
    )
    ProjectMember.objects.create(
        project=f.source,
        person=unclassified,
        member_type="INTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        name_snapshot=unclassified.name,
    )
    row = dict(
        project_id=f.source.pk,
        represented_pm_id=f.original_person.pk,
        starts_on=TOMORROW.isoformat(),
    )
    result = services.publish_personnel_releases(
        f.original,
        request_key="mixed",
        rows=[
            dict(row, person_id=f.worker.pk),
            dict(row, person_id=unclassified.pk),
            dict(row, person_id=99999),
        ],
    )
    assert [item["status"] for item in result] == ["SUCCEEDED", "NEEDS_VERIFICATION", "FAILED"]
    assert result[1]["error_code"] == "MANAGEMENT_UNVERIFIED"
    assert PersonnelArrangement.objects.filter(kind="RELEASE").count() == 1
    assert PersonnelScheduleEvent.objects.filter(action="release_published").count() == 1


def test_initial_roster_writes_explicit_periods_and_work_without_backfilling(roster, settings):
    f = roster
    pmo, pmo_person = create_ready_actor(settings, suffix="roster-pmo")
    grant_operation(pmo_person, "annotation.view_project", scope="all")
    grant_operation(pmo_person, "annotation.confirm_personnel_schedule", scope="all")
    assert not pmo.is_superuser
    worker = Person.objects.create(
        employee_no="VERIFIED",
        name="已确认",
        employment_status="LEAVING",
        employment_type="往届实习生",
    )
    started = TODAY - timedelta(days=3)
    result = services.confirm_personnel_roster(
        pmo,
        request_key="initial",
        rows=[
            {
                "person_id": worker.pk,
                "represented_pm_id": f.original_person.pk,
                # 调用方传入的类型不再生效，人员类型只由人员主库员工类型得出。
                "classification": "FULL_TIME",
                "starts_on": started.isoformat(),
                "projects": [
                    {
                        "project_id": f.source.pk,
                        "starts_on": started.isoformat(),
                        "manager_id": f.original_person.pk,
                        "manager_starts_on": started.isoformat(),
                    }
                ],
                "evidence": {
                    "source_system": "verified-roster",
                    "source_key": "workers/10",
                    "source_version": "1",
                    "snapshot": {"roster_row": "workers/10"},
                },
            }
        ],
    )[0]
    assert result["status"] == "SUCCEEDED"
    period = PersonnelManagementPeriod.objects.get(person=worker)
    assert period.starts_on == started
    assert period.classification == result["result"]["classification"] == "INTERN"
    assert period.confirmed_by == pmo
    assert period.evidence.snapshot == {"roster_row": "workers/10"}
    employment = PersonnelScheduleEvidence.objects.get(
        pk=result["result"]["classification_evidence_id"]
    )
    assert (employment.source_system, employment.source_key, employment.source_version) == (
        "hr_employment_type",
        str(worker.pk),
        "往届实习生",
    )
    assert employment.snapshot == {
        "employment_source_value": "往届实习生",
        "classification": "INTERN",
    }
    assert not worker.project_members.exists()
    assert PersonnelArrangement.objects.get(person=worker, kind="WORK").starts_on == started
    assert SchedulingProjectManagerPeriod.objects.get(project=f.source).starts_on == started


def initial_roster_row(f, *, person=None, starts_on=TODAY):
    return {
        "person_id": (person or f.worker).pk,
        "represented_pm_id": f.original_person.pk,
        "starts_on": starts_on,
        "projects": [
            {"project_id": f.source.pk, "manager_id": f.original_person.pk, "starts_on": starts_on}
        ],
        "evidence": {
            "source_system": "verified-roster",
            "source_key": "initial/worker",
            "source_version": "1",
            "snapshot": {"roster_row": "initial/worker"},
        },
    }


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("different-project", "ROSTER_SCOPE_UNVERIFIED"),
        ("past-before-membership", "ROSTER_SCOPE_UNVERIFIED"),
        ("missing-project-pm-history", "ROSTER_SCOPE_UNVERIFIED"),
        ("past-project-pm-claim", "ROSTER_SCOPE_UNVERIFIED"),
        ("unmapped-employment-type", ""),
        ("current-own", ""),
        ("verified-history", ""),
    ],
)
def test_pm_initial_roster_requires_person_project_and_date_evidence(roster, case, error):
    f = roster
    f.period.delete()
    f.worker.personnelarrangement_set.all().delete()
    starts_on = TODAY
    if case == "different-project":
        f.worker.project_members.filter(project=f.source).update(project=f.target)
    elif case == "past-before-membership":
        starts_on = TODAY - timedelta(days=11)
    elif case in {"missing-project-pm-history", "verified-history"}:
        starts_on = TODAY - timedelta(days=2)
    elif case == "unmapped-employment-type":
        f.worker.employment_type = "兼职劳务"
        f.worker.save(update_fields=["employment_type"])
    row = initial_roster_row(f, starts_on=starts_on)
    if case == "past-project-pm-claim":
        row["projects"][0]["manager_starts_on"] = TODAY - timedelta(days=1)
    if case == "verified-history":
        SchedulingProjectManagerPeriod.objects.create(
            project=f.source,
            manager=f.original_person,
            starts_on=starts_on - timedelta(days=1),
            evidence=f.evidence,
            confirmed_by=f.original,
        )
    result = services.confirm_personnel_roster(f.original, request_key=case, rows=[row])[0]
    assert result["status"] == ("NEEDS_VERIFICATION" if error else "SUCCEEDED")
    assert result["error_code"] == error
    assert PersonnelManagementPeriod.objects.filter(person=f.worker).exists() == (not error)
    if error:
        return
    employment = PersonnelScheduleEvidence.objects.filter(source_system="hr_employment_type")
    if case == "unmapped-employment-type":
        # 员工类型对应不上时名单仍可确认管理 PM，人员类型记为待核实，不生成类型证据。
        assert result["result"]["classification"] == "UNKNOWN"
        assert result["result"]["classification_evidence_id"] is None
        assert not employment.exists()
    else:
        assert result["result"]["classification"] == "FULL_TIME"
        assert result["result"]["classification_evidence_id"] == employment.get().pk
    period = PersonnelManagementPeriod.objects.get(person=f.worker)
    assert period.classification == result["result"]["classification"]


def test_initial_roster_rejects_forged_employment_type_evidence(roster):
    f = roster
    f.period.delete()
    f.worker.personnelarrangement_set.all().delete()
    row = initial_roster_row(f)
    # 与系统自动生成的证据一模一样也不行：这个来源只能由调配模块自己写入。
    row["evidence"] = {
        "source_system": "hr_employment_type",
        "source_key": str(f.worker.pk),
        "source_version": "FULL_TIME",
        "snapshot": {"employment_source_value": "FULL_TIME", "classification": "FULL_TIME"},
    }
    result = services.confirm_personnel_roster(f.original, request_key="forged", rows=[row])[0]
    assert result["error_code"] == "ROSTER_EVIDENCE_CONFLICT"
    assert not PersonnelManagementPeriod.objects.filter(person=f.worker).exists()
    assert not PersonnelScheduleEvidence.objects.filter(source_system="hr_employment_type").exists()


def test_initial_roster_requires_explicit_all_scope_confirm_for_cross_pm(roster, settings):
    f = roster
    pmo, person = create_ready_actor(settings, suffix="roster-read-only")
    grant_operation(person, "annotation.view_project", scope="all")
    grant_operation(person, "annotation.confirm_personnel_schedule", scope="self")
    row = initial_roster_row(f)
    row["person_id"] = 99999999
    result = services.confirm_personnel_roster(pmo, request_key="no-confirm-all", rows=[row])[0]
    assert result["error_code"] == "FORBIDDEN"


def test_missing_person_and_cached_missing_result_both_require_current_project_permission(roster):
    f = roster
    row = {
        "person_id": f.worker.pk,
        "project_id": f.source.pk,
        "represented_pm_id": f.original_person.pk,
        "starts_on": TOMORROW,
    }
    rows = [row, dict(row, person_id=99999999)]
    original = services.publish_personnel_releases(f.original, request_key="scope", rows=rows)
    assert [result["error_code"] for result in original] == ["", "FORBIDDEN"]
    batch = PersonnelScheduleRequest.objects.get(actor=f.original, request_key="scope")
    batch.missing_results = {
        str(rows[1]["person_id"]): {**original[1], "error_code": "PERSON_NOT_FOUND"}
    }
    batch.save(update_fields=["missing_results"])
    assert (
        services.publish_personnel_releases(f.original, request_key="scope", rows=rows) == original
    )
    PermissionScope.objects.filter(
        person=f.original_person, permission__codename="release_personnel_schedule"
    ).delete()
    for key in ("scope", "new-without-scope"):
        results = services.publish_personnel_releases(f.original, request_key=key, rows=rows)
        assert [(result["error_code"], result["result"]) for result in results] == [
            ("FORBIDDEN", {}),
            ("FORBIDDEN", {}),
        ]


@pytest.mark.parametrize("action", ["publish", "same-pm", "cross-pm"])
def test_project_permission_does_not_expose_unrelated_person_existence_or_eligibility(
    roster, action
):
    f = roster
    other = Person.objects.create(
        employee_no="PRIVATE", name="非本项目人员", employment_status="LEFT"
    )
    ProjectMember.objects.create(
        project=f.extra,
        person=other,
        member_type="INTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        name_snapshot=other.name,
    )
    if action == "publish":
        caller = f.pa
        service = services.publish_personnel_releases
        row = dict(
            project_id=f.source.pk, represented_pm_id=f.original_person.pk, starts_on=TOMORROW
        )
    else:
        service = services.request_personnel_transfers
        if action == "same-pm":
            caller = f.original
            row = request_row(f, project_id=f.local.pk, represented_pm_id=f.original_person.pk)
        else:
            caller = f.receiver
            # A real release belongs to a different person and cannot authorize this row.
            row = request_row(f, release(f), original_project_id=f.extra.pk)
    rows = [dict(row, person_id=other.pk), dict(row, person_id=99999999)]
    for lifecycle in ("LEFT", "EMPLOYED"):
        Person.objects.filter(pk=other.pk).update(employment_status=lifecycle)
        key = f"scope-{action}-{lifecycle}"
        for _ in range(2):
            results = service(caller, request_key=key, rows=rows)
            assert [(r["error_code"], r["result"]) for r in results] == [("FORBIDDEN", {})] * 2


def test_pa_request_in_same_pm_line_requires_origin_project_scope(roster):
    f = roster
    grant_operation(f.pa_role.person, "annotation.request_personnel_schedule", scope="self")
    ProjectRoleAssignment.objects.create(project=f.local, person=f.pa_role.person, role="PA")
    f.pa_role.delete()
    f.period.delete()
    f.worker.manager = None
    f.worker.save(update_fields=["manager"])
    row = request_row(f, project_id=f.local.pk, represented_pm_id=f.original_person.pk)
    result = services.request_personnel_transfers(f.pa, request_key="target-only", rows=[row])[0]
    assert result["error_code"] == "FORBIDDEN"
    ProjectRoleAssignment.objects.create(project=f.source, person=f.pa_role.person, role="PA")
    result = services.request_personnel_transfers(f.pa, request_key="both-projects", rows=[row])[0]
    assert result["error_code"] == "MANAGEMENT_UNVERIFIED"


def test_personnel_mutations_do_not_disclose_existence_without_a_bound_record(roster):
    f = roster
    published = release(f)
    pending = request(f, published)
    confirmed = decide(f, pending)
    different_person = Person.objects.create(name="与安排无关")
    operations = [
        (services.change_personnel_releases, f.original, decision_row(f, published)),
        (services.decide_personnel_transfers, f.original, decision_row(f, pending)),
        (services.cancel_personnel_transfers, f.receiver, edit_row(f, confirmed)),
    ]
    for service, actor, row in operations:
        rows = [dict(row, person_id=different_person.pk), dict(row, person_id=99999999)]
        assert [
            item["error_code"] for item in service(actor, request_key=service.__name__, rows=rows)
        ] == ["FORBIDDEN", "FORBIDDEN"]
    row = initial_roster_row(f)
    rows = [dict(row, person_id=different_person.pk), dict(row, person_id=99999999)]
    assert [
        item["error_code"]
        for item in services.confirm_personnel_roster(f.original, request_key="unproven", rows=rows)
    ] == ["ROSTER_SCOPE_UNVERIFIED", "ROSTER_SCOPE_UNVERIFIED"]


def test_own_request_can_replay_after_release_withdrawal(roster):
    f = roster
    published = release(f)
    pending = request(f, published)
    withdrawn = services.withdraw_personnel_releases(
        f.original, request_key="withdraw-for-replay", rows=[decision_row(f, published)]
    )[0]
    assert withdrawn["result"]["status"] == "WITHDRAWN"
    assert request(f, published) == pending


def test_transfer_within_finite_management_period_starts_new_open_period(roster, monkeypatch):
    f = roster
    f.period.ends_on = TOMORROW + timedelta(days=7)
    f.period.save(update_fields=["ends_on"])
    confirmed = decide(f, request(f, release(f)))
    assert confirmed["status"] == "SUCCEEDED"
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    f.period.refresh_from_db()
    assert f.period.ends_on == TODAY
    assert PersonnelManagementPeriod.objects.get(pk=result["management_period_id"]).ends_on is None


def test_transfer_after_finite_management_period_is_rejected(roster):
    f = roster
    f.period.ends_on = TODAY
    f.period.save(update_fields=["ends_on"])
    confirmed = decide(f, request(f, release(f)))
    assert confirmed["error_code"] == "OWNERSHIP_BOUNDARY"


def test_transfer_preserves_finite_target_work_and_continues_after_it(roster, monkeypatch):
    f = roster
    end = TOMORROW + timedelta(days=3)
    known_work = PersonnelArrangement.objects.create(
        project=f.target,
        person=f.worker,
        actor=f.receiver,
        manager=f.receiver_person,
        kind="WORK",
        status="ENDED",
        starts_on=TODAY,
        ends_on=end,
        version=1,
        source={"evidence_id": f.evidence.pk},
    )
    confirmed = decide(f, request(f, release(f)))
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    known_work.refresh_from_db()
    assert (known_work.status, known_work.starts_on, known_work.ends_on, known_work.version) == (
        "ENDED",
        TODAY,
        end,
        1,
    )
    assert PersonnelArrangement.objects.get(
        pk=result["target_work_id"]
    ).starts_on == end + timedelta(days=1)


def test_late_activation_preserves_other_memberships_after_the_planned_day(roster, monkeypatch):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    set_date(monkeypatch, TOMORROW + timedelta(days=2))
    later = ProjectMember.objects.create(
        person=f.worker,
        project=f.local,
        member_type="INTERNAL",
        project_role="ANNOTATOR",
        work_type="OFFICIAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        name_snapshot=f.worker.name,
    )
    outcome = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert (outcome["status"], outcome["error_code"]) == ("BLOCKED", "FUTURE_PROJECT_MEMBERSHIP")
    later.refresh_from_db()
    assert later.status == "ACTIVE" and later.exited_at is None
    assert not f.worker.project_members.filter(project=f.target).exists()


def test_late_activation_keeps_verified_old_work_created_after_confirmation(roster, monkeypatch):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    later = TOMORROW + timedelta(days=2)
    known_work = PersonnelArrangement.objects.create(
        project=f.extra,
        person=f.worker,
        actor=f.original,
        manager=f.original_person,
        kind="WORK",
        status="ENDED",
        starts_on=later,
        ends_on=later,
        source={"evidence_id": f.evidence.pk, "transfer_id": confirmed["result"]["arrangement_id"]},
    )
    set_date(monkeypatch, later)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert (result["status"], result["error_code"]) == ("BLOCKED", "FUTURE_PROJECT_WORK")
    known_work.refresh_from_db()
    assert (known_work.status, known_work.starts_on, known_work.ends_on) == ("ENDED", later, later)
    assert f.worker.project_members.filter(status="ACTIVE").count() == 2


def test_second_transfer_cancels_previous_transfer_derived_future_work(roster, monkeypatch):
    f = roster
    finite_work_end = TODAY + timedelta(days=7)
    PersonnelArrangement.objects.create(
        project=f.target,
        person=f.worker,
        actor=f.receiver,
        manager=f.receiver_person,
        kind="WORK",
        status="ENDED",
        starts_on=TODAY,
        ends_on=finite_work_end,
        source={"evidence_id": f.evidence.pk},
    )
    first = decide(f, request(f, release(f)))
    set_date(monkeypatch, TOMORROW)
    activated = services.activate_personnel_transfer(
        first["result"]["arrangement_id"], version=first["version"]
    )
    continuation = PersonnelArrangement.objects.get(pk=activated["target_work_id"])
    assert continuation.starts_on == finite_work_end + timedelta(days=1)
    next_project = Project.objects.create(
        project_code="TRANSFER-NEXT",
        project_name="Transfer next",
        customer=f.target.customer,
        pm=f.receiver_person,
        status="OPERATING",
    )
    next_day = TODAY + timedelta(days=4)
    second = request(
        f,
        None,
        key="second-transfer",
        original_project_id=f.target.pk,
        project_id=next_project.pk,
        starts_on=next_day,
    )
    assert (second["status"], second["error_code"]) == ("SUCCEEDED", "")
    set_date(monkeypatch, next_day)
    result = services.activate_personnel_transfer(
        second["result"]["arrangement_id"], version=second["version"]
    )
    assert result["status"] == "ACTIVE"
    continuation.refresh_from_db()
    assert continuation.status == "CANCELLED"
    assert continuation.source["ended_by_transfer_id"] == result["arrangement_id"]
    assert list(
        f.worker.project_members.filter(status="ACTIVE").values_list("project_id", flat=True)
    ) == [
        next_project.pk,
    ]


@pytest.mark.parametrize("status", ["ENDED", "ACTIVE"])
def test_late_activation_preserves_verified_old_work_spanning_effective_day(
    roster, monkeypatch, status
):
    f = roster
    work_start = TODAY - timedelta(days=8)
    work_end = TODAY + timedelta(days=4)
    old_work = PersonnelArrangement.objects.create(
        project=f.extra,
        person=f.worker,
        actor=f.original,
        manager=f.original_person,
        kind="WORK",
        status=status,
        starts_on=work_start,
        ends_on=work_end,
        version=1,
        source={"evidence_id": f.evidence.pk},
    )
    confirmed = decide(f, request(f, release(f)))
    assert confirmed["status"] == "SUCCEEDED"
    set_date(monkeypatch, work_end + timedelta(days=2))
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert (result["status"], result.get("error_code")) == ("BLOCKED", "HISTORICAL_PROJECT_WORK")
    old_work.refresh_from_db()
    assert (old_work.status, old_work.starts_on, old_work.ends_on, old_work.version) == (
        status,
        work_start,
        work_end,
        1,
    )
    assert old_work.source == {"evidence_id": f.evidence.pk}
    assert f.worker.project_members.filter(status="ACTIVE").count() == 2


@pytest.mark.parametrize(
    ("workflow_version", "url"), [(1, "  "), (1, "invalid-url"), (2, "https://example.com/proof")]
)
def test_incomplete_final_acceptance_requires_verification(roster, workflow_version, url):
    f = roster
    AcceptanceBatch.objects.create(
        project=f.target,
        sequence=1,
        title="凭据待核实",
        delivery_scope="最终",
        amount=1,
        recorded_by=f.receiver,
        is_final=True,
        status="ACCEPTED",
        workflow_version=workflow_version,
        confirmed_on=TODAY,
        evidence_url=url,
        effective_at=timezone.now() if workflow_version != 2 else None,
    )
    result = request(f, release(f))
    assert (result["status"], result["error_code"]) == (
        "NEEDS_VERIFICATION",
        "FINAL_ACCEPTANCE_UNVERIFIED",
    )


def test_maximum_transfer_date_does_not_abort_the_batch(roster):
    f = roster
    row = request_row(
        f, project_id=f.local.pk, represented_pm_id=f.original_person.pk, starts_on=date.max
    )
    results = services.request_personnel_transfers(
        f.original, request_key="max-date", rows=[row, dict(row, person_id=99999999)]
    )
    assert results[0]["result"]["status"] == "CONFIRMED"
    assert results[0]["result"]["starts_on"] == date.max.isoformat()
    assert results[1]["error_code"] == "FORBIDDEN"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("operation", ["release", "activate"])
def test_project_role_edit_and_scheduling_do_not_deadlock(roster, monkeypatch, operation):
    f = roster
    if operation == "activate":
        confirmed = decide(f, request(f, release(f)))
        set_date(monkeypatch, TOMORROW)
        workflow = personnel_transfers
        project = f.target

        def schedule():
            return services.activate_personnel_transfer(
                confirmed["result"]["arrangement_id"], version=confirmed["version"]
            )
    else:
        workflow = personnel_releases
        project = f.source

        def schedule():
            return release(f)

    actor, editor = (f.original, f.original_person)
    project.is_legacy = False
    project.project_origin = "HISTORICAL_IMPORT"
    project.save(update_fields=["is_legacy", "project_origin"])
    grant_operation(editor, "annotation.view_project", scope="all")
    grant_operation(editor, "annotation.edit_project_basics", scope="all")
    edit_has_project = Event()
    schedule_has_person = Event()
    role_snapshots = projects.role_snapshots
    lock_projects = workflow.lock_schedule_projects

    def pause_after_project_lock(*args, **kwargs):
        edit_has_project.set()
        assert schedule_has_person.wait(timeout=10)
        return role_snapshots(*args, **kwargs)

    def pause_after_person_lock(*ids):
        assert edit_has_project.wait(timeout=10)
        schedule_has_person.set()
        return lock_projects(*ids)

    def edit():
        return services.update_project(
            actor, project.pk, {"version": project.version, "pa_ids": [f.worker.pk]}
        )

    def in_connection(fn):
        close_old_connections()
        try:
            return fn()
        finally:
            connections.close_all()

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as executor:
        patch.setattr(projects, "role_snapshots", pause_after_project_lock)
        patch.setattr(workflow, "lock_schedule_projects", pause_after_person_lock)
        mutation = executor.submit(in_connection, edit)
        scheduling = executor.submit(in_connection, schedule)
        assert mutation.result(timeout=15)["pa_ids"] == [f.worker.pk]
        result = scheduling.result(timeout=15)
    assert result["error_code"] == "PROJECT_BUSY"
    assert schedule()["status"] == ("ACTIVE" if operation == "activate" else "SUCCEEDED")


def test_due_but_blocked_plan_can_be_cancelled_after_lifecycle_change(roster, monkeypatch):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    Person.objects.filter(pk=f.worker.pk).update(employment_status="LEAVING")
    set_date(monkeypatch, TOMORROW)
    pk = confirmed["result"]["arrangement_id"]
    assert (
        services.activate_personnel_transfer(pk, version=confirmed["version"])["status"]
        == "BLOCKED"
    )
    cancelled = services.cancel_personnel_transfers(
        f.receiver, request_key="cancel-blocked", rows=[edit_row(f, confirmed)]
    )[0]
    assert cancelled["result"]["status"] == "CANCELLED"
    assert not pool(f)


@pytest.mark.parametrize("status", ["FINAL_DELIVERED", "ACCEPTING"])
def test_project_in_final_delivery_or_acceptance_can_receive_transfer_before_completion(
    roster,
    status,
):
    f = roster
    f.target.status = status
    f.target.save(update_fields=["status"])
    assert request(f, release(f))["result"]["status"] == "PENDING"


@pytest.mark.parametrize("workflow_version", [1, 2])
def test_final_acceptance_blocks_activation_even_without_invoicing(
    roster, monkeypatch, workflow_version
):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    f.target.status = "ACCEPTING"
    f.target.save(update_fields=["status"])
    AcceptanceBatch.objects.create(
        project=f.target,
        sequence=1,
        title="最终验收",
        delivery_scope="最终",
        amount=1,
        recorded_by=f.receiver,
        is_final=True,
        status="ACCEPTED",
        workflow_version=workflow_version,
        confirmed_on=TODAY if workflow_version == 1 else None,
        evidence_url="https://example.com/customer-confirmation" if workflow_version == 1 else "",
        effective_at=timezone.now() if workflow_version == 2 else None,
    )
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "BLOCKED"
    assert result["error_code"] == "PROJECT_INELIGIBLE"


def test_transfer_activation_consumes_current_release_and_closes_finite_work(roster, monkeypatch):
    f = roster
    previous = release(f)
    pending = request(f, previous)
    services.withdraw_personnel_releases(
        f.original, request_key="withdraw", rows=[decision_row(f, previous)]
    )
    republished = release(f, key="publish-again")
    confirmed = decide(f, pending)
    assert confirmed["result"]["status"] == "CONFIRMED"
    PersonnelArrangement.objects.filter(person=f.worker, project=f.extra, kind="WORK").update(
        status="ENDED", ends_on=TOMORROW + timedelta(days=7)
    )
    set_date(monkeypatch, TOMORROW)
    active = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert active["status"] == "ACTIVE"
    assert (
        PersonnelArrangement.objects.get(pk=republished["result"]["arrangement_id"]).status
        == "TAKEN"
    )
    assert (
        PersonnelArrangement.objects.get(person=f.worker, project=f.extra, kind="WORK").ends_on
        == TODAY
    )


def test_release_replay_checks_current_person_scope_and_reschedule_keeps_memberships(roster):
    f = roster
    published = release(f)
    new_start = TOMORROW + timedelta(days=4)
    changed = services.change_personnel_releases(
        f.original,
        request_key="release-date",
        rows=[decision_row(f, published, starts_on=new_start.isoformat())],
    )[0]
    assert changed["result"]["starts_on"] == new_start.isoformat()
    assert f.worker.project_members.filter(status="ACTIVE").count() == 2
    assert f.worker.personnelarrangement_set.filter(kind="TRANSFER").count() == 0

    f.worker.manager = f.receiver_person
    f.worker.save(update_fields=["manager"])
    f.period.manager = f.receiver_person
    f.period.save(update_fields=["manager"])
    assert release(f)["error_code"] == "FORBIDDEN"


def test_activation_rolls_back_members_and_audit_if_outbox_write_fails(roster, monkeypatch):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    set_date(monkeypatch, TOMORROW)
    pk = confirmed["result"]["arrangement_id"]
    original_create = PersonnelScheduleEvent.objects.create

    def fail_once(**kwargs):
        raise RuntimeError("isolated outbox write failure")

    with monkeypatch.context() as patch:
        patch.setattr(PersonnelScheduleEvent.objects, "create", fail_once)
        with pytest.raises(RuntimeError, match="outbox write failure"):
            services.activate_personnel_transfer(pk, version=confirmed["version"])

    assert PersonnelScheduleEvent.objects.create == original_create
    assert (
        f.worker.project_members.filter(
            status="ACTIVE", project_id__in=[f.source.pk, f.extra.pk]
        ).count()
        == 2
    )
    assert not f.worker.project_members.filter(project=f.target).exists()
    assert PersonnelArrangement.objects.get(pk=pk).status == "CONFIRMED"
    assert not PersonnelScheduleEvidence.objects.filter(
        source_system="personnel_transfer", source_key=str(pk)
    ).exists()
    assert not BusinessOperation.objects.filter(
        action="personnel_schedule.transfer_activated", object_id=pk
    ).exists()
    assert (
        services.activate_personnel_transfer(pk, version=confirmed["version"])["status"] == "ACTIVE"
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("action", ["change", "cancel"])
def test_due_task_racing_with_change_or_cancel_applies_at_most_one_transition(
    roster, monkeypatch, action
):
    f = roster
    confirmed = decide(f, request(f, release(f)))
    set_date(monkeypatch, TOMORROW)
    pk = confirmed["result"]["arrangement_id"]
    barrier = Barrier(2)

    def race(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return fn()
        finally:
            connections.close_all()

    def edit():
        if action == "cancel":
            return services.cancel_personnel_transfers(
                f.receiver, request_key="race-cancel", rows=[edit_row(f, confirmed)]
            )[0]
        return services.change_personnel_transfers(
            f.receiver,
            request_key="race-change",
            rows=[edit_row(f, confirmed, starts_on=(TOMORROW + timedelta(days=1)).isoformat())],
        )[0]

    def activate():
        return services.activate_personnel_transfer(pk, version=confirmed["version"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        mutation = executor.submit(race, edit)
        activation = executor.submit(race, activate)
        result = mutation.result(timeout=15)
        task = activation.result(timeout=15)
    if result["status"] == "SUCCEEDED":
        assert task["status"] == "STALE"
        assert f.worker.project_members.filter(status="ACTIVE").count() == 2
    else:
        assert result["error_code"] == "VERSION_CONFLICT"
        assert task["status"] == "ACTIVE"
        assert f.worker.project_members.filter(status="ACTIVE").count() == 1
