"""MMOS 2.18.0 第二波审计修复（P1-2 / P1-3 / P1-5 / P2-4）后端集成与权限回归测试。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from tests.test_contract_218_loop_d import (
    _make_docx,
    _make_minimal_pdf,
    _setup_world,
    _upload,
)

from modules.annotation.models import Customer, Project
from modules.hr import services as hr_services
from modules.hr.models import (
    CertificateApplication,
    CertificateBaseplate,
    CertificateDeliveryAttempt,
    CertificateDispatchBatch,
    CertificateRecord,
    CertificateTemplate,
    ContractDispatchBatch,
    ContractDispatchBatchItem,
    ContractSigningEntityConfig,
    ContractTemplate,
    ContractTemplateVersion,
    EmploymentAssignment,
    EmploymentContract,
    InternRetentionContractDraft,
    PartTimeContractExceptionRequest,
    Person,
    Resignation,
)
from modules.hr.use_cases.contract_batch_dispatch import process_contract_dispatch_item
from modules.iam.models import FeishuIdentity
from modules.integration import services as integration_services
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db
User = get_user_model()


def _login(client, user, *, identity=None):
    ident = identity or FeishuIdentity.objects.get(user=user)
    client.force_login(user)
    sess = client.session
    sess["iam_identity_id"] = ident.pk
    sess["iam_auth_version"] = user.auth_version
    sess.save()
    return client


def _make_contract_template_version(user) -> ContractTemplateVersion:
    tpl = ContractTemplate.objects.create(
        code=f"tpl_w2_{user.pk}",
        name="标准劳动合同模板",
        contract_type="劳动合同",
        status=ContractTemplate.Status.PUBLISHED,
        created_by=user,
        updated_by=user,
    )
    ver = ContractTemplateVersion.objects.create(
        template=tpl,
        version_no=1,
        source_file_path="hr/contract-templates/test/v1.docx",
        file_name="v1.docx",
        file_sha256="a" * 64,
        declared_variables=["员工姓名"],
        field_mappings=[],
        created_by=user,
    )
    tpl.current_version = ver
    tpl.save(update_fields=["current_version"])
    return ver


def test_wave2_p1_2_resignation_needs_review_can_reverify_and_retrigger(
    monkeypatch, tmp_path, settings, client
):
    """P1-2：离职证明 NEEDS_REVIEW 后，补齐模板/底板可通过 reverify 或重新触发解除死锁。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr_user = w["hr_admin"]
    emp = w["emp1"]
    co_a = w["comp_a"]

    # 离职双前置条件满足：离职审批 APPLIED + 离职确认单已双签
    resign = Resignation.objects.create(
        person=emp,
        last_working_date=date(2026, 12, 20),
        status="APPLIED",
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": emp.pk,
            "contract_category": "RESIGNATION_CONFIRMATION",
            "contract_type": "离职确认单",
            "company_id": co_a.pk,
            "state": "signed",
            "signing_status": "signed",
            "signed_at": "2026-12-20",
            "resignation_id": resign.pk,
        },
    )

    # 此时尚未上传底板和离职证明模板 -> 触发落 NEEDS_REVIEW（带 resignation_dedup_key）
    first = hr_services.evaluate_resignation_certificate_readiness(
        emp.pk, resignation_id=resign.pk, actor=hr_user, sync_deliver=False
    )
    assert first["triggered"] is True
    assert first["status"] == CertificateRecord.Status.NEEDS_REVIEW
    rec_id = first["record_id"]
    assert rec_id is not None

    # 详情中 can_reverify 必须为 True
    detail = hr_services.get_certificate_record_detail(hr_user, rec_id)
    assert detail["can_reverify"] is True
    assert detail["status"] == CertificateRecord.Status.NEEDS_REVIEW

    # 补齐模板与底板前直接调用 HTTP reverify -> 仍保持 NEEDS_REVIEW，且不报错崩溃
    _login(client, hr_user, identity=w["hr_admin_identity"])
    r_still = client.post(f"/api/v1/hr/certificate-records/{rec_id}/reverify")
    assert r_still.status_code == 200, r_still.content
    assert r_still.json()["status"] == CertificateRecord.Status.NEEDS_REVIEW
    assert "模板" in r_still.json()["skip_or_block_reason"]

    # 现在补齐同公司底板 + 已发布离职证明模板
    bp = hr_services.create_certificate_baseplate(
        hr_user,
        company_id=co_a.pk,
        code="bp_w2_resign",
        name="A公司公章底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr_user,
        company_id=co_a.pk,
        code="cert_w2_resign",
        name="A公司离职证明模板",
        certificate_type="全职离职证明",
        uploaded_file=_upload("resign.docx", _make_docx("兹证明{{员工姓名}}离职。")),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(
        hr_user,
        tpl["template"]["id"],
        {"status": CertificateTemplate.Status.PUBLISHED, "baseplate_id": bp["id"]},
    )

    # 1) 重新调用离职触发评估：不再被 resignation_dedup_key 永久拦死，而是就地更新为 QUEUED！
    enqueued: list[int] = []
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda ids: enqueued.extend(ids),
    )
    second = hr_services.evaluate_resignation_certificate_readiness(
        emp.pk, resignation_id=resign.pk, actor=hr_user, sync_deliver=False
    )
    assert second["deduplicated"] is False
    assert second["record_id"] == rec_id
    assert second["status"] == CertificateRecord.Status.QUEUED
    assert CertificateRecord.objects.filter(person=emp).count() == 1

    # 2) 已进入 QUEUED 后再重复触发 -> 严格幂等去重，不再重复发送！
    third = hr_services.evaluate_resignation_certificate_readiness(
        emp.pk, resignation_id=resign.pk, actor=hr_user, sync_deliver=False
    )
    assert third["deduplicated"] is True
    assert third["record_id"] == rec_id

    # 3) 将记录复位为 NEEDS_REVIEW 并验证 HTTP POST /reverify 能成功放行至 QUEUED
    CertificateRecord.objects.filter(pk=rec_id).update(
        status=CertificateRecord.Status.NEEDS_REVIEW,
        skip_or_block_reason="历史原因",
    )
    r_ok = client.post(f"/api/v1/hr/certificate-records/{rec_id}/reverify")
    assert r_ok.status_code == 200, r_ok.content
    assert r_ok.json()["status"] == CertificateRecord.Status.QUEUED
    assert r_ok.json()["skip_or_block_reason"] == ""
    assert r_ok.json()["can_reverify"] is False

    # 4) SENT / RESULT_PENDING 记录严禁 reverify（返回 409）
    CertificateRecord.objects.filter(pk=rec_id).update(
        status=CertificateRecord.Status.RESULT_PENDING
    )
    r_blocked = client.post(f"/api/v1/hr/certificate-records/{rec_id}/reverify")
    assert r_blocked.status_code == 409

    # 5) 存在 SENT 尝试时，即使记录异常处于 NEEDS_REVIEW 也必须拦截 409
    CertificateRecord.objects.filter(pk=rec_id).update(status=CertificateRecord.Status.NEEDS_REVIEW)
    CertificateDeliveryAttempt.objects.create(
        record_id=rec_id,
        attempt_no=1,
        recipient_person_id=emp.pk,
        verified_feishu_app_id="cli_hr_test",
        verified_receive_id_type="open_id",
        verified_receive_id="ou_1",
        verified_receive_id_masked="ou_***1",
        pdf_sha256="b" * 64,
        delivery_key="dk-w2-sent",
        status=CertificateDeliveryAttempt.Status.SENT,
    )
    r_sent_att = client.post(f"/api/v1/hr/certificate-records/{rec_id}/reverify")
    assert r_sent_att.status_code == 409


def test_wave2_p1_5_batch_item_retry_and_source_rollback(monkeypatch, tmp_path, settings, client):
    """P1-5：批量发单失败明细支持受控单条重试，以及实习留任草稿/兼职例外安全回退解卡死。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    settings.CONTRACT_SIGNING_MODE = "hybrid"
    hr_user = w["hr_admin"]
    emp = w["emp1"]
    co_a = w["comp_a"]
    ver = _make_contract_template_version(hr_user)
    _login(client, hr_user, identity=w["hr_admin_identity"])

    # 创建实习留任草稿（已转批量发单）
    retention_draft = InternRetentionContractDraft.objects.create(
        person=emp,
        approval_instance_key="APPROVAL-W2-RET-1",
        target_company=co_a,
        attendance_source=InternRetentionContractDraft.AttendanceSource.MANUAL_IMPORT,
        verified_effective_days=Decimal("65.25"),
        confirmed_probation_months="/",
        confirmed_regular_salary=Decimal("8000.00"),
        agreed_start_date=date(2027, 1, 1),
        status=InternRetentionContractDraft.Status.DISPATCHED,
        created_by=hr_user,
        updated_by=hr_user,
    )

    # 创建兼职例外审批（已转批量发单）
    cust = Customer.objects.create(customer_code="CUST-W2", customer_name="测试客户")
    proj = Project.objects.create(
        project_code="PRJ-W2-PT",
        project_name="波次二兼职项目",
        customer=cust,
        pm=emp,
    )
    pt_req = PartTimeContractExceptionRequest.objects.create(
        project=proj,
        signer_name="王兼职",
        signer_identifier="ext_w2_pt",
        company=co_a,
        pay_unit=PartTimeContractExceptionRequest.PayUnit.DAILY,
        salary_amount=Decimal("200.00"),
        reason="项目临时补充",
        status=PartTimeContractExceptionRequest.Status.DISPATCHED,
        submitted_by=hr_user,
        reviewed_by=hr_user,
    )

    batch = ContractDispatchBatch.objects.create(
        idempotency_key="batch-w2-retry-rollback",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
        default_template=ver.template,
        total_count=2,
        failed_count=2,
        created_by=hr_user,
    )

    c_ret = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "person_id": emp.pk,
            "company_id": co_a.pk,
            "contract_type": "劳动合同",
            "state": "failed",
            "error_code": "FADADA_BAD_REQ",
            "intern_retention_draft_id": retention_draft.pk,
        },
    )
    retention_draft.dispatch_batch = batch
    retention_draft.dispatched_contract = c_ret
    retention_draft.save(update_fields=["dispatch_batch", "dispatched_contract"])

    item_ret = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=emp,
        company=co_a,
        template_version=ver,
        contract=c_ret,
        scene="CONVERSION",
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
        error_code="FADADA_BAD_REQ",
        error_message="法大大返回参数错误",
    )

    c_pt = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "company_id": co_a.pk,
            "contract_type": "兼职劳务协议",
            "state": "failed",
            "error_code": "FADADA_BAD_REQ",
            "part_time_exception_request_id": pt_req.pk,
        },
    )
    pt_req.dispatched_contract = c_pt
    pt_req.save(update_fields=["dispatched_contract"])

    item_pt = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=None,
        part_time_exception_request=pt_req,
        company=co_a,
        template_version=ver,
        contract=c_pt,
        scene="ONBOARDING",
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
        error_code="FADADA_BAD_REQ",
        error_message="法大大返回参数错误",
        resolved_fields={"员工姓名": "王兼职"},
    )

    # 详情接口必须正确下发 can_retry 与 can_rollback_source
    r_detail = client.get(f"/api/v1/hr/contract-batches/{batch.pk}")
    assert r_detail.status_code == 200
    items_by_id = {it["id"]: it for it in r_detail.json()["items"]}
    assert items_by_id[item_ret.pk]["can_retry"] is True
    assert items_by_id[item_ret.pk]["can_rollback_source"] is True
    assert items_by_id[item_pt.pk]["can_retry"] is True
    assert items_by_id[item_pt.pk]["can_rollback_source"] is True

    # 1) 单条重试失败项（不调外部 HTTP，仅复位 QUEUED 并登记 on_commit）
    enqueued: list[int] = []
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch._enqueue_dispatch_items",
        lambda ids: enqueued.extend(ids),
    )
    r_retry = client.post(f"/api/v1/hr/contract-batches/{batch.pk}/items/{item_ret.pk}/retry")
    assert r_retry.status_code == 200, r_retry.content
    item_ret.refresh_from_db()
    c_ret.refresh_from_db()
    assert item_ret.item_status == ContractDispatchBatchItem.ItemStatus.QUEUED
    assert c_ret.details["state"] == "launch_pending"

    # 2) 已建法大大 task_id 的记录严禁直接重试（返回 409）
    c_ret.details["task_id"] = "fdd_task_existing"
    c_ret.details["state"] = "failed"
    c_ret.save(update_fields=["details"])
    item_ret.item_status = ContractDispatchBatchItem.ItemStatus.FAILED
    item_ret.save(update_fields=["item_status"])
    r_retry_blocked = client.post(
        f"/api/v1/hr/contract-batches/{batch.pk}/items/{item_ret.pk}/retry"
    )
    assert r_retry_blocked.status_code == 409

    # 3) 清除 task_id 后回退实习留任草稿 -> 恢复 READY，合同作废，明细转 SKIPPED
    c_ret.details.pop("task_id")
    c_ret.save(update_fields=["details"])
    r_rb_ret = client.post(
        f"/api/v1/hr/contract-batches/{batch.pk}/items/{item_ret.pk}/rollback-source"
    )
    assert r_rb_ret.status_code == 200, r_rb_ret.content
    retention_draft.refresh_from_db()
    c_ret.refresh_from_db()
    item_ret.refresh_from_db()
    assert retention_draft.status == InternRetentionContractDraft.Status.READY
    assert retention_draft.dispatched_contract_id is None
    assert retention_draft.dispatch_batch_id is None
    assert c_ret.status == "INACTIVE"
    assert item_ret.item_status == ContractDispatchBatchItem.ItemStatus.SKIPPED

    # 4) 回退兼职例外审批 -> 恢复 APPROVED
    r_rb_pt = client.post(
        f"/api/v1/hr/contract-batches/{batch.pk}/items/{item_pt.pk}/rollback-source"
    )
    assert r_rb_pt.status_code == 200, r_rb_pt.content
    pt_req.refresh_from_db()
    assert pt_req.status == PartTimeContractExceptionRequest.Status.APPROVED
    assert pt_req.dispatched_contract_id is None


def test_wave2_p2_4_baseplate_company_options_exclude_inactive(monkeypatch, tmp_path, settings):
    """P2-4：预盖章底板与证明模板的公司主体下拉严禁包含已停用公司。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr_user = w["hr_admin"]
    co_a = w["comp_a"]

    inactive_co = Organization.objects.create(
        organization_code="CO-INACTIVE-W2",
        organization_name="已停用旧主体有限公司",
        organization_type="COMPANY",
        status="INACTIVE",
    )

    bp_list = hr_services.list_certificate_baseplates(hr_user)
    co_ids = {c["id"] for c in bp_list["company_options"]}
    assert co_a.pk in co_ids
    assert inactive_co.pk not in co_ids


def test_wave2_p1_3_person_contracts_selector_and_department_scope(settings, client):
    """P1-3：按人查询有效合同下拉选项（HTTP + 部门级 HR 跨部门 403 严格隔离）。"""

    activate_granular_permissions()
    dept_hr, dept_hr_person = create_ready_actor(settings, suffix="w2-dhr")
    company = attach_company_fixture(dept_hr_person)
    dept_a = dept_hr_person.organization
    dept_b = Organization.objects.create(
        organization_code="dep-w2-other",
        organization_name="其他测试部门",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
    )

    emp_same = Person.objects.create(
        employee_no="MCE-W2-SAME",
        name="本部门员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=dept_a,
        position=dept_hr_person.position,
    )
    EmploymentAssignment.objects.create(
        person=emp_same,
        company=company,
        organization=dept_a,
        position=dept_hr_person.position,
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )
    emp_other = Person.objects.create(
        employee_no="MCE-W2-OTHER",
        name="跨部门员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=dept_b,
        position=dept_hr_person.position,
    )
    EmploymentAssignment.objects.create(
        person=emp_other,
        company=company,
        organization=dept_b,
        position=dept_hr_person.position,
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )

    c1 = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": emp_same.pk,
            "company_id": company.pk,
            "contract_type": "全职劳动合同",
            "contract_category": "MAIN",
            "starts_on": "2026-01-01",
            "ends_on": "2029-01-01",
            "state": "archived",
        },
    )

    grant_operation(dept_hr_person, "hr.dispatch_contracts", scope="all")
    grant_operation(dept_hr_person, "hr.view_people", scope="department")

    # 1) HTTP 查询本部门员工合同 -> 200 并返回完整中文标签
    _login(client, dept_hr)
    r_ok = client.get(f"/api/v1/hr/contract-scenarios/people/{emp_same.pk}/contracts")
    assert r_ok.status_code == 200, r_ok.content
    data = r_ok.json()
    assert data["person_id"] == emp_same.pk
    matched = [row for row in data["items"] if row["id"] == c1.pk]
    assert len(matched) == 1
    assert "全职劳动合同" in matched[0]["label"]
    assert "已归档" in matched[0]["label"]

    # 2) HTTP 与 Service 跨部门查询其他部门员工合同 -> 严格 403
    r_denied = client.get(f"/api/v1/hr/contract-scenarios/people/{emp_other.pk}/contracts")
    assert r_denied.status_code == 403
    with pytest.raises((PermissionDenied, HttpError)):
        hr_services.list_person_contracts_for_scenarios(dept_hr, emp_other.pk)


def test_wave2_p0_1_retry_clears_launch_attempted_at_and_succeeds_in_stage_b(
    monkeypatch, tmp_path, settings, client
):
    """P0-1：Stage B 明确失败写入 launch_attempted_at 后，重试须清空该标记并真实调起法大大成功。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    settings.CONTRACT_SIGNING_MODE = "hybrid"
    hr_user = w["hr_admin"]
    emp = w["emp1"]
    co_a = w["comp_a"]
    _login(client, hr_user, identity=w["hr_admin_identity"])

    entity_cfg = ContractSigningEntityConfig.objects.create(
        company=co_a,
        fadada_corp_open_id="corp_open_w2_a",
        default_seal_id="seal_w2_a",
        legal_representative="法人甲",
        registered_address="重庆市渝北区示例路1号",
        contact_phone="023-60000001",
        is_enabled=True,
        silent_sign_enabled=True,
        created_by=hr_user,
        updated_by=hr_user,
    )

    docx_path = default_storage.save(
        "hr/contract-templates/w2-p0/v1.docx",
        ContentFile(_make_docx("劳动合同：{{员工姓名}}")),
    )
    tpl = ContractTemplate.objects.create(
        code="tpl_w2_p0_stage_b",
        name="StageB重试验证模板",
        contract_type="劳动合同",
        status=ContractTemplate.Status.PUBLISHED,
        created_by=hr_user,
        updated_by=hr_user,
    )
    ver = ContractTemplateVersion.objects.create(
        template=tpl,
        version_no=1,
        source_file_path=docx_path,
        file_name="v1.docx",
        file_sha256="c" * 64,
        declared_variables=["员工姓名"],
        field_mappings=[],
        created_by=hr_user,
    )
    tpl.current_version = ver
    tpl.save(update_fields=["current_version"])

    batch = ContractDispatchBatch.objects.create(
        idempotency_key="batch-w2-p0-stage-b",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
        default_template=tpl,
        total_count=1,
        queued_count=1,
        created_by=hr_user,
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "person_id": emp.pk,
            "company_id": co_a.pk,
            "contract_type": "劳动合同",
            "state": "launch_pending",
        },
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=emp,
        company=co_a,
        signing_entity_config_id=entity_cfg.pk,
        template_version=ver,
        contract=contract,
        scene="ONBOARDING",
        item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
        resolved_fields={"员工姓名": emp.name, "手机号": "13800138000"},
    )

    def _fake_upload_and_query(*, pdf_bytes, file_name, keywords, client=None):
        return {
            "file_id": "fdd_file_w2_1",
            "positions": {kw: [{"pageNo": 1, "x": 100, "y": 200}] for kw in keywords},
        }

    create_calls = {"count": 0}

    def _fake_create_sign_task(payload, client=None):
        create_calls["count"] += 1
        if create_calls["count"] == 1:
            raise integration_services.FadadaWordPdfError(
                code="FADADA_BAD_PARAM",
                message="法大大参数临时拒绝",
                retryable=False,
                outcome_unknown=False,
            )
        return {"sign_task_id": "fdd_task_retry_ok", "raw_status": "launched"}

    monkeypatch.setattr(
        integration_services, "fadada_upload_and_query_keywords", _fake_upload_and_query
    )
    monkeypatch.setattr(
        integration_services, "fadada_create_word_pdf_sign_task", _fake_create_sign_task
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_batch_dispatch._enqueue_dispatch_items",
        lambda ids: None,
    )

    # 1) 首次 Stage B 明确失败（会写入 launch_attempted_at 与 launch_reference）
    res1 = process_contract_dispatch_item(
        item.pk,
        converter=lambda _docx, **_kw: _make_minimal_pdf(1),
    )
    assert res1["status"] == "failed"
    assert create_calls["count"] == 1
    contract.refresh_from_db()
    item.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.FAILED
    assert contract.details.get("launch_attempted_at")
    assert contract.details.get("launch_reference")

    # 2) 调用受控单条重试：必须清空 launch_attempted_at / launch_reference / fadada_file_id
    r_retry = client.post(f"/api/v1/hr/contract-batches/{batch.pk}/items/{item.pk}/retry")
    assert r_retry.status_code == 200, r_retry.content
    contract.refresh_from_db()
    item.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.QUEUED
    assert contract.details["state"] == "launch_pending"
    assert "launch_attempted_at" not in contract.details
    assert "launch_reference" not in contract.details
    assert "fadada_file_id" not in contract.details

    # 3) 再次执行 process_contract_dispatch_item：必须真实发起第 2 次法大大调用并成功
    res2 = process_contract_dispatch_item(
        item.pk,
        converter=lambda _docx, **_kw: _make_minimal_pdf(1),
    )
    assert res2["status"] == "sent", res2
    assert create_calls["count"] == 2
    contract.refresh_from_db()
    item.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA
    assert contract.details["task_id"] == "fdd_task_retry_ok"
    assert contract.details["state"] == "launched"


def test_wave2_p1_1_retry_blocks_when_in_flight_or_signed_duplicate_exists(
    monkeypatch, tmp_path, settings, client
):
    """P1-1：同人同合同类型已存在另一条在途或已签合同时，失败明细重试必须被 409 拦截。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    settings.CONTRACT_SIGNING_MODE = "hybrid"
    hr_user = w["hr_admin"]
    emp = w["emp1"]
    co_a = w["comp_a"]
    ver = _make_contract_template_version(hr_user)
    _login(client, hr_user, identity=w["hr_admin_identity"])

    batch = ContractDispatchBatch.objects.create(
        idempotency_key="batch-w2-p1-1-dup",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
        default_template=ver.template,
        total_count=1,
        failed_count=1,
        created_by=hr_user,
    )
    c_failed = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "person_id": emp.pk,
            "company_id": co_a.pk,
            "contract_type": "劳动合同",
            "state": "failed",
            "error_code": "FADADA_BAD_REQ",
        },
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=emp,
        company=co_a,
        template_version=ver,
        contract=c_failed,
        scene="ONBOARDING",
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
        error_code="FADADA_BAD_REQ",
    )

    # 另建一条同人同类型在途合同
    EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "person_id": emp.pk,
            "company_id": co_a.pk,
            "contract_type": "劳动合同",
            "state": "launched",
            "task_id": "fdd_other_inflight",
        },
    )

    r_dup = client.post(f"/api/v1/hr/contract-batches/{batch.pk}/items/{item.pk}/retry")
    assert r_dup.status_code == 409


def test_wave2_p1_2_p2_1_retry_and_rollback_security_and_state_guards(
    monkeypatch, settings, client
):
    """P1-2 & P2-1：跨部门 403、跨批次 IDOR 404、外部人员非发起人 403、终态/冲突 409。"""

    settings.CONTRACT_SIGNING_MODE = "hybrid"
    activate_granular_permissions()

    dept_hr, dept_hr_person = create_ready_actor(settings, suffix="w2-sec-hr")
    other_hr, other_hr_person = create_ready_actor(settings, suffix="w2-sec-other")
    company = attach_company_fixture(dept_hr_person)
    dept_a = dept_hr_person.organization
    dept_b = Organization.objects.create(
        organization_code="dep-w2-sec-b",
        organization_name="安全测试B部",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
    )
    other_hr_person.company = company
    other_hr_person.organization = dept_b
    other_hr_person.save(update_fields=["company", "organization"])
    EmploymentAssignment.objects.filter(person=other_hr_person).update(
        company=company, organization=dept_b
    )

    emp_a = Person.objects.create(
        employee_no="MCE-W2-SECA",
        name="A部员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=dept_a,
        position=dept_hr_person.position,
    )
    EmploymentAssignment.objects.create(
        person=emp_a,
        company=company,
        organization=dept_a,
        position=dept_hr_person.position,
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )
    emp_b = Person.objects.create(
        employee_no="MCE-W2-SECB",
        name="B部员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=dept_b,
        position=dept_hr_person.position,
    )
    EmploymentAssignment.objects.create(
        person=emp_b,
        company=company,
        organization=dept_b,
        position=dept_hr_person.position,
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )

    grant_operation(dept_hr_person, "hr.dispatch_contracts", scope="all")
    grant_operation(dept_hr_person, "hr.view_people", scope="department")
    grant_operation(other_hr_person, "hr.dispatch_contracts", scope="all")
    grant_operation(other_hr_person, "hr.view_people", scope="department")

    ver = _make_contract_template_version(dept_hr)
    batch_1 = ContractDispatchBatch.objects.create(
        idempotency_key="batch-w2-sec-1",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
        default_template=ver.template,
        total_count=2,
        failed_count=2,
        created_by=dept_hr,
    )
    batch_2 = ContractDispatchBatch.objects.create(
        idempotency_key="batch-w2-sec-2",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
        default_template=ver.template,
        total_count=0,
        created_by=dept_hr,
    )

    c_b = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={"person_id": emp_b.pk, "company_id": company.pk, "state": "failed"},
    )
    item_b = ContractDispatchBatchItem.objects.create(
        batch=batch_1,
        person=emp_b,
        company=company,
        template_version=ver,
        contract=c_b,
        scene="ONBOARDING",
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
    )

    # 外部兼职人员由 other_hr 发起，dept_hr（部门级）非发起人无权操作
    cust = Customer.objects.create(customer_code="CUST-W2-SEC", customer_name="安全客户")
    proj = Project.objects.create(
        project_code="PRJ-W2-SEC", project_name="安全项目", customer=cust, pm=emp_a
    )
    pt_req = PartTimeContractExceptionRequest.objects.create(
        project=proj,
        signer_name="外部王某",
        signer_identifier="ext_sec_1",
        company=company,
        pay_unit=PartTimeContractExceptionRequest.PayUnit.DAILY,
        salary_amount=Decimal("200.00"),
        reason="外部测试",
        status=PartTimeContractExceptionRequest.Status.DISPATCHED,
        submitted_by=other_hr,
        reviewed_by=other_hr,
    )
    batch_ext = ContractDispatchBatch.objects.create(
        idempotency_key="batch-w2-sec-ext",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
        default_template=ver.template,
        total_count=1,
        failed_count=1,
        created_by=other_hr,
    )
    c_ext = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "company_id": company.pk,
            "state": "failed",
            "part_time_exception_request_id": pt_req.pk,
        },
    )
    item_ext = ContractDispatchBatchItem.objects.create(
        batch=batch_ext,
        person=None,
        part_time_exception_request=pt_req,
        company=company,
        template_version=ver,
        contract=c_ext,
        scene="ONBOARDING",
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
    )

    # 本部门终态/冲突合同（用来测 409 与 can_retry/can_rollback_source）
    ret_draft = InternRetentionContractDraft.objects.create(
        person=emp_a,
        approval_instance_key="APPROVAL-W2-SEC-RET",
        target_company=company,
        attendance_source=InternRetentionContractDraft.AttendanceSource.MANUAL_IMPORT,
        verified_effective_days=Decimal("65.25"),
        confirmed_probation_months="/",
        confirmed_regular_salary=Decimal("8000.00"),
        agreed_start_date=date(2027, 1, 1),
        status=InternRetentionContractDraft.Status.DISPATCHED,
        created_by=dept_hr,
        updated_by=dept_hr,
    )
    c_conflict = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "person_id": emp_a.pk,
            "company_id": company.pk,
            "state": "failed",
            "terminal_result_conflict": True,
            "intern_retention_draft_id": ret_draft.pk,
        },
    )
    item_conflict = ContractDispatchBatchItem.objects.create(
        batch=batch_1,
        person=emp_a,
        company=company,
        template_version=ver,
        contract=c_conflict,
        scene="CONVERSION",
        item_status=ContractDispatchBatchItem.ItemStatus.FAILED,
    )

    _login(client, dept_hr)

    # 1) 跨部门人员 -> retry 与 rollback 均返回 403
    assert (
        client.post(f"/api/v1/hr/contract-batches/{batch_1.pk}/items/{item_b.pk}/retry").status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_1.pk}/items/{item_b.pk}/rollback-source"
        ).status_code
        == 403
    )

    # 2) 跨批次 IDOR -> 404
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_2.pk}/items/{item_conflict.pk}/retry"
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_2.pk}/items/{item_conflict.pk}/rollback-source"
        ).status_code
        == 404
    )

    # 3) 外部人员非发起人（部门级 HR）-> 403
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_ext.pk}/items/{item_ext.pk}/retry"
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_ext.pk}/items/{item_ext.pk}/rollback-source"
        ).status_code
        == 403
    )

    # 4) terminal_result_conflict=True -> can_retry/can_rollback_source 均为 False，调用返 409
    r_det = client.get(f"/api/v1/hr/contract-batches/{batch_1.pk}")
    assert r_det.status_code == 200
    row_conflict = next(x for x in r_det.json()["items"] if x["id"] == item_conflict.pk)
    assert row_conflict["can_retry"] is False
    assert row_conflict["can_rollback_source"] is False
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_1.pk}/items/{item_conflict.pk}/retry"
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_1.pk}/items/{item_conflict.pk}/rollback-source"
        ).status_code
        == 409
    )

    # 5) 合同已签署（state="signed"）即使明细误在 FAILED 也严禁回退原申请 -> 409
    c_conflict.details["terminal_result_conflict"] = False
    c_conflict.details["state"] = "signed"
    c_conflict.save(update_fields=["details"])
    assert (
        client.post(
            f"/api/v1/hr/contract-batches/{batch_1.pk}/items/{item_conflict.pk}/rollback-source"
        ).status_code
        == 409
    )


def test_wave2_p1_3_p1_4_p1_7_p2_2_reverify_upgrade_salary_guard_and_app_conflict(
    monkeypatch, tmp_path, settings, client
):
    """P1-3/P1-4/P1-7/P2-2：重核自动升版切底板、薪资变量 403、申请冲突 409、含 PDF 失败件 409。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr_user = w["hr_admin"]
    emp = w["emp1"]
    co_a = w["comp_a"]

    enqueued: list[int] = []
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda ids: enqueued.extend(ids),
    )

    # 创建旧底板 bp1 + 模板 v1（无薪资变量）
    bp1 = hr_services.create_certificate_baseplate(
        hr_user,
        company_id=co_a.pk,
        code="bp_w2_old",
        name="旧底板",
        uploaded_file=_upload("bp1.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl_res = hr_services.create_certificate_template(
        hr_user,
        company_id=co_a.pk,
        code="cert_w2_emp_upgrade",
        name="在职证明升级测试",
        certificate_type="在职证明",
        uploaded_file=_upload("v1.docx", _make_docx("兹证明{{员工姓名}}在职。")),
        baseplate_id=bp1["id"],
    )
    tpl_id = tpl_res["template"]["id"]
    v1_id = CertificateTemplate.objects.get(pk=tpl_id).current_version_id
    hr_services.update_certificate_template(
        hr_user,
        tpl_id,
        {"status": CertificateTemplate.Status.PUBLISHED, "baseplate_id": bp1["id"]},
    )

    app = CertificateApplication.objects.create(
        person=emp,
        certificate_type="在职证明",
        application_no="APP-W2-UPG-1",
        source_channel=CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE,
        approval_status=CertificateApplication.ApprovalStatus.APPROVED,
        evidence_note="审批通过",
        created_by=hr_user,
    )
    rec = CertificateRecord.objects.create(
        person=emp,
        application=app,
        certificate_type="在职证明",
        company=co_a,
        template_version_id=v1_id,
        baseplate_id=bp1["id"],
        issue_date=date(2026, 12, 23),
        status=CertificateRecord.Status.NEEDS_REVIEW,
        skip_or_block_reason="旧底板停用",
        created_by=hr_user,
    )

    # 停用旧底板 bp1，并新建新底板 bp2 + 模板新版本 v2（切到 bp2）
    CertificateBaseplate.objects.filter(pk=bp1["id"]).update(
        status=CertificateBaseplate.Status.DISABLED
    )
    bp2 = hr_services.create_certificate_baseplate(
        hr_user,
        company_id=co_a.pk,
        code="bp_w2_new",
        name="新底板",
        uploaded_file=_upload("bp2.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    hr_services.upload_certificate_template_version(
        hr_user,
        tpl_id,
        uploaded_file=_upload("v2.docx", _make_docx("新版兹证明{{员工姓名}}在职。")),
        baseplate_id=bp2["id"],
        publish_immediately=True,
        converter=lambda _docx, **_kw: _make_minimal_pdf(1),
    )
    v2_id = CertificateTemplate.objects.get(pk=tpl_id).current_version_id

    # P1-4：reverify 自动切换至 v2 + APPROVED 的 bp2，成功放行进入 QUEUED！
    out = hr_services.reverify_certificate_record(hr_user, rec.pk)
    assert out["status"] == CertificateRecord.Status.QUEUED
    assert out["template_version_id"] == v2_id
    assert out["baseplate_id"] == bp2["id"]

    # P1-3：同一 application 已有另一条 QUEUED 记录时，再对另一条 NEEDS_REVIEW 记录 reverify -> 409
    rec_dup = CertificateRecord.objects.create(
        person=emp,
        application=app,
        certificate_type="在职证明",
        company=co_a,
        template_version_id=v2_id,
        baseplate_id=bp2["id"],
        issue_date=date(2026, 12, 23),
        status=CertificateRecord.Status.NEEDS_REVIEW,
        created_by=hr_user,
    )
    with pytest.raises(HttpError) as exc_dup:
        hr_services.reverify_certificate_record(hr_user, rec_dup.pk)
    assert exc_dup.value.status_code == 409

    # P2-2：FAILED 且有已生成 PDF 快照 + 最新 FAILED 尝试 -> 必须拦截 409（引导走单条重试）
    rec_dup.delete()
    CertificateRecord.objects.filter(pk=rec.pk).update(
        status=CertificateRecord.Status.FAILED,
        pdf_file_path="hr/certificates/test/already_rendered.pdf",
        pdf_sha256="d" * 64,
    )
    CertificateDeliveryAttempt.objects.create(
        record=rec,
        attempt_no=1,
        recipient_person_id=emp.pk,
        verified_feishu_app_id="cli_test",
        verified_receive_id_type="open_id",
        verified_receive_id="ou_1",
        verified_receive_id_masked="ou_***1",
        pdf_sha256="d" * 64,
        delivery_key="dk-w2-p2-2-failed",
        status=CertificateDeliveryAttempt.Status.FAILED,
    )
    with pytest.raises(HttpError) as exc_pdf:
        hr_services.reverify_certificate_record(hr_user, rec.pk)
    assert exc_pdf.value.status_code == 409

    # P1-7：v3 模板新增薪资占位符 {{实发月薪}} 后，无薪资权限 HR 调用 reverify 必须 403 且记录未改写
    CertificateDeliveryAttempt.objects.filter(record=rec).delete()
    CertificateRecord.objects.filter(pk=rec.pk).update(
        status=CertificateRecord.Status.NEEDS_REVIEW,
        pdf_file_path="",
        pdf_sha256="",
        skip_or_block_reason="待核验",
    )
    hr_services.upload_certificate_template_version(
        hr_user,
        tpl_id,
        uploaded_file=_upload("v3.docx", _make_docx("兹证明{{员工姓名}}月薪{{实发月薪}}。")),
        baseplate_id=bp2["id"],
        publish_immediately=True,
        converter=lambda _docx, **_kw: _make_minimal_pdf(1),
    )
    no_sal_user = User.objects.create_user(
        username="hr_cert_no_salary_w2", password="x", is_active=True
    )
    no_sal_user.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=["issue_certificates", "view_certificates", "view_people"],
        )
    )
    enqueued_before = len(enqueued)
    with pytest.raises(PermissionDenied):
        hr_services.reverify_certificate_record(no_sal_user, rec.pk)
    rec.refresh_from_db()
    assert rec.status == CertificateRecord.Status.NEEDS_REVIEW
    assert rec.template_version_id == v2_id
    assert len(enqueued) == enqueued_before


def test_wave2_p1_5_resignation_retrigger_syncs_batch_recipient_hashes_and_counts(
    monkeypatch, tmp_path, settings
):
    """P1-5：带 batch_id 的离职证明就地转 QUEUED 后，同步补齐 batch.recipient_hashes 与批次计数。"""

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr_user = w["hr_admin"]
    emp = w["emp1"]
    co_a = w["comp_a"]

    resign = Resignation.objects.create(
        person=emp,
        last_working_date=date(2026, 12, 20),
        status="APPLIED",
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": emp.pk,
            "contract_category": "RESIGNATION_CONFIRMATION",
            "contract_type": "离职确认单",
            "company_id": co_a.pk,
            "state": "signed",
            "signing_status": "signed",
            "signed_at": "2026-12-20",
            "resignation_id": resign.pk,
        },
    )
    # 补齐底板与模板（先建模板再绑定到批次）
    bp = hr_services.create_certificate_baseplate(
        hr_user,
        company_id=co_a.pk,
        code="bp_w2_p15",
        name="P15底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr_user,
        company_id=co_a.pk,
        code="cert_w2_p15",
        name="P15离职证明模板",
        certificate_type="全职离职证明",
        uploaded_file=_upload("resign.docx", _make_docx("兹证明{{员工姓名}}离职。")),
        baseplate_id=bp["id"],
    )
    tpl_obj = CertificateTemplate.objects.get(pk=tpl["template"]["id"])
    batch = CertificateDispatchBatch.objects.create(
        idempotency_key="cert-batch-w2-p1-5",
        template=tpl_obj,
        template_version_id=tpl_obj.current_version_id,
        total_count=1,
        needs_review_count=1,
        queued_count=0,
        confirmed_scope_summary={"recipient_hashes": {}},
        created_by=hr_user,
    )
    rec = CertificateRecord.objects.create(
        batch=batch,
        person=emp,
        certificate_type="全职离职证明",
        company=co_a,
        issue_date=date(2026, 12, 20),
        resignation_dedup_key=f"resign:{emp.pk}:res:{resign.pk}",
        status=CertificateRecord.Status.NEEDS_REVIEW,
        skip_or_block_reason="模板尚未发布",
        created_by=hr_user,
    )
    hr_services.update_certificate_template(
        hr_user,
        tpl_obj.pk,
        {"status": CertificateTemplate.Status.PUBLISHED, "baseplate_id": bp["id"]},
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda ids: None,
    )

    out = hr_services.evaluate_resignation_certificate_readiness(
        emp.pk, resignation_id=resign.pk, actor=hr_user, sync_deliver=False
    )
    assert out["record_id"] == rec.pk
    assert out["status"] == CertificateRecord.Status.QUEUED
    batch.refresh_from_db()
    assert batch.queued_count == 1
    assert batch.needs_review_count == 0
    rec_hash = (batch.confirmed_scope_summary or {}).get("recipient_hashes", {}).get(str(emp.pk))
    assert isinstance(rec_hash, str) and len(rec_hash) == 24


def test_wave2_p1_6_view_contract_templates_only_denied_person_contracts(settings, client):
    """P1-6：仅持有 hr.view_contract_templates + hr.view_people 时禁止读取员工合同列表。"""

    activate_granular_permissions()
    tpl_viewer, tpl_viewer_person = create_ready_actor(settings, suffix="w2-tpl-only")
    company = attach_company_fixture(tpl_viewer_person)
    emp = Person.objects.create(
        employee_no="MCE-W2-TPL",
        name="模板只读目标员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=tpl_viewer_person.organization,
        position=tpl_viewer_person.position,
    )
    EmploymentAssignment.objects.create(
        person=emp,
        company=company,
        organization=tpl_viewer_person.organization,
        position=tpl_viewer_person.position,
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )

    grant_operation(tpl_viewer_person, "hr.view_contract_templates", scope="all")
    grant_operation(tpl_viewer_person, "hr.view_people", scope="all")

    _login(client, tpl_viewer)
    r = client.get(f"/api/v1/hr/contract-scenarios/people/{emp.pk}/contracts")
    assert r.status_code == 403
    with pytest.raises(PermissionDenied):
        hr_services.list_person_contracts_for_scenarios(tpl_viewer, emp.pk)


def test_wave2_reverify_cross_department_hr_denied(settings, client):
    """部门级 HR 对跨部门员工的证明记录调用 reverify 必须 403。"""

    activate_granular_permissions()
    dept_hr, dept_hr_person = create_ready_actor(settings, suffix="w2-cert-dhr")
    company = attach_company_fixture(dept_hr_person)
    dept_b = Organization.objects.create(
        organization_code="dep-w2-cert-b",
        organization_name="证明跨部门B",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
    )
    emp_b = Person.objects.create(
        employee_no="MCE-W2-CERTB",
        name="跨部证明员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=dept_b,
        position=dept_hr_person.position,
    )
    EmploymentAssignment.objects.create(
        person=emp_b,
        company=company,
        organization=dept_b,
        position=dept_hr_person.position,
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )
    rec = CertificateRecord.objects.create(
        person=emp_b,
        certificate_type="在职证明",
        company=company,
        issue_date=date(2026, 12, 23),
        status=CertificateRecord.Status.NEEDS_REVIEW,
        created_by=dept_hr,
    )
    grant_operation(dept_hr_person, "hr.issue_certificates", scope="all")
    grant_operation(dept_hr_person, "hr.view_people", scope="department")

    _login(client, dept_hr)
    r = client.post(f"/api/v1/hr/certificate-records/{rec.pk}/reverify")
    assert r.status_code == 403
