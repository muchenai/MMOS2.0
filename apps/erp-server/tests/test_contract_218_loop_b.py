"""MMOS 2.18.0 闭环 B 自动化回归测试（TC-04 ~ TC-09、TC-18、TC-27 ~ TC-31）。"""

from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.storage.memory import InMemoryStorage
from django.utils import timezone
from docx import Document
from pypdf import PdfWriter
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.hr.models import (
    Candidate,
    ContractDispatchBatch,
    ContractDispatchBatchItem,
    ContractDispatchRule,
    ContractRenewal,
    ContractSigningEntityConfig,
    ContractTemplate,
    ContractTemplateVersion,
    EmploymentContract,
    OfferCompensationSnapshot,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from modules.hr.services import (
    apply_offer_compensation_snapshots,
    process_contract_dispatch_item,
    process_word_pdf_contract_followup,
    queue_word_pdf_contract_followups,
)
from modules.hr.tasks import process_contract_dispatch_item_task
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.integration.feishu.offer_compensation_reader import (
    OFFER_COMPENSATION_FIELD_IDS,
    read_offer_compensation_snapshots,
)
from modules.integration.services import (
    FadadaWordPdfError,
    receive_fadada_callback,
)
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db

User = get_user_model()


def _make_docx_bytes(lines: list[str]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_pdf_bytes(page_count: int = 2) -> bytes:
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


@pytest.fixture
def loop_b_env(settings, monkeypatch):
    storage = InMemoryStorage()
    monkeypatch.setattr("django.core.files.storage.default_storage._wrapped", storage)
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli_hr_test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "secret_hr_test"
    settings.CONTRACT_SIGNING_MODE = "hybrid"

    company = Organization.objects.create(
        organization_code="COMP-MC",
        organization_name="重庆沐晨人工智能科技有限公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code="DEPT-DATA",
        organization_name="数据交付部",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="POS-ENG",
        position_name="数据标注工程师",
        organization=dept,
        company=company,
        status="ACTIVE",
    )
    entity_cfg = ContractSigningEntityConfig.objects.create(
        company=company,
        fadada_corp_open_id="corp_mc_001",
        default_seal_id="seal_mc_001",
        cross_page_seal_id="seal_mc_cp_001",
        silent_sign_enabled=True,
        legal_representative="张明",
        registered_address="重庆市渝北区示例路 88 号",
        contact_phone="023-60000000",
        is_enabled=True,
    )

    docx_bytes = _make_docx_bytes(
        [
            "甲方：{{公司名称}}，法定代表人：{{法定代表人}}，地址：{{公司注册地址}}",
            "乙方：{{员工姓名}}（{{员工编号}}），手机：{{手机号}}，身份证：{{身份证号}}，地址：{{通讯地址}}",
            "岗位：{{岗位名称}}，部门：{{所属部门}}，地点：{{工作地点}}",
            "期限：{{合同年限}}年，自{{合同开始日期}}至{{合同结束日期}}",
            "试用期：{{试用期月数}}个月，自{{试用期开始日期}}至{{试用期结束日期}}",
            "转正基本工资：{{转正基本工资}}元（P:{{P基础底薪}} A:{{A能力补贴}} "
            "M:{{M管理责任补贴}}）",
            "试用期基本工资：{{试用期基本工资}}元（大写：{{试用期基本工资大写}}）",
            "用工：全职{{全职勾选}} 实习{{实习勾选}} 兼职{{兼职勾选}} 劳务{{劳务勾选}}",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ]
    )
    path = default_storage.save("hr/contract-templates/test/v1.docx", ContentFile(docx_bytes))
    template = ContractTemplate.objects.create(
        code="labor_ft_std",
        name="全职标准劳动合同",
        contract_type="劳动合同",
        status=ContractTemplate.Status.PUBLISHED,
        enable_cross_page_seal=True,
        cross_page_seal_config={"position_y_ratio": 0.5, "page_range": "all"},
        default_term_config={"term_type": "fixed", "contract_years": 3, "probation_months": 3},
    )
    version = ContractTemplateVersion.objects.create(
        template=template,
        version_no=1,
        source_file_path=path,
        file_name="labor_v1.docx",
        file_sha256="a" * 64,
        declared_variables=[
            "公司名称",
            "法定代表人",
            "公司注册地址",
            "员工姓名",
            "员工编号",
            "手机号",
            "身份证号",
            "通讯地址",
            "岗位名称",
            "所属部门",
            "工作地点",
            "合同年限",
            "合同开始日期",
            "合同结束日期",
            "试用期月数",
            "试用期开始日期",
            "试用期结束日期",
            "转正基本工资",
            "试用期基本工资",
            "试用期基本工资大写",
            "P基础底薪",
            "A能力补贴",
            "M管理责任补贴",
            "全职勾选",
            "实习勾选",
            "兼职勾选",
            "劳务勾选",
        ],
        field_mappings=[
            {"var": "A能力补贴", "source": "system", "required": True, "empty_display": "0"},
            {"var": "M管理责任补贴", "source": "system", "required": True, "empty_display": "/"},
        ],
        detected_anchors={"corp_seal": 1, "person_sign": 1, "corp_date": 1, "person_date": 1},
        enable_cross_page_seal_snapshot=True,
        cross_page_seal_config_snapshot={"position_y_ratio": 0.5, "page_range": "all"},
        default_term_config_snapshot={
            "term_type": "fixed",
            "contract_years": 3,
            "probation_months": 3,
        },
        inspection_ok=True,
    )
    template.current_version = version
    template.save(update_fields=["current_version"])

    rule = ContractDispatchRule.objects.create(
        name="全职入职标准规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        trigger_mode=ContractDispatchRule.TriggerMode.MANUAL_CONFIRM,
        priority=10,
        is_enabled=True,
        template=template,
        company_ids=[company.pk],
        employment_types=["FULL_TIME"],
        condition_fingerprint="fp-ft-mc",
    )

    hr_user = User.objects.create_user(username="hr_dispatcher", password="pw")
    hr_person = Person.objects.create(
        employee_no="MCE-HR-DISP",
        name="人事专员",
        company=company,
        organization=dept,
        position=pos,
    )
    UserPersonLink.objects.create(user=hr_user, person=hr_person, created_by=hr_user)
    for perm_code in (
        "hr.dispatch_contracts",
        "hr.view_employmentcontract",
        "hr.view_people",
        "hr.view_contract_templates",
    ):
        app_label, codename = perm_code.split(".")
        hr_user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )
        grant_operation(hr_person, perm_code, scope="all")

    return {
        "company": company,
        "dept": dept,
        "pos": pos,
        "entity_cfg": entity_cfg,
        "template": template,
        "version": version,
        "rule": rule,
        "hr_user": hr_user,
    }


def _create_person_with_onboarding(
    env,
    *,
    emp_no: str,
    name: str,
    recruitment_number: str,
    mobile: str = "13800138001",
    id_number: str = "50010119980101001X",
    address: str = "重庆市渝北区示例街道 10 号",
    training_day_one: str | None = "2026-12-15",
    hire_date: date | None = date(2026, 12, 20),
):
    person = Person.objects.create(
        employee_no=emp_no,
        name=name,
        company=env["company"],
        organization=env["dept"],
        position=env["pos"],
        employment_type="FULL_TIME",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
        work_location="重庆-汉国中心",
        hire_date=hire_date,
    )
    cand = Candidate.objects.create(
        source_key=f"cand-{recruitment_number}",
        status="ACTIVE",
        details={
            "name": name,
            "local_training": {
                "schedule": {"day_one": training_day_one} if training_day_one else {},
            },
        },
    )
    onboarding = PendingOnboarding.objects.create(
        person=person,
        status="ACTIVE",
        details={
            "name": name,
            "recruitment_number": recruitment_number,
            "local_training_candidate_id": cand.pk,
            "mobile": mobile,
            "id_number": id_number,
            "address": address,
            "feishu_account": {"activation_status": "activated"},
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key=f"sub-{recruitment_number}",
        onboarding=onboarding,
        candidate=cand,
        bound_person=person,
        recruitment_number=recruitment_number,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    OnboardingMaterialIntake.objects.create(
        receipt=receipt,
        candidate=cand,
        recruitment_number=recruitment_number,
        issued_by=env["hr_user"],
        token_digest=f"digest-{recruitment_number}",
        submitted_at=timezone.now(),
        materials={
            "name": name,
            "phone": mobile,
            "identity_number": id_number,
            "address": address,
        },
    )
    return person, onboarding, cand


# ---------------------------------------------------------------------------
# TC-04: Offer 薪酬同步与强清洗红线
# ---------------------------------------------------------------------------


def test_tc04_offer_compensation_cleaning_and_preflight_block(loop_b_env, client, caplog):
    person_ok, onb_ok, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="MCE10001", name="张三", recruitment_number="RN-2026-001"
    )
    person_bad, onb_bad, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="MCE10002", name="李四", recruitment_number="RN-2026-002"
    )

    field_defs = [
        {"field_id": fid, "field_name": key, "type": 1}
        for key, fid in OFFER_COMPENSATION_FIELD_IDS.items()
    ]
    records = [
        # Non-approved -> MUST be ignored
        {
            "record_id": "rec_pending",
            "created_time": 1765000000000,
            "fields": {
                "recruitment_number": "RN-2026-001",
                "approval_status": "审批中",
                "regular_p": "99999",
                "regular_a": "0",
                "regular_m": "0",
                "probation_p": "99999",
                "probation_a": "0",
                "probation_m": "0",
            },
        },
        # Older approved duplicate
        {
            "record_id": "rec_old",
            "created_time": 1765100000000,
            "fields": {
                "recruitment_number": "RN-2026-001",
                "approval_status": "通过",
                "regular_p": "5000",
                "regular_a": "/",
                "regular_m": "/",
                "probation_p": "4000",
                "probation_a": "/",
                "probation_m": "/",
            },
        },
        # Latest approved duplicate -> MUST win: regular 8500, probation 6800
        {
            "record_id": "rec_latest",
            "created_time": 1765200000000,
            "fields": {
                "recruitment_number": "RN-2026-001",
                "approval_status": "通过",
                "employment_nature": "全职",
                "regular_p": "7000",
                "regular_a": "/",
                "regular_m": "1500",
                "performance_v_raw": "季度绩效2000",
                "probation_p": "5800",
                "probation_a": "1000",
                "probation_m": "/",
                "regular_salary_raw": "8500元/月",
            },
        },
        # Invalid salary text "待定" -> records salary_parse_error without crashing sync
        {
            "record_id": "rec_bad",
            "created_time": 1765200000000,
            "fields": {
                "recruitment_number": "RN-2026-002",
                "approval_status": "通过",
                "regular_p": "待定",
                "regular_a": "0",
                "regular_m": "0",
                "probation_p": "6000",
                "probation_a": "0",
                "probation_m": "0",
            },
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "tenant_access_token" in url:
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200}
            )
        if "/tenant/v2/tenant/query" in url:
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant-test"}}}
            )
        if "/fields" in url:
            return httpx.Response(
                200, json={"code": 0, "data": {"items": field_defs, "has_more": False}}
            )
        if "/records/search" in url or "/records" in url:
            return httpx.Response(
                200, json={"code": 0, "data": {"items": records, "has_more": False}}
            )
        return httpx.Response(404, json={"code": 404})

    with caplog.at_level("WARNING", logger="modules.integration.offer_compensation"):
        cleaned = read_offer_compensation_snapshots(
            {
                "tenant_key": "tenant-test",
                "base_id": "appBase001",
                "table_id": "tblY0I2ZMgD6XbQ8",
            },
            transport=httpx.MockTransport(handler),
        )

    assert len(cleaned) == 2
    # Duplicate warning logged WITHOUT salary numbers
    assert any("RN-2026-001" in rec.message for rec in caplog.records)
    for rec in caplog.records:
        assert "8500" not in rec.message
        assert "7000" not in rec.message

    summary = apply_offer_compensation_snapshots(cleaned)
    assert summary["synced"] == 2
    assert summary["parse_errors"] == 1
    assert summary["mirrored_onboardings"] == 2

    snap_ok = OfferCompensationSnapshot.objects.get(recruitment_number="RN-2026-001")
    assert snap_ok.regular_base_salary == Decimal("8500.00")
    assert snap_ok.probation_base_salary == Decimal("6800.00")
    assert snap_ok.regular_a == Decimal("0.00")
    assert snap_ok.performance_v_raw == "季度绩效2000"
    assert snap_ok.inferred_pay_unit == "MONTHLY"

    onb_ok.refresh_from_db()
    assert onb_ok.details["offer_compensation_snapshot"]["regular_base_salary"] == "8500.00"

    # Preflight verifies RMB uppercase & empty_display & blocks "待定"
    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr1")
    resp = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {"item_key": "ok", "onboarding_id": onb_ok.pk, "person_id": person_ok.pk},
                    {"item_key": "bad", "onboarding_id": onb_bad.pk, "person_id": person_bad.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200
    data = resp.json()
    ok_row = next(r for r in data["items"] if r["item_key"] == "ok")
    bad_row = next(r for r in data["items"] if r["item_key"] == "bad")
    assert ok_row["blocked"] is False
    assert ok_row["resolved_fields"]["转正基本工资"] == "8500"
    assert ok_row["resolved_fields"]["试用期基本工资"] == "6800"
    assert ok_row["resolved_fields"]["试用期基本工资大写"] == "陆仟捌佰元整"
    assert ok_row["resolved_fields"]["A能力补贴"] == "0"
    assert bad_row["blocked"] is True
    assert any("Offer 薪酬清洗异常" in b for b in bad_row["blockers"])


# ---------------------------------------------------------------------------
# TC-05: 培训开始日红线（绝不回退入职日/今天）+ 修改年限/试用期动态重算
# ---------------------------------------------------------------------------


def test_tc05_training_start_date_and_dynamic_term_recalculation(loop_b_env, client):
    p_with_train, onb_with, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE10011",
        name="王五",
        recruitment_number="RN-TC05-1",
        training_day_one="2024-02-29",  # Leap year test
        hire_date=date(2024, 3, 15),
    )
    p_no_train, onb_no, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE10012",
        name="赵六",
        recruitment_number="RN-TC05-2",
        training_day_one=None,  # Missing training start date!
        hire_date=date(2026, 12, 20),
    )
    for rn in ("RN-TC05-1", "RN-TC05-2"):
        OfferCompensationSnapshot.objects.create(
            recruitment_number=rn,
            approval_status="通过",
            regular_p=Decimal("7000"),
            regular_a=Decimal("0"),
            regular_m=Decimal("1500"),
            regular_base_salary=Decimal("8500"),
            probation_p=Decimal("6800"),
            probation_a=Decimal("0"),
            probation_m=Decimal("0"),
            probation_base_salary=Decimal("6800"),
        )

    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr5")
    resp = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {
                        "item_key": "leap",
                        "onboarding_id": onb_with.pk,
                        "person_id": p_with_train.pk,
                        "field_overrides": {"合同年限": "1", "试用期月数": "0"},
                    },
                    {
                        "item_key": "missing",
                        "onboarding_id": onb_no.pk,
                        "person_id": p_no_train.pk,
                    },
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200
    rows = {r["item_key"]: r for r in resp.json()["items"]}

    # Uses training start date (2024-02-29), NOT hire_date; 1y -> 2025-02-27; 0 prob -> /
    assert rows["leap"]["blocked"] is False
    assert rows["leap"]["resolved_fields"]["合同开始日期"] == "2024年02月29日"
    assert rows["leap"]["resolved_fields"]["合同结束日期"] == "2025年02月27日"
    assert rows["leap"]["resolved_fields"]["试用期月数"] == "/"
    assert rows["leap"]["resolved_fields"]["试用期开始日期"] == "/"
    assert rows["leap"]["resolved_fields"]["试用期结束日期"] == "/"

    # Missing training start date MUST remain empty and block (never fallback!)
    assert rows["missing"]["blocked"] is True
    assert rows["missing"]["resolved_fields"]["合同开始日期"] == ""
    assert "合同开始日期" in rows["missing"]["missing_fields"]


# ---------------------------------------------------------------------------
# TC-06 & TC-18 & TC-27~31: 三入口、防重、不回写 Person、101 上限、指纹防过期、幂等、受控字段只读
# ---------------------------------------------------------------------------


def test_tc06_tc18_tc27_to_tc31_batch_invariants(
    loop_b_env, client, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch.convert_docx_to_pdf",
        lambda docx_bytes, **kw: (_make_pdf_bytes(2), 2, (595.0, 842.0)),
    )
    enqueued_ids: list[int] = []
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch._enqueue_dispatch_items",
        lambda ids: enqueued_ids.extend(ids),
    )

    p1, onb1, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="MCE20001", name="陈一", recruitment_number="RN-B1"
    )
    p2, onb2, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE20002",
        name="陈二",
        recruitment_number="RN-B2",
        training_day_one=None,  # blocked row
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-B1",
        approval_status="通过",
        regular_p=Decimal("8500"),
        regular_a=Decimal("0"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("8500"),
        probation_p=Decimal("6800"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("6800"),
    )

    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr6")

    # TC-27: 101 people hard cap -> 422
    resp_101 = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "CONTRACT_MANAGEMENT",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_b_env["template"].pk,
                "items": [{"item_key": f"k-{i}", "person_id": p1.pk} for i in range(101)],
            }
        ),
        content_type="application/json",
    )
    assert resp_101.status_code == 422

    # Server-side readonly protection on controlled field (员工姓名 / 公司名称)
    resp_ro = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {
                        "item_key": "r1",
                        "onboarding_id": onb1.pk,
                        "person_id": p1.pk,
                        "field_overrides": {"员工姓名": "非法篡改名"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert resp_ro.status_code == 422

    # Renewal MUST NOT reuse initial Offer snapshot
    renewal = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": p1.pk,
            "stage": "待人事办理",
            "renewal_starts_on": "2027-01-01",
            # No salary_snapshot -> must stay blank, NOT read Offer 8500!
        },
    )
    resp_ren = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "RENEWAL_LIST",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_b_env["template"].pk,
                "items": [{"item_key": "ren1", "renewal_id": renewal.pk, "person_id": p1.pk}],
            }
        ),
        content_type="application/json",
    )
    assert resp_ren.status_code == 200
    ren_row = resp_ren.json()["items"][0]
    assert ren_row["resolved_fields"]["转正基本工资"] == ""
    assert "转正基本工资" in ren_row["missing_fields"]

    # Preview PDF with 1 valid + 1 blocked row
    base_items = [
        {
            "item_key": "k1",
            "onboarding_id": onb1.pk,
            "person_id": p1.pk,
            "field_overrides": {"工作地点": "临时覆盖地点-绝不回写主库"},
        },
        {"item_key": "k2", "onboarding_id": onb2.pk, "person_id": p2.pk},
    ]
    prev_resp = client.post(
        "/api/v1/hr/contract-batches/preview-pdf",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": base_items,
                "skip_blocked": True,
            }
        ),
        content_type="application/json",
    )
    assert prev_resp.status_code == 200
    assert prev_resp["Content-Type"] == "application/pdf"
    assert prev_resp["X-MMOS-Pdf-Pages"] == "2"
    fp = prev_resp["X-MMOS-Preview-Fingerprint"]
    assert len(fp) == 64

    # TC-18: Stale preview fingerprint -> 409 PREVIEW_STALE
    stale_resp = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "idem-stale",
                "preview_fingerprint": "0" * 64,
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "skip_blocked": True,
                "items": base_items,
            }
        ),
        content_type="application/json",
    )
    assert stale_resp.status_code == 409
    assert "PREVIEW_STALE" in stale_resp.json()["detail"]

    # TC-31: Blocked row without skip_blocked=True -> 422
    no_skip_resp = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "idem-noskip",
                "preview_fingerprint": fp,
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "skip_blocked": False,
                "items": base_items,
            }
        ),
        content_type="application/json",
    )
    assert no_skip_resp.status_code == 422

    # Valid dispatch with skip_blocked=True
    disp_payload = {
        "idempotency_key": "idem-ok-001",
        "preview_fingerprint": fp,
        "entry_source": "ONBOARDING_LIST",
        "selection_mode": "RULE_MATCHED",
        "skip_blocked": True,
        "items": base_items,
    }
    with django_capture_on_commit_callbacks(execute=True):
        disp_resp = client.post(
            "/api/v1/hr/contract-batches/dispatch",
            data=json.dumps(disp_payload),
            content_type="application/json",
        )
    assert disp_resp.status_code == 200
    batch_data = disp_resp.json()
    assert batch_data["queued_count"] == 1
    assert batch_data["skipped_count"] == 1
    assert len(enqueued_ids) == 1

    # TC-06: field_overrides NEVER mutated Person master
    p1.refresh_from_db()
    assert p1.work_location == "重庆-汉国中心"

    # TC-18: Idempotent replay returns same batch without duplicating
    replay_resp = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(disp_payload),
        content_type="application/json",
    )
    assert replay_resp.status_code == 200
    assert replay_resp.json()["id"] == batch_data["id"]
    assert ContractDispatchBatch.objects.count() == 1

    # TC-06: In-flight dedup blocks second onboarding dispatch for onb1
    dup_resp = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [{"item_key": "dup", "onboarding_id": onb1.pk, "person_id": p1.pk}],
            }
        ),
        content_type="application/json",
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["items"][0]["blocked"] is True
    assert any("禁止重复发起" in b for b in dup_resp.json()["items"][0]["blockers"])

    # Audit log contains ZERO PII (no mobile / id_number / salary)
    op = BusinessOperation.objects.filter(action="contract_dispatch_batch.created").latest("id")
    audit_blob = json.dumps(op.after, ensure_ascii=False)
    assert "13800138001" not in audit_blob
    assert "50010119980101001X" not in audit_blob
    assert "8500" not in audit_blob


# ---------------------------------------------------------------------------
# TC-07: 两段式静默签、4 锚点拦截（0 额度消耗）、多页骑缝章、单页跳过骑缝章、回调/轮询幂等归档
# ---------------------------------------------------------------------------


def test_tc07_two_stage_signing_cross_page_seal_and_idempotent_archival(
    loop_b_env, client, monkeypatch
):
    p1, onb1, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="MCE30001", name="孙七", recruitment_number="RN-TC07"
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-TC07",
        approval_status="通过",
        regular_p=Decimal("8500"),
        regular_a=Decimal("0"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("8500"),
        probation_p=Decimal("6800"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("6800"),
    )

    batch = ContractDispatchBatch.objects.create(
        idempotency_key="idem-tc07",
        entry_source="ONBOARDING_LIST",
        selection_mode="RULE_MATCHED",
        total_count=1,
        queued_count=1,
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        dispatch_batch=batch,
        details={
            "source": "fadada_word_pdf",
            "state": "launch_pending",
            "person_id": p1.pk,
            "onboarding_id": onb1.pk,
            "company_id": loop_b_env["company"].pk,
            "signing_entity_config_id": loop_b_env["entity_cfg"].pk,
            "contract_type": "劳动合同",
        },
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=p1,
        onboarding_id=onb1.pk,
        scene="ONBOARDING",
        company=loop_b_env["company"],
        signing_entity_config_id=loop_b_env["entity_cfg"].pk,
        template_version=loop_b_env["version"],
        contract=contract,
        resolved_fields={
            "员工姓名": "孙七",
            "手机号": "13800138001",
            "公司名称": "重庆沐晨人工智能科技有限公司",
        },
        item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
    )

    # Case 1: Missing anchor -> FAILED immediately, create_task NOT called (0 quota consumed)
    create_calls: list[dict] = []
    monkeypatch.setattr(
        "modules.integration.services.fadada_upload_and_query_keywords",
        lambda **kw: {
            "file_id": "fdd_file_1",
            "positions": {
                "甲方（公章）：": [{"pageNo": 2, "x": 100, "y": 200}],
                "乙方（签字）：": [{"pageNo": 2, "x": 300, "y": 200}],
                "甲方签署日期：": [{"pageNo": 2, "x": 100, "y": 150}],
                # Missing 乙方签署日期：
            },
        },
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_create_word_pdf_sign_task",
        lambda payload, **kw: (
            create_calls.append(payload) or {"sign_task_id": f"T-TASK-{len(create_calls)}"}
        ),
    )
    res_missing = process_contract_dispatch_item(
        item.pk, converter=lambda b, **kw: _make_pdf_bytes(2)
    )
    assert res_missing["error_code"] == "ANCHOR_NOT_FOUND"
    assert len(create_calls) == 0

    # Reset to QUEUED for Case 2: Multi-page PDF -> cross-page seal APPLIED + silent corp sign
    item.item_status = ContractDispatchBatchItem.ItemStatus.QUEUED
    item.save(update_fields=["item_status"])
    contract.details["state"] = "launch_pending"
    contract.save(update_fields=["details"])

    full_positions = {
        "甲方（公章）：": [{"pageNo": 2, "x": 100, "y": 200}],
        "乙方（签字）：": [{"pageNo": 2, "x": 300, "y": 200}],
        "甲方签署日期：": [{"pageNo": 2, "x": 100, "y": 150}],
        "乙方签署日期：": [{"pageNo": 2, "x": 300, "y": 150}],
    }
    monkeypatch.setattr(
        "modules.integration.services.fadada_upload_and_query_keywords",
        lambda **kw: {"file_id": "fdd_file_2", "positions": full_positions},
    )
    res_multi = process_contract_dispatch_item(
        item.pk, converter=lambda b, **kw: _make_pdf_bytes(2)
    )
    assert res_multi["status"] == "sent"
    assert res_multi["cross_page_seal_applied"] is True
    assert len(create_calls) == 1
    sent_payload = create_calls[0]
    assert sent_payload["signInOrder"] is True
    assert sent_payload["autoStart"] is True
    assert sent_payload["autoFinish"] is True
    corp_actor = next(a for a in sent_payload["actors"] if a["actor"]["actorType"] == "corp")
    assert corp_actor["signConfigInfo"]["orderNo"] == 2
    assert corp_actor["signConfigInfo"]["freeLogin"] is True
    doc_fields = sent_payload["docs"][0]["docFields"]
    cross_page_field = next(f for f in doc_fields if f["fieldType"] == "corp_seal_cross_page")
    assert cross_page_field["position"]["positionPageNo"] == 1
    assert any(
        ref["fieldDocId"] == "1"
        and ref["fieldId"] == cross_page_field["fieldId"]
        and bool(ref.get("sealId"))
        for ref in corp_actor["signFields"]
    )

    # Case 3: Single-page PDF -> cross-page seal SKIPPED cleanly
    contract_1p = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        dispatch_batch=batch,
        details={
            "source": "fadada_word_pdf",
            "state": "launch_pending",
            "person_id": p1.pk,
            "company_id": loop_b_env["company"].pk,
            "signing_entity_config_id": loop_b_env["entity_cfg"].pk,
            "contract_type": "补充协议",
        },
    )
    item_1p = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=p1,
        scene="ONBOARDING",
        company=loop_b_env["company"],
        signing_entity_config_id=loop_b_env["entity_cfg"].pk,
        template_version=loop_b_env["version"],
        contract=contract_1p,
        resolved_fields={"员工姓名": "孙七", "手机号": "13800138001"},
        item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
    )
    res_1p = process_contract_dispatch_item(
        item_1p.pk, converter=lambda b, **kw: _make_pdf_bytes(1)
    )
    assert res_1p["status"] == "sent"
    assert res_1p["cross_page_seal_applied"] is False

    # Case 4: Signing URL endpoint + Callback + 5-min polling idempotent archival
    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr7")
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_signing_url",
        lambda **kw: "https://sign.fadada.com/h5/task-xyz",
    )
    url_resp = client.post(f"/api/v1/hr/contracts/{contract.pk}/signing-url")
    assert url_resp.status_code == 200
    assert url_resp.json()["signing_url"] == "https://sign.fadada.com/h5/task-xyz"

    # Callback triggers word_pdf followup
    followup_called: list[int] = []
    monkeypatch.setattr(
        "modules.hr.services.request_word_pdf_contract_followup",
        lambda cid: followup_called.append(cid) or True,
    )
    cb_event = receive_fadada_callback(
        json.dumps(
            {"event": "sign-task-finished", "bizContent": {"signTaskId": "T-TASK-1"}}
        ).encode(),
        "application/json",
        {},
    )
    assert cb_event.queued is True
    assert contract.pk in followup_called

    # 5-min sweep picks up due contract
    contract.next_followup_at = timezone.now() - timezone.timedelta(minutes=1)
    contract.save(update_fields=["next_followup_at"])
    queued_count = queue_word_pdf_contract_followups()
    assert queued_count >= 1

    # Archival runs idempotently (second call does NOT re-download or overwrite)
    download_calls = 0

    def fake_download(**kw):
        nonlocal download_calls
        download_calls += 1
        return _make_pdf_bytes(2)

    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {"signTaskStatus": "sign_completed", "businessId": "CTR-2026-007"},
    )
    monkeypatch.setattr("modules.integration.services.fadada_download_signed_pdf", fake_download)
    arch1 = process_word_pdf_contract_followup(contract.pk)
    arch2 = process_word_pdf_contract_followup(contract.pk)
    assert arch1["status"] == "archived"
    assert arch2["status"] == "already_archived"
    assert download_calls == 1

    contract.refresh_from_db()
    item.refresh_from_db()
    p1.refresh_from_db()
    assert contract.details["state"] == "archived"
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.SIGNED
    assert p1.employment_status == Person.EmploymentStatus.EMPLOYED


# ---------------------------------------------------------------------------
# TC-08: 阶段 B 超时转 NEEDS_REVIEW 不自动重发 + 外部法大大认领三要素与重复绑定 409
# ---------------------------------------------------------------------------


def test_tc08_stage_b_timeout_needs_review_and_external_claim(loop_b_env, client, monkeypatch):
    p1, onb1, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE40001",
        name="周八",
        recruitment_number="RN-TC08",
        mobile="13900139008",
    )
    batch = ContractDispatchBatch.objects.create(
        idempotency_key="idem-tc08",
        entry_source="CONTRACT_MANAGEMENT",
        selection_mode="UNIFIED_TEMPLATE",
        total_count=1,
        queued_count=1,
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        dispatch_batch=batch,
        details={
            "source": "fadada_word_pdf",
            "state": "launch_pending",
            "person_id": p1.pk,
            "company_id": loop_b_env["company"].pk,
            "signing_entity_config_id": loop_b_env["entity_cfg"].pk,
        },
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=p1,
        scene="ONBOARDING",
        company=loop_b_env["company"],
        signing_entity_config_id=loop_b_env["entity_cfg"].pk,
        template_version=loop_b_env["version"],
        contract=contract,
        resolved_fields={"员工姓名": "周八", "手机号": "13900139008"},
        item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
    )

    full_positions = {
        "甲方（公章）：": [{"pageNo": 1, "x": 100, "y": 200}],
        "乙方（签字）：": [{"pageNo": 1, "x": 300, "y": 200}],
        "甲方签署日期：": [{"pageNo": 1, "x": 100, "y": 150}],
        "乙方签署日期：": [{"pageNo": 1, "x": 300, "y": 150}],
    }
    monkeypatch.setattr(
        "modules.integration.services.fadada_upload_and_query_keywords",
        lambda **kw: {"file_id": "fdd_file_8", "positions": full_positions},
    )
    monkeypatch.setattr(
        "modules.integration.services.fadada_create_word_pdf_sign_task",
        MagicMock(
            side_effect=FadadaWordPdfError(
                "FADADA_CREATE_UNKNOWN", "timeout", retryable=False, outcome_unknown=True
            )
        ),
    )
    alerts: list[dict] = []
    monkeypatch.setattr(
        "modules.integration.services.notify_contract_needs_review",
        lambda **kw: alerts.append(kw) or True,
    )

    res = process_contract_dispatch_item(item.pk, converter=lambda b, **kw: _make_pdf_bytes(1))
    assert res["status"] == "needs_review"
    item.refresh_from_db()
    contract.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW
    assert contract.details["state"] == "needs_review"
    assert len(alerts) == 1
    assert "13900139008" not in json.dumps(alerts[0])

    # External claim 3-factor validation
    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr8")

    # Wrong corp -> 422
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {
            "ownerId": {"openId": "other_corp_999"},
            "signTaskStatus": "sign_progress",
            "actors": [
                {
                    "actor": {
                        "actorType": "person",
                        "actorId": "employee",
                        "permissions": ["sign"],
                        "actorName": "周八",
                        "accountName": "13900139008",
                    }
                }
            ],
        },
    )
    r_bad_corp = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps({"person_id": p1.pk, "sign_task_id": "EXT-001", "reason": "核实认领"}),
        content_type="application/json",
    )
    assert r_bad_corp.status_code == 422

    # Wrong mobile -> 422
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {
            "ownerId": {"openId": "corp_mc_001"},
            "signTaskStatus": "sign_progress",
            "actors": [
                {
                    "actor": {
                        "actorType": "person",
                        "actorId": "employee",
                        "permissions": ["sign"],
                        "actorName": "周八",
                        "accountName": "13999999999",
                    }
                }
            ],
        },
    )
    r_bad_mobile = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps({"person_id": p1.pk, "sign_task_id": "EXT-001", "reason": "核实认领"}),
        content_type="application/json",
    )
    assert r_bad_mobile.status_code == 422

    # FASC v5.1 keeps signer identity in the separate actor list.
    def completed_detail(task_id, *, include_actors, client):
        assert include_actors
        return {
            "initiator": {"openId": "corp_mc_001"},
            "signTaskStatus": "task_finished",
            "actors": [
                {
                    "actorType": "person",
                    "actorId": "employee",
                    "permissions": ["fill", "sign"],
                    "signStatus": "signed",
                    "actorName": "周八",
                    "notification": {"notifyAddress": "13900139008"},
                }
            ],
        }

    monkeypatch.setattr("modules.integration.services.fadada_get_task_detail", completed_detail)
    monkeypatch.setattr(
        "modules.integration.services.fadada_download_signed_pdf",
        lambda **kw: _make_pdf_bytes(2),
    )
    r_ok = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps(
            {"person_id": p1.pk, "sign_task_id": "EXT-001", "reason": "法大大后台核实已签"}
        ),
        content_type="application/json",
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["archived"] is True
    assert r_ok.json()["render_mode"] == "external_claimed"

    # Duplicate claim same sign_task_id -> 409
    r_dup = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps({"person_id": p1.pk, "sign_task_id": "EXT-001", "reason": "重复认领"}),
        content_type="application/json",
    )
    assert r_dup.status_code == 409


def test_external_claim_requires_one_verified_signer(loop_b_env, client, monkeypatch):
    employee, _, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="CLAIM-01", name="签署核验", recruitment_number="RN-CLAIM"
    )
    _login_client(client, loop_b_env["hr_user"], feishu_uid="claim-check")
    signer = {
        "actorType": "person",
        "actorId": "signer",
        "permissions": ["fill", "sign"],
        "actorName": employee.name,
        "notification": {"notifyAddress": "13800138001"},
        "signStatus": "signed",
    }
    other = dict(signer, actorId="another", actorName="另一名签署人")
    vendor = MagicMock()
    vendor.get_task_detail.side_effect = lambda token, payload: {
        "signTaskId": "EXT-SIGNED",
        "initiator": {"openId": "corp_mc_001"},
        "signTaskStatus": "task_finished",
        "finishTime": "1700000000000",
    }
    vendor.get_download_url.return_value = {"downloadUrl": "https://example.invalid/test.pdf"}
    vendor.download_file.return_value = _make_pdf_bytes(1)
    monkeypatch.setattr(
        "modules.integration.use_cases.fadada_word_pdf._build_fadada_client", lambda: vendor
    )

    def claim():
        return client.post(
            "/api/v1/hr/contracts/claim-external-fadada",
            data=json.dumps(
                {"person_id": employee.pk, "sign_task_id": "EXT-SIGNED", "reason": "核对签署人"}
            ),
            content_type="application/json",
        )

    for actors in (
        [dict(signer, permissions=["fill"]), other],
        [dict(signer, permissions=[])],
        [dict(signer, actorType="corp")],
        [dict(signer, signStatus="pending")],
        [dict(signer, actorId="")],
        [dict(signer, joinName="另一名签署人")],
        [signer, dict(signer, actorId="duplicate")],
    ):
        vendor.list_task_actors.return_value = actors
        assert claim().status_code == 422
        assert not EmploymentContract.objects.filter(details__task_id="EXT-SIGNED").exists()
    vendor.get_download_url.assert_not_called()
    vendor.list_task_actors.return_value = [
        dict(signer, actorId="filler", permissions=["fill"]),
        signer,
    ]
    result = claim()
    assert result.status_code == 200 and result.json()["archived"]
    contract = EmploymentContract.objects.get(pk=result.json()["contract_id"])
    assert contract.details["employee_actor_id"] == "signer"


def test_external_claim_requires_onboarding_bound_to_same_person(loop_b_env, client, monkeypatch):
    from modules.hr.use_cases.contract_batch_dispatch import (
        _advance_linked_business_state_on_signed,
        _matching_external_signer,
    )

    employee = Person.objects.create(
        employee_no="CLAIM-03",
        name="同名员工",
        company=loop_b_env["company"],
        organization=loop_b_env["dept"],
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    case = PendingOnboarding.objects.create(
        details={"name": employee.name, "mobile": "13800138001"}
    )
    signer = {
        "actorType": "person",
        "actorId": "bound",
        "actorName": employee.name,
        "permissions": ["sign"],
        "accountName": "13800138001",
        "signStatus": "signed",
    }
    detail = {
        "ownerId": {"openId": "corp_mc_001"},
        "signTaskStatus": "task_finished",
        "actors": [signer],
    }
    assert _matching_external_signer(detail, employee, None) is None
    assert _matching_external_signer(detail, employee, case) is None
    legacy = EmploymentContract.objects.create(
        render_mode="external_claimed",
        details={"person_id": employee.pk, "onboarding_id": case.pk, "contract_category": "MAIN"},
    )
    _advance_linked_business_state_on_signed(legacy)
    _login_client(client, loop_b_env["hr_user"], feishu_uid="claim-onboarding")
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail", lambda *args, **kwargs: detail
    )
    download = MagicMock(return_value=_make_pdf_bytes(1))
    monkeypatch.setattr("modules.integration.services.fadada_download_signed_pdf", download)

    def claim():
        return client.post(
            "/api/v1/hr/contracts/claim-external-fadada",
            data=json.dumps(
                {
                    "person_id": employee.pk,
                    "onboarding_id": case.pk,
                    "sign_task_id": "EXT-ONBOARDING",
                    "reason": "核对入职记录",
                }
            ),
            content_type="application/json",
        )

    assert claim().status_code == 422
    assert not EmploymentContract.objects.filter(details__task_id="EXT-ONBOARDING").exists()
    download.assert_not_called()
    case.refresh_from_db()
    employee.refresh_from_db()
    assert not case.details.get("direct_contract_status")
    assert employee.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING

    case.person = employee
    case.save(update_fields=["person"])
    assert _matching_external_signer(detail, employee, case) == "bound"
    result = claim()
    assert result.status_code == 200 and result.json()["archived"]
    case.refresh_from_db()
    employee.refresh_from_db()
    assert case.details["direct_contract_status"] == "signed"
    assert employee.employment_status == Person.EmploymentStatus.EMPLOYED


@pytest.mark.parametrize("unlink_during_download", [False, True])
def test_external_followup_requires_same_onboarding_at_archive(
    loop_b_env, client, monkeypatch, unlink_during_download
):
    employee, case, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="CLAIM-04", name="关联核验", recruitment_number="RN-CLAIM-04"
    )
    _login_client(client, loop_b_env["hr_user"], feishu_uid="claim-relink")
    signer = {
        "actorType": "person",
        "actorId": "bound",
        "actorName": employee.name,
        "permissions": ["sign"],
        "accountName": "13800138001",
    }
    detail = {
        "ownerId": {"openId": "corp_mc_001"},
        "signTaskStatus": "sign_progress",
        "actors": [signer],
    }
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail", lambda *args, **kwargs: detail
    )
    payload = {
        "person_id": employee.pk,
        "sign_task_id": "EXT-RELINK",
        "onboarding_id": case.pk,
        "reason": "核实关联",
    }
    result = client.post(
        "/api/v1/hr/contracts/claim-external-fadada", data=payload, content_type="application/json"
    )
    assert result.status_code == 200 and not result.json()["archived"]
    contract = EmploymentContract.objects.get(pk=result.json()["contract_id"])
    detail["signTaskStatus"] = "task_finished"
    signer["signStatus"] = "signed"

    def download(**kwargs):
        assert unlink_during_download, "An unlinked case must block the download"
        PendingOnboarding.objects.filter(pk=case.pk).update(person=None)
        return _make_pdf_bytes(1)

    monkeypatch.setattr("modules.integration.services.fadada_download_signed_pdf", download)
    if not unlink_during_download:
        PendingOnboarding.objects.filter(pk=case.pk).update(person=None)
    assert process_word_pdf_contract_followup(contract.pk)["status"] == "needs_review"
    # Omitting the old onboarding ID must not detach it to allow this review.
    payload.pop("onboarding_id")
    retry = client.post(
        "/api/v1/hr/contracts/claim-external-fadada", data=payload, content_type="application/json"
    )
    assert retry.status_code == 422
    contract.refresh_from_db()
    case.refresh_from_db()
    employee.refresh_from_db()
    assert contract.details["state"] == "needs_review" and not contract.details.get("pdf_path")
    assert contract.details["onboarding_id"] == case.pk
    assert not case.details.get("direct_contract_status")
    assert employee.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING


def test_external_followup_rechecks_bound_signer_before_download(loop_b_env, client, monkeypatch):
    employee, _, _ = _create_person_with_onboarding(
        loop_b_env, emp_no="CLAIM-02", name="回查核验", recruitment_number="RN-FOLLOW"
    )
    _login_client(client, loop_b_env["hr_user"], feishu_uid="claim-follow")
    signer = {
        "actorType": "person",
        "actorId": "bound",
        "actorName": employee.name,
        "permissions": ["sign"],
        "accountName": "13800138001",
    }
    detail = {
        "ownerId": {"openId": "corp_mc_001"},
        "signTaskStatus": "sign_progress",
        "actors": [signer],
    }
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail", lambda *args, **kwargs: detail
    )
    download = MagicMock(return_value=_make_pdf_bytes(1))
    monkeypatch.setattr("modules.integration.services.fadada_download_signed_pdf", download)
    for task in ("EXT-CHANGED", "EXT-STABLE"):
        result = client.post(
            "/api/v1/hr/contracts/claim-external-fadada",
            data=json.dumps(
                {"person_id": employee.pk, "sign_task_id": task, "reason": "核对签署人"}
            ),
            content_type="application/json",
        )
        assert result.status_code == 200 and not result.json()["archived"]

    detail.update(
        signTaskStatus="task_finished",
        actors=[dict(signer, actorId="changed", signStatus="signed")],
    )
    changed = EmploymentContract.objects.get(details__task_id="EXT-CHANGED")
    assert process_word_pdf_contract_followup(changed.pk)["status"] == "needs_review"
    changed.refresh_from_db()
    assert changed.details["state"] == "needs_review" and not changed.details.get("pdf_path")
    assert changed.next_followup_at is None
    assert process_word_pdf_contract_followup(changed.pk)["status"] == "needs_review"
    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.word_pdf_needs_review", object_id=str(changed.pk)
        ).count()
        == 1
    )
    download.assert_not_called()

    detail["actors"] = [dict(signer, signStatus="signed")]
    assert process_word_pdf_contract_followup(changed.pk)["status"] == "needs_review"
    stable = EmploymentContract.objects.get(details__task_id="EXT-STABLE")
    assert process_word_pdf_contract_followup(stable.pk)["status"] == "archived"
    assert process_word_pdf_contract_followup(stable.pk)["status"] == "already_archived"
    download.assert_called_once()

    # Only the authorized, explicit claim operation can resolve the original binding.
    def review(**overrides):
        return client.post(
            "/api/v1/hr/contracts/claim-external-fadada",
            data=json.dumps(
                {
                    "person_id": employee.pk,
                    "sign_task_id": "EXT-CHANGED",
                    "reason": "已人工核实原签署人",
                    **overrides,
                }
            ),
            content_type="application/json",
        )

    other_user = User.objects.create_user(username="non_dispatcher")
    _login_client(client, other_user, feishu_uid="claim-no-permission")
    assert review().status_code == 403
    _login_client(client, loop_b_env["hr_user"], feishu_uid="claim-follow")
    assert review(onboarding_id=999).status_code == 409
    assert review(company_id=loop_b_env["company"].pk + 1).status_code == 409
    detail["signTaskStatus"] = "sign_progress"
    assert review().status_code == 422
    detail["signTaskStatus"] = "task_finished"
    detail["actors"] = [dict(signer, actorId="different", signStatus="signed")]
    assert review().status_code == 422
    download.assert_called_once()
    detail["actors"] = [dict(signer, signStatus="signed")]
    download.side_effect = FadadaWordPdfError("FADADA_DOWNLOAD_FAILED", "下载失败")
    assert review().status_code == 502
    changed.refresh_from_db()
    assert changed.details["state"] == "needs_review" and not changed.details.get("pdf_path")

    def change_binding_during_review(**kwargs):
        EmploymentContract.objects.filter(pk=changed.pk).update(
            details={**changed.details, "employee_actor_id": "reassigned"}
        )
        return _make_pdf_bytes(1)

    download.side_effect = change_binding_during_review
    assert review().status_code == 409
    stale = EmploymentContract.objects.get(pk=changed.pk)
    assert stale.details["state"] == "needs_review" and not stale.details.get("pdf_path")
    assert stale.details["employee_actor_id"] == "reassigned"
    EmploymentContract.objects.filter(pk=changed.pk).update(details=changed.details)
    download.side_effect = None
    result = review()
    assert result.status_code == 200 and result.json()["archived"]
    assert result.json()["contract_id"] == changed.pk
    changed.refresh_from_db()
    assert changed.details["state"] == "archived" and changed.details["pdf_path"]
    assert "error_code" not in changed.details
    assert changed.details["employee_actor_id"] == "bound"
    assert changed.details["claim_reason"] == "核对签署人"
    assert review().status_code == 409
    assert EmploymentContract.objects.filter(details__task_id="EXT-CHANGED").count() == 1
    assert (
        BusinessOperation.objects.filter(
            actor=loop_b_env["hr_user"],
            action="employment_contract.external_fadada_claimed",
            object_id=changed.pk,
            reason="已人工核实原签署人",
            before__status="needs_review",
            after__status="archived",
        ).count()
        == 1
    )


# ---------------------------------------------------------------------------
# TC-09 & Resolve People: 独立队列路由 + 限速 + compose + 粘贴名单消歧去重
# ---------------------------------------------------------------------------


def test_tc09_isolated_celery_queue_and_resolve_people(loop_b_env, client):
    # Queue route & rate limit
    assert (
        settings.CELERY_TASK_ROUTES["modules.hr.tasks.process_contract_dispatch_item_task"]["queue"]
        == "contract_signing"
    )
    assert process_contract_dispatch_item_task.queue == "contract_signing"
    assert process_contract_dispatch_item_task.rate_limit == "30/m"

    compose_path = Path(__file__).resolve().parents[3] / "deploy" / "compose" / "compose.yaml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert "celery-contract-worker:" in compose_text
    assert '"contract_signing"' in compose_text
    assert "mem_limit: 1536m" in compose_text

    # Resolve people: dedup, same-name disambiguation, unmatched list
    Person.objects.create(
        employee_no="MCE50001",
        name="同名员工",
        company=loop_b_env["company"],
        organization=loop_b_env["dept"],
    )
    Person.objects.create(
        employee_no="MCE50002",
        name="同名员工",
        company=loop_b_env["company"],
        organization=loop_b_env["dept"],
    )
    Person.objects.create(
        employee_no="MCE50003",
        name="唯一员工",
        company=loop_b_env["company"],
        organization=loop_b_env["dept"],
    )

    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr9")
    resp = client.post(
        "/api/v1/hr/contract-batches/resolve-people",
        data=json.dumps(
            {
                "raw_lines": [
                    "唯一员工",
                    "MCE50003",  # duplicate of 唯一员工
                    "同名员工 MCE50002",  # disambiguated by employee_no
                    "同名员工",  # ambiguous!
                    "不存在的人",  # unmatched!
                ]
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["matched"]) == 2
    assert body["duplicate_count"] == 1
    assert len(body["ambiguous"]) == 1
    assert len(body["ambiguous"][0]["candidates"]) == 2
    assert body["unmatched"] == ["不存在的人"]


# ---------------------------------------------------------------------------
# 一轮深度审计回归测试（P0 权限范围 / P0 防双发 / P1 批内去重 / P1 Stage A 清理 /
# P1 灰度方向 / P2 preview skip_blocked / 手填薪资校验 / 外部 actorId / 幂等冲突 / 分页）
# ---------------------------------------------------------------------------


def test_audit_p0_people_scope_isolation_and_dispatch_template_options(
    loop_b_env, client, settings, monkeypatch
):
    dept_b = Organization.objects.create(
        organization_code="DEPT-OTHER",
        organization_name="外部门",
        organization_type="DEPARTMENT",
        parent=loop_b_env["company"],
        company=loop_b_env["company"],
        status="ACTIVE",
    )
    p_a, onb_a, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE60001",
        name="本部门员工A",
        recruitment_number="RN-SCOPE-A",
        mobile="13800060001",
    )
    p_b, onb_b, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE60002",
        name="外部门员工B",
        recruitment_number="RN-SCOPE-B",
        mobile="13800060002",
    )
    p_b.organization = dept_b
    p_b.save(update_fields=["organization"])

    # Create a non-manual-select published template & a draft template to verify filtering
    tpl_hidden = ContractTemplate.objects.create(
        code="tpl_no_manual",
        name="仅规则自动匹配模板",
        contract_type="劳动合同",
        status=ContractTemplate.Status.PUBLISHED,
        allow_manual_select=False,
    )
    v_hidden = ContractTemplateVersion.objects.create(
        template=tpl_hidden,
        version_no=1,
        source_file_path=loop_b_env["version"].source_file_path,
        file_name="hidden.docx",
        file_sha256="b" * 64,
        inspection_ok=True,
    )
    tpl_hidden.current_version = v_hidden
    tpl_hidden.save(update_fields=["current_version"])

    # 1) Legacy mode: ONLY hr.dispatch_contracts (no hr.view_people) -> 403 on people/preflight
    settings.IAM_BUSINESS_PERMISSIONS_ENABLED = False
    only_dispatch_user = User.objects.create_user(username="only_dispatcher", password="pw")
    only_dispatch_user.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="dispatch_contracts")
    )
    _login_client(client, only_dispatch_user, feishu_uid="only_disp")

    # Can read template-options (PUBLISHED + allow_manual_select=True) without template view perm
    tpl_opt_resp = client.get("/api/v1/hr/contract-batches/template-options")
    assert tpl_opt_resp.status_code == 200
    opt_codes = [t["code"] for t in tpl_opt_resp.json()["items"]]
    assert "labor_ft_std" in opt_codes
    assert "tpl_no_manual" not in opt_codes

    # Cannot enumerate people or leak PII via preflight without hr.view_people
    assert (
        client.post(
            "/api/v1/hr/contract-batches/resolve-people",
            data=json.dumps({"query": ""}),
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/hr/contract-batches/preflight",
            data=json.dumps(
                {
                    "entry_source": "ONBOARDING_LIST",
                    "selection_mode": "RULE_MATCHED",
                    "items": [{"item_key": "x1", "person_id": p_a.pk, "onboarding_id": onb_a.pk}],
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )
    probe_batch = ContractDispatchBatch.objects.create(
        idempotency_key="idem-probe-no-view-people",
        entry_source="ONBOARDING_LIST",
        selection_mode="RULE_MATCHED",
        total_count=1,
        queued_count=0,
        created_by=loop_b_env["hr_user"],
    )
    assert (
        client.post(
            "/api/v1/hr/contract-batches/dispatch",
            data=json.dumps(
                {
                    "idempotency_key": probe_batch.idempotency_key,
                    "preview_fingerprint": "wrong-fp",
                    "entry_source": "ONBOARDING_LIST",
                    "selection_mode": "RULE_MATCHED",
                    "items": [{"item_key": "x1", "person_id": p_a.pk, "onboarding_id": onb_a.pk}],
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )

    # 2) Granular mode: user scoped strictly to dept_a (loop_b_env["dept"]) cannot read dept_b PII
    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import BusinessPermissionCutover

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    pos_global = Position.objects.create(
        position_code="POS-HR-GLOBAL",
        position_name="人事专员",
        company=loop_b_env["company"],
        organization=None,
        status="ACTIVE",
    )
    scoped_user = User.objects.create_user(username="scoped_hr_a", password="pw")
    scoped_person = Person.objects.create(
        employee_no="MCE-HR-A",
        name="部门A人事",
        company=loop_b_env["company"],
        organization=loop_b_env["dept"],
        position=pos_global,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    EmploymentAssignment.objects.create(
        person=scoped_person,
        company=loop_b_env["company"],
        organization=loop_b_env["dept"],
        position=pos_global,
        is_primary=True,
        status="ACTIVE",
        effective_from=date(2026, 1, 1),
    )
    UserPersonLink.objects.create(user=scoped_user, person=scoped_person, created_by=scoped_user)
    grant_operation(scoped_person, "hr.dispatch_contracts", scope="all")
    grant_operation(scoped_person, "hr.view_people", scope="department")

    # Create a batch and in-flight contract for out-of-scope person B
    batch_b = ContractDispatchBatch.objects.create(
        idempotency_key="idem-scope-b",
        entry_source="ONBOARDING_LIST",
        selection_mode="RULE_MATCHED",
        total_count=1,
        queued_count=1,
        created_by=loop_b_env["hr_user"],
    )
    contract_b = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        dispatch_batch=batch_b,
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "TASK-B-001",
            "person_id": p_b.pk,
        },
    )
    ContractDispatchBatchItem.objects.create(
        batch=batch_b,
        person=p_b,
        onboarding_id=onb_b.pk,
        scene="ONBOARDING",
        company=loop_b_env["company"],
        signing_entity_config_id=loop_b_env["entity_cfg"].pk,
        template_version=loop_b_env["version"],
        contract=contract_b,
        item_status=ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA,
    )

    _login_client(client, scoped_user, feishu_uid="scoped_a", employee_no=scoped_person.employee_no)

    # Allowed for dept_a person
    ok_pf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [{"item_key": "a1", "person_id": p_a.pk, "onboarding_id": onb_a.pk}],
            }
        ),
        content_type="application/json",
    )
    assert ok_pf.status_code == 200

    # Forbidden (403) for dept_b person across preflight, preview, claim, signing-url, batch detail
    for url, body in (
        (
            "/api/v1/hr/contract-batches/preflight",
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [{"item_key": "b1", "person_id": p_b.pk, "onboarding_id": onb_b.pk}],
            },
        ),
        (
            "/api/v1/hr/contract-batches/preview-pdf",
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [{"item_key": "b1", "person_id": p_b.pk, "onboarding_id": onb_b.pk}],
            },
        ),
        (
            "/api/v1/hr/contracts/claim-external-fadada",
            {"person_id": p_b.pk, "sign_task_id": "EXT-B-1", "reason": "越权测试"},
        ),
    ):
        resp = client.post(url, data=json.dumps(body), content_type="application/json")
        assert resp.status_code == 403, f"expected 403 for {url}, got {resp.status_code}"

    assert client.post(f"/api/v1/hr/contracts/{contract_b.pk}/signing-url").status_code == 403
    assert client.get(f"/api/v1/hr/contract-batches/{batch_b.pk}").status_code == 403
    list_resp = client.get("/api/v1/hr/contract-batches")
    assert list_resp.status_code == 200
    assert all(b["id"] != batch_b.pk for b in list_resp.json()["items"])


def test_audit_p0_stage_b_redelivery_when_launching_goes_needs_review_without_double_send(
    loop_b_env, monkeypatch
):
    p1, onb1, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE61001",
        name="防双发员工",
        recruitment_number="RN-NODBL",
        mobile="13800061001",
    )
    batch = ContractDispatchBatch.objects.create(
        idempotency_key="idem-launching-redeliver",
        entry_source="ONBOARDING_LIST",
        selection_mode="RULE_MATCHED",
        total_count=1,
        queued_count=1,
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        dispatch_batch=batch,
        details={
            "source": "fadada_word_pdf",
            "state": "launching",
            "launch_reference": "ref-prev-crash",
            "launch_attempted_at": timezone.now().isoformat(),
            "person_id": p1.pk,
            "onboarding_id": onb1.pk,
            "company_id": loop_b_env["company"].pk,
            "signing_entity_config_id": loop_b_env["entity_cfg"].pk,
        },
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=p1,
        onboarding_id=onb1.pk,
        scene="ONBOARDING",
        company=loop_b_env["company"],
        signing_entity_config_id=loop_b_env["entity_cfg"].pk,
        template_version=loop_b_env["version"],
        contract=contract,
        resolved_fields={"员工姓名": "防双发员工", "手机号": "13800061001"},
        item_status=ContractDispatchBatchItem.ItemStatus.RENDERING,
    )

    create_calls: list[dict] = []
    monkeypatch.setattr(
        "modules.integration.services.fadada_create_word_pdf_sign_task",
        lambda payload, **kw: create_calls.append(payload) or {"sign_task_id": "SHOULD-NOT-RUN"},
    )
    alerts: list[dict] = []
    monkeypatch.setattr(
        "modules.integration.services.notify_contract_needs_review",
        lambda **kw: alerts.append(kw) or True,
    )

    res = process_contract_dispatch_item(item.pk, converter=lambda b, **kw: _make_pdf_bytes(1))
    assert res["status"] == "needs_review"
    assert res["error_code"] == "FADADA_LAUNCH_REDELIVERED"
    assert len(create_calls) == 0
    assert len(alerts) == 1
    item.refresh_from_db()
    contract.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW
    assert contract.details["state"] == "needs_review"


def test_audit_p1_intrabatch_dedup_and_stage_a_max_retries_cleanup(loop_b_env, client, monkeypatch):
    from celery.exceptions import MaxRetriesExceededError

    from modules.hr.services import StageARetryableError

    p1, onb1, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE62001",
        name="去重员工",
        recruitment_number="RN-DEDUP-1",
        mobile="13800062001",
    )
    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr_dedup")

    # 1) Intra-batch duplicate onboarding_id & (person_id, contract_type) blocked
    pf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {"item_key": "d1", "person_id": p1.pk, "onboarding_id": onb1.pk},
                    {"item_key": "d2", "person_id": p1.pk, "onboarding_id": onb1.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf.status_code == 200
    pf_body = pf.json()
    assert pf_body["blocked_count"] >= 1
    assert any("同批次存在重复" in b for b in pf_body["items"][1]["blockers"])

    # 2) Stage A MaxRetriesExceededError cleans up RENDERING -> FAILED (no zombie row)
    batch = ContractDispatchBatch.objects.create(
        idempotency_key="idem-stage-a-exhaust",
        entry_source="ONBOARDING_LIST",
        selection_mode="RULE_MATCHED",
        total_count=1,
        queued_count=1,
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        dispatch_batch=batch,
        details={"source": "fadada_word_pdf", "state": "launch_pending", "person_id": p1.pk},
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=p1,
        scene="ONBOARDING",
        company=loop_b_env["company"],
        signing_entity_config_id=loop_b_env["entity_cfg"].pk,
        template_version=loop_b_env["version"],
        contract=contract,
        resolved_fields={"员工姓名": "去重员工", "手机号": "13800062001"},
        item_status=ContractDispatchBatchItem.ItemStatus.RENDERING,
    )
    monkeypatch.setattr(
        "modules.hr.services.process_contract_dispatch_item",
        lambda iid: (_ for _ in ()).throw(StageARetryableError("libreoffice busy")),
    )
    monkeypatch.setattr(
        process_contract_dispatch_item_task,
        "retry",
        lambda *a, **kw: (_ for _ in ()).throw(MaxRetriesExceededError()),
    )

    out = process_contract_dispatch_item_task.run(item.pk)
    assert out["status"] == "failed"
    assert out["error_code"] == "STAGE_A_MAX_RETRIES_EXCEEDED"
    item.refresh_from_db()
    contract.refresh_from_db()
    batch.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.FAILED
    assert contract.details["state"] == "failed"
    assert batch.failed_count == 1
    assert batch.queued_count == 0


def test_audit_p1_p2_signing_mode_gating_preview_skip_blocked_salary_validation_and_actor_id(
    loop_b_env, client, settings, monkeypatch
):
    p1, onb1, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE63001",
        name="校验员工A",
        recruitment_number="RN-VAL-1",
        mobile="13800063001",
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-VAL-1",
        approval_status="通过",
        regular_p=Decimal("8000"),
        regular_a=Decimal("0"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("8000"),
        probation_p=Decimal("6400"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("6400"),
    )
    p2, onb2, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE63002",
        name="校验员工B",
        recruitment_number="RN-VAL-2",
        mobile="13800063002",
        training_day_one=None,  # missing 合同开始日期 -> blocked
    )
    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr_val")

    # 1) CONTRACT_SIGNING_MODE=legacy_template blocks NEW preflight/dispatch (409)
    #    but STILL polls existing in-flight word_pdf contracts!
    inflight_contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=loop_b_env["version"],
        next_followup_at=timezone.now() - timezone.timedelta(minutes=2),
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "INFLIGHT-LEGACY-MODE-1",
            "person_id": p1.pk,
        },
    )
    settings.CONTRACT_SIGNING_MODE = "legacy_template"
    blocked_new = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [{"item_key": "m1", "person_id": p1.pk, "onboarding_id": onb1.pk}],
            }
        ),
        content_type="application/json",
    )
    assert blocked_new.status_code == 409

    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch.request_word_pdf_contract_followup",
        lambda cid: True,
    )
    assert queue_word_pdf_contract_followups() >= 1
    inflight_contract.delete()

    settings.CONTRACT_SIGNING_MODE = "hybrid"

    # 2) preview-pdf strictly checks blocked_count when skip_blocked=False -> 422 (TC-31)
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch.convert_docx_to_pdf",
        lambda b, **kw: (_make_pdf_bytes(1), 1, (595.0, 842.0)),
    )
    prev_blocked = client.post(
        "/api/v1/hr/contract-batches/preview-pdf",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "skip_blocked": False,
                "items": [
                    {"item_key": "v1", "person_id": p1.pk, "onboarding_id": onb1.pk},
                    {"item_key": "v2", "person_id": p2.pk, "onboarding_id": onb2.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert prev_blocked.status_code == 422

    prev_ok = client.post(
        "/api/v1/hr/contract-batches/preview-pdf",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "skip_blocked": True,
                "items": [
                    {"item_key": "v1", "person_id": p1.pk, "onboarding_id": onb1.pk},
                    {"item_key": "v2", "person_id": p2.pk, "onboarding_id": onb2.pk},
                ],
            }
        ),
        content_type="application/json",
    )
    assert prev_ok.status_code == 200

    # 3) Manual salary <= 0 or non-numeric is blocked
    bad_sal = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "ONBOARDING_LIST",
                "selection_mode": "RULE_MATCHED",
                "items": [
                    {
                        "item_key": "s1",
                        "person_id": p1.pk,
                        "onboarding_id": onb1.pk,
                        "field_overrides": {"转正基本工资": "0", "试用期基本工资": "-500"},
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert bad_sal.status_code == 200
    s1_blockers = bad_sal.json()["items"][0]["blockers"]
    assert any("转正基本工资" in b and "大于 0" in b for b in s1_blockers)
    assert any("试用期基本工资" in b and "大于 0" in b for b in s1_blockers)

    # 4) External claim persists actual employee actorId and signing-url uses it
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {
            "ownerId": {"openId": "corp_mc_001"},
            "signTaskStatus": "sign_progress",
            "actors": [
                {
                    "actor": {
                        "actorId": "external_signer_42",
                        "permissions": ["sign"],
                        "actorType": "person",
                        "actorName": "校验员工A",
                        "accountName": "13800063001",
                    }
                }
            ],
        },
    )
    claimed = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps(
            {"person_id": p1.pk, "sign_task_id": "EXT-ACTOR-42", "reason": "验证真实 actorId"}
        ),
        content_type="application/json",
    )
    assert claimed.status_code == 200
    cid = claimed.json()["contract_id"]
    seen_actor_ids: list[str] = []
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_signing_url",
        lambda **kw: seen_actor_ids.append(kw["actor_id"]) or "https://sign.fadada.com/h5/a42",
    )
    url_r = client.post(f"/api/v1/hr/contracts/{cid}/signing-url")
    assert url_r.status_code == 200
    assert seen_actor_ids == ["external_signer_42"]

    # 5) resolve-people supports pagination (page + page_size + total)
    page1 = client.post(
        "/api/v1/hr/contract-batches/resolve-people",
        data=json.dumps({"query": "校验员工", "page": 1, "page_size": 1}),
        content_type="application/json",
    )
    assert page1.status_code == 200
    assert page1.json()["total"] == 2
    assert len(page1.json()["matched"]) == 1
    page2 = client.post(
        "/api/v1/hr/contract-batches/resolve-people",
        data=json.dumps({"query": "校验员工", "page": 2, "page_size": 1}),
        content_type="application/json",
    )
    assert page2.status_code == 200
    assert page2.json()["total"] == 2
    assert len(page2.json()["matched"]) == 1
    assert page1.json()["matched"][0]["person_id"] != page2.json()["matched"][0]["person_id"]


def test_wp13_and_wp18_word_pdf_company_text_and_renewal_stage_sync(
    loop_b_env, client, monkeypatch
):
    """WP 1.3 & 1.8(b)：2.18.0 写公司名文本；续签推进签署中与已完成，遵守终态/复聘防护。"""
    from datetime import date, timedelta

    from django.utils import timezone

    from modules.hr.models import ContractRenewal, Resignation
    from modules.hr.use_cases.contract_batch_dispatch import _archive_signed_pdf_idempotent

    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr_wp13_wp18")
    p1, _, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-WP18-RN1",
        name="续签推进员工",
        recruitment_number="RN-WP18-1",
        mobile="13800088001",
    )
    p1.employment_status = Person.EmploymentStatus.EMPLOYED
    p1.save(update_fields=["employment_status"])

    # Same-company renewal requires an existing signed main contract at the company
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "signed_at": "2026-01-01T09:00:00+08:00",
            "person_id": p1.pk,
            "company_id": loop_b_env["company"].pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2026-12-31"},
        },
    )

    renewal = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": p1.pk,
            "company_id": loop_b_env["company"].pk,
            "stage": "待发放合同",
            "round_no": 1,
            "record_version": 1,
            "employee_decision": "同意续签",
            "employee_decision_round": 1,
            "pm_decision": "同意",
            "pm_decision_round": 1,
            "renewal_starts_on": "2027-01-01",
            "renewal_ends_on": "2027-03-31",
        },
    )

    rn_overrides = {
        "合同开始日期": "2027-01-01",
        "合同结束日期": "2027-03-31",
        "转正基本工资": "8000",
        "试用期基本工资": "6400",
        "P基础底薪": "6000",
        "A能力补贴": "1500",
        "M管理责任补贴": "500",
    }

    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch.convert_docx_to_pdf",
        lambda docx_bytes, **kw: (_make_pdf_bytes(1), 1, (595.0, 842.0)),
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch._enqueue_dispatch_items",
        lambda ids: None,
    )

    pf = client.post(
        "/api/v1/hr/contract-batches/preflight",
        data=json.dumps(
            {
                "entry_source": "RENEWAL_LIST",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_b_env["template"].pk,
                "items": [
                    {
                        "item_key": "rn-1",
                        "person_id": p1.pk,
                        "renewal_id": renewal.pk,
                        "field_overrides": rn_overrides,
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert pf.status_code == 200, pf.content
    pf_body = pf.json()
    assert pf_body["items"][0]["blocked"] is False, pf_body["items"][0]["blockers"]

    prev = client.post(
        "/api/v1/hr/contract-batches/preview-pdf",
        data=json.dumps(
            {
                "entry_source": "RENEWAL_LIST",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_b_env["template"].pk,
                "items": [
                    {
                        "item_key": "rn-1",
                        "person_id": p1.pk,
                        "renewal_id": renewal.pk,
                        "field_overrides": rn_overrides,
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert prev.status_code == 200, prev.content
    preview_fp = prev["X-MMOS-Preview-Fingerprint"]

    disp = client.post(
        "/api/v1/hr/contract-batches/dispatch",
        data=json.dumps(
            {
                "idempotency_key": "wp18-rn-dispatch-1",
                "preview_fingerprint": preview_fp,
                "entry_source": "RENEWAL_LIST",
                "selection_mode": "UNIFIED_TEMPLATE",
                "default_template_id": loop_b_env["template"].pk,
                "items": [
                    {
                        "item_key": "rn-1",
                        "person_id": p1.pk,
                        "renewal_id": renewal.pk,
                        "field_overrides": rn_overrides,
                    }
                ],
            }
        ),
        content_type="application/json",
    )
    assert disp.status_code == 200, disp.content
    contract_id = disp.json()["items"][0]["contract_id"]
    contract = EmploymentContract.objects.get(pk=contract_id)
    company_name = loop_b_env["company"].organization_name
    # WP 1.3: company text fields written alongside company_id
    assert contract.details["company_id"] == loop_b_env["company"].pk
    assert contract.details["affiliation"] == company_name
    assert contract.details["signing_company"] == company_name
    assert contract.details["terms"]["company_name"] == company_name

    # WP 1.8(b): launch_pending advances renewal stage 待发放合同 -> 签署中
    renewal.refresh_from_db()
    assert renewal.details["stage"] == "签署中"
    assert renewal.details["new_contract_id"] == contract.pk
    assert renewal.details.get("stage_entered_at")
    assert renewal.details["file_state"] == "待归档"

    # Archiving advances stage -> 已完成 + file_state=已归档
    archived = _archive_signed_pdf_idempotent(
        contract.pk,
        pdf_bytes=_make_pdf_bytes(1),
        provider_status="sign_completed",
        signed_at_iso="2026-12-22T12:00:00+08:00",
        contract_number="HT-RN-WP18-001",
    )
    assert archived is True
    renewal.refresh_from_db()
    assert renewal.details["stage"] == "已完成"
    assert renewal.details["decision"] == "已完成"
    assert renewal.details["file_state"] == "已归档"
    assert renewal.details["contract_number"] == "HT-RN-WP18-001"

    # WP 1.3: claim_external_fadada_contract also writes company text fields
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail",
        lambda tid, **kw: {
            "ownerId": {"openId": "corp_mc_001"},
            "signTaskStatus": "sign_progress",
            "actors": [
                {
                    "actor": {
                        "actorId": "emp_wp13",
                        "permissions": ["sign"],
                        "actorType": "person",
                        "actorName": "续签推进员工",
                        "accountName": "13800088001",
                    }
                }
            ],
        },
    )
    claim_r = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps(
            {
                "person_id": p1.pk,
                "sign_task_id": "EXT-WP13-CO-1",
                "reason": "校验外部认领写公司名",
            }
        ),
        content_type="application/json",
    )
    assert claim_r.status_code == 200, claim_r.content
    claimed_c = EmploymentContract.objects.get(pk=claim_r.json()["contract_id"])
    assert claimed_c.details["affiliation"] == company_name
    assert claimed_c.details["signing_company"] == company_name
    assert claimed_c.details["terms"]["company_name"] == company_name

    # Terminal guard: 不续签 must NOT be overwritten to 已完成
    rn_not = ContractRenewal.objects.create(
        status="ACTIVE",
        details={"person_id": p1.pk, "stage": "不续签", "round_no": 1, "record_version": 2},
    )
    c_late_not = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "person_id": p1.pk,
            "renewal_id": rn_not.pk,
            "renewal_round_no": 1,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {"term_type": "fixed", "starts_on": "2027-01-01", "ends_on": "2027-12-31"},
        },
    )
    _archive_signed_pdf_idempotent(
        c_late_not.pk,
        pdf_bytes=_make_pdf_bytes(1),
        provider_status="sign_completed",
        signed_at_iso="2026-12-22T12:00:00+08:00",
    )
    rn_not.refresh_from_db()
    assert rn_not.details["stage"] == "不续签"

    # Rehire guard: applied resignation covering renewal tenure prevents overwriting stage
    p_rehire, _, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-WP18-RH",
        name="复聘防护员工",
        recruitment_number="RN-WP18-RH",
        mobile="13800088002",
    )
    p_rehire.employment_status = Person.EmploymentStatus.EMPLOYED
    p_rehire.save(update_fields=["employment_status"])
    rn_rehire = ContractRenewal.objects.create(
        status="ACTIVE",
        details={"person_id": p_rehire.pk, "stage": "签署中", "round_no": 1, "record_version": 2},
    )
    today_bj = timezone.localdate()
    Resignation.objects.create(
        person=p_rehire,
        status="APPLIED",
        last_working_date=today_bj + timedelta(days=1),
    )
    c_rehire = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "person_id": p_rehire.pk,
            "renewal_id": rn_rehire.pk,
            "renewal_round_no": 1,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {
                "term_type": "fixed",
                "starts_on": date(2026, 1, 1).isoformat(),
                "ends_on": date(2027, 12, 31).isoformat(),
            },
        },
    )
    _archive_signed_pdf_idempotent(
        c_rehire.pk,
        pdf_bytes=_make_pdf_bytes(1),
        provider_status="sign_completed",
        signed_at_iso="2026-12-22T12:00:00+08:00",
    )
    rn_rehire.refresh_from_db()
    assert rn_rehire.details["stage"] == "签署中"


def test_wp18_renewal_signing_dedup_in_word_pdf_and_hybrid_modes(loop_b_env, settings, monkeypatch):
    """WP 1.8(b)：word_pdf 禁新建旧续签（在途照常归档），hybrid 已有新版不双发。"""
    from datetime import UTC, datetime

    from modules.hr.models import ContractRenewal, RenewalSigningAttempt
    from modules.hr.use_cases.renewal_signing import (
        maintain_renewal_signing,
        process_renewal_signing,
    )
    from modules.integration.types import DirectContractResult

    settings.HR_RENEWAL_ISSUANCE_ENABLED = True
    p, _, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-WP18-OLD",
        name="旧续签防重员工",
        recruitment_number="RN-WP18-OLD",
        mobile="13800088009",
    )
    p.employment_type = "STUDENT_INTERN"
    p.employment_status = Person.EmploymentStatus.EMPLOYED
    p.save(update_fields=["employment_type", "employment_status"])

    def _make_ready_renewal(tag: str) -> ContractRenewal:
        return ContractRenewal.objects.create(
            status="ACTIVE",
            details={
                "person_id": p.pk,
                "stage": "待发放合同",
                "round_no": 1,
                "record_version": 1,
                "employee_type": "STUDENT_INTERN",
                "renewal_type": "实习生协议",
                "employee_decision": "同意续签",
                "employee_decision_round": 1,
                "pm_decision": "同意",
                "pm_decision_round": 1,
                "renewal_starts_on": "2027-01-01",
                "renewal_ends_on": "2027-03-31",
                "salary_snapshot": {"amount": "150", "unit": "元/天"},
                "tag": tag,
            },
        )

    launch_calls: list[dict] = []

    class FakeRenewalProvider:
        def build_renewal_payload(self, context):
            return {"signTemplateId": "tpl-old-rn", "ref": context["renewal"]["reference"]}

        def launch(self, payload):
            launch_calls.append(payload)
            return "legacy-launched-task"

        def read_result(self, task_id):
            return DirectContractResult(
                task_id=task_id,
                person_id=p.pk,
                reference=f"mmos-renewal:{rn_inflight.pk}:1",
                raw_status="task_finished",
                completed_at=datetime(2026, 12, 22, 4, 0, tzinfo=UTC),
                contract_number="HT-LEGACY-RN-1",
                task_completed=True,
                signing_company="重庆沐晨",
            )

        def read_signed_pdf(self, task_id):
            return _make_pdf_bytes(1)

    # 1) word_pdf mode: new renewal blocked, existing in-flight legacy task still polls & archives
    settings.CONTRACT_SIGNING_MODE = "word_pdf"
    rn_new = _make_ready_renewal("new_in_word_pdf")
    scheduled: list[int] = []
    monkeypatch.setattr(
        "modules.hr.use_cases.renewal_signing.schedule_renewal_signing",
        lambda rid, **kw: scheduled.append(rid),
    )
    maintain_renewal_signing()
    assert rn_new.pk not in scheduled
    assert process_renewal_signing(rn_new.pk, provider=FakeRenewalProvider()) == {
        "state": "NO_WORK"
    }
    assert not RenewalSigningAttempt.objects.filter(renewal=rn_new).exists()
    assert launch_calls == []

    # In-flight legacy attempt with task_id still archives in word_pdf mode
    rn_inflight = _make_ready_renewal("inflight_in_word_pdf")
    rn_inflight.details = {**rn_inflight.details, "stage": "签署中"}
    rn_inflight.save(update_fields=["details"])
    legacy_c = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "fadada_renewal",
            "renewal_id": rn_inflight.pk,
            "round_no": 1,
            "person_id": p.pk,
            "task_id": "legacy-task-alive-1",
            "state": "launched",
            "terms": {"term_type": "fixed", "starts_on": "2027-01-01", "ends_on": "2027-03-31"},
        },
    )
    attempt = RenewalSigningAttempt.objects.create(
        renewal=rn_inflight,
        person=p,
        round_no=1,
        reference=f"mmos-renewal:{rn_inflight.pk}:1",
        task_id="legacy-task-alive-1",
        state="LAUNCHED",
        contract=legacy_c,
    )
    res_inflight = process_renewal_signing(rn_inflight.pk, provider=FakeRenewalProvider())
    assert res_inflight == {"state": "PROCESSED"}
    attempt.refresh_from_db()
    assert attempt.state == "COMPLETED"
    legacy_c.refresh_from_db()
    assert legacy_c.details.get("pdf_path")

    # 2) hybrid mode: existing active word_pdf contract blocks legacy renewal launch
    settings.CONTRACT_SIGNING_MODE = "hybrid"
    rn_hybrid = _make_ready_renewal("hybrid_with_word_pdf")
    EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "wp18-word-pdf-task-1",
            "person_id": p.pk,
            "renewal_id": rn_hybrid.pk,
            "contract_category": "MAIN",
            "contract_type": "实习生协议",
        },
    )
    scheduled.clear()
    maintain_renewal_signing()
    assert rn_hybrid.pk not in scheduled
    assert process_renewal_signing(rn_hybrid.pk, provider=FakeRenewalProvider()) == {
        "state": "NO_WORK"
    }
    assert not RenewalSigningAttempt.objects.filter(renewal=rn_hybrid).exists()
    assert launch_calls == []


def test_wp18_audit_r1_cross_person_renewal_auxiliary_and_terminal_conflict_guards(
    loop_b_env, client, monkeypatch
):
    """WP 1.8 R1：跨人 renewal_id 422 拦截、附属协议不推进续签、已撤销/终止迟到回执标冲突不覆写。"""
    from modules.hr.models import ContractRenewal
    from modules.hr.use_cases.contract_batch_dispatch import (
        _advance_renewal_on_signed,
        _advance_renewal_to_signing,
        _archive_signed_pdf_idempotent,
    )

    _login_client(client, loop_b_env["hr_user"], feishu_uid="hr_wp18_r1")
    p_a, _, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-R1-A",
        name="员工甲",
        recruitment_number="RN-R1-A",
        mobile="13800099001",
    )
    p_b, _, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-R1-B",
        name="员工乙",
        recruitment_number="RN-R1-B",
        mobile="13800099002",
    )
    for person in (p_a, p_b):
        person.employment_status = Person.EmploymentStatus.EMPLOYED
        person.save(update_fields=["employment_status"])

    rn_a = ContractRenewal.objects.create(
        status="ACTIVE",
        details={"person_id": p_a.pk, "stage": "待发放合同", "round_no": 1, "record_version": 1},
    )
    rn_b = ContractRenewal.objects.create(
        status="ACTIVE",
        details={"person_id": p_b.pk, "stage": "待发放合同", "round_no": 1, "record_version": 1},
    )

    signer = {
        "actorId": "emp_a",
        "permissions": ["sign"],
        "actorType": "person",
        "actorName": "员工甲",
        "accountName": "13800099001",
    }
    task = {
        "ownerId": {"openId": "corp_mc_001"},
        "signTaskStatus": "sign_progress",
        "actors": [{"actor": signer}],
    }
    monkeypatch.setattr(
        "modules.integration.services.fadada_get_task_detail", lambda tid, **kw: task
    )

    # 1) P1: claim_external_fadada_contract blocks cross-person renewal_id with 422
    cross_resp = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps(
            {
                "person_id": p_a.pk,
                "renewal_id": rn_b.pk,
                "sign_task_id": "EXT-CROSS-RN-1",
                "reason": "跨人误绑续签测试",
            }
        ),
        content_type="application/json",
    )
    assert cross_resp.status_code == 422
    assert "续签记录与目标员工不匹配" in cross_resp.json()["detail"]
    assert not EmploymentContract.objects.filter(details__task_id="EXT-CROSS-RN-1").exists()
    rn_b.refresh_from_db()
    assert rn_b.details["stage"] == "待发放合同"

    # Defensive guard inside _advance_renewal_to_signing / _advance_renewal_on_signed
    c_a_main = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "person_id": p_a.pk,
            "renewal_id": rn_b.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
        },
    )
    _advance_renewal_to_signing(rn_b, c_a_main, signing_task_status="launched")
    rn_b.refresh_from_db()
    assert rn_b.details["stage"] == "待发放合同"
    _advance_renewal_on_signed(rn_b, c_a_main, person=p_a)
    rn_b.refresh_from_db()
    assert rn_b.details["stage"] == "待发放合同"

    # 2) P2 #1: auxiliary NDA contract must NEVER advance renewal to 签署中 or 已完成
    aux_resp = client.post(
        "/api/v1/hr/contracts/claim-external-fadada",
        data=json.dumps(
            {
                "person_id": p_a.pk,
                "renewal_id": rn_a.pk,
                "contract_type": "保密协议",
                "sign_task_id": "EXT-AUX-NDA-1",
                "reason": "认领保密协议",
            }
        ),
        content_type="application/json",
    )
    assert aux_resp.status_code == 200, aux_resp.content
    aux_cid = aux_resp.json()["contract_id"]
    rn_a.refresh_from_db()
    assert rn_a.details["stage"] == "待发放合同"

    task.update(signTaskStatus="sign_completed", finishTime="2026-12-22T14:00:00+08:00")
    signer["signStatus"] = "signed"
    monkeypatch.setattr(
        "modules.integration.services.fadada_download_signed_pdf", lambda **kw: _make_pdf_bytes(1)
    )
    assert process_word_pdf_contract_followup(aux_cid)["status"] == "archived"
    rn_a.refresh_from_db()
    assert rn_a.details["stage"] == "待发放合同"

    # 3) P2 #2: late signed receipt on revoked / provider_terminal contract marks conflict only
    rn_term = ContractRenewal.objects.create(
        status="ACTIVE",
        details={"person_id": p_a.pk, "stage": "签署中", "round_no": 1, "record_version": 2},
    )
    c_provider_term = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "failed",
            "provider_terminal": True,
            "provider_status": "revoked",
            "person_id": p_a.pk,
            "renewal_id": rn_term.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
        },
    )
    assert (
        _archive_signed_pdf_idempotent(
            c_provider_term.pk,
            pdf_bytes=_make_pdf_bytes(1),
            provider_status="sign_completed",
            signed_at_iso="2026-12-22T14:05:00+08:00",
            contract_number="HT-LATE-CONFLICT-1",
        )
        is False
    )
    c_provider_term.refresh_from_db()
    assert c_provider_term.details["state"] == "failed"
    assert c_provider_term.details["terminal_result_conflict"] is True
    assert not c_provider_term.details.get("pdf_path")
    rn_term.refresh_from_db()
    assert rn_term.details["stage"] == "签署中"

    c_revoked_state = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "revoked",
            "person_id": p_a.pk,
            "renewal_id": rn_term.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
        },
    )
    assert (
        _archive_signed_pdf_idempotent(
            c_revoked_state.pk,
            pdf_bytes=_make_pdf_bytes(1),
            provider_status="finished",
            signed_at_iso="2026-12-22T14:10:00+08:00",
        )
        is False
    )
    c_revoked_state.refresh_from_db()
    assert c_revoked_state.details["state"] == "revoked"
    assert c_revoked_state.details["terminal_result_conflict"] is True
    rn_term.refresh_from_db()
    assert rn_term.details["stage"] == "签署中"


@pytest.mark.django_db
def test_c31_10_fadada_validate_pdf_bytes_calls_real_validate_upload():
    """C31-10: _validate_pdf_bytes must invoke real validate_upload with 1 positional arg."""
    from modules.integration.use_cases.fadada_word_pdf import _validate_pdf_bytes

    valid_pdf = _make_pdf_bytes(1)
    assert _validate_pdf_bytes(valid_pdf) is True
    assert _validate_pdf_bytes(b"not a pdf") is False
    assert _validate_pdf_bytes(b"%PDF-1.4\ncorrupted-no-eof") is False
    assert _validate_pdf_bytes(b"") is False


@pytest.mark.django_db
def test_c31_09_rollback_audit_actions_allowed_without_actor():
    """C31-09: Async worker rollback audit actions accept actor=None via real audit service."""
    from modules.audit import services as audit_services
    from modules.audit.models import BusinessOperation

    op_ret = audit_services.record_business_operation(
        actor=None,
        action="intern_retention_draft.rolled_back",
        object_type="intern_retention_draft",
        object_id="9001",
        after={"person_id": 1, "status": "READY"},
    )
    op_pt = audit_services.record_business_operation(
        actor=None,
        action="part_time_exception.rolled_back",
        object_type="part_time_exception_request",
        object_id="9002",
        after={"project_id": 2, "status": "APPROVED"},
    )
    assert BusinessOperation.objects.filter(
        pk=op_ret.pk,
        actor__isnull=True,
        action="intern_retention_draft.rolled_back",
        object_type="intern_retention_draft",
    ).exists()
    assert BusinessOperation.objects.filter(
        pk=op_pt.pk,
        actor__isnull=True,
        action="part_time_exception.rolled_back",
        object_type="part_time_exception_request",
    ).exists()


def test_c31_10_fadada_parse_keyword_positions_v51_singular_coordinate():
    """C31-10: _parse_keyword_positions supports Fadada v5.1 singular `coordinate` dict
    alongside legacy plural `coordinates`/`coordinateList` lists and flat coordinate keys.
    """
    from modules.integration.use_cases.fadada_word_pdf import _parse_keyword_positions

    v51_resp = {
        "positions": [
            {
                "keyword": "甲方（公章）：",
                "positions": [
                    {
                        "positionPageNo": 2,
                        "coordinate": {"positionX": "146.353", "positionY": "296.878"},
                    }
                ],
            },
            {
                "keyword": "乙方（签字）：",
                "positions": [
                    {
                        "positionPageNo": 2,
                        "coordinate": {"positionX": "362.5", "positionY": "296.878"},
                    }
                ],
            },
            {
                "keyword": "甲方签署日期：",
                "positions": [
                    {
                        "pageNo": 2,
                        "coordinate": {"x": 146.5, "y": 240.25},
                    }
                ],
            },
            {
                "keyword": "乙方签署日期：",
                "positions": [
                    {
                        "positionPageNo": 2,
                        "coordinates": [{"positionX": "362.5", "positionY": "240.25"}],
                    }
                ],
            },
            {
                "keyword": "兼容扁平坐标：",
                "positions": [
                    {"positionPageNo": 1, "positionX": "88.0", "positionY": "99.5"},
                ],
            },
        ]
    }

    parsed = _parse_keyword_positions(v51_resp)
    assert parsed["甲方（公章）："] == [{"pageNo": 2, "x": 146.353, "y": 296.878}]
    assert parsed["乙方（签字）："] == [{"pageNo": 2, "x": 362.5, "y": 296.878}]
    assert parsed["甲方签署日期："] == [{"pageNo": 2, "x": 146.5, "y": 240.25}]
    assert parsed["乙方签署日期："] == [{"pageNo": 2, "x": 362.5, "y": 240.25}]
    assert parsed["兼容扁平坐标："] == [{"pageNo": 1, "x": 88.0, "y": 99.5}]


@pytest.mark.django_db
def test_c31_10_fadada_create_payload_declares_doc_fields_and_actor_refs(loop_b_env):
    """C31-10: Fadada v5.1 /sign-task/create must declare all controls in docs[0].docFields
    and reference them from actors[].signFields via fieldDocId + fieldId (+ sealId for seals).
    """
    from modules.hr.use_cases.contract_batch_dispatch import _build_fadada_create_payload

    company = loop_b_env["company"]
    p1 = Person.objects.create(
        employee_no="MCE-V51-001",
        name="法大大实测员",
        company=company,
        organization=loop_b_env["dept"],
        position=loop_b_env["pos"],
    )
    entity_cfg = loop_b_env["entity_cfg"]
    version = loop_b_env["version"]
    batch = ContractDispatchBatch.objects.create(
        idempotency_key="idem-c31-10-v51",
        entry_source="ONBOARDING_LIST",
        selection_mode="RULE_MATCHED",
        total_count=1,
        queued_count=1,
        created_by=loop_b_env["hr_user"],
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=version,
        dispatch_batch=batch,
        details={
            "source": "fadada_word_pdf",
            "state": "launch_pending",
            "person_id": p1.pk,
            "company_id": company.pk,
            "signing_entity_config_id": entity_cfg.pk,
            "contract_type": "劳动合同",
        },
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=p1,
        scene="ONBOARDING",
        company=company,
        signing_entity_config_id=entity_cfg.pk,
        template_version=version,
        contract=contract,
        resolved_fields={"员工姓名": p1.name, "手机号": "13800138001"},
        item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
    )
    anchor_positions = {
        "甲方（公章）：": [{"pageNo": 2, "x": 146.353, "y": 296.878}],
        "乙方（签字）：": [{"pageNo": 2, "x": 362.5, "y": 296.878}],
        "甲方签署日期：": [{"pageNo": 2, "x": 146.353, "y": 240.0}],
        "乙方签署日期：": [{"pageNo": 2, "x": 362.5, "y": 240.0}],
    }

    # Multi-page PDF -> declares all 4 anchor controls + corp_seal_cross_page_1 in docs[0].docFields
    payload_multi, cross_applied = _build_fadada_create_payload(
        contract=contract,
        item=item,
        entity_cfg=entity_cfg,
        version=version,
        file_id="fdd_file_v51",
        anchor_positions=anchor_positions,
        page_count=2,
        page_size=(595.0, 842.0),
        launch_reference="launch-v51-multi",
    )
    assert cross_applied is True
    doc = payload_multi["docs"][0]
    assert doc["docId"] == "1"
    doc_fields = doc["docFields"]
    doc_fields_by_id = {f["fieldId"]: f for f in doc_fields}
    assert set(doc_fields_by_id) == {
        "person_sign_1",
        "person_date_1",
        "corp_seal_1",
        "corp_date_1",
        "corp_seal_cross_page_1",
    }
    for field_id, field_def in doc_fields_by_id.items():
        assert field_def["fieldId"] == field_id
        assert isinstance(field_def["fieldName"], str) and field_def["fieldName"].strip()
        assert field_def["fieldType"]
        assert "position" in field_def
        assert "sealId" not in field_def
        assert "fieldDocId" not in field_def

    emp_actor = next(a for a in payload_multi["actors"] if a["actor"]["actorType"] == "person")
    corp_actor = next(a for a in payload_multi["actors"] if a["actor"]["actorType"] == "corp")

    assert emp_actor["signFields"] == [
        {"fieldDocId": "1", "fieldId": "person_sign_1"},
        {"fieldDocId": "1", "fieldId": "person_date_1"},
    ]
    assert corp_actor["signFields"] == [
        {"fieldDocId": "1", "fieldId": "corp_seal_1", "sealId": entity_cfg.default_seal_id},
        {"fieldDocId": "1", "fieldId": "corp_date_1"},
        {
            "fieldDocId": "1",
            "fieldId": "corp_seal_cross_page_1",
            "sealId": entity_cfg.cross_page_seal_id or entity_cfg.default_seal_id,
        },
    ]
    # Every actor signField references a declared docField without duplicate position/fieldType
    for actor in (emp_actor, corp_actor):
        for ref in actor["signFields"]:
            assert ref["fieldDocId"] == doc["docId"]
            assert ref["fieldId"] in doc_fields_by_id
            assert "position" not in ref
            assert "fieldType" not in ref

    # Single-page PDF -> cross-page seal omitted from both docFields and corp actor signFields
    payload_1p, cross_applied_1p = _build_fadada_create_payload(
        contract=contract,
        item=item,
        entity_cfg=entity_cfg,
        version=version,
        file_id="fdd_file_v51_1p",
        anchor_positions=anchor_positions,
        page_count=1,
        page_size=(595.0, 842.0),
        launch_reference="launch-v51-1p",
    )
    assert cross_applied_1p is False
    doc_ids_1p = {f["fieldId"] for f in payload_1p["docs"][0]["docFields"]}
    assert "corp_seal_cross_page_1" not in doc_ids_1p
    assert doc_ids_1p == {"person_sign_1", "person_date_1", "corp_seal_1", "corp_date_1"}
    corp_1p = next(a for a in payload_1p["actors"] if a["actor"]["actorType"] == "corp")
    assert all(ref["fieldId"] != "corp_seal_cross_page_1" for ref in corp_1p["signFields"])


@pytest.mark.django_db
def test_onboarding_preflight_hr_preparation_and_candidate_fallback_when_person_none(loop_b_env):
    """When PendingOnboarding.person is None, preflight falls back to hr_preparation
    (department/position/employment_type + department.company_id), employee_no, and
    Candidate / submitted OnboardingMaterialIntake name while preserving TC-10 activation gate.
    """
    from uuid import uuid4

    from modules.hr.models import OnboardingMaterialIntake, OnboardingMaterialReceipt
    from modules.hr.use_cases.contract_batch_dispatch import preflight_contract_batch
    from modules.organization.models import WorkLocation

    company = loop_b_env["company"]
    dept = loop_b_env["dept"]
    pos = loop_b_env["pos"]
    hr_user = loop_b_env["hr_user"]
    work_loc = WorkLocation.objects.create(
        code="WL-PREP-FB",
        name="重庆-汉国中心",
        status=WorkLocation.Status.IN_USE,
        validity_mode=WorkLocation.Mode.ALWAYS_ENABLED,
        creation_key=uuid4(),
        created_by=hr_user,
    )

    cand = Candidate.objects.create(
        source_key="cand-prep-fallback-1",
        status="ACTIVE",
        details={
            "name": "预检候选人甲",
            "local_training": {"schedule": {"day_one": "2026-12-15"}},
        },
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-PREP-FB-1",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_p=Decimal("8000"),
        regular_a=Decimal("500"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("8500"),
        probation_p=Decimal("6800"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("6800"),
    )
    onb = PendingOnboarding.objects.create(
        status="ACTIVE",
        person=None,
        work_location=work_loc,
        details={
            "local_training_candidate_id": cand.pk,
            "recruitment_number": "RN-PREP-FB-1",
            "employee_no": "MCE-PREP-001",
            "hr_preparation": {
                "department_id": dept.pk,
                "position_id": pos.pk,
                "employment_type": "FULL_TIME",
                "hiring_intent": "CONFIRMED",
            },
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="sub-prep-fb-1",
        recruitment_number="RN-PREP-FB-1",
        candidate=cand,
        onboarding=onb,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    OnboardingMaterialIntake.objects.create(
        candidate=cand,
        recruitment_number="RN-PREP-FB-1",
        token_digest="tok-prep-fb-1",
        issued_by=hr_user,
        receipt=receipt,
        materials={
            "name": "入职资料姓名备选",
            "phone": "13800138099",
            "identity_number": "50010119980101001X",
            "address": "重庆市渝北区示例街道 88 号",
        },
        submitted_at=timezone.now(),
    )

    preflight = preflight_contract_batch(
        hr_user,
        {
            "entry_source": ContractDispatchBatch.EntrySource.ONBOARDING_LIST,
            "selection_mode": ContractDispatchBatch.SelectionMode.RULE_MATCHED,
            "items": [{"onboarding_id": onb.pk}],
        },
    )
    assert preflight["total_count"] == 1
    row = preflight["items"][0]
    assert row["person_name"] == "预检候选人甲"
    assert row["employee_no"] == "MCE-PREP-001"
    assert row["company_id"] == company.pk
    assert row["company_name"] == company.organization_name
    assert row["department_name"] == dept.organization_name
    assert row["position_name"] == pos.position_name
    assert row["employment_type"] == "FULL_TIME"
    assert row["system_fields"]["员工姓名"] == "预检候选人甲"
    assert row["system_fields"]["员工编号"] == "MCE-PREP-001"
    assert row["system_fields"]["公司名称"] == company.organization_name
    assert row["system_fields"]["所属部门"] == dept.organization_name
    assert row["system_fields"]["岗位名称"] == pos.position_name
    # TC-10 activation gate MUST still block, and NONE of the 5 resolved fields may be missing
    assert row["blocked"] is True
    assert row["blockers"] == [
        "入职账号尚未激活，请等待员工完成飞书/系统账号激活后再发放入职首签合同"
    ]
    for field_name in ("公司名称", "员工姓名", "员工编号", "岗位名称", "所属部门"):
        assert field_name not in row["missing_fields"]

    # When both onboarding.details["name"] and Candidate.details["name"] are blank,
    # person_name falls back to submitted OnboardingMaterialIntake.materials["name"].
    cand.details = {"local_training": {"schedule": {"day_one": "2026-12-15"}}}
    cand.save(update_fields=["details"])
    preflight_intake = preflight_contract_batch(
        hr_user,
        {
            "entry_source": ContractDispatchBatch.EntrySource.ONBOARDING_LIST,
            "selection_mode": ContractDispatchBatch.SelectionMode.RULE_MATCHED,
            "items": [{"onboarding_id": onb.pk}],
        },
    )
    row_intake = preflight_intake["items"][0]
    assert row_intake["person_name"] == "入职资料姓名备选"
    assert row_intake["system_fields"]["员工姓名"] == "入职资料姓名备选"


@pytest.mark.django_db
def test_auto_dispatch_word_pdf_contracts_scheduler_full_lifecycle(
    loop_b_env, monkeypatch, settings, django_capture_on_commit_callbacks
):
    """Auto-dispatch scheduler supports FULL_TIME & FORMER_INTERN onboarding and RENEWAL,
    enforces fail-closed gates (mode, trigger_mode, activation, required fields), guarantees
    strict idempotency & anti-loop protection for FAILED/NEEDS_REVIEW items, writes real
    actor=None audit logs, and integrates with queue_direct_contract_followups.
    """
    from modules.audit.models import BusinessOperation
    from modules.hr import services as hr_services
    from modules.hr.use_cases import contract_batch_dispatch
    from modules.hr.use_cases.contract_batch_dispatch import (
        queue_auto_dispatch_word_pdf_contracts,
    )

    company = loop_b_env["company"]
    template = loop_b_env["template"]
    version = loop_b_env["version"]
    rule_ft = loop_b_env["rule"]

    enqueued_items: list[int] = []
    monkeypatch.setattr(
        contract_batch_dispatch,
        "_enqueue_dispatch_items",
        lambda ids: enqueued_items.extend(ids),
    )

    # Create full-time activated onboarding with complete fields + Offer snapshot
    p_ft, onb_ft, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-FT1",
        name="全职自动发甲",
        recruitment_number="RN-AUTO-FT1",
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-AUTO-FT1",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_p=Decimal("9000"),
        regular_a=Decimal("500"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("9500"),
        probation_p=Decimal("7600"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("7600"),
    )

    # 1) Legacy mode -> fast exit 0
    settings.CONTRACT_SIGNING_MODE = "legacy_template"
    assert queue_auto_dispatch_word_pdf_contracts() == 0
    assert ContractDispatchBatch.objects.count() == 0

    # 2) Hybrid mode, but rule is still MANUAL_CONFIRM -> fast exit 0
    settings.CONTRACT_SIGNING_MODE = "hybrid"
    assert rule_ft.trigger_mode == ContractDispatchRule.TriggerMode.MANUAL_CONFIRM
    assert queue_auto_dispatch_word_pdf_contracts() == 0
    assert ContractDispatchBatch.objects.count() == 0

    # 3) Enable AUTO_DISPATCH for FULL_TIME + add FORMER_INTERN AUTO_DISPATCH rule
    rule_ft.trigger_mode = ContractDispatchRule.TriggerMode.AUTO_DISPATCH
    rule_ft.save(update_fields=["trigger_mode"])

    rule_former = ContractDispatchRule.objects.create(
        name="往届实习生入职自动发规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        trigger_mode=ContractDispatchRule.TriggerMode.AUTO_DISPATCH,
        priority=15,
        is_enabled=True,
        template=template,
        company_ids=[company.pk],
        employment_types=["FORMER_INTERN"],
        condition_fingerprint="fp-former-auto",
    )

    # Former intern activated onboarding with complete fields
    p_fi, onb_fi, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-FI1",
        name="往届实习自动发乙",
        recruitment_number="RN-AUTO-FI1",
    )
    p_fi.employment_type = "FORMER_INTERN"
    p_fi.save(update_fields=["employment_type"])
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-AUTO-FI1",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_p=Decimal("6000"),
        regular_a=Decimal("0"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("6000"),
        probation_p=Decimal("5000"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("5000"),
    )

    # Unactivated full-time onboarding -> MUST be skipped
    _, onb_unact, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-UNACT",
        name="未激活跳过丙",
        recruitment_number="RN-AUTO-UNACT",
    )
    onb_unact.details["account_activated"] = False
    onb_unact.details["feishu_account"] = {"activation_status": "waiting"}
    onb_unact.save(update_fields=["details"])
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-AUTO-UNACT",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_base_salary=Decimal("8000"),
        probation_base_salary=Decimal("7000"),
    )

    # Activated full-time onboarding missing Offer salary (missing required fields) -> skipped
    _, onb_missing, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-MISS",
        name="缺薪资跳过丁",
        recruitment_number="RN-AUTO-MISS",
    )

    # Historical FAILED & NEEDS_REVIEW items -> MUST NEVER loop or create new batches
    p_fail, onb_fail, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-FAIL",
        name="历史失败不死循环戊",
        recruitment_number="RN-AUTO-FAIL",
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-AUTO-FAIL",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_base_salary=Decimal("8000"),
        probation_base_salary=Decimal("7000"),
    )
    prior_fail_batch = ContractDispatchBatch.objects.create(
        idempotency_key="prior-fail-batch-1",
        entry_source=ContractDispatchBatch.EntrySource.ONBOARDING_LIST,
        selection_mode=ContractDispatchBatch.SelectionMode.RULE_MATCHED,
        total_count=1,
        failed_count=1,
    )
    ContractDispatchBatchItem.objects.create(
        batch=prior_fail_batch,
        person=p_fail,
        onboarding_id=onb_fail.pk,
        scene=ContractDispatchRule.Scene.ONBOARDING,
        company=company,
        template_version=version,
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
        error_code="FADADA_REJECTED",
    )

    p_nr, onb_nr, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-NR",
        name="历史待核对不死循环己",
        recruitment_number="RN-AUTO-NR",
    )
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-AUTO-NR",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_base_salary=Decimal("8000"),
        probation_base_salary=Decimal("7000"),
    )
    prior_nr_batch = ContractDispatchBatch.objects.create(
        idempotency_key="prior-nr-batch-1",
        entry_source=ContractDispatchBatch.EntrySource.ONBOARDING_LIST,
        selection_mode=ContractDispatchBatch.SelectionMode.RULE_MATCHED,
        total_count=1,
        needs_review_count=1,
    )
    ContractDispatchBatchItem.objects.create(
        batch=prior_nr_batch,
        person=p_nr,
        onboarding_id=onb_nr.pk,
        scene=ContractDispatchRule.Scene.ONBOARDING,
        company=company,
        template_version=version,
        item_status=ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW,
        error_code="TIMEOUT",
    )

    # Run scheduler -> ONLY p_ft & p_fi dispatched (2 total)
    with django_capture_on_commit_callbacks(execute=True):
        queued_first = queue_auto_dispatch_word_pdf_contracts()
    assert queued_first == 2

    auto_items = list(
        ContractDispatchBatchItem.objects.filter(
            onboarding_id__in=[onb_ft.pk, onb_fi.pk]
        ).select_related("batch", "contract")
    )
    assert len(auto_items) == 2
    assert set(enqueued_items) == {it.pk for it in auto_items}
    by_ob = {it.onboarding_id: it for it in auto_items}
    assert by_ob[onb_ft.pk].item_status == ContractDispatchBatchItem.ItemStatus.QUEUED
    assert by_ob[onb_ft.pk].matched_rule_id == rule_ft.pk
    assert by_ob[onb_ft.pk].batch.created_by is None
    assert by_ob[onb_ft.pk].batch.selection_mode == ContractDispatchBatch.SelectionMode.RULE_MATCHED
    assert by_ob[onb_fi.pk].item_status == ContractDispatchBatchItem.ItemStatus.QUEUED
    assert by_ob[onb_fi.pk].matched_rule_id == rule_former.pk

    # Unactivated, missing-fields, FAILED, and NEEDS_REVIEW candidates have ZERO new items
    assert not ContractDispatchBatchItem.objects.filter(
        onboarding_id__in=[onb_unact.pk, onb_missing.pk]
    ).exists()
    assert ContractDispatchBatchItem.objects.filter(onboarding_id=onb_fail.pk).count() == 1
    assert ContractDispatchBatchItem.objects.filter(onboarding_id=onb_nr.pk).count() == 1

    # Real actor=None BusinessOperation audit records exist for both auto-dispatched batches
    hr_user = loop_b_env["hr_user"]
    batch_list = hr_services.list_contract_batches(hr_user, offset=0, limit=50)
    by_batch_id = {b["id"]: b for b in batch_list["items"]}
    assert by_batch_id[prior_fail_batch.pk]["created_by_name"] == "—"
    for it in auto_items:
        assert by_batch_id[it.batch_id]["created_by_name"] == "系统自动发送"
        detail = hr_services.get_contract_batch_detail(hr_user, it.batch_id)
        assert detail["created_by_name"] == "系统自动发送"
        assert BusinessOperation.objects.filter(
            actor__isnull=True,
            action="contract_batch.auto_dispatched",
            object_type="contract_dispatch_batch",
            object_id=str(it.batch_id),
        ).exists()

    # Calling scheduler a second time is strictly idempotent (returns 0)
    assert queue_auto_dispatch_word_pdf_contracts() == 0

    # 4) Renewal AUTO_DISPATCH + integration through queue_direct_contract_followups()
    rn_docx = _make_docx_bytes(
        [
            "甲方：{{公司名称}}，法定代表人：{{法定代表人}}，地址：{{公司注册地址}}",
            "乙方：{{员工姓名}}（{{员工编号}}），手机：{{手机号}}，身份证：{{身份证号}}，地址：{{通讯地址}}",
            "岗位：{{岗位名称}}，部门：{{所属部门}}，地点：{{工作地点}}",
            "期限：{{合同年限}}年，自{{合同开始日期}}至{{合同结束日期}}",
            "转正基本工资：{{转正基本工资}}元（大写：{{转正基本工资大写}}）",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ]
    )
    rn_path = default_storage.save("hr/contract-templates/test/rn_v1.docx", ContentFile(rn_docx))
    tpl_rn = ContractTemplate.objects.create(
        code="labor_ft_renewal_auto",
        name="全职续签劳动合同",
        contract_type="劳动合同",
        status=ContractTemplate.Status.PUBLISHED,
        enable_cross_page_seal=True,
        cross_page_seal_config={"position_y_ratio": 0.5, "page_range": "all"},
        default_term_config={"term_type": "fixed", "contract_years": 3, "probation_months": 0},
    )
    ver_rn = ContractTemplateVersion.objects.create(
        template=tpl_rn,
        version_no=1,
        source_file_path=rn_path,
        file_name="labor_rn_v1.docx",
        file_sha256="b" * 64,
        declared_variables=[
            "公司名称",
            "法定代表人",
            "公司注册地址",
            "员工姓名",
            "员工编号",
            "手机号",
            "身份证号",
            "通讯地址",
            "岗位名称",
            "所属部门",
            "工作地点",
            "合同年限",
            "合同开始日期",
            "合同结束日期",
            "转正基本工资",
            "转正基本工资大写",
        ],
        detected_anchors={"corp_seal": 1, "person_sign": 1, "corp_date": 1, "person_date": 1},
        enable_cross_page_seal_snapshot=True,
        cross_page_seal_config_snapshot={"position_y_ratio": 0.5, "page_range": "all"},
        default_term_config_snapshot={
            "term_type": "fixed",
            "contract_years": 3,
            "probation_months": 0,
        },
        inspection_ok=True,
    )
    tpl_rn.current_version = ver_rn
    tpl_rn.save(update_fields=["current_version"])

    rule_rn = ContractDispatchRule.objects.create(
        name="全职续签自动发规则",
        scene=ContractDispatchRule.Scene.RENEWAL,
        trigger_mode=ContractDispatchRule.TriggerMode.AUTO_DISPATCH,
        priority=20,
        is_enabled=True,
        template=tpl_rn,
        company_ids=[company.pk],
        employment_types=["FULL_TIME"],
        condition_fingerprint="fp-rn-ft-auto",
    )
    p_rn, onb_rn, _ = _create_person_with_onboarding(
        loop_b_env,
        emp_no="MCE-AUTO-RN1",
        name="全职续签自动发庚",
        recruitment_number="RN-AUTO-RN1",
    )
    # Already EMPLOYED person with an active historical PendingOnboarding must NOT be
    # re-dispatched for ONBOARDING, and SHOULD be auto-dispatched for RENEWAL.
    p_rn.employment_status = Person.EmploymentStatus.EMPLOYED
    p_rn.save(update_fields=["employment_status"])
    OfferCompensationSnapshot.objects.create(
        recruitment_number="RN-AUTO-RN1",
        approval_status="通过",
        inferred_pay_unit="MONTHLY",
        regular_p=Decimal("10000"),
        regular_a=Decimal("0"),
        regular_m=Decimal("0"),
        regular_base_salary=Decimal("10000"),
        probation_p=Decimal("10000"),
        probation_a=Decimal("0"),
        probation_m=Decimal("0"),
        probation_base_salary=Decimal("10000"),
    )
    old_main = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "person_id": p_rn.pk,
            "company_id": company.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "state": "archived",
            "terms": {"starts_on": "2024-01-01", "ends_on": "2026-12-31"},
        },
    )
    rn = ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": p_rn.pk,
            "company_id": company.pk,
            "stage": "待发放合同",
            "round_no": 1,
            "record_version": 1,
            "employee_decision": "同意续签",
            "pm_decision": "同意续签",
            "renewal_starts_on": "2027-01-01",
            "original_contract": {"id": old_main.pk, "ends_on": "2026-12-31"},
            "salary_snapshot": {
                "unit": "月薪",
                "regular_base_salary": "10000",
                "probation_base_salary": "10000",
            },
        },
    )

    from modules.hr.tasks import queue_direct_contract_followups_task

    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = ""
    monkeypatch.setattr(hr_services, "queue_word_pdf_contract_followups", lambda: 0)
    with django_capture_on_commit_callbacks(execute=True):
        queued_via_task = queue_direct_contract_followups_task()
    assert queued_via_task == 1
    assert not ContractDispatchBatchItem.objects.filter(onboarding_id=onb_rn.pk).exists()
    rn_item = ContractDispatchBatchItem.objects.filter(renewal_id=rn.pk).first()
    assert rn_item is not None
    assert rn_item.pk in enqueued_items
    assert rn_item.matched_rule_id == rule_rn.pk
    assert rn_item.item_status == ContractDispatchBatchItem.ItemStatus.QUEUED
    rn_detail = hr_services.get_contract_batch_detail(hr_user, rn_item.batch_id)
    assert rn_detail["created_by_name"] == "系统自动发送"
    rn.refresh_from_db()
    assert rn.details["stage"] == "签署中"
    assert BusinessOperation.objects.filter(
        actor__isnull=True,
        action="contract_batch.auto_dispatched",
        object_type="contract_dispatch_batch",
        object_id=str(rn_item.batch_id),
    ).exists()

    # Second call through queue_direct_contract_followups_task -> 0
    assert queue_direct_contract_followups_task() == 0
