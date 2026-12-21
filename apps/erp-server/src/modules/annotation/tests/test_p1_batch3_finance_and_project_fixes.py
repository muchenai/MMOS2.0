"""存量核心 P1 第 3 批（资金/银行 F03-F06 + 项目排班/激励/工时 A02/A07/A08）定向回归测试。"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_bank_imports import account as account
from tests.test_bank_imports import activate as activate_bank
from tests.test_bank_imports import actor as actor
from tests.test_bank_imports import preview as preview_rural
from tests.test_bank_statement_parsers import ICBC, RURAL, workbook
from tests.test_project_incentive_runtime import ctx as ctx
from tests.test_project_incentive_runtime import fake_reader
from tests.test_project_incentive_runtime import source as source
from tests.test_quotation_adjustments import amend, financial_project
from tests.test_settlements import reverse_payload

from granular_helpers import grant_operation
from modules.annotation import models as ann_models
from modules.annotation import services as ann_services
from modules.annotation.models import (
    PersonnelArrangement,
    Project,
    ProjectIncentivePlan,
    ProjectMember,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
)
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.tests.test_personnel_transfers import (
    TOMORROW,
    decide,
    release,
    request,
    set_date,
)
from modules.annotation.tests.test_personnel_transfers import roster as roster
from modules.annotation.use_cases import personnel_transfers
from modules.annotation.use_cases import settlements as ledger
from modules.annotation.use_cases.bank_imports.parsers import parse_statement
from modules.annotation.use_cases.banking.balances import calculate_account
from modules.annotation.use_cases.operations.cash_commands import cash_create_entry
from modules.annotation.use_cases.operations.invoice_receipts import register_invoice_receipt
from modules.integration import services as int_services
from modules.integration.dto.project_tables import OUTPUT_COLUMNS, ProjectTableSnapshot
from modules.integration.models import (
    ProjectIncentiveAttachment,
    ProjectIncentiveBackfill,
    ProjectIncentiveJob,
)
from modules.integration.use_cases import project_incentive_backfill as incentive_backfill

pytestmark = pytest.mark.django_db
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _enable_review_sso(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def test_f03_combined_partial_incomes_block_silent_third_income(actor, account, settings, tmp_path):
    """[F03] 同账户同日两笔已有收入（10+20）合计可覆盖 30 元发票时，登记回款不得静默新增第 3 笔。"""
    _enable_review_sso(settings, tmp_path)
    activate_bank(actor)
    _pmo, _pm, _inv_actor, project, _quote, _batch, _req, inv_out, _ = financial_project(paid=False)
    invoice = SettlementInvoice.objects.get(pk=inv_out["id"])
    receivable = invoice.allocations.first().receivable
    SettlementInvoice.objects.filter(pk=invoice.pk).update(amount=Decimal("30.00"))
    ann_models.SettlementReceivable.objects.filter(pk=receivable.pk).update(amount=Decimal("30.00"))
    ann_models.InvoiceAllocation.objects.filter(invoice=invoice).update(amount=Decimal("30.00"))
    invoice.refresh_from_db()

    day = date(2026, 11, 5)
    for idx, amt in enumerate(("10.00", "20.00"), 1):
        cash_create_entry(
            actor,
            {
                "business_date": day,
                "bank_account_id": account.pk,
                "purpose": "OTHER_INCOME",
                "evidence_reference": f"bank-slip-{idx}",
                "payer": "客户甲",
                "summary": f"分次来款{idx}",
                "income": amt,
                "idempotency_key": f"f03-income-{idx}",
            },
        )
    before_count = CashJournalEntry.objects.filter(bank_account=account).count()

    # 未选择已有收入且未确认新增时，须被 409 拦下，不得新增第 3 笔收入
    with pytest.raises(HttpError) as exc:
        register_invoice_receipt(
            actor,
            invoice.pk,
            {
                "bank_account_id": account.pk,
                "version": invoice.version,
                "cumulative_amount": "30.00",
                "received_on": day,
                "payer": "客户甲",
                "summary": "整票 30 元回款",
                "allocations": [{"receivable_id": receivable.pk, "amount": "30.00"}],
                "idempotency_key": "f03-silent-register",
            },
        )
    assert exc.value.status_code == 409
    assert CashJournalEntry.objects.filter(bank_account=account).count() == before_count

    # 显式确认新增一笔交易时仍可正常落库
    register_invoice_receipt(
        actor,
        invoice.pk,
        {
            "bank_account_id": account.pk,
            "confirm_new_income": True,
            "version": invoice.version,
            "cumulative_amount": "30.00",
            "received_on": day,
            "payer": "客户甲",
            "summary": "明确新增第 3 笔回款",
            "allocations": [{"receivable_id": receivable.pk, "amount": "30.00"}],
            "idempotency_key": "f03-explicit-new",
        },
    )
    assert CashJournalEntry.objects.filter(bank_account=account).count() == before_count + 1


def test_f04_cancelling_original_batch_invalidates_duplicate_skipped_batch_completeness(
    actor, account
):
    """[F04] 批次 B 因 A 已入账而跳过同一流水后，撤销批次 A 时账户不得再显示 READY。"""
    activate_bank(actor)
    batch_a = preview_rural(actor, account, key="f04-a-prev", reference="F04-REF-1")
    row_a = batch_a["rows"][0]
    confirmed_a = ann_services.bank_import_confirm(
        actor,
        batch_a["id"],
        {
            "version": batch_a["version"],
            "idempotency_key": "f04-a-confirm",
            "decisions": [{"row_id": row_a["id"], "action": "POST", "reason": ""}],
        },
    )
    assert calculate_account(account)["readiness"] == "READY"

    # 批次 B 包含相同银行流水行（新 file_hash），被判为 DUPLICATE 并选择 SKIP
    dup_bytes = workbook(
        RURAL,
        [
            [
                1,
                "F04-REF-1",
                "20261101",
                "CNY",
                "10.00",
                "",
                "110.00",
                "000999",
                "",
                "测试方",
                "00123",
                "",
                "",
                "",
                "测试",
            ]
        ],
        metadata={"Z1": "dup-batch-b"},
    )
    batch_b = ann_services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("b.xlsx", dup_bytes),
        idempotency_key="f04-b-prev",
    )
    row_b = batch_b["rows"][0]
    assert row_b["status"] == "DUPLICATE"
    confirmed_b = ann_services.bank_import_confirm(
        actor,
        batch_b["id"],
        {
            "version": batch_b["version"],
            "idempotency_key": "f04-b-confirm",
            "decisions": [{"row_id": row_b["id"], "action": "SKIP", "reason": "A 批次已入账"}],
        },
    )
    assert confirmed_b["completeness_pending"] is False
    assert calculate_account(account)["readiness"] == "READY"

    # 撤销批次 A 后，依赖该已入账标识跳过重复行的批次 B 必须触发完整性待核
    ann_services.bank_import_cancel(
        actor,
        confirmed_a["id"],
        {
            "version": confirmed_a["version"],
            "reason": "撤销原入账批次",
            "idempotency_key": "f04-a-cancel",
        },
    )
    detail_b = ann_services.bank_import_detail(actor, confirmed_b["id"])
    assert detail_b["completeness_pending"] is True
    assert calculate_account(account)["readiness"] == "PENDING_REVIEW"


def test_f05_icbc_parser_rejects_conflicting_own_account_or_amount_columns():
    """[F05] 工行导入遇到互相矛盾的本方账号列或转入金额列必须标错并阻断入账。"""
    headers_acct = ["本方账号", "查询账号", *ICBC]
    raw_acct = workbook(
        headers_acct,
        [
            [
                "000999",
                "888777",
                "PZ-1",
                "62220001",
                "2026-11-01 10:00:00",
                "10.00",
                "",
                "110.00",
                "对方公司",
                "货款",
                "摘要",
                "",
            ]
        ],
    )
    stmt_acct = parse_statement(raw_acct, account_number="000999")
    assert len(stmt_acct.rows) == 1
    assert not stmt_acct.rows[0].valid
    assert "冲突" in stmt_acct.rows[0].error

    headers_amt = [*ICBC, "转入金额"]
    raw_amt = workbook(
        headers_amt,
        [
            [
                "PZ-2",
                "62220001",
                "2026-11-01 10:00:00",
                "10.00",
                "",
                "110.00",
                "对方公司",
                "货款",
                "摘要",
                "",
                "1000.00",
            ]
        ],
    )
    stmt_amt = parse_statement(raw_amt, account_number="000999")
    assert len(stmt_amt.rows) == 1
    assert not stmt_amt.rows[0].valid
    assert "冲突" in stmt_amt.rows[0].error

    raw_ok = workbook(
        headers_amt,
        [
            [
                "PZ-3",
                "62220001",
                "2026-11-01 10:00:00",
                "10.00",
                "",
                "110.00",
                "对方公司",
                "货款",
                "摘要",
                "",
                "10.00",
            ]
        ],
    )
    stmt_ok = parse_statement(raw_ok, account_number="000999")
    assert stmt_ok.rows[0].valid
    assert stmt_ok.rows[0].income == Decimal("10.00")


def test_f06_internal_transfer_advance_receipt_allows_allocation_reversal_on_price_drop(
    settings, tmp_path
):
    """[F06] 内部转入预收款分配 100 元后报价降至 80 元，须允许冲销原分配释放额度处理差额。"""
    _enable_review_sso(settings, tmp_path)
    pmo, _pm, fin_actor, project, quote, batch, _req, inv_out, _ = financial_project(paid=False)
    receivable_id = inv_out["allocations"][0]["receivable_id"]

    # 构造内部转入预收款（无新银行 cash_entry）并分配 100.00
    internal_receipt = SettlementReceipt.objects.create(
        project=project,
        amount=Decimal("100.00"),
        actor=fin_actor,
        evidence_url="https://example.invalid/transfer-proof",
        reason="原项目调价转入预收",
        received_on=date(2026, 11, 1),
        reference="INTERNAL:F06-TEST",
        idempotency_key="f06-internal-receipt",
        request_hash="f06-hash",
        source_kind="INTERNAL_TRANSFER",
        cash_entry=None,
    )
    ledger.settlement_allocate_receipt(
        fin_actor,
        internal_receipt.pk,
        {
            "version": internal_receipt.version,
            "allocations": [{"receivable_id": receivable_id, "amount": "100.00"}],
        },
    )
    alloc = ReceiptAllocation.objects.get(receipt=internal_receipt, status="POSTED")

    # 报价降至 80.00 形成 OPEN 报价差额
    amend(pmo, project, quote, batch, "80.00")

    listed = ledger.settlement_receipts(fin_actor, project_id=project.pk)["items"]
    target_out = next(item for item in listed if item["id"] == internal_receipt.pk)
    assert target_out["allocations"][0]["can_reverse"] is True

    reversed_out = ledger.settlement_reverse_allocation(
        fin_actor,
        alloc.pk,
        reverse_payload(alloc.version),
    )
    assert reversed_out["unallocated_amount"] == "100.00"
    alloc.refresh_from_db()
    assert alloc.status == "REVERSED"


@pytest.mark.django_db(transaction=True)
def test_a02_incentive_backfill_rearms_succeeded_job_and_clears_revoked_attachments(
    ctx, source, monkeypatch
):
    """[A02] 激励历史补采确认后必须重新触发已完成作业，读到撤销时下线方案及附件。"""
    grant_operation(ctx.person, "integration.manage_project_incentive_sync")
    fake_reader(monkeypatch, status="APPROVED")

    # 1) 首次正常归档通过方案 + 附件
    job = ProjectIncentiveJob.objects.create(
        source=source, generation=source.generation, instance_code="instance-one"
    )
    int_services.process_project_incentive_job(job.pk)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED"
    assert (
        ProjectIncentivePlan.objects.get(instance_code="instance-one").source_status == "APPROVED"
    )
    assert (
        ProjectIncentiveAttachment.objects.filter(
            source=source, instance_code="instance-one", current=True
        ).count()
        == 2
    )

    # 2) 来源改为 CANCELED，发起历史补采确认 -> 作业须重置为 PENDING，执行后更新方案并下线附件
    monkeypatch.setattr(incentive_backfill, "_enqueue", lambda job_id: None)
    fake_reader(monkeypatch, status="CANCELED")
    backfill = ProjectIncentiveBackfill.objects.create(
        source=source,
        generation=source.generation,
        requested_by=ctx.actor,
        start_at=timezone.now() - timedelta(days=2),
        end_at=timezone.now() - timedelta(days=1),
        cursor=timezone.now() - timedelta(days=1),
        expires_at=timezone.now() + timedelta(hours=1),
        state="READY",
        instance_codes=["instance-one"],
    )
    incentive_backfill.confirm(ctx.actor, backfill.pk, uuid4())
    job.refresh_from_db()
    assert job.state == "PENDING"

    int_services.process_project_incentive_job(job.pk)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED"
    assert job.source_status == "CANCELED"
    assert (
        ProjectIncentivePlan.objects.get(instance_code="instance-one").source_status == "CANCELED"
    )
    assert (
        ProjectIncentiveAttachment.objects.filter(
            source=source, instance_code="instance-one", current=True
        ).count()
        == 0
    )


def test_a07_delayed_transfer_blocks_instead_of_exiting_later_joined_third_project(
    roster, monkeypatch
):
    """[A07] 延迟执行换项时若员工在生效日后已加入第三项目，必须阻断待核，不得退出新项目。"""
    r = roster
    rel = release(r, key="a07-release")
    pending = request(r, rel, key="a07-req")
    confirmed = decide(r, pending, key="a07-confirm")
    transfer = PersonnelArrangement.objects.get(pk=confirmed["result"]["arrangement_id"])

    # 生效日后一天员工新加入第三个项目
    third_project = Project.objects.create(
        project_code="TRANSFER-THIRD",
        project_name="TRANSFER-THIRD",
        customer=r.source.customer,
        pm=r.original_person,
        status="OPERATING",
    )
    later_day = TOMORROW + timedelta(days=1)
    third_member = ProjectMember.objects.create(
        person=r.worker,
        project=third_project,
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        joined_at=datetime.combine(later_day, time(9, 0), SHANGHAI),
        name_snapshot=r.worker.name,
        employee_no_snapshot=r.worker.employee_no,
    )

    # 延迟两天执行换项 -> 必须 BLOCKED，不得把第三项目成员置为 EXITED
    set_date(monkeypatch, TOMORROW + timedelta(days=2))
    out = personnel_transfers.activate_personnel_transfer(transfer.pk, version=transfer.version)
    assert out["status"] == "BLOCKED"
    assert out["error_code"] == "FUTURE_PROJECT_MEMBERSHIP"
    third_member.refresh_from_db()
    assert third_member.status == "ACTIVE"
    assert third_member.exited_at is None


def test_a08_sheet_date_edit_blocks_narrow_window_and_error_sheet_to_prevent_double_hours(
    sync_fixture, monkeypatch
):
    """[A08] 电子表格单行改日期（10日->11日）时，仅同步11日或全期含错行均须阻断，严禁工时翻倍。"""
    f = sync_fixture
    day10 = date(2026, 10, 10)
    day11 = date(2026, 10, 11)

    j1 = f.sync([f.row(日期="2026-10-10", 出勤工时="8")])
    assert j1.status == "SUCCEEDED"
    assert ann_models.ProjectOutputFact.objects.count() == 1

    def _run_window(rows, start_d, end_d):
        from modules.annotation.use_cases import output_sources

        snap = ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), tuple(rows), True, "SOURCE", (), deletion_verified=True
        )
        monkeypatch.setattr(
            output_sources.integration, "read_project_table_source", lambda *a, **kw: snap
        )
        job = f.job()
        job.date_from = start_d
        job.date_to = end_d
        job.save(update_fields=["date_from", "date_to"])
        ann_services.execute_output_sync(job.pk)
        job.refresh_from_db()
        return job

    # 1) 10 日改成 11 日，仅同步 11 日窗口 -> 阻断，工时不得翻倍
    j_narrow = _run_window([f.row(日期="2026-10-11", 出勤工时="8")], day11, day11)
    assert j_narrow.status == "FAILED"
    assert j_narrow.error_code == "row_reconciliation_unverified"
    assert list(ann_models.ProjectOutputFact.objects.values_list("work_date", flat=True)) == [day10]

    # 2) 全期同步（10-11日）但含另一条不相关的错行 -> 无法证明删行，同样阻断，工时不得翻倍
    j_err = _run_window(
        [
            f.row(日期="2026-10-11", 出勤工时="8"),
            f.row(工号="OTHER-EMP", 姓名="其他人员", 日期="2026-10-11", 产出量="bad-num"),
        ],
        day10,
        day11,
    )
    assert j_err.status == "FAILED"
    assert j_err.error_code == "row_reconciliation_unverified"
    assert list(ann_models.ProjectOutputFact.objects.values_list("work_date", flat=True)) == [day10]

    # 3) 对照：全期无错行同步 -> 10 日干净删除、仅保留 11 日 8 小时
    j_full = _run_window([f.row(日期="2026-10-11", 出勤工时="8")], day10, day11)
    assert j_full.status == "SUCCEEDED"
    assert j_full.deleted_count == 1
    assert list(ann_models.ProjectOutputFact.objects.values_list("work_date", flat=True)) == [day11]
