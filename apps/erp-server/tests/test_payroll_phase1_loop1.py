"""MMOS 2.16.0 薪资体系一期闭环一端到端验收测试（覆盖 §12 全部 5 项验收用例）。"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from django.test import Client, override_settings
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import (
    EmploymentAssignment,
    EmploymentContract,
    Person,
    PersonBankAccount,
    PersonMonthlyCostLabel,
)
from modules.hr.services import switch_person_payroll_bank_card
from modules.iam.models import FeishuIdentity
from modules.organization.models import Organization, Position
from modules.payroll.models import (
    PayrollCardChangeLog,
    PayrollCostGradeLog,
    PayrollEntity,
    PayrollEntityChange,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollSensitiveAuditLog,
    PayrollSpecialCostPlan,
)
from modules.payroll.services import (
    effective_cost_grade_for_person,
    pm_guaranteed_performance_internal,
    probation_due_profiles_internal,
    set_retention_subsidy_status,
)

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


def _make_org_and_person(
    emp_no: str,
    name: str,
    *,
    employment_type: str = "FULL_TIME",
    position_name: str = "标注专员",
    department_name: str = "标注交付部",
):
    company, _ = Organization.objects.get_or_create(
        organization_code="MC_ROOT",
        defaults={"organization_name": "沐晨总部", "organization_type": "COMPANY"},
    )
    dept, _ = Organization.objects.get_or_create(
        organization_code=f"DEPT_{department_name}",
        defaults={
            "organization_name": department_name,
            "organization_type": "DEPARTMENT",
            "parent": company,
        },
    )
    pos, _ = Position.objects.get_or_create(
        position_code=f"POS_{position_name}",
        defaults={"position_name": position_name, "organization": dept},
    )
    person = Person.objects.create(
        employee_no=emp_no,
        name=name,
        employment_status="EMPLOYED",
        employment_type=employment_type,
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
    return company, dept, pos, person


def _grant_all_payroll(actor_person):
    for code in (
        "payroll.view_payroll_entities",
        "payroll.manage_payroll_entities",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.change_payroll_bank_card",
        "payroll.manage_special_cost_plans",
        "payroll.export_sensitive_payroll",
    ):
        grant_operation(actor_person, code, scope="all")


def _ready_actor(settings, suffix: str):
    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix=suffix)
    attach_company_fixture(person)
    return user, person


def test_case1_permissions_isolation_masking_and_sensitive_export_audit(settings):
    """用例 ①：非薪资角色 403；列表详情脱敏；明文查看与导出落专属审计且公共日志零泄露。"""
    with override_settings(**_encryption_settings()):
        hr_user, hr_person = _ready_actor(settings, "ordinary_hr")
        grant_operation(hr_person, "hr.view_people", scope="all")
        grant_operation(hr_person, "hr.edit_person", scope="all")

        pm_user, pm_person = _ready_actor(settings, "pm_actor")
        grant_operation(pm_person, "annotation.view_project", scope="self")
        grant_operation(pm_person, "annotation.change_project", scope="self")

        viewer_user, viewer_person = _ready_actor(settings, "payroll_viewer")
        grant_operation(viewer_person, "payroll.view_payroll_entities", scope="all")
        grant_operation(viewer_person, "payroll.view_salary_profiles", scope="all")

        admin_user, admin_person = _ready_actor(settings, "payroll_admin")
        _grant_all_payroll(admin_person)

        _, _, _, employee = _make_org_and_person("MCE90001", "张敏")
        # 预先通过 hr.services 写入一张加密银行卡
        switch_person_payroll_bank_card(
            employee.pk,
            bank_name="招商银行",
            branch_name="成都高新支行",
            account_number="6225880112345678",
        )

        # 管理员建档（带身份证号）
        admin_client = _client_for(admin_user)
        muchen = PayrollEntity.objects.get(code="MUCHEN")
        res = admin_client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": employee.pk,
                "effective_from": "2026-12-01",
                "payroll_entity_id": muchen.pk,
                "p_amount": "8800.00",
                "p_unit": "MONTHLY",
                "a_amount": "500.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "id_number": "510104199605181234",
                "reason": "入职薪资定档",
            },
            content_type="application/json",
        )
        assert res.status_code == 200, res.content

        # 普通人事与 PM 全部返回 403
        for unauthorized in (hr_user, pm_user):
            c = _client_for(unauthorized)
            assert c.get("/api/v1/payroll/entities").status_code == 403
            assert c.get("/api/v1/payroll/profiles").status_code == 403
            assert c.get(f"/api/v1/payroll/profiles/{employee.pk}").status_code == 403
            assert (
                c.post(
                    f"/api/v1/payroll/profiles/{employee.pk}/sensitive/reveal",
                    data={"fields": ["id_number"], "reason": "越权尝试"},
                    content_type="application/json",
                ).status_code
                == 403
            )
            # 人员详情摘要直接 403，禁止暴露存在性（已存在与不存在 ID 均 403）
            assert c.get(f"/api/v1/payroll/profiles/{employee.pk}/summary").status_code == 403
            assert c.get("/api/v1/payroll/profiles/99999999/summary").status_code == 403

        # 仅查看权限：列表与详情均脱敏，禁止明文查看与导出
        viewer_client = _client_for(viewer_user)
        detail = viewer_client.get(f"/api/v1/payroll/profiles/{employee.pk}").json()
        assert detail["id_number_masked"] == "510104********1234"
        assert "19960518" not in str(detail)
        assert detail["current_card"]["account_number_masked"].endswith("5678")
        assert "6225880112345678" not in str(detail)
        assert (
            viewer_client.post(
                f"/api/v1/payroll/profiles/{employee.pk}/sensitive/reveal",
                data={"fields": ["bank_card", "id_number"], "reason": "无导出权限"},
                content_type="application/json",
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                "/api/v1/payroll/profiles/sensitive/export",
                data={"reason": "无导出权限"},
                content_type="application/json",
            ).status_code
            == 403
        )

        # 独立明文导出权限：查看明文 + 导出明文 CSV 均落专属审计表且记录 SHA256
        reveal_res = admin_client.post(
            f"/api/v1/payroll/profiles/{employee.pk}/sensitive/reveal",
            data={"fields": ["bank_card", "id_number"], "reason": "发薪前银行核验"},
            content_type="application/json",
        )
        assert reveal_res.status_code == 200
        reveal = reveal_res.json()
        assert reveal["bank_card_plain"] == "6225880112345678"
        assert reveal["id_number_plain"] == "510104199605181234"
        assert PayrollSensitiveAuditLog.objects.filter(
            pk=reveal["audit_log_id"],
            action="payroll_sensitive.revealed",
            person=employee,
            reason="发薪前银行核验",
        ).exists()

        export_res = admin_client.post(
            "/api/v1/payroll/profiles/sensitive/export",
            data={
                "reason": "银行代发盘导出",
                "person_ids": [employee.pk],
                "include_plaintext": True,
            },
            content_type="application/json",
        )
        assert export_res.status_code == 200
        exported = export_res.json()
        expected_sha = hashlib.sha256(exported["content_csv"].encode("utf-8")).hexdigest()
        assert exported["export_sha256"] == expected_sha
        assert "6225880112345678" in exported["content_csv"]
        assert "510104199605181234" in exported["content_csv"]
        assert PayrollSensitiveAuditLog.objects.filter(
            pk=exported["audit_log_id"],
            action="payroll_sensitive.exported",
            export_sha256=expected_sha,
        ).exists()

        # 审计红线：公共 BusinessOperation 绝不包含明文金额/卡号/身份证号
        all_public_text = " ".join(
            str(op.after) + str(op.before) for op in BusinessOperation.objects.all()
        )
        assert "6225880112345678" not in all_public_text
        assert "510104199605181234" not in all_public_text
        assert "8800.00" not in all_public_text


def test_case2_payroll_entity_lifecycle_and_historical_readonly_integrity(settings):
    """用例 ②：预置沐晨/橙晨（不碰组织树）；新增/停用动态同步且历史只读不断链。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "entity_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        # 验证迁移预置沐晨与橙晨，且未污染 organization.Organization
        assert PayrollEntity.objects.filter(code="MUCHEN", name="沐晨", is_enabled=True).exists()
        assert PayrollEntity.objects.filter(code="CHENGCHEN", name="橙晨", is_enabled=True).exists()
        assert not Organization.objects.filter(
            organization_type="COMPANY", organization_name__in=["沐晨", "橙晨"]
        ).exists()

        # 新增主体
        created = client.post(
            "/api/v1/payroll/entities",
            data={
                "code": "XINCHEN",
                "name": "星晨科技",
                "taxpayer_id": "91510100MA6123456X",
                "region_note": "成都高新发薪主体",
            },
            content_type="application/json",
        )
        assert created.status_code == 200
        entity = created.json()
        entity_id = entity["id"]

        # 编辑名称与税号并留存前后快照
        updated = client.put(
            f"/api/v1/payroll/entities/{entity_id}",
            data={
                "name": "星晨数据科技",
                "taxpayer_id": "91510100MA6999999Y",
                "region_note": "成都与重庆发薪主体",
                "reason": "工商更名同步",
                "expected_version": entity["version"],
            },
            content_type="application/json",
        )
        assert updated.status_code == 200
        entity = updated.json()
        changes = PayrollEntityChange.objects.filter(entity_id=entity_id).order_by("pk")
        assert changes.count() == 2
        assert changes[1].before_snapshot["name"] == "星晨科技"
        assert changes[1].after_snapshot["name"] == "星晨数据科技"

        # 员工 1 归属新主体
        _, _, _, emp1 = _make_org_and_person("MCE90011", "李一")
        _, _, _, emp2 = _make_org_and_person("MCE90012", "王二")
        assert (
            client.post(
                "/api/v1/payroll/profiles",
                data={
                    "person_id": emp1.pk,
                    "effective_from": "2026-12-01",
                    "payroll_entity_id": entity_id,
                    "p_amount": "6500.00",
                    "p_unit": "MONTHLY",
                },
                content_type="application/json",
            ).status_code
            == 200
        )

        # 停用该主体
        disabled = client.post(
            f"/api/v1/payroll/entities/{entity_id}/status",
            data={
                "is_enabled": False,
                "reason": "主体合并停用",
                "expected_version": entity["version"],
            },
            content_type="application/json",
        )
        assert disabled.status_code == 200
        assert disabled.json()["is_enabled"] is False

        # 下拉启用列表中不再出现
        opts = client.get("/api/v1/payroll/entities/options?enabled_only=true").json()["items"]
        assert all(item["id"] != entity_id for item in opts)

        # 新建档不可选择已停用主体
        rejected = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": emp2.pk,
                "effective_from": "2026-12-10",
                "payroll_entity_id": entity_id,
                "p_amount": "6500.00",
                "p_unit": "MONTHLY",
            },
            content_type="application/json",
        )
        assert rejected.status_code == 422

        # 历史引用员工 1 保持只读可查不断链
        emp1_detail = client.get(f"/api/v1/payroll/profiles/{emp1.pk}").json()
        assert emp1_detail["payroll_entity_name"] == "星晨数据科技"
        assert emp1_detail["payroll_entity_enabled"] is False


def test_case3_mixed_pay_units_multi_segments_and_same_day_conflict_resolution(settings):
    """用例 ③：单段混合计薪（100/天+500/月）、同月多变动分段、同日冲突阻断与人工排序确认。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "version_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        _, _, _, intern = _make_org_and_person(
            "MCE90021",
            "陈实",
            employment_type="INTERN",
            position_name="数据标注实习生（线下）",
        )
        muchen = PayrollEntity.objects.get(code="MUCHEN")

        # 1. 建档：混合计薪 100 元/天底薪 + 500 元/月管理补贴
        created = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": intern.pk,
                "effective_from": "2026-12-01",
                "payroll_entity_id": muchen.pk,
                "tax_type": "INTERN_STIPEND",
                "p_amount": "100.00",
                "p_unit": "DAILY",
                "a_amount": "0.00",
                "a_unit": "MONTHLY",
                "m_amount": "500.00",
                "m_unit": "MONTHLY",
                "reason": "实习生初始建档",
            },
            content_type="application/json",
        )
        assert created.status_code == 200
        detail = created.json()
        v1 = detail["versions"][0]
        assert v1["p_amount"] == "100.00" and v1["p_unit"] == "DAILY"
        assert v1["m_amount"] == "500.00" and v1["m_unit"] == "MONTHLY"
        assert detail["cost_grade"]["standard_label"] == "线下实习生"

        # 2. 同月第一次变动：2026-12-10 实习留任（含抵扣试用期 30 天）
        res_ret = client.post(
            f"/api/v1/payroll/profiles/{intern.pk}/versions",
            data={
                "effective_from": "2026-12-10",
                "change_type": "INTERN_RETENTION",
                "expected_version": detail["version"],
                "tax_type": "WAGES_SALARIES",
                "p_amount": "5500.00",
                "p_unit": "MONTHLY",
                "a_amount": "300.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "is_probation": True,
                "probation_ratio": "0.8000",
                "probation_end_date": "2027-02-10",
                "intern_probation_offset_days": 30,
                "approval_ref": "FS-RET-20261210",
                "reason": "实习留任转试用",
            },
            content_type="application/json",
        )
        assert res_ret.status_code == 200
        detail = res_ret.json()

        # 3. 同月第二次变动：2026-12-20 转正
        res_conv = client.post(
            f"/api/v1/payroll/profiles/{intern.pk}/versions",
            data={
                "effective_from": "2026-12-20",
                "change_type": "CONVERSION",
                "expected_version": detail["version"],
                "tax_type": "WAGES_SALARIES",
                "p_amount": "6500.00",
                "p_unit": "MONTHLY",
                "a_amount": "500.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "is_probation": False,
                "probation_ratio": "1.0000",
                "approval_ref": "FS-CONV-20261220",
                "reason": "提前转正",
            },
            content_type="application/json",
        )
        assert res_conv.status_code == 200
        detail = res_conv.json()
        # 历史日期反查：12-05 查到 100/天，12-15 查到 5500/月，12-25 查到 6500/月
        d05 = client.get(f"/api/v1/payroll/profiles/{intern.pk}?as_of=2026-12-05").json()
        d15 = client.get(f"/api/v1/payroll/profiles/{intern.pk}?as_of=2026-12-15").json()
        d25 = client.get(f"/api/v1/payroll/profiles/{intern.pk}?as_of=2026-12-25").json()
        assert d05["as_of_version"]["p_amount"] == "100.00"
        assert d05["as_of_version"]["effective_to"] == "2026-12-09"
        assert d15["as_of_version"]["p_amount"] == "5500.00"
        assert d15["as_of_version"]["effective_to"] == "2026-12-19"
        assert d25["as_of_version"]["p_amount"] == "6500.00"
        assert d25["as_of_version"]["effective_to"] is None

        # 4. 同日冲突：在 2026-12-20 再录入一条晋升变动，必须阻断自动覆盖并标为 CONFLICT_PENDING
        res_conf = client.post(
            f"/api/v1/payroll/profiles/{intern.pk}/versions",
            data={
                "effective_from": "2026-12-20",
                "change_type": "PROMOTION",
                "expected_version": detail["version"],
                "p_amount": "8000.00",
                "p_unit": "MONTHLY",
                "a_amount": "600.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "approval_ref": "FS-PROMO-20261220",
                "reason": "同日晋升",
            },
            content_type="application/json",
        )
        assert res_conf.status_code == 200
        detail = res_conf.json()
        assert detail["conflict_dates"] == ["2026-12-20"]
        conflict_versions = [
            v
            for v in detail["versions"]
            if v["status"] == PayrollProfileVersion.Status.CONFLICT_PENDING
        ]
        assert len(conflict_versions) == 2

        # 存在同日冲突时，停用对应发薪主体应被拦截（409）
        assert (
            client.post(
                f"/api/v1/payroll/entities/{muchen.pk}/status",
                data={
                    "is_enabled": False,
                    "reason": "冲突期间误停用",
                    "expected_version": muchen.version,
                },
                content_type="application/json",
            ).status_code
            == 409
        )

        # 5. 人工排序确认：先转正再晋升（晋升版本作为当日最终生效版本）
        conv_v = next(v for v in conflict_versions if v["change_type"] == "CONVERSION")
        promo_v = next(v for v in conflict_versions if v["change_type"] == "PROMOTION")
        resolved = client.post(
            f"/api/v1/payroll/profiles/{intern.pk}/conflicts/resolve",
            data={
                "conflict_date": "2026-12-20",
                "ordered_version_ids": [conv_v["id"], promo_v["id"]],
                "reason": "核对飞书审批先后顺序：先转正后晋升",
                "expected_version": detail["version"],
            },
            content_type="application/json",
        )
        assert resolved.status_code == 200
        final_detail = resolved.json()
        assert final_detail["conflict_dates"] == []
        by_id = {v["id"]: v for v in final_detail["versions"]}
        assert by_id[conv_v["id"]]["status"] == PayrollProfileVersion.Status.SUPERSEDED
        assert by_id[promo_v["id"]]["status"] == PayrollProfileVersion.Status.EFFECTIVE
        d25_after = client.get(f"/api/v1/payroll/profiles/{intern.pk}?as_of=2026-12-25").json()
        assert d25_after["as_of_version"]["p_amount"] == "8000.00"


def test_case4_cmb_first_auto_init_and_dual_entry_atomic_card_switch(settings):
    """用例 ④：招行优先初始化；薪资档案与人员银行资料双入口原子切换发薪卡并留痕。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "card_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        _, _, _, emp = _make_org_and_person("MCE90031", "赵卡")
        # 预先写入中国银行（较早）与招商银行（较晚），均暂未标发薪卡
        from modules.hr.use_cases.person_bank_accounts import _protect

        c1, kv1, d1, l1 = _protect("6216610100001111")
        boc = PersonBankAccount.objects.create(
            person=emp,
            account_number_ciphertext=c1,
            account_number_key_version=kv1,
            account_number_digest=d1,
            account_number_last4=l1,
            bank_name="中国银行",
            branch_name="成都天府支行",
            state=PersonBankAccount.State.VERIFIED,
            is_payroll_card=False,
        )
        c2, kv2, d2, l2 = _protect("6225880200002222")
        cmb = PersonBankAccount.objects.create(
            person=emp,
            account_number_ciphertext=c2,
            account_number_key_version=kv2,
            account_number_digest=d2,
            account_number_last4=l2,
            bank_name="招商银行",
            branch_name="成都科华路支行",
            state=PersonBankAccount.State.VERIFIED,
            is_payroll_card=False,
        )

        # 建档触发招行优先自动初始化
        muchen = PayrollEntity.objects.get(code="MUCHEN")
        res = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": emp.pk,
                "effective_from": "2026-12-01",
                "payroll_entity_id": muchen.pk,
                "p_amount": "7000.00",
                "p_unit": "MONTHLY",
            },
            content_type="application/json",
        )
        assert res.status_code == 200
        detail = res.json()
        assert detail["current_card"]["account_id"] == cmb.pk
        assert detail["current_card"]["bank_name"] == "招商银行"
        assert PersonBankAccount.objects.filter(person=emp, is_payroll_card=True).count() == 1

        # 入口 1：个人薪资档案切换至中国银行
        sw1 = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/bank-cards/switch",
            data={
                "target_account_id": boc.pk,
                "reason": "员工申请更换发薪卡",
                "approval_ref": "FS-BANK-001",
                "entrypoint": "PAYROLL_PROFILE",
            },
            content_type="application/json",
        )
        assert sw1.status_code == 200
        assert sw1.json()["current_card"]["account_id"] == boc.pk
        assert PersonBankAccount.objects.filter(person=emp, is_payroll_card=True).count() == 1

        # 入口 2：人员主库银行资料直接登记并原子切换至新卡
        sw2 = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/bank-cards/switch",
            data={
                "bank_name": "招商银行",
                "branch_name": "重庆解放碑支行",
                "account_number": "6225880300003333",
                "reason": "银行卡挂失补办新招行卡",
                "approval_ref": "FS-BANK-002",
                "entrypoint": "PERSON_BANK_TAB",
            },
            content_type="application/json",
        )
        assert sw2.status_code == 200
        assert sw2.json()["current_card"]["last4"] == "3333"
        assert PersonBankAccount.objects.filter(person=emp, is_payroll_card=True).count() == 1

        logs = list(PayrollCardChangeLog.objects.filter(person=emp).order_by("pk"))
        assert [row.action for row in logs] == ["AUTO_INIT", "SWITCH", "SWITCH"]
        assert logs[1].entrypoint == "PAYROLL_PROFILE"
        assert logs[2].entrypoint == "PERSON_BANK_TAB"
        assert logs[2].from_last4 == "1111"
        assert logs[2].to_last4 == "3333"


def test_case5_cost_grading_by_standard_and_special_cost_plan_override_and_fallback(
    settings, monkeypatch
):
    """用例 ⑤：按公司薪资标准定级 16 项成本标签 + 特殊方案优先与到期回退 + 闭环二/三/五衔接。"""
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 20, tzinfo=UTC))
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "cost_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        _, _, _, emp = _make_org_and_person(
            "MCE90041", "孙定", employment_type="FULL_TIME", position_name="高级标注师"
        )
        # 模拟合同归属「橙晨」，验证建档默认精确匹配橙晨发薪主体
        EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "person_id": emp.pk,
                "contract_number": "HT-2026-001",
                "contract_type": "FIXED_TERM",
                "starts_on": "2026-12-01",
                "affiliation": "橙晨",
            },
        )

        # 建档：标准月薪 5500 -> L1（5001~6000），试用期 0.8，预计转正 2027-03-01
        created = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": emp.pk,
                "effective_from": "2026-12-01",
                "is_probation": True,
                "probation_ratio": "0.8000",
                "probation_months": 3,
                "probation_end_date": "2027-03-01",
                "p_amount": "5500.00",
                "p_unit": "MONTHLY",
                "a_amount": "0.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "pm_guaranteed_performance": "2000.00",
                "pm_guaranteed_until": "2027-06-30",
            },
            content_type="application/json",
        )
        assert created.status_code == 200
        detail = created.json()
        assert detail["payroll_entity_name"] == "橙晨"
        assert detail["cost_grade"]["standard_label"] == "L1"
        assert detail["cost_grade"]["effective_label"] == "L1"

        # 晋升至 9000/月 -> 自动重算为 L4（8601~10200）
        promoted = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/versions",
            data={
                "effective_from": "2026-12-15",
                "change_type": "PROMOTION",
                "expected_version": detail["version"],
                "p_amount": "8500.00",
                "p_unit": "MONTHLY",
                "a_amount": "500.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "is_probation": True,
                "probation_ratio": "0.8000",
                "probation_end_date": "2027-03-01",
                "reason": "晋升定档",
            },
            content_type="application/json",
        )
        assert promoted.status_code == 200
        detail = promoted.json()
        assert detail["cost_grade"]["standard_label"] == "L4"
        # 月中晋升只更新标准快照，已有档位按 4A 到次月才切换。
        assert detail["cost_grade"]["effective_label"] == "L1"
        assert (
            effective_cost_grade_for_person(emp.pk, as_of=date(2027, 1, 1))["effective_label"]
            == "L4"
        )

        # 配置魔鬼训练营特殊成本方案（2026-12-01 ~ 2026-12-31 生效）
        plan_res = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/special-cost-plans",
            data={
                "plan_name": "魔鬼训练营第1月",
                "label": "魔鬼训练营第1月",
                "daily_rate": "260.00",
                "effective_from": "2026-12-01",
                "effective_to": "2026-12-31",
                "note": "训练营首月阶梯成本",
            },
            content_type="application/json",
        )
        assert plan_res.status_code == 200
        plan = plan_res.json()

        # 有效期内优先输出特殊方案，过期后自动回退常规 L4
        in_window = effective_cost_grade_for_person(emp.pk, as_of=date(2026, 12, 20))
        after_window = effective_cost_grade_for_person(emp.pk, as_of=date(2027, 1, 5))
        assert in_window["source_mode"] == PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
        assert in_window["effective_label"] == "魔鬼训练营第1月"
        filtered = client.get("/api/v1/payroll/profiles", {"cost_label": "魔鬼训练营第1月"}).json()
        assert filtered["items"][0]["effective_cost_label"] == "魔鬼训练营第1月"
        for hidden_label in ("L1", "L4"):
            assert (
                client.get("/api/v1/payroll/profiles", {"cost_label": hidden_label}).json()["total"]
                == 0
            )
        assert after_window["source_mode"] == PayrollCostGradeLog.SourceMode.AUTO_STANDARD
        assert after_window["effective_label"] == "L4"

        # 0086 以前创建的方案仅有月度标签，没有状态、方案 ID 或日价快照。
        assert (
            PersonMonthlyCostLabel.objects.filter(person=emp, month=date(2026, 12, 1)).update(
                label_status="", write_source="", special_plan_id=None, special_daily_rate=None
            )
            == 1
        )
        legacy = effective_cost_grade_for_person(emp.pk, as_of=date(2026, 12, 20))
        assert legacy["special_plan_id"] == plan["id"]
        assert legacy["daily_rate"] == "260.00"
        legacy_list = client.get(
            "/api/v1/payroll/profiles", {"cost_label": "魔鬼训练营第1月"}
        ).json()
        assert legacy_list["items"][0]["cost_source_mode"] == "SPECIAL_PLAN"

        # 停用特殊方案立即回退
        deact = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/special-cost-plans/{plan['id']}/deactivate",
            data={"reason": "提前结营", "expected_version": plan["version"]},
            content_type="application/json",
        )
        assert deact.status_code == 200
        assert not PayrollSpecialCostPlan.objects.get(pk=plan["id"]).is_active
        reverted = effective_cost_grade_for_person(emp.pk, as_of=date(2026, 12, 20))
        assert reverted["effective_label"] == "L4"

        # 验证预留给闭环二/三/五的受控读写服务入口
        updated_profile = set_retention_subsidy_status(
            person_id=emp.pk,
            active=True,
            amount=Decimal("500.00"),
            effective_month=date(2027, 1, 1),
            note="闭环二达标次月入档",
            actor=admin_user,
        )
        assert updated_profile.retention_subsidy_active is True
        due_rows = probation_due_profiles_internal(as_of=date(2027, 3, 10))
        assert any(row["person_id"] == emp.pk and row["overdue_days"] == 9 for row in due_rows)
        pm_guard = pm_guaranteed_performance_internal(emp.pk, as_of=date(2027, 4, 1))
        assert pm_guard is not None and pm_guard["is_active"] is True
        assert pm_guard["pm_guaranteed_performance"] == Decimal("2000.00")
        assert PayrollPersonProfile.objects.filter(person=emp).exists()


def test_legacy_payroll_capabilities_read_grants_once_and_recheck_revocation():
    from django.contrib.auth.models import Group, Permission
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.iam.models import BusinessPermissionCutover, User
    from modules.payroll.services import payroll_foundation_capabilities

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    actor = User.objects.create(username="payroll_capabilities")
    permissions = Permission.objects.filter(content_type__app_label="payroll")
    actor.user_permissions.add(permissions.get(codename="manage_salary_profiles"))
    assert not payroll_foundation_capabilities(actor)["payroll.manage_salary_profiles"]

    group = Group.objects.create(name="payroll_readers")
    group.permissions.add(permissions.get(codename="view_salary_profiles"))
    actor.groups.add(group)
    assert actor.has_perm("payroll.view_salary_profiles")
    with CaptureQueriesContext(connection) as queries:
        flags = payroll_foundation_capabilities(actor)
    assert {code for code, granted in flags.items() if granted} == {
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
    }
    # One active user, one permission mode, one direct and one group permission read.
    assert len(queries) <= 4

    actor.groups.remove(group)
    assert not any(payroll_foundation_capabilities(actor).values())


def test_review_regressions_security_cli_concurrency_and_cost_fallback(settings):
    """覆盖逐行审查发现的全部 11 项缺陷与边界回归用例。"""
    from django.core.exceptions import PermissionDenied

    from modules.annotation.services import capabilities
    from modules.hr.services import monthly_cost_labels
    from modules.iam.models import BusinessPermissionCutover, User
    from modules.payroll.cli import cli_write, cli_write_result

    with override_settings(**_encryption_settings()):
        # 1. LEGACY 模式 capabilities 合入 payroll_foundation_capabilities
        BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
        super_user = User.objects.create(username="legacy_super", is_superuser=True, is_active=True)
        plain_user = User.objects.create(
            username="legacy_plain", is_superuser=False, is_active=True
        )
        assert capabilities(super_user)["operations"]["payroll.view_payroll_entities"] is True
        assert capabilities(super_user)["operations"]["payroll.view_salary_profiles"] is True
        assert capabilities(plain_user)["operations"]["payroll.view_salary_profiles"] is False

        # GRANULAR 模式下独立权限必须满足前置依赖（仅有 manage 无 view -> 403）
        dep_user, dep_person = _ready_actor(settings, "dep_only")
        grant_operation(dep_person, "payroll.manage_salary_profiles", scope="all")
        dep_client = _client_for(dep_user)
        assert dep_client.get("/api/v1/payroll/profiles").status_code == 403
        assert (
            dep_client.post(
                "/api/v1/payroll/profiles",
                data={"person_id": dep_person.pk, "effective_from": "2026-12-01"},
                content_type="application/json",
            ).status_code
            == 403
        )

        # 准备全权管理员
        admin_user, admin_person = _ready_actor(settings, "review_admin")
        _grant_all_payroll(admin_person)
        viewer_user, viewer_person = _ready_actor(settings, "review_viewer")
        grant_operation(viewer_person, "payroll.view_salary_profiles", scope="all")
        client = _client_for(admin_user)

        # 8a. 发薪主体新建/编辑 taxpayer_id 必填
        assert (
            client.post(
                "/api/v1/payroll/entities",
                data={"code": "NOTAX", "name": "无税号主体", "taxpayer_id": "   "},
                content_type="application/json",
            ).status_code
            == 422
        )
        ent_res = client.post(
            "/api/v1/payroll/entities",
            data={
                "code": "SNAPCO",
                "name": "快照原名主体",
                "taxpayer_id": "91510100MA6SNAP001",
            },
            content_type="application/json",
        )
        assert ent_res.status_code == 200
        ent = ent_res.json()

        # 3 & 8c. 建档含转正日/绩效方案：版本未传保留原值，主体更名后保留原名快照
        _, _, _, emp = _make_org_and_person("MCE91001", "回归甲")
        switch_person_payroll_bank_card(
            emp.pk,
            bank_name="招商银行",
            branch_name="高新支行",
            account_number="6225880900009999",
        )
        prof_res = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": emp.pk,
                "effective_from": "2026-12-05",
                "payroll_entity_id": ent["id"],
                "salary_line": "PROJECT",
                "default_performance_plan": "交付绩效A",
                "is_probation": True,
                "probation_months": 3,
                "probation_end_date": "2027-03-05",
                "p_amount": "5500.00",
                "p_unit": "MONTHLY",
                "id_number": "510104199808081234",
            },
            content_type="application/json",
        )
        assert prof_res.status_code == 200
        detail = prof_res.json()
        assert detail["cost_grade"]["standard_label"] == "L1"

        # 更名发薪主体 -> v1 历史版本快照仍为「快照原名主体」
        upd_ent = client.put(
            f"/api/v1/payroll/entities/{ent['id']}",
            data={
                "name": "快照更名后主体",
                "taxpayer_id": "91510100MA6SNAP001",
                "reason": "更名测试",
                "expected_version": ent["version"],
            },
            content_type="application/json",
        )
        assert upd_ent.status_code == 200

        # 新增 2026-12-15 晋升版本（不传预计转正日/默认绩效方案），升至 L4 (9000)
        v2_res = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/versions",
            data={
                "effective_from": "2026-12-15",
                "change_type": "PROMOTION",
                "expected_version": detail["version"],
                "salary_line": "FUNCTIONAL",
                "reason": "晋升定档",
                "p_amount": "9000.00",
                "p_unit": "MONTHLY",
                "a_amount": "0.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
            },
            content_type="application/json",
        )
        assert v2_res.status_code == 200
        detail = v2_res.json()
        assert detail["probation_end_date"] == "2027-03-05"
        assert detail["default_performance_plan"] == "交付绩效A"
        assert detail["cost_grade"]["standard_label"] == "L4"
        v1_row = next(v for v in detail["versions"] if v["version_no"] == 1)
        assert v1_row["payroll_entity_name"] == "快照原名主体"
        assert v1_row["payroll_entity_current_name"] == "快照更名后主体"

        # 9. 补录历史回溯版本（2026-12-01，4500->L0）不得覆写主档当前成本标签 L4
        backdated_res = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/versions",
            data={
                "effective_from": "2026-12-01",
                "change_type": "MANUAL_ADJUSTMENT",
                "expected_version": detail["version"],
                "payroll_entity_id": ent["id"],
                "p_amount": "4500.00",
                "p_unit": "MONTHLY",
                "a_amount": "0.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "reason": "补录12月1日历史起薪",
            },
            content_type="application/json",
        )
        assert backdated_res.status_code == 200
        detail = backdated_res.json()
        assert detail["cost_grade"]["standard_label"] == "L4"
        backdated_v = next(v for v in detail["versions"] if v["effective_from"] == "2026-12-01")
        assert backdated_v["cost_label_snapshot"] == "L0"

        # 4. 同日冲突（同日跨薪资线路）人工排序确认不触发 PayrollLineSegment 500 IntegrityError
        conf_res = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/versions",
            data={
                "effective_from": "2026-12-15",
                "change_type": "TRANSFER",
                "expected_version": detail["version"],
                "salary_line": "PROJECT",
                "p_amount": "9200.00",
                "p_unit": "MONTHLY",
                "a_amount": "0.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
                "reason": "同日调回项目线",
            },
            content_type="application/json",
        )
        assert conf_res.status_code == 200
        detail = conf_res.json()
        pending = [v for v in detail["versions"] if v["status"] == "CONFLICT_PENDING"]
        assert len(pending) == 2
        v_promo = next(v for v in pending if v["change_type"] == "PROMOTION")
        v_trans = next(v for v in pending if v["change_type"] == "TRANSFER")
        resolved = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/conflicts/resolve",
            data={
                "conflict_date": "2026-12-15",
                "ordered_version_ids": [v_promo["id"], v_trans["id"]],
                "reason": "确认最终回到项目线",
                "expected_version": detail["version"],
            },
            content_type="application/json",
        )
        assert resolved.status_code == 200
        detail = resolved.json()
        assert detail["salary_line"] == "PROJECT"

        # 5. 特殊成本方案自然到期后，下游 hr.PersonMonthlyCostLabel 在结束次月自动回退常规 L4
        sp_res = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/special-cost-plans",
            data={
                "plan_name": "魔鬼训练营第1月",
                "label": "魔鬼训练营第1月",
                "daily_rate": "260.00",
                "effective_from": "2026-12-01",
                "effective_to": "2026-12-31",
            },
            content_type="application/json",
        )
        assert sp_res.status_code == 200
        dec_hr = monthly_cost_labels([emp.pk], date(2026, 12, 1))[emp.pk]
        jan_hr = monthly_cost_labels([emp.pk], date(2027, 1, 1))[emp.pk]
        assert dec_hr["label"] == "魔鬼训练营第1月"
        assert jan_hr["label"] == "L4"

        # 10. 实习生备注包含「由线上转线下」不误判为线上实习生
        _, _, _, offline_intern = _make_org_and_person(
            "MCE91002",
            "线下实",
            employment_type="INTERN",
            position_name="数据标注实习生（线下）",
        )
        muchen = PayrollEntity.objects.get(code="MUCHEN")
        intern_res = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": offline_intern.pk,
                "effective_from": "2026-12-01",
                "payroll_entity_id": muchen.pk,
                "tax_type": "INTERN_STIPEND",
                "p_amount": "100.00",
                "p_unit": "DAILY",
                "reason": "审批备注：由线上转线下坐班",
            },
            content_type="application/json",
        )
        assert intern_res.status_code == 200
        assert intern_res.json()["cost_grade"]["standard_label"] == "线下实习生"

        # 11a. 稳岗补贴 expected_version 在行锁内校验（陈旧版本 409）
        assert (
            client.put(
                f"/api/v1/payroll/profiles/{emp.pk}/retention-subsidy",
                data={"active": True, "amount": "500.00", "expected_version": 1},
                content_type="application/json",
            ).status_code
            == 409
        )

        # 2 & 11b. CLI reveal/export 引用禁存明文且回放复核权限；CSV 长数字防科学计数法截断
        reveal_ref, reveal_out = cli_write(
            admin_user,
            "payroll.sensitive.reveal",
            {"person_id": emp.pk, "fields": ["bank_card", "id_number"], "reason": "CLI核验"},
        )
        assert "6225880900009999" not in str(reveal_ref)
        assert "510104199808081234" not in str(reveal_ref)
        assert reveal_out["bank_card_plain"] == "6225880900009999"
        with pytest.raises(PermissionDenied):
            cli_write_result(viewer_user, "payroll.sensitive.reveal", reveal_ref)
        replayed_reveal = cli_write_result(admin_user, "payroll.sensitive.reveal", reveal_ref)
        assert replayed_reveal["bank_card_plain"] is None
        assert replayed_reveal["id_number_plain"] is None

        exp_ref, exp_out = cli_write(
            admin_user,
            "payroll.sensitive.export",
            {"reason": "CLI导出测试", "person_ids": [emp.pk], "include_plaintext": True},
        )
        assert "content_csv" not in exp_ref
        assert "6225880900009999" not in str(exp_ref)
        assert "\t6225880900009999" in exp_out["content_csv"]
        assert "\t510104199808081234" in exp_out["content_csv"]
        with pytest.raises(PermissionDenied):
            cli_write_result(viewer_user, "payroll.sensitive.export", exp_ref)
        replayed_exp = cli_write_result(admin_user, "payroll.sensitive.export", exp_ref)
        assert replayed_exp["content_csv"] == ""
        assert replayed_exp["export_sha256"] == exp_out["export_sha256"]

        # 变动必须提供标准及单位，不能把省略的金额解释为零。
        min_ver = client.post(
            f"/api/v1/payroll/profiles/{emp.pk}/versions",
            data={
                "effective_from": "2027-01-10",
                "change_type": "TRANSFER",
                "expected_version": detail["version"],
            },
            content_type="application/json",
        )
        assert min_ver.status_code == 422
        assert not PayrollProfileVersion.objects.filter(
            profile__person=emp, effective_from=date(2027, 1, 10)
        ).exists()

        seg_ref, seg_out = cli_write(
            admin_user,
            "payroll.profile.line-segment.create",
            {
                "person_id": emp.pk,
                "salary_line": "FUNCTIONAL",
                "effective_from": date(2027, 2, 1),
                "expected_version": detail["version"],
            },
        )
        assert seg_ref == {"person_id": emp.pk}
        assert seg_out["line_segments"][0]["salary_line"] == "FUNCTIONAL"
        assert seg_out["line_segments"][0]["effective_from"] == "2027-02-01"
        assert (
            client.get(f"/api/v1/payroll/profiles/{emp.pk}?as_of=2027-01-31").json()["salary_line"]
            == "PROJECT"
        )
        assert (
            client.get(f"/api/v1/payroll/profiles/{emp.pk}?as_of=2027-02-01").json()["salary_line"]
            == "FUNCTIONAL"
        )

        id_ref, id_out = cli_write(
            admin_user,
            "payroll.profile.identity.update",
            {"person_id": emp.pk, "id_number": "510104199909094321"},
        )
        assert id_ref == {"person_id": emp.pk}
        assert id_out["id_number_masked"] == "510104********4321"


def test_nullable_employment_status_person_does_not_500_across_payroll_endpoints(settings):
    """回归：Person.employment_status 为 NULL 时各薪资档案接口均返回 200 且兜底为空串。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "null_status_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        company, _, _, nullable_person = _make_org_and_person("MCE09999", "空状态员工")
        Person.objects.filter(pk=nullable_person.pk).update(employment_status=None)
        nullable_person.refresh_from_db()
        assert nullable_person.employment_status is None

        # 1. payroll_profile_person_options
        opt_res = client.get(
            "/api/v1/payroll/profiles/person-options",
            {"search": "空状态员工"},
        )
        assert opt_res.status_code == 200, opt_res.content
        opt_items = opt_res.json()["items"]
        matched_opt = next(
            (item for item in opt_items if item["person_id"] == nullable_person.pk), None
        )
        assert matched_opt is not None
        assert matched_opt["employment_status"] == ""

        # 2. create_payroll_profile
        muchen = PayrollEntity.objects.get(code="MUCHEN")
        create_res = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": nullable_person.pk,
                "effective_from": "2026-12-01",
                "payroll_entity_id": muchen.pk,
                "tax_type": "WAGES_SALARIES",
                "p_amount": "4500.00",
                "p_unit": "MONTHLY",
            },
            content_type="application/json",
        )
        assert create_res.status_code == 200, create_res.content
        assert create_res.json()["employment_status"] == ""

        # 3. list_payroll_profiles
        list_res = client.get("/api/v1/payroll/profiles", {"search": "空状态员工"})
        assert list_res.status_code == 200, list_res.content
        list_items = list_res.json()["items"]
        matched_row = next(
            (item for item in list_items if item["person_id"] == nullable_person.pk), None
        )
        assert matched_row is not None
        assert matched_row["employment_status"] == ""

        # 4. payroll_profile_detail
        detail_res = client.get(f"/api/v1/payroll/profiles/{nullable_person.pk}")
        assert detail_res.status_code == 200, detail_res.content
        assert detail_res.json()["employment_status"] == ""

        # 5. export_payroll_profiles_csv
        export_res = client.post(
            "/api/v1/payroll/profiles/sensitive/export",
            data={
                "reason": "空在职状态回归导出核验",
                "person_ids": [nullable_person.pk],
                "include_plaintext": False,
            },
            content_type="application/json",
        )
        assert export_res.status_code == 200, export_res.content
        export_body = export_res.json()
        assert export_body["row_count"] == 1
        assert "空状态员工" in export_body["content_csv"]
        assert "None" not in export_body["content_csv"]
        assert company.pk is not None


def test_wp13_default_entities_strict_exact_match_and_no_fallback(settings):
    """WP 1.3：禁止旧版平铺合同子串模糊匹配，也禁止无合同时静默回退 enabled[0]。"""
    from datetime import date

    from modules.payroll.use_cases.payroll_profiles import _default_entities

    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "wp13_entity_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        _, _, _, fuzzy_emp = _make_org_and_person("MCE92001", "模糊合同人")
        _, _, _, no_contract_emp = _make_org_and_person("MCE92002", "无合同人")
        _, _, _, exact_emp = _make_org_and_person("MCE92003", "精确合同人")

        EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "person_id": fuzzy_emp.pk,
                "contract_number": "HT-FUZZY-1",
                "contract_type": "FIXED_TERM",
                "starts_on": "2026-12-01",
                "affiliation": "橙晨科技有限公司",
            },
        )
        EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "person_id": exact_emp.pk,
                "contract_number": "HT-EXACT-1",
                "contract_type": "FIXED_TERM",
                "starts_on": "2026-12-01",
                "affiliation": "橙晨",
            },
        )

        resolved = _default_entities(
            [fuzzy_emp.pk, no_contract_emp.pk, exact_emp.pk], date(2026, 12, 15)
        )
        assert resolved[fuzzy_emp.pk] is None
        assert resolved[no_contract_emp.pk] is None
        assert resolved[exact_emp.pk] is not None
        assert resolved[exact_emp.pk].name == "橙晨"

        # person-options 对未匹配/无合同员工返回 default_payroll_entity_id=None
        opt_res = client.get("/api/v1/payroll/profiles/person-options", {"search": "合同人"})
        assert opt_res.status_code == 200
        opts_by_pid = {item["person_id"]: item for item in opt_res.json()["items"]}
        assert opts_by_pid[fuzzy_emp.pk]["default_payroll_entity_id"] is None
        assert opts_by_pid[no_contract_emp.pk]["default_payroll_entity_id"] is None
        assert opts_by_pid[exact_emp.pk]["default_payroll_entity_id"] == resolved[exact_emp.pk].pk

        # 未传 payroll_entity_id 时：模糊与无合同均 422 阻断，不回退 enabled[0]
        for emp in (fuzzy_emp, no_contract_emp):
            res = client.post(
                "/api/v1/payroll/profiles",
                data={
                    "person_id": emp.pk,
                    "effective_from": "2026-12-15",
                    "p_amount": "6000.00",
                    "p_unit": "MONTHLY",
                },
                content_type="application/json",
            )
            assert res.status_code == 422, res.content


def test_wp17_cost_label_write_source_expected_version_and_auto_fallback(settings):
    """WP 1.7：校验 write_source 审计留痕、过期 expected_version 透传 409 与后台自动回退。"""
    from datetime import date
    from decimal import Decimal

    from ninja.errors import HttpError

    from modules.audit.models import BusinessOperation
    from modules.hr.services import apply_payroll_monthly_cost_label, monthly_cost_labels
    from modules.payroll.models import PayrollPersonProfile, PayrollSpecialCostPlan
    from modules.payroll.use_cases.payroll_cost_grading import (
        _sync_special_plan_fallback_month,
        create_special_cost_plan,
        deactivate_special_cost_plan,
        recalculate_cost_grade_for_version,
    )

    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "wp17_admin")
        _grant_all_payroll(admin_person)
        client = _client_for(admin_user)

        _, _, _, emp = _make_org_and_person(
            "MCE93001", "成本版本员工", employment_type="FULL_TIME", position_name="高级标注师"
        )
        muchen = PayrollEntity.objects.get(code="MUCHEN")

        # 1) 建档触发 AUTO_STANDARD -> write_source == PAYROLL:AUTO_STANDARD
        created = client.post(
            "/api/v1/payroll/profiles",
            data={
                "person_id": emp.pk,
                "effective_from": "2026-12-01",
                "payroll_entity_id": muchen.pk,
                "p_amount": "5500.00",
                "p_unit": "MONTHLY",
                "a_amount": "0.00",
                "a_unit": "MONTHLY",
                "m_amount": "0.00",
                "m_unit": "MONTHLY",
            },
            content_type="application/json",
        )
        assert created.status_code == 200, created.content
        auto_ops = list(
            BusinessOperation.objects.filter(
                object_type="person_monthly_cost_label",
                after__person_id=emp.pk,
            ).order_by("pk")
        )
        assert auto_ops
        assert auto_ops[-1].after.get("write_source") == "PAYROLL:AUTO_STANDARD"

        # 2) 启用特殊方案 -> 当月 PAYROLL:SPECIAL_PLAN，次月回退 PAYROLL:SPECIAL_PLAN_EXPIRED
        plan = create_special_cost_plan(
            admin_user,
            emp.pk,
            plan_name="魔鬼训练营WP17",
            label="魔鬼训练营WP17",
            effective_from=date(2026, 12, 1),
            effective_to=date(2026, 12, 31),
            daily_rate=Decimal("260.00"),
            note="WP17 特殊方案测试",
        )
        all_ops = list(
            BusinessOperation.objects.filter(
                object_type="person_monthly_cost_label",
                after__person_id=emp.pk,
            ).order_by("pk")
        )
        sources_recorded = [op.after.get("write_source") for op in all_ops]
        assert "PAYROLL:SPECIAL_PLAN" in sources_recorded
        assert "PAYROLL:SPECIAL_PLAN_EXPIRED" in sources_recorded

        # 3) 传入过期 expected_cost_label_version -> 严格透传 409 不吞错
        dec_ver = monthly_cost_labels([emp.pk], date(2026, 12, 1))[emp.pk]["version"]
        stale_ver = dec_ver - 1
        with pytest.raises(HttpError) as exc_deact:
            deactivate_special_cost_plan(
                admin_user,
                emp.pk,
                plan["id"],
                reason="过期版本停用",
                expected_version=plan["version"],
                expected_cost_label_version=stale_ver,
            )
        assert exc_deact.value.status_code == 409

        # 正常停用成功并记录 PAYROLL:SPECIAL_PLAN_EXPIRED
        deactivated = deactivate_special_cost_plan(
            admin_user,
            emp.pk,
            plan["id"],
            reason="正常停用回退",
            expected_version=plan["version"],
        )
        assert deactivated["is_active"] is False

        # create_special_cost_plan 传过期版本 -> 409
        dec_ver_after = monthly_cost_labels([emp.pk], date(2026, 12, 1))[emp.pk]["version"]
        with pytest.raises(HttpError) as exc_create:
            create_special_cost_plan(
                admin_user,
                emp.pk,
                plan_name="过期版本方案",
                label="过期版本方案",
                daily_rate=Decimal("260.00"),
                effective_from=date(2026, 12, 10),
                effective_to=date(2026, 12, 20),
                expected_cost_label_version=dec_ver_after - 1,
            )
        assert exc_create.value.status_code == 409

        # recalculate_cost_grade_for_version 传过期版本 -> 409
        profile = PayrollPersonProfile.objects.get(person=emp)
        v1 = profile.versions.order_by("version_no").first()
        assert v1 is not None
        v1.p_amount = Decimal("9000.00")
        v1.save(update_fields=["p_amount"])
        with pytest.raises(HttpError) as exc_recalc:
            recalculate_cost_grade_for_version(
                profile=profile,
                version=v1,
                latest_version=v1,
                actor=admin_user,
                reason="过期版本重算",
                expected_cost_label_version=dec_ver_after - 1,
            )
        assert exc_recalc.value.status_code == 409

        # 4) 后台自动到期回退（expected_version=None）：即使目标月已有其他版本仍正常回退生效
        plan_obj = PayrollSpecialCostPlan.objects.create(
            person=emp,
            plan_name="自动回退测试方案",
            label="自动回退测试方案",
            effective_from=date(2027, 1, 1),
            effective_to=date(2027, 1, 31),
            is_active=True,
            version=1,
            created_by=admin_user,
            updated_by=admin_user,
        )
        apply_payroll_monthly_cost_label(
            person_id=emp.pk,
            month=date(2027, 2, 1),
            label="L2",
            actor=admin_user,
            source="AUTO_STANDARD",
        )
        _sync_special_plan_fallback_month(
            person_id=emp.pk,
            plan=plan_obj,
            standard_label="L4",
            actor=None,
        )
        feb_label = monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]
        assert feb_label["label"] == "L4"
        feb_op = (
            BusinessOperation.objects.filter(
                object_type="person_monthly_cost_label",
                after__person_id=emp.pk,
                after__month="2027-02-01",
            )
            .order_by("pk")
            .last()
        )
        assert feb_op is not None
        assert feb_op.after.get("write_source") == "PAYROLL:SPECIAL_PLAN_EXPIRED"
