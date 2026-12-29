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
    PartTimeContractExceptionRequest,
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
from modules.hr.use_cases.contract_company_resolution import EVENT_IN_SERVICE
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
    # §1.3 zero-fallback: never defaults to person.company_id
    assert d1["target_company_id"] is None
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
                "target_company_id": loop_c_env["comp_a"].pk,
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


def test_tc23_historical_backfill_without_signed_at_stays_pending_review(loop_c_env, client):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c23_no_signed_at")
    person, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC23-NOSIGNED",
        name="补录无签署时间员工",
        company=loop_c_env["comp_a"],
    )
    response = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "bf-no-signed-at",
                        "employee_no": person.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "劳动合同",
                        "contract_number": "NO-SIGNED-AT-001",
                        "term_type": "fixed",
                        "starts_on": "2026-01-01",
                        "ends_on": "2028-12-31",
                        "reason": "历史纸质合同归档",
                    }
                ]
            }
        ),
        content_type="application/json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["pending_review_count"] == 1
    contract = EmploymentContract.objects.get(pk=body["results"][0]["contract_id"])
    assert contract.details["signing_status"] == "unknown"
    assert contract.details["signed_at"] is None
    assert contract.details["pending_review"] is True
    resolved = resolve_contract_company_for_event(
        person.pk,
        event_type=EVENT_IN_SERVICE,
        as_of_date=date(2026, 12, 24),
    )
    assert resolved["ok"] is False
    assert resolved["error_code"] == "MISSING_COMPANY"


def test_tc23_historical_backfill_date_only_signed_at_uses_beijing_day(loop_c_env, client):
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_c23_bj_date")
    person, _ = _make_person(
        loop_c_env,
        emp_no="MCE-TC23-BJ-DATE",
        name="补录签署日期员工",
        company=loop_c_env["comp_a"],
    )
    response = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "bf-bj-date",
                        "employee_no": person.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "劳动合同",
                        "term_type": "fixed",
                        "starts_on": "2026-01-01",
                        "ends_on": "2028-12-31",
                        "signed_at": "2026-12-24",
                        "reason": "历史纸质合同归档",
                    }
                ]
            }
        ),
        content_type="application/json",
    )
    assert response.status_code == 200
    contract = EmploymentContract.objects.get(pk=response.json()["results"][0]["contract_id"])
    assert contract.details["signing_status"] == "signed"
    assert contract.details["signed_at"] == "2026-12-24T00:00:00+08:00"

    # Direct service-layer checks for naive datetime, whitespace-only, and invalid signed_at
    from datetime import datetime

    from modules.hr.use_cases import contract_scenarios

    svc_res = contract_scenarios.batch_backfill_historical_contracts(
        loop_c_env["hr_user"],
        {
            "items": [
                {
                    "request_key": "backfill-signed-naive-dt-1",
                    "employee_no": person.employee_no,
                    "company_id": loop_c_env["comp_a"].pk,
                    "contract_category": "MAIN",
                    "contract_type": "劳动合同",
                    "term_type": "fixed",
                    "starts_on": date(2026, 2, 1),
                    "ends_on": date(2028, 2, 1),
                    "signed_at": datetime(2026, 12, 24, 9, 30),
                    "reason": "naive datetime 补时区测试",
                },
                {
                    "request_key": "backfill-signed-blank-1",
                    "employee_no": person.employee_no,
                    "company_id": loop_c_env["comp_a"].pk,
                    "contract_category": "MAIN",
                    "contract_type": "劳动合同",
                    "term_type": "fixed",
                    "starts_on": date(2026, 3, 1),
                    "ends_on": date(2028, 3, 1),
                    "signed_at": "   ",
                    "reason": "空白签署日期测试",
                },
                {
                    "request_key": "backfill-signed-invalid-1",
                    "employee_no": person.employee_no,
                    "company_id": loop_c_env["comp_a"].pk,
                    "contract_category": "MAIN",
                    "contract_type": "劳动合同",
                    "term_type": "fixed",
                    "starts_on": date(2026, 4, 1),
                    "ends_on": date(2028, 4, 1),
                    "signed_at": "2026-13-45",
                    "reason": "非法签署日期测试",
                },
            ]
        },
    )
    naive_item, blank_item, invalid_item = svc_res["results"]

    assert naive_item["outcome"] == "bound"
    naive_contract = EmploymentContract.objects.get(pk=naive_item["contract_id"])
    assert naive_contract.details["signing_status"] == "signed"
    assert naive_contract.details["signed_at"] == "2026-12-24T09:30:00+08:00"

    assert blank_item["outcome"] == "pending_review"
    assert blank_item["pending_review"] is True
    blank_contract = EmploymentContract.objects.get(pk=blank_item["contract_id"])
    assert blank_contract.details["signing_status"] == "unknown"
    assert blank_contract.details["signed_at"] is None
    assert "缺少实际签署日期" in blank_contract.details["pending_review_reason"]

    assert invalid_item["outcome"] == "error"
    assert invalid_item["contract_id"] is None
    assert "实际签署日期格式无效" in invalid_item["message"]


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
    assert any("尚未开通电子签自动盖章" in b for b in pf_unconf.json()["items"][0]["blockers"])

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


# ---------------------------------------------------------------------------
# Audit Round 1 Regression Tests (P0/P1/P2 Hardening)
# ---------------------------------------------------------------------------


def test_audit_historical_ledger_pdfs_for_backfill_and_word_pdf(loop_c_env, client, settings):
    """历史补录 PDF 与闭环 B word_pdf 归档在历史台账中 has_original=True 且可正常下载查看。"""
    settings.HR_ONBOARDING_ENABLED = True
    hr_user = loop_c_env["hr_user"]
    for code in (
        "hr.manage_people",
        "hr.view_employmentcontract_original",
        "hr.export_employmentcontracts",
    ):
        app_label, codename = code.split(".")
        hr_user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )
        if code != "hr.manage_people":
            grant_operation(loop_c_env["hr_person"], code, scope="all")
    _login_client(client, hr_user, feishu_uid="hr_audit_pdf")

    person, _ = _make_person(
        loop_c_env,
        emp_no="MCE-AUDIT-PDF",
        name="原件查看员工",
        company=loop_c_env["comp_a"],
    )
    pdf_bytes = _make_pdf_bytes(1)
    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")

    bf = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "audit-pdf-bf-1",
                        "person_id": person.pk,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "劳动合同",
                        "contract_number": "HIST-PDF-001",
                        "term_type": "fixed",
                        "starts_on": "2026-01-01",
                        "ends_on": "2028-12-31",
                        "signed_at": "2026-01-01T10:00:00+08:00",
                        "pdf_base64": pdf_b64,
                        "pdf_filename": "hist.pdf",
                        "reason": "审计验证补录原件可看可下",
                    }
                ]
            }
        ),
        content_type="application/json",
    )
    assert bf.status_code == 200
    bf_cid = bf.json()["results"][0]["contract_id"]

    # Word PDF archived contract
    wp_c = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_c_env["ver_std"],
        details={
            "source": "fadada_word_pdf",
            "state": "archived",
            "signing_status": "signed",
            "task_id": "TASK-AUDIT-WP-1",
            "signed_at": "2026-12-01T10:00:00+08:00",
            "person_id": person.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "contract_number": "WP-PDF-001",
            "terms": {"term_type": "fixed", "starts_on": "2026-12-01", "ends_on": "2029-11-30"},
        },
    )
    wp_path = f"hr/contracts/word-pdf/{wp_c.pk}/{'a' * 16}.pdf"
    default_storage.save(wp_path, ContentFile(pdf_bytes))
    wp_c.details["pdf_path"] = wp_path
    wp_c.save(update_fields=["details"])

    listing = client.get(f"/api/v1/hr/historical-contracts?person_id={person.pk}")
    assert listing.status_code == 200
    by_id = {row["id"]: row for row in listing.json()["items"]}
    assert by_id[bf_cid]["has_original"] is True
    assert by_id[bf_cid]["can_view_original"] is True
    assert by_id[wp_c.pk]["has_original"] is True
    assert by_id[wp_c.pk]["can_view_original"] is True

    r_bf = client.get(f"/api/v1/hr/historical-contracts/{bf_cid}/pdf?download=false")
    assert r_bf.status_code == 200
    assert r_bf["Content-Type"] == "application/pdf"
    r_wp = client.get(f"/api/v1/hr/historical-contracts/{wp_c.pk}/pdf?download=false")
    assert r_wp.status_code == 200
    assert r_wp["Content-Type"] == "application/pdf"


def _make_pm_project(env, *, suffix: str):
    pm_user = User.objects.create_user(username=f"pm_audit_{suffix}", password="pw")
    pm_person = Person.objects.create(
        employee_no=f"MCE-PM-{suffix}",
        name=f"项目经理{suffix}",
        company=env["comp_a"],
        organization=env["dept_a"],
        position=env["pos_mgr"],
    )
    UserPersonLink.objects.create(user=pm_user, person=pm_person, created_by=pm_user)
    grant_operation(pm_person, "annotation.view_project", scope="self")
    cust = Customer.objects.create(
        customer_code=f"CUST-{suffix}",
        customer_name=f"客户{suffix}",
        status="ACTIVE",
    )
    project = Project.objects.create(
        project_code=f"PRJ-{suffix}",
        project_name=f"审计项目{suffix}",
        customer=cust,
        pm=pm_person,
        project_origin="HISTORICAL_IMPORT",
        is_legacy=False,
    )
    return pm_user, pm_person, project


def test_audit_external_part_time_cannot_tamper_internal_contract_and_acl_403(
    loop_c_env, client, monkeypatch
):
    """外部兼职带 replaces_contract_id 被拦截；无 hr.view_people 返回 403；PM 直调发单返回 403。"""
    from modules.hr.use_cases.contract_batch_dispatch import (
        _advance_linked_business_state_on_signed,
    )

    pm_user, _, project_own = _make_pm_project(loop_c_env, suffix="ACL")
    internal_person, _ = _make_person(
        loop_c_env,
        emp_no="MCE-AUDIT-INT",
        name="内部被保护员工",
        company=loop_c_env["comp_a"],
    )
    internal_main = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "person_id": internal_person.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "signed_at": "2026-01-01T09:00:00+08:00",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    pt_req = PartTimeContractExceptionRequest.objects.create(
        project=project_own,
        signer_name="外部防篡改兼职",
        signer_identifier="id:tamper_test_001",
        signer_mobile="13900007777",
        signer_id_number="500101199701017777",
        company=loop_c_env["comp_a"],
        pay_unit=PartTimeContractExceptionRequest.PayUnit.DAILY,
        salary_amount=Decimal("220.00"),
        reason="项目测试",
        status=PartTimeContractExceptionRequest.Status.APPROVED,
        submitted_by=pm_user,
        reviewed_by=loop_c_env["hr_user"],
    )

    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_audit_tamper")
    pf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [
                    {
                        "item_key": "pt-tamper",
                        "part_time_exception_request_id": pt_req.pk,
                        "replaces_contract_id": internal_main.pk,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf.status_code == 200
    assert pf.json()["items"][0]["blocked"] is True
    assert any("外部兼职" in b for b in pf.json()["items"][0]["blockers"])

    # Defense-in-depth: forged contract with person_id=None must not touch internal_main
    forged_pt_contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "archived",
            "person_id": None,
            "replaces_contract_id": internal_main.pk,
            "contract_category": "MAIN",
            "contract_type": "兼职劳务协议",
            "terms": {"term_type": "fixed", "starts_on": "2026-12-22", "ends_on": "2027-06-21"},
        },
    )
    _advance_linked_business_state_on_signed(forged_pt_contract)
    internal_main.refresh_from_db()
    assert "replacement_effective_on" not in internal_main.details["terms"]

    # User with dispatch/view_contract/add_contract but NO hr.view_people -> 403
    no_people_user = User.objects.create_user(username="no_view_people_hr", password="pw")
    no_people_person = Person.objects.create(
        employee_no="MCE-NO-VP",
        name="无看人权操作员",
        company=loop_c_env["comp_a"],
        organization=loop_c_env["dept_a"],
        position=loop_c_env["pos_eng"],
    )
    UserPersonLink.objects.create(
        user=no_people_user, person=no_people_person, created_by=no_people_user
    )
    for code in (
        "hr.dispatch_contracts",
        "hr.view_employmentcontract",
        "hr.add_employmentcontract",
    ):
        app_label, codename = code.split(".")
        no_people_user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )
        grant_operation(no_people_person, code, scope="all")

    _login_client(client, no_people_user, feishu_uid="no_vp_hr")
    assert client.get("/api/v1/hr/contract-scenarios/intern-retentions").status_code == 403
    assert client.get("/api/v1/hr/contract-scenarios/part-time-exceptions").status_code == 403
    assert (
        client.post(
            f"/api/v1/hr/contract-scenarios/part-time-exceptions/{pt_req.pk}/review",
            data=json.dumps({"decision": "REJECT", "review_note": "test"}),
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/hr/contract-scenarios/cross-company-resign/preflight",
            data=json.dumps(
                {
                    "person_id": internal_person.pk,
                    "original_contract_id": internal_main.pk,
                    "new_company_id": loop_c_env["comp_b"].pk,
                    "new_starts_on": "2027-01-01",
                    "termination_template_id": loop_c_env["tpl_term"].pk,
                    "new_contract_template_id": loop_c_env["tpl_std"].pk,
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/hr/contract-scenarios/historical-backfill",
            data=json.dumps(
                {
                    "items": [
                        {
                            "person_id": internal_person.pk,
                            "contract_category": "MAIN",
                            "contract_type": "劳动合同",
                            "term_type": "fixed",
                            "reason": "no perm",
                        }
                    ]
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.get("/api/v1/hr/contract-scenarios/social-security-confirmations").status_code == 403
    )

    # PM directly calling /contract-batches/dispatch -> 403
    _login_client(client, pm_user, feishu_uid="pm_audit_disp")
    resp_pm_disp = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "pm-forbid-1",
                "preview_fingerprint": "fake-fp",
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [{"item_key": "p1", "part_time_exception_request_id": pt_req.pk}],
            }
        ),
        content_type="application/json",
    )
    assert resp_pm_disp.status_code == 403

    # Non-PM without annotation.view_project calling part-time-exceptions list -> 403 (NOT 200 [])
    plain_user = User.objects.create_user(username="plain_user_no_pm", password="pw")
    plain_person = Person.objects.create(
        employee_no="MCE-PLAIN",
        name="普通无关员工",
        company=loop_c_env["comp_a"],
        organization=loop_c_env["dept_a"],
        position=loop_c_env["pos_eng"],
    )
    UserPersonLink.objects.create(user=plain_user, person=plain_person, created_by=plain_user)
    _login_client(client, plain_user, feishu_uid="plain_no_pm")
    assert client.get("/api/v1/hr/contract-scenarios/part-time-exceptions").status_code == 403


def test_audit_part_time_intra_batch_dup_concurrency_and_signature_fail_closed(
    loop_c_env, client, monkeypatch
):
    """外部兼职同批重复阻断、并发已发拦截（409）、模板落款校验读存储/解析异常 fail-closed。"""
    from modules.hr.use_cases.contract_company_resolution import (
        validate_template_fixed_company_consistency,
    )

    pm_user, _, project_own = _make_pm_project(loop_c_env, suffix="DUP")
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_audit_dup")
    pt_req = PartTimeContractExceptionRequest.objects.create(
        project=project_own,
        signer_name="外部并发兼职",
        signer_identifier="id:dup_conc_001",
        signer_mobile="13900008888",
        signer_id_number="500101199701018888",
        company=loop_c_env["comp_a"],
        pay_unit=PartTimeContractExceptionRequest.PayUnit.DAILY,
        salary_amount=Decimal("240.00"),
        reason="项目并发防重",
        status=PartTimeContractExceptionRequest.Status.APPROVED,
        submitted_by=pm_user,
        reviewed_by=loop_c_env["hr_user"],
    )

    # 1) Intra-batch duplicate part-time exception blocked
    pf_dup = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [
                    {
                        "item_key": "pt-1",
                        "part_time_exception_request_id": pt_req.pk,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    },
                    {
                        "item_key": "pt-2",
                        "part_time_exception_request_id": pt_req.pk,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    },
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf_dup.status_code == 200
    assert pf_dup.json()["blocked_count"] == 1
    assert any("同批次存在重复纯兼职例外提报单" in b for b in pf_dup.json()["items"][1]["blockers"])

    # 2) Valid single preflight -> dispatch once ok -> second dispatch with new key gets 422/409
    pf_ok = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [
                    {
                        "item_key": "pt-single",
                        "part_time_exception_request_id": pt_req.pk,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf_ok.status_code == 200
    fp = pf_ok.json()["preflight_fingerprint"]
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch._enqueue_dispatch_items",
        lambda ids: None,
    )
    disp1 = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "pt-conc-key-1",
                "preview_fingerprint": fp,
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [
                    {
                        "item_key": "pt-single",
                        "part_time_exception_request_id": pt_req.pk,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert disp1.status_code == 200
    assert disp1.json()["items"][0]["part_time_exception_request_id"] == pt_req.pk

    disp2 = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "pt-conc-key-2",
                "preview_fingerprint": fp,
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_part_time"].pk,
                "items": [
                    {
                        "item_key": "pt-single",
                        "part_time_exception_request_id": pt_req.pk,
                        "field_overrides": {"合同开始日期": "2026-12-22"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert disp2.status_code in {409, 422}

    # 3) validate_template_fixed_company_consistency fails closed on missing/corrupt storage
    broken_ver = loop_c_env["ver_std"]
    orig_path = broken_ver.source_file_path
    broken_ver.source_file_path = "hr/templates/nonexistent-missing.docx"
    ok_check, err_msg = validate_template_fixed_company_consistency(
        broken_ver,
        expected_company_id=loop_c_env["comp_a"].pk,
        expected_company_name=loop_c_env["comp_a"].organization_name,
    )
    broken_ver.source_file_path = orig_path
    assert ok_check is False
    assert "SIGNATURE_COMPANY_CHECK_FAILED" in err_msg


def test_audit_tc15_draft_blocked_salary_masked_tc17_future_renewal_and_tc24_natural_expiry(
    loop_c_env, client
):
    """TC-15 未核定拦截与薪资脱敏；TC-17 未来续签不改当前主体；TC-24 自然到期保留原结束日。"""
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_audit_tcs")
    p_intern, _ = _make_person(
        loop_c_env,
        emp_no="MCE-AUDIT-RET",
        name="未核定留任生",
        company=loop_c_env["comp_a"],
        employment_type="STUDENT_INTERN",
    )
    draft = InternRetentionContractDraft.objects.create(
        person=p_intern,
        approval_instance_key="APPR-AUDIT-DRAFT",
        target_company=loop_c_env["comp_a"],
        verified_effective_days=Decimal("65.25"),
        deducted_months=Decimal("3.0000"),
        suggested_probation_display="/",
        confirmed_regular_salary=Decimal("9200.00"),
        status=InternRetentionContractDraft.Status.DRAFT,
    )

    # DRAFT cannot pass preflight
    pf_draft = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_c_env["tpl_std"].pk,
                "items": [{"item_key": "draft-1", "intern_retention_draft_id": draft.pk}],
            }
        ),
        content_type="application/json",
    )
    assert pf_draft.status_code == 200
    assert pf_draft.json()["items"][0]["blocked"] is True
    assert any("尚未完成人事核定" in b for b in pf_draft.json()["items"][0]["blockers"])

    # Without hr.view_person_salary, list_intern_retention_drafts masks salary to None
    lst_no_sal = client.get(
        f"/api/v1/hr/contract-scenarios/intern-retentions?search={p_intern.employee_no}"
    )
    assert lst_no_sal.status_code == 200
    assert lst_no_sal.json()["items"][0]["confirmed_regular_salary"] is None

    # TC-17: Pre-signed future renewal under Company B does NOT change current IN_SERVICE Company A
    p_fut, _ = _make_person(
        loop_c_env,
        emp_no="MCE-AUDIT-FUT",
        name="提前续签员工",
        company=loop_c_env["comp_b"],
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "person_id": p_fut.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "signed_at": "2026-01-01T10:00:00+08:00",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2026-12-31"},
        },
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "person_id": p_fut.pk,
            "company_id": loop_c_env["comp_b"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "signed_at": "2026-12-15T10:00:00+08:00",
            "terms": {"term_type": "fixed", "starts_on": "2027-01-01", "ends_on": "2029-12-31"},
        },
    )
    res_now = resolve_contract_company_for_event(
        p_fut.pk, event_type=EVENT_IN_SERVICE, as_of_date=date(2026, 12, 20)
    )
    assert res_now["ok"] is True
    assert res_now["company_id"] == loop_c_env["comp_a"].pk

    # TC-24: Naturally expired contract keeps original end date (state == "expired")
    expired_exec = contract_execution(
        "signed",
        {"term_type": "fixed", "starts_on": "2024-01-01", "ends_on": "2026-12-31"},
        today=date(2027, 1, 2),
    )
    assert expired_exec["state"] == "expired"
    assert expired_exec["ends_on"] == date(2026, 12, 31)


def test_audit_r2_p2_retention_salary_mask_on_create_update_and_dept_hr_part_time_403(
    loop_c_env, client
):
    """P2#1 留任 create/update 无薪资权脱敏；P2#2 部门级 HR 访问外部兼职例外全链路 403。"""
    from django.core.exceptions import PermissionDenied

    from modules.hr.cli_contract_scenarios import handle_write_result
    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import BusinessPermissionCutover

    # --- P2 #1: create (idempotent POST) and update (empty PATCH) mask salary without perm ---
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_r2_p2_sal")
    p_ret, _ = _make_person(
        loop_c_env,
        emp_no="MCE-R2-SAL",
        name="留任脱敏测试",
        company=loop_c_env["comp_a"],
        employment_type="STUDENT_INTERN",
    )
    draft = InternRetentionContractDraft.objects.create(
        person=p_ret,
        approval_instance_key="APPR-R2-SAL",
        target_company=loop_c_env["comp_a"],
        verified_effective_days=Decimal("65.25"),
        deducted_months=Decimal("3.0000"),
        suggested_probation_display="/",
        confirmed_regular_salary=Decimal("9800.00"),
        confirmed_probation_salary=Decimal("7800.00"),
        status=InternRetentionContractDraft.Status.DRAFT,
    )

    # Without hr.view_person_salary: idempotent POST & empty PATCH MUST mask salary to None
    post_idem = client.post(
        "/api/v1/hr/contract-scenarios/intern-retentions",
        data=json.dumps(
            {
                "person_id": p_ret.pk,
                "approval_instance_key": "APPR-R2-SAL",
                "attendance_source": "MANUAL_IMPORT",
            }
        ),
        content_type="application/json",
    )
    assert post_idem.status_code == 200
    assert post_idem.json()["confirmed_regular_salary"] is None
    assert post_idem.json()["confirmed_probation_salary"] is None

    patch_empty = client.patch(
        f"/api/v1/hr/contract-scenarios/intern-retentions/{draft.pk}",
        data=json.dumps({}),
        content_type="application/json",
    )
    assert patch_empty.status_code == 200
    assert patch_empty.json()["confirmed_regular_salary"] is None
    assert patch_empty.json()["confirmed_probation_salary"] is None

    # Grant hr.view_person_salary -> returns plaintext salary
    loop_c_env["hr_user"].user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="view_person_salary")
    )
    patch_with_perm = client.patch(
        f"/api/v1/hr/contract-scenarios/intern-retentions/{draft.pk}",
        data=json.dumps({}),
        content_type="application/json",
    )
    assert patch_with_perm.status_code == 200
    assert patch_with_perm.json()["confirmed_regular_salary"] == "9800.00"
    assert patch_with_perm.json()["confirmed_probation_salary"] == "7800.00"

    # --- P2 #2: Department-scoped HR in GRANULAR mode blocked (403) on external part-time ---
    pm_user, _, project_own = _make_pm_project(loop_c_env, suffix="R2DEPT")
    pt_req = PartTimeContractExceptionRequest.objects.create(
        project=project_own,
        signer_name="外部兼职部门隔离",
        signer_identifier="id:dept_hr_403",
        signer_mobile="13900009999",
        signer_id_number="500101199701019999",
        company=loop_c_env["comp_a"],
        pay_unit=PartTimeContractExceptionRequest.PayUnit.DAILY,
        salary_amount=Decimal("260.00"),
        reason="部门级HR隔离测试",
        status=PartTimeContractExceptionRequest.Status.APPROVED,
        submitted_by=pm_user,
        reviewed_by=loop_c_env["hr_user"],
    )

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    dept_hr_user = User.objects.create_user(username="dept_hr_r2", password="pw")
    dept_hr_person = Person.objects.create(
        employee_no="MCE-DEPT-HR-R2",
        name="部门级人事",
        company=loop_c_env["comp_a"],
        organization=loop_c_env["dept_a"],
        position=loop_c_env["pos_eng"],
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentAssignment.objects.create(
        person=dept_hr_person,
        company=loop_c_env["comp_a"],
        organization=loop_c_env["dept_a"],
        position=loop_c_env["pos_eng"],
        is_primary=True,
        status="ACTIVE",
        effective_from=date(2026, 1, 1),
    )
    UserPersonLink.objects.create(user=dept_hr_user, person=dept_hr_person, created_by=dept_hr_user)
    grant_operation(dept_hr_person, "hr.dispatch_contracts", scope="all")
    grant_operation(dept_hr_person, "hr.view_employmentcontract", scope="all")
    grant_operation(dept_hr_person, "hr.view_people", scope="department")
    _login_client(client, dept_hr_user, feishu_uid="dept_hr_r2")

    # 1) list -> 403
    assert client.get("/api/v1/hr/contract-scenarios/part-time-exceptions").status_code == 403
    # 2) review -> 403
    assert (
        client.post(
            f"/api/v1/hr/contract-scenarios/part-time-exceptions/{pt_req.pk}/review",
            data=json.dumps({"decision": "REJECT", "review_note": "dept scope"}),
            content_type="application/json",
        ).status_code
        == 403
    )
    # 3) CLI handle_write_result replay -> PermissionDenied
    with pytest.raises(PermissionDenied):
        handle_write_result(
            dept_hr_user,
            "hr.contract-scenarios.part-time-exceptions.review",
            {"request_id": pt_req.pk},
        )
    # 4) batch preflight / dispatch for part-time exception -> 403
    assert (
        client.post(
            "/api/v1/hr/contract-batches/preflight",
            data=json.dumps(
                {
                    "entry_source": "CONTRACT_MANAGEMENT",
                    "selection_mode": "UNIFIED_TEMPLATE",
                    "default_template_id": loop_c_env["tpl_part_time"].pk,
                    "items": [
                        {
                            "item_key": "pt-dept-403",
                            "part_time_exception_request_id": pt_req.pk,
                            "field_overrides": {"合同开始日期": "2026-12-22"},
                        }
                    ],
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )


def test_wp14_batch_backfill_withdraws_calculated_drafts_only_on_saved_rows(
    loop_c_env, client, monkeypatch
):
    """WP 1.4：批量补录仅在成功落库行触发 withdraw_person_calculated_drafts，失败/重复行不误调。"""
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_wp14")
    p_ok, _ = _make_person(
        loop_c_env, emp_no="MCE-WP14-1", name="补录成功员工", company=loop_c_env["comp_a"]
    )
    p_err, _ = _make_person(
        loop_c_env, emp_no="MCE-WP14-2", name="补录报错员工", company=loop_c_env["comp_a"]
    )

    withdrawn_pids: list[int] = []
    monkeypatch.setattr(
        "modules.payroll.services.withdraw_person_calculated_drafts",
        lambda pid: withdrawn_pids.append(pid) or 0,
    )

    resp = client.post(
        "/api/v1/hr/contract-scenarios/historical-backfill",
        data=json.dumps(
            {
                "items": [
                    {
                        "request_key": "wp14-ok-1",
                        "employee_no": p_ok.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "无固定期限劳动合同",
                        "contract_number": "WP14-OPEN-001",
                        "term_type": "open_ended",
                        "starts_on": "2026-01-01",
                        "signed_at": "2026-01-01T09:00:00+08:00",
                        "reason": "历史补录联动撤回草稿",
                    },
                    {
                        "request_key": "wp14-ok-1",
                        "employee_no": p_ok.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "无固定期限劳动合同",
                        "contract_number": "WP14-OPEN-001",
                        "term_type": "open_ended",
                        "starts_on": "2026-01-01",
                        "reason": "重复行不得再触发撤回",
                    },
                    {
                        "request_key": "wp14-err-1",
                        "employee_no": p_err.employee_no,
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "无固定期限劳动合同",
                        "term_type": "open_ended",
                        "starts_on": "2026-01-01",
                        "ends_on": "2028-12-31",
                        "reason": "无固定期限带结束日报错行",
                    },
                    {
                        "request_key": "wp14-missing-person",
                        "employee_no": "MCE-NOT-EXIST-999",
                        "company_id": loop_c_env["comp_a"].pk,
                        "contract_category": "MAIN",
                        "contract_type": "劳动合同",
                        "term_type": "fixed",
                        "starts_on": "2026-01-01",
                        "ends_on": "2028-12-31",
                        "reason": "未匹配员工报错行",
                    },
                ]
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["bound_count"] == 1
    assert body["duplicate_count"] == 1
    assert body["error_count"] == 2
    assert withdrawn_pids == [p_ok.pk]

    saved = EmploymentContract.objects.get(pk=body["results"][0]["contract_id"])
    expected_name = loop_c_env["comp_a"].organization_name
    assert saved.details["affiliation"] == expected_name
    assert saved.details["signing_company"] == expected_name
    assert saved.details["terms"]["company_name"] == expected_name


def test_wp13_cross_company_resign_writes_company_name_fields(loop_c_env, client, monkeypatch):
    """WP 1.3：跨公司换签双文书同步写入 affiliation / signing_company / terms.company_name。"""
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_scenarios._enqueue_dispatch_items",
        lambda ids: None,
    )
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_wp13_cc")
    p, _ = _make_person(
        loop_c_env, emp_no="MCE-WP13-CC", name="换签公司名员工", company=loop_c_env["comp_a"]
    )
    orig = EmploymentContract.objects.create(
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
    resp = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "wp13-cc-resign-1",
                "person_id": p.pk,
                "original_contract_id": orig.pk,
                "new_company_id": loop_c_env["comp_b"].pk,
                "new_starts_on": "2027-01-01",
                "termination_template_id": loop_c_env["tpl_term"].pk,
                "new_contract_template_id": loop_c_env["tpl_std"].pk,
                "new_contract_field_overrides": {
                    "转正基本工资": "8000",
                    "合同结束日期": "2029-12-31",
                    "M管理责任补贴": "/",
                },
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    term_c = EmploymentContract.objects.get(pk=body["termination_contract_id"])
    new_c = EmploymentContract.objects.get(pk=body["new_contract_id"])
    assert term_c.details["affiliation"] == loop_c_env["comp_a"].organization_name
    assert term_c.details["signing_company"] == loop_c_env["comp_a"].organization_name
    assert term_c.details["terms"]["company_name"] == loop_c_env["comp_a"].organization_name
    assert new_c.details["affiliation"] == loop_c_env["comp_b"].organization_name
    assert new_c.details["signing_company"] == loop_c_env["comp_b"].organization_name
    assert new_c.details["terms"]["company_name"] == loop_c_env["comp_b"].organization_name


def test_deep_l01_person_contracts_reads_nested_terms_dates_and_open_ended(loop_c_env, client):
    """DEEP-L01：跨公司换签原主合同下拉兼容读取 details['terms'] 的期限及公司名。"""
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_deep_l01")
    p, _ = _make_person(
        loop_c_env,
        emp_no="MCE-DEEP-L01",
        name="历史期限员工",
        company=loop_c_env["comp_a"],
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    fixed_c = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-01-01",
                "ends_on": "2027-01-01",
                "company_name": "重庆沐晨科技",
            },
        },
    )
    open_c = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p.pk,
            "company_id": loop_c_env["comp_a"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {
                "term_type": "open_ended",
                "starts_on": "2027-01-02",
                "ends_on": None,
            },
        },
    )

    resp = client.get(f"/api/v1/hr/contract-scenarios/people/{p.pk}/contracts")
    assert resp.status_code == 200, resp.content
    by_id = {row["id"]: row for row in resp.json()["items"]}

    fixed_row = by_id[fixed_c.pk]
    assert fixed_row["starts_on"] == "2026-01-01"
    assert fixed_row["ends_on"] == "2027-01-01"
    assert fixed_row["company_name"] == "重庆沐晨科技"
    assert "2026-01-01 ~ 2027-01-01" in fixed_row["label"]
    assert "未填期限" not in fixed_row["label"]

    open_row = by_id[open_c.pk]
    assert open_row["starts_on"] == "2027-01-02"
    assert open_row["ends_on"] == ""
    assert "2027-01-02 ~ 无固定期限" in open_row["label"]
    assert "未填期限" not in open_row["label"]


def test_batch_cross_company_resign_preflight_dispatch_skip_and_idempotency(
    loop_c_env, client, monkeypatch
):
    """跨公司换签双文书批量预检与批量发起：自动匹配原主合同、多份冲突、限定公司A、跳过异常、独立用章与幂等重放。"""
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_scenarios._enqueue_dispatch_items",
        lambda ids: None,
    )
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_batch_cc")

    comp_a = loop_c_env["comp_a"]
    comp_b = loop_c_env["comp_b"]
    tpl_term = loop_c_env["tpl_term"]
    tpl_std = loop_c_env["tpl_std"]

    # 1) p_ok1 & p_ok2: 唯一有效主合同在公司 A（仅存 nested terms）
    p_ok1, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BCC-1",
        name="换签正常甲",
        company=comp_a,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    orig_ok1 = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p_ok1.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    p_ok2, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BCC-2",
        name="换签正常乙",
        company=comp_a,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p_ok2.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-02-01", "ends_on": "2028-12-31"},
        },
    )

    # 2) p_multi: 同时存在 2 份有效主合同 -> 未指定时标红提示多份冲突，指定后可过
    p_multi, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BCC-3",
        name="换签多合同丙",
        company=comp_a,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    multi_c1 = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p_multi.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p_multi.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-06-01", "ends_on": "2028-12-31"},
        },
    )

    # 3) p_none: 无任何有效主合同 -> 标红「未找到有效原主合同」
    p_none, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BCC-4",
        name="换签无合同丁",
        company=comp_a,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )

    # 4) p_wrong_co: 唯一主合同在公司 B，当限定 source_company_id=comp_a 时被拦截
    p_wrong_co, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BCC-5",
        name="换签错公司戊",
        company=comp_b,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p_wrong_co.pk,
            "company_id": comp_b.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    base_payload = {
        "person_ids": [p_ok1.pk, p_ok2.pk, p_multi.pk, p_none.pk, p_wrong_co.pk, p_ok1.pk],
        "source_company_id": comp_a.pk,
        "new_company_id": comp_b.pk,
        "new_starts_on": "2027-01-01",
        "termination_template_id": tpl_term.pk,
        "new_contract_template_id": tpl_std.pk,
        "shared_new_contract_overrides": {
            "转正基本工资": "8000",
            "合同结束日期": "2029-12-31",
            "M管理责任补贴": "/",
        },
    }

    from modules.hr.models import ContractDispatchBatch

    # A) Batch preflight: deduplicates person_ids (5 unique), auto-matches p_ok1/p_ok2
    pf_resp = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight",
        data=json.dumps(base_payload),
        content_type="application/json",
    )
    assert pf_resp.status_code == 200, pf_resp.content
    pf = pf_resp.json()
    assert pf["total_count"] == 5
    assert pf["sendable_count"] == 2
    assert pf["blocked_count"] == 3
    by_pid = {row["person_id"]: row for row in pf["items"]}

    assert by_pid[p_ok1.pk]["ok"] is True
    assert by_pid[p_ok1.pk]["original_contract_id"] == orig_ok1.pk
    assert "2026-01-01 ~ 2028-12-31" in by_pid[p_ok1.pk]["original_contract_label"]
    assert "未填期限" not in by_pid[p_ok1.pk]["original_contract_label"]
    assert by_pid[p_ok1.pk]["termination_company_id"] == comp_a.pk
    assert by_pid[p_ok1.pk]["new_company_id"] == comp_b.pk

    assert by_pid[p_multi.pk]["ok"] is False
    assert any("存在多份有效主合同" in b for b in by_pid[p_multi.pk]["blockers"])
    assert len(by_pid[p_multi.pk]["available_main_contracts"]) == 2

    assert by_pid[p_none.pk]["ok"] is False
    assert any("未找到有效原主合同" in b for b in by_pid[p_none.pk]["blockers"])

    assert by_pid[p_wrong_co.pk]["ok"] is False
    assert any("与所选原签约公司" in b for b in by_pid[p_wrong_co.pk]["blockers"])

    # B) Specifying original_contract_id for p_multi resolves the multi-contract conflict
    pf_resolved_resp = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight",
        data=json.dumps(
            {
                **base_payload,
                "per_person_overrides": {str(p_multi.pk): {"original_contract_id": multi_c1.pk}},
            }
        ),
        content_type="application/json",
    )
    assert pf_resolved_resp.status_code == 200, pf_resolved_resp.content
    pf_resolved = pf_resolved_resp.json()
    assert pf_resolved["sendable_count"] == 3
    assert pf_resolved["blocked_count"] == 2

    # C) Batch dispatch with skip_blocked=False rejects with 422 when any person is blocked
    disp_reject = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/batch-dispatch",
        data=json.dumps(
            {
                **base_payload,
                "idempotency_key": "batch-cc-key-reject",
                "skip_blocked": False,
            }
        ),
        content_type="application/json",
    )
    assert disp_reject.status_code == 422

    # D) Batch dispatch with skip_blocked=True dispatches 3 ok people & skips 2 blocked people
    dispatch_payload = {
        **base_payload,
        "per_person_overrides": {str(p_multi.pk): {"original_contract_id": multi_c1.pk}},
        "idempotency_key": "batch-cc-key-ok-1",
        "skip_blocked": True,
    }
    disp_resp = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/batch-dispatch",
        data=json.dumps(dispatch_payload),
        content_type="application/json",
    )
    assert disp_resp.status_code == 200, disp_resp.content
    disp = disp_resp.json()
    assert disp["total_count"] == 5
    assert disp["dispatched_count"] == 3
    assert disp["skipped_count"] == 2
    assert disp["failed_count"] == 0
    assert {r["person_id"] for r in disp["results"]} == {p_ok1.pk, p_ok2.pk, p_multi.pk}
    assert {s["person_id"] for s in disp["skipped_items"]} == {p_none.pk, p_wrong_co.pk}
    assert all(r["replayed"] is False for r in disp["results"])

    # Verify strict A/B company & seal isolation on generated contracts
    for row in disp["results"]:
        term_c = EmploymentContract.objects.get(pk=row["termination_contract_id"])
        new_c = EmploymentContract.objects.get(pk=row["new_contract_id"])
        assert term_c.details["company_id"] == comp_a.pk
        assert term_c.details["signing_entity_config_id"] == loop_c_env["cfg_a"].pk
        assert new_c.details["company_id"] == comp_b.pk
        assert new_c.details["signing_entity_config_id"] == loop_c_env["cfg_b"].pk
        assert term_c.details["company_id"] != new_c.details["company_id"]

    # E) Idempotent replay with the same idempotency_key does NOT duplicate contracts/batches
    batch_count_before = ContractDispatchBatch.objects.count()
    contract_count_before = EmploymentContract.objects.count()
    replay_resp = client.post(
        "/api/v1/hr/contract-scenarios/cross-company-resign/batch-dispatch",
        data=json.dumps(dispatch_payload),
        content_type="application/json",
    )
    assert replay_resp.status_code == 200, replay_resp.content
    replay = replay_resp.json()
    assert replay["dispatched_count"] == 3
    assert replay["skipped_count"] == 2
    assert all(r["replayed"] is True for r in replay["results"])
    assert {r["batch_id"] for r in replay["results"]} == {r["batch_id"] for r in disp["results"]}
    assert ContractDispatchBatch.objects.count() == batch_count_before
    assert EmploymentContract.objects.count() == contract_count_before


def test_batch_social_security_confirmations_full_partial_and_other_validation(loop_c_env, client):
    """社保专项确认书批量登记：全成功、部分主体冲突部分成功、OTHER 缺说明拦截。"""
    _login_client(client, loop_c_env["hr_user"], feishu_uid="hr_batch_ss")

    comp_a = loop_c_env["comp_a"]
    comp_b = loop_c_env["comp_b"]

    p1, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BSS-1",
        name="社保甲",
        company=comp_a,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p1.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    p2, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BSS-2",
        name="社保乙",
        company=comp_a,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p2.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    p_b, _ = _make_person(
        loop_c_env,
        emp_no="MCE-BSS-3",
        name="社保丙B公司",
        company=comp_b,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "state": "signed",
            "person_id": p_b.pk,
            "company_id": comp_b.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2028-12-31"},
        },
    )

    # 1) OTHER without detail -> immediate 422 before creating any record
    bad_other = client.post(
        "/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create",
        data=json.dumps(
            {
                "person_ids": [p1.pk, p2.pk],
                "labor_relation_stage": "ESTABLISHED",
                "reason_code": "OTHER",
                "other_reason_detail": "   ",
                "material_deadline": "2027-01-31",
            }
        ),
        content_type="application/json",
    )
    assert bad_other.status_code == 422

    # 2) All succeeded (with deduplication of p1)
    ok_resp = client.post(
        "/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create",
        data=json.dumps(
            {
                "person_ids": [p1.pk, p2.pk, p1.pk],
                "labor_relation_stage": "ESTABLISHED",
                "reason_code": "PRIOR_EMPLOYER_NOT_STOPPED",
                "material_deadline": "2027-01-31",
                "note": "批量登记测试",
            }
        ),
        content_type="application/json",
    )
    assert ok_resp.status_code == 200, ok_resp.content
    ok_body = ok_resp.json()
    assert ok_body["total_count"] == 2
    assert ok_body["succeeded_count"] == 2
    assert ok_body["failed_count"] == 0
    assert {it["person_id"] for it in ok_body["succeeded_items"]} == {p1.pk, p2.pk}

    # 3) Partial failure: company_id=comp_a succeeds for p1, fails for p_b (comp_b main contract)
    partial_resp = client.post(
        "/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create",
        data=json.dumps(
            {
                "person_ids": [p1.pk, p_b.pk],
                "company_id": comp_a.pk,
                "labor_relation_stage": "ESTABLISHED",
                "reason_code": "CROSS_REGION_TRANSFER",
                "material_deadline": "2027-02-28",
            }
        ),
        content_type="application/json",
    )
    assert partial_resp.status_code == 200, partial_resp.content
    partial = partial_resp.json()
    assert partial["total_count"] == 2
    assert partial["succeeded_count"] == 1
    assert partial["failed_count"] == 1
    assert partial["succeeded_items"][0]["person_id"] == p1.pk
    assert partial["failed_items"][0]["person_id"] == p_b.pk
    assert partial["failed_items"][0]["person_name"] == "社保丙B公司"
    assert "不一致" in partial["failed_items"][0]["error_message"]
