"""MMOS 2.18.0 闭环 A 全面回归测试（模板库、渲染底座、多维发送规则、签约主体与权限隔离）。"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date
from decimal import Decimal

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from docx import Document

from modules.hr.models import (
    ContractSigningEntityConfig,
    ContractTemplateVersion,
    EmploymentContract,
    Person,
)
from modules.hr.use_cases import contract_docx_render
from modules.hr.use_cases.contract_docx_render import (
    ContractRenderError,
    add_months_minus_one_day,
    add_years_minus_one_day,
    amount_to_rmb_upper,
    compute_contract_term_dates,
    inspect_contract_docx,
    validate_docx_archive,
)
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    UserPersonLink,
)
from modules.integration.adapters.fadada import FadadaClient
from modules.integration.use_cases.fadada_chain_check import minimal_pdf
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
User = get_user_model()


def _make_docx_bytes(
    paragraphs: list[str], *, extra_files: dict[str, bytes] | None = None
) -> bytes:
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    raw = buf.getvalue()
    if not extra_files:
        return raw
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(raw), "r") as zin,
        zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        for fname, content in extra_files.items():
            zout.writestr(fname, content)
    return out.getvalue()


def _valid_contract_docx(extra_text: str = "") -> bytes:
    lines = [
        "劳动合同书",
        "甲方：{{公司名称}}，法定代表人：{{法定代表人}}，注册地址：{{公司注册地址}}",
        "乙方：{{员工姓名}}（{{员工编号}}），身份证号：{{身份证号}}，手机号：{{手机号}}",
        "岗位：{{岗位名称}}，部门：{{所属部门}}，工作地点：{{工作地点}}",
        "合同期限：{{合同年限}}年，自{{合同开始日期}}起至{{合同结束日期}}止。",
        "试用期：{{试用期月数}}个月，工资：{{试用期基本工资}}元（{{试用期基本工资大写}}）。",
        "转正工资：{{转正基本工资}}元（P={{P基础底薪}} A={{A能力补贴}} M={{M管理责任补贴}}）。",
        "甲方（公章）：",
        "甲方签署日期：",
        "乙方（签字）：",
        "乙方签署日期：",
    ]
    if extra_text:
        lines.append(extra_text)
    return _make_docx_bytes(lines)


def _fake_pdf_converter(docx_bytes: bytes, *, timeout_seconds: int = 30) -> bytes:
    assert docx_bytes.startswith(b"PK\x03\x04")
    return minimal_pdf("MMOS Contract Preview PDF")


def _login_client(user, identity) -> Client:
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def _setup_granular_user(settings, username: str, operations: list[str]):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "contract-218-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    user = User.objects.create_user(username=username, password="pw", is_active=True)
    emp_no = f"EMP-{username[:12]}"
    person = Person.objects.create(
        employee_no=emp_no,
        name=f"测试-{username}",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
    )
    LoginGrant.objects.create(
        user=user,
        tenant_key="test-tenant",
        employee_no=emp_no,
        display_name=person.name,
    )
    identity = FeishuIdentity.objects.create(
        user=user,
        app_id="contract-218-test",
        tenant_key="test-tenant",
        employee_no=emp_no,
        open_id=f"open-{username}",
    )
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    for op in operations:
        app, codename = op.split(".")
        PermissionScope.objects.create(
            person=person,
            permission=Permission.objects.get(content_type__app_label=app, codename=codename),
            scope="all",
            effect="allow",
        )
    client = _login_client(user, identity)
    return user, person, client


def _setup_org_fixtures():
    comp_a = Organization.objects.create(
        organization_code="COMP_A",
        organization_name="重庆沐晨人工智能科技有限公司",
        organization_type="COMPANY",
    )
    comp_b = Organization.objects.create(
        organization_code="COMP_B",
        organization_name="重庆橙晨科技有限公司",
        organization_type="COMPANY",
    )
    parent_dept = Organization.objects.create(
        organization_code="DEPT_DATA",
        organization_name="数据中心",
        organization_type="DEPARTMENT",
        parent=comp_a,
        company=comp_a,
    )
    child_dept = Organization.objects.create(
        organization_code="DEPT_DATA_DEV",
        organization_name="数据研发组",
        organization_type="DEPARTMENT",
        parent=parent_dept,
        company=comp_a,
    )
    pos_pm = Position.objects.create(
        position_code="POS_PM",
        position_name="项目经理",
        organization=child_dept,
        company=comp_a,
    )
    pos_eng = Position.objects.create(
        position_code="POS_ENG",
        position_name="数据标注工程师",
        organization=child_dept,
        company=comp_a,
    )
    return comp_a, comp_b, parent_dept, child_dept, pos_pm, pos_eng


# ---------------------------------------------------------------------------
# 1. 人民币财务大写 & 期限/闰年计算器单元测试
# ---------------------------------------------------------------------------


def test_rmb_uppercase_and_term_date_calculators():
    assert amount_to_rmb_upper(0) == "零元整"
    assert amount_to_rmb_upper(6800) == "陆仟捌佰元整"
    assert amount_to_rmb_upper("6850.5") == "陆仟捌佰伍拾元伍角"
    assert amount_to_rmb_upper(Decimal("10010.05")) == "壹万零壹拾元零伍分"
    assert amount_to_rmb_upper("100000000") == "壹亿元整"
    assert amount_to_rmb_upper("0.50") == "伍角"
    assert amount_to_rmb_upper("0.08") == "捌分"

    # TC-05: 2026-12-15，3 年，试用期 3 个月 -> 2029-12-14 / 2027-03-14；改 1 年 -> 2027-12-14
    t3 = compute_contract_term_dates(
        start_date=date(2026, 12, 15), contract_years=3, probation_months=3
    )
    assert t3["contract_end_date"] == date(2029, 12, 14)
    assert t3["probation_start_date"] == date(2026, 12, 15)
    assert t3["probation_end_date"] == date(2027, 3, 14)
    assert t3["probation_months_display"] == "3"

    t1 = compute_contract_term_dates(
        start_date=date(2026, 12, 15), contract_years=1, probation_months=0
    )
    assert t1["contract_end_date"] == date(2027, 12, 14)
    assert t1["probation_months_display"] == "/"
    assert t1["probation_start_date"] is None
    assert t1["probation_end_date"] is None

    # 无固定期限
    t_open = compute_contract_term_dates(
        start_date=date(2026, 12, 15),
        contract_years=None,
        probation_months=None,
        term_type="open_ended",
    )
    assert t_open["contract_end_date"] is None
    assert t_open["probation_months_display"] == "/"

    # 闰年边界
    assert add_years_minus_one_day(date(2024, 2, 29), 1) == date(2025, 2, 27)
    assert add_years_minus_one_day(date(2024, 3, 1), 1) == date(2025, 2, 28)
    assert add_years_minus_one_day(date(2024, 2, 29), 4) == date(2028, 2, 28)
    assert add_months_minus_one_day(date(2024, 1, 31), 1) == date(2024, 2, 28)


# ---------------------------------------------------------------------------
# 2. TC-01：模板安全体检（ZIP炸弹 / 宏 / SSTI / 未知变量 / {{签署日期}} / 缺锚点）
# ---------------------------------------------------------------------------


def test_tc01_docx_security_and_inspection_blocks():
    # 拒绝 .docm
    with pytest.raises(ContractRenderError) as exc_info:
        validate_docx_archive(_valid_contract_docx(), "bad.docm")
    assert exc_info.value.code == "MACRO_FILE_FORBIDDEN"

    # 拒绝包含 vbaProject.bin 的宏文件
    macro_docx = _make_docx_bytes(["hello"], extra_files={"word/vbaProject.bin": b"VBA_MACRO"})
    with pytest.raises(ContractRenderError) as exc_info:
        validate_docx_archive(macro_docx, "macro.docx")
    assert exc_info.value.code == "MACRO_CONTENT_FORBIDDEN"

    # 拒绝高压缩比 ZIP 炸弹（压缩比 > 100）
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("word/padding.xml", "A" * (6 * 1024 * 1024))
    with pytest.raises(ContractRenderError) as exc_info:
        validate_docx_archive(bomb_buf.getvalue(), "bomb.docx")
    assert exc_info.value.code == "ZIP_BOMB_RATIO_LIMIT"

    # 拒绝条目数超 1000 的 ZIP 炸弹
    many_entries_buf = io.BytesIO()
    with zipfile.ZipFile(many_entries_buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("word/document.xml", "<w:document/>")
        for idx in range(1001):
            zf.writestr(f"extra/f{idx}.txt", "x")
    with pytest.raises(ContractRenderError) as exc_info:
        validate_docx_archive(many_entries_buf.getvalue(), "many.docx")
    assert exc_info.value.code == "ZIP_BOMB_ENTRIES_LIMIT"

    # 拦截 XML 实体编码绕过 SSTI（如 &#123;% if True %&#125;）
    entity_ssti_docx = _make_docx_bytes(
        [
            "甲方：{{公司名称}}",
            "甲方（公章）：",
            "甲方签署日期：",
            "乙方（签字）：",
            "乙方签署日期：",
        ],
        extra_files={"word/header1.xml": b"<w:hdr><w:t>&#123;% if True %&#125;bad</w:t></w:hdr>"},
    )
    res_entity_ssti = inspect_contract_docx(entity_ssti_docx, "entity_ssti.docx")
    assert not res_entity_ssti.ok
    assert any("控制流" in err for err in res_entity_ssti.errors)

    # 拦截 {% if %} 控制流、未知变量 {{月新}}、显式废弃 {{签署日期}}、属性访问 {{员工.__class__}}
    bad_docx = _valid_contract_docx(
        extra_text="{% if True %}测试{% endif %} {{月新}} {{签署日期}} {{员工.__class__}}"
    )
    res = inspect_contract_docx(bad_docx, "bad.docx")
    assert not res.ok
    joined = "\n".join(res.errors)
    assert "控制流" in joined
    assert "请移除 {{签署日期}}" in joined
    assert "月新" in joined
    assert "非法模板表达式" in joined

    # 拦截缺少锚点
    no_anchor_docx = _make_docx_bytes(["甲方：{{公司名称}}", "甲方（公章）：", "乙方（签字）："])
    res_anchor = inspect_contract_docx(no_anchor_docx, "no_anchor.docx")
    assert not res_anchor.ok
    assert res_anchor.detected_anchors["corp_seal"] == 1
    assert res_anchor.detected_anchors["corp_date"] == 0
    assert any("甲方签署日期：" in err for err in res_anchor.errors)

    # 合法文档通过体检
    ok_res = inspect_contract_docx(_valid_contract_docx(), "valid.docx")
    assert ok_res.ok, ok_res.errors
    assert ok_res.detected_anchors == {
        "corp_seal": 1,
        "person_sign": 1,
        "corp_date": 1,
        "person_date": 1,
    }
    assert "公司名称" in ok_res.declared_variables


# ---------------------------------------------------------------------------
# 3. TC-02：不可变版本冻结、发布试渲染、停用拦截与真实 HTTP 静态路由测试
# ---------------------------------------------------------------------------


def test_tc02_immutable_versions_and_template_http_routes(monkeypatch, settings):
    monkeypatch.setattr(contract_docx_render, "_run_libreoffice_convert", _fake_pdf_converter)
    cache.clear()
    _, _, client = _setup_granular_user(
        settings, "tpl_admin", ["hr.view_contract_templates", "hr.manage_contract_templates"]
    )

    # 静态路由 /contract-templates/variables 不被 {int:template_id} 遮蔽
    vars_resp = client.get("/api/v1/hr/contract-templates/variables")
    assert vars_resp.status_code == 200
    vars_data = vars_resp.json()
    assert len(vars_data["items"]) >= 20
    assert any(d["name"] == "签署日期" for d in vars_data["deprecated_variables"])

    # 上传违规模板直接 422 拦截
    bad_upload = SimpleUploadedFile(
        "bad.docx",
        _valid_contract_docx("{{签署日期}} {{月新}}"),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    bad_resp = client.post(
        "/api/v1/hr/contract-templates",
        {"code": "bad_tpl", "name": "坏模板", "contract_type": "劳动合同", "file": bad_upload},
    )
    assert bad_resp.status_code == 422
    assert "请移除 {{签署日期}}" in bad_resp.json()["detail"]

    # 上传合法 v1
    v1_file = SimpleUploadedFile(
        "labor_v1.docx",
        _valid_contract_docx("版本一条款"),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    create_resp = client.post(
        "/api/v1/hr/contract-templates",
        {
            "code": "labor_ft_2026",
            "name": "全职劳动合同",
            "contract_type": "劳动合同",
            "enable_cross_page_seal": "true",
            "file": v1_file,
        },
    )
    assert create_resp.status_code == 200, create_resp.content
    tpl_data = create_resp.json()
    tpl_id = tpl_data["id"]
    v1_id = tpl_data["current_version_id"]
    assert tpl_data["status"] == "DRAFT"
    assert tpl_data["current_version_no"] == 1

    # 发布为 PUBLISHED（触发试渲染校验）
    pub_resp = client.patch(
        f"/api/v1/hr/contract-templates/{tpl_id}",
        data=json.dumps({"status": "PUBLISHED"}),
        content_type="application/json",
    )
    assert pub_resp.status_code == 200, pub_resp.content
    assert pub_resp.json()["status"] == "PUBLISHED"

    # 模拟员工 A 已签合同绑定 v1
    v1_obj = ContractTemplateVersion.objects.get(pk=v1_id)
    v1_sha_before = v1_obj.file_sha256
    contract_a = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version=v1_obj,
        details={"person_id": 1001},
    )

    # 上传 v2 并立即发布
    v2_file = SimpleUploadedFile(
        "labor_v2.docx",
        _valid_contract_docx("版本二修订条款"),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    v2_resp = client.post(
        f"/api/v1/hr/contract-templates/{tpl_id}/versions",
        {"change_note": "更新薪酬条款", "publish_immediately": "true", "file": v2_file},
    )
    assert v2_resp.status_code == 200, v2_resp.content
    v2_data = v2_resp.json()
    assert v2_data["current_version_no"] == 2
    assert len(v2_data["versions"]) == 2
    v2_id = v2_data["current_version_id"]
    assert v2_id != v1_id

    # 员工 A 仍锁定不可变 v1，且 v1 文件与快照完全未被修改
    contract_a.refresh_from_db()
    v1_obj.refresh_from_db()
    assert contract_a.template_version_id == v1_id
    assert v1_obj.file_sha256 == v1_sha_before

    # 修改已发布模板骑缝章配置 -> 自动冻结生成不可变 v3，不篡改 v2 快照
    patch_cfg = client.patch(
        f"/api/v1/hr/contract-templates/{tpl_id}",
        data=json.dumps({"enable_cross_page_seal": False, "change_note": "关闭骑缝章"}),
        content_type="application/json",
    )
    assert patch_cfg.status_code == 200, patch_cfg.content
    assert patch_cfg.json()["current_version_no"] == 3
    v2_obj = ContractTemplateVersion.objects.get(pk=v2_id)
    assert v2_obj.enable_cross_page_seal_snapshot is True

    # 下载 v1 Word 文件
    dl_resp = client.get(f"/api/v1/hr/contract-templates/{tpl_id}/versions/{v1_id}/download")
    assert dl_resp.status_code == 200
    assert b"".join(dl_resp.streaming_content).startswith(b"PK\x03\x04")

    # 预览 PDF + 二次命中缓存
    p1 = client.post(
        f"/api/v1/hr/contract-templates/{tpl_id}/versions/{v2_id}/preview-pdf",
        data=json.dumps({"field_overrides": {"员工姓名": "测试预览人"}}),
        content_type="application/json",
    )
    assert p1.status_code == 200
    assert p1["Content-Type"] == "application/pdf"
    assert p1["X-MMOS-Pdf-Pages"] == "1"
    assert p1["X-MMOS-Pdf-Cache-Hit"] == "0"
    assert p1.content.startswith(b"%PDF-")

    p2 = client.post(
        f"/api/v1/hr/contract-templates/{tpl_id}/versions/{v2_id}/preview-pdf",
        data=json.dumps({"field_overrides": {"员工姓名": "测试预览人"}}),
        content_type="application/json",
    )
    assert p2.status_code == 200
    assert p2["X-MMOS-Pdf-Cache-Hit"] == "1"

    # 已发布模板不可退回 DRAFT（422）
    revert_draft = client.patch(
        f"/api/v1/hr/contract-templates/{tpl_id}",
        data=json.dumps({"status": "DRAFT"}),
        content_type="application/json",
    )
    assert revert_draft.status_code == 422
    assert "不可退回草稿" in revert_draft.json()["detail"]

    # 未安装 LibreOffice 时返回明确 503，不抛未捕获 500
    cache.clear()
    monkeypatch.undo()
    monkeypatch.setattr(contract_docx_render, "_find_libreoffice_binary", lambda: None)
    p_missing = client.post(
        f"/api/v1/hr/contract-templates/{tpl_id}/versions/{v2_id}/preview-pdf",
        data=json.dumps({}),
        content_type="application/json",
    )
    assert p_missing.status_code == 503
    assert "LIBREOFFICE_UNAVAILABLE" in p_missing.json()["detail"]


# ---------------------------------------------------------------------------
# 4. TC-03：多维发送规则、409 冲突、宽规则遮蔽与 AUTO_DISPATCH 越权拦截
# ---------------------------------------------------------------------------


def test_tc03_dispatch_rules_priority_conflict_shadow_and_auto_dispatch_guard(
    monkeypatch, settings
):
    monkeypatch.setattr(contract_docx_render, "_run_libreoffice_convert", _fake_pdf_converter)
    comp_a, comp_b, parent_dept, child_dept, pos_pm, pos_eng = _setup_org_fixtures()
    _, _, client = _setup_granular_user(
        settings, "rule_admin", ["hr.view_contract_templates", "hr.manage_contract_templates"]
    )

    def _create_tpl(code: str, name: str, *, publish: bool = True) -> int:
        up = SimpleUploadedFile(
            f"{code}.docx",
            _valid_contract_docx(code),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        r = client.post(
            "/api/v1/hr/contract-templates",
            {"code": code, "name": name, "contract_type": "劳动合同", "file": up},
        )
        assert r.status_code == 200
        tid = r.json()["id"]
        if publish:
            pr = client.patch(
                f"/api/v1/hr/contract-templates/{tid}",
                data=json.dumps({"status": "PUBLISHED"}),
                content_type="application/json",
            )
            assert pr.status_code == 200
        return tid

    tpl_draft_id = _create_tpl("tpl_draft", "草稿模板", publish=False)
    tpl_pm_id = _create_tpl("tpl_pm", "经理劳动合同", publish=True)
    tpl_intern_id = _create_tpl("tpl_intern", "实习协议模板", publish=True)

    # 1. 未发布模板禁止启用规则
    r_draft = client.post(
        "/api/v1/hr/contract-dispatch-rules",
        data=json.dumps(
            {
                "name": "绑定草稿启用失败",
                "scene": "ONBOARDING",
                "template_id": tpl_draft_id,
                "priority": 10,
                "is_enabled": True,
            }
        ),
        content_type="application/json",
    )
    assert r_draft.status_code == 422

    # 2. 不限人群 / 留任 / 纯兼职 / 未区分实习生切 AUTO_DISPATCH 一律 422 拒绝
    for bad_payload in (
        {
            "name": "不限人群自动发禁止",
            "scene": "ONBOARDING",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": [],
            "template_id": tpl_intern_id,
        },
        {
            "name": "留任自动发禁止",
            "scene": "CONVERSION",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["FULL_TIME"],
            "template_id": tpl_pm_id,
        },
        {
            "name": "留任实习生自动发禁止",
            "scene": "CONVERSION",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["STUDENT_INTERN"],
            "template_id": tpl_intern_id,
        },
        {
            "name": "纯兼职自动发禁止",
            "scene": "ONBOARDING",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["PART_TIME_LABOR"],
            "template_id": tpl_intern_id,
        },
        {
            "name": "未区分实习生自动发禁止",
            "scene": "ONBOARDING",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["INTERN"],
            "template_id": tpl_intern_id,
        },
        {
            "name": "混入纯兼职自动发禁止",
            "scene": "RENEWAL",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["FULL_TIME", "PART_TIME_LABOR"],
            "template_id": tpl_pm_id,
        },
    ):
        resp = client.post(
            "/api/v1/hr/contract-dispatch-rules",
            data=json.dumps(bad_payload),
            content_type="application/json",
        )
        assert resp.status_code == 422, bad_payload

    # 全职（含经理）、在校实习生、往届实习生入职与续签允许 AUTO_DISPATCH
    for ok_payload in (
        {
            "name": "全职入职自动发",
            "scene": "ONBOARDING",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["FULL_TIME"],
            "template_id": tpl_pm_id,
            "priority": 40,
            "is_enabled": False,
        },
        {
            "name": "全职续签自动发",
            "scene": "RENEWAL",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["FULL_TIME"],
            "template_id": tpl_pm_id,
            "priority": 41,
            "is_enabled": False,
        },
        {
            "name": "往届实习生入职自动发",
            "scene": "ONBOARDING",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["FORMER_INTERN"],
            "template_id": tpl_intern_id,
            "priority": 42,
            "is_enabled": False,
        },
        {
            "name": "在校实习生入职自动发",
            "scene": "ONBOARDING",
            "trigger_mode": "AUTO_DISPATCH",
            "employment_types": ["STUDENT_INTERN"],
            "template_id": tpl_intern_id,
            "priority": 50,
            "is_enabled": True,
        },
    ):
        r_ok = client.post(
            "/api/v1/hr/contract-dispatch-rules",
            data=json.dumps(ok_payload),
            content_type="application/json",
        )
        assert r_ok.status_code == 200, (ok_payload, r_ok.content)

    # 3. 启用多维规则（含父部门匹配子部门 + 经理岗位 + 薪资闭区间）
    r_pm = client.post(
        "/api/v1/hr/contract-dispatch-rules",
        data=json.dumps(
            {
                "name": "沐晨-数据中心-项目经理规则",
                "scene": "ONBOARDING",
                "trigger_mode": "MANUAL_CONFIRM",
                "priority": 20,
                "is_enabled": True,
                "template_id": tpl_pm_id,
                "company_ids": [comp_a.pk],
                "employment_types": ["FULL_TIME"],
                "department_ids": [parent_dept.pk],
                "position_ids": [pos_pm.pk],
                "pay_unit": "MONTHLY",
                "salary_min": "8000",
                "salary_max": "20000",
            }
        ),
        content_type="application/json",
    )
    assert r_pm.status_code == 200, r_pm.content
    r_pm_id = r_pm.json()["id"]

    # 4. 同条件同优先级启用 -> 409 冲突拦截
    r_conflict = client.post(
        "/api/v1/hr/contract-dispatch-rules",
        data=json.dumps(
            {
                "name": "冲突规则",
                "scene": "ONBOARDING",
                "trigger_mode": "MANUAL_CONFIRM",
                "priority": 20,
                "is_enabled": True,
                "template_id": tpl_pm_id,
                "company_ids": [comp_a.pk],
                "employment_types": ["FULL_TIME"],
                "department_ids": [parent_dept.pk],
                "position_ids": [pos_pm.pk],
                "pay_unit": "MONTHLY",
                "salary_min": "8000.00",
                "salary_max": "20000.00",
            }
        ),
        content_type="application/json",
    )
    assert r_conflict.status_code == 409

    # 5. 停用被启用规则绑定的模板 -> 409 拦截
    disable_blocked = client.patch(
        f"/api/v1/hr/contract-templates/{tpl_pm_id}",
        data=json.dumps({"status": "DISABLED"}),
        content_type="application/json",
    )
    assert disable_blocked.status_code == 409

    # 6. 模拟匹配（子部门自动命中父部门条件，静态路由 /simulate 正常 200）
    sim_hit = client.post(
        "/api/v1/hr/contract-dispatch-rules/simulate",
        data=json.dumps(
            {
                "scene": "ONBOARDING",
                "company_id": comp_a.pk,
                "employment_type": "FULL_TIME",
                "department_id": child_dept.pk,
                "position_id": pos_pm.pk,
                "pay_unit": "MONTHLY",
                "salary_amount": "8000",
            }
        ),
        content_type="application/json",
    )
    assert sim_hit.status_code == 200, sim_hit.content
    sim_data = sim_hit.json()
    assert sim_data["matched"] is True
    assert sim_data["matched_rule_id"] == r_pm_id
    assert sim_data["locked_template_id"] == tpl_pm_id
    assert sim_data["locked_template_version_no"] == 1

    # 兼容历史中文用工类型（"在校实习生" 命中 STUDENT_INTERN 规则，"全职" 命中 FULL_TIME 规则）
    sim_cn_intern = client.post(
        "/api/v1/hr/contract-dispatch-rules/simulate",
        data=json.dumps({"scene": "ONBOARDING", "employment_type": "在校实习生"}),
        content_type="application/json",
    )
    assert sim_cn_intern.status_code == 200
    assert sim_cn_intern.json()["matched"] is True
    assert sim_cn_intern.json()["locked_template_id"] == tpl_intern_id

    # 未命中（公司 B）-> UNMATCHED
    sim_miss = client.post(
        "/api/v1/hr/contract-dispatch-rules/simulate",
        data=json.dumps(
            {
                "scene": "ONBOARDING",
                "company_id": comp_b.pk,
                "employment_type": "FULL_TIME",
                "department_id": child_dept.pk,
                "position_id": pos_eng.pk,
                "pay_unit": "MONTHLY",
                "salary_amount": "5000",
            }
        ),
        content_type="application/json",
    )
    assert sim_miss.status_code == 200
    assert sim_miss.json()["status"] == "UNMATCHED"
    assert sim_miss.json()["matched"] is False

    # 7. 新增更高优先级（priority=5）的宽规则遮蔽 r_pm（priority=20） -> 触发 shadow_warnings
    r_broad = client.post(
        "/api/v1/hr/contract-dispatch-rules",
        data=json.dumps(
            {
                "name": "全职宽规则",
                "scene": "ONBOARDING",
                "priority": 5,
                "is_enabled": True,
                "template_id": tpl_pm_id,
                "employment_types": ["FULL_TIME"],
            }
        ),
        content_type="application/json",
    )
    assert r_broad.status_code == 200
    rules_list = client.get("/api/v1/hr/contract-dispatch-rules", {"scene": "ONBOARDING"}).json()
    assert any(w["shadowed_rule_id"] == r_pm_id for w in rules_list["shadow_warnings"])

    # 停用规则后即可停用模板
    for rid in (r_pm_id, r_broad.json()["id"]):
        t_resp = client.post(
            f"/api/v1/hr/contract-dispatch-rules/{rid}/toggle",
            data=json.dumps({"is_enabled": False}),
            content_type="application/json",
        )
        assert t_resp.status_code == 200
    disable_ok = client.patch(
        f"/api/v1/hr/contract-templates/{tpl_pm_id}",
        data=json.dumps({"status": "DISABLED"}),
        content_type="application/json",
    )
    assert disable_ok.status_code == 200
    assert disable_ok.json()["status"] == "DISABLED"


# ---------------------------------------------------------------------------
# 5. 签约主体电子签配置 CRUD、法大大 get_keyword_positions 与连通性校验
# ---------------------------------------------------------------------------


def test_signing_entity_crud_verify_and_fadada_keyword_positions(monkeypatch, settings):
    comp_a, *_ = _setup_org_fixtures()
    _, _, client = _setup_granular_user(
        settings, "entity_admin", ["hr.view_contract_templates", "hr.manage_contract_templates"]
    )

    # FadadaClient.get_keyword_positions 增量方法验证
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path.endswith("/service/get-access-token"):
            return httpx.Response(200, json={"code": "100000", "data": {"accessToken": "tok-1"}})
        if request.url.path.endswith("/file/get-keyword-positions"):
            return httpx.Response(
                200,
                json={"code": "100000", "data": [{"keyword": "甲方（公章）：", "positions": []}]},
            )
        if request.url.path.endswith("/sign-template/get-list"):
            return httpx.Response(200, json={"code": "100000", "data": {"totalCount": 3}})
        return httpx.Response(404)

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    FadadaClient.clear_token_cache()
    fadada = FadadaClient(
        service_url="https://uat-api.fadada.com/api/v5",
        app_id="app123",
        app_secret="sec456",
        http=mock_http,
    )
    tok = fadada.get_access_token()
    kw_res = fadada.get_keyword_positions(tok, {"fileId": "f1", "keywords": ["甲方（公章）："]})
    assert isinstance(kw_res, dict) and isinstance(kw_res.get("items"), list)
    assert any(p.endswith("/file/get-keyword-positions") for p in seen_paths)

    # 新增签约主体配置
    c_resp = client.post(
        "/api/v1/hr/contract-signing-entities",
        data=json.dumps(
            {
                "company_id": comp_a.pk,
                "fadada_corp_open_id": "corp-open-001",
                "default_seal_id": "seal-001",
                "legal_representative": "张明",
                "registered_address": "重庆市渝北区示例路 88 号",
                "silent_sign_enabled": True,
                "is_enabled": True,
            }
        ),
        content_type="application/json",
    )
    assert c_resp.status_code == 200, c_resp.content
    cfg_id = c_resp.json()["id"]
    assert c_resp.json()["dispatch_ready"] is True

    # 重复配置同一公司 -> 409
    dup = client.post(
        "/api/v1/hr/contract-signing-entities",
        data=json.dumps(
            {
                "company_id": comp_a.pk,
                "fadada_corp_open_id": "corp-open-002",
                "default_seal_id": "seal-002",
            }
        ),
        content_type="application/json",
    )
    assert dup.status_code == 409

    # 更新主体配置
    u_resp = client.patch(
        f"/api/v1/hr/contract-signing-entities/{cfg_id}",
        data=json.dumps({"cross_page_seal_id": "cross-seal-999"}),
        content_type="application/json",
    )
    assert u_resp.status_code == 200
    assert u_resp.json()["cross_page_seal_id"] == "cross-seal-999"

    # 一键连通性校验（注入 mock FadadaClient）
    from modules.integration.use_cases import fadada_chain_check

    monkeypatch.setattr(fadada_chain_check, "_client", lambda: fadada)
    monkeypatch.setattr(fadada_chain_check.settings, "FADADA_APP_ID", "app123", raising=False)
    monkeypatch.setattr(fadada_chain_check.settings, "FADADA_APP_SECRET", "sec456", raising=False)
    v_resp = client.post(f"/api/v1/hr/contract-signing-entities/{cfg_id}/verify")
    assert v_resp.status_code == 200, v_resp.content
    v_data = v_resp.json()
    assert v_data["ok"] is True
    assert v_data["entity"]["last_verified_at"] is not None
    assert ContractSigningEntityConfig.objects.get(pk=cfg_id).last_verify_result["ok"] is True


# ---------------------------------------------------------------------------
# 6. 权限隔离红线测试（配置管理员不能越权读员工敏感数据/合同列表，只读不能写）
# ---------------------------------------------------------------------------


def test_config_admin_permission_isolation_and_readonly_guard(monkeypatch, settings):
    monkeypatch.setattr(contract_docx_render, "_run_libreoffice_convert", _fake_pdf_converter)
    comp_a, *_ = _setup_org_fixtures()
    target_person = Person.objects.create(
        employee_no="MCE000888",
        name="受保护员工",
        company=comp_a,
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
    )

    # 1) 配置管理员（仅有 view + manage 合同模板权限，无人员/历史合同权限）
    _, _, cfg_client = _setup_granular_user(
        settings, "cfg_only", ["hr.view_contract_templates", "hr.manage_contract_templates"]
    )
    caps = cfg_client.get("/api/v1/annotation-projects/capabilities").json()["operations"]
    assert caps["hr.view_contract_templates"] is True
    assert caps["hr.manage_contract_templates"] is True
    assert caps.get("hr.view_employmentcontract") is False
    assert caps.get("hr.view_onboarding_cases") is False
    assert caps.get("hr.view_people") is False

    # 创建模板用于测试 preview-pdf
    up = SimpleUploadedFile(
        "iso.docx",
        _valid_contract_docx(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    cr = cfg_client.post(
        "/api/v1/hr/contract-templates",
        {"code": "iso_tpl", "name": "隔离测试模板", "contract_type": "劳动合同", "file": up},
    )
    assert cr.status_code == 200
    tid = cr.json()["id"]
    vid = cr.json()["current_version_id"]

    # 配置管理员尝试借 /simulate 传入 person_id 窥探员工资料 -> 403 拒绝！
    sim_probe = cfg_client.post(
        "/api/v1/hr/contract-dispatch-rules/simulate",
        data=json.dumps({"scene": "ONBOARDING", "person_id": target_person.pk}),
        content_type="application/json",
    )
    assert sim_probe.status_code == 403

    # 配置管理员尝试借 /preview-pdf 传入 person_id 窥探员工资料 -> 403 拒绝！
    preview_probe = cfg_client.post(
        f"/api/v1/hr/contract-templates/{tid}/versions/{vid}/preview-pdf",
        data=json.dumps({"person_id": target_person.pk}),
        content_type="application/json",
    )
    assert preview_probe.status_code == 403

    # 配置管理员访问历史合同列表 -> 403 拒绝！
    assert cfg_client.get("/api/v1/hr/historical-contracts").status_code == 403

    # 2) 只读配置查看员（仅有 hr.view_contract_templates）
    _, _, ro_client = _setup_granular_user(settings, "cfg_ro", ["hr.view_contract_templates"])
    assert ro_client.get("/api/v1/hr/contract-templates").status_code == 200
    assert ro_client.get("/api/v1/hr/contract-dispatch-rules").status_code == 200
    assert ro_client.get("/api/v1/hr/contract-signing-entities").status_code == 200
    assert (
        ro_client.post(
            "/api/v1/hr/contract-dispatch-rules/simulate",
            data=json.dumps({"scene": "ONBOARDING", "employment_type": "FULL_TIME"}),
            content_type="application/json",
        ).status_code
        == 200
    )
    # 全部写操作均返回 403
    assert (
        ro_client.patch(
            f"/api/v1/hr/contract-templates/{tid}",
            data=json.dumps({"name": "越权改名"}),
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        ro_client.post(
            "/api/v1/hr/contract-signing-entities",
            data=json.dumps(
                {
                    "company_id": comp_a.pk,
                    "fadada_corp_open_id": "x",
                    "default_seal_id": "y",
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )

    # 3) LEGACY 模式下 hr.manage_people 不会自动赋予模板配置权限（隔离验证）
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    legacy_hr = User.objects.create_user(username="legacy_hr_only", password="pw", is_active=True)
    LoginGrant.objects.create(
        user=legacy_hr,
        tenant_key="test-tenant",
        employee_no="EMP-LEGACY-HR",
        display_name="Legacy HR",
    )
    legacy_identity = FeishuIdentity.objects.create(
        user=legacy_hr,
        app_id="contract-218-test",
        tenant_key="test-tenant",
        employee_no="EMP-LEGACY-HR",
        open_id="open-legacy-hr",
    )
    perm_manage_people = Permission.objects.get(
        content_type__app_label="hr", codename="manage_people"
    )
    legacy_hr.user_permissions.add(perm_manage_people)
    legacy_client = _login_client(legacy_hr, legacy_identity)
    assert legacy_client.get("/api/v1/hr/contract-templates").status_code == 403


def test_create_contract_template_auto_generates_code_when_blank(settings, tmp_path):
    settings.STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(tmp_path)},
        },
        "staticfiles": settings.STORAGES["staticfiles"],
    }
    _, _, cfg_client = _setup_granular_user(
        settings, "auto_code_mgr", ["hr.view_contract_templates", "hr.manage_contract_templates"]
    )
    up_ok = SimpleUploadedFile(
        "auto.docx",
        _valid_contract_docx(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    resp = cfg_client.post(
        "/api/v1/hr/contract-templates",
        {"name": "自动编号劳动合同", "contract_type": "劳动合同", "file": up_ok},
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["code"].startswith("tpl_")

    # Invalid non-empty code still rejected with 422
    up_bad = SimpleUploadedFile(
        "bad.docx",
        _valid_contract_docx(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    bad_resp = cfg_client.post(
        "/api/v1/hr/contract-templates",
        {"code": "x", "name": "非法编码模板", "contract_type": "劳动合同", "file": up_bad},
    )
    assert bad_resp.status_code == 422
