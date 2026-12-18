"""Regression tests covering all 15 independent review findings (R1-R15) across P0 + P1."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.granular_settlement_helpers import create_settlement_context
from tests.test_finance_approval_records import (
    config as finance_config,  # noqa: F401 - pytest fixture
)
from tests.test_finance_approval_records import (
    configure as finance_configure,  # noqa: F401 - pytest fixture
)
from tests.test_finance_approval_records import facts, observe, source
from tests.test_granular_settlement import grant as settlement_grant

from modules.annotation import services as annotation_services
from modules.annotation.models import (
    Customer,
    ExternalWorkSubject,
    PartTimeSettlementImport,
    PersonnelArrangement,
    Project,
    ProjectMember,
    ProjectOutputParticipation,
    ProjectRequirement,
    SettlementReceipt,
)
from modules.annotation.subproject_queries import subproject_creator
from modules.annotation.use_cases import output_participation, personnel_transfers
from modules.annotation.use_cases.operations.explanations import _reason_permitted
from modules.annotation.use_cases.project_finance_reads import (
    project_settlement_receipt_detail,
    project_settlement_receipts,
)
from modules.annotation.use_cases.project_read_authorization import ProjectReadAuthorization
from modules.hr import services as hr_services
from modules.hr.models import (
    Candidate,
    ContractRenewal,
    EmploymentAssignment,
    EmploymentContract,
    OnboardingAccountRequest,
    OnboardingAnomaly,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonnelChange,
    RenewalSigningAttempt,
    Resignation,
    TrainingAccountExit,
)
from modules.hr.tests.test_late_approval import (
    release_setup,  # noqa: F401 - pytest fixture
)
from modules.hr.use_cases import (
    approval_changes,
    contract_exit,
    direct_onboarding_contract,
    local_onboarding_account,
    onboarding_anomalies,
    renewal_signing,
)
from modules.iam import services as iam_services
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    UserPersonLink,
)
from modules.iam.use_cases import authorization as iam_authorization
from modules.iam.use_cases import permission_conversion
from modules.integration import services as integration_services
from modules.integration.models import (
    ApprovalTargetMapping,
    FinanceApprovalRecord,
    PartTimeAttachmentArchive,
)
from modules.integration.types import DirectContractResult
from modules.integration.use_cases import (
    finance_approval_archive,
    personal_attendance,
)
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
User = get_user_model()
BJ = ZoneInfo("Asia/Shanghai")


# ---------------------------------------------------------------------------
# R1: APPLICATION_OPERATIONS "restricted" must not break own claim/subproject/conversion
#     or leak edit_application to assigned-only reviewers
# ---------------------------------------------------------------------------
def test_r1_application_restricted_scope_allows_own_and_blocks_assigned_only_and_conversion(
    settings,
):
    settings.PROJECT_FLOW_REVISION = 7
    activate_granular_permissions()
    pm, pm_person = create_ready_actor(settings, suffix="r1-pm")
    grant_operation(pm_person, "annotation.view_project", "self")
    grant_operation(pm_person, "annotation.view_application", "self")
    grant_operation(pm_person, "annotation.view_application", "assigned")
    grant_operation(pm_person, "annotation.edit_application", "self")
    grant_operation(pm_person, "annotation.claim_requirement", "self")
    grant_operation(pm_person, "annotation.view_available_requirements", "all")
    grant_operation(pm_person, "annotation.create_subproject", "self")

    # Effective summary is "restricted", yet own application operations remain allowed.
    assert iam_services.business_permission_scope(pm, "annotation.view_application") == "restricted"
    assert iam_services.business_has_permission(
        pm, "annotation.view_application", owner_person_id=pm_person.pk
    )
    assert not iam_services.business_has_permission(
        pm, "annotation.view_application", owner_person_id=pm_person.pk + 999
    )
    auth = ProjectReadAuthorization(pm)
    assert auth.has_permission(pm, "annotation.view_application", owner_person_id=pm_person.pk)
    assert not auth.has_permission(
        pm, "annotation.view_application", owner_person_id=pm_person.pk + 999
    )
    caps = annotation_services.capabilities(pm)["operations"]
    assert caps["annotation.claim_requirement"] is True
    assert caps["annotation.create_subproject"] is True
    assert subproject_creator(pm, flow_revision=7).pk == pm_person.pk

    # Assigned-only reviewer with edit_application:self must NOT gain edit_application capability.
    reviewer, reviewer_person = create_ready_actor(settings, suffix="r1-reviewer")
    grant_operation(reviewer_person, "annotation.view_application", "assigned")
    grant_operation(reviewer_person, "annotation.edit_application", "self")
    reviewer_caps = annotation_services.capabilities(reviewer)["operations"]
    assert reviewer_caps["annotation.view_application"] is True
    assert reviewer_caps["annotation.edit_application"] is False

    # Permission conversion simulation must not crash with KeyError('restricted').
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    superuser = User.objects.create_superuser(username="r1-admin", password="unused")
    preview = permission_conversion.preview_permission_conversion(superuser)
    assert isinstance(preview, dict)


# ---------------------------------------------------------------------------
# R2: recover_part_time_attachments avoids exhausted loops, starvation, and multi-file misses
# ---------------------------------------------------------------------------
def test_r2_recover_part_time_attachments_skips_exhausted_and_recovers_second_attachment(
    finance_config,  # noqa: F811
    monkeypatch,
):
    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    integration_services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    snapshot = integration_services.part_time_source_snapshot(
        record.pk, generation=record.approved_generation
    )
    first_att = snapshot["attachments"][0]

    # Case 1: Parse-exhausted import (attempts=4, match_state=PENDING) must NOT be requeued.
    arch1 = PartTimeAttachmentArchive.objects.create(
        record=record,
        occurrence_key=first_att["occurrence_key"],
        source_reference=first_att["source_reference"],
        generation=record.approved_generation,
        state="ARCHIVED",
        storage_name="part-time-approvals/r2-1.bin",
        content_digest="a" * 64,
        byte_count=10,
    )
    imp1 = PartTimeSettlementImport.objects.create(
        attachment=arch1,
        generation=record.approved_generation,
        state="EXHAUSTED",
        attempts=4,
        match_state="PENDING",
        match_attempts=0,
    )
    enqueued = []
    monkeypatch.setattr(
        finance_approval_archive, "_enqueue", lambda *args, **kwargs: enqueued.append(args)
    )
    assert finance_approval_archive.recover_part_time_attachments(limit=10) == 0
    assert enqueued == []

    # Case 2: Stale-generation exhausted import (attempts=4, generation behind) must NOT loop.
    imp1.generation = record.approved_generation - 1
    imp1.save(update_fields=["generation"])
    assert finance_approval_archive.recover_part_time_attachments(limit=10) == 0

    # Case 3: Multi-attachment approved_snapshot with 2 attachments where only 1 is archived
    # MUST recover the missing 2nd attachment even if mutable record.attachments is empty.
    second_att = {
        **first_att,
        "occurrence_key": first_att["occurrence_key"] + "-2",
        "source_reference": first_att["source_reference"] + "-2",
    }
    record.approved_snapshot = {
        **record.approved_snapshot,
        "attachments": [first_att, second_att],
    }
    record.attachments = []
    record.save(update_fields=["approved_snapshot", "attachments"])
    imp1.generation = record.approved_generation
    imp1.state = "PARSED"
    imp1.match_state = "SUCCEEDED"
    imp1.save(update_fields=["generation", "state", "match_state"])

    recovered = finance_approval_archive.recover_part_time_attachments(limit=10)
    assert recovered == 1
    assert PartTimeAttachmentArchive.objects.filter(
        record=record, occurrence_key=second_att["occurrence_key"]
    ).exists()


# ---------------------------------------------------------------------------
# R3: maintain_renewal_signing handles multi-round, non_renewal, expired, no double-schedule
# ---------------------------------------------------------------------------
def test_r3_maintain_renewal_signing_multi_round_non_renewal_expired_and_no_double_schedule(
    settings, monkeypatch
):
    settings.HR_RENEWAL_ISSUANCE_ENABLED = True
    person = Person.objects.create(
        employee_no="R3-EMP-1",
        name="多轮续签员工",
        status="ACTIVE",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )

    # 1) Multi-round: round 1 archived, round 2 started with no attempt yet -> schedules round 2.
    r_multi = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": person.pk,
            "round_no": 2,
            "stage": "待发放合同",
            "file_state": "未生成",
            "record_version": 2,
        },
    )
    c1 = EmploymentContract.objects.create(
        status="ACTIVE",
        details={"source": renewal_signing.SOURCE, "pdf_path": "hr/renewals/r1.pdf"},
    )
    RenewalSigningAttempt.objects.create(
        renewal=r_multi,
        person=person,
        contract=c1,
        round_no=1,
        reference=f"mmos-renewal:{r_multi.pk}:1",
        task_id="task-r1-done",
        state="COMPLETED",
    )

    # 2) Active round 1 LAUNCHED due now -> scheduled ONCE (not doubled by late_attempts).
    r_active = ContractRenewal.objects.create(
        status="ACTIVE",
        details={"person_id": person.pk, "round_no": 1, "stage": "签署中", "record_version": 1},
    )
    att_active = RenewalSigningAttempt.objects.create(
        renewal=r_active,
        person=person,
        round_no=1,
        reference=f"mmos-renewal:{r_active.pk}:1",
        task_id="task-active-1",
        state="LAUNCHED",
    )

    # 3) request_non_renewal on TERMINATED attempt -> recovered by Beat.
    r_non = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": person.pk,
            "round_no": 1,
            "stage": "签署中",
            "non_renewal_request": {"requested_at": timezone.now().isoformat()},
            "record_version": 2,
        },
    )
    RenewalSigningAttempt.objects.create(
        renewal=r_non,
        person=person,
        round_no=1,
        reference=f"mmos-renewal:{r_non.pk}:1",
        task_id="task-non-1",
        state="TERMINATED",
        attempt_count=0,
    )

    scheduled = []
    monkeypatch.setattr(
        renewal_signing,
        "schedule_renewal_signing",
        lambda rid, attempt_id=None, followup_only=False: scheduled.append(
            (rid, attempt_id, followup_only)
        ),
    )
    renewal_signing.maintain_renewal_signing()

    assert (r_multi.pk, None, False) in scheduled
    assert scheduled.count((r_active.pk, None, False)) == 1
    assert (r_active.pk, att_active.pk, True) not in scheduled
    assert (r_non.pk, None, False) in scheduled

    # 4) Vendor "expired" transitions LAUNCHED attempt to TERMINATED and stops Beat polling.
    assert "expired" in renewal_signing.FINAL_VENDOR_FAILURE
    c_exp = EmploymentContract.objects.create(
        status="ACTIVE",
        details={"source": renewal_signing.SOURCE, "state": "launched"},
    )
    att_exp = RenewalSigningAttempt.objects.create(
        renewal=r_active,
        person=person,
        contract=c_exp,
        round_no=2,
        reference=f"mmos-renewal:{r_active.pk}:2",
        task_id="task-expired-1",
        state="LAUNCHED",
        lease=renewal_signing.uuid4(),
    )
    renewal_signing._apply_result(
        att_exp.pk,
        att_exp.lease,
        DirectContractResult(
            task_id="task-expired-1",
            person_id=person.pk,
            reference=att_exp.reference,
            raw_status="expired",
            task_completed=False,
            completed_at=None,
            contract_number="",
            signing_company="",
        ),
    )
    att_exp.refresh_from_db()
    assert att_exp.state == "TERMINATED"


# ---------------------------------------------------------------------------
# R4: Linked INACTIVE / LEFT superusers blocked on IAM admin, diagnosis, status, company
# ---------------------------------------------------------------------------
def test_r4_linked_inactive_or_left_superuser_blocked_on_all_iam_gates(settings):
    activate_granular_permissions()
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-r4"]
    su = User.objects.create_superuser(username="r4-su", password="unused")
    person = Person.objects.create(
        employee_no="R4-SU-1",
        name="离职超管",
        status="INACTIVE",
        person_type="INTERNAL",
        employment_status=Person.EmploymentStatus.LEFT,
    )
    UserPersonLink.objects.create(user=su, person=person, created_by=su)
    LoginGrant.objects.create(
        user=su, tenant_key="tenant-r4", employee_no="R4-SU-1", is_active=True
    )
    FeishuIdentity.objects.create(
        user=su,
        tenant_key="tenant-r4",
        open_id="ou-r4-su",
        employee_no="R4-SU-1",
        is_active=True,
    )

    with pytest.raises(PermissionDenied):
        iam_authorization.require(su, write=True)
    with pytest.raises(PermissionDenied):
        iam_authorization.require(su, write=False)
    with pytest.raises(PermissionDenied):
        iam_services.require_company_business_permission(su, "hr.change_primary_assignment")
    with pytest.raises(PermissionDenied):
        iam_services.require_permission_diagnosis(su)
    with pytest.raises(PermissionDenied):
        iam_services.require_system_status(su)

    info = iam_authorization.explanation(person, timezone.now())
    assert info["login_ready"] is False
    assert info["operations"] == []

    # LEGACY mode must also block linked INACTIVE/LEFT superuser on authorization.require.
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(PermissionDenied):
        iam_authorization.require(su, write=True)


# ---------------------------------------------------------------------------
# R5: _authorize_past_release: same-dept people scope, no self-release, fresh user, ceiling
# ---------------------------------------------------------------------------
def test_r5_past_release_same_dept_people_scope_blocks_self_inactive_and_ceiling(
    release_setup,  # noqa: F811
    settings,
):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    activate_granular_permissions()
    actor = release_setup.actor
    company = release_setup.company
    dept = release_setup.department
    target_person = release_setup.person
    evidence = release_setup.evidence
    event = evidence.event
    mapping = MAPPINGS["POSITION_TRANSFER"]
    event.approval_code = mapping.approval_code
    event.save(update_fields=["approval_code"])
    change = release_setup.change
    pos_old = Position.objects.create(
        position_code="R5-P1", position_name="旧岗", company=company, status="ACTIVE"
    )
    pos_new = Position.objects.create(
        position_code="R5-P2", position_name="新岗", company=company, status="ACTIVE"
    )
    target_person.position = pos_old
    target_person.save(update_fields=["position"])
    EmploymentAssignment.objects.filter(person=target_person, status="ACTIVE").update(
        position=pos_old
    )
    dept_map = ApprovalTargetMapping.objects.create(
        config=event.config,
        approval_code=event.approval_code,
        widget_id=mapping.fields["department"],
        external_value="dept-r5",
        kind="DEPARTMENT",
        department=dept,
        updated_by=actor,
    )
    pos_map = ApprovalTargetMapping.objects.create(
        config=event.config,
        approval_code=event.approval_code,
        widget_id=mapping.fields["position"],
        external_value="pos-r5",
        kind="POSITION",
        position=pos_new,
        updated_by=actor,
    )
    evidence.change_type = "POSITION_TRANSFER"
    evidence.department_mapping = dept_map
    evidence.position_mapping = pos_map
    evidence.department_mapping_version = dept_map.version
    evidence.position_mapping_version = pos_map.version
    evidence.save()
    change.change_type = "POSITION_TRANSFER"
    change.save(update_fields=["change_type"])

    # 1) Non-superuser cannot self-release own past change.
    self_actor, self_person = create_ready_actor(settings, suffix="r5-self")
    self_person.company = company
    self_person.organization = dept
    self_person.save(update_fields=["company", "organization"])
    self_person.assignments.filter(status="ACTIVE").update(company=company, organization=dept)
    grant_operation(self_person, "hr.change_primary_assignment", "all")
    change.person = self_person
    evidence.person = self_person
    change.save(update_fields=["person"])
    evidence.save(update_fields=["person"])
    with pytest.raises(PermissionDenied):
        approval_changes.release_past_change(self_actor, change.pk, reason="尝试自放行")

    # Restore target_person.
    change.person = target_person
    evidence.person = target_person
    change.save(update_fields=["person"])
    evidence.save(update_fields=["person"])

    # 2) Deactivated user fails in LEGACY mode even with stale in-memory user object.
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    stale_hr = User.objects.create_user(username="r5-stale-hr", is_active=True)
    stale_hr.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="manage_people")
    )
    User.objects.filter(pk=stale_hr.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        approval_changes.release_past_change(stale_hr, change.pk, reason="停用用户尝试放行")

    # 3) GRANULAR HR with scope="people" targeting target_person CAN release same-dept transfer.
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="GRANULAR")
    hr_actor, hr_person = create_ready_actor(settings, suffix="r5-hr")
    hr_person.company = company
    hr_person.organization = dept
    hr_person.save(update_fields=["company", "organization"])
    hr_person.assignments.filter(status="ACTIVE").update(company=company, organization=dept)
    perm = Permission.objects.get(
        content_type__app_label="hr", codename="change_primary_assignment"
    )
    ps = PermissionScope.objects.create(
        person=hr_person, permission=perm, scope="people", effect="allow", is_active=True
    )
    ps.people.add(target_person)

    released = approval_changes.release_past_change(
        hr_actor, change.pk, reason="同部门岗位变动放行"
    )
    assert released.status == "APPLIED"


# ---------------------------------------------------------------------------
# R6: Relative personal deny exception must NOT pollute potential_permissions or block HR
# ---------------------------------------------------------------------------
def test_r6_relative_personal_deny_exception_not_reported_as_potential_grant(settings):
    activate_granular_permissions()
    company = Organization.objects.create(
        organization_code="R6-CO", organization_name="R6公司", organization_type="COMPANY"
    )
    dept1 = Organization.objects.create(
        organization_code="R6-D1",
        organization_name="R6一部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
    )
    dept2 = Organization.objects.create(
        organization_code="R6-D2",
        organization_name="R6二部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
    )
    pos = Position.objects.create(
        position_code="R6-POS", position_name="专员", company=company, status="ACTIVE"
    )
    hr_actor, hr_person = create_ready_actor(settings, suffix="r6-hr")
    hr_person.company = company
    hr_person.organization = dept1
    hr_person.position = pos
    hr_person.save(update_fields=["company", "organization", "position"])
    hr_person.assignments.filter(status="ACTIVE").update(
        company=company, organization=dept1, position=pos
    )
    grant_operation(hr_person, "hr.change_primary_assignment", "all")

    _, target = create_ready_actor(settings, suffix="r6-target")
    target.company = company
    target.organization = dept1
    target.position = pos
    target.save(update_fields=["company", "organization", "position"])
    target.assignments.filter(status="ACTIVE").update(
        company=company, organization=dept1, position=pos
    )
    # Give target ONLY a relative personal DENY exception (zero allow on hr.view_people).
    grant_operation(target, "hr.view_people", "department", effect="deny")

    impact = iam_services.assignment_authorization_impact(
        hr_actor,
        target.pk,
        company_id=company.pk,
        department_id=dept2.pk,
        position_id=pos.pk,
        manager_id=None,
    )
    assert impact["potential_permissions"] == []


# ---------------------------------------------------------------------------
# R7: Reassigned target PM cannot hijack a same-PM transfer into unapproved takeover
# ---------------------------------------------------------------------------
def test_r7_reassigned_target_pm_cannot_hijack_same_pm_transfer(settings):
    activate_granular_permissions()
    pm1, pm1_person = create_ready_actor(settings, suffix="r7-pm1")
    pm2, pm2_person = create_ready_actor(settings, suffix="r7-pm2")
    worker = Person.objects.create(
        employee_no="R7-W1",
        name="被调岗员工",
        status="ACTIVE",
        person_type="INTERNAL",
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        manager=pm1_person,
    )
    for p in (pm1_person, pm2_person):
        grant_operation(p, "annotation.view_project", "self")
        for action in ("read", "request", "change", "confirm"):
            grant_operation(p, f"annotation.{action}_personnel_schedule", "self")

    cust = Customer.objects.create(customer_code="R7-C", customer_name="R7客户", status="ACTIVE")
    req = ProjectRequirement.objects.create(requirement_code="R7-R", name="R7需求", customer=cust)
    proj_a = Project.objects.create(
        project_code="R7-PA",
        project_name="项目A",
        customer=cust,
        requirement=req,
        pm=pm1_person,
        status="OPERATING",
        is_legacy=False,
    )
    proj_b = Project.objects.create(
        project_code="R7-PB",
        project_name="项目B",
        customer=cust,
        requirement=req,
        pm=pm1_person,
        status="OPERATING",
        is_legacy=False,
    )
    proj_c = Project.objects.create(
        project_code="R7-PC",
        project_name="项目C",
        customer=cust,
        requirement=req,
        pm=pm2_person,
        status="OPERATING",
        is_legacy=False,
    )
    from modules.annotation.models import PersonnelManagementPeriod, PersonnelScheduleEvidence

    today = timezone.localdate()
    ev = PersonnelScheduleEvidence.objects.create(
        source_system="TEST",
        source_key="r7-ev-1",
        source_version="1",
        snapshot={},
        verified=True,
    )
    period = PersonnelManagementPeriod.objects.create(
        person=worker,
        manager=pm1_person,
        starts_on=today - timedelta(days=5),
        confirmed_by=pm1,
        evidence=ev,
    )
    ProjectMember.objects.create(
        project=proj_a,
        person=worker,
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        joined_at=timezone.now() - timedelta(days=5),
    )
    # Same-PM transfer (no decision_actor_id, no release_id).
    transfer = PersonnelArrangement.objects.create(
        person=worker,
        project=proj_b,
        manager=pm1_person,
        actor=pm1,
        kind="TRANSFER",
        status="CONFIRMED",
        starts_on=today + timedelta(days=3),
        source={
            "handling_project_id": proj_a.pk,
            "handling_pm_id": pm1_person.pk,
            "handling_management_period_id": period.pk,
            "handling_management_version": period.version,
        },
    )
    # Reassign Project B to PM2.
    proj_b.pm = pm2_person
    proj_b.save(update_fields=["pm"])

    # PM2 tries to edit same-PM transfer -> must fail with OWNERSHIP_CHANGED!
    result = personnel_transfers.change_personnel_transfers(
        pm2,
        request_key="r7-hijack-attempt",
        rows=[
            {
                "person_id": worker.pk,
                "arrangement_id": transfer.pk,
                "project_id": proj_b.pk,
                "new_project_id": proj_c.pk,
                "starts_on": (today + timedelta(days=4)).isoformat(),
                "represented_pm_id": pm2_person.pk,
                "version": transfer.version,
            }
        ],
    )
    assert result[0]["status"] == "FAILED"
    assert result[0]["error_code"] == "OWNERSHIP_CHANGED"

    # Defense in depth: even if manager_id were already mutated without decision_actor_id,
    # _revalidate_activation must raise PermissionDenied.
    transfer.manager = pm2_person
    transfer.save(update_fields=["manager"])
    with pytest.raises(PermissionDenied):
        personnel_transfers._revalidate_activation(transfer, worker, today + timedelta(days=3))


# ---------------------------------------------------------------------------
# R8: explanations._reason_permitted redacts extra cost, value, and margin codes
# ---------------------------------------------------------------------------
def test_r8_explanations_redacts_extra_cost_value_and_margin_codes():
    no_cost = {"value": True, "cost": False, "profit": False}
    for code in (
        "unknown:external_person_type",
        "incomplete:company_borne_cost",
        "trial:failure_reason_missing",
        "trial:start_missing",
        "missing:external_trial_cost",
        "missing:role_cost",
        "incomplete:external_settlement",
        "missing:approved_pay",
    ):
        assert _reason_permitted(code, no_cost) is False, f"leaked cost code {code}"

    no_value = {"value": False, "cost": True, "profit": True}
    for code in (
        "incomplete:manager_value_allocation",
        "missing:first_submission_month",
        "invalid:unit_price",
        "invalid:formula_unit_price",
        "invalid:pricing_method",
        "invalid:monthly_days",
        "nonpositive:monthly_days",
        "invalid:value",
        "missing:checked_quantity",
        "missing:margin",
        "incomplete:margin",
    ):
        assert _reason_permitted(code, no_value) is False, f"leaked value/margin code {code}"

    all_ok = {"value": True, "cost": True, "profit": True}
    assert _reason_permitted("missing:margin", all_ok) is True
    assert _reason_permitted("unknown:external_person_type", all_ok) is True


# ---------------------------------------------------------------------------
# R9: Inactivity HISTORICAL flags parallel conflict AND allows same-day return
# ---------------------------------------------------------------------------
def test_r9_inactivity_historical_flags_parallel_conflict_and_allows_same_day_reentry():
    pm_person = Person.objects.create(
        employee_no="R9-PM",
        name="R9经理",
        status="ACTIVE",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
    )
    cust = Customer.objects.create(customer_code="R9-C", customer_name="R9客户", status="ACTIVE")
    req = ProjectRequirement.objects.create(requirement_code="R9-R", name="R9需求", customer=cust)
    proj_a = Project.objects.create(
        project_code="R9-PA",
        project_name="R9项目A",
        customer=cust,
        requirement=req,
        pm=pm_person,
        status="OPERATING",
        is_legacy=False,
    )
    proj_b = Project.objects.create(
        project_code="R9-PB",
        project_name="R9项目B",
        customer=cust,
        requirement=req,
        pm=pm_person,
        status="OPERATING",
        is_legacy=False,
    )
    subject = ExternalWorkSubject.objects.create(
        subject_code="EXT-R9-1",
        display_name="外协复工测试",
        identity_status="VERIFIED",
        is_active=True,
    )
    exit_day = date(2026, 12, 1)
    exit_dt = datetime(2026, 12, 1, 9, 0, tzinfo=BJ)
    # Inactivity-exited on Project A (status=INACTIVE, participation=HISTORICAL).
    ProjectMember.objects.create(
        project=proj_a,
        external_subject=subject,
        member_type=ProjectMember.MemberType.EXTERNAL,
        status="INACTIVE",
        joined_at=exit_dt - timedelta(days=30),
        exited_at=exit_dt,
    )
    from uuid import uuid4

    from modules.annotation.models import ProjectOutputSyncJob

    sync_actor = User.objects.create_superuser(username="r9-sync", password="unused")
    sync_job = ProjectOutputSyncJob.objects.create(
        project=proj_a,
        actor=sync_actor,
        logical_source_id="src-r9-a",
        source_version=1,
        date_from=date(2026, 11, 1),
        date_to=date(2026, 11, 10),
        status="SUCCEEDED",
        idempotency_key=uuid4(),
        frozen_source={},
    )
    part_a = ProjectOutputParticipation.objects.create(
        project=proj_a,
        external_subject=subject,
        logical_source_id="src-r9-a",
        first_work_date=date(2026, 11, 1),
        last_work_date=date(2026, 11, 10),
        first_job=sync_job,
        last_job=sync_job,
        relation_review_state=ProjectOutputParticipation.RelationReviewState.HISTORICAL,
    )
    # Active on Project B, then new output arrives on Project A on exit_day + 1 -> PENDING_REVIEW!
    member_b = ProjectMember.objects.create(
        project=proj_b,
        external_subject=subject,
        member_type=ProjectMember.MemberType.EXTERNAL,
        status="ACTIVE",
        joined_at=exit_dt + timedelta(hours=2),
    )
    output_participation._ensure_external_project_members(
        proj_a,
        {
            (subject.pk, "src-r9-a"): {
                "first": date(2026, 11, 1),
                "last": exit_day + timedelta(days=1),
                "types": {"外包"},
            }
        },
    )
    part_a.refresh_from_db()
    assert (
        part_a.relation_review_state
        == ProjectOutputParticipation.RelationReviewState.PENDING_REVIEW
    )

    # Reset to HISTORICAL and end Project B; same-day post-exit work (work_date == exit_day)
    # MUST reactivate cleanly!
    member_b.status = "INACTIVE"
    member_b.exited_at = exit_dt + timedelta(hours=3)
    member_b.save(update_fields=["status", "exited_at"])
    part_a.relation_review_state = ProjectOutputParticipation.RelationReviewState.HISTORICAL
    part_a.save(update_fields=["relation_review_state"])

    created = output_participation._ensure_external_project_members(
        proj_a,
        {
            (subject.pk, "src-r9-a"): {
                "first": date(2026, 11, 1),
                "last": exit_day,
                "types": {"外包"},
            }
        },
    )
    assert len(created) == 1
    part_a.refresh_from_db()
    assert part_a.relation_review_state == ProjectOutputParticipation.RelationReviewState.NORMAL


# ---------------------------------------------------------------------------
# R10: _duration handles English plurals and rejects negatives / non-hour units
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("30 mins", Decimal("0.5")),
        ("30 minutes", Decimal("0.5")),
        ("1 minute", Decimal("1") / Decimal("60")),
        ("1 hour 30 minutes", Decimal("1.5")),
        ("1.5 hrs", Decimal("1.5")),
        ("2 hrs 15 mins", Decimal("2.25")),
        ("1.5", Decimal("1.5")),
        ("-1.5", None),
        ("-30分钟", None),
        ("-2小时", None),
        ("-1h30m", None),
        ("2天", None),
        ("1 month", None),
        ("30秒", None),
        ("5次", None),
        ("1.5.2", None),
        ("", None),
    ],
)
def test_r10_duration_parser_plurals_negatives_and_unknown_units(raw, expected):
    assert personal_attendance._duration(raw) == expected


# ---------------------------------------------------------------------------
# R11: refresh_onboarding_anomalies does not reopen/misclassify redacted material_check
# ---------------------------------------------------------------------------
def test_r11_refresh_onboarding_anomalies_handles_redacted_material_check(settings, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()

    actor, actor_person = create_ready_actor(settings, suffix="r11-op")
    grant_operation(actor_person, "hr.view_onboarding_cases", "all")
    grant_operation(actor_person, "hr.manage_onboarding_cases", "all")
    # Deliberately NOT granting hr.review_onboarding_materials.

    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:r11-mat",
        details={
            "name": "资料齐全候选人",
            "recruitment_number": "R11-NUM-1",
            "onboarding_date": "2026-12-01",
            "local_training": {"day_2": {"outcome": "passed"}},
        },
    )
    onboarding = PendingOnboarding.objects.create(
        status="ACTIVE",
        details={"local_training_candidate_id": str(candidate.pk)},
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="r11-sub-1",
        recruitment_number="R11-NUM-1",
        candidate=candidate,
        onboarding=onboarding,
        match_status="MATCHED",
    )
    OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        receipt=receipt,
        recruitment_number="R11-NUM-1",
        token_digest="r" * 64,
        issued_by=actor,
        submitted_at=timezone.now(),
        materials={"name": "资料齐全候选人"},
    )
    # Mock _unredacted_material_check to return COMPLETE (proving refresh invokes it).
    monkeypatch.setattr(
        onboarding_anomalies,
        "_unredacted_material_check",
        lambda _ob, _cand: {"state": "COMPLETE", "missing_fields": []},
    )
    redacted_row = {
        "id": onboarding.pk,
        "training_candidate_id": candidate.pk,
        "account_status": "activated",
        "contract": {"state": "archived"},
        "material_check": {"state": "SUBMITTED"},
    }
    monkeypatch.setattr(
        onboarding_anomalies,
        "_visible_local_onboarding",
        lambda _actor, write=False: (PendingOnboarding.objects.filter(pk=onboarding.pk), {}),
    )
    from modules.hr.use_cases import local_onboarding_account as loa

    monkeypatch.setattr(loa, "list_local_onboarding_accounts", lambda _actor: [redacted_row])
    monkeypatch.setattr(
        onboarding_anomalies,
        "_recipients",
        lambda _cand: [(OnboardingAnomaly.RecipientRole.HR, f"user:{actor.pk}", actor)],
    )
    # 1) Complete redacted case must NOT create any MATERIAL_INCOMPLETE anomaly.
    onboarding_anomalies.refresh_onboarding_anomalies(actor, run_date=date(2026, 12, 2))
    assert not OnboardingAnomaly.objects.filter(
        onboarding=onboarding, kind=OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE
    ).exists()

    # 2) An existing RESOLVED anomaly must stay RESOLVED (not reopened to NEEDS_REVIEW).
    existing = OnboardingAnomaly.objects.create(
        onboarding=onboarding,
        kind=OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        recipient_role=OnboardingAnomaly.RecipientRole.HR,
        recipient_key=f"user:{actor.pk}",
        recipient_user=actor,
        reminder_date=date(2026, 12, 2),
        priority=1,
        state=OnboardingAnomaly.State.RESOLVED,
        resolved_at=timezone.now(),
    )
    onboarding_anomalies.refresh_onboarding_anomalies(actor, run_date=date(2026, 12, 2))
    existing.refresh_from_db()
    assert existing.state == OnboardingAnomaly.State.RESOLVED


# ---------------------------------------------------------------------------
# R12: LEAVING does not trigger historical resignation exit; INACTIVE LEFT direct contract polled
# ---------------------------------------------------------------------------
def test_r12_leaving_does_not_apply_stale_resignation_and_inactive_left_polled(
    settings, monkeypatch
):
    # 1) Rehired LEAVING employee with prior APPLIED resignation must NOT get contract terminated.
    rehired = Person.objects.create(
        employee_no="R12-REHIRED",
        name="二次入职离职中",
        status="ACTIVE",
        employment_status=Person.EmploymentStatus.LEAVING,
    )
    old_change = PersonnelChange.objects.create(
        person=rehired,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=timezone.make_aware(datetime(2025, 6, 1, 0, 0)),
    )
    Resignation.objects.create(
        person=rehired,
        change=old_change,
        status="APPLIED",
        last_working_date=date(2025, 5, 31),
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": direct_onboarding_contract.SOURCE,
            "state": "signed",
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-11-01", "ends_on": "2027-10-31"},
        },
    )
    assert (
        contract_exit.apply_late_signature_exit(
            contract, person_id=rehired.pk, reason="离职中不应触发历史离职终止"
        )
        is None
    )
    contract.refresh_from_db()
    assert "exit_link" not in contract.details

    # 2) Deactivated LEFT employee's in-flight direct onboarding contract IS still followed up.
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "tests.dummy.provider"
    left_inactive = Person.objects.create(
        employee_no="R12-LEFT-INACT",
        name="已停用离职员工",
        status="INACTIVE",
        employment_status=Person.EmploymentStatus.LEFT,
    )
    ob = PendingOnboarding.objects.create(person=left_inactive, status="ACTIVE", details={})
    c_left = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": direct_onboarding_contract.SOURCE,
            "onboarding_id": ob.pk,
            "person_id": left_inactive.pk,
            "task_id": "fadada-r12-left-inactive",
            "state": "launched",
        },
    )
    ob.details = {"direct_contract_id": c_left.pk}
    ob.save(update_fields=["details"])

    dispatched = []
    monkeypatch.setattr(integration_services, "get_direct_contract_provider", lambda: None)
    monkeypatch.setattr(
        hr_services,
        "request_direct_onboarding_contract",
        lambda oid, followup_only=False: dispatched.append((oid, followup_only)),
    )
    direct_onboarding_contract.queue_direct_contract_followups()
    assert (ob.pk, True) in dispatched


# ---------------------------------------------------------------------------
# R13: request_local_onboarding_exit sets pending cleanup & followup flag on in-flight account
# ---------------------------------------------------------------------------
def test_r13_local_exit_marks_account_cleanup_pending_for_inflight_account_request(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = User.objects.create_superuser(username="r13-admin")
    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:r13-exit",
        details={"name": "在途账号退出", "local_training": {"day_2": {"outcome": "passed"}}},
    )
    onboarding = PendingOnboarding.objects.create(
        status="ACTIVE",
        details={
            "local_training_candidate_id": str(candidate.pk),
            "formal_candidate_source": "formal:r13",
        },
    )
    candidate.details["local_training"]["day_2"]["onboarding_id"] = onboarding.pk
    candidate.save(update_fields=["details"])
    OnboardingAccountRequest.objects.create(
        onboarding=onboarding,
        state=OnboardingAccountRequest.State.CHECKING,
        sent_at=timezone.now(),
        app_id="cli_r13",
        tenant_key="tenant-r13",
        employee_no="MCE-R13-1",
    )

    result = local_onboarding_account.request_local_onboarding_exit(
        actor, onboarding.pk, reason="在途账号退场"
    )
    assert result["account_cleanup"] == "pending"
    onboarding.refresh_from_db()
    assert onboarding.details["local_exit"]["account_cleanup"] == "pending"
    assert onboarding.details["training_account_followup_required"] is True
    assert TrainingAccountExit.objects.filter(onboarding=onboarding).exists()


# ---------------------------------------------------------------------------
# R14: INTERNAL_TRANSFER bumps invoice.version, fixes project_projection, hides oracle
# ---------------------------------------------------------------------------
def test_r14_internal_transfer_invoice_version_project_projection_and_no_oracle(settings):
    from tests.test_granular_settlement import facts as settlement_facts

    ctx = create_settlement_context(settings)
    invoice, receivable, bank_receipt, _ = settlement_facts(ctx)
    transfer_receipt = SettlementReceipt.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        amount=Decimal("20.00"),
        received_on=date(2026, 12, 1),
        source_kind="INTERNAL_TRANSFER",
        cash_entry=None,
        status="POSTED",
        idempotency_key="r14-transfer-1",
        request_hash="r14-hash-1",
    )

    # 1) Project receipt projection uses receipt.amount (not invoice.amount) for can_allocate.
    settlement_grant(
        ctx,
        "view_project",
        "view_settlement_receipt",
        "view_settlement_receivable",
        "allocate_settlement_receipt",
        scope="all",
    )
    grant_operation(ctx.person, "iam.access_finance")
    grant_operation(ctx.person, "iam.fin_receipt_amount_view")
    grant_operation(ctx.person, "iam.fin_receipt_amount_edit")
    # Explicitly do NOT grant invoice.amount edit.
    listed = project_settlement_receipts(ctx.actor, ctx.project.pk)
    row = next(item for item in listed["items"] if item["id"] == transfer_receipt.pk)
    assert row["can_allocate"] is True
    detail = project_settlement_receipt_detail(ctx.actor, ctx.project.pk, transfer_receipt.pk)
    assert detail["can_allocate"] is True

    # 2) Allocating INTERNAL_TRANSFER bumps affected SettlementInvoice.version.
    version_before = invoice.version
    annotation_services.settlement_allocate_receipt(
        ctx.actor,
        transfer_receipt.pk,
        {
            "version": transfer_receipt.version,
            "allocations": [{"receivable_id": receivable.pk, "amount": "20.00"}],
        },
    )
    invoice.refresh_from_db()
    assert invoice.version == version_before + 1

    # 3) No existence/type oracle for out-of-scope finance user without allocate_cash_entry.
    probe, probe_person = create_ready_actor(settings, suffix="r14-probe")
    grant_operation(probe_person, "iam.access_finance")
    grant_operation(probe_person, "annotation.view_settlement_receipt", "self")
    for target_id in (transfer_receipt.pk, bank_receipt.pk, 99999999):
        with pytest.raises(PermissionDenied):
            annotation_services.settlement_allocate_receipt(probe, target_id, {})


# ---------------------------------------------------------------------------
# R15: Part-time reveal/link capabilities require finance_approval field read access
# ---------------------------------------------------------------------------
def test_r15_part_time_capabilities_enforce_finance_approval_field_read_access(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="r15-fin")
    grant_operation(person, "iam.access_finance")
    grant_operation(person, "integration.view_finance_approval", "all")
    grant_operation(person, "annotation.reveal_part_time_identity", "all")
    grant_operation(person, "annotation.link_part_time_settlement_person", "all")
    grant_operation(person, "iam.fin_finance_approval_approval_type_view")
    # Missing iam.fin_finance_approval_attachments_view -> capabilities must be False.
    caps_denied = annotation_services.capabilities(actor)["operations"]
    assert caps_denied["annotation.reveal_part_time_identity"] is False
    assert caps_denied["annotation.link_part_time_settlement_person"] is False

    # Granting attachments full view enables both capabilities.
    grant_operation(person, "iam.fin_finance_approval_attachments_view")
    caps_allowed = annotation_services.capabilities(actor)["operations"]
    assert caps_allowed["annotation.reveal_part_time_identity"] is True
    assert caps_allowed["annotation.link_part_time_settlement_person"] is True


# ---------------------------------------------------------------------------
# Round-2 Re-Review Regressions (R2-A1..A4, R2-B2..B5)
# ---------------------------------------------------------------------------
def test_r2_a1_visible_requirements_handles_restricted_view_application(settings):
    from modules.annotation.models import ProjectInitiationRequest
    from modules.annotation.use_cases import catalog

    activate_granular_permissions()
    pm_self, person_self = create_ready_actor(settings, suffix="r2a1-self")
    pm_other, person_other = create_ready_actor(settings, suffix="r2a1-other")
    pm_all_no_assigned, person_all = create_ready_actor(settings, suffix="r2a1-all")

    grant_operation(person_self, "annotation.view_available_requirements", "all")
    grant_operation(person_self, "annotation.view_application", "self")
    grant_operation(person_self, "annotation.view_application", "assigned")

    grant_operation(person_all, "annotation.view_available_requirements", "all")
    grant_operation(person_all, "annotation.view_application", "all")
    grant_operation(person_all, "annotation.view_application", "assigned", effect="deny")

    customer = Customer.objects.create(
        customer_code="CUST-R2A1", customer_name="R2A1客户", status="ACTIVE"
    )
    req_self = ProjectRequirement.objects.create(
        requirement_code="REQ-R2A1-SELF",
        name="自有认领需求",
        customer=customer,
        status="CLAIMING",
        is_legacy=False,
    )
    req_other = ProjectRequirement.objects.create(
        requirement_code="REQ-R2A1-OTHER",
        name="他人认领需求",
        customer=customer,
        status="CLAIMED",
        is_legacy=False,
    )
    ProjectInitiationRequest.objects.create(
        requirement=req_self,
        actor=pm_self,
        responsible_pm=person_self,
        status="EDITING",
    )
    ProjectInitiationRequest.objects.create(
        requirement=req_other,
        actor=pm_other,
        responsible_pm=person_other,
        status="SUBMITTED",
    )

    # self + assigned resolves summary to "restricted" -> must still see own claimed requirement.
    listed_self = {row.pk for row in catalog.requirements(pm_self)["items"]}
    assert req_self.pk in listed_self
    assert req_other.pk not in listed_self
    detail_self = catalog.requirement_detail(pm_self, req_self.pk)
    assert detail_self.claim is not None

    # all - assigned also resolves summary to "restricted" -> must see all unrouted claimed reqs.
    listed_all = {row.pk for row in catalog.requirements(pm_all_no_assigned)["items"]}
    assert {req_self.pk, req_other.pk} <= listed_all


def test_r2_a2_remaining_iam_gates_and_projections_block_left_inactive_superuser(settings):
    from django.contrib.auth.models import Group

    from modules.hr.use_cases import employment_sync as hr_employment_sync
    from modules.iam import services as iam_services
    from modules.iam.models import FeishuIdentity, LoginGrant, RoleProfile, UserPersonLink
    from modules.iam.use_cases import (
        diagnosis_sources,
        directory_access,
        finance_permission_conversion,
        output_notification_authorization,
        permission_conversion,
        permission_refinement_conversion,
        project_authorization,
        project_pm_candidates,
        quotation_bypass_conversion,
        quotation_permission_transition,
    )
    from modules.iam.use_cases.authorization import evaluation_context, explanation
    from modules.organization.models import Organization

    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-r2a2"]
    company = Organization.objects.create(
        organization_code="COMP-R2A2",
        organization_name="R2A2公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code="DEPT-R2A2",
        organization_name="R2A2部门",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    left_person = Person.objects.create(
        employee_no="E-R2A2-LEFT",
        name="离职超管",
        person_type="INTERNAL",
        status="INACTIVE",
        employment_status=Person.EmploymentStatus.LEFT,
        company=company,
        organization=dept,
    )
    left_su = User.objects.create_superuser(username="r2a2-left-su", password="synthetic")
    UserPersonLink.objects.create(user=left_su, person=left_person, created_by=left_su)
    LoginGrant.objects.create(
        user=left_su,
        tenant_key="tenant-r2a2",
        employee_no=left_person.employee_no,
        display_name=left_person.name,
        is_active=True,
    )
    FeishuIdentity.objects.create(
        user=left_su,
        tenant_key="tenant-r2a2",
        employee_no=left_person.employee_no,
        open_id="ou-r2a2-left",
        union_id="on-r2a2-left",
    )
    role_group = Group.objects.create(name="r2a2-pmo-role")
    role = RoleProfile.objects.create(group=role_group, is_active=True)

    # All 9 superuser admin/action gates must deny the linked LEFT/INACTIVE superuser.
    with pytest.raises(PermissionDenied):
        permission_conversion.require_admin(left_su)
    with pytest.raises(PermissionDenied):
        finance_permission_conversion._actor(left_su)
    with pytest.raises(PermissionDenied):
        permission_refinement_conversion._actor(left_su)
    with pytest.raises(PermissionDenied):
        quotation_bypass_conversion._preview(left_su)
    with pytest.raises(PermissionDenied):
        quotation_permission_transition._actor(left_su)
    with pytest.raises(PermissionDenied):
        directory_access.revoke_directory_person_access(
            left_su,
            person_id=left_person.pk,
            tenant_key="tenant-r2a2",
            employee_no=left_person.employee_no,
        )
    with pytest.raises(PermissionDenied):
        project_authorization.initialize_pmo_policy(
            department_id=dept.pk, role_id=role.pk, actor=left_su
        )
    with pytest.raises(PermissionDenied):
        iam_services.disable_access(user_id=left_su.pk, actor=left_su)
    with pytest.raises(PermissionDenied):
        hr_employment_sync.require_employment_sync_admin(left_su)

    # Batch projections must exclude the LEFT/INACTIVE superuser.
    assert left_su.pk not in {
        row["user_id"] for row in output_notification_authorization.output_notification_candidates()
    }
    assert left_person.pk not in project_pm_candidates.project_pm_candidate_ids()

    # Diagnosis sources must not mark the LEFT/INACTIVE superuser as effective.
    now = timezone.now()
    ctx = evaluation_context(now, person_id=left_person.pk)
    info = explanation(left_person, now, ctx)
    left_su.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    sources = diagnosis_sources.permission_sources(
        left_su,
        left_person,
        ["annotation.view_project"],
        context=ctx,
        info=info,
        now=now,
        granular=False,
        owner=left_person.pk,
        assigned=False,
    )
    assert sources[0]["allowed"] is False
    assert all(row["state"] != "effective" for row in sources[0]["sources"])


def test_r2_a3_direct_onboarding_retries_reject_leaving_and_inactive_left_people(settings):
    from ninja.errors import HttpError

    from modules.integration.types import DirectContractNonCreationEvidence

    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = User.objects.create_superuser(username="r2a3-hr", password="synthetic")
    for idx, (status, emp_status) in enumerate(
        [
            ("ACTIVE", Person.EmploymentStatus.LEAVING),
            ("INACTIVE", Person.EmploymentStatus.LEFT),
        ],
        start=1,
    ):
        cand = Candidate.objects.create(
            source_key=f"local-candidate-sample:r2a3-{idx}",
            details={"name": f"退场重试候选{idx}"},
        )
        person = Person.objects.create(
            employee_no=f"E-R2A3-{idx}",
            name=f"退场重试人员{idx}",
            status=status,
            employment_status=emp_status,
        )
        ob = PendingOnboarding.objects.create(
            person=person,
            status="ACTIVE",
            details={
                "local_training_candidate_id": str(cand.pk),
                "direct_contract_status": "failed",
                "direct_contract_failure_reason": "expired",
            },
        )
        ref = f"ref-r2a3-{idx}"
        contract = EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "source": direct_onboarding_contract.SOURCE,
                "onboarding_id": ob.pk,
                "person_id": person.pk,
                "reference": ref,
                "state": "needs_review",
                "provider_terminal": True,
                "provider_status": "expired",
                "task_id": f"task-r2a3-{idx}",
            },
        )
        ob.details = {**ob.details, "direct_contract_id": contract.pk}
        ob.save(update_fields=["details"])

        with pytest.raises(HttpError) as exc_term:
            direct_onboarding_contract._schedule_terminal_retry(actor, ob.pk, "不应重发")
        assert exc_term.value.status_code == 409

        contract.details["task_id"] = ""
        contract.save(update_fields=["details"])
        evidence = DirectContractNonCreationEvidence(
            reference=ref,
            person_id=person.pk,
            evidence_id=f"ev-r2a3-{idx}",
            confirmed_at=timezone.now(),
        )
        with pytest.raises(HttpError) as exc_ver:
            direct_onboarding_contract._schedule_verified_retry(
                actor, ob.pk, contract.pk, ref, evidence, "不应核验重发"
            )
        assert exc_ver.value.status_code == 409
        contract.refresh_from_db()
        assert contract.details["state"] == "needs_review"
        ob.refresh_from_db()
        assert ob.details["direct_contract_status"] == "failed"


def test_r2_a4_recover_skips_disabled_config_bumps_queued_and_reverify_after_4th_attempt(
    finance_config,  # noqa: F811
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    from django.core.files.storage import InMemoryStorage

    from modules.integration.models import (
        FeishuSyncConfig,
        FeishuTenant,
        FinanceApprovalRecord,
        PartTimeAttachmentArchive,
    )
    from modules.integration.use_cases import finance_approval_archive as archive
    from modules.organization.models import Organization

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    integration_services.process_finance_approval_read_job(job.pk)
    active_rec = FinanceApprovalRecord.objects.get(pk=job.record_id)

    # Create a disabled config with an older record that would fail valid_record_source.
    other_company = Organization.objects.create(
        organization_code="COMP-R2A4-DIS",
        organization_name="停用配置公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    other_tenant = FeishuTenant.objects.create(
        tenant_key="tenant-r2a4-dis", name="停用租户", status="ACTIVE"
    )
    disabled_cfg = FeishuSyncConfig.objects.create(
        company=other_company,
        tenant=other_tenant,
        app_id="cli_disabled",
        read_enabled=False,
        approval_enabled=False,
    )
    disabled_rec = FinanceApprovalRecord.objects.create(
        config=disabled_cfg,
        app_id=disabled_cfg.app_id,
        tenant_key=other_tenant.tenant_key,
        approval_type="PROJECT_PAYMENT",
        source_approval_code=active_rec.source_approval_code,
        source_instance_code="inst-disabled-r2a4",
        conclusion="APPROVED",
        approved_generation=1,
        approved_config_version=disabled_cfg.version,
        approved_config_hash=active_rec.approved_config_hash,
        approved_snapshot=active_rec.approved_snapshot,
    )
    older = timezone.now() - timedelta(hours=2)
    FinanceApprovalRecord.objects.filter(pk=disabled_rec.pk).update(updated_at=older)
    FinanceApprovalRecord.objects.filter(pk=active_rec.pk).update(
        updated_at=older + timedelta(minutes=1)
    )
    active_rec.refresh_from_db()
    before_updated = active_rec.updated_at

    queued_records = []
    monkeypatch.setattr(
        archive, "_enqueue", lambda rid, *args, **kwargs: queued_records.append(rid)
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert integration_services.recover_part_time_attachments(limit=1) == 1
    assert queued_records == [active_rec.pk]
    active_rec.refresh_from_db()
    assert active_rec.updated_at > before_updated

    # An attachment archived on attempt 4 must still succeed on subsequent verify_source=True.
    storage = InMemoryStorage()
    monkeypatch.setattr(archive, "default_storage", storage)
    monkeypatch.setattr(archive, "_download", lambda *_: b"verified-bytes-r2a4")
    monkeypatch.setattr(archive, "_import", lambda *args: None)
    att = integration_services.part_time_source_snapshot(
        active_rec.pk, generation=active_rec.approved_generation
    )["attachments"][0]
    with django_capture_on_commit_callbacks(execute=True):
        integration_services.archive_part_time_attachment(
            active_rec.pk, att["occurrence_key"], generation=active_rec.approved_generation
        )
    stored = PartTimeAttachmentArchive.objects.get(
        record=active_rec, occurrence_key=att["occurrence_key"]
    )
    assert (stored.state, stored.attempts) == ("ARCHIVED", 1)
    stored.attempts = 4
    stored.save(update_fields=["attempts"])
    with django_capture_on_commit_callbacks(execute=True):
        integration_services.archive_part_time_attachment(
            active_rec.pk,
            att["occurrence_key"],
            generation=active_rec.approved_generation,
            verify_source=True,
        )
    stored.refresh_from_db()
    assert stored.state == "ARCHIVED"
    assert stored.attempts == 1


def test_r2_b2_same_day_inactivity_reentry_conflict_can_be_resolved(settings):
    from ninja.errors import HttpError

    from modules.annotation.models import (
        ExternalSourceIdentity,
        ProjectOutputFact,
        ProjectOutputSyncJob,
    )
    from modules.annotation.use_cases import external_people

    bj = ZoneInfo("Asia/Shanghai")
    today = timezone.localdate(timezone=bj)
    exit_dt = datetime(today.year, today.month, today.day, 9, 0, tzinfo=bj)

    actor = User.objects.create_superuser(username="r2b2-admin", password="synthetic")
    customer = Customer.objects.create(
        customer_code="CUST-R2B2", customer_name="R2B2客户", status="ACTIVE"
    )
    pm = Person.objects.create(employee_no="E-R2B2-PM", name="R2B2PM", status="ACTIVE")
    req_a = ProjectRequirement.objects.create(
        requirement_code="REQ-R2B2-A",
        name="R2B2需求A",
        customer=customer,
        status="CLAIMED",
        is_legacy=False,
    )
    req_b = ProjectRequirement.objects.create(
        requirement_code="REQ-R2B2-B",
        name="R2B2需求B",
        customer=customer,
        status="CLAIMED",
        is_legacy=False,
    )
    proj_a = Project.objects.create(
        project_code="PRJ-R2B2-A",
        project_name="R2B2项目A",
        customer=customer,
        requirement=req_a,
        pm=pm,
        status="OPERATING",
        is_legacy=False,
    )
    proj_b = Project.objects.create(
        project_code="PRJ-R2B2-B",
        project_name="R2B2项目B",
        customer=customer,
        requirement=req_b,
        pm=pm,
        status="OPERATING",
        is_legacy=False,
    )
    subject = ExternalWorkSubject.objects.create(
        subject_code="EXT-R2B2",
        display_name="同日回流外协",
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        identity_status="VERIFIED",
    )
    # Inactive on Project A earlier today; currently ACTIVE on Project B.
    ProjectMember.objects.create(
        project=proj_a,
        external_subject=subject,
        member_type="EXTERNAL",
        project_role="MEMBER",
        status="INACTIVE",
        joined_at=exit_dt - timedelta(days=20),
        exited_at=exit_dt,
        name_snapshot=subject.display_name,
    )
    ProjectMember.objects.create(
        project=proj_b,
        external_subject=subject,
        member_type="EXTERNAL",
        project_role="MEMBER",
        status="ACTIVE",
        joined_at=exit_dt - timedelta(days=5),
        name_snapshot=subject.display_name,
    )
    job = ProjectOutputSyncJob.objects.create(
        project=proj_a,
        actor=actor,
        trigger="MANUAL",
        status="SUCCEEDED",
        source_version=1,
        logical_source_id="src-r2b2-a",
        frozen_source={},
        date_from=today,
        date_to=today,
    )
    ExternalSourceIdentity.objects.create(
        project=proj_a,
        logical_source_id="src-r2b2-a",
        source_name=subject.display_name,
        source_identity_key="key-r2b2-a",
        external_subject=subject,
    )
    ProjectOutputFact.objects.create(
        project=proj_a,
        logical_source_id="src-r2b2-a",
        source_version=1,
        source_record_key="fact-r2b2-a",
        business_key="biz-r2b2-a",
        work_date=today,
        person_name=subject.display_name,
        person_type="兼职",
        work_type="标注",
        record_kind="DETAIL",
        external_subject=subject,
        last_job=job,
    )
    ProjectOutputParticipation.objects.create(
        project=proj_a,
        external_subject=subject,
        logical_source_id="src-r2b2-a",
        first_work_date=today - timedelta(days=20),
        last_work_date=today,
        work_types=["标注"],
        first_job=job,
        last_job=job,
        relation_review_state="PENDING_REVIEW",
    )

    # Same-day inactivity return MUST succeed when resolving conflict toward Project A.
    external_people.resolve_external_project_conflict(
        actor,
        subject.pk,
        {"version": subject.version, "project_id": proj_a.pk, "reason": "确认同日恢复A项目"},
    )
    assert ProjectMember.objects.filter(
        project=proj_a, external_subject=subject, status="ACTIVE"
    ).exists()
    assert not ProjectMember.objects.filter(
        project=proj_b, external_subject=subject, status="ACTIVE"
    ).exists()

    # Contrast: manual EXITED on the same day must STILL be rejected (strict >).
    ProjectMember.objects.filter(project=proj_a, external_subject=subject, status="ACTIVE").update(
        status="EXITED", exited_at=exit_dt
    )
    ProjectMember.objects.create(
        project=proj_b,
        external_subject=subject,
        member_type="EXTERNAL",
        project_role="MEMBER",
        status="ACTIVE",
        joined_at=exit_dt,
        name_snapshot=subject.display_name,
    )
    ProjectOutputParticipation.objects.filter(project=proj_a, external_subject=subject).update(
        relation_review_state="PENDING_REVIEW"
    )
    subject.refresh_from_db()
    with pytest.raises(HttpError) as exc:
        external_people.resolve_external_project_conflict(
            actor,
            subject.pk,
            {"version": subject.version, "project_id": proj_a.pk, "reason": "手动移除不应同日恢复"},
        )
    assert exc.value.status_code == 409


def test_r2_b3_legacy_settlement_allocate_receipt_has_no_oracle(settings):
    from ninja.errors import HttpError

    from modules.annotation.models import SettlementReceipt

    # LEGACY mode (no activate_granular_permissions).
    owner, owner_person = create_ready_actor(settings, suffix="r2b3-owner")
    other_pm, _ = create_ready_actor(settings, suffix="r2b3-other-pm")
    cash_op, _ = create_ready_actor(settings, suffix="r2b3-cash")

    other_pm.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    cash_op.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_cash_journal"),
        Permission.objects.get(
            content_type__app_label="annotation", codename="manage_cash_journal"
        ),
    )

    customer = Customer.objects.create(
        customer_code="CUST-R2B3", customer_name="R2B3客户", status="ACTIVE"
    )
    req = ProjectRequirement.objects.create(
        requirement_code="REQ-R2B3",
        name="R2B3需求",
        customer=customer,
        status="CLAIMED",
        is_legacy=False,
    )
    project = Project.objects.create(
        project_code="PRJ-R2B3",
        project_name="R2B3项目",
        customer=customer,
        requirement=req,
        pm=owner_person,
        status="OPERATING",
        is_legacy=False,
    )
    transfer = SettlementReceipt.objects.create(
        project=project,
        actor=owner,
        amount=Decimal("10.00"),
        received_on=date(2026, 12, 1),
        source_kind="INTERNAL_TRANSFER",
        cash_entry=None,
        status="POSTED",
        reference="R2B3-TRANSFER",
        idempotency_key="r2b3-transfer",
        request_hash="r2b3-hash-1",
    )
    bank = SettlementReceipt.objects.create(
        project=project,
        actor=owner,
        amount=Decimal("10.00"),
        received_on=date(2026, 12, 1),
        source_kind="BANK_RECEIPT",
        cash_entry=None,
        status="POSTED",
        reference="R2B3-BANK",
        idempotency_key="r2b3-bank",
        request_hash="r2b3-hash-2",
    )

    # Ordinary PM without cash perms must receive identical PermissionDenied on all 3 targets.
    for target_id in (transfer.pk, bank.pk, 99999998):
        with pytest.raises(PermissionDenied):
            annotation_services.settlement_allocate_receipt(other_pm, target_id, {})

    # Cash-only operator without view_project/view_settlement must receive identical 409 on all 3.
    for target_id in (transfer.pk, bank.pk, 99999998):
        with pytest.raises(HttpError) as exc:
            annotation_services.settlement_allocate_receipt(cash_op, target_id, {})
        assert exc.value.status_code == 409


def test_r2_b4_settlement_allocate_receipt_rechecks_finance_context_after_lock(
    settings, monkeypatch
):
    from tests.test_granular_settlement import facts as settlement_facts

    from modules.annotation.use_cases import settlements as settlements_uc
    from modules.iam.models import PermissionScope

    ctx = create_settlement_context(settings)
    _, receivable, _, _ = settlement_facts(ctx)
    transfer = SettlementReceipt.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        amount=Decimal("15.00"),
        received_on=date(2026, 12, 1),
        source_kind="INTERNAL_TRANSFER",
        cash_entry=None,
        status="POSTED",
        idempotency_key="r2b4-transfer",
        request_hash="r2b4-hash",
    )
    settlement_grant(
        ctx,
        "view_project",
        "view_settlement_receipt",
        "view_settlement_receivable",
        "allocate_settlement_receipt",
        scope="all",
    )
    grant_operation(ctx.person, "iam.access_finance")
    grant_operation(ctx.person, "iam.fin_receipt_amount_view")
    grant_operation(ctx.person, "iam.fin_receipt_amount_edit")

    orig_lock = settlements_uc.lock_structure_mutation

    def revoke_during_lock():
        orig_lock()
        PermissionScope.objects.filter(
            person=ctx.person, permission__codename="access_finance"
        ).delete()

    monkeypatch.setattr(settlements_uc, "lock_structure_mutation", revoke_during_lock)
    with pytest.raises(PermissionDenied):
        annotation_services.settlement_allocate_receipt(
            ctx.actor,
            transfer.pk,
            {
                "version": transfer.version,
                "allocations": [{"receivable_id": receivable.pk, "amount": "15.00"}],
            },
        )


def test_r2_b5_non_finance_without_view_all_has_false_reveal_capability(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="r2b5-pm")
    grant_operation(person, "annotation.reveal_part_time_identity", "all")
    caps = annotation_services.capabilities(actor)["operations"]
    assert caps["annotation.reveal_part_time_identity"] is False
    assert caps["annotation.link_part_time_settlement_person"] is False


# ---------------------------------------------------------------------------
# Final Delta Audit Regressions (Tamper Preservation & Integration Authorities)
# ---------------------------------------------------------------------------
def test_r3_failed_verify_source_tamper_cannot_be_silently_rearchived(
    finance_config,  # noqa: F811
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    from django.core.files.storage import InMemoryStorage

    from modules.integration.models import FinanceApprovalRecord, PartTimeAttachmentArchive
    from modules.integration.use_cases import finance_approval_archive as archive

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    integration_services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    att = integration_services.part_time_source_snapshot(
        record.pk, generation=record.approved_generation
    )["attachments"][0]

    storage = InMemoryStorage()
    monkeypatch.setattr(archive, "default_storage", storage)
    monkeypatch.setattr(archive, "_import", lambda *args: None)
    monkeypatch.setattr(archive, "_download", lambda *_: b"original-bytes-r3")
    with django_capture_on_commit_callbacks(execute=True):
        integration_services.archive_part_time_attachment(
            record.pk, att["occurrence_key"], generation=record.approved_generation
        )
    stored = PartTimeAttachmentArchive.objects.get(
        record=record, occurrence_key=att["occurrence_key"]
    )
    assert stored.state == "ARCHIVED"

    # Remote bytes change -> verify_source=True fails with part_time_attachment_changed.
    monkeypatch.setattr(archive, "_download", lambda *_: b"tampered-bytes-r3")
    integration_services.archive_part_time_attachment(
        record.pk, att["occurrence_key"], generation=record.approved_generation, verify_source=True
    )
    stored.refresh_from_db()
    assert stored.state == "FAILED"
    assert stored.error_code == "part_time_attachment_changed"

    # recover_part_time_attachments must NOT auto-requeue tamper failures.
    enqueued = []
    monkeypatch.setattr(archive, "_enqueue", lambda *args, **kwargs: enqueued.append(args))
    with django_capture_on_commit_callbacks(execute=True):
        assert integration_services.recover_part_time_attachments(limit=10) == 0
    assert enqueued == []

    # Even a direct archive call with verify_source=False must verify remote bytes and keep FAILED.
    integration_services.archive_part_time_attachment(
        record.pk, att["occurrence_key"], generation=record.approved_generation, verify_source=False
    )
    stored.refresh_from_db()
    assert stored.state == "FAILED"
    assert stored.error_code == "part_time_attachment_changed"


def test_r3_integration_authority_superuser_excluded_from_diagnosis_and_reviewer_candidates(
    settings,
):
    from modules.iam.models import IntegrationAuthorityGrant
    from modules.iam.use_cases import diagnosis_sources, project_authorization
    from modules.iam.use_cases.authorization import evaluation_context, explanation

    actor, person = create_ready_actor(settings, suffix="r3-auth-su")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    from modules.organization.models import Organization

    company = (
        person.company
        or person.organization
        or Organization.objects.create(
            organization_code="COMP-R3-AUTH",
            organization_name="R3集成授权公司",
            organization_type="COMPANY",
            status="ACTIVE",
        )
    )
    IntegrationAuthorityGrant.objects.create(
        principal=actor,
        app_id="app-r3",
        tenant_key="tenant-r3",
        company=company,
        operation="RESIGNATION",
        is_active=True,
        valid_until=timezone.now() + timedelta(days=1),
    )

    # project_reviewer_candidates must exclude integration-authority superusers in both modes.
    for granular in (False, True):
        assert actor.pk not in {
            row[0] for row in project_authorization.project_reviewer_candidates(granular=granular)
        }

    # diagnosis_sources must NOT report legacy Django perms or superuser override as effective.
    now = timezone.now()
    ctx = evaluation_context(now, person_id=person.pk)
    info = explanation(person, now, ctx)
    sources = diagnosis_sources.permission_sources(
        actor,
        person,
        ["annotation.view_project"],
        context=ctx,
        info=info,
        now=now,
        granular=False,
        owner=person.pk,
        assigned=False,
    )
    assert sources[0]["allowed"] is False
    assert all(row["state"] != "effective" for row in sources[0]["sources"])
