"""MMOS 2.18.0 闭环 C 全量回归测试（TC-10 ~ TC-17、TC-22 ~ TC-25）。"""

from __future__ import annotations

import base64
import io
import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.storage.memory import InMemoryStorage
from django.utils import timezone
from docx import Document
from pypdf import PdfWriter
from tests.granular_helpers import grant_operation

from modules.annotation.models import Customer, ExternalWorkSubject, Project, ProjectMember
from modules.hr.contract_execution_policy import contract_execution
from modules.hr.models import (
    Candidate,
    ContractDispatchRule,
    ContractRenewal,
    ContractSigningEntityConfig,
    ContractTemplate,
    ContractTemplateVersion,
    EmploymentContract,
    InternRetentionContractDraft,
    OfferCompensationSnapshot,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.hr.services import (
    process_contract_dispatch_item,
    process_word_pdf_contract_followup,
    resolve_contract_company_for_event,
)
from modules.hr.use_cases.contract_exit import is_main_contract
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.organization.models import Organization, Position
from modules.payroll.models import PayrollAttendanceCycle, PayrollAttendanceFusionRow

pytestmark = pytest.mark.django_db

User = get_user_model()


def _make_docx_bytes(lines: list[str]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_pdf_bytes(page_count: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _login_client(client, user, *, feishu_uid: str, employee_no: str | None = None):
    eff_emp_no = employee_no or f"EMP-{user.pk}"
    grant, _ = LoginGrant.objects.get_or_create(
        employee_no=eff_emp_no,
        defaults={
            "user": user,
            "tenant_key": "tenant-test",
            "display_name": user.username,
        },
    )
    identity, _ = FeishuIdentity.objects.get_or_create(
        user=user,
        defaults={
            "app_id": "cli_hr_test",
            "tenant_key": "tenant-test",
            "employee_no": grant.employee_no,
            "open_id": f"ou_{feishu_uid}",
        },
    )
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def _create_template(
    *,
    code: str,
    name: str,
    contract_type: str,
    lines: list[str],
    declared_variables: list[str],
    field_mappings: list[dict] | None = None,
    term_cfg: dict | None = None,
) -> tuple[ContractTemplate, ContractTemplateVersion]:
    docx_bytes = _make_docx_bytes(lines)
    path = default_storage.save(f"hr/contract-templates/{code}/v1.docx", ContentFile(docx_bytes))
    tpl = ContractTemplate.objects.create(
        code=code,
        name=name,
        contract_type=contract_type,
        status=ContractTemplate.Status.PUBLISHED,
        allow_manual_select=True,
        default_term_config=term_cfg
        or {"term_type": "fixed", "contract_years": 3, "probation_months": 3},
    )
    ver = ContractTemplateVersion.objects.create(
        template=tpl,
        version_no=1,
        source_file_path=path,
        file_name=f"{code}_v1.docx",
        file_sha256="b" * 64,
        declared_variables=declared_variables,
        field_mappings=field_mappings or [],
        detected_anchors={"corp_seal": 1, "person_sign": 1, "corp_date": 1, "person_date": 1},
        default_term_config_snapshot=term_cfg
        or {"term_type": "fixed", "contract_years": 3, "probation_months": 3},
        inspection_ok=True,
    )
    tpl.current_version = ver
    tpl.save(update_fields=["current_version"])
    return tpl, ver


@pytest.fixture
def loop_c_env(settings, monkeypatch):
    storage = InMemoryStorage()
    monkeypatch.setattr("django.core.files.storage.default_storage._wrapped", storage)
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli_hr_test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "secret_hr_test"
    settings.CONTRACT_SIGNING_MODE = "hybrid"

    comp_a = Organization.objects.create(
        organization_code="COMP-A",
        organization_name="重庆沐晨人工智能科技有限公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    comp_b = Organization.objects.create(
        organization_code="COMP-B",
        organization_name="成都橙晨数据科技有限公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    comp_unconfigured = Organization.objects.create(
        organization_code="COMP-C",
        organization_name="未开通静默签子公司有限公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept_a = Organization.objects.create(
        organization_code="DEPT-A",
        organization_name="交付一部",
        organization_type="DEPARTMENT",
        parent=comp_a,
        company=comp_a,
        status="ACTIVE",
    )
    pos_eng = Position.objects.create(
        position_code="POS-ENG-C",
        position_name="标注专员",
        organization=dept_a,
        company=comp_a,
        status="ACTIVE",
    )
    pos_mgr = Position.objects.create(
        position_code="POS-MGR-C",
        position_name="项目经理",
        organization=dept_a,
        company=comp_a,
        status="ACTIVE",
    )

    cfg_a = ContractSigningEntityConfig.objects.create(
        company=comp_a,
        fadada_corp_open_id="corp_a_001",
        default_seal_id="seal_a_001",
        silent_sign_enabled=True,
        legal_representative="法人甲",
        registered_address="重庆市渝北区甲路1号",
        is_enabled=True,
    )
    cfg_b = ContractSigningEntityConfig.objects.create(
        company=comp_b,
        fadada_corp_open_id="corp_b_002",
        default_seal_id="seal_b_002",
        silent_sign_enabled=True,
        legal_representative="法人乙",
        registered_address="成都市高新区乙路2号",
        is_enabled=True,
    )

    std_lines = [
        "甲方：{{公司名称}} 乙方：{{员工姓名}} 手机：{{手机号}}",
        "开始：{{合同开始日期}} 结束：{{合同结束日期}} 试用期：{{试用期月数}}",
        "转正工资：{{转正基本工资}} M补贴：{{M管理责任补贴}}",
        "甲方（公章）：",
        "甲方签署日期：",
        "乙方（签字）：",
        "乙方签署日期：",
    ]
    std_vars = [
        "公司名称",
        "员工姓名",
        "手机号",
        "合同开始日期",
        "合同结束日期",
        "试用期月数",
        "转正基本工资",
        "M管理责任补贴",
    ]
    tpl_std, ver_std = _create_template(
        code="tpl_std_labor",
        name="普通岗标准劳动合同",
        contract_type="劳动合同",
        lines=std_lines,
        declared_variables=std_vars,
        field_mappings=[
            {"var": "M管理责任补贴", "source": "system", "required": True, "empty_display": "/"}
        ],
    )
    tpl_mgr, ver_mgr = _create_template(
        code="tpl_mgr_labor",
        name="经理岗劳动合同",
        contract_type="劳动合同",
        lines=std_lines,
        declared_variables=std_vars,
        field_mappings=[
            {"var": "M管理责任补贴", "source": "system", "required": True, "empty_display": "/"}
        ],
    )
    tpl_intern, _ = _create_template(
        code="tpl_intern_stu",
        name="在校实习协议",
        contract_type="实习协议",
        lines=[
            "甲方：{{公司名称}} 乙方：{{员工姓名}} 手机：{{手机号}} 实习：{{实习勾选}}",
            "开始：{{合同开始日期}}",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ],
        declared_variables=["公司名称", "员工姓名", "手机号", "实习勾选", "合同开始日期"],
    )
    tpl_part_time, _ = _create_template(
        code="tpl_part_time",
        name="兼职协议",
        contract_type="兼职劳务合同",
        lines=[
            (
                "甲方：{{公司名称}} 乙方：{{员工姓名}} 手机：{{手机号}} "
                "兼职：{{兼职勾选}} 日薪：{{日薪}}"
            ),
            "开始：{{合同开始日期}}",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ],
        declared_variables=["公司名称", "员工姓名", "手机号", "兼职勾选", "日薪", "合同开始日期"],
    )
    tpl_term, _ = _create_template(
        code="tpl_termination",
        name="解除劳动合同协议",
        contract_type="解除劳动合同协议",
        lines=[
            "甲方：{{公司名称}} 乙方：{{员工姓名}} 手机：{{手机号}}",
            "解除生效日：{{合同开始日期}}",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ],
        declared_variables=["公司名称", "员工姓名", "手机号", "合同开始日期"],
        term_cfg={"term_type": "fixed", "contract_years": 1, "probation_months": 0},
    )

    hr_user = User.objects.create_user(username="hr_loop_c", password="pw")
    hr_person = Person.objects.create(
        employee_no="MCE-HR-C",
        name="闭环C人事",
        company=comp_a,
        organization=dept_a,
        position=pos_eng,
    )
    UserPersonLink.objects.create(user=hr_user, person=hr_person, created_by=hr_user)
    for perm_code in (
        "hr.dispatch_contracts",
        "hr.view_employmentcontract",
        "hr.add_employmentcontract",
        "hr.change_employmentcontract",
        "hr.view_people",
        "hr.view_contract_templates",
        "hr.manage_contract_templates",
    ):
        app_label, codename = perm_code.split(".")
        hr_user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )
        grant_operation(hr_person, perm_code, scope="all")

    return {
        "comp_a": comp_a,
        "comp_b": comp_b,
        "comp_unconfigured": comp_unconfigured,
        "dept_a": dept_a,
        "pos_eng": pos_eng,
        "pos_mgr": pos_mgr,
        "cfg_a": cfg_a,
        "cfg_b": cfg_b,
        "tpl_std": tpl_std,
        "ver_std": ver_std,
        "tpl_mgr": tpl_mgr,
        "ver_mgr": ver_mgr,
        "tpl_intern": tpl_intern,
        "tpl_part_time": tpl_part_time,
        "tpl_term": tpl_term,
        "hr_user": hr_user,
        "hr_person": hr_person,
    }


def _make_person(
    env,
    *,
    emp_no: str,
    name: str,
    company=None,
    position=None,
    employment_type: str = "FULL_TIME",
    employment_status: str = Person.EmploymentStatus.EMPLOYED,
    mobile: str = "13800090001",
    training_day_one: str | None = "2026-12-15",
    account_activated: bool | None = None,
    recruitment_number: str = "",
):
    person = Person.objects.create(
        employee_no=emp_no,
        name=name,
        company=company,
        organization=env["dept_a"],
        position=position or env["pos_eng"],
        employment_type=employment_type,
        employment_status=employment_status,
        work_location="重庆-汉国中心",
        hire_date=date(2026, 12, 20),
    )
    cand = Candidate.objects.create(
        source_key=f"cand-{emp_no}",
        status="ACTIVE",
        details={
            "name": name,
            "local_training": {
                "schedule": {"day_one": training_day_one} if training_day_one else {}
            },
        },
    )
    ob_details = {
        "name": name,
        "recruitment_number": recruitment_number or f"RN-{emp_no}",
        "local_training_candidate_id": cand.pk,
        "mobile": mobile,
        "id_number": "50010119980101001X",
        "address": "重庆市渝北区示例路 10 号",
    }
    if account_activated is not None:
        ob_details["feishu_account"] = {
            "activation_status": "activated" if account_activated else "waiting"
        }
    onb = PendingOnboarding.objects.create(person=person, status="ACTIVE", details=ob_details)
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key=f"sub-{emp_no}",
        onboarding=onb,
        candidate=cand,
        bound_person=person,
        recruitment_number=ob_details["recruitment_number"],
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    OnboardingMaterialIntake.objects.create(
        receipt=receipt,
        candidate=cand,
        recruitment_number=ob_details["recruitment_number"],
        issued_by=env["hr_user"],
        token_digest=f"dig-{emp_no}",
        submitted_at=timezone.now(),
        materials={
            "name": name,
            "phone": mobile,
            "identity_number": "50010119980101001X",
            "address": "重庆市渝北区示例路 10 号",
        },
    )
    return person, onb


# ---------------------------------------------------------------------------
# TC-10 & TC-11 & TC-12: 首签激活 + 经理职务不按M覆盖 + 两类实习生 vs 纯兼职
# ---------------------------------------------------------------------------


def test_tc10_tc11_tc12_onboarding_activation_manager_role_and_intern_vs_part_time(
    loop_c_env, client
):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c1")

    # Rules: manager by position_ids (priority 10), std full-time (priority 20),
    # STUDENT_INTERN -> 实习协议 (AUTO_DISPATCH), FORMER_INTERN -> 兼职协议 (AUTO_DISPATCH)
    ContractDispatchRule.objects.create(
        name="经理岗规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        trigger_mode=ContractDispatchRule.TriggerMode.MANUAL_CONFIRM,
        priority=10,
        is_enabled=True,
        template=loop_c_env["tpl_mgr"],
        company_ids=[loop_c_env["comp_a"].pk],
        employment_types=["FULL_TIME"],
        position_ids=[loop_c_env["pos_mgr"].pk],
        condition_fingerprint="fp-mgr-c",
    )
    ContractDispatchRule.objects.create(
        name="普通全职规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        trigger_mode=ContractDispatchRule.TriggerMode.MANUAL_CONFIRM,
        priority=20,
        is_enabled=True,
        template=loop_c_env["tpl_std"],
        company_ids=[loop_c_env["comp_a"].pk],
        employment_types=["FULL_TIME"],
        condition_fingerprint="fp-std-c",
    )
    ContractDispatchRule.objects.create(
        name="在校实习生规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        trigger_mode=ContractDispatchRule.TriggerMode.AUTO_DISPATCH,
        priority=30,
        is_enabled=True,
        template=loop_c_env["tpl_intern"],
        company_ids=[loop_c_env["comp_a"].pk],
        employment_types=["STUDENT_INTERN"],
        condition_fingerprint="fp-stu-c",
    )
    ContractDispatchRule.objects.create(
        name="往届实习生规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        trigger_mode=ContractDispatchRule.TriggerMode.AUTO_DISPATCH,
        priority=40,
        is_enabled=True,
        template=loop_c_env["tpl_part_time"],
        company_ids=[loop_c_env["comp_a"].pk],
        employment_types=["FORMER_INTERN"],
        condition_fingerprint="fp-former-c",
    )

    # TC-10: unactivated account blocked; missing company blocked; missing training_day_one blocked
    p_wait, onb_wait = _make_person(
        loop_c_env,
        emp_no="MCE-TC10-1",
        name="未激活员工",
        company=loop_c_env["comp_a"],
        account_activated=False,
        training_day_one=None,
    )
    p_noco, onb_noco = _make_person(
        loop_c_env,
        emp_no="MCE-TC10-2",
        name="缺甲方员工",
        company=None,
        account_activated=True,
    )
    resp10 = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {"item_key": "wait", "person_id": p_wait.pk, "onboarding_id": onb_wait.pk},
                    {"item_key": "noco", "person_id": p_noco.pk, "onboarding_id": onb_noco.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp10.status_code == 200
    rows10 = {r["item_key"]: r for r in resp10.json()["items"]}
    assert any("账号尚未激活" in b for b in rows10["wait"]["blockers"])
    assert "合同开始日期" in rows10["wait"]["missing_fields"]
    assert any("缺少签约主体公司" in b for b in rows10["noco"]["blockers"])

    # TC-11: Manager with M=0 matches manager template; Non-manager with M=1000 matches std template
    p_mgr_no_m, onb_mgr = _make_person(
        loop_c_env,
        emp_no="MCE-TC11-1",
        name="无M经理",
        company=loop_c_env["comp_a"],
        position=loop_c_env["pos_mgr"],
        account_activated=True,
        recruitment_number="RN-MGR-0",
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-MGR-0",
        regular_p=Decimal("10000"),
        regular_a=Decimal("0"),
        regular_m=None,
        regular_base_salary=Decimal("10000"),
        inferred_pay_unit="MONTHLY",
    )
    p_eng_with_m, onb_eng = _make_person(
        loop_c_env,
        emp_no="MCE-TC11-2",
        name="有M普通岗",
        company=loop_c_env["comp_a"],
        position=loop_c_env["pos_eng"],
        account_activated=True,
        recruitment_number="RN-ENG-M",
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-ENG-M",
        regular_p=Decimal("6000"),
        regular_a=Decimal("500"),
        regular_m=Decimal("1000"),
        regular_base_salary=Decimal("7500"),
        inferred_pay_unit="MONTHLY",
    )
    resp11 = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {"item_key": "mgr", "person_id": p_mgr_no_m.pk, "onboarding_id": onb_mgr.pk},
                    {"item_key": "eng", "person_id": p_eng_with_m.pk, "onboarding_id": onb_eng.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp11.status_code == 200
    rows11 = {r["item_key"]: r for r in resp11.json()["items"]}
    assert rows11["mgr"]["template_code"] == "tpl_mgr_labor"
    assert rows11["mgr"]["resolved_fields"]["M管理责任补贴"] == "/"
    assert rows11["eng"]["template_code"] == "tpl_std_labor"
    assert rows11["eng"]["resolved_fields"]["转正基本工资"] == "7500"
    assert rows11["eng"]["resolved_fields"]["M管理责任补贴"] == "1000"

    # TC-12: STUDENT_INTERN -> 实习协议, FORMER_INTERN -> 兼职协议, PART_TIME_LABOR -> blocked
    p_stu, onb_stu = _make_person(
        loop_c_env,
        emp_no="MCE-TC12-1",
        name="在校实习生",
        company=loop_c_env["comp_a"],
        employment_type="STUDENT_INTERN",
        account_activated=True,
    )
    p_former, onb_former = _make_person(
        loop_c_env,
        emp_no="MCE-TC12-2",
        name="往届实习生",
        company=loop_c_env["comp_a"],
        employment_type="FORMER_INTERN",
        account_activated=True,
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-MCE-TC12-2",
        regular_base_salary=Decimal("200"),
        inferred_pay_unit="DAILY",
    )
    p_pt, onb_pt = _make_person(
        loop_c_env,
        emp_no="MCE-TC12-3",
        name="纯兼职默认免签",
        company=loop_c_env["comp_a"],
        employment_type="PART_TIME_LABOR",
        account_activated=True,
    )
    resp12 = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {"item_key": "stu", "person_id": p_stu.pk, "onboarding_id": onb_stu.pk},
                    {
                        "item_key": "former",
                        "person_id": p_former.pk,
                        "onboarding_id": onb_former.pk,
                    },
                    {"item_key": "pt", "person_id": p_pt.pk, "onboarding_id": onb_pt.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp12.status_code == 200
    rows12 = {r["item_key"]: r for r in resp12.json()["items"]}
    assert rows12["stu"]["template_code"] == "tpl_intern_stu"
    assert not rows12["stu"]["blocked"]
    assert rows12["former"]["template_code"] == "tpl_part_time"
    assert not rows12["former"]["blocked"]
    assert rows12["pt"]["blocked"]
    assert any("默认免签" in b for b in rows12["pt"]["blockers"])


# ---------------------------------------------------------------------------
# TC-13: 纯兼职例外项目经理提报 + 范围隔离 + 无假内部候选人 + 人事审核发放
# ---------------------------------------------------------------------------


def test_tc13_part_time_exception_pm_scope_review_and_external_dispatch(loop_c_env, client):
    pm_user = User.objects.create_user(username="pm_loop_c", password="pw")
    pm_person = Person.objects.create(
        employee_no="MCE-PM-C",
        name="项目经理甲",
        company=loop_c_env["comp_a"],
        organization=loop_c_env["dept_a"],
        position=loop_c_env["pos_mgr"],
    )
    UserPersonLink.objects.create(user=pm_user, person=pm_person, created_by=pm_user)
    pm_user.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    grant_operation(pm_person, "annotation.view_project", scope="self")

    other_pm = Person.objects.create(
        employee_no="MCE-PM-OTHER",
        name="项目经理乙",
        company=loop_c_env["comp_a"],
        organization=loop_c_env["dept_a"],
        position=loop_c_env["pos_mgr"],
    )
    cust = Customer.objects.create(
        customer_code="CUST-C-1",
        customer_name="测试客户甲",
        status="ACTIVE",
    )
    proj_own = Project.objects.create(
        project_code="PRJ-C-OWN",
        project_name="甲的项目",
        project_origin="HISTORICAL_IMPORT",
        customer=cust,
        pm=pm_person,
        is_legacy=False,
    )
    proj_other = Project.objects.create(
        project_code="PRJ-C-OTHER",
        project_name="乙的项目",
        project_origin="HISTORICAL_IMPORT",
        customer=cust,
        pm=other_pm,
        is_legacy=False,
    )
    ext_own = ExternalWorkSubject.objects.create(
        subject_code="EXT-C-001",
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        display_name="外部兼职小王",
    )
    ProjectMember.objects.create(
        project=proj_own,
        member_type=ProjectMember.MemberType.EXTERNAL,
        external_subject=ext_own,
        project_role="ANNOTATOR",
        work_type="PART_TIME",
        joined_at=timezone.now(),
        status="ACTIVE",
        name_snapshot="外部兼职小王",
    )
    ext_other = ExternalWorkSubject.objects.create(
        subject_code="EXT-C-002",
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        display_name="他项目外部人",
    )
    ProjectMember.objects.create(
        project=proj_other,
        member_type=ProjectMember.MemberType.EXTERNAL,
        external_subject=ext_other,
        project_role="ANNOTATOR",
        work_type="PART_TIME",
        joined_at=timezone.now(),
        status="ACTIVE",
        name_snapshot="他项目外部人",
    )

    cand_before = Candidate.objects.count()
    person_before = Person.objects.count()

    _login_client(client, pm_user, feishu_uid="pm_c1", employee_no=pm_person.employee_no)

    # PM cannot submit for another PM's project (403)
    bad_proj = client.post(
        "/api/v1/hr/contract-scenarios/part-time-exceptions/submit",
        data=json.dumps(
            {
                "project_id": proj_other.pk,
                "items": [{"signer_name": "非法越权", "reason": "越权提报"}],
            }
        ),
        content_type="application/json",
    )
    assert bad_proj.status_code in {403, 404}

    # PM cannot submit an external subject belonging to another project (403)
    bad_ext = client.post(
        "/api/v1/hr/contract-scenarios/part-time-exceptions/submit",
        data=json.dumps(
            {
                "project_id": proj_own.pk,
                "items": [
                    {
                        "external_subject_id": ext_other.pk,
                        "signer_name": "他项目外部人",
                        "reason": "跨项目外部人",
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert bad_ext.status_code == 403

    # PM submits own project external worker -> succeeds, NO fake Candidate/Person created
    sub_ok = client.post(
        "/api/v1/hr/contract-scenarios/part-time-exceptions/submit",
        data=json.dumps(
            {
                "project_id": proj_own.pk,
                "items": [
                    {
                        "external_subject_id": ext_own.pk,
                        "signer_name": "外部兼职小王",
                        "signer_mobile": "13900090001",
                        "pay_unit": "DAILY",
                        "salary_amount": "260",
                        "reason": "客户保密要求须破例签兼职协议",
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert sub_ok.status_code == 200
    assert sub_ok.json()["created_count"] == 1
    req_id = sub_ok.json()["results"][0]["request"]["id"]
    assert Candidate.objects.count() == cand_before
    assert Person.objects.count() == person_before

    # PM cannot review or dispatch directly (403)
    assert (
        client.post(
            f"/api/v1/hr/contract-scenarios/part-time-exceptions/{req_id}/review",
            data=json.dumps({"decision": "APPROVE", "company_id": loop_c_env["comp_a"].pk}),
            content_type="application/json",
        ).status_code
        == 403
    )

    # Switch to HR: approving without id_number or company is blocked (422)
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c13")
    no_id = client.post(
        f"/api/v1/hr/contract-scenarios/part-time-exceptions/{req_id}/review",
        data=json.dumps({"decision": "APPROVE", "company_id": loop_c_env["comp_a"].pk}),
        content_type="application/json",
    )
    assert no_id.status_code == 422

    # HR verifies identity + assigns first-sign company -> APPROVED
    approved = client.post(
        f"/api/v1/hr/contract-scenarios/part-time-exceptions/{req_id}/review",
        data=json.dumps(
            {
                "decision": "APPROVE",
                "company_id": loop_c_env["comp_a"].pk,
                "signer_id_number": "50010119990202001X",
                "signer_address": "重庆市江北区外部路 1 号",
                "review_note": "已核验身份证和首签主体",
            }
        ),
        content_type="application/json",
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    # HR dispatches part-time agreement via batch preflight without creating fake internal Person
    pf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [
                    {
                        "item_key": f"pt-{req_id}",
                        "part_time_exception_request_id": req_id,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf.status_code == 200
    pf_row = pf.json()["items"][0]
    assert not pf_row["blocked"], pf_row["blockers"]
    assert pf_row["resolved_fields"]["员工姓名"] == "外部兼职小王"
    assert pf_row["resolved_fields"]["日薪"] == "260"
    assert Candidate.objects.count() == cand_before
    assert Person.objects.count() == person_before


# ---------------------------------------------------------------------------
# TC-14: 续签双同意门槛与缺薪资标红
# ---------------------------------------------------------------------------


def test_tc14_renewal_dual_consent_and_salary_guard(loop_c_env, client):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c14")
    p, _ = _make_person(
        loop_c_env, emp_no="MCE-TC14", name="续签测试人", company=loop_c_env["comp_a"]
    )

    # Only employee agreed, PM not yet agreed -> blocked
    r_half = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": p.pk,
            "stage": "待主管确认",
            "employee_decision": "同意续签",
            "renewal_starts_on": "2027-01-01",
            "salary_snapshot": {"amount": "9000", "unit": "月"},
        },
    )
    # Both agreed, missing salary snapshot -> missing_fields flags 转正基本工资
    r_nosal = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": p.pk,
            "stage": "待人事办理",
            "employee_decision": "同意续签",
            "pm_decision": "同意续签",
            "renewal_starts_on": "2027-01-01",
        },
    )
    resp = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "RENEWAL_LIST",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_std"].pk,
                "items": [
                    {"item_key": "half", "person_id": p.pk, "renewal_id": r_half.pk},
                    {"item_key": "nosal", "person_id": p.pk, "renewal_id": r_nosal.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200
    rows = {r["item_key"]: r for r in resp.json()["items"]}
    assert rows["half"]["blocked"]
    assert any("项目经理/直属主管" in b for b in rows["half"]["blockers"])
    assert rows["nosal"]["blocked"]
    assert "转正基本工资" in rows["nosal"]["missing_fields"]
    assert not any("同意续签" in b for b in rows["nosal"]["blockers"])


# ---------------------------------------------------------------------------
# TC-15: 实习留任草稿幂等 + 65.25 天 "/" + 43.5 天剩 1 个月 + 加班不计 + 缺失不按 0 算
# ---------------------------------------------------------------------------


def test_tc15_intern_retention_6525_deduction_idempotency_and_overtime_exclusion(
    loop_c_env, client
):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c15")
    p1, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC15-1",
        name="留任满6525",
        company=loop_c_env["comp_a"],
        employment_type="STUDENT_INTERN",
    )
    p2, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC15-2",
        name="留任435天",
        company=loop_c_env["comp_a"],
        employment_type="STUDENT_INTERN",
    )
    p3, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC15-3",
        name="留任缺出勤",
        company=loop_c_env["comp_a"],
        employment_type="STUDENT_INTERN",
    )

    # Payroll fusion rows for p1: 3 * 21.75 = 65.25 normal days + overtime hours (excluded)
    for m in (date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)):
        cyc, _ = PayrollAttendanceCycle.objects.get_or_create(month=m)
        PayrollAttendanceFusionRow.objects.create(
            cycle=cyc,
            person=p1,
            employee_no=p1.employee_no,
            person_name=p1.name,
            project_attendance_days=Decimal("21.750"),
            feishu_workday_days=Decimal("0.000"),
            feishu_overtime_hours=Decimal("10.000"),
            converted_overtime_days=Decimal("1.2500"),
        )

    # 1) Create draft for p1 from PAYROLL_FUSION -> 65.25 days -> "/" & overtime excluded
    r1 = client.post(
        "/api/v1/hr/contract-scenarios/intern-retentions",
        data=json.dumps(
            {
                "person_id": p1.pk,
                "approval_instance_key": "APPR-RET-001",
                "attendance_source": "PAYROLL_FUSION",
                "attendance_period_start": "2026-09-01",
                "attendance_period_end": "2026-11-30",
            }
        ),
        content_type="application/json",
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["created"] is True
    assert d1["verified_effective_days"] == "65.25"
    assert d1["overtime_hours_excluded"] == "30.00"
    assert d1["suggested_probation_display"] == "/"

    # Idempotent replay on same approval_instance_key returns SAME single draft
    r1_dup = client.post(
        "/api/v1/hr/contract-scenarios/intern-retentions",
        data=json.dumps(
            {
                "person_id": p1.pk,
                "approval_instance_key": "APPR-RET-001",
                "attendance_source": "PAYROLL_FUSION",
            }
        ),
        content_type="application/json",
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["id"] == d1["id"]
    assert r1_dup.json()["created"] is False
    assert InternRetentionContractDraft.objects.filter(person=p1).count() == 1

    # 2) 43.5 days -> deducts 2 months -> remaining "1" month (overtime hours excluded!)
    r2 = client.post(
        "/api/v1/hr/contract-scenarios/intern-retentions",
        data=json.dumps(
            {
                "person_id": p2.pk,
                "approval_instance_key": "APPR-RET-002",
                "attendance_source": "MANUAL_IMPORT",
                "period_entries": [
                    {"period_key": "2026-10", "effective_days": "21.75", "overtime_hours": "16"},
                    {"period_key": "2026-11", "effective_days": "21.75", "overtime_hours": "8"},
                ],
            }
        ),
        content_type="application/json",
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["verified_effective_days"] == "43.50"
    assert d2["overtime_hours_excluded"] == "24.00"
    assert d2["suggested_probation_display"] == "1"

    # Duplicate period_key rejected (422)
    r_dup_period = client.post(
        "/api/v1/hr/contract-scenarios/intern-retentions",
        data=json.dumps(
            {
                "person_id": p2.pk,
                "approval_instance_key": "APPR-RET-002-BAD",
                "attendance_source": "MANUAL_IMPORT",
                "period_entries": [
                    {"period_key": "2026-10", "effective_days": "21.75"},
                    {"period_key": "2026-10", "effective_days": "21.75"},
                ],
            }
        ),
        content_type="application/json",
    )
    assert r_dup_period.status_code == 422

    # 3) Missing attendance stays None -> NEVER calculated as 0 days
    r3 = client.post(
        "/api/v1/hr/contract-scenarios/intern-retentions",
        data=json.dumps(
            {
                "person_id": p3.pk,
                "approval_instance_key": "APPR-RET-003",
                "attendance_source": "PAYROLL_FUSION",
            }
        ),
        content_type="application/json",
    )
    assert r3.status_code == 200
    assert r3.json()["verified_effective_days"] is None
    assert r3.json()["suggested_probation_display"] == ""

    # 4) HR confirms salary & probation on d1 -> READY, then preflights into batch dispatch
    upd = client.patch(
        f"/api/v1/hr/contract-scenarios/intern-retentions/{d1['id']}",
        data=json.dumps(
            {
                "confirmed_probation_months": "/",
                "confirmed_regular_salary": "8500",
                "agreed_start_date": "2027-01-01",
                "status": "READY",
            }
        ),
        content_type="application/json",
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "READY"

    pf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_std"].pk,
                "items": [{"item_key": "ret-1", "intern_retention_draft_id": d1["id"]}],
            }
        ),
        content_type="application/json",
    )
    assert pf.status_code == 200
    row = pf.json()["items"][0]
    assert not row["blocked"], row["blockers"]
    assert row["resolved_fields"]["试用期月数"] == "/"
    assert row["resolved_fields"]["转正基本工资"] == "8500"


# ---------------------------------------------------------------------------
# TC-16: 跨公司换签双文书（A 解除 + B 新签双章归档）+ B 模板写死 A 落款硬拦截
# ---------------------------------------------------------------------------


def test_tc16_cross_company_resign_dual_seals_and_hardcoded_company_guard(
    loop_c_env, client, monkeypatch
):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c16")
    p, _ = _make_person(
        loop_c_env, emp_no="MCE-TC16", name="跨司换签员工", company=loop_c_env["comp_a"]
    )

    orig_a = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "archived",
            "signed_at": "2025-01-01T09:00:00+08:00",
            "task_id": "ORIG-A-1",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2025-01-01", "ends_on": "2027-12-31"},
        },
    )

    # Hardcoded company A inside template intended for company B -> SIGNATURE_COMPANY_MISMATCH
    tpl_bad_b, _ = _create_template(
        code="tpl_bad_hardcoded_a",
        name="错写死A公司落款模板",
        contract_type="劳动合同",
        lines=[
            "甲方：重庆沐晨人工智能科技有限公司（写死落款）",
            "乙方：{{员工姓名}} 手机：{{手机号}} 工资：{{转正基本工资}}",
            "开始：{{合同开始日期}} 结束：{{合同结束日期}} 试用期：{{试用期月数}}",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ],
        declared_variables=[
            "员工姓名",
            "手机号",
            "转正基本工资",
            "合同开始日期",
            "合同结束日期",
            "试用期月数",
        ],
    )

    bad_pf = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/preflight",
        data=json.dumps(
            {
                "person_id": p.pk,
                "original_contract_id": orig_a.pk,
                "new_company_id": loop_c_env["comp_b"].pk,
                "new_starts_on": "2027-02-01",
                "termination_template_id": loop_c_env["tpl_term"].pk,
                "new_contract_template_id": tpl_bad_b.pk,
                "new_contract_field_overrides": {"转正基本工资": "9500"},
            }
        ),
        content_type="application/json",
    )
    assert bad_pf.status_code == 200
    assert bad_pf.json()["ok"] is False
    assert any("SIGNATURE_COMPANY_MISMATCH" in b for b in bad_pf.json()["blockers"])

    # Clean dispatch generates 2 separate contracts + 2 separate Fadada tasks with A seal & B seal
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch._enqueue_dispatch_items",
        lambda ids: None,
    )
    disp = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "cc-idem-001",
                "person_id": p.pk,
                "original_contract_id": orig_a.pk,
                "new_company_id": loop_c_env["comp_b"].pk,
                "new_starts_on": "2027-02-01",
                "termination_template_id": loop_c_env["tpl_term"].pk,
                "new_contract_template_id": loop_c_env["tpl_std"].pk,
                "new_contract_field_overrides": {"转正基本工资": "9500", "M管理责任补贴": "/"},
            }
        ),
        content_type="application/json",
    )
    assert disp.status_code == 200
    body = disp.json()
    assert body["termination_company_id"] == loop_c_env["comp_a"].pk
    assert body["new_company_id"] == loop_c_env["comp_b"].pk

    # Run Stage A+B on both items and verify distinct corp_open_id & seal_id!
    sent_payloads: list[dict] = []
    monkeypatch.setattr(
        "modules.integration.services.fadada_upload_and_query_keywords",
        lambda **kw: {
            "file_id": "fid-1",
            "positions": {k: [{"pageNo": 1, "x": 100.0, "y": 100.0}] for k in kw["keywords"]},
        },
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_create_word_pdf_sign_task",
        lambda payload, **kw: (
            sent_payloads.append(payload)
            or {"sign_task_id": f"TASK-{len(sent_payloads)}", "raw_status": "launched"}
        ),
    )
    r_term = process_contract_dispatch_item(
        body["termination_batch_item_id"], converter=lambda b, **kw: _make_pdf_bytes(1)
    )
    r_new = process_contract_dispatch_item(
        body["new_contract_batch_item_id"], converter=lambda b, **kw: _make_pdf_bytes(1)
    )
    assert r_term["status"] == "sent"
    assert r_new["status"] == "sent"
    assert len(sent_payloads) == 2
    assert sent_payloads[0]["initiator"]["openId"] == "corp_a_001"
    assert any(f.get("sealId") == "seal_a_001" for f in sent_payloads[0]["actors"][1]["signFields"])
    assert sent_payloads[1]["initiator"]["openId"] == "corp_b_002"
    assert any(f.get("sealId") == "seal_b_002" for f in sent_payloads[1]["actors"][1]["signFields"])


# ---------------------------------------------------------------------------
# TC-17: 历史主体反查（A 实习 B 离职 + 同期双主体冲突暂停 + is_main_contract 排除非主合同）
# ---------------------------------------------------------------------------


def test_tc17_company_resolution_intern_a_resign_b_and_ambiguity(loop_c_env):
    assert is_main_contract({"contract_type": "解除劳动合同协议"}) is False
    assert is_main_contract({"contract_type": "社保专项确认书"}) is False
    assert is_main_contract({"contract_type": "员工保密协议"}) is False
    assert is_main_contract({"contract_type": "劳动合同"}) is True

    p, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC17-1",
        name="A实习B离职",
        company=loop_c_env[
            "comp_a"
        ],  # deliberately keep person.company = A to prove we don't fall back!
        employment_status=Person.EmploymentStatus.LEFT,
    )
    # Intern contract at Company A (2025-01-01 ~ 2025-06-30)
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2025-01-01T09:00:00+08:00",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "实习协议",
            "terms": {"term_type": "fixed", "starts_on": "2025-01-01", "ends_on": "2025-06-30"},
        },
    )
    # Full-time contract at Company B (2025-07-01 ~ 2028-06-30, terminated on 2026-06-01)
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2025-07-01T09:00:00+08:00",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_b"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2025-07-01",
                "ends_on": "2028-06-30",
                "termination_effective_on": "2026-06-01",
            },
        },
    )
    # Auxiliary NDA with Company A must NEVER interfere
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2025-07-01T09:00:00+08:00",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "AUXILIARY",
            "contract_type": "保密协议",
            "terms": {"term_type": "open_ended", "starts_on": "2025-07-01", "ends_on": None},
        },
    )

    school = resolve_contract_company_for_event(
        p.pk, event_type="SCHOOL_DOC", as_of_date=date(2026, 6, 15)
    )
    assert school["ok"] is True
    assert school["company_id"] == loop_c_env["comp_a"].pk

    resign = resolve_contract_company_for_event(
        p.pk, event_type="RESIGNATION_CERT", as_of_date=date(2026, 6, 15)
    )
    assert resign["ok"] is True
    assert resign["company_id"] == loop_c_env["comp_b"].pk

    # Ambiguous overlapping main contracts across A and B -> AMBIGUOUS_COMPANY
    p_amb, _ = _make_person(
        loop_c_env, emp_no="MCE-TC17-2", name="同期冲突人", company=loop_c_env["comp_a"]
    )
    for cid in (loop_c_env["comp_a"].pk, loop_c_env["comp_b"].pk):
        EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "source": "hr_historical_material",
                "signed_at": "2026-01-01T09:00:00+08:00",
                "person_id": p_amb.pk,
                "company_id": cid,
                "contract_category": "MAIN",
                "contract_type": "劳动合同",
                "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
            },
        )
    amb = resolve_contract_company_for_event(
        p_amb.pk, event_type="IN_SERVICE", as_of_date=date(2026, 6, 1)
    )
    assert amb["ok"] is False
    assert amb["error_code"] == "AMBIGUOUS_COMPANY"


# ---------------------------------------------------------------------------
# TC-22: 社保专项确认书（其他原因必填 + 非证明推送 + 不替代主合同）
# ---------------------------------------------------------------------------


def test_tc22_social_security_special_confirmation(loop_c_env, client):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c22")
    p, _ = _make_person(
        loop_c_env, emp_no="MCE-TC22", name="社保专项员工", company=loop_c_env["comp_a"]
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2026-01-01T09:00:00+08:00",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    # OTHER without other_reason_detail -> 422
    bad_other = client.post(
        "/api/v1/hr/contract-scenarios/social-security-confirmations",
        data=json.dumps(
            {
                "person_id": p.pk,
                "labor_relation_stage": "ESTABLISHED",
                "reason_code": "OTHER",
                "other_reason_detail": "   ",
                "material_deadline": "2027-01-15",
            }
        ),
        content_type="application/json",
    )
    assert bad_other.status_code == 422

    # Valid OTHER with detail -> persisted as SPECIAL_CONFIRMATION, NOT main, NOT waiver
    ok = client.post(
        "/api/v1/hr/contract-scenarios/social-security-confirmations",
        data=json.dumps(
            {
                "person_id": p.pk,
                "labor_relation_stage": "ESTABLISHED",
                "reason_code": "OTHER",
                "other_reason_detail": "原参保地跨省系统停保延迟，预计下月完成转出",
                "material_deadline": "2027-01-15",
            }
        ),
        content_type="application/json",
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["company_id"] == loop_c_env["comp_a"].pk
    assert body["contract_category"] == "SPECIAL_CONFIRMATION"
    c = EmploymentContract.objects.get(pk=body["contract_id"])
    assert c.details["is_waiver_of_social_security"] is False
    assert is_main_contract(c.details) is False


# ---------------------------------------------------------------------------
# TC-23: 历史合同批量补录（无固定期限 + 纸质解除 + 缺依据待核对 + 幂等去重）
# ---------------------------------------------------------------------------


def test_tc23_historical_backfill_and_missing_main_contracts(loop_c_env, client):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c23")
    p_ft, _ = _make_person(
        loop_c_env, emp_no="MCE-TC23-FT", name="补录全职人", company=loop_c_env["comp_a"]
    )
    p_pt, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC23-PT",
        name="免签纯兼职人",
        company=loop_c_env["comp_a"],
        employment_type="PART_TIME_LABOR",
    )

    # Before backfill: p_ft is in missing-main-contracts, p_pt (pure part-time) is excluded
    miss1 = client.get("/api/v1/hr/contract-scenarios/missing-main-contracts")
    assert miss1.status_code == 200
    miss_ids = {row["person_id"] for row in miss1.json()["items"]}
    assert p_ft.pk in miss_ids
    assert p_pt.pk not in miss_ids

    # Backfill: 1 open-ended main contract with PDF + 1 missing-company contract (pending_review)
    pdf_b64 = base64.b64encode(_make_pdf_bytes(1)).decode()
    bf1 = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "bf-open-1",
                        "employee_no": p_ft.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "无固定期限劳动合同",
                        "contract_number": "OPEN-2026-001",
                        "term_type": "open_ended",
                        "starts_on": "2026-01-01",
                        "signed_at": "2026-01-01T09:00:00+08:00",
                        "pdf_base64": pdf_b64,
                        "reason": "历史纸质扫描件补录",
                    },
                    {
                        "request_key": "bf-noco-2",
                        "employee_no": p_ft.employee_no,
                        "contract_category": "MAIN",
                        "contract_type": "劳动合同",
                        "term_type": "fixed",
                        "starts_on": "2024-01-01",
                        "ends_on": "2025-12-31",
                        "reason": "缺公司依据转待核对",
                    },
                ]
            }
        ),
        content_type="application/json",
    )
    assert bf1.status_code == 200
    b1 = bf1.json()
    assert b1["bound_count"] == 1
    assert b1["pending_review_count"] == 1
    open_contract_id = b1["results"][0]["contract_id"]
    open_c = EmploymentContract.objects.get(pk=open_contract_id)
    assert open_c.details["terms"]["term_type"] == "open_ended"
    assert open_c.details["terms"]["ends_on"] is None

    # Idempotent re-import -> duplicate
    bf_dup = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "bf-open-1",
                        "employee_no": p_ft.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "无固定期限劳动合同",
                        "contract_number": "OPEN-2026-001",
                        "term_type": "open_ended",
                        "starts_on": "2026-01-01",
                        "reason": "重复补录",
                    }
                ]
            }
        ),
        content_type="application/json",
    )
    assert bf_dup.status_code == 200
    assert bf_dup.json()["duplicate_count"] == 1

    # Paper termination scan linked to open_contract_id updates original main termination date
    bf_term = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "bf-term-1",
                        "employee_no": p_ft.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "TERMINATION",
                        "contract_type": "解除劳动合同协议",
                        "terminates_contract_id": open_contract_id,
                        "termination_effective_on": "2026-10-01",
                        "signed_at": "2026-09-25T10:00:00+08:00",
                        "reason": "纸质解除扫描补录",
                    }
                ]
            }
        ),
        content_type="application/json",
    )
    assert bf_term.status_code == 200
    assert bf_term.json()["bound_count"] == 1
    open_c.refresh_from_db()
    assert open_c.details["terms"]["termination_effective_on"] == "2026-10-01"


# ---------------------------------------------------------------------------
# TC-24 & TC-25: 新旧主合同无缝衔接 + 保密协议不联动 + 无静默签不借章 + 迟到签署退出
# ---------------------------------------------------------------------------


def test_tc24_tc25_seamless_replacement_nda_untouched_and_no_auto_exit(
    loop_c_env, client, monkeypatch
):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c24")
    p, onb = _make_person(
        loop_c_env,
        emp_no="MCE-TC24",
        name="衔接员工",
        company=loop_c_env["comp_a"],
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    old_main = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2025-01-01T09:00:00+08:00",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2025-01-01", "ends_on": "2027-06-30"},
        },
    )
    nda = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2025-01-01T09:00:00+08:00",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "AUXILIARY",
            "contract_type": "保密协议",
            "terms": {"term_type": "open_ended", "starts_on": "2025-01-01", "ends_on": None},
        },
    )

    # New replacement contract signed early (2026-12-20), effective next month (2027-01-01)
    new_main = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_c_env["ver_std"],
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "TASK-TC24-NEW",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "signing_entity_config_id": loop_c_env["cfg_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "replaces_contract_id": old_main.pk,
            "terms": {"term_type": "fixed", "starts_on": "2027-01-01", "ends_on": "2029-12-31"},
        },
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {
            "signTaskStatus": "sign_completed",
            "finishTime": "2026-12-20T10:00:00+08:00",
        },
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_download_signed_pdf",
        lambda **kw: _make_pdf_bytes(1),
    )
    res_arch = process_word_pdf_contract_followup(new_main.pk)
    assert res_arch["status"] == "archived"

    old_main.refresh_from_db()
    nda.refresh_from_db()
    assert old_main.details["terms"]["replacement_effective_on"] == "2027-01-01"
    # Before 2027-01-01: old main is STILL in_effect (not prematurely terminated!)
    assert (
        contract_execution("signed", old_main.details["terms"], today=date(2026, 12, 25))["state"]
        == "in_effect"
    )
    # On 2027-01-01: old main seamlessly transitions to superseded (last valid day = 2026-12-31)
    exec_jan1 = contract_execution("signed", old_main.details["terms"], today=date(2027, 1, 1))
    assert exec_jan1["state"] == "superseded"
    assert exec_jan1["ends_on"] == date(2026, 12, 31)
    # NDA untouched!
    assert "replacement_effective_on" not in nda.details["terms"]
    assert "termination_effective_on" not in nda.details["terms"]

    # TC-25: Unconfigured company blocked (never borrows Company A seal)
    p_unconf, onb_unconf = _make_person(
        loop_c_env,
        emp_no="MCE-TC25-1",
        name="未开通静默签员工",
        company=loop_c_env["comp_unconfigured"],
        account_activated=True,
    )
    pf_unconf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_std"].pk,
                "items": [
                    {"item_key": "u1", "person_id": p_unconf.pk, "onboarding_id": onb_unconf.pk}
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf_unconf.status_code == 200
    assert pf_unconf.json()["items"][0]["blocked"] is True
    assert any("严禁回退母公司公章" in b for b in pf_unconf.json()["items"][0]["blockers"])

    # TC-25: Unsigned/expired/revoked contract NEVER marks Person as LEFT
    failed_c = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "TASK-TC25-EXP",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
        },
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {"signTaskStatus": "expired"},
    )
    res_exp = process_word_pdf_contract_followup(failed_c.pk)
    assert res_exp["status"] == "terminal_unsigned"
    p.refresh_from_db()
    assert p.employment_status == Person.EmploymentStatus.EMPLOYED

    # Late signature exit bug fix verification: already-LEFT person's late onboarding contract
    p_left, onb_left = _make_person(
        loop_c_env,
        emp_no="MCE-TC25-LEFT",
        name="已离职迟到签",
        company=loop_c_env["comp_a"],
        employment_status=Person.EmploymentStatus.LEFT,
    )
    change = PersonnelChange.objects.create(
        person=p_left,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=timezone.now(),
    )
    Resignation.objects.create(
        person=p_left,
        change=change,
        status="APPLIED",
        last_working_date=date(2026, 12, 18),
    )
    late_c = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_c_env["ver_std"],
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "TASK-LATE-EXIT",
            "person_id": p_left.pk,
            "onboarding_id": onb_left.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "signing_entity_config_id": loop_c_env["cfg_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-12-01", "ends_on": "2029-11-30"},
        },
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {
            "signTaskStatus": "sign_completed",
            "finishTime": "2026-12-21T10:00:00+08:00",
        },
    )
    res_late = process_word_pdf_contract_followup(late_c.pk)
    assert res_late["status"] == "archived"
    late_c.refresh_from_db()
    assert (
        late_c.details["terms"]["termination_effective_on"]
        == (date(2026, 12, 18) + timedelta(days=1)).isoformat()
    )
