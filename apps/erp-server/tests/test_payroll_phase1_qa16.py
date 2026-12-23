"""MMOS 2.16.0 薪资一期 QA 16 项缺陷回归测试（后端 PRO-02 / PRO-03 / PRO-04/09 / PRO-06）。"""

from __future__ import annotations

import json
from datetime import date

import pytest
from cryptography.fernet import Fernet
from django.test import Client, override_settings

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity
from modules.organization.models import Organization, Position
from modules.payroll.models import PayrollEntity, PayrollProfileVersion

pytestmark = pytest.mark.django_db


def _encryption_settings():
    bank_key = Fernet.generate_key().decode()
    id_key = Fernet.generate_key().decode()
    return {
        "HR_BANK_ACCOUNT_ENCRYPTION_KEYS": {"v1": bank_key},
        "HR_BANK_ACCOUNT_ACTIVE_KEY": "v1",
        "HR_BANK_ACCOUNT_LOOKUP_KEY": "B" * 40,
        "PAYROLL_IDENTITY_ENCRYPTION_KEYS": {"v1": id_key},
        "PAYROLL_IDENTITY_ACTIVE_KEY": "v1",
        "PAYROLL_IDENTITY_LOOKUP_KEY": "I" * 40,
    }


def _client_for(user) -> Client:
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def _setup_fixture(settings):
    activate_granular_permissions()
    actor_user, actor_person = create_ready_actor(settings, suffix="qa16_payroll_admin")
    attach_company_fixture(actor_person)
    for code in (
        "payroll.view_payroll_entities",
        "payroll.manage_payroll_entities",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.change_payroll_bank_card",
        "payroll.export_sensitive_payroll",
    ):
        grant_operation(actor_person, code, scope="all")

    company, _ = Organization.objects.get_or_create(
        organization_code="QA16_MC",
        defaults={"organization_name": "沐晨总部", "organization_type": "COMPANY"},
    )
    dept, _ = Organization.objects.get_or_create(
        organization_code="QA16_DEPT",
        defaults={
            "organization_name": "标注交付部",
            "organization_type": "DEPARTMENT",
            "parent": company,
        },
    )
    pos, _ = Position.objects.get_or_create(
        position_code="QA16_POS",
        defaults={"position_name": "标注专员", "organization": dept},
    )
    entity = PayrollEntity.objects.get(code="MUCHEN")
    return _client_for(actor_user), company, dept, pos, entity


def _make_person(company, dept, pos, emp_no: str, name: str, status: str = "EMPLOYED") -> Person:
    person = Person.objects.create(
        employee_no=emp_no,
        name=name,
        employment_status=status,
        employment_type="FULL_TIME",
        company=company,
    )
    EmploymentAssignment.objects.create(
        person=person,
        company=company,
        organization=dept,
        position=pos,
        status="ACTIVE",
        effective_from=date(2026, 1, 1),
    )
    return person


def test_pro02_bank_name_validation_rejects_gibberish_and_accepts_chinese(settings):
    with override_settings(**_encryption_settings()):
        client, company, dept, pos, entity = _setup_fixture(settings)
        person = _make_person(company, dept, pos, "QA16-001", "张三")

        create_resp = client.post(
            "/api/v1/payroll/profiles",
            data=json.dumps(
                {
                    "person_id": person.pk,
                    "effective_from": "2026-12-01",
                    "payroll_entity_id": entity.pk,
                    "p_amount": "4500.00",
                    "p_unit": "MONTHLY",
                }
            ),
            content_type="application/json",
        )
        assert create_resp.status_code == 200, create_resp.content

        for bad_bank in ("ccvvce", "CMB", "123456", "招", "招商!银行", "   "):
            resp = client.post(
                f"/api/v1/payroll/profiles/{person.pk}/bank-cards/switch",
                data=json.dumps(
                    {
                        "bank_name": bad_bank,
                        "branch_name": "重庆分行",
                        "account_number": "6222021234567890123",
                        "reason": "入职绑定",
                    }
                ),
                content_type="application/json",
            )
            assert resp.status_code == 422, f"{bad_bank} should fail: {resp.content}"

        ok_resp = client.post(
            f"/api/v1/payroll/profiles/{person.pk}/bank-cards/switch",
            data=json.dumps(
                {
                    "bank_name": "招商银行（重庆分行）",
                    "branch_name": "江北支行",
                    "account_number": "6222021234567890123",
                    "reason": "入职绑定",
                }
            ),
            content_type="application/json",
        )
        assert ok_resp.status_code == 200, ok_resp.content
        assert ok_resp.json()["current_card"]["bank_name"] == "招商银行（重庆分行）"


def test_pro03_id_number_validation_rejects_gibberish_and_spaces(settings):
    with override_settings(**_encryption_settings()):
        client, company, dept, pos, entity = _setup_fixture(settings)
        person = _make_person(company, dept, pos, "QA16-002", "李四")

        # 建档时带非法身份证号直接 422 拦下
        bad_create = client.post(
            "/api/v1/payroll/profiles",
            data=json.dumps(
                {
                    "person_id": person.pk,
                    "effective_from": "2026-12-01",
                    "payroll_entity_id": entity.pk,
                    "p_amount": "4500.00",
                    "p_unit": "MONTHLY",
                    "id_number": "asdfgh",
                }
            ),
            content_type="application/json",
        )
        assert bad_create.status_code == 422

        # 正常建档（不填证件号）
        ok_create = client.post(
            "/api/v1/payroll/profiles",
            data=json.dumps(
                {
                    "person_id": person.pk,
                    "effective_from": "2026-12-01",
                    "payroll_entity_id": entity.pk,
                    "p_amount": "4500.00",
                    "p_unit": "MONTHLY",
                }
            ),
            content_type="application/json",
        )
        assert ok_create.status_code == 200

        for bad_id in (
            "asdfgh",
            "ccvvce",
            "500101 19950101 1234",
            "12345",
            "A123456(",
            "50010119950101123!",
        ):
            resp = client.put(
                f"/api/v1/payroll/profiles/{person.pk}/identity",
                data=json.dumps({"id_number": bad_id, "reason": "核对录入"}),
                content_type="application/json",
            )
            assert resp.status_code == 422, f"{bad_id} should fail: {resp.content}"

        for good_id in (
            "50010119950101123x",
            "500101950101123",
            "H12345678",
            "A123456(7)",
            "PASS001234",
        ):
            resp = client.put(
                f"/api/v1/payroll/profiles/{person.pk}/identity",
                data=json.dumps({"id_number": good_id, "reason": "核对录入"}),
                content_type="application/json",
            )
            assert resp.status_code == 200, f"{good_id} should pass: {resp.content}"
            assert bool(resp.json()["id_number_masked"])


def test_pro04_pro09_create_profile_probation_offset_and_non_probation_reset(settings):
    with override_settings(**_encryption_settings()):
        client, company, dept, pos, entity = _setup_fixture(settings)
        prob_person = _make_person(company, dept, pos, "QA16-003", "王五")
        regular_person = _make_person(company, dept, pos, "QA16-004", "赵六")

        prob_resp = client.post(
            "/api/v1/payroll/profiles",
            data=json.dumps(
                {
                    "person_id": prob_person.pk,
                    "effective_from": "2026-12-01",
                    "payroll_entity_id": entity.pk,
                    "p_amount": "5000.00",
                    "p_unit": "MONTHLY",
                    "is_probation": True,
                    "probation_ratio": "0.8000",
                    "probation_months": 3,
                    "probation_end_date": "2027-02-28",
                    "intern_probation_offset_days": 30,
                }
            ),
            content_type="application/json",
        )
        assert prob_resp.status_code == 200, prob_resp.content
        prob_v1 = PayrollProfileVersion.objects.get(profile__person=prob_person, version_no=1)
        assert prob_v1.is_probation is True
        assert prob_v1.probation_months == 3
        assert prob_v1.probation_end_date == date(2027, 2, 28)
        assert prob_v1.intern_probation_offset_days == 30

        reg_resp = client.post(
            "/api/v1/payroll/profiles",
            data=json.dumps(
                {
                    "person_id": regular_person.pk,
                    "effective_from": "2026-12-01",
                    "payroll_entity_id": entity.pk,
                    "p_amount": "6000.00",
                    "p_unit": "MONTHLY",
                    "is_probation": False,
                    "probation_months": 3,
                    "probation_end_date": "2027-02-28",
                    "intern_probation_offset_days": 15,
                }
            ),
            content_type="application/json",
        )
        assert reg_resp.status_code == 200, reg_resp.content
        reg_v1 = PayrollProfileVersion.objects.get(profile__person=regular_person, version_no=1)
        assert reg_v1.is_probation is False
        assert reg_v1.probation_months is None
        assert reg_v1.probation_end_date is None
        assert reg_v1.intern_probation_offset_days == 0


def test_pro06_profile_list_filters_by_leaving_status(settings):
    with override_settings(**_encryption_settings()):
        client, company, dept, pos, entity = _setup_fixture(settings)
        employed = _make_person(company, dept, pos, "QA16-005", "在职甲", status="EMPLOYED")
        leaving = _make_person(company, dept, pos, "QA16-006", "离职中乙", status="LEAVING")

        for p in (employed, leaving):
            resp = client.post(
                "/api/v1/payroll/profiles",
                data=json.dumps(
                    {
                        "person_id": p.pk,
                        "effective_from": "2026-12-01",
                        "payroll_entity_id": entity.pk,
                        "p_amount": "5000.00",
                        "p_unit": "MONTHLY",
                    }
                ),
                content_type="application/json",
            )
            assert resp.status_code == 200

        list_resp = client.get("/api/v1/payroll/profiles?employment_status=LEAVING")
        assert list_resp.status_code == 200
        body = list_resp.json()
        names = [row["person_name"] for row in body["items"]]
        assert names == ["离职中乙"]
        assert body["items"][0]["employment_status"] == "LEAVING"
