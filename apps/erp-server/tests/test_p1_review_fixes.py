"""Regression tests for P1 review fixes (P1-4 through P1-16)."""

import importlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import services as annotation_services
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.hr import services as hr_services
from modules.hr.contract_execution_policy import contract_execution
from modules.hr.models import (
    EmploymentContract,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.hr.use_cases import contract_exit
from modules.hr.use_cases.historical_contracts import (
    _ledger_facts,
    set_historical_contract_deleted,
)
from modules.integration.feishu.approval_client import (
    ApprovalDisplayDetail,
    ApprovalInstanceDetail,
)
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.feishu.attendance_forms import LEAVE_CODE
from modules.integration.models import (
    ApprovalDisplayMetadata,
    ApprovalExecutionJob,
    ApprovalExecutionPolicy,
    AttendanceApprovalRead,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.integration.services import approved_attendance_display_records
from modules.integration.use_cases import attendance_approval_reads as attendance_reads
from modules.integration.use_cases.approval_display_sync import _record as record_display_poll
from modules.integration.use_cases.approval_execution import recover_approval_execution_jobs
from modules.organization.models import Organization
from modules.payroll import services as payroll_services
from modules.payroll.models import (
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollRetentionTenure,
    PayrollSourceClaim,
    PayrollTrainingReservation,
)
from modules.payroll.use_cases.close_entity_weights import resolve_latest_profile_entity
from modules.payroll.use_cases.monthly_adjustments import touch_draft, writable_draft
from modules.payroll.use_cases.monthly_salary_inputs import _money
from modules.payroll.use_cases.retention_engine import _converted_to_full_time_month
from modules.payroll.use_cases.salary_employment import retention_at_month
from modules.payroll.use_cases.statutory_import import _employee_no
from modules.payroll.use_cases.subsidy_ledgers import _is_person_left_for_month

BJ = ZoneInfo("Asia/Shanghai")
pytestmark = pytest.mark.django_db
pytest_plugins = [
    "tests.test_finance_1030_cash",
    "tests.test_finance_approval_records",
    "tests.test_monthly_salary_trial",
    "tests.test_salary_closing",
]


def _make_applied_change(person, *, change_type="RESIGNATION", effective_dt):
    change = PersonnelChange.objects.create(
        person=person,
        change_type=change_type,
        status="APPLIED",
        effective_at=effective_dt,
        applied_at=effective_dt,
    )
    if change_type == "RESIGNATION":
        Resignation.objects.create(
            person=person,
            change=change,
            last_working_date=effective_dt.date() - timedelta(days=1),
            status="APPLIED",
        )
    return change


def test_p1_04_next_month_resignation_and_future_conversion_preserve_prior_month():
    """[P1-4] 次月离职或次月生效转正，不得在封口重算上月稳岗与补贴台账时被误判为上月离职/转正。"""
    admin = get_user_model().objects.create_superuser(username="ret_admin_p1_04", password="unused")
    company = Organization.objects.create(
        organization_code="P1R04", organization_name="稳岗跨月公司", organization_type="COMPANY"
    )
    dept = Organization.objects.create(
        organization_code="P1R04D",
        organization_name="运营部",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
    )
    entity = PayrollEntity.objects.create(
        code="ENT-P104",
        name="沐晨测试主体P104",
        taxpayer_id="91500000P1040000XX",
        is_enabled=True,
    )
    person = Person.objects.create(
        employee_no="MCE910004",
        name="跨月离职实习生",
        company=company,
        organization=dept,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 9, 1),
    )
    payroll_services.create_payroll_profile(
        admin,
        person_id=person.pk,
        payroll_entity_id=entity.pk,
        salary_line="PROJECT",
        p_amount=Decimal("120.00"),
        p_unit="DAILY",
        effective_from=date(2026, 9, 1),
    )
    c_oct = PayrollAttendanceCycle.objects.create(month=date(2026, 10, 1), status="SEALED")
    PayrollAttendanceFusionRow.objects.create(
        cycle=c_oct,
        person=person,
        employee_no=person.employee_no,
        person_name=person.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("52.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-10")
    profile = PayrollPersonProfile.objects.get(person=person)
    assert profile.retention_subsidy_effective_month == date(2026, 11, 1)

    # 次月（2027-01-05）已生效的转正记录在核算 2026-12 时必须返回 None，而非误返回 2026-12-01
    _make_applied_change(
        person,
        change_type="PROBATION_CONVERSION",
        effective_dt=datetime(2027, 1, 5, 0, 0, tzinfo=BJ),
    )
    assert (
        _converted_to_full_time_month(
            person, date(2026, 12, 1), list(profile.versions.all()), "FULL_TIME", person.hire_date
        )
        is None
    )

    c_dec = PayrollAttendanceCycle.objects.create(month=date(2026, 12, 1), status="SEALED")
    PayrollAttendanceFusionRow.objects.create(
        cycle=c_dec,
        person=person,
        employee_no=person.employee_no,
        person_name=person.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("21.0000"),
    )
    _make_applied_change(
        person,
        change_type="RESIGNATION",
        effective_dt=datetime(2027, 1, 4, 0, 0, tzinfo=BJ),
    )
    person.employment_status = Person.EmploymentStatus.LEFT
    person.save(update_fields=["employment_status"])

    exits = hr_services.payroll_confirmed_exits([person.pk])
    assert _is_person_left_for_month(person, date(2026, 12, 1), exits) is False
    assert _is_person_left_for_month(person, date(2027, 1, 1), exits) is True

    payroll_services.sync_retention_month(admin, month="2026-12")
    profile.refresh_from_db()
    tenure = PayrollRetentionTenure.objects.filter(person=person).order_by("-tenure_seq").first()
    assert retention_at_month(profile, date(2026, 12, 1), "INTERN", employed_at_end=True) is True
    assert tenure.cumulative_days == Decimal("73.0000")


def test_p1_05_manual_profile_override_and_deleted_or_corrected_contract_projection():
    """[P1-5] 同周期人工调薪版本优先于月中主合同，且台账软删主合同退出最新签约主体投影。"""
    entity_a = PayrollEntity.objects.create(
        code="ENT-P105A", name="沐晨主体P105A", taxpayer_id="91500000P105A", is_enabled=True
    )
    entity_b = PayrollEntity.objects.create(
        code="ENT-P105B", name="橙晨主体P105B", taxpayer_id="91500000P105B", is_enabled=True
    )
    company = Organization.objects.create(
        organization_code="P1R05", organization_name="主体测试公司", organization_type="COMPANY"
    )
    person = Person.objects.create(
        employee_no="MCE910005",
        name="主体覆盖员工",
        company=company,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        hire_date=date(2026, 9, 1),
    )
    admin = get_user_model().objects.create_superuser(
        username="prof_admin_p1_05", password="unused"
    )
    payroll_services.create_payroll_profile(
        admin,
        person_id=person.pk,
        payroll_entity_id=entity_a.pk,
        salary_line="FUNCTIONAL",
        p_amount=Decimal("6000.00"),
        p_unit="MONTHLY",
        effective_from=date(2026, 9, 1),
    )
    profile = PayrollPersonProfile.objects.get(person=person)
    payroll_services.create_payroll_profile_version(
        admin,
        person.pk,
        effective_from=date(2026, 12, 1),
        change_type="MANUAL_ADJUSTMENT",
        expected_version=profile.version,
        payroll_entity_id=entity_a.pk,
        p_amount=Decimal("6500.00"),
        reason="12月人工核定主体A",
    )
    latest_ver = (
        PayrollProfileVersion.objects.filter(profile=profile).order_by("-version_no").first()
    )
    resolved_id, _ = resolve_latest_profile_entity(
        latest_ver,
        {"starts_on": date(2026, 12, 15), "company_name": entity_b.name},
        {entity_a.name: entity_a.pk, entity_b.name: entity_b.pk},
    )
    assert resolved_id == entity_a.pk

    # 台账软删主合同不得参与最新签约主体投影，台账更正归属公司必须生效
    deleted_contract = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": person.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "state": "signed",
            "signed_at": "2026-12-20T10:00:00+08:00",
            "signing_company": entity_b.name,
            "terms": {"starts_on": "2026-12-20"},
            "ledger_deleted": True,
        },
    )
    active_corrected = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": person.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "state": "signed",
            "signed_at": "2026-12-05T10:00:00+08:00",
            "signing_company": entity_b.name,
            "terms": {"starts_on": "2026-12-05"},
            "ledger_correction": {"affiliation": entity_a.name},
        },
    )
    projected = hr_services.payroll_latest_contract_companies(
        [person.pk], start=date(2026, 12, 1), end=date(2026, 12, 31)
    )
    assert deleted_contract.pk != active_corrected.pk
    assert projected[person.pk]["company_name"] == entity_a.name


def test_p1_06_and_07_sub_yuan_repeating_decimal_and_legacy_employee_no():
    """[P1-6 & P1-7] prec=38 小于 1 元循环小数通过校验；2.8.1 非 MCE 工号通过但拒收身份证号。"""
    with localcontext() as ctx:
        ctx.prec = 38
        sub_yuan_share = Decimal("0.10") / Decimal("3")
    assert _money(sub_yuan_share) is not None

    assert _employee_no("EMP0088") == "EMP0088"
    assert _employee_no("HR-2024_09") == "HR-2024_09"
    assert _employee_no("510104199501011234") is None
    assert _employee_no("EMP0088", doc="EMP0088") is None


def _seed_legacy_calculated_snapshot(draft, calc, snap, private, *, user, approval_ref):
    """构造 rev 39 之前历史遗留的 CALCULATED_SNAPSHOT 试算快照行以验证兼容性清理与升级。"""
    from modules.payroll.models import PayrollCloseRow, PayrollCloseVersion
    from modules.payroll.use_cases.salary_closing import freeze_identity, reserve_training

    close = PayrollCloseVersion.objects.create(
        draft=draft,
        calculation=calc,
        month=draft.cycle.month,
        version=calc.version,
        digest=calc.digest,
        approval_ref=approval_ref,
        approval_evidence={"mode": "CALCULATED_SNAPSHOT"},
        reason="历史预锁快照测试",
        totals=snap["totals"],
        locked_by=user,
    )
    rows = []
    for entry in snap["rows"]:
        pid = entry["person_id"]
        key_version, cipher = freeze_identity(*private[pid])
        rows.append(
            PayrollCloseRow(
                close=close,
                person_id=pid,
                snapshot=entry,
                identity_ciphertext=cipher,
                key_version=key_version,
            )
        )
    PayrollCloseRow.objects.bulk_create(rows, batch_size=200)
    reserve_training(close, rows)
    return close


def test_p1_08_withdrawn_snapshot_releases_source_claims_and_reopen_releases_training_hold(
    prepared_case, identity, settings
):
    """[P1-8] 预锁定快照不写入不可变明细占用；撤回或解锁重开立即释放培训补贴锁定。"""
    from tests.granular_helpers import grant_operation
    from tests.test_monthly_salary_batch2 import MONTH, START
    from tests.test_payroll_source_claims import _social, _special
    from tests.test_salary_closing import prep

    user, person, payable, ev = prepared_case
    grant_operation(identity[1], "payroll.view_subsidy_ledgers")
    _special(person, START)
    payroll_services.collect_native_inputs(
        user,
        month=MONTH,
        expected_revision=payroll_services.close_dashboard(user, month=MONTH)["revision"],
        source_ref="synthetic-approval-register-p108",
        training_payable_ids=[payable.pk],
        attest_complete=True,
        idempotency_key=uuid4(),
    )
    _social(settings, person, MONTH, ["SYN-P108-PAY:1"])
    # 1) 历史未终审 CALCULATED_SNAPSHOT 不写入不可变明细占用，撤回草稿立即释放培训锁定
    from modules.payroll.models import PayrollCalculation
    from modules.payroll.use_cases.salary_closing import _assemble

    args = prep(user)
    draft = writable_draft(START)
    calc = PayrollCalculation.objects.get(pk=args["calculation_id"])
    snap, private = _assemble(draft, lock=True)
    _seed_legacy_calculated_snapshot(
        draft, calc, snap, private, user=user, approval_ref=f"CALC-{MONTH}-V1-SYN"
    )
    payable.refresh_from_db()
    assert not PayrollSourceClaim.objects.filter(detail_key="SYN-P108-PAY:1").exists()
    assert PayrollTrainingReservation.objects.filter(payable=payable).exists()
    assert payable.downstream_locked_at is not None

    # 上游变动触发 touch_draft 撤回预锁定 CALCULATED_SNAPSHOT 后，立即释放培训补贴占用与锁定时间
    touch_draft(writable_draft(START))
    payable.refresh_from_db()
    assert not PayrollTrainingReservation.objects.filter(payable=payable).exists()
    assert payable.downstream_locked_at is None

    # 2) 正式锁账（close_salary_month）写入不可变认领并锁定培训补贴；解锁重开立即释放培训锁定
    args = prep(user)
    ev["syn-close-p108"] = {"digest": args["digest"]}
    payroll_services.close_salary_month(user, **args, approval_ref="syn-close-p108")
    payable.refresh_from_db()
    assert PayrollSourceClaim.objects.filter(detail_key="SYN-P108-PAY:1").exists()
    assert payable.downstream_locked_at is not None

    dash = payroll_services.close_dashboard(user, month=MONTH)
    ev["syn-reopen-p108"] = {"code": "correction-approved", "digest": args["digest"]}
    payroll_services.reopen_salary_month(
        user,
        month=MONTH,
        version=dash["active_version"],
        reason="合成更正释放培训锁定",
        approval_ref="syn-reopen-p108",
        expected_revision=dash["revision"],
        idempotency_key=uuid4(),
    )
    payable.refresh_from_db()
    assert not PayrollTrainingReservation.objects.filter(payable=payable).exists()
    assert payable.downstream_locked_at is None


def test_p1_09_revoked_paid_finance_approval_allows_cash_refund(config, finance, debts):
    """[P1-9] 已完成打款记账的财务审批，后续在飞书被撤销后仍允许登记现金退回。"""
    from tests.test_finance_1030_cash import default_cash_account
    from tests.test_finance_payment_targets import record as make_fin_record

    acct = default_cash_account()
    approval = make_fin_record(config, "EXPENSE_CLAIM")
    paid = annotation_services.cash_create_entry(
        finance,
        dict(
            bank_account_id=acct.pk,
            business_date="2026-01-05",
            payer="报销员工",
            summary="报销打款",
            expense="50.00",
            idempotency_key="pay-p109",
            allocations=[{"finance_approval_id": approval.pk, "amount": "50.00"}],
        ),
    )
    approval.conclusion = "REVERTED"
    approval.save(update_fields=["conclusion"])

    refund = annotation_services.cash_refund_entry(
        finance,
        paid["id"],
        dict(
            version=paid["version"],
            bank_account_id=acct.pk,
            kind="REFUND",
            business_date=date(2026, 1, 6),
            amount="50.00",
            summary="审批撤销退回款项",
            reason="员工退回已发报销款",
            evidence_reference="bank-return-p109",
            idempotency_key="refund-p109",
            return_allocations=[
                {
                    "original_allocation_id": str(paid["allocations"][0]["id"]),
                    "amount": "50.00",
                }
            ],
        ),
    )
    assert refund["income"] == "50.00"


def test_p1_10_quotation_refund_does_not_reduce_unallocated_bank_cash(finance, debts):
    """[P1-10] 报价下调产生的 QUOTATION_REFUND 不得双倍扣减原银行流水未分配余额。"""
    from tests.test_finance_1030_cash import default_cash_account, payload

    from modules.annotation.use_cases.operations.cash_queries import returned_unallocated_cash

    acct = default_cash_account()
    data = payload(
        debts[0],
        bank_account_id=acct.pk,
        income="1000.00",
        allocations=[{"receivable_id": debts[0].pk, "amount": "100.00"}],
        idempotency_key="rcpt-p110",
    )
    entry_out = annotation_services.cash_create_entry(finance, data)
    assert entry_out["unallocated_amount"] == "900.00"
    original = CashJournalEntry.objects.get(pk=entry_out["id"])
    CashJournalEntry.objects.create(
        bank_account=acct,
        business_date=date(2026, 1, 6),
        payer="客户甲",
        summary="报价下调差额退款",
        income=Decimal("0.00"),
        expense=Decimal("40.00"),
        purpose="REFUND",
        evidence_reference="qref-p110",
        remarks="差额退款",
        original_entry=original,
        created_by=finance,
        idempotency_key="qref-p110",
        request_hash="qref-hash-p110",
        source_kind="QUOTATION_REFUND",
        inclusion_state="POSTED",
    )

    assert returned_unallocated_cash(original) == Decimal("0.00")
    refreshed = annotation_services.cash_entry(finance, original.pk)
    assert refreshed["unallocated_amount"] == "900.00"


def test_p1_12_stale_feishu_detail_and_revoked_event_excluded_from_attendance_fusion(
    settings, monkeypatch
):
    """[P1-12] 已收到撤销事件的考勤审批不得被旧详情复活，且立即退出考勤融合查询。"""
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "p112-app"
    settings.FEISHU_HR_APP_SECRET = "synthetic"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["p112-tenant"]
    company = Organization.objects.create(
        organization_code="P1R12", organization_name="考勤审批公司", organization_type="COMPANY"
    )
    person = Person.objects.create(
        employee_no="MCE910012",
        name="考勤审批员工",
        company=company,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
    )
    tenant = FeishuTenant.objects.create(tenant_key="p112-tenant")
    config = FeishuSyncConfig.objects.create(
        app_id="p112-app", tenant=tenant, company=company, read_enabled=True
    )
    mapping = FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=person,
        open_id="ou_p112",
        employee_no_snapshot=person.employee_no,
        version=1,
    )
    monkeypatch.setattr(attendance_reads, "_enqueue_read", lambda pk, **kwargs: None)

    t1 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    approved_detail = ApprovalInstanceDetail(
        instance_code="leave-rev-p112",
        approval_code=LEAVE_CODE,
        status="APPROVED",
        reverted=False,
        initiator_open_id="ou_p112",
        controls=(),
        start_time=t1,
        end_time=t1 + timedelta(minutes=10),
    )
    first_ev, _ = record_display_poll(config, approved_detail)
    ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="leave-rev-p112",
        approval_code=LEAVE_CODE,
        source_event=first_ev,
        source_event_version=first_ev.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
        outing_fields={"feishu_status": "APPROVED", "leave_type": "年假"},
    )
    assert (
        approved_attendance_display_records(
            person_ids=[person.pk], approval_codes=[LEAVE_CODE]
        ).count()
        == 1
    )

    # 收到更新的 REVERTED 事件后（即使旧投影尚停留在 first_ev），查询服务立即排除该审批
    IntegrationInboxEvent.objects.create(
        config=config,
        config_version=config.version,
        app_id=config.app_id,
        tenant=tenant,
        external_event_id="webhook-revoke-p112",
        instance_code="leave-rev-p112",
        approval_code=LEAVE_CODE,
        approval_status="REVERTED",
        event_id="webhook-revoke-p112",
        event_key="webhook-revoke-p112",
        provider="FEISHU_APPROVAL_V1",
        transport="HTTP_SIGNED",
        status="RECEIVED",
        event_type="approval_instance",
        correlation_key=first_ev.correlation_key,
        event_version=int((t1 + timedelta(hours=2)).timestamp() * 1000),
        payload_hash="rev-hash",
        verified_at=timezone.now(),
        occurred_at=t1 + timedelta(hours=2),
    )
    assert (
        approved_attendance_display_records(
            person_ids=[person.pk], approval_codes=[LEAVE_CODE]
        ).count()
        == 0
    )

    # 详情接口短暂返回撤销前的旧 APPROVED 快照时，不得合成更高版本号复活
    stale_payload = ApprovalDisplayDetail(
        instance=approved_detail,
        serial_number="S112",
        form_fields={
            "leave_type": "年假",
            "start_at": "2026-12-02T09:00:00+08:00",
            "end_at": "2026-12-02T18:00:00+08:00",
        },
    )

    class StaleReader:
        def __init__(self, **kwargs):
            pass

        def fetch_display_metadata(self, *args):
            return stale_payload

    monkeypatch.setattr(attendance_reads, "FeishuApprovalClient", StaleReader)
    attendance_reads.request_attendance_read(
        config, "leave-rev-p112", LEAVE_CODE, "revoke-check-p112"
    )
    req = AttendanceApprovalRead.objects.get(instance_code="leave-rev-p112")
    attendance_reads.read_attendance_approval(req.pk)

    latest_ev = (
        IntegrationInboxEvent.objects.filter(instance_code="leave-rev-p112")
        .order_by("-event_version", "-pk")
        .first()
    )
    assert latest_ev.approval_status == "REVERTED"
    assert (
        approved_attendance_display_records(
            person_ids=[person.pk], approval_codes=[LEAVE_CODE]
        ).count()
        == 0
    )


def test_p1_13_self_manager_renewal_blocked_and_corrected_or_restored_contracts_terminate(
    settings,
):
    """[P1-13] 直属经理指向本人禁止 PM 自批续签；台账更正及删后恢复主合同套用离职终止边界。"""
    from modules.hr.tests.test_contract_renewals import _actor, _renewal

    actor, person = _actor(settings, suffix="self-mgr-p113")
    person.manager = person
    person.save(update_fields=["manager"])
    renewal = _renewal(
        person,
        stage="待PM确认",
        confirmation_round=1,
        confirmation_version=1,
        employee_decision="同意续签",
        employee_decision_round=1,
    )
    with pytest.raises((PermissionDenied, HttpError)):
        hr_services.record_contract_renewal_pm_decision(
            actor,
            renewal.pk,
            decision="approve",
            expected_round=1,
            expected_version=1,
        )

    admin = get_user_model().objects.create_superuser(username="hr_admin_p113", password="unused")
    exited = Person.objects.create(
        employee_no="MCE910013",
        name="合同离职员工",
        employment_status=Person.EmploymentStatus.LEFT,
        employment_type="FULL_TIME",
    )
    corrected_contract = EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "person_id": exited.pk,
            "state": "archived",
            "signed_at": "2026-01-01T09:00:00+08:00",
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-01-01",
                "ends_on": "2026-11-10",
            },
            "ledger_correction": {
                "contract_type": "劳动合同",
                "terms": {
                    "term_type": "fixed",
                    "starts_on": "2026-01-01",
                    "ends_on": "2027-10-31",
                },
            },
        }
    )
    deleted_during_exit = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": exited.pk,
            "state": "archived",
            "signed_at": "2026-01-01T09:00:00+08:00",
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "ledger_deleted": True,
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-01-01",
                "ends_on": "2027-12-31",
            },
        }
    )
    _make_applied_change(
        exited,
        change_type="RESIGNATION",
        effective_dt=datetime(2026, 11, 22, 0, 0, tzinfo=BJ),
    )
    contract_exit.terminate_main_contracts_for_exit(
        exited, effective_on=date(2026, 11, 22), change_id=913, reason="离职生效"
    )
    corrected_contract.refresh_from_db()
    assert (
        contract_execution(
            "signed", _ledger_facts(corrected_contract).get("terms"), today=date(2026, 12, 1)
        )["state"]
        == "terminated"
    )

    # 离职后从回收站恢复的主合同同样自动补齐离职终止边界
    settings.HR_ONBOARDING_ENABLED = True
    set_historical_contract_deleted(
        admin,
        deleted_during_exit.pk,
        deleted=False,
        reason="误删恢复",
        expected_revision=0,
    )
    deleted_during_exit.refresh_from_db()
    assert (
        contract_execution(
            "signed", _ledger_facts(deleted_during_exit).get("terms"), today=date(2026, 12, 1)
        )["state"]
        == "terminated"
    )


def test_p1_15_expired_policy_and_disabled_type_do_not_starve_or_fail_applied_jobs(
    settings, monkeypatch
):
    """[P1-15] 授权过期策略不得阻塞其他主体恢复且不得把已 APPLIED 作业改写为 FAILED。"""
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "p115-hr-app"
    settings.FEISHU_HR_APP_SECRET = "synthetic"
    now = timezone.now()
    principal = get_user_model().objects.create_user(username="exec_principal_p115", password="x")
    tenant_a = FeishuTenant.objects.create(tenant_key="p115-t1", status="ACTIVE")
    tenant_b = FeishuTenant.objects.create(tenant_key="p115-t2", status="ACTIVE")
    comp_a = Organization.objects.create(
        organization_code="P115A", organization_name="过期策略公司", organization_type="COMPANY"
    )
    comp_b = Organization.objects.create(
        organization_code="P115B", organization_name="正常策略公司", organization_type="COMPANY"
    )
    cfg_a = FeishuSyncConfig.objects.create(
        app_id="p115-hr-app", tenant=tenant_a, company=comp_a, read_enabled=True
    )
    cfg_b = FeishuSyncConfig.objects.create(
        app_id="p115-hr-app", tenant=tenant_b, company=comp_b, read_enabled=True
    )
    resign_code = MAPPINGS["RESIGNATION"].approval_code
    transfer_code = MAPPINGS["POSITION_TRANSFER"].approval_code

    expired_policy = ApprovalExecutionPolicy.objects.create(
        config=cfg_a,
        principal=principal,
        enabled=True,
        enabled_types=["RESIGNATION"],
        started_at=now - timedelta(days=10),
        valid_until=now - timedelta(minutes=5),
    )
    active_policy = ApprovalExecutionPolicy.objects.create(
        config=cfg_b,
        principal=principal,
        enabled=True,
        enabled_types=["RESIGNATION"],
        started_at=now - timedelta(days=10),
        valid_until=now + timedelta(days=30),
    )

    applied_expired = ApprovalExecutionJob.objects.create(
        policy=expired_policy,
        config=cfg_a,
        instance_code="exp-applied",
        approval_code=resign_code,
        state="APPLIED",
        next_attempt_at=now - timedelta(minutes=2),
    )
    waiting_expired = ApprovalExecutionJob.objects.create(
        policy=expired_policy,
        config=cfg_a,
        instance_code="exp-waiting",
        approval_code=resign_code,
        state="PENDING_APPROVAL",
        next_attempt_at=now - timedelta(minutes=2),
    )
    applied_disabled_type = ApprovalExecutionJob.objects.create(
        policy=active_policy,
        config=cfg_b,
        instance_code="act-disabled-applied",
        approval_code=transfer_code,
        state="APPLIED",
        next_attempt_at=now - timedelta(minutes=2),
    )
    due_active = ApprovalExecutionJob.objects.create(
        policy=active_policy,
        config=cfg_b,
        instance_code="act-due",
        approval_code=resign_code,
        state="PENDING_APPROVAL",
        next_attempt_at=now - timedelta(seconds=10),
    )

    dispatched = []
    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay",
        dispatched.append,
    )
    recovered = recover_approval_execution_jobs(limit=2)
    assert recovered == 1
    assert dispatched == [due_active.pk]

    applied_expired.refresh_from_db()
    waiting_expired.refresh_from_db()
    applied_disabled_type.refresh_from_db()
    assert applied_expired.state == "APPLIED" and applied_expired.next_attempt_at is None
    assert (waiting_expired.state, waiting_expired.error_code) == (
        "REVIEW_REQUIRED",
        "approval_policy_expired",
    )
    assert (
        applied_disabled_type.state == "APPLIED" and applied_disabled_type.next_attempt_at is None
    )


def test_p1_16_production_settings_reject_placeholder_secret_keys(monkeypatch):
    """[P1-16] 生产配置必须拒绝空密钥与全部开发占位 DJANGO_SECRET_KEY。"""
    import erp_server.settings.base as base_settings

    original_secret = base_settings.SECRET_KEY
    try:
        monkeypatch.setenv("DJANGO_SECRET_KEY", "prod-verified-strong-secret-key-20261221-ok")
        importlib.reload(base_settings)
        import erp_server.settings.production as prod_settings

        reloaded = importlib.reload(prod_settings)
        assert reloaded.SESSION_COOKIE_SECURE is True

        for bad_key in (
            "",
            "change-me",
            "unsafe-development-key-change-before-production",
            "development-only-secret-key-change-before-production-123456",
        ):
            monkeypatch.setenv("DJANGO_SECRET_KEY", bad_key)
            importlib.reload(base_settings)
            with pytest.raises(ImproperlyConfigured):
                importlib.reload(prod_settings)
    finally:
        monkeypatch.setenv("DJANGO_SECRET_KEY", original_secret)
        importlib.reload(base_settings)


@pytest.mark.parametrize("via_snapshot", [True, False])
def test_n01_same_person_same_month_relock_after_snapshot_approval_reopen(
    prepared_case, via_snapshot
):
    """[N01] 先出试算快照再关联终审并反锁更正，同人同月重新锁账不得被原认领 409 误拦。"""
    from tests.test_monthly_salary_batch2 import MONTH
    from tests.test_salary_closing import prep

    user, _, payable, ev = prepared_case
    args = prep(user)
    ev["n01-first-approval"] = {"digest": args["digest"]}
    if via_snapshot:
        from tests.test_monthly_salary_batch2 import START

        from modules.payroll.models import PayrollCalculation
        from modules.payroll.use_cases.salary_closing import _assemble

        draft = writable_draft(START)
        calc = PayrollCalculation.objects.get(pk=args["calculation_id"])
        snap, private = _assemble(draft, lock=True)
        _seed_legacy_calculated_snapshot(
            draft, calc, snap, private, user=user, approval_ref=f"CALC-{MONTH}-V1-N01"
        )
        payroll_services.bind_salary_approval(
            user,
            month=MONTH,
            expected_revision=args["expected_revision"],
            approval_ref="n01-first-approval",
            idempotency_key=uuid4(),
        )
    else:
        payroll_services.close_salary_month(user, **args, approval_ref="n01-first-approval")

    locked = payroll_services.close_dashboard(user, month=MONTH)
    assert locked["state"] == "LOCKED"
    assert PayrollSourceClaim.objects.filter(group="insurance").exists()

    ev["n01-reopen-approval"] = {"code": "correction-approved", "digest": args["digest"]}
    payroll_services.reopen_salary_month(
        user,
        month=MONTH,
        expected_revision=locked["revision"],
        version=1,
        reason="N01 合成更正重算",
        approval_ref="n01-reopen-approval",
        idempotency_key=uuid4(),
    )
    assert not PayrollTrainingReservation.objects.filter(payable=payable).exists()

    args2 = prep(user)
    ev["n01-second-approval"] = {"digest": args2["digest"]}
    payroll_services.close_salary_month(user, **args2, approval_ref="n01-second-approval")
    assert payroll_services.close_dashboard(user, month=MONTH)["state"] == "LOCKED"


@pytest.mark.parametrize("after_reopen", [True, False])
def test_n02_withdraw_recalculated_snapshot_releases_training_hold(
    prepared_case, identity, after_reopen
):
    """[N02] 反锁重算后再生成试算快照，上游换卡撤回草稿时必须释放该快照的培训补贴占用。"""
    from tests.granular_helpers import grant_operation
    from tests.test_monthly_salary_batch2 import MONTH
    from tests.test_salary_closing import prep

    user, person, payable, ev = prepared_case
    if after_reopen:
        args = prep(user)
        ev["n02-first-approval"] = {"digest": args["digest"]}
        payroll_services.close_salary_month(user, **args, approval_ref="n02-first-approval")
        locked = payroll_services.close_dashboard(user, month=MONTH)
        ev["n02-reopen-approval"] = {"code": "correction-approved", "digest": args["digest"]}
        payroll_services.reopen_salary_month(
            user,
            month=MONTH,
            expected_revision=locked["revision"],
            version=1,
            reason="N02 反锁更正",
            approval_ref="n02-reopen-approval",
            idempotency_key=uuid4(),
        )

    from tests.test_monthly_salary_batch2 import START

    from modules.payroll.models import PayrollCalculation
    from modules.payroll.use_cases.salary_closing import _assemble

    args2 = prep(user)
    draft = writable_draft(START)
    calc = PayrollCalculation.objects.get(pk=args2["calculation_id"])
    snap, private = _assemble(draft, lock=True)
    _seed_legacy_calculated_snapshot(
        draft, calc, snap, private, user=user, approval_ref=f"CALC-{MONTH}-V{calc.version}-N02"
    )
    assert PayrollTrainingReservation.objects.filter(payable=payable).exists()

    for perm in ("view_salary_profiles", "manage_salary_profiles", "change_payroll_bank_card"):
        grant_operation(identity[1], "payroll." + perm, scope="all")
    payroll_services.switch_payroll_card(
        user,
        person.pk,
        bank_name="合成银行",
        branch_name="更正支行",
        account_number="6225888888887777",
        reason="N02 合成换卡",
    )
    assert payroll_services.close_dashboard(user, month=MONTH)["state"] == "COLLECTING"
    payable.refresh_from_db()
    assert not PayrollTrainingReservation.objects.filter(payable=payable).exists()
    assert payable.downstream_locked_at is None


@pytest.mark.parametrize("prepared_case", [("TAX",)], indirect=True)
@pytest.mark.parametrize("with_old_release", [True, False])
def test_n03_native_social_alert_blocks_trial_even_when_legacy_release_exists(
    prepared_case, settings, identity, with_old_release
):
    """[N03] 原生一期五险存在未决核对预警时，即使同月配置了旧 insurance 发布件也必须阻断算薪。"""
    from ninja.errors import HttpError
    from tests.granular_helpers import grant_operation
    from tests.test_monthly_salary_batch2 import MONTH, START
    from tests.test_p0_payroll_guards import VALID_ID_FULL, _build_cq16_xlsx
    from tests.test_salary_closing import prep

    from modules.payroll.models import PayrollPersonProfile, PayrollSocialSecurityProfile
    from modules.payroll.use_cases.payroll_identity import save_person_identity
    from modules.payroll.use_cases.social_security import confirmed_social_security_release

    user, person, _, _ = prepared_case
    if not with_old_release:
        settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH].pop("insurance", None)
    for code in (
        "manage_social_security",
        "view_social_security",
        "manage_salary_profiles",
        "view_salary_profiles",
    ):
        grant_operation(identity[1], "payroll." + code, scope="all")
    save_person_identity(person_id=person.pk, id_number=VALID_ID_FULL, actor=user)
    entity = PayrollPersonProfile.objects.get(person=person).payroll_entity
    PayrollSocialSecurityProfile.objects.create(
        person=person,
        payroll_entity=entity,
        city="重庆",
        start_month=START,
        contribution_base=5000,
        status="INSURED",
    )
    payroll_services.set_tax_waiver(
        user,
        month=MONTH,
        person_id=person.pk,
        reason="N03 合成税额豁免",
        authority_ref="n03-waiver",
        active=True,
        expected_revision=payroll_services.close_dashboard(user, month=MONTH)["revision"],
        idempotency_key=uuid4(),
    )
    book = _build_cq16_xlsx(
        [
            [
                "合成错名",
                "居民身份证",
                VALID_ID_FULL,
                "合成社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-12-01",
                "2026-12-31",
                5000,
                5000,
                0.08,
                400,
            ]
        ]
    )
    res = payroll_services.confirm_social_payment_import(
        user,
        payroll_entity_id=entity.pk,
        default_month=MONTH,
        files=[("2026-12-重庆五险.xlsx", book)],
    )
    assert res["reconciled_alert_count"] > 0
    assert confirmed_social_security_release(month=START)["state"] == "NOT_PUBLISHED"
    social = payroll_services.confirmed_social_for_monthly_salary(
        month=START, person_ids=[person.pk]
    )
    assert social["state"] == "NOT_PUBLISHED"
    with pytest.raises(HttpError) as exc:
        prep(user)
    assert exc.value.status_code == 409


def test_n09_adding_current_month_contract_invalidates_stale_bank_export(
    identity, settings, monkeypatch
):
    """[N09] 试算完成后补录当月新主合同，草稿必须撤回 COLLECTING 并阻止旧批次继续导出银行文件。"""
    from ninja.errors import HttpError
    from tests.test_monthly_salary_batch2 import MONTH
    from tests.test_payroll_entity_and_close_guards import (
        confirm,
        fund,
        register_historical_contract,
        setup_person,
        tax_file,
    )
    from tests.test_salary_closing import prep

    from modules.payroll.use_cases import salary_closing as sc

    user, person, version = setup_person(identity, settings, create_default=False)
    target = PayrollEntity.objects.create(code="SYN-N09-NEW", name="合成乙公司N09")
    confirm(user, version.payroll_entity, fund(person, 120))
    confirm(
        user,
        version.payroll_entity,
        tax_file(
            "B1", rows=[(person.name, "PASSSYNTH9", "10.00")], entity=version.payroll_entity_id
        ),
    )
    args = prep(user)
    assert payroll_services.close_dashboard(user, month=MONTH)["state"] == "CALCULATED"

    register_historical_contract(identity, settings, person, target.name, date(2026, 12, 10))
    assert payroll_services.close_dashboard(user, month=MONTH)["state"] == "COLLECTING"
    monkeypatch.setattr(
        sc,
        "_verify",
        lambda *a, **kw: {
            "application": "finance",
            "app_id": "syn-app",
            "tenant_key": "syn-tenant",
            "definition_code": "salary-approved",
            "serial_number": "SN-N09",
            "approved_at": timezone.now().isoformat(),
            "month": MONTH,
            "digest": args["digest"],
        },
    )
    with pytest.raises(HttpError) as exc:
        payroll_services.payslips.request_export(
            user,
            month=MONTH,
            entity_id=version.payroll_entity_id,
            calculation_id=args["calculation_id"],
            approval_ref="n09-stale-approval",
            kind="BANK",
            formal=True,
            idempotency_key=uuid4(),
        )
    assert exc.value.status_code == 409


@pytest.mark.parametrize("role", ["read", "prepare", "lock_unlisted", "authorized"])
def test_n10_approval_link_enforces_same_lock_permission_and_operator_allowlist(
    prepared_case, settings, role
):
    """[N10] 关联终审自动锁账入口与直接锁账入口必须执行一致的 LOCK 权限与执行人名单校验。"""
    from tests.granular_helpers import create_ready_actor, grant_operation
    from tests.test_monthly_salary_batch2 import MONTH
    from tests.test_salary_closing import prep

    from modules.annotation.tests.test_scheduling_workspace import authenticated_client

    owner, _, _, evidence = prepared_case
    args = prep(owner)
    evidence["n10-terminal"] = {"digest": args["digest"]}
    user, employee = create_ready_actor(settings, suffix=f"n10-{role}")
    grant_operation(employee, "payroll.view_monthly_salary_trial")
    if role == "prepare":
        grant_operation(employee, "payroll.prepare_monthly_salary")
    if role in ("lock_unlisted", "authorized"):
        grant_operation(employee, "payroll.lock_monthly_salary")
    if role == "authorized":
        settings.PAYROLL_CLOSE_CONFIG["lock_user_ids"].append(user.pk)

    client = authenticated_client(user)
    if role != "authorized":
        direct = client.post(
            "/api/v1/payroll/closing/lock",
            data={**args, "approval_ref": "n10-terminal"},
            content_type="application/json",
        )
        assert direct.status_code == 403
        assert payroll_services.close_dashboard(owner, month=MONTH)["state"] == "CALCULATED"

    link_res = client.post(
        "/api/v1/payroll/closing/approval-link",
        data={
            "month": MONTH,
            "expected_revision": args["expected_revision"],
            "approval_ref": "n10-terminal",
            "idempotency_key": str(uuid4()),
        },
        content_type="application/json",
    )
    final_state = payroll_services.close_dashboard(owner, month=MONTH)["state"]
    if role == "authorized":
        assert (link_res.status_code, final_state) == (200, "LOCKED")
    else:
        assert (link_res.status_code, final_state) == (403, "CALCULATED")


def test_n11_subsidy_eligibility_handles_missing_current_assignment_without_field_error(identity):
    """[N11] 补贴资格扫描遇到无当前有效主任职的人员时不得因 work_location_ref 抛出 FieldError。"""
    from tests.granular_helpers import grant_operation

    user, actor_person, company = identity
    grant_operation(actor_person, "payroll.view_subsidy_ledgers", scope="all")
    Person.objects.create(
        company=company,
        employee_no="N11-NO-ASSIGN",
        name="无当前任职测试员",
        person_type="INTERNAL",
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        hire_date=date(2026, 10, 1),
    )
    overview = payroll_services.subsidy_ledgers_overview(user, month="2026-11")
    assert overview["month"] == "2026-11"


def test_s20_partial_transfer_version_preserves_existing_pam_amounts(identity, settings):
    """[S20] 调岗接口省略 P/A/M 金额时继承当前生效标准，不得清零；显式传 0 仍生效。"""
    from tests.granular_helpers import grant_operation
    from tests.test_monthly_salary_batch2 import START
    from tests.test_payroll_entity_and_close_guards import setup_person

    from modules.annotation.tests.test_scheduling_workspace import authenticated_client

    user, person, v1 = setup_person(identity, settings, create_default=False)
    v1.refresh_from_db()
    for perm in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(identity[1], "payroll." + perm, scope="all")
    target = PayrollEntity.objects.create(code="SYN-S20-NEW", name="合成调岗乙公司")
    client = authenticated_client(user)

    # 1) HTTP 接口省略 P/A/M 必须被 422 拒收，绝不静默写成 0.00
    res = client.post(
        f"/api/v1/payroll/profiles/{person.pk}/versions",
        data={
            "expected_version": v1.profile.version,
            "change_type": "TRANSFER",
            "effective_from": START.isoformat(),
            "payroll_entity_id": target.pk,
            "reason": "S20 仅变更发薪主体",
        },
        content_type="application/json",
    )
    assert res.status_code == 422

    # 2) 服务层局部变更（省略 P/A/M）继承当前生效标准，绝不清零
    payroll_services.create_payroll_profile_version(
        user,
        person.pk,
        effective_from=START,
        change_type="TRANSFER",
        expected_version=v1.profile.version,
        payroll_entity_id=target.pk,
        reason="S20 服务层仅变更发薪主体",
    )
    v2 = PayrollProfileVersion.objects.get(profile=v1.profile, effective_from=START)
    assert (v2.p_amount, v2.a_amount, v2.m_amount) == (v1.p_amount, v1.a_amount, v1.m_amount)
    assert (v2.p_unit, v2.a_unit, v2.m_unit) == (v1.p_unit, v1.a_unit, v1.m_unit)
    assert v2.payroll_entity_id == target.pk

    # 3) 显式传入 0.00 时应尊重显式赋值
    v1.profile.refresh_from_db()
    payroll_services.create_payroll_profile_version(
        user,
        person.pk,
        effective_from=date(2027, 1, 1),
        change_type="MANUAL_ADJUSTMENT",
        expected_version=v1.profile.version,
        a_amount=Decimal("0.00"),
        m_amount=Decimal("0.00"),
        reason="S20 显式取消补贴",
    )
    v3 = PayrollProfileVersion.objects.get(profile=v1.profile, effective_from=date(2027, 1, 1))
    assert (v3.p_amount, v3.a_amount, v3.m_amount) == (
        v2.p_amount,
        Decimal("0.00"),
        Decimal("0.00"),
    )


def test_s06_backdated_version_inherits_prior_version_not_future_head(identity, settings):
    """[S06] 补录历史变动省略主体/税类/线路时按生效日继承前一版本，不得继承未来头部。"""
    from tests.granular_helpers import grant_operation
    from tests.test_monthly_salary_batch2 import START
    from tests.test_payroll_entity_and_close_guards import setup_person

    user, person, v1 = setup_person(identity, settings, create_default=False)
    v1.refresh_from_db()
    for perm in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(identity[1], "payroll." + perm, scope="all")
    future_entity = PayrollEntity.objects.create(code="SYN-S06-FUT", name="未来乙公司S06")
    prof = PayrollPersonProfile.objects.get(person=person)
    payroll_services.create_payroll_profile_version(
        user,
        person.pk,
        effective_from=date(2027, 1, 1),
        change_type="MANUAL_ADJUSTMENT",
        expected_version=prof.version,
        payroll_entity_id=future_entity.pk,
        tax_type="NON_CONTINUOUS_LABOR",
        salary_line="FUNCTIONAL",
        p_amount=Decimal("9000.00"),
        reason="S06 预设次年版本",
    )
    prof.refresh_from_db()
    payroll_services.create_payroll_profile_version(
        user,
        person.pk,
        effective_from=START,
        change_type="MANUAL_ADJUSTMENT",
        expected_version=prof.version,
        p_amount=Decimal("7000.00"),
        reason="S06 补录12月调薪",
    )
    back = PayrollProfileVersion.objects.get(profile=prof, effective_from=START)
    assert back.effective_to == date(2026, 12, 31)
    assert (back.payroll_entity_id, back.tax_type, back.salary_line) == (
        v1.payroll_entity_id,
        v1.tax_type,
        v1.salary_line,
    )


def test_s07_raise_only_version_preserves_latest_main_contract_entity(identity, settings):
    """[S07] 月中换新主合同后仅调薪（省略主体），发薪底表仍须归属新合同主体。"""
    from tests.granular_helpers import grant_operation
    from tests.test_payroll_entity_and_close_guards import (
        confirm,
        fund,
        register_historical_contract,
        setup_person,
        tax_file,
    )
    from tests.test_salary_closing import prep

    user, person, v1 = setup_person(identity, settings, create_default=False)
    v1.refresh_from_db()
    for perm in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(identity[1], "payroll." + perm, scope="all")
    target = PayrollEntity.objects.create(code="SYN-S07-HIST", name="合同乙公司S07")
    register_historical_contract(identity, settings, person, target.name, date(2026, 12, 10))
    prof = PayrollPersonProfile.objects.get(person=person)
    payroll_services.create_payroll_profile_version(
        user,
        person.pk,
        effective_from=date(2026, 12, 16),
        change_type="MANUAL_ADJUSTMENT",
        expected_version=prof.version,
        p_amount=Decimal("7000.00"),
        reason="S07 仅调薪不改主体",
    )
    confirm(user, v1.payroll_entity, fund(person, 120))
    confirm(
        user,
        v1.payroll_entity,
        tax_file("B1", rows=[(person.name, "PASSSYNTH9", "10.00")], entity=v1.payroll_entity_id),
    )
    from modules.payroll.models import PayrollCalculation

    args = prep(user)
    row = PayrollCalculation.objects.get(pk=args["calculation_id"]).snapshot["rows"][0]
    bank = row["settlement_allocations"]["BANK"]
    assert len(bank) == 1 and bank[0]["entity_id"] == target.pk


def test_s08_backdated_line_change_preserves_subsequent_version_segments(identity, settings):
    """[S08] 补录历史异线路版本后，必须重建后续版本的线路分段，不得把次月考勤线路误判为旧月线路。"""
    from tests.granular_helpers import grant_operation
    from tests.test_payroll_entity_and_close_guards import setup_person

    from modules.payroll.use_cases.attendance_fusion import _segments_for_month

    user, person, _ = setup_person(identity, settings, create_default=False)
    for perm in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(identity[1], "payroll." + perm, scope="all")

    def add_ver(eff_date: date, line: str):
        prof = PayrollPersonProfile.objects.get(person=person)
        payroll_services.create_payroll_profile_version(
            user,
            person.pk,
            effective_from=eff_date,
            change_type="MANUAL_ADJUSTMENT",
            expected_version=prof.version,
            salary_line=line,
            p_amount=Decimal("7000.00"),
            reason="S08 线路调薪",
        )

    add_ver(date(2027, 1, 1), "PROJECT")
    add_ver(date(2026, 12, 1), "FUNCTIONAL")
    prof = PayrollPersonProfile.objects.get(person=person)
    jan_ver = payroll_services.payroll_profile_detail(user, person.pk, as_of=date(2027, 1, 1))[
        "as_of_version"
    ]
    jan_segments = _segments_for_month(
        prof,
        date(2027, 1, 1),
        date(2027, 1, 31),
        list(prof.line_segments.order_by("effective_from")),
    )
    dec_segments = _segments_for_month(
        prof,
        date(2026, 12, 1),
        date(2026, 12, 31),
        list(prof.line_segments.order_by("effective_from")),
    )
    assert [seg["salary_line"] for seg in dec_segments] == ["FUNCTIONAL"]
    assert [seg["salary_line"] for seg in jan_segments] == [jan_ver["salary_line"]] == ["PROJECT"]


def test_s15_reimporting_resigned_attendance_invalidates_preview_and_version(identity):
    """[S15] 二次补导离职考勤须递增周期版本并清除旧融合预览，禁止旧版本直接封存。"""
    from ninja.errors import HttpError
    from tests.granular_helpers import grant_operation

    from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
    from modules.payroll.models import PayrollAttendanceCycle, PayrollAttendanceFusionRow

    user, actor_person, company = identity
    grant_operation(actor_person, "payroll.view_attendance_fusion", scope="all")
    grant_operation(actor_person, "payroll.manage_attendance_fusion", scope="all")
    resigned = Person.objects.create(
        company=company,
        employee_no="MCE-S15-01",
        name="离职补导测试员",
        person_type="INTERNAL",
        employment_type="FULL_TIME",
        employment_status=Person.EmploymentStatus.LEFT,
        hire_date=date(2026, 1, 1),
    )
    entity = PayrollEntity.objects.create(code="SYN-S15-ENT", name="合成S15主体")
    PayrollPersonProfile.objects.create(
        person=resigned,
        payroll_entity=entity,
        salary_line="FUNCTIONAL",
    )
    ds = HolidayCalendarDataset.objects.create(
        year=2026, digest="s15" + "0" * 61, source_url="https://example.invalid", papers=[], days=[]
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=date(2026, 11, d),
                is_working_day=d <= 21,
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                source="HOLIDAY_CN",
                dataset=ds,
                updated_by=user,
            )
            for d in range(1, 31)
        ]
    )

    def upload(days: str):
        csv_text = f"员工编号,姓名,工作日出勤天数\n{resigned.employee_no},{resigned.name},{days}\n"
        csv_bytes = csv_text.encode()
        return payroll_services.import_resigned_functional_attendance(
            user, month="2026-11", filename=f"resigned-{days}.csv", raw_bytes=csv_bytes
        )

    assert upload("10")["matched_count"] == 1
    preview = payroll_services.build_attendance_fusion(user, month="2026-11")
    assert PayrollAttendanceFusionRow.objects.get(person=resigned).total_attendance_days == Decimal(
        "10"
    )

    assert upload("20")["matched_count"] == 1
    cycle = PayrollAttendanceCycle.objects.get(month=date(2026, 11, 1))
    assert cycle.version > preview["version"]
    assert cycle.fusion_generated_at is None

    with pytest.raises(HttpError) as old_ver_exc:
        payroll_services.seal_attendance_cycle(
            user, month="2026-11", expected_version=preview["version"]
        )
    assert old_ver_exc.value.status_code == 409

    with pytest.raises(HttpError) as no_preview_exc:
        payroll_services.seal_attendance_cycle(
            user, month="2026-11", expected_version=cycle.version
        )
    assert no_preview_exc.value.status_code == 409


def test_f01_and_f02_finance_approval_stale_detail_and_zero_end_time_withdrawal(
    config, finance, monkeypatch
):
    """[F01/F02] 更早的通过详情不得回写扩大待付金额，且结束时间为 0 的撤销不得被旧通过重开待付。"""
    from tests.test_finance_approval_records import facts, observe, source

    from modules.integration import services as integration

    # F01: 3000 时点 120.00 已通过 -> 1000 时点 1200.00 迟到详情不得覆盖
    job1 = observe(instance="fin-f01-inst", event_id="evt-f01-1", version=3000)
    source(monkeypatch, facts("120.00", source_end_time=3000))
    integration.process_finance_approval_read_job(job1.pk)
    row1 = job1.record
    row1.refresh_from_db()
    assert integration.finance_approval_payment_summary(finance)["unpaid_amount"] == "120.00"

    retry1 = integration.retry_finance_approval_read(
        finance, row1.pk, {"version": row1.version, "idempotency_key": "f01-stale-retry"}
    )
    source(monkeypatch, facts("1200.00", source_end_time=1000))
    integration.process_finance_approval_read_job(retry1["id"])
    row1.refresh_from_db()
    assert row1.approved_amount == Decimal("120.00")
    assert row1.conclusion == "APPROVED"
    assert integration.finance_approval_payment_summary(finance)["unpaid_amount"] == "120.00"

    # F02: 已通过 1000 -> 撤销详情 source_end_time=0 -> 旧通过 1000 不得恢复待付
    job2 = observe(instance="fin-f02-inst", event_id="evt-f02-1", version=1000)
    source(monkeypatch, facts("500.00", source_end_time=1000))
    integration.process_finance_approval_read_job(job2.pk)
    row2 = job2.record
    for key, detail in [
        ("f02-withdraw", facts(conclusion="REVERTED", approved_amount=None, source_end_time=0)),
        ("f02-stale", facts("500.00", source_end_time=1000)),
    ]:
        row2.refresh_from_db()
        act = integration.retry_finance_approval_read(
            finance, row2.pk, {"version": row2.version, "idempotency_key": key}
        )
        source(monkeypatch, detail)
        integration.process_finance_approval_read_job(act["id"])
        row2.refresh_from_db()
        assert row2.conclusion == "REVERTED"
    assert integration.finance_approval_payment_summary(finance)["unpaid_amount"] == "120.00"
