"""Trusted Feishu source verification & options tests for historical person backfill."""

import pytest
from tests import test_organization_assignment_api as assignment_api

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig, FeishuTenant
from modules.integration.use_cases import historical_person_source

from . import test_company_assignment as assignments

pytestmark = pytest.mark.django_db
_roster = pytest.fixture(name="roster")(assignments.roster.__wrapped__)
_client = pytest.fixture(name="_admin_client")(assignment_api.admin_client.__wrapped__)


def _personnel_source_config():
    anchors = {
        "employee_no": "fld_emp",
        "recruitment_number": "fld_rec",
        "personnel_stage": "fld_stage",
        "employment_status": "fld_status",
        "attendance_status": "fld_att",
        "feishu_user": "fld_user",
        "personal_feishu_account": "fld_personal",
        "id_card": "fld_idcard",
    }
    fields = {
        "员工编号": "fld_emp",
        "招聘入职编号": "fld_rec",
        "人员阶段": "fld_stage",
        "在职状态": "fld_status",
        "考勤状态": "fld_att",
        "飞书账号": "fld_user",
        "个人飞书帐号": "fld_personal",
        "身份证号": "fld_idcard",
        "姓名": "fld_name",
        "入职日期": "fld_hire",
        "用工类型": "fld_etype",
        "部门": "fld_dept",
        "岗位": "fld_pos",
    }
    for i in range(len(fields), 108):
        fields[f"扩展字段{i}"] = f"fld_extra_{i}"
    return {
        "tenant_key": "tenant-historical-test",
        "base_id": "base_hist_001",
        "table_id": "tbl_hist_001",
        "view_id": "vew_hist_001",
        "anchor_fields": anchors,
        "fields": fields,
    }


def _configure_source(settings):
    settings.FEISHU_PERSONNEL_SOURCE = _personnel_source_config()
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "secret_hr_test"


def test_historical_check_returns_unready_when_source_not_configured(
    _admin_client, roster, settings
):
    settings.FEISHU_PERSONNEL_SOURCE = {}
    response = _admin_client.get(
        "/api/v1/hr/historical-person-check", {"employee_no": "MCE00000901"}
    )
    assert response.status_code == 200, response.content
    assert response.json() == {
        "already_recorded": False,
        "source_ready": False,
        "source_evidence": None,
    }


def test_historical_options_returns_active_companies_departments_and_positions(
    _admin_client, roster
):
    response = _admin_client.get("/api/v1/hr/historical-people/options")
    assert response.status_code == 200, response.content
    payload = response.json()
    assert any(c["id"] == roster.company.pk for c in payload["companies"])
    assert any(
        d["id"] == roster.first.pk and d["company_id"] == roster.company.pk
        for d in payload["departments"]
    )
    assert any(
        p["id"] == roster.position.pk and p["company_id"] == roster.company.pk
        for p in payload["positions"]
    )


def test_historical_check_preview_apply_with_verified_feishu_source(
    _admin_client, roster, settings, monkeypatch
):
    _configure_source(settings)
    tenant = FeishuTenant.objects.create(tenant_key="tenant-historical-test", name="测试租户")
    FeishuSyncConfig.objects.create(
        app_id="cli_hr_test",
        tenant=tenant,
        company=roster.company,
        read_enabled=True,
    )

    monkeypatch.setattr(
        historical_person_source,
        "read_personnel_record",
        lambda employee_no, **kwargs: {
            "source_record_id": "recHist901",
            "fields": {
                "员工编号": employee_no,
                "姓名": "历史在职老员工",
                "入职日期": "2023-05-08",
                "用工类型": "全职",
                "在职状态": "在职",
                "部门": "数据部",
                "岗位": "标注专员",
                "飞书账号": [{"id": "ou_hist_901", "name": "历史在职老员工"}],
            },
            "mapped_fields": 108,
        },
    )
    monkeypatch.setattr(
        historical_person_source,
        "_verify_contact",
        lambda user_id, **kwargs: (
            {
                "open_id": "ou_hist_901",
                "user_id": "uid_hist_901",
                "union_id": "on_hist_901",
                "employee_no": "MCE00000901",
            },
            "cli_hr_test",
        ),
    )

    check = _admin_client.get("/api/v1/hr/historical-person-check", {"employee_no": "MCE00000901"})
    assert check.status_code == 200, check.content
    check_data = check.json()
    assert check_data["already_recorded"] is False
    assert check_data["source_ready"] is True
    evidence = check_data["source_evidence"]
    assert evidence["status"] == "verified"
    assert evidence["source_reference"] == "feishu-personnel:recHist901"
    assert evidence["account_evidence_reference"] == "feishu-contact:ou_hist_901"
    assert evidence["name"] == "历史在职老员工"
    assert evidence["hire_date"] == "2023-05-08"
    assert evidence["employment_type"] == "FULL_TIME"
    assert evidence["department_name"] == "数据部"
    assert evidence["position_name"] == "标注专员"

    form_data = {
        "employee_no": "MCE00000901",
        "name": "历史在职老员工",
        "employment_type": "FULL_TIME",
        "company_id": roster.company.pk,
        "department_id": roster.first.pk,
        "position_id": roster.position.pk,
        "hire_date": "2023-05-08",
        "assignment_date": "2023-05-08",
        "source_reference": evidence["source_reference"],
        "account_evidence_reference": evidence["account_evidence_reference"],
        "confirmed_prelaunch_employment": True,
    }

    # Forged source_reference must be rejected with 409.
    forged = _admin_client.post(
        "/api/v1/hr/historical-people/preview",
        {**form_data, "source_reference": "feishu-personnel:recFake"},
        content_type="application/json",
    )
    assert forged.status_code == 409

    # Mismatched name must be rejected with 409.
    wrong_name = _admin_client.post(
        "/api/v1/hr/historical-people/preview",
        {**form_data, "name": "冒名顶替"},
        content_type="application/json",
    )
    assert wrong_name.status_code == 409

    # Valid preview and apply succeed and link FeishuPersonMapping.
    preview_res = _admin_client.post(
        "/api/v1/hr/historical-people/preview", form_data, content_type="application/json"
    )
    assert preview_res.status_code == 200, preview_res.content
    preview = preview_res.json()

    apply_res = _admin_client.post(
        "/api/v1/hr/historical-people",
        {**form_data, "preview_token": preview["preview_token"]},
        content_type="application/json",
    )
    assert apply_res.status_code == 200, apply_res.content
    result = apply_res.json()

    person = Person.objects.get(pk=result["person_id"])
    assert person.employee_no == "MCE00000901"
    assert person.name == "历史在职老员工"
    assert person.employment_status == "EMPLOYED"
    assert EmploymentAssignment.objects.filter(pk=result["assignment_id"], person=person).exists()
    assert BusinessOperation.objects.filter(
        action="person.historical_imported", object_id=person.pk
    ).exists()
    mapping = FeishuPersonMapping.objects.get(person=person)
    assert mapping.open_id == "ou_hist_901"
    assert mapping.user_id == "uid_hist_901"


@pytest.mark.parametrize(
    "scenario,expected_status",
    [
        ("not_found", "not_found"),
        ("ambiguous", "ambiguous"),
        ("resigned", "inactive_in_source"),
        ("no_account", "account_missing"),
        ("emp_mismatch", "account_mismatch"),
    ],
)
def test_historical_source_rejects_unverified_records(
    _admin_client, roster, settings, monkeypatch, scenario, expected_status
):
    _configure_source(settings)

    def fake_read(employee_no, **kwargs):
        if scenario == "not_found":
            raise ValueError("personnel_record_not_found")
        if scenario == "ambiguous":
            raise ValueError("personnel_record_ambiguous")
        return {
            "source_record_id": "recBad001",
            "fields": {
                "员工编号": employee_no,
                "姓名": "异常人员",
                "在职状态": "已离职" if scenario == "resigned" else "在职",
                "飞书账号": [] if scenario == "no_account" else [{"id": "ou_bad_1"}],
            },
            "mapped_fields": 108,
        }

    monkeypatch.setattr(historical_person_source, "read_personnel_record", fake_read)
    monkeypatch.setattr(
        historical_person_source,
        "_verify_contact",
        lambda user_id, **kwargs: (
            {
                "open_id": "ou_bad_1",
                "user_id": "uid_bad_1",
                "employee_no": "MCE00009999" if scenario == "emp_mismatch" else "MCE00000902",
            },
            "cli_hr_test",
        ),
    )

    check = _admin_client.get("/api/v1/hr/historical-person-check", {"employee_no": "MCE00000902"})
    assert check.status_code == 200, check.content
    evidence = check.json()["source_evidence"]
    assert evidence["status"] == expected_status
    assert evidence["issue"]

    preview = _admin_client.post(
        "/api/v1/hr/historical-people/preview",
        {
            "employee_no": "MCE00000902",
            "name": "异常人员",
            "employment_type": "FULL_TIME",
            "company_id": roster.company.pk,
            "department_id": roster.first.pk,
            "position_id": roster.position.pk,
            "hire_date": "2023-01-01",
            "assignment_date": "2023-01-01",
            "source_reference": "feishu-personnel:recBad001",
            "account_evidence_reference": "feishu-contact:ou_bad_1",
            "confirmed_prelaunch_employment": True,
        },
        content_type="application/json",
    )
    assert preview.status_code == 409


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("实习转全职", "FULL_TIME"),
        ("全职", "FULL_TIME"),
        ("在校实习生", "INTERN"),
        ("往届实习生", "INTERN"),
        ("兼职劳务", "PART_TIME"),
        ("劳务返聘", "REEMPLOYED"),
    ],
)
def test_extract_employment_type_maps_intern_to_full_time_as_full_time(raw_value, expected):
    assert historical_person_source._extract_employment_type({"用工类型": raw_value}) == expected


def test_historical_apply_still_records_person_when_mapping_link_conflicts(
    _admin_client, roster, settings, monkeypatch, caplog
):
    """A login identity that disagrees with the source account skips only the mapping."""
    import logging

    from modules.iam.models import FeishuIdentity, User

    _configure_source(settings)
    tenant = FeishuTenant.objects.create(tenant_key="tenant-historical-test", name="测试租户")
    FeishuSyncConfig.objects.create(
        app_id="cli_hr_test", tenant=tenant, company=roster.company, read_enabled=True
    )
    monkeypatch.setattr(
        historical_person_source,
        "read_personnel_record",
        lambda employee_no, **kwargs: {
            "source_record_id": "recHist902",
            "fields": {
                "员工编号": employee_no,
                "姓名": "历史在职老员工",
                "入职日期": "2023-05-08",
                "用工类型": "全职",
                "在职状态": "在职",
                "飞书账号": [{"id": "ou_hist_902", "name": "历史在职老员工"}],
            },
            "mapped_fields": 108,
        },
    )
    monkeypatch.setattr(
        historical_person_source,
        "_verify_contact",
        lambda user_id, **kwargs: (
            {"open_id": "ou_hist_902", "user_id": "uid_hist_902", "employee_no": "MCE00000902"},
            "cli_hr_test",
        ),
    )
    FeishuIdentity.objects.create(
        user=User.objects.create(username="hist-earlier-login"),
        app_id="cli_hr_test",
        tenant_key="tenant-historical-test",
        open_id="ou_login_elsewhere",
        employee_no="MCE00000902",
    )
    check = _admin_client.get("/api/v1/hr/historical-person-check", {"employee_no": "MCE00000902"})
    assert check.status_code == 200, check.content
    evidence = check.json()["source_evidence"]
    form_data = {
        "employee_no": "MCE00000902",
        "name": "历史在职老员工",
        "employment_type": "FULL_TIME",
        "company_id": roster.company.pk,
        "department_id": roster.first.pk,
        "position_id": roster.position.pk,
        "hire_date": "2023-05-08",
        "assignment_date": "2023-05-08",
        "source_reference": evidence["source_reference"],
        "account_evidence_reference": evidence["account_evidence_reference"],
        "confirmed_prelaunch_employment": True,
    }
    preview = _admin_client.post(
        "/api/v1/hr/historical-people/preview", form_data, content_type="application/json"
    )
    assert preview.status_code == 200, preview.content
    caplog.set_level(logging.WARNING, logger=historical_person_source.__name__)

    applied = _admin_client.post(
        "/api/v1/hr/historical-people",
        {**form_data, "preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )

    assert applied.status_code == 200, applied.content
    result = applied.json()
    person = Person.objects.get(pk=result["person_id"])
    assert EmploymentAssignment.objects.filter(pk=result["assignment_id"], person=person).exists()
    assert BusinessOperation.objects.filter(
        action="person.historical_imported", object_id=person.pk
    ).exists()
    assert not FeishuPersonMapping.objects.filter(person=person).exists()
    assert "reason=identity_mismatch" in caplog.text
