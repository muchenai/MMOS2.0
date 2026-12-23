from __future__ import annotations

from datetime import date, timedelta
from io import StringIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from modules.hr import services as hr_services
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    CandidateSourceRecord,
    ContractSigningEntityConfig,
    ContractTemplate,
    ContractTemplateVersion,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonInformationChange,
)
from modules.hr.use_cases.certificate_dispatch import _build_certificate_system_fields
from modules.hr.use_cases.contract_batch_dispatch import _resolve_person_contact_identity
from modules.hr.use_cases.contract_scenarios import _build_cross_company_doc_plan
from modules.hr.use_cases.formal_onboarding_registration import _create_profile
from modules.hr.use_cases.onboarding_material_corrections import PERSONAL, correct_material
from modules.hr.use_cases.payroll_closing import payroll_closing_people
from modules.hr.use_cases.person_contact_identity import (
    resolve_people_contact_identities,
    resolve_person_contact_identity,
    sync_person_identity_from_hr,
)
from modules.hr.use_cases.person_dossier import person_dossier
from modules.hr.use_cases.renewal_signing_basis import signing_context
from modules.iam.models import IntegrationAuthorityGrant
from modules.integration.models import (
    ApprovalEvidence,
    FeishuPersonMapping,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.organization.models import Organization, Position
from modules.payroll import services as payroll_services
from modules.payroll.models import PayrollPersonIdentity

pytestmark = pytest.mark.django_db


@pytest.fixture
def identity_keys(settings):
    key = Fernet.generate_key().decode()
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": key}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "k" * 40
    return key


@pytest.fixture
def org_ctx(django_user_model):
    company = Organization.objects.create(
        organization_code="COMP-PCI",
        organization_name="重庆沐晨测试主体",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code="DEPT-PCI",
        organization_name="数据交付测试部",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
        status="ACTIVE",
    )
    position = Position.objects.create(
        position_code="POS-PCI",
        position_name="数据标注师",
        organization=dept,
        status="ACTIVE",
    )
    actor = django_user_model.objects.create_superuser(username="pci-hr-admin")
    return SimpleNamespace(company=company, dept=dept, position=position, actor=actor)


def _create_person(org_ctx, *, emp_no: str, name: str) -> Person:
    return Person.objects.create(
        employee_no=emp_no,
        name=name,
        person_type="INTERNAL",
        company=org_ctx.company,
        organization=org_ctx.dept,
        position=org_ctx.position,
        employment_type="FULL_TIME",
        employment_status=Person.EmploymentStatus.EMPLOYED,
        hire_date=date(2026, 1, 10),
    )


def _bind_verified_intake(
    person: Person,
    issuer,
    *,
    phone: str = "13800001111",
    address: str = "重庆渝北区入职旧地址1号",
    identity_number: str = "500101199001011111",
    school: str = "重庆测试大学",
    major: str = "计算机科学",
    seq: int = 810001,
) -> OnboardingMaterialIntake:
    source = f"feishu-candidate:{'a' * 64}:pci-{person.pk}-{seq}"
    number = f"PCI-REC-{person.pk}-{seq}"
    candidate = Candidate.objects.create(source_key=source)
    CandidateNumberReservation.objects.create(
        employee_no=person.employee_no,
        sequence=seq,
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
        token_digest=f"{person.pk:032x}{seq:032x}",
        issued_by=issuer,
        expires_at=timezone.now() + timedelta(days=7),
        receipt=receipt,
        submitted_at=timezone.now(),
        materials={
            "name": person.name,
            "gender": "女",
            "phone": phone,
            "address": address,
            "identity_type": "中国大陆居民",
            "identity_number": identity_number,
            "education": "本科",
            "school": school,
            "major": major,
            "bank": "招商银行",
            "bank_account": "6225880000001234",
            "bank_branch": "重庆分行",
        },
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


def _create_personal_info_change(
    person: Person,
    actor,
    *,
    values: dict,
    approved_at=None,
    tag: str = "1",
) -> PersonInformationChange:
    now = approved_at or timezone.now()
    tenant, _ = FeishuTenant.objects.get_or_create(
        tenant_key="tenant_pci",
        defaults={"name": "测试租户"},
    )
    event = IntegrationInboxEvent.objects.create(
        provider="FEISHU",
        tenant=tenant,
        event_id=f"evt-pci-{person.pk}-{tag}",
        correlation_key=f"corr-pci-{person.pk}-{tag}",
        event_type="approval_instance",
        approval_code="APP-PIC",
        instance_code=f"INST-{person.pk}-{tag}",
        approval_status="APPROVED",
        transport=None,
    )
    mapping, _ = FeishuPersonMapping.objects.get_or_create(
        person=person,
        defaults={
            "app_id": "cli_pci",
            "tenant": tenant,
            "open_id": f"ou_pci_{person.pk}",
            "employee_no_snapshot": person.employee_no,
            "version": 1,
        },
    )
    authority, _ = IntegrationAuthorityGrant.objects.get_or_create(
        principal=actor,
        app_id="cli_pci",
        tenant_key="tenant_pci",
        company=person.company,
        operation=IntegrationAuthorityGrant.Operation.PERSONAL_INFO_CHANGE,
        defaults={
            "is_active": True,
            "valid_until": now + timedelta(days=30),
        },
    )
    evidence = ApprovalEvidence.objects.create(
        event=event,
        person_mapping=mapping,
        mapping_version=mapping.version,
        authority=authority,
        authority_version=authority.version,
        person=person,
        assignment_version=1,
        change_type="PERSONAL_INFO_CHANGE",
        approval_status="APPROVED",
        reverted=False,
        subject_source="SELF_APPLICANT",
        effective_at=now,
        detail_digest=f"{person.pk:032x}{len(tag):032x}",
    )
    return PersonInformationChange.objects.create(
        person=person,
        evidence=evidence,
        source_key=event.correlation_key,
        employee_no=person.employee_no,
        approved_at=now,
        values=values,
        before={},
    )


def test_priority_order_single_and_batch_and_public_export(org_ctx, identity_keys, monkeypatch):
    person = _create_person(org_ctx, emp_no="MCE910001", name="张测试")
    _bind_verified_intake(
        person,
        org_ctx.actor,
        phone="13800001111",
        address="重庆入职旧地址",
        identity_number="500101199001011111",
        seq=810001,
    )
    _create_personal_info_change(
        person,
        org_ctx.actor,
        values={"phone": "13900002222", "address": "重庆飞书审批新地址"},
        tag="latest",
    )
    payroll_services.save_person_identity(
        person_id=person.pk,
        id_number="500101199001019999",
        actor=org_ctx.actor,
    )

    monkeypatch.setattr(
        "modules.integration.services.personnel_contract_source",
        lambda pid: {
            "fields": {
                "当前联系电话": "13700000000",
                "当前联系地址": "重庆花名册最旧地址",
                "证件号码": "500101199001010000",
            },
            "source_record_id": "rec_old",
            "mapping_digest": "d" * 64,
            "read_at": timezone.now().isoformat(),
        },
    )

    single = hr_services.resolve_person_contact_identity(person=person)
    batched = hr_services.resolve_people_contact_identities([person.pk])[person.pk]

    expected = {
        "mobile": "13900002222",
        "address": "重庆飞书审批新地址",
        "id_number": "500101199001019999",
    }
    assert single == expected
    assert batched == expected


def test_pending_onboarding_and_roster_fallback_and_decrypt_failure_sanitized(
    org_ctx, identity_keys, monkeypatch, caplog
):
    # 1. Pending onboarding candidate without Person
    candidate = Candidate.objects.create(source_key=f"feishu-candidate:{'b' * 64}:pend-1")
    pending = PendingOnboarding.objects.create(
        status="ACTIVE",
        details={
            "mobile": "13611110000",
            "id_number": "500101199501011234",
            "address": "待入职详情地址",
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="pending-sub-1",
        recruitment_number="REC-PEND-1",
        candidate=candidate,
        onboarding=pending,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        recruitment_number="REC-PEND-1",
        token_digest="c" * 64,
        issued_by=org_ctx.actor,
        expires_at=timezone.now() + timedelta(days=3),
        receipt=receipt,
        submitted_at=timezone.now(),
        materials={"phone": "13622220000", "address": "待入职采集地址"},
    )
    pending_resolved = resolve_person_contact_identity(person=None, onboarding=pending)
    assert pending_resolved == {
        "mobile": "13622220000",
        "id_number": "500101199501011234",
        "address": "待入职采集地址",
    }

    # 2. Roster fallback when neither PERSONAL_INFO_CHANGE nor intake exists
    roster_person = _create_person(org_ctx, emp_no="MCE910002", name="李花名册")
    monkeypatch.setattr(
        "modules.integration.services.personnel_contract_source",
        lambda pid: (
            {
                "fields": {
                    "当前联系电话": "13500009999",
                    "当前联系地址": "花名册地址99号",
                    "证件号码": "500101199102023333",
                },
                "source_record_id": "rec_roster",
                "mapping_digest": "e" * 64,
                "read_at": timezone.now().isoformat(),
            }
            if pid == roster_person.pk
            else None
        ),
    )
    assert resolve_person_contact_identity(person=roster_person) == {
        "mobile": "13500009999",
        "id_number": "500101199102023333",
        "address": "花名册地址99号",
    }
    assert resolve_people_contact_identities([roster_person.pk])[roster_person.pk] == {
        "mobile": "13500009999",
        "id_number": "500101199102023333",
        "address": "花名册地址99号",
    }

    # 3. Corrupted / unknown key_version in PayrollPersonIdentity falls back safely without PII leak
    broken_person = _create_person(org_ctx, emp_no="MCE910003", name="王降级")
    _bind_verified_intake(
        broken_person,
        org_ctx.actor,
        phone="13800003333",
        address="降级地址",
        identity_number="500101199203034444",
        seq=810003,
    )
    PayrollPersonIdentity.objects.create(
        person=broken_person,
        id_number_ciphertext="SUPER_SECRET_CIPHER_TOKEN_XYZ",
        id_number_key_version="missing_key_v99",
        id_number_digest="f" * 64,
        id_number_masked="500101********4444",
    )
    with caplog.at_level("WARNING"):
        fallback_resolved = resolve_person_contact_identity(person=broken_person)
    assert fallback_resolved["id_number"] == "500101199203034444"
    assert "person_identity_decrypt_fallback" in caplog.text
    assert "SUPER_SECRET_CIPHER_TOKEN_XYZ" not in caplog.text
    assert "500101199203034444" not in caplog.text


def test_all_five_business_flows_and_dossier_read_authoritative_values(
    org_ctx, identity_keys, settings, monkeypatch
):
    from granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    person = _create_person(org_ctx, emp_no="MCE910010", name="赵全链路")
    _bind_verified_intake(
        person,
        org_ctx.actor,
        phone="13800001111",
        address="入职旧地址11号",
        identity_number="500101199001011111",
        school="西南测试大学",
        major="软件工程",
        seq=810010,
    )
    _create_personal_info_change(
        person,
        org_ctx.actor,
        values={"phone": "13900008888", "address": "审批变更后新地址88号"},
        tag="all-flows",
    )
    payroll_services.save_person_identity(
        person_id=person.pk,
        id_number="500101199001018888",
        actor=org_ctx.actor,
    )

    monkeypatch.setattr(
        "modules.integration.services.personnel_contract_source",
        lambda pid: (
            {
                "fields": {
                    "联系电话": "13700001111",
                    "联系地址": "花名册旧地址",
                    "身份证号": "500101199001010000",
                },
                "source_record_id": "rec_flow",
                "mapping_digest": "a" * 64,
                "read_at": timezone.now().isoformat(),
            }
            if pid == person.pk
            else None
        ),
    )

    # Flow 1: 合同派发 (_resolve_person_contact_identity)
    dispatch_contact = _resolve_person_contact_identity(person=person, onboarding=None)
    assert dispatch_contact == {
        "mobile": "13900008888",
        "address": "审批变更后新地址88号",
        "id_number": "500101199001018888",
    }

    # Flow 2: 在职证明渲染字段
    cert_fields = _build_certificate_system_fields(
        person=person,
        company=org_ctx.company,
        issue_date=date(2026, 6, 1),
        application=None,
        resignation=None,
    )
    assert cert_fields["手机号"] == "13900008888"
    assert cert_fields["通讯地址"] == "审批变更后新地址88号"
    assert cert_fields["身份证号"] == "500101199001018888"

    # Flow 3: 合同场景渲染字段
    entity_cfg = ContractSigningEntityConfig.objects.create(
        company=org_ctx.company,
        fadada_corp_open_id="corp_pci",
        default_seal_id="seal_pci",
        legal_representative="法人甲",
        registered_address="公司注册地址",
        contact_phone="023-60000000",
        is_enabled=True,
    )
    tpl = ContractTemplate.objects.create(
        code="tpl_pci_scenario",
        name="换签模板",
        contract_type="LABOR_CONTRACT",
        status="PUBLISHED",
    )
    ver = ContractTemplateVersion.objects.create(
        template=tpl,
        version_no=1,
        source_file_path="hr/contract-templates/test.docx",
        file_name="test.docx",
        file_sha256="1" * 64,
        declared_variables=["员工姓名", "手机号", "身份证号", "通讯地址"],
        default_term_config_snapshot={"term_type": "fixed", "contract_years": 3},
    )
    tpl.current_version = ver
    tpl.save(update_fields=["current_version"])
    scenario_plan = _build_cross_company_doc_plan(
        doc_role="NEW_CONTRACT",
        contract_category="MAIN",
        person=person,
        company=org_ctx.company,
        entity_cfg=entity_cfg,
        template=tpl,
        new_starts_on=date(2026, 6, 1),
        contact=dispatch_contact,
        overrides={},
    )
    assert scenario_plan["resolved_fields"]["手机号"] == "13900008888"
    assert scenario_plan["resolved_fields"]["通讯地址"] == "审批变更后新地址88号"
    assert scenario_plan["resolved_fields"]["身份证号"] == "500101199001018888"

    # Flow 4: 续签签署 signing_context (最新 phone/address/identity_number，保留 school/major/bank)
    renewal_ctx = signing_context(person, {}, "REN-REF-1", require_company=False)
    assert renewal_ctx["materials"]["phone"] == "13900008888"
    assert renewal_ctx["materials"]["address"] == "审批变更后新地址88号"
    assert renewal_ctx["materials"]["identity_number"] == "500101199001018888"
    assert renewal_ctx["materials"]["school"] == "西南测试大学"
    assert renewal_ctx["materials"]["major"] == "软件工程"
    assert renewal_ctx["materials"]["bank_account"] == "6225880000001234"

    # Flow 5: 发薪结算供数 payroll_closing_people
    closing = payroll_closing_people([person.pk], as_of=date(2026, 6, 1))
    assert closing[person.pk]["phone"] == "13900008888"

    # Flow 6: 人员档案页 person_dossier（无入职材料但有 PayrollPersonIdentity，受敏感权限门禁控制）
    activate_granular_permissions()
    no_intake_person = _create_person(org_ctx, emp_no="MCE910011", name="钱仅证件")
    payroll_services.save_person_identity(
        person_id=no_intake_person.pk,
        id_number="500101199304047777",
        actor=org_ctx.actor,
    )
    reviewer_user, reviewer_person = create_ready_actor(settings, suffix="pci-rev")
    grant_operation(reviewer_person, "hr.review_onboarding_materials", "all")

    # Without hr.view_person_sensitive_profile: must NOT expose identity_number
    denied_dossier = person_dossier(reviewer_user, no_intake_person.pk)
    assert denied_dossier["state"] == "NOT_CONNECTED"

    # With hr.view_person_sensitive_profile: default dossier returns masked identity_number only
    grant_operation(reviewer_person, "hr.view_person_sensitive_profile", "all")
    allowed_dossier = person_dossier(reviewer_user, no_intake_person.pk)
    assert allowed_dossier["state"] == "AVAILABLE"
    assert allowed_dossier["values"]["identity_number"] == "**************7777"


def test_sync_person_identity_from_hr_and_registration_and_correction_hooks(
    org_ctx, identity_keys, monkeypatch
):
    person = _create_person(org_ctx, emp_no="MCE910020", name="孙同步")

    # Invalid / empty ID skipped safely
    assert (
        sync_person_identity_from_hr(person_id=person.pk, id_number="", actor=org_ctx.actor)
        is False
    )
    assert (
        sync_person_identity_from_hr(person_id=person.pk, id_number="bad!", actor=org_ctx.actor)
        is False
    )
    assert not PayrollPersonIdentity.objects.filter(person=person).exists()

    # Initial write succeeds
    assert (
        sync_person_identity_from_hr(
            person_id=person.pk,
            id_number="500101199505051111",
            actor=org_ctx.actor,
            overwrite=False,
        )
        is True
    )
    row = PayrollPersonIdentity.objects.get(person=person)
    assert payroll_services.decrypt_id_number(row) == "500101199505051111"

    # overwrite=False does NOT overwrite existing finance/HR maintained record
    assert (
        sync_person_identity_from_hr(
            person_id=person.pk,
            id_number="500101199505052222",
            actor=org_ctx.actor,
            overwrite=False,
        )
        is False
    )
    row.refresh_from_db()
    assert payroll_services.decrypt_id_number(row) == "500101199505051111"

    # overwrite=True updates encrypted master
    assert (
        sync_person_identity_from_hr(
            person_id=person.pk,
            id_number="500101199505053333",
            actor=org_ctx.actor,
            overwrite=True,
        )
        is True
    )
    row.refresh_from_db()
    assert payroll_services.decrypt_id_number(row) == "500101199505053333"

    # Formal onboarding registration (_create_profile) automatically writes PayrollPersonIdentity
    manager = _create_person(org_ctx, emp_no="MCE910021", name="经理甲")
    from modules.organization.models import WorkLocation

    work_loc = WorkLocation.objects.create(
        code="WL-PCI",
        name="重庆测试办公点",
        status=WorkLocation.Status.IN_USE,
        validity_mode=WorkLocation.Mode.ALWAYS_ENABLED,
        creation_key=uuid4(),
        created_by=org_ctx.actor,
    )
    source_key = f"feishu-candidate:{'9' * 64}:reg-1"
    candidate = Candidate.objects.create(source_key=source_key, status="ACTIVE")
    CandidateSourceRecord.objects.create(
        candidate=candidate,
        source="9" * 64,
        record_id="reg-1",
        disposition=CandidateSourceRecord.Disposition.INTERNAL,
        snapshot={"name": "周建档", "recruitment_number": "REC-REG-1"},
    )
    reservation = CandidateNumberReservation.objects.create(
        employee_no="MCE910022",
        sequence=910022,
        source_key=source_key,
    )
    onboarding_row = PendingOnboarding.objects.create(
        status="ACTIVE",
        details={
            "formal_candidate_source": source_key,
            "recruitment_number": "REC-REG-1",
            "employee_no": "MCE910022",
            "preparation": {"employment_type": "FULL_TIME"},
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="reg-sub-1",
        recruitment_number="REC-REG-1",
        candidate=candidate,
        onboarding=onboarding_row,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    submission = OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        recruitment_number="REC-REG-1",
        token_digest="7" * 64,
        issued_by=org_ctx.actor,
        expires_at=timezone.now() + timedelta(days=5),
        receipt=receipt,
        submitted_at=timezone.now(),
        materials={"name": "周建档", "identity_number": "500101199606064444"},
    )
    facts = SimpleNamespace(
        candidate=candidate,
        reservation=reservation,
        submission=submission,
        targets={
            "department": org_ctx.dept,
            "position": org_ctx.position,
            "manager": manager,
            "work_location": work_loc,
        },
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.formal_onboarding_registration._visible_onboarding_people",
        lambda actor: Person.objects.all(),
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.formal_onboarding_registration.confirmed_candidate_dates",
        lambda cand: date(2026, 2, 1),
        raising=False,
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.personnel_summary.confirmed_candidate_dates",
        lambda cand: date(2026, 2, 1),
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.formal_onboarding_signing.consume_stored_signature",
        lambda row: None,
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.work_experience.carry_candidate_work_experience",
        lambda cand, pid: None,
    )
    new_pid = _create_profile(onboarding_row, org_ctx.actor, facts)
    reg_identity = PayrollPersonIdentity.objects.get(person_id=new_pid)
    assert payroll_services.decrypt_id_number(reg_identity) == "500101199606064444"

    # Onboarding material correction of identity_number syncs with overwrite=True when bound
    monkeypatch.setattr(
        "modules.hr.use_cases.onboarding_material_corrections._block_reason",
        lambda intake, cand, *, category=PERSONAL, lock=False: "",
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.onboarding_material_corrections._in_correction_scope",
        lambda actor, intake, cand, category: True,
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.onboarding_material_corrections.permits_material_review",
        lambda actor: True,
    )
    payload = SimpleNamespace(
        expected_version=submission.contact_version,
        request_id=uuid4(),
        reason="核对身份证件原件后更正",
        changes={"identity_number": "500101199606065555"},
    )
    correct_material(org_ctx.actor, submission.pk, payload, category=PERSONAL)
    reg_identity.refresh_from_db()
    assert payroll_services.decrypt_id_number(reg_identity) == "500101199606065555"


def test_backfill_person_identity_command_dry_run_apply_idempotent_and_no_pii(
    org_ctx, identity_keys, monkeypatch
):
    # Person A: already has encrypted master matching intake
    p_existing = _create_person(org_ctx, emp_no="MCE920001", name="秘密姓名甲")
    _bind_verified_intake(
        p_existing,
        org_ctx.actor,
        phone="13892000001",
        identity_number="500101199001010001",
        seq=820001,
    )
    payroll_services.save_person_identity(
        person_id=p_existing.pk,
        id_number="500101199001010001",
        actor=org_ctx.actor,
    )

    # Person B: backfillable from verified intake
    p_intake = _create_person(org_ctx, emp_no="MCE920002", name="秘密姓名乙")
    intake_b = _bind_verified_intake(
        p_intake,
        org_ctx.actor,
        phone="13892000002",
        identity_number="500101199001010002",
        seq=820002,
    )

    # Person C: backfillable from Feishu roster snapshot
    p_roster = _create_person(org_ctx, emp_no="MCE920003", name="秘密姓名丙")

    # Person D: missing everywhere
    _create_person(org_ctx, emp_no="MCE920004", name="秘密姓名丁")

    # Person E: conflict between intake and roster
    p_conflict = _create_person(org_ctx, emp_no="MCE920005", name="秘密姓名戊")
    _bind_verified_intake(
        p_conflict,
        org_ctx.actor,
        phone="13892000005",
        identity_number="500101199001010005",
        seq=820005,
    )

    roster_map = {
        p_roster.pk: {
            "fields": {"身份证号": "500101199001010003", "联系电话": "13892000003"},
            "source_record_id": "rec_c",
            "mapping_digest": "1" * 64,
            "read_at": timezone.now().isoformat(),
        },
        p_conflict.pk: {
            "fields": {"身份证号": "500101199001019995", "联系电话": "13892000005"},
            "source_record_id": "rec_e",
            "mapping_digest": "1" * 64,
            "read_at": timezone.now().isoformat(),
        },
    }
    monkeypatch.setattr(
        "modules.integration.services.personnel_contract_source",
        lambda pid: roster_map.get(pid),
    )

    # 1. Dry-run (default)
    dry_out = StringIO()
    call_command("backfill_person_identity", "--dry-run", stdout=dry_out)
    dry_text = dry_out.getvalue()
    assert "mode=dry-run" in dry_text
    assert "existing=1 backfillable=2 missing=1 conflicts=1 applied=0" in dry_text
    for secret in (
        "秘密姓名甲",
        "秘密姓名乙",
        "秘密姓名丙",
        "秘密姓名丁",
        "秘密姓名戊",
        "13892000001",
        "13892000002",
        "13892000003",
        "13892000005",
        "500101199001010001",
        "500101199001010002",
        "500101199001010003",
        "500101199001010005",
        "500101199001019995",
    ):
        assert secret not in dry_text
    assert not PayrollPersonIdentity.objects.filter(person=p_intake).exists()
    assert not PayrollPersonIdentity.objects.filter(person=p_roster).exists()

    # 2. Apply
    apply_out = StringIO()
    call_command("backfill_person_identity", "--apply", stdout=apply_out)
    apply_text = apply_out.getvalue()
    assert "mode=apply" in apply_text
    assert "existing=1 backfillable=2 missing=1 conflicts=1 applied=2" in apply_text
    assert (
        payroll_services.decrypt_id_number(PayrollPersonIdentity.objects.get(person=p_intake))
        == "500101199001010002"
    )
    assert (
        payroll_services.decrypt_id_number(PayrollPersonIdentity.objects.get(person=p_roster))
        == "500101199001010003"
    )
    assert not PayrollPersonIdentity.objects.filter(person=p_conflict).exists()
    # Original onboarding intake JSON untouched
    intake_b.refresh_from_db()
    assert intake_b.materials["identity_number"] == "500101199001010002"
    for secret in ("秘密姓名乙", "500101199001010002", "500101199001010003"):
        assert secret not in apply_text

    # 3. Re-running --apply is idempotent
    rerun_out = StringIO()
    call_command("backfill_person_identity", "--apply", stdout=rerun_out)
    assert "existing=3 backfillable=0 missing=1 conflicts=1 applied=0" in rerun_out.getvalue()


def test_graceful_degradation_when_encryption_keys_unconfigured(org_ctx, settings):
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = ""
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = ""

    person = _create_person(org_ctx, emp_no="MCE930001", name="无密钥员工")
    _bind_verified_intake(
        person,
        org_ctx.actor,
        phone="13893000001",
        address="无密钥地址",
        identity_number="500101199707071234",
        seq=830001,
    )

    assert (
        sync_person_identity_from_hr(
            person_id=person.pk,
            id_number="500101199707071234",
            actor=org_ctx.actor,
            overwrite=True,
        )
        is False
    )
    assert not PayrollPersonIdentity.objects.filter(person=person).exists()

    resolved = resolve_person_contact_identity(person=person)
    assert resolved == {
        "mobile": "13893000001",
        "address": "无密钥地址",
        "id_number": "500101199707071234",
    }
    assert resolve_people_contact_identities([person.pk])[person.pk] == resolved

    # --dry-run still works without keys; --apply fails cleanly
    out = StringIO()
    call_command("backfill_person_identity", "--dry-run", stdout=out)
    assert "backfillable=1" in out.getvalue()

    with pytest.raises(CommandError):
        call_command("backfill_person_identity", "--apply")
