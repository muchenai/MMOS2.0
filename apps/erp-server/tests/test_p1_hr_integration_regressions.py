"""P1 regression tests for HR, lifecycle, onboarding, approval, and integration fixes."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import (
    Customer,
    Project,
    ProjectRequirement,
)
from modules.hr import services as hr_services
from modules.hr.models import (
    Candidate,
    CandidateSourceRecord,
    ContractRenewal,
    EmploymentContract,
    OnboardingAccountRequest,
    OnboardingAnomaly,
    OnboardingMaterialIntake,
    OnboardingMaterialOfferSource,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonnelChange,
    ProjectTrainingEnrollment,
    RenewalSigningAttempt,
    Resignation,
    TrainingAccountExit,
    TrainingCheckout,
)
from modules.hr.use_cases import (
    candidate_training,
    direct_onboarding_contract,
    formal_candidate_queries,
    local_onboarding_account,
    onboarding_anomalies,
    onboarding_company_account,
    onboarding_material_intake,
    project_training,
    renewal_signing,
)
from modules.iam.models import IntegrationAuthorityGrant, User
from modules.integration import services as integration_services
from modules.integration.models import (
    ApprovalExecutionPolicy,
    ApprovalTargetMapping,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
)
from modules.integration.types import DirectContractResult
from modules.integration.use_cases.approval_execution_policy import (
    approval_execution_preflight,
    save_approval_execution_configuration,
)
from modules.integration.use_cases.personal_attendance import _duration
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db


def _company():
    company, _ = Organization.objects.get_or_create(
        organization_code="P1-COMP",
        defaults={
            "organization_name": "P1 测试公司",
            "organization_type": "COMPANY",
            "status": "ACTIVE",
        },
    )
    return company


def _project_fixture(settings, suffix):
    actor, person = create_ready_actor(settings, suffix=f"pm-{suffix}")
    customer = Customer.objects.create(
        customer_code=f"P1-CUST-{suffix}",
        customer_name=f"P1 客户 {suffix}",
        status="ACTIVE",
    )
    requirement = ProjectRequirement.objects.create(
        requirement_code=f"P1-REQ-{suffix}",
        name=f"P1 需求 {suffix}",
        customer=customer,
    )
    project = Project.objects.create(
        project_code=f"P1-PRJ-{suffix}",
        project_name=f"P1 项目 {suffix}",
        customer=customer,
        requirement=requirement,
        pm=person,
        status="OPERATING",
        is_legacy=False,
    )
    return actor, person, project


# ---------------------------------------------------------------------------
# H7: Global HR backfill actions require global ("all") scope
# ---------------------------------------------------------------------------
def test_h7_global_backfills_reject_scoped_hr_and_project_trainers(settings, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()

    # Department-scoped HR must not run global person/attachment backfills.
    dept_hr, dept_person = create_ready_actor(settings, suffix="h7-dept-hr")
    grant_operation(dept_person, "hr.view_people", "department")
    grant_operation(dept_person, "hr.edit_person", "department")
    with pytest.raises(PermissionDenied):
        hr_services.backfill_work_experience_action(dept_hr, kind="person")
    with pytest.raises(PermissionDenied):
        hr_services.backfill_personnel_attachment_archives_action(dept_hr, apply=False)

    # Single-project training_assess user must NOT obtain implicit candidate-repo
    # permissions or global candidate backfill access.
    trainer, trainer_person, project = _project_fixture(settings, "h7-trainer")
    monkeypatch.setattr(
        "modules.annotation.services.member_project_ids",
        lambda actor, action=None: (
            {project.pk} if actor.pk == trainer.pk and action == "training_assess" else set()
        ),
    )
    from modules.hr.use_cases.onboarding_access import permits_onboarding_action

    assert permits_onboarding_action(trainer, "hr.view_candidate") is False
    assert permits_onboarding_action(trainer, "hr.change_candidate") is False
    with pytest.raises(PermissionDenied):
        hr_services.backfill_work_experience_action(trainer, kind="candidate")

    # Global all-scope HR succeeds on both person and candidate backfills.
    global_hr, global_person = create_ready_actor(settings, suffix="h7-global-hr")
    grant_operation(global_person, "hr.view_people", "all")
    grant_operation(global_person, "hr.edit_person", "all")
    grant_operation(global_person, "hr.assess_onboarding_candidates", "all")
    monkeypatch.setattr(
        hr_services,
        "backfill_work_experience_page",
        lambda **kwargs: {"scanned": 1, "scheduled": 1, "last_id": 7},
    )
    monkeypatch.setattr(
        integration_services,
        "backfill_personnel_attachment_archives",
        lambda **kwargs: {"matched": 2, "after_id": 9},
    )
    assert hr_services.backfill_work_experience_action(global_hr, kind="person")["scheduled"] == 1
    assert (
        hr_services.backfill_work_experience_action(global_hr, kind="candidate")["scheduled"] == 1
    )
    assert (
        hr_services.backfill_personnel_attachment_archives_action(global_hr, apply=False)["matched"]
        == 2
    )


# ---------------------------------------------------------------------------
# H18: WORK_LOCATION_CHANGE authority grant provisioned alongside POSITION_TRANSFER
# ---------------------------------------------------------------------------
def test_h18_approval_execution_provisions_work_location_change_grant(settings):
    activate_granular_permissions()
    Organization.objects.filter(organization_type="COMPANY").delete()
    company = _company()
    dept = Organization.objects.create(
        organization_code="P1-H18-DEPT",
        organization_name="P1 测试部门",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    pos_mapping = MAPPINGS["POSITION_TRANSFER"]
    pos = Position.objects.create(
        position_code="P1-H18-POS",
        position_name="P1 测试职位",
        company=company,
        organization=dept,
        status="ACTIVE",
    )
    settings.FEISHU_HR_APP_ID = "cli_p1_h18_hr"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["p1-h18-tenant"]

    admin = User.objects.create_superuser(username="h18-admin")
    person = Person.objects.create(
        employee_no="P1-H18-EMP",
        name="H18 测试员工",
        company=company,
        organization=dept,
        status="ACTIVE",
        employment_status="EMPLOYED",
    )
    tenant = FeishuTenant.objects.create(tenant_key="p1-h18-tenant", name="P1 租户")
    config = FeishuSyncConfig.objects.create(
        tenant=tenant,
        company=company,
        app_id="cli_p1_h18_hr",
        read_enabled=True,
    )
    FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=person,
        open_id="ou_h18_employee",
        employee_no_snapshot=person.employee_no,
    )
    ApprovalTargetMapping.objects.create(
        config=config,
        approval_code=pos_mapping.approval_code,
        widget_id=pos_mapping.fields["department"],
        external_value="dept_opt",
        kind="DEPARTMENT",
        department=dept,
        is_active=True,
        updated_by=admin,
    )
    ApprovalTargetMapping.objects.create(
        config=config,
        approval_code=pos_mapping.approval_code,
        widget_id=pos_mapping.fields["position"],
        external_value="pos_opt",
        kind="POSITION",
        position=pos,
        is_active=True,
        updated_by=admin,
    )

    # Preflight detects conflicting active WORK_LOCATION_CHANGE grant from another principal.
    other_principal = User(username="h18-other-principal", is_integration_principal=True)
    other_principal.set_unusable_password()
    other_principal.save()
    conflict = IntegrationAuthorityGrant.objects.create(
        principal=other_principal,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        company=company,
        operation=IntegrationAuthorityGrant.Operation.WORK_LOCATION_CHANGE,
        is_active=True,
        valid_until=timezone.now() + timedelta(days=30),
    )
    preflight = approval_execution_preflight(admin, config.pk, enabled_types=["POSITION_TRANSFER"])
    authority_check = next(c for c in preflight["checks"] if c["code"] == "authority")
    assert authority_check["ok"] is False

    conflict.is_active = False
    conflict.save(update_fields=["is_active"])

    save_approval_execution_configuration(
        admin,
        config.pk,
        {
            "version": 0,
            "enabled": True,
            "enabled_types": ["POSITION_TRANSFER"],
            "valid_until": (timezone.now() + timedelta(days=30)).isoformat(),
            "idempotency_key": "h18-enable-position-transfer",
        },
    )
    policy = ApprovalExecutionPolicy.objects.get(config=config)
    active_ops = set(
        IntegrationAuthorityGrant.objects.filter(
            principal=policy.principal, is_active=True
        ).values_list("operation", flat=True)
    )
    assert {"POSITION_TRANSFER", "DEPARTMENT_TRANSFER", "WORK_LOCATION_CHANGE"} <= active_ops


# ---------------------------------------------------------------------------
# H19: Late signature polling & exit termination for LEAVING / LEFT employees
# ---------------------------------------------------------------------------
def test_h19_direct_contract_followups_include_leaving_and_left_employees(settings, monkeypatch):
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "tests.dummy.provider"
    person = Person.objects.create(
        employee_no="P1-H19-DIRECT",
        name="迟到直签员工",
        status="ACTIVE",
        employment_status=Person.EmploymentStatus.LEFT,
    )
    onboarding = PendingOnboarding.objects.create(
        person=person,
        status="ACTIVE",
        details={},
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": direct_onboarding_contract.SOURCE,
            "onboarding_id": onboarding.pk,
            "person_id": person.pk,
            "task_id": "fadada-late-task-1",
            "state": "launched",
        },
    )
    onboarding.details = {"direct_contract_id": contract.pk}
    onboarding.save(update_fields=["details"])

    dispatched = []
    monkeypatch.setattr(integration_services, "get_direct_contract_provider", lambda: None)
    monkeypatch.setattr(
        hr_services,
        "request_direct_onboarding_contract",
        lambda oid, followup_only=False: dispatched.append((oid, followup_only)),
    )
    count = direct_onboarding_contract.queue_direct_contract_followups()
    assert count >= 1
    assert (onboarding.pk, True) in dispatched


def test_h19_renewal_maintenance_polls_inactive_renewal_and_applies_late_exit(
    settings, monkeypatch
):
    settings.HR_RENEWAL_ISSUANCE_ENABLED = True
    person = Person.objects.create(
        employee_no="P1-H19-REN",
        name="续签迟到员工",
        status="ACTIVE",
        employment_status=Person.EmploymentStatus.LEFT,
    )
    change = PersonnelChange.objects.create(
        person=person,
        change_type="RESIGNATION",
        effective_at=timezone.make_aware(datetime(2026, 11, 16, 0, 0)),
        status="APPLIED",
    )
    Resignation.objects.create(
        person=person,
        change=change,
        last_working_date=date(2026, 11, 15),
        status="APPLIED",
    )
    renewal = ContractRenewal.objects.create(
        status="INACTIVE",
        details={
            "person_id": person.pk,
            "round_no": 1,
            "stage": "已终止",
            "record_version": 2,
        },
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": renewal_signing.SOURCE,
            "renewal_id": renewal.pk,
            "round_no": 1,
            "person_id": person.pk,
            "reference": f"mmos-renewal:{renewal.pk}:1",
            "state": "launched",
            "contract_category": "MAIN",
            "contract_type": "实习协议",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-11-01",
                "ends_on": "2027-04-30",
            },
        },
    )
    attempt = RenewalSigningAttempt.objects.create(
        renewal=renewal,
        person=person,
        contract=contract,
        round_no=1,
        reference=f"mmos-renewal:{renewal.pk}:1",
        task_id="renewal-late-task-1",
        state="LAUNCHED",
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
    assert (renewal.pk, attempt.pk, True) in scheduled

    # Applying late signature result terminates contract on resignation effective date (2026-11-16).
    lease = attempt.lease or renewal_signing.uuid4()
    attempt.lease = lease
    attempt.save(update_fields=["lease"])
    signed = renewal_signing._apply_result(
        attempt.pk,
        lease,
        DirectContractResult(
            task_id="renewal-late-task-1",
            person_id=person.pk,
            reference=attempt.reference,
            raw_status="已完成",
            task_completed=True,
            completed_at=timezone.now(),
            contract_number="HT-LATE-001",
            signing_company="P1 测试公司",
        ),
    )
    assert signed is True
    contract.refresh_from_db()
    assert contract.details["terms"]["termination_effective_on"] == "2026-11-16"
    assert contract.details["exit_link"]["state"] == "applied"


# ---------------------------------------------------------------------------
# H20: local_exit stops training account work & handles late account receipt
# ---------------------------------------------------------------------------
def test_h20_local_exit_stops_account_request_and_observes_late_receipt(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = User.objects.create_superuser(username="h20-admin")

    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:h20-exit",
        details={
            "name": "本地退出候选人",
            "local_training": {"day_2": {"outcome": "passed"}},
        },
    )
    onboarding = PendingOnboarding.objects.create(
        status="ACTIVE",
        details={
            "local_training_candidate_id": str(candidate.pk),
            "formal_candidate_source": "formal:h20",
        },
    )
    candidate.details["local_training"]["day_2"]["onboarding_id"] = onboarding.pk
    candidate.save(update_fields=["details"])

    request_job = OnboardingAccountRequest.objects.create(
        onboarding=onboarding,
        state=OnboardingAccountRequest.State.CHECKING,
        sent_at=timezone.now(),
        app_id="cli_h20_app",
        tenant_key="tenant-h20",
        employee_no="MCE-H20-1",
    )

    result = local_onboarding_account.request_local_onboarding_exit(
        actor, onboarding.pk, reason="候选人放弃入职"
    )
    assert result["state"] == "terminated"
    onboarding.refresh_from_db()
    assert onboarding.status == "TERMINATED"

    request_job.refresh_from_db()
    assert request_job.issue == "case_stopped"
    assert request_job.state == OnboardingAccountRequest.State.UNKNOWN
    followup = TrainingAccountExit.objects.get(onboarding=onboarding)
    assert followup.state == TrainingAccountExit.State.VERIFY_ACCOUNT

    # Late Feishu create receipt advances TrainingAccountExit to VERIFY_ACTIVATION.
    onboarding_company_account._save_create_receipt(
        request_job,
        identity={
            "app_id": "cli_h20_app",
            "tenant_key": "tenant-h20",
            "employee_no": "MCE-H20-1",
        },
        open_id="ou_h20_late_receipt",
        created_at=timezone.now(),
    )
    followup.refresh_from_db()
    assert followup.state == TrainingAccountExit.State.VERIFY_ACTIVATION
    request_job.refresh_from_db()
    assert request_job.state == OnboardingAccountRequest.State.UNKNOWN


# ---------------------------------------------------------------------------
# H21: project_v1 failed training subsidy remains retryable & syncs enrollment
# ---------------------------------------------------------------------------
def test_h21_project_v1_failed_subsidy_can_retry_and_syncs_enrollment(settings, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()
    hr_user, hr_person = create_ready_actor(settings, suffix="h21-hr")
    for code in (
        "hr.view_onboarding_candidates",
        "hr.assess_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.view_training_subsidy_amount",
    ):
        grant_operation(hr_person, code, "all")

    _, _, project = _project_fixture(settings, "h21")
    company = _company()
    candidate = Candidate.objects.create(
        source_key="formal-candidate:h21",
        status="ACTIVE",
        training_project=project,
        details={
            "name": "补贴重试候选人",
            "training_flow": "project_v1",
            "local_training": {
                "flow": "project_v1",
                "day_2": {
                    "flow": "project_v1",
                    "outcome": "eliminated",
                    "subsidy_days": "1",
                    "subsidy_amount": "80",
                    "locked_days": 2,
                    "subsidy_generation": "failed",
                },
            },
        },
    )
    CandidateSourceRecord.objects.create(
        source="feishu_candidates",
        record_id="rec-h21",
        candidate=candidate,
        disposition=CandidateSourceRecord.Disposition.INTERNAL,
        snapshot={"name": "补贴重试候选人"},
    )
    checkout = TrainingCheckout.objects.create(
        identity_key="h21-checkout-identity",
        identity_app_id="cli_h21",
        identity_tenant="tenant-h21",
        identity_open_id="ou_h21",
        name="补贴重试候选人",
        phone="13800002121",
        business_date=date(2026, 11, 20),
        candidate=candidate,
        match_state=TrainingCheckout.MatchState.MATCHED,
    )
    enrollment = ProjectTrainingEnrollment.objects.create(
        candidate=candidate,
        checkout=checkout,
        project=project,
        company=company,
        state="eliminated",
        assessed_by=hr_user,
        assessed_at=timezone.now(),
        locked_days=2,
        started_on=date(2026, 11, 20),
        deadline_on=date(2026, 11, 21),
        assessment={
            "flow": "project_v1",
            "outcome": "eliminated",
            "subsidy_days": "1",
            "subsidy_amount": "80",
            "locked_days": 2,
            "subsidy_generation": "failed",
        },
    )

    from modules.hr.use_cases.training_subsidy import subsidy_projections

    subsidies = subsidy_projections(hr_user, {candidate.pk: candidate.details})
    pt_proj = project_training.training_projection(hr_user, candidate)
    row = formal_candidate_queries._row(
        hr_user,
        candidate,
        scope=None,
        number_scope_digest="",
        subsidy=subsidies[candidate.pk],
        project_training=pt_proj,
        project_training_loaded=True,
    )
    assert row["project_training"]["can_assess"] is False
    assert row["training_subsidy"]["state"] == "failed"
    assert row["training_subsidy"]["can_retry"] is True

    # Retry succeeds and clears subsidy_generation in both candidate and enrollment.
    monkeypatch.setattr(
        candidate_training.payroll, "record_training_subsidy", lambda *args, **kwargs: True
    )
    assert candidate_training.retry_training_subsidy(hr_user, candidate.pk) is True
    candidate.refresh_from_db()
    enrollment.refresh_from_db()
    assert "subsidy_generation" not in candidate.details["local_training"]["day_2"]
    assert "subsidy_generation" not in enrollment.assessment


# ---------------------------------------------------------------------------
# H22: recheck_onboarding_anomaly resolves cleanly without material_review or live recipient
# ---------------------------------------------------------------------------
def test_h22_recheck_resolves_with_redacted_material_and_inactive_recipient(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    activate_granular_permissions()

    # Case manager has onboarding case perms, NOT hr.review_onboarding_materials.
    actor, actor_person = create_ready_actor(settings, suffix="h22-case-mgr")
    for code in (
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
        "hr.manage_onboarding_candidate_scope",
    ):
        grant_operation(actor_person, code, "all")

    departed = User.objects.create_user(username="h22-departed-owner", is_active=False)
    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:h22",
        details={"name": "异常核对候选人", "recruitment_number": "RN-H22-01"},
    )
    onboarding = PendingOnboarding.objects.create(
        status="ACTIVE",
        details={
            "local_training_candidate_id": str(candidate.pk),
            "recruitment_number": "RN-H22-01",
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="h22-sub-1",
        candidate=candidate,
        onboarding=onboarding,
        recruitment_number="RN-H22-01",
        match_status="MATCHED",
    )
    OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        receipt=receipt,
        recruitment_number="RN-H22-01",
        token_digest="h22-token-digest",
        issued_by=actor,
        submitted_at=timezone.now(),
        materials={},
    )
    anomaly = OnboardingAnomaly.objects.create(
        onboarding=onboarding,
        kind=OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        state=OnboardingAnomaly.State.OPEN,
        recipient_role=OnboardingAnomaly.RecipientRole.HR,
        recipient_key=f"user:{departed.pk}",
        recipient_user=departed,
        reminder_date=date(2026, 11, 20),
    )

    with patch(
        "modules.hr.use_cases.local_onboarding_account.saved_material_check",
        return_value={"state": "COMPLETE"},
    ):
        result = onboarding_anomalies.recheck_onboarding_anomaly(
            actor, anomaly.pk, require_resolved=True
        )
    assert result["state"] == OnboardingAnomaly.State.RESOLVED
    anomaly.refresh_from_db()
    assert anomaly.state == OnboardingAnomaly.State.RESOLVED
    assert anomaly.resolved_at is not None
    # Original recipient attribution is preserved rather than wiped to None.
    assert anomaly.recipient_user_id == departed.pk


# ---------------------------------------------------------------------------
# H23: Manual reusable material links do not expire prior unsubmitted links
# ---------------------------------------------------------------------------
def test_h23_manual_material_links_do_not_expire_previous_unsubmitted_links(settings):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.HR_ONBOARDING_ENABLED = True
    actor = User.objects.create_superuser(username="h23-issuer")

    first = onboarding_material_intake.issue_manual_material_link(actor)
    second = onboarding_material_intake.issue_manual_material_link(actor)
    token1 = first["path"].split("#", 1)[1]
    token2 = second["path"].split("#", 1)[1]
    assert token1 != token2
    assert onboarding_material_intake.exchange_material_link(token1) is not None
    assert onboarding_material_intake.exchange_material_link(token2) is not None

    # Non-reusable offer-bound links still expire prior unsubmitted links.
    source = OnboardingMaterialOfferSource.objects.create(
        source_key="offer:h23-single",
        recruitment_number="RN-H23-1",
        issuer=actor,
        is_active=True,
    )
    offer1 = onboarding_material_intake.issue_offer_material_link(actor, source.pk)
    offer2 = onboarding_material_intake.issue_offer_material_link(actor, source.pk)
    assert (
        onboarding_material_intake.exchange_material_link(offer1["path"].split("#", 1)[1]) is None
    )
    assert (
        onboarding_material_intake.exchange_material_link(offer2["path"].split("#", 1)[1])
        is not None
    )


# ---------------------------------------------------------------------------
# H27: Personal attendance duration parsing does not double-count minutes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("30分", Decimal("0.5")),
        ("30分钟", Decimal("0.5")),
        ("45min", Decimal("0.75")),
        ("8小时30分", Decimal("8.5")),
        ("8.5小时", Decimal("8.5")),
        ("1h30m", Decimal("1.5")),
        ("8.5", Decimal("8.5")),
        ("1,000.5", Decimal("1000.5")),
        ("", None),
        ("-", None),
        (Decimal("7.5"), Decimal("7.5")),
    ],
)
def test_h27_personal_attendance_duration_parsing(raw, expected):
    assert _duration(raw) == expected


# ---------------------------------------------------------------------------
# H30: sync_feishu_employment_action uses public FeishuError & sanitizes 503
# ---------------------------------------------------------------------------
def test_h30_sync_feishu_employment_sanitizes_upstream_error(monkeypatch):
    actor = User.objects.create_superuser(username="h30-admin")

    def boom(*args, **kwargs):
        raise integration_services.FeishuError("secret-token=abc123 upstream traceback")

    monkeypatch.setattr(integration_services, "sync_feishu_employment", boom)
    with pytest.raises(HttpError) as exc:
        hr_services.sync_feishu_employment_action(actor, batch_key="h30-batch")
    assert exc.value.status_code == 503
    assert "secret-token" not in exc.value.message
    assert "请稍后重试" in exc.value.message
