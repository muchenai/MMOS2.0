import csv
import io
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.utils import timezone

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr import services as hr_services
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonBankAccount,
)
from modules.hr.use_cases.person_bank_accounts import _protect
from modules.integration.models import FeishuPersonalAttendanceRead
from modules.payroll.models import PayrollEntity, PayrollPersonIdentity, PayrollSocialChangeTask
from modules.payroll.use_cases.attendance_fusion import _extract_feishu_workday_and_daily
from modules.payroll.use_cases.payroll_cost_grading import resolve_standard_cost_label
from modules.payroll.use_cases.payroll_identity import encrypt_id_number
from modules.payroll.use_cases.social_security import export_social_change_tasks_csv
from test_organization_scope import roster as roster

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _wave1_crypto_settings(settings):
    settings.HR_BANK_ACCOUNT_ENCRYPTION_KEYS = {"test-v1": Fernet.generate_key().decode()}
    settings.HR_BANK_ACCOUNT_ACTIVE_KEY = "test-v1"
    settings.HR_BANK_ACCOUNT_LOOKUP_KEY = "synthetic-wave1-bank-lookup-000000"
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"test-v1": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "test-v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "synthetic-wave1-id-lookup-00000000"


# ---------------------------------------------------------------------------
# Fix #1: Payroll Attendance Fusion 8h cap + 52102/52107 legacy compat
# ---------------------------------------------------------------------------


def test_wave1_fix1_attendance_fusion_caps_daily_at_8h_and_recovers_52102_52107():
    month = date(2026, 11, 1)
    person = Person.objects.create(name="考勤融合旧快照", employee_no="W1-FUSION-01")
    read_obj = FeishuPersonalAttendanceRead.objects.create(
        person=person,
        month=month,
        source_user_id="u-w1-fusion",
        source_employee_type="employee_id",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.PREVIOUS_MONTH,
        state=FeishuPersonalAttendanceRead.State.SUCCESS,
        total_hours="139.400",
        total_days="17.425",
        daily=[
            {"date": "2026-11-02", "status": "Normal", "values": {"hours": "9.848"}},
            {"date": "2026-11-03", "status": "Normal", "values": {"hours": "10.591"}},
            {"date": "2026-11-18", "status": "Normal", "values": {"hours": "7.500"}},
        ],
        source_snapshot={
            "tasks": [],
            "stats": {
                "user_datas": [
                    {
                        "datas": [
                            {"code": "50108", "title": "出勤时长", "value": "139.4"},
                            {"code": "52102", "title": "工作日出勤天数-旧", "value": "17"},
                            {
                                "code": "52107",
                                "title": "加班工作时长",
                                "value": "25 小时 39.00 分钟",
                            },
                        ]
                    }
                ]
            },
        },
        mapping={
            "duration_mode": "STATS",
            "raw_total_hours": "139.4",
            "raw_total_days": "17.425",
            "summary": {},
        },
        attempted_at=timezone.now(),
        read_at=timezone.now(),
        version=1,
    )

    # Full month: recovers actual_days=17 (52102), overtime_hours=25.65 (52107), caps daily <= 8
    full_days, full_ot_hours, full_daily = _extract_feishu_workday_and_daily(read_obj)
    assert full_days == Decimal("17")
    assert full_ot_hours == Decimal("25.65")
    assert [d["values"]["hours"] for d in full_daily] == ["8", "8", "7.5"]

    # Mid-month segment (11-01 ~ 11-15): daily hours are capped to 8h each
    seg_days, seg_ot_hours, seg_daily = _extract_feishu_workday_and_daily(
        read_obj, date_from=date(2026, 11, 1), date_to=date(2026, 11, 15)
    )
    assert seg_days == Decimal("2")
    assert seg_ot_hours == Decimal("0")
    assert [d["values"]["hours"] for d in seg_daily] == ["8", "8"]


# ---------------------------------------------------------------------------
# Fix #2: Payroll Cost Grading continuous bands (no 1-yuan decimal gap)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("monthly_std", "expected_label"),
    [
        (Decimal("3499.99"), "L0"),
        (Decimal("3500"), "L0"),
        (Decimal("5000"), "L0"),
        (Decimal("5000.01"), "L1"),
        (Decimal("5000.50"), "L1"),
        (Decimal("5001"), "L1"),
        (Decimal("6000.50"), "L2"),
        (Decimal("22500.50"), "L8"),
        (Decimal("32000"), "L8"),
        (Decimal("32000.50"), "L8"),
    ],
)
def test_wave1_fix2_cost_grading_continuous_bands(monthly_std: Decimal, expected_label: str):
    person = Person.objects.create(
        name="定级测试",
        employee_no=f"W1-GR-{str(monthly_std).replace('.', '_')}",
        employment_type="FULL_TIME",
    )
    version = SimpleNamespace(
        position_grade="",
        tax_type="REGULAR",
        p_amount=monthly_std,
        p_unit="MONTHLY",
        a_amount=Decimal("0"),
        a_unit="MONTHLY",
        m_amount=Decimal("0"),
        m_unit="MONTHLY",
    )
    assert resolve_standard_cost_label(person, version) == expected_label


# ---------------------------------------------------------------------------
# Fix #3: Social Security CSV plaintext ID Excel scientific-notation protection
# ---------------------------------------------------------------------------


def test_wave1_fix3_social_security_csv_protects_18digit_id_and_formula_injection(
    django_user_model,
):
    admin = django_user_model.objects.create_superuser("w1_ss_admin", "w1ss@example.test", "pw")
    entity = PayrollEntity.objects.create(code="W1-ENT", name="浪潮一测试公司")
    person = Person.objects.create(name="社保防截断", employee_no="W1-SS-01")
    ciphertext, key_ver, digest, masked = encrypt_id_number("500101199901011234")
    PayrollPersonIdentity.objects.create(
        person=person,
        id_number_ciphertext=ciphertext,
        id_number_key_version=key_ver,
        id_number_digest=digest,
        id_number_masked=masked,
    )
    PayrollSocialChangeTask.objects.create(
        payroll_entity=entity,
        person=person,
        month=date(2026, 11, 1),
        task_type=PayrollSocialChangeTask.TaskType.ADD,
        batch_round=PayrollSocialChangeTask.BatchRound.FIRST_HALF,
        trigger_source=PayrollSocialChangeTask.TriggerSource.MANUAL,
        status=PayrollSocialChangeTask.Status.PENDING,
        note="=SUM(A1:A2)",
    )

    exported = export_social_change_tasks_csv(
        admin,
        month="2026-11",
        entity_id=entity.pk,
        include_plaintext_id=True,
        reason="社保系统增员导出测试",
    )
    rows = list(csv.reader(io.StringIO(exported["content_csv"].lstrip("\ufeff"))))
    assert len(rows) == 2
    headers, data_row = rows[0], rows[1]
    id_col = headers.index("身份证号")
    note_col = headers.index("备注")
    assert data_row[id_col] == "\t500101199901011234"
    # Formula injection protection on regular cells remains active
    assert data_row[note_col].startswith("'")


# ---------------------------------------------------------------------------
# Fix #4: Legacy TASK_SPAN snapshot >8h daily entries recompute total_hours
# ---------------------------------------------------------------------------


def test_wave1_fix4_task_span_legacy_snapshot_recomputes_total_hours_and_strips_zeros():
    from modules.integration import services as integration_services

    month = date(2026, 11, 1)
    person = Person.objects.create(name="打卡工时封顶", employee_no="W1-SPAN-01")
    row = FeishuPersonalAttendanceRead.objects.create(
        person=person,
        month=month,
        source_user_id="u-w1-span",
        source_employee_type="employee_id",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.PREVIOUS_MONTH,
        state=FeishuPersonalAttendanceRead.State.SUCCESS,
        total_hours="27.939",
        total_days="3.492",
        daily=[
            {"date": "2026-11-01", "status": "Normal", "values": {"hours": "9.848"}},
            {"date": "2026-11-02", "status": "Normal", "values": {"hours": "10.591"}},
            {"date": "2026-11-03", "status": "Normal", "values": {"hours": "7.500"}},
        ],
        source_snapshot={"tasks": [], "stats": {}},
        mapping={
            "duration_mode": "TASK_SPAN",
            "raw_total_hours": "27.939",
            "raw_total_days": "3.492",
        },
        attempted_at=timezone.now(),
        read_at=timezone.now(),
        version=1,
    )
    resolved = integration_services.resolve_feishu_attendance_snapshot(row)
    assert resolved["total_hours"] == "23.5"
    assert resolved["raw_total_hours"] == "27.939"
    assert resolved["total_days"] == "2.938"
    assert resolved["raw_total_days"] == "3.492"
    assert [d["values"]["hours"] for d in resolved["daily"]] == ["8", "8", "7.5"]


# ---------------------------------------------------------------------------
# Fix #6: Bank panel ICBC alias + controlled plaintext reveal API
# ---------------------------------------------------------------------------


def test_wave1_fix6_bank_icbc_alias_and_controlled_reveal_api(roster, settings, monkeypatch):
    from modules.integration.use_cases import personnel_source

    r = roster
    # ICBC alias ("工商银行卡号") fallback even when primary field is whitespace
    fields = {
        "银行卡号（工商银行）": "   ",
        "工商银行卡号": "6222021234567890",
        "开户行信息（工商银行）": "中国工商银行重庆两江支行",
    }
    settings.FEISHU_PERSONNEL_SOURCE = {"fields": dict.fromkeys(fields, "fixture")}
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "rec-w1-icbc",
            "fields": fields,
            "mapped_fields": len(fields),
        },
    )
    grant_operation(r.person, "hr.view_people", "department_tree")
    grant_operation(r.person, "hr.view_person_bank_summary", "department_tree")
    personnel_source.refresh_personnel_source(r.actor, r.peer.pk)

    list_resp = r.client.get(f"/api/v1/hr/people/{r.peer.pk}/bank-accounts")
    assert list_resp.status_code == 200
    accounts = list_resp.json()
    assert len(accounts) == 1
    assert accounts[0]["bank_name"] == "工商银行"
    assert accounts[0]["account_number"].endswith("7890")
    assert "6222021234567890" not in list_resp.content.decode("utf-8")

    # Create DB-backed PersonBankAccount for r.peer and r.outsider (for IDOR test)
    peer_prot = _protect("6222029999888877")
    peer_acct = PersonBankAccount.objects.create(
        person=r.peer,
        bank_name="中国工商银行",
        branch_name="重庆渝北支行",
        account_number_ciphertext=peer_prot[0],
        account_number_key_version=peer_prot[1],
        account_number_digest=peer_prot[2],
        account_number_last4=peer_prot[3],
        is_payroll_card=True,
    )
    outsider_prot = _protect("6222021111222233")
    outsider_acct = PersonBankAccount.objects.create(
        person=r.outsider,
        bank_name="招商银行",
        account_number_ciphertext=outsider_prot[0],
        account_number_key_version=outsider_prot[1],
        account_number_digest=outsider_prot[2],
        account_number_last4=outsider_prot[3],
        is_payroll_card=True,
    )

    # Without hr.view_person_bank_details -> 403
    denied = r.client.post(f"/api/v1/hr/people/{r.peer.pk}/bank-accounts/{peer_acct.pk}/reveal")
    assert denied.status_code == 403

    # Grant hr.view_person_bank_details in department_tree
    grant_operation(r.person, "hr.view_person_bank_details", "department_tree")

    # Cross-department person -> 403 (denied by department_tree scope)
    cross_dept = r.client.post(
        f"/api/v1/hr/people/{r.outsider.pk}/bank-accounts/{outsider_acct.pk}/reveal"
    )
    assert cross_dept.status_code == 403

    # IDOR: outsider's account_id under peer's person_id -> 404
    idor = r.client.post(f"/api/v1/hr/people/{r.peer.pk}/bank-accounts/{outsider_acct.pk}/reveal")
    assert idor.status_code == 404

    # Authorized reveal -> 200 with plaintext, no-store headers, audit without plaintext
    ok_resp = r.client.post(f"/api/v1/hr/people/{r.peer.pk}/bank-accounts/{peer_acct.pk}/reveal")
    assert ok_resp.status_code == 200
    assert ok_resp["Cache-Control"] == "private, no-store"
    assert ok_resp["X-Content-Type-Options"] == "nosniff"
    assert ok_resp.json() == {
        "account_id": peer_acct.pk,
        "account_number": "6222029999888877",
    }

    op = BusinessOperation.objects.filter(
        action="hr.person_bank_account_revealed", object_id=str(r.peer.pk)
    ).latest("id")
    assert op.after == {"account_id": peer_acct.pk}
    assert "6222029999888877" not in str(op.before)
    assert "6222029999888877" not in str(op.after)

    # P2-1: bank_scope=all but people_scope=department_tree must return 403 (not 404) for missing id
    grant_operation(r.person, "hr.view_person_bank_details", "all")
    missing_resp = r.client.post("/api/v1/hr/people/99999999/bank-accounts/1/reveal")
    assert missing_resp.status_code == 403


# ---------------------------------------------------------------------------
# Fix #7: Onboarding Material Dialog controlled sensitive reveal API
# ---------------------------------------------------------------------------


def _create_submitted_intake(
    person, issuer, *, id_no: str, bank_no: str
) -> OnboardingMaterialIntake:
    source = f"feishu-candidate:{'c' * 64}:w1-{person.pk}"
    number = f"W1-MAT-{person.pk}"
    candidate = Candidate.objects.create(source_key=source)
    CandidateNumberReservation.objects.create(
        employee_no=person.employee_no,
        sequence=790000 + person.pk,
        source_key=source,
        person=person,
    )
    case = PendingOnboarding.objects.create(person=person)
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key=number,
        recruitment_number=number,
        candidate=candidate,
        onboarding=case,
        bound_person=person,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    intake = OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        recruitment_number=number,
        token_digest=f"{(9000 + person.pk):064x}",
        issued_by=issuer,
        expires_at=timezone.now(),
        receipt=receipt,
        submitted_at=timezone.now(),
        materials={
            "name": person.name,
            "identity_number": id_no,
            "bank": "招商银行",
            "bank_account": bank_no,
        },
        attachment_paths={},
    )
    receipt.source_submission_key = f"public-form:{intake.pk}"
    receipt.save(update_fields=["source_submission_key"])
    case.details = {
        "formal_candidate_source": source,
        "recruitment_number": number,
        "employee_no": person.employee_no,
        "formal_registration": {
            "state": "registered",
            "person_id": person.pk,
            "receipt_id": receipt.pk,
        },
    }
    case.save(update_fields=["details"])
    return intake


def test_wave1_fix7_onboarding_material_sensitive_reveal_independent_perms_and_audit(
    roster, settings
):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    r = roster
    intake = _create_submitted_intake(
        r.peer,
        r.actor,
        id_no="500101199808081234",
        bank_no="6225880199998888",
    )
    grant_operation(r.person, "hr.view_people", "department_tree")
    grant_operation(r.person, "hr.review_onboarding_materials")
    grant_operation(r.person, "hr.view_person_bank_summary", "department_tree")

    # Default GET detail stays masked and both reveal flags are False
    detail_resp = r.client.get(f"/api/v1/hr/onboarding-materials/{intake.pk}/")
    assert detail_resp.status_code == 200
    body = detail_resp.json()
    assert body["can_reveal_identity"] is False
    assert body["can_reveal_bank"] is False
    assert "500101199808081234" not in detail_resp.content.decode("utf-8")
    assert "6225880199998888" not in detail_resp.content.decode("utf-8")

    # Reveal without either sensitive permission -> 403
    denied = r.client.post(f"/api/v1/hr/onboarding-materials/{intake.pk}/sensitive/reveal")
    assert denied.status_code == 403

    # Grant ONLY hr.view_person_sensitive_profile -> returns identity_number only
    id_grant = grant_operation(r.person, "hr.view_person_sensitive_profile", "department_tree")
    detail_id_only = r.client.get(f"/api/v1/hr/onboarding-materials/{intake.pk}/").json()
    assert detail_id_only["can_reveal_identity"] is True
    assert detail_id_only["can_reveal_bank"] is False

    resp_id = r.client.post(f"/api/v1/hr/onboarding-materials/{intake.pk}/sensitive/reveal")
    assert resp_id.status_code == 200
    assert resp_id["Cache-Control"] == "private, no-store"
    assert resp_id["X-Content-Type-Options"] == "nosniff"
    assert resp_id.json() == {
        "identity_number": "500101199808081234",
        "bank_account": None,
    }

    # Revoke ID perm and grant ONLY hr.view_person_bank_details -> returns bank_account only
    id_grant.delete()
    grant_operation(r.person, "hr.view_person_bank_details", "department_tree")
    detail_bank_only = r.client.get(f"/api/v1/hr/onboarding-materials/{intake.pk}/").json()
    assert detail_bank_only["can_reveal_identity"] is False
    assert detail_bank_only["can_reveal_bank"] is True

    resp_bank = r.client.post(f"/api/v1/hr/onboarding-materials/{intake.pk}/sensitive/reveal")
    assert resp_bank.status_code == 200
    assert resp_bank.json() == {
        "identity_number": None,
        "bank_account": "6225880199998888",
    }

    # Re-grant ID perm -> both permissions active -> returns both and audits cleanly
    grant_operation(r.person, "hr.view_person_sensitive_profile", "department_tree")
    resp_both = r.client.post(f"/api/v1/hr/onboarding-materials/{intake.pk}/sensitive/reveal")
    assert resp_both.status_code == 200
    assert resp_both.json() == {
        "identity_number": "500101199808081234",
        "bank_account": "6225880199998888",
    }

    op = BusinessOperation.objects.filter(
        action="hr.onboarding_material_sensitive_revealed", object_id=str(intake.pk)
    ).latest("id")
    assert op.after == {"intake_id": intake.pk, "fields": ["bank_account", "identity_number"]}
    assert "500101199808081234" not in str(op.after)
    assert "6225880199998888" not in str(op.after)

    # Confirm service-level entrypoint also works
    svc_result = hr_services.reveal_submitted_material_sensitive(r.actor, intake.pk)
    assert svc_result["identity_number"] == "500101199808081234"
    assert svc_result["bank_account"] == "6225880199998888"


def test_wave1_fix7_onboarding_material_reveal_fail_closed_boundaries_and_no_audit_on_403(
    roster, settings, monkeypatch
):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    grant_operation(r.person, "hr.review_onboarding_materials")
    grant_operation(r.person, "hr.view_person_sensitive_profile", "department_tree")
    grant_operation(r.person, "hr.view_person_bank_details", "all")

    # 1. Cross-department bound intake -> 403 and zero audit rows
    outsider_intake = _create_submitted_intake(
        r.outsider,
        r.actor,
        id_no="500101199707079999",
        bank_no="6225880100001111",
    )
    before_audit = BusinessOperation.objects.filter(
        action="hr.onboarding_material_sensitive_revealed"
    ).count()
    cross_resp = r.client.post(
        f"/api/v1/hr/onboarding-materials/{outsider_intake.pk}/sensitive/reveal"
    )
    assert cross_resp.status_code == 403
    assert (
        BusinessOperation.objects.filter(action="hr.onboarding_material_sensitive_revealed").count()
        == before_audit
    )

    # 2a. Unconfirmed formal candidate -> P1-3 #4 fail-closed (403)
    unconfirmed_formal = Candidate.objects.create(
        source_key=f"feishu-candidate:{'d' * 64}:unbound-formal",
        training_department=r.department,
    )
    formal_receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="W1-UNBOUND-FORMAL",
        recruitment_number="W1-UNBOUND-FORMAL",
        candidate=unconfirmed_formal,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    formal_intake = OnboardingMaterialIntake.objects.create(
        candidate=unconfirmed_formal,
        recruitment_number="W1-UNBOUND-FORMAL",
        token_digest=f"{88000:064x}",
        issued_by=r.actor,
        expires_at=timezone.now(),
        receipt=formal_receipt,
        submitted_at=timezone.now(),
        materials={"name": "未确认正式候选人", "identity_number": "500101199505051111"},
        attachment_paths={},
    )
    assert (
        r.client.post(
            f"/api/v1/hr/onboarding-materials/{formal_intake.pk}/sensitive/reveal"
        ).status_code
        == 403
    )

    # 2b. Unbound local candidate in dept: identity allowed, bank MUST stay fail-closed (P1-2)
    unbound_candidate = Candidate.objects.create(
        source_key="candidate-copy:unbound-1",
        training_department=r.department,
    )
    unbound_receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="W1-UNBOUND-1",
        recruitment_number="W1-UNBOUND-1",
        candidate=unbound_candidate,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    unbound_intake = OnboardingMaterialIntake.objects.create(
        candidate=unbound_candidate,
        recruitment_number="W1-UNBOUND-1",
        token_digest=f"{88001:064x}",
        issued_by=r.actor,
        expires_at=timezone.now(),
        receipt=unbound_receipt,
        submitted_at=timezone.now(),
        materials={
            "name": "未建档候选人",
            "identity_number": "500101199606061111",
            "bank": "招商银行",
            "bank_account": "6225880177776666",
        },
        attachment_paths={},
    )
    unbound_detail = r.client.get(f"/api/v1/hr/onboarding-materials/{unbound_intake.pk}/").json()
    assert unbound_detail["can_reveal_identity"] is True
    assert unbound_detail["can_reveal_bank"] is False
    unbound_reveal = r.client.post(
        f"/api/v1/hr/onboarding-materials/{unbound_intake.pk}/sensitive/reveal"
    )
    assert unbound_reveal.status_code == 200
    assert unbound_reveal.json() == {
        "identity_number": "500101199606061111",
        "bank_account": None,
    }

    # 3. Only receipt.onboarding.person_id set (bound_person=None) -> still checks outsider scope
    outsider_case = PendingOnboarding.objects.create(person=r.outsider)
    unbound_receipt.onboarding = outsider_case
    unbound_receipt.save(update_fields=["onboarding"])
    onb_resp = r.client.post(
        f"/api/v1/hr/onboarding-materials/{unbound_intake.pk}/sensitive/reveal"
    )
    assert onb_resp.status_code == 403

    # 4. Candidate mismatch between intake and receipt -> strict fail-closed 403
    unbound_receipt.onboarding = None
    other_candidate = Candidate.objects.create(
        source_key=f"feishu-candidate:{'e' * 64}:mismatch",
        training_department=r.department,
    )
    unbound_receipt.candidate = other_candidate
    unbound_receipt.save(update_fields=["onboarding", "candidate"])
    mismatch_resp = r.client.post(
        f"/api/v1/hr/onboarding-materials/{unbound_intake.pk}/sensitive/reveal"
    )
    assert mismatch_resp.status_code == 403

    # 5a. allow_all + deny_departments on unbound intake without department -> 403 & no audit
    unbound_receipt.candidate = unbound_candidate
    unbound_receipt.save(update_fields=["candidate"])
    unbound_candidate.training_department = None
    unbound_candidate.save(update_fields=["training_department"])
    grant_operation(r.person, "hr.view_person_sensitive_profile", "all")
    deny_dept = grant_operation(
        r.person, "hr.view_person_sensitive_profile", "department", effect="deny"
    )
    audit_before_deny = BusinessOperation.objects.filter(
        action="hr.onboarding_material_sensitive_revealed"
    ).count()
    deny_dept_resp = r.client.post(
        f"/api/v1/hr/onboarding-materials/{unbound_intake.pk}/sensitive/reveal"
    )
    assert deny_dept_resp.status_code == 403
    assert (
        BusinessOperation.objects.filter(action="hr.onboarding_material_sensitive_revealed").count()
        == audit_before_deny
    )

    # 5b. allow_all + deny_people (without deny_departments) -> 403 & no audit
    from modules.hr.use_cases import onboarding_material_intake as omi
    from modules.iam.types import OrganizationObjectScope

    deny_dept.delete()
    monkeypatch.setattr(
        omi.iam,
        "business_object_scope",
        lambda actor, code: OrganizationObjectScope(
            company_id=r.company.pk,
            allow_all=True,
            deny_people=frozenset({r.peer.pk}),
        ),
    )
    deny_people_resp = r.client.post(
        f"/api/v1/hr/onboarding-materials/{unbound_intake.pk}/sensitive/reveal"
    )
    assert deny_people_resp.status_code == 403
    assert (
        BusinessOperation.objects.filter(action="hr.onboarding_material_sensitive_revealed").count()
        == audit_before_deny
    )
