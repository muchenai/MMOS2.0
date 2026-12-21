"""存量核心 P1 第 4 批（人事、合同签署与审批 H01 / R22-R26）定向回归测试。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest
from django.core.files.storage import default_storage
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter
from tests.granular_helpers import grant_operation

from modules.hr import services
from modules.hr.historical_contract_schemas import HistoricalContractUpdateInput
from modules.hr.models import (
    ContractRenewal,
    EmploymentContract,
    OnboardingSigningReceipt,
    Person,
    PersonnelChange,
    RenewalSigningAttempt,
    Resignation,
)
from modules.hr.tests.test_contract_renewals import _actor
from modules.hr.tests.test_formal_onboarding_registration import (
    activate,
    materials,
    prepare,
)
from modules.hr.tests.test_formal_onboarding_registration import (
    formal_case as formal_case,  # noqa: F401
)
from modules.hr.tests.test_renewal_execution import execution as execution  # noqa: F401
from modules.hr.use_cases import contract_exit
from modules.hr.use_cases.historical_contracts import effective_signed_main_contract_types
from modules.integration.direct_contract_types import (
    DirectContractPreparation,
    DirectContractResult,
)
from modules.integration.feishu.approval_client import FeishuApprovalClient
from test_approval_execution_engine import execution as approval_exec  # noqa: F401
from test_approval_execution_engine import job_for, run
from test_approval_inbox import approval_config  # noqa: F401
from test_approval_lifecycle_pipeline import pipeline  # noqa: F401

pytestmark = pytest.mark.django_db
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _blank_pdf() -> bytes:
    buf = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=120, height=120)
    writer.write(buf)
    return buf.getvalue()


def test_h01_revoked_renewal_conflict_does_not_enter_signed_or_effective_projection(execution):
    """[H01] 续签确认撤销后再收到签署结果，只留冲突痕迹，不转签或入台账投影。"""
    _, person, record, provider = execution

    # 1) 发起续签任务，当前签署中
    provider.completed = False
    provider.status = "signing"
    assert services.process_renewal_signing(record.pk, provider=provider)["state"] == "PROCESSED"
    attempt = RenewalSigningAttempt.objects.get()
    assert attempt.state == "LAUNCHED"

    # 2) 不续签流程确认撤销，任务转入 REVOKED、合同转入 terminated、续签单转入 不续签
    record.refresh_from_db()
    record.details = {
        **record.details,
        "non_renewal_request": {"requested_at": timezone.now().isoformat(), "reason": "双方不续签"},
    }
    record.save(update_fields=["details", "updated_at"])
    provider.status = "revoked"
    assert services.process_renewal_signing(record.pk, provider=provider)["state"] == "PROCESSED"

    attempt.refresh_from_db()
    record.refresh_from_db()
    contract = EmploymentContract.objects.get(pk=attempt.contract_id)
    assert attempt.state == "REVOKED"
    assert record.details["stage"] == "不续签"
    assert contract.details["state"] == "terminated"

    # 3) 即使供应商后续返回 task_completed=True，也不得改写为已签署、归档或进入有效合同投影
    provider.completed = True
    provider.status = "task_finished"
    assert (
        services.process_renewal_signing(
            record.pk, provider=provider, attempt_id=attempt.pk, followup_only=True
        )["state"]
        == "PROCESSED"
    )

    attempt.refresh_from_db()
    record.refresh_from_db()
    contract.refresh_from_db()
    assert attempt.state == "REVOKED"
    assert attempt.issue == "terminal_result_conflict"
    assert record.details["stage"] == "不续签"
    assert contract.details["state"] == "terminated"
    assert contract.details["terminal_result_conflict"] is True
    assert contract.details.get("signed_at") is None
    assert contract.details.get("pdf_path") is None
    assert contract_exit._signed(contract) is False

    # 仅保留该续签合同（移除其他已有合同）验证主合同有效投影不含此冲突合同
    EmploymentContract.objects.exclude(pk=contract.pk).delete()
    as_of = date.fromisoformat(contract.details["terms"]["starts_on"])
    assert effective_signed_main_contract_types([person.pk], as_of=as_of) == {person.pk: set()}


def test_r22_late_renewal_receipt_after_rehire_terminates_prior_tenure_contract_only(execution):
    """[R22] 16日续签、17日离职、18日复聘后，迟到回执仅终止旧任期合同，不误杀新合同。"""
    _, person, record, provider = execution

    # 明确旧任期续签起始日为 2026-11-16
    record.details = {
        **record.details,
        "renewal_starts_on": "2026-11-16",
        "renewal_ends_on": "2027-11-15",
    }
    record.save(update_fields=["details", "updated_at"])

    # 1) 发起旧任期续签任务
    provider.completed = False
    provider.status = "signing"
    assert services.process_renewal_signing(record.pk, provider=provider)["state"] == "PROCESSED"
    attempt = RenewalSigningAttempt.objects.get()

    # 2) 员工 2026-11-17 离职生效，随后 2026-11-18 同档复聘回在职（EMPLOYED）
    Resignation.objects.create(
        person=person,
        last_working_date=date(2026, 11, 17),
        status="APPLIED",
    )
    person.employment_status = Person.EmploymentStatus.EMPLOYED
    person.hire_date = date(2026, 11, 18)
    person.save(update_fields=["employment_status", "hire_date", "updated_at"])

    post_rehire_contract = EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "person_id": person.pk,
            "state": "archived",
            "signed_at": "2026-11-18T09:00:00+08:00",
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-11-18",
                "ends_on": "2027-11-17",
                "revision": 1,
            },
        }
    )

    # 3) 此时旧任期（16 日签署）的迟到续签完成结果到达
    signed_day16 = datetime(2026, 11, 16, 15, 0, tzinfo=SHANGHAI)

    def _late_day16_result(task_id):
        return DirectContractResult(
            task_id,
            provider.context["person"]["id"],
            provider.context["renewal"]["reference"],
            "task_finished",
            signed_day16,
            "RENEWED-DAY16",
            True,
            "测试签约公司",
        )

    provider.read_result = _late_day16_result
    assert (
        services.process_renewal_signing(
            record.pk, provider=provider, attempt_id=attempt.pk, followup_only=True
        )["state"]
        == "PROCESSED"
    )

    old_renewal_contract = EmploymentContract.objects.get(pk=attempt.contract_id)
    assert old_renewal_contract.details["terms"]["termination_effective_on"] == "2026-11-18"
    assert (
        old_renewal_contract.details["terms"]["termination_source"]
        == contract_exit.EXIT_SOURCE_LATE_SIGNATURE
    )
    assert old_renewal_contract.details["exit_link"]["state"] == "applied"

    # 4) 对照：复聘当日开始的新合同不受前一段离职影响
    outcome = contract_exit.apply_late_signature_exit(
        post_rehire_contract, person_id=person.pk, reason="复聘新合同对照复核"
    )
    assert outcome is None
    post_rehire_contract.refresh_from_db()
    assert "termination_effective_on" not in post_rehire_contract.details["terms"]


def test_r23_exited_formal_onboarding_with_verified_receipt_archives_without_reemploying(
    formal_case, django_capture_on_commit_callbacks, monkeypatch
):
    """[R23] 正式候选人凭已核签回执在离职后首次收到直签完成结果，须归档并终止且维持 LEFT。"""
    _, row, candidate, _ = formal_case
    with django_capture_on_commit_callbacks(execute=True):
        prepare(formal_case)
        materials(formal_case)
        activate(formal_case)
    row.refresh_from_db()
    person = Person.objects.get(pk=row.person_id)

    pdf_bytes = _blank_pdf()

    class _FakeDirectProvider:
        def __init__(self):
            self.result = None

        def prepare(self, onboarding_id):
            assert onboarding_id == row.pk
            return DirectContractPreparation(
                person_id=person.pk,
                account_activated=True,
                materials_ready=True,
                configuration_verified=True,
                existing_task=False,
                template_payload={"signTemplateId": "tpl-r23"},
                contract_type="劳动合同",
            )

        def launch(self, payload):
            return "task-r23"

        def read_result(self, task_id):
            assert task_id == "task-r23"
            return self.result

        def read_signed_pdf(self, task_id):
            assert task_id == "task-r23"
            return pdf_bytes

    fake_provider = _FakeDirectProvider()
    monkeypatch.setattr(
        "modules.integration.services.get_direct_contract_provider", lambda: fake_provider
    )

    # 1) 发起直签任务（formal_case 屏蔽了 celery delay，直接同步触发发起）
    fake_provider.result = None
    assert services.process_direct_onboarding_contract(row.pk) == "launched"
    row.refresh_from_db()
    contract = EmploymentContract.objects.get(pk=row.details["direct_contract_id"])
    assert contract.details["state"] == "launched"
    assert contract.details["task_id"] == "task-r23"

    # 2) 已存在同任务的已核验签署回执，随后人员离职生效（LEFT + INACTIVE）
    now = timezone.now()
    OnboardingSigningReceipt.objects.create(
        onboarding=row,
        source_record_key="r23-receipt-key",
        task_id="task-r23",
        candidate_source_key=candidate.source_key,
        employee_no=candidate.details["employee_no"],
        recruitment_number=row.details["recruitment_number"],
        state="signed",
        observed_at=now - timedelta(days=2),
        applied_at=now - timedelta(days=2),
    )
    exit_day = timezone.localdate() - timedelta(days=1)
    Resignation.objects.create(
        person=person,
        last_working_date=exit_day,
        status="APPLIED",
    )
    person.employment_status = Person.EmploymentStatus.LEFT
    person.status = "INACTIVE"
    person.save(update_fields=["employment_status", "status", "updated_at"])

    # 3) 首次直签完成结果迟到到达（签署日不晚于离职日）-> 正常归档并终止，人员维持 LEFT
    signed_before_exit = datetime(
        exit_day.year, exit_day.month, exit_day.day, 10, 0, tzinfo=SHANGHAI
    ) - timedelta(days=1)
    fake_provider.result = DirectContractResult(
        task_id="task-r23",
        person_id=person.pk,
        reference=contract.details["reference"],
        raw_status="已完成",
        completed_at=signed_before_exit,
        contract_number="R23-ARCHIVED-01",
        task_completed=True,
    )

    outcome = services.process_direct_onboarding_contract(row.pk)
    assert outcome == "archived"

    contract.refresh_from_db()
    person.refresh_from_db()
    assert contract.details["state"] == "archived"
    assert contract.details["contract_number"] == "R23-ARCHIVED-01"
    assert default_storage.exists(contract.details["pdf_path"])
    assert (
        contract.details["terms"]["termination_effective_on"]
        == (exit_day + timedelta(days=1)).isoformat()
    )
    assert person.employment_status == Person.EmploymentStatus.LEFT
    assert person.status == "INACTIVE"


def test_r24_clearing_signed_at_on_completed_renewal_replacement_is_blocked(settings, tmp_path):
    """[R24] 已关联完成续签替代的历史合同禁止清空 signed_at；保留签署时间修改其他字段仍正常放行。"""
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    }
    settings.MEDIA_ROOT = tmp_path
    actor, person = _actor(settings, suffix="r24-historical")
    grant_operation(person, "hr.view_employmentcontract")
    grant_operation(person, "hr.change_employmentcontract")
    grant_operation(person, "hr.view_employmentcontract_original")

    original = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "contract_number": "ORIG-R24",
            "signed_at": "2025-11-01T09:00:00+08:00",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2025-11-01",
                "ends_on": "2026-10-31",
                "replacement_effective_on": "2026-11-01",
            },
        }
    )
    replacement = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "contract_number": "REPL-R24",
            "signed_at": "2026-10-25T10:00:00+08:00",
            "replaces_contract_id": original.pk,
            "replacement_effective_on": "2026-11-01",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-11-01",
                "ends_on": "2027-10-31",
            },
        }
    )
    ContractRenewal.objects.create(
        status="ACTIVE",
        details={
            "person_id": person.pk,
            "stage": "已完成",
            "original_contract_id": original.pk,
            "new_contract_id": replacement.pk,
        },
    )

    # 1) 尝试清空 signed_at 必须被 409 拦截
    with pytest.raises(HttpError) as exc:
        services.update_historical_contract(
            actor,
            replacement.pk,
            HistoricalContractUpdateInput(
                expected_revision=0,
                contract_type="劳动合同",
                contract_number="REPL-R24",
                contract_form="",
                affiliation="",
                term_type="fixed",
                starts_on=date(2026, 11, 1),
                ends_on=date(2027, 10, 31),
                signed_at=None,
                reason="误清空签署时间",
            ),
            None,
        )
    assert exc.value.status_code == 409
    replacement.refresh_from_db()
    assert replacement.details["signed_at"] == "2026-10-25T10:00:00+08:00"

    # 2) 保留 signed_at 更正合同编号仍可正常提交
    updated = services.update_historical_contract(
        actor,
        replacement.pk,
        HistoricalContractUpdateInput(
            expected_revision=0,
            contract_type="劳动合同",
            contract_number="REPL-R24-FIXED",
            contract_form="",
            affiliation="",
            term_type="fixed",
            starts_on=date(2026, 11, 1),
            ends_on=date(2027, 10, 31),
            signed_at=datetime(2026, 10, 25, 10, 0, tzinfo=SHANGHAI),
            reason="更正编号并保留签署时间",
        ),
        None,
    )
    assert updated["id"] == replacement.pk
    replacement.refresh_from_db()
    assert replacement.details["contract_number"] == "REPL-R24-FIXED"


def test_r25_transient_pending_poll_keeps_waiting_resignation_plan_intact(
    approval_exec,  # noqa: F811
    monkeypatch,
):
    """[R25] WAITING 离职计划复核瞬时读到 PENDING，须转可重试异常，不得撤销计划。"""
    job = run(job_for(approval_exec))
    assert job.state == "WAITING", job.error_code
    change = PersonnelChange.objects.get()
    assert change.status == "WAITING"

    approved_detail = approval_exec["remote"]["detail"]
    stale_pending = replace(approved_detail, status="PENDING", reverted=False)

    clock = [job.next_attempt_at]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])

    # 1) 瞬时读到 PENDING -> 视为详情未同步，标记可重试 FAILED，WAITING 离职计划保持完好
    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", lambda *a: stale_pending)
    job = run(job)
    change.refresh_from_db()
    assert job.state == "FAILED"
    assert job.error_code == "approval_detail_not_current"
    assert job.next_attempt_at is not None
    assert change.status == "WAITING"

    # 2) 重试读回 APPROVED -> 恢复 WAITING
    clock[0] = job.next_attempt_at
    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", lambda *a: approved_detail)
    job = run(job)
    change.refresh_from_db()
    assert job.state == "WAITING", job.error_code
    assert change.status == "WAITING"

    # 3) 对照：真正明确的 CANCELED 才会撤销 WAITING 计划
    clock[0] = job.next_attempt_at
    canceled_detail = replace(approved_detail, status="CANCELED", reverted=False)
    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", lambda *a: canceled_detail)
    job = run(job)
    change.refresh_from_db()
    assert job.state == "CANCELED"
    assert change.status == "CANCELED"


def test_r26_rearchiving_renewal_with_blank_contract_number_preserves_verified_metadata(execution):
    """[R26] 续签归档重试时二次回查缺少编号/主体，不得清空此前已核验的编号与主体。"""
    _, _, record, provider = execution

    completed_at = timezone.now() - timedelta(minutes=1)
    state = {"number": "RENEWED-VERIFIED-01", "company": "测试签约公司"}

    def _dynamic_result(task_id):
        return DirectContractResult(
            task_id,
            provider.context["person"]["id"],
            provider.context["renewal"]["reference"],
            "task_finished",
            completed_at,
            state["number"],
            True,
            state["company"],
        )

    provider.read_result = _dynamic_result
    provider.download_fails = True
    assert (
        services.process_renewal_signing(record.pk, provider=provider)["state"] == "RETRY_PENDING"
    )
    attempt = RenewalSigningAttempt.objects.get()
    contract = EmploymentContract.objects.get(pk=attempt.contract_id)
    record.refresh_from_db()
    assert contract.details["contract_number"] == "RENEWED-VERIFIED-01"
    assert contract.details["signing_company"] == "测试签约公司"
    assert record.details["contract_number"] == "RENEWED-VERIFIED-01"
    assert record.details["signing_company"] == "测试签约公司"

    # 二次重试归档时供应商回查缺少 contract_number 与 signing_company，但 PDF 下载成功
    state["number"] = None
    state["company"] = None
    provider.download_fails = False
    assert services.process_renewal_signing(record.pk, provider=provider)["state"] == "PROCESSED"

    contract.refresh_from_db()
    record.refresh_from_db()
    assert default_storage.exists(contract.details["pdf_path"])
    assert record.details["file_state"] == "已归档"
    assert contract.details["contract_number"] == "RENEWED-VERIFIED-01"
    assert contract.details["signing_company"] == "测试签约公司"
    assert record.details["contract_number"] == "RENEWED-VERIFIED-01"
    assert record.details["signing_company"] == "测试签约公司"
