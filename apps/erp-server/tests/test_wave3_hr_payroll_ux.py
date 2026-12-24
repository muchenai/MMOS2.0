import csv
import io
import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import Person
from modules.hr.use_cases import training_subsidy as training_subsidy_uc
from modules.iam.models import FeishuIdentity
from modules.integration import models as integration_models
from modules.integration.use_cases.approval_execution_policy import approval_execution_jobs
from modules.organization.models import Organization
from modules.payroll import models as payroll_models
from modules.payroll import services as payroll_services
from modules.payroll.use_cases.payroll_identity import save_person_identity
from modules.payroll.use_cases.payroll_profiles import export_payroll_profiles_csv

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _wave3_crypto_settings(settings):
    settings.HR_BANK_ACCOUNT_ENCRYPTION_KEYS = {"test-v1": Fernet.generate_key().decode()}
    settings.HR_BANK_ACCOUNT_ACTIVE_KEY = "test-v1"
    settings.HR_BANK_ACCOUNT_LOOKUP_KEY = "synthetic-wave3-bank-lookup-000000"
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"test-v1": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "test-v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "synthetic-wave3-id-lookup-00000000"


def _login_client(actor) -> Client:
    client = Client()
    client.force_login(actor)
    identity = FeishuIdentity.objects.get(user=actor)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


def _ensure_entity() -> payroll_models.PayrollEntity:
    entity, _ = payroll_models.PayrollEntity.objects.get_or_create(
        code="WAVE3_ENT",
        defaults={"name": "波次三测试主体"},
    )
    return entity


def test_wave3_reveal_sensitive_sets_headers_guards_social_perm_and_audit(settings):
    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="w3-reveal")
    company = attach_company_fixture(actor_person)
    entity = _ensure_entity()

    target = Person.objects.create(
        name="仅参保员工",
        employee_no="W3-SS-01",
        company=company,
        employment_status="EMPLOYED",
    )
    ordinary = Person.objects.create(
        name="无档普通员工",
        employee_no="W3-ORD-01",
        company=company,
        employment_status="EMPLOYED",
    )
    payroll_models.PayrollSocialSecurityProfile.objects.create(
        person=target,
        payroll_entity=entity,
        city="重庆",
        status=payroll_models.PayrollSocialSecurityProfile.Status.INSURED,
    )
    plain_id = "500101199501011234"
    save_person_identity(person_id=target.pk, id_number=plain_id, actor=actor)
    save_person_identity(person_id=ordinary.pk, id_number="500101199601011234", actor=actor)

    client = _login_client(actor)
    url = f"/api/v1/payroll/profiles/{target.pk}/sensitive/reveal"

    # Without export_sensitive_payroll -> 403 (even on non-existent person_id)
    denied = client.post(
        url,
        json.dumps({"fields": ["id_number"], "reason": "核对社保身份证号"}),
        content_type="application/json",
    )
    assert denied.status_code == 403
    denied_missing = client.post(
        "/api/v1/payroll/profiles/999999/sensitive/reveal",
        json.dumps({"fields": ["id_number"], "reason": "越权探测"}),
        content_type="application/json",
    )
    assert denied_missing.status_code == 403

    # Grant sensitive export WITHOUT payroll.view_social_security -> 404 on SS-only enrollee
    grant_operation(actor_person, "payroll.view_salary_profiles")
    grant_operation(actor_person, "payroll.export_sensitive_payroll")
    no_social_perm = client.post(
        url,
        json.dumps({"fields": ["id_number"], "reason": "无社保权查看纯社保参保人"}),
        content_type="application/json",
    )
    assert no_social_perm.status_code == 404

    # Grant payroll.view_social_security -> id_number-only reveal succeeds with security headers
    grant_operation(actor_person, "payroll.view_social_security")
    resp = client.post(
        url,
        json.dumps({"fields": ["id_number"], "reason": "核对社保增员证件号"}),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.content
    assert resp["Cache-Control"] == "private, no-store"
    assert resp["X-Content-Type-Options"] == "nosniff"
    body = resp.json()
    assert body["id_number_plain"] == plain_id
    assert body["bank_card_plain"] is None

    # Audit log must record social security object_type with zero plaintext ID number
    log = payroll_models.PayrollSensitiveAuditLog.objects.get(pk=body["audit_log_id"])
    assert log.action == "payroll_sensitive.revealed"
    assert log.object_type == "payroll_social_security_profile"
    assert log.person_id == target.pk
    assert plain_id not in json.dumps(log.detail_json, ensure_ascii=False)
    assert plain_id not in (log.reason or "")

    # Ordinary person without salary or social profile -> 404
    ord_resp = client.post(
        f"/api/v1/payroll/profiles/{ordinary.pk}/sensitive/reveal",
        json.dumps({"fields": ["id_number"], "reason": "尝试查无档员工"}),
        content_type="application/json",
    )
    assert ord_resp.status_code == 404

    # bank_card reveal still requires PayrollPersonProfile (404)
    bank_resp = client.post(
        url,
        json.dumps({"fields": ["bank_card"], "reason": "尝试查看发薪卡"}),
        content_type="application/json",
    )
    assert bank_resp.status_code == 404


def test_wave3_export_payroll_profiles_csv_maps_all_six_enums_to_chinese(settings):
    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="w3-csv")
    company = attach_company_fixture(actor_person)
    grant_operation(actor_person, "payroll.view_salary_profiles")
    grant_operation(actor_person, "payroll.manage_salary_profiles")
    grant_operation(actor_person, "payroll.export_sensitive_payroll")

    entity = _ensure_entity()
    emp = Person.objects.create(
        name="导出中文枚举员",
        employee_no="W3-CSV-01",
        company=company,
        employment_status="EMPLOYED",
    )
    payroll_services.create_payroll_profile(
        actor,
        person_id=emp.pk,
        effective_from=date(2026, 1, 1),
        payroll_entity_id=entity.pk,
        tax_type="WAGES_SALARIES",
        salary_line="PROJECT",
        p_amount=Decimal("5000.00"),
        p_unit="MONTHLY",
        a_amount=Decimal("100.00"),
        a_unit="DAILY",
        m_amount=Decimal("0.00"),
        m_unit="MONTHLY",
    )

    exported = export_payroll_profiles_csv(
        actor,
        reason="核对中文枚举导出",
        person_ids=[emp.pk],
        include_plaintext=False,
    )
    csv_text = exported["content_csv"].lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(rows) == 2
    data_row = rows[1]
    assert data_row[3] == "在职"
    assert data_row[5] == "工资薪金"
    assert data_row[6] == "项目线"
    assert data_row[8] == "元/月"
    assert data_row[10] == "元/天"
    assert data_row[12] == "元/月"
    for raw_enum in ("EMPLOYED", "WAGES_SALARIES", "PROJECT", "MONTHLY", "DAILY"):
        assert raw_enum not in data_row


def test_wave3_resigned_attendance_import_rejects_out_of_bounds_with_400(settings):
    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="w3-resign")
    company = attach_company_fixture(actor_person)
    grant_operation(actor_person, "payroll.view_salary_profiles")
    grant_operation(actor_person, "payroll.manage_salary_profiles")
    grant_operation(actor_person, "payroll.view_attendance_fusion")
    grant_operation(actor_person, "payroll.manage_attendance_fusion")

    entity = _ensure_entity()
    emp = Person.objects.create(
        name="离职超限校验员",
        employee_no="W3-RES-01",
        company=company,
        employment_status="LEFT",
    )
    payroll_services.create_payroll_profile(
        actor,
        person_id=emp.pk,
        effective_from=date(2026, 1, 1),
        payroll_entity_id=entity.pk,
        salary_line="FUNCTIONAL",
    )

    def _csv_bytes(days: str, hours: str) -> bytes:
        return (
            "员工编号,姓名,工作日出勤天数,加班时长(小时),年假\n"
            f"{emp.employee_no},{emp.name},{days},{hours},0\n"
        ).encode("utf-8-sig")

    for bad_days, bad_hours, expected_hint in [
        ("31.001", "0", "0 至 31"),
        ("32", "0", "0 至 31"),
        ("-1", "0", "0 至 31"),
        ("999999999999999", "0", "0 至 31"),
        ("20", "744.001", "0 至 744"),
        ("20", "745", "0 至 744"),
        ("20", "-0.5", "0 至 744"),
        ("20", "999999999999999", "0 至 744"),
    ]:
        with pytest.raises(HttpError) as exc:
            payroll_services.import_resigned_functional_attendance(
                actor,
                month="2026-11",
                filename="bad.csv",
                raw_bytes=_csv_bytes(bad_days, bad_hours),
            )
        assert exc.value.status_code == 400
        assert expected_hint in str(exc.value.message)

    # HTTP endpoint returns 400 cleanly for out-of-bounds values
    client = _login_client(actor)
    http_bad_days = client.post(
        "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
        {
            "file": SimpleUploadedFile(
                "bad_days.csv", _csv_bytes("31.001", "0"), content_type="text/csv"
            )
        },
    )
    assert http_bad_days.status_code == 400
    http_bad_hours = client.post(
        "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
        {
            "file": SimpleUploadedFile(
                "bad_hours.csv", _csv_bytes("10", "744.001"), content_type="text/csv"
            )
        },
    )
    assert http_bad_hours.status_code == 400

    # NaN is handled safely as format error (not 500)
    nan_res = payroll_services.import_resigned_functional_attendance(
        actor,
        month="2026-11",
        filename="nan.csv",
        raw_bytes=_csv_bytes("NaN", "0"),
    )
    assert nan_res["error_count"] == 1
    assert nan_res["matched_count"] == 0

    # Boundary values (0 / 0 and 31 / 744) must pass cleanly
    for valid_days, valid_hours in [("0", "0"), ("31", "744")]:
        ok = payroll_services.import_resigned_functional_attendance(
            actor,
            month="2026-11",
            filename="boundary.csv",
            raw_bytes=_csv_bytes(valid_days, valid_hours),
        )
        assert ok["matched_count"] == 1
        assert ok["error_count"] == 0


def test_wave3_approval_execution_jobs_invariants_and_exists_search(settings):
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(integration_models.IntegrationSyncBatch),
        codename="view_approval_events",
        defaults={"name": "查看人事审批"},
    )
    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="w3-jobs")
    company = attach_company_fixture(actor_person)
    other_company = Organization.objects.create(
        organization_code="W3-OTHER-CO",
        organization_name="跨公司主体",
        organization_type="COMPANY",
    )
    grant_operation(actor_person, "integration.configure_hr_approvals")
    grant_operation(actor_person, "integration.view_approval_events")
    grant_operation(actor_person, "hr.view_people")

    settings.FEISHU_HR_APP_ID = "w3-hr-app"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]

    tenant = integration_models.FeishuTenant.objects.create(tenant_key="test-tenant")
    config = integration_models.FeishuSyncConfig.objects.create(
        app_id="w3-hr-app",
        tenant=tenant,
        company=company,
        read_enabled=True,
        version=3,
    )
    policy = integration_models.ApprovalExecutionPolicy.objects.create(
        config=config,
        enabled=False,
        enabled_types=["PROBATION_CONVERSION"],
        started_at=timezone.now() - timedelta(days=1),
        valid_until=timezone.now() + timedelta(days=30),
    )

    # 1. Valid bound internal person in same company
    subject = Person.objects.create(
        name="张小三",
        employee_no="W3-JOB-88",
        company=company,
        employment_status="EMPLOYED",
    )
    mapping = integration_models.FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=subject,
        open_id="ou_w3_job_subject",
        employee_no_snapshot=subject.employee_no,
    )
    integration_models.ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-W3-VALID",
        approval_code="APPR-W3-PROBATION",
        state="PENDING",
    )
    integration_models.ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="INST-W3-VALID",
        approval_code="APPR-W3-PROBATION",
        serial_number="202612230088",
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
    )

    # 2. Stale config_version metadata -> must NOT leak serial/name/employee_no
    integration_models.ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-W3-STALE-CFG",
        approval_code="APPR-W3-PROBATION",
        state="PENDING",
    )
    integration_models.ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version - 1,
        instance_code="INST-W3-STALE-CFG",
        approval_code="APPR-W3-PROBATION",
        serial_number="202612239901",
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
    )

    # 3. Stale mapping_version metadata -> must NOT leak bound person name
    stale_person = Person.objects.create(
        name="旧版本员工",
        employee_no="W3-STALE-MAP",
        company=company,
        employment_status="EMPLOYED",
    )
    stale_mapping = integration_models.FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=stale_person,
        open_id="ou_w3_stale_map",
        employee_no_snapshot=stale_person.employee_no,
        version=5,
    )
    integration_models.ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-W3-STALE-MAP",
        approval_code="APPR-W3-PROBATION",
        state="PENDING",
    )
    integration_models.ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="INST-W3-STALE-MAP",
        approval_code="APPR-W3-PROBATION",
        serial_number="202612239902",
        person_mapping=stale_mapping,
        mapping_version=4,
        status="READ",
    )

    # 4. Cross-company person mapping -> must NOT leak cross-company person name
    cross_person = Person.objects.create(
        name="跨公司敏感人",
        employee_no="W3-CROSS-99",
        company=other_company,
        employment_status="EMPLOYED",
    )
    cross_mapping = integration_models.FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=cross_person,
        open_id="ou_w3_cross",
        employee_no_snapshot=cross_person.employee_no,
    )
    integration_models.ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-W3-CROSS",
        approval_code="APPR-W3-PROBATION",
        state="PENDING",
    )
    integration_models.ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="INST-W3-CROSS",
        approval_code="APPR-W3-PROBATION",
        serial_number="202612239903",
        person_mapping=cross_mapping,
        mapping_version=cross_mapping.version,
        status="READ",
    )

    # 5. Unmatched metadata with subject_ref_name and empty employee_no -> normalized to None
    integration_models.ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-W3-UNMATCHED",
        approval_code="APPR-W3-PROBATION",
        state="PENDING",
    )
    integration_models.ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="INST-W3-UNMATCHED",
        approval_code="APPR-W3-PROBATION",
        serial_number="202612239904",
        subject_ref_name="待匹配原单人",
        subject_ref_employee_no="",
        status="READ",
    )

    # Valid bound job matches by serial, name, employee_no
    for keyword in ("202612230088", "张小三", "W3-JOB-88"):
        res = approval_execution_jobs(actor, config.pk, q=keyword)
        assert res["total"] == 1
        item = res["items"][0]
        assert item["instance_code"] == "INST-W3-VALID"
        assert item["serial_number"] == "202612230088"
        assert item["person_name"] == "张小三"
        assert item["employee_no"] == "W3-JOB-88"

    # Stale config_version, stale mapping_version, cross-company must NOT leak via search/listing
    assert approval_execution_jobs(actor, config.pk, q="202612239901")["total"] == 0
    assert approval_execution_jobs(actor, config.pk, q="旧版本员工")["total"] == 0
    assert approval_execution_jobs(actor, config.pk, q="跨公司敏感人")["total"] == 0

    all_jobs = {
        item["instance_code"]: item for item in approval_execution_jobs(actor, config.pk)["items"]
    }
    assert all_jobs["INST-W3-STALE-CFG"]["serial_number"] is None
    assert all_jobs["INST-W3-STALE-CFG"]["person_name"] is None
    assert all_jobs["INST-W3-STALE-MAP"]["person_name"] is None
    assert all_jobs["INST-W3-STALE-MAP"]["employee_no"] is None
    assert all_jobs["INST-W3-CROSS"]["person_name"] is None
    assert all_jobs["INST-W3-CROSS"]["employee_no"] is None
    assert all_jobs["INST-W3-UNMATCHED"]["person_name"] == "待匹配原单人"
    assert all_jobs["INST-W3-UNMATCHED"]["employee_no"] is None


def test_wave3_training_subsidy_revision_populates_actor_name(settings, monkeypatch):
    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="w3-sub")
    attach_company_fixture(actor_person)
    actor_person.name = "核定人事甲"
    actor_person.save(update_fields=["name"])
    monkeypatch.setattr(training_subsidy_uc, "can_view_amount", lambda _actor: True)
    monkeypatch.setattr(
        training_subsidy_uc.payroll,
        "read_training_subsidies",
        lambda facts, include_amount=False: {
            999: {
                "basis": "corrected",
                "days": Decimal("2.0"),
                "amount": 160,
                "updated_at": timezone.now().isoformat(),
                "revisions": [
                    {
                        "actor_id": actor.pk,
                        "reason": "手工复核培训天数",
                        "before_days": "1.0",
                        "after_days": "2.0",
                        "before_amount": 80,
                        "after_amount": 160,
                        "created_at": timezone.now().isoformat(),
                    }
                ],
            }
        },
    )

    details = {
        "local_training": {
            "day_1": {
                "outcome": "eliminated",
                "subsidy_days": "2.0",
                "subsidy_correction_reason": "手工复核培训天数",
            }
        }
    }
    projections = training_subsidy_uc.subsidy_projections(actor, {999: details})
    proj = projections[999]
    assert proj["money"] is not None
    assert len(proj["money"]["history"]) == 1
    assert proj["money"]["history"][0]["actor_name"] == "核定人事甲"
