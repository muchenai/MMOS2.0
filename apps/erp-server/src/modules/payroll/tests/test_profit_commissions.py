"""2.17 §7：合成非零来源贯穿经营 → 确认 → 月薪；不连业务库、不依赖网络。"""

import base64
import csv
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import DatabaseError, close_old_connections, connections, transaction
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import models as a
from modules.hr.models import Person
from modules.iam.models import User
from modules.integration.models import FinanceApprovalRecord
from modules.payroll import cli_commissions as cli
from modules.payroll import commissions_services as service
from modules.payroll import models as m
from modules.payroll.schemas_commissions import CommissionBatchOut
from modules.payroll.use_cases.commission_calculation import tier
from modules.payroll.use_cases.monthly_salary_formulas import trimmed_manager_mean

MONTH = "2026-11"
MONTH_DATE = date(2026, 11, 1)
START = date(2026, 10, 23)
END = date(2026, 10, 29)
STAMP = datetime(2026, 10, 15, 12, tzinfo=UTC)
D = Decimal
pytestmark = pytest.mark.django_db


def who(i):
    return Person.objects.create(name=f"合成人员{i}", employee_no=f"MCE-TEST-{i}")


def profile(person, entity, guarantee=None, until=None):
    p = m.PayrollPersonProfile.objects.create(
        person=person, payroll_entity=entity, salary_line="PROJECT"
    )
    return m.PayrollProfileVersion.objects.create(
        profile=p,
        version_no=1,
        effective_from=date(2026, 1, 1),
        change_type="INITIAL",
        payroll_entity=entity,
        salary_line="PROJECT",
        pm_guaranteed_performance=guarantee,
        pm_guaranteed_until=until,
    )


def add_invoice(f, face, *, day=date(2026, 11, 19), batch=None):
    inv = a.SettlementInvoice.objects.create(
        project=f.project,
        amount=face,
        invoice_no=str(uuid4()),
        issued_on=day,
        actor=f.actor,
        idempotency_key=uuid4().hex,
        status="ISSUED",
        confirmed_at=STAMP,
        confirmed_by=f.actor,
        is_tax_inclusive=True,
        is_tax_inclusive_verified=True,
        tax_rate=6,
    )
    return a.InvoiceAllocation.objects.create(invoice=inv, batch=batch or f.batch, amount=face)


def publish(f, *, rows=None, month=MONTH):
    doc = {
        "schema_version": 1,
        "state": "CONFIRMED",
        "salary_month": month,
        "source_ref": "FIN-SYN-CLOSURE",
        "rows": rows
        or [
            {
                "subject": f"acceptance:{f.batch.pk}",
                "project_id": f.project.pk,
                "period_start": str(START),
                "period_end": str(END),
                "costs": {"overage": "600", "performance": "500"},
                "basis": "逐验收财务核准底表 SYN-14",
            }
        ],
    }
    raw = json.dumps(doc, sort_keys=True).encode()
    sha = hashlib.sha256(raw).hexdigest()
    default_storage.save(f"payroll/commission-costs/{month}/{sha}.json", ContentFile(raw))
    return sha


@pytest.fixture
def case(settings):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
    f = SimpleNamespace(
        actor=User.objects.create(username="commission-synthetic", is_superuser=True)
    )
    f.pm, f.pa, f.pa2, f.qa, f.qc = [who(i) for i in range(5)]
    f.entity = m.PayrollEntity.objects.create(code="SYN-C", name="合成核算主体")
    f.profile = profile(f.pm, f.entity)
    customer = a.Customer.objects.create(customer_code="COM", customer_name="合成客户")
    f.parent = a.Project.objects.create(
        project_code="MAIN", project_name="合成主项目", customer=customer
    )
    f.project = a.Project.objects.create(
        project_code="CHILD",
        project_name="合成单项目",
        customer=customer,
        parent=f.parent,
        pm=f.pm,
        project_type="SUBPROJECT",
        is_legacy=False,
        status="OPERATING",
    )
    f.batch = a.AcceptanceBatch.objects.create(
        project=f.project,
        sequence=1,
        title="合成验收",
        amount=63600,
        tax_basis="EXCLUSIVE",
        tax_confirmed_by=f.actor,
        tax_confirmed_at=STAMP,
        period_start=START,
        period_end=END,
        recorded_by=f.actor,
        status="ACCEPTED",
    )
    f.line = add_invoice(f, 67416)
    for person, role in ((f.pa, "PA"), (f.pa2, "PA"), (f.qa, "QA")):
        link = a.ProjectRoleAssignment.objects.create(project=f.project, person=person, role=role)
        a.ProjectRoleAssignment.objects.filter(pk=link.pk).update(created_at=STAMP)
    conf = a.ProjectOutputConfiguration.objects.create(
        project=f.project, logical_source_id="verified-test", updated_by=f.actor
    )
    job = a.ProjectOutputSyncJob.objects.create(
        project=f.project,
        date_from=START,
        date_to=END,
        source_version=conf.version,
        logical_source_id=conf.logical_source_id,
        status="SUCCEEDED",
    )
    for p, qty, sampled, work in [
        (f.qa, 2, 999999, "质检"),
        (f.qc, 8, 0, "内部质检"),
        (f.pa, 50, 9999999, "标注"),
    ]:
        a.ProjectOutputFact.objects.create(
            project=f.project,
            logical_source_id=conf.logical_source_id,
            source_record_key=str(p.pk),
            business_key=str(p.pk),
            source_version=1,
            last_job=job,
            person=p,
            person_key=str(p.pk),
            work_date=START,
            work_type=work,
            confirmation_status="已确认",
            effective_quantity=qty,
            inspected_quantity=sampled,
        )
    f.report = a.OperatingWeeklyReport.objects.create(
        project=f.project,
        week_start=START,
        checked_quantity="1",
        extra_cost="900",
        subsidy="1000",
        first_submitted_at=STAMP,
        created_by=f.actor,
        idempotency_key="synth",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={
            "input_fingerprint": "a" * 64,
            "details": {"internal_cost": {"complete": True}},
            "daily": [
                {
                    "day": str(START + timedelta(days=i)),
                    "internal_cost_exact": [str(40000 if i == 0 else 0), "1"],
                }
                for i in range(7)
            ],
        },
    )
    record = FinanceApprovalRecord.objects.create(
        project=f.project,
        approval_type="PROJECT_PAYMENT",
        project_match="MATCHED",
        conclusion="APPROVED",
        approved_generation=1,
        approved_amount=2000,
    )
    a.PartTimeApprovalCost.objects.create(
        project=f.project,
        record=record,
        amount=2000,
        currency="CNY",
        cost_date=START,
        generation=1,
        source_identity={},
        source_digest="b" * 64,
    )
    a.PartTimeApprovalCostProcessing.objects.create(record=record, generation=1, state="SUCCEEDED")
    f.inputs = {
        "cost_evidence_sha256": publish(f),
        "openings": [
            {"person_id": f.pm.pk, "balance": "10000", "basis": "财务切换核定，原台账 SYN-09"}
        ],
    }
    return f


def trial(f, inputs=None, version=0, month=MONTH, key=None):
    return service.trial(
        f.actor,
        month,
        expected_version=version,
        idempotency_key=key or uuid4(),
        inputs=f.inputs if inputs is None else inputs,
    )


def confirm(f, version=1, *, key=None, month=MONTH, purpose="PROJECT"):
    return service.confirm(
        f.actor, month, purpose=purpose, expected_version=version, idempotency_key=key or uuid4()
    )


def confirm_completion(f, version, **kwargs):
    return confirm(f, version, purpose="PERFORMANCE_COMPLETION", **kwargs)


def completion(f, version, assessments, *, month=MONTH, key=None, actor=None, **extra_inputs):
    return service.trial(
        actor or f.actor,
        month,
        purpose="PERFORMANCE_COMPLETION",
        expected_version=version,
        idempotency_key=key or uuid4(),
        inputs={"assessments": assessments, **extra_inputs},
    )


def test_posted_project_can_complete_missing_and_later_salary_people_without_reposting(case):
    from modules.payroll.services import confirmed_performance_for_monthly_salary
    from modules.payroll.use_cases.monthly_salary_inputs import confirmed_source_inputs
    from modules.payroll.use_cases.monthly_salary_trial import _month_queries

    f = case
    ordinary = who(80)
    profile(ordinary, f.entity)  # 真实工资名册成员，但不在任何开票、角色、原考核或保底名单。
    cycle = m.PayrollAttendanceCycle.objects.create(
        month=MONTH_DATE, status="SEALED", sealed_at=STAMP
    )
    draft = m.MonthlyPayrollDraft.objects.create(cycle=cycle, state="CALCULATED", revision=3)
    trial(f)
    base = confirm(f)
    draft.refresh_from_db()
    assert (draft.state, draft.revision) == ("COLLECTING", 4)
    frozen = service.export_results(f.actor, MONTH)
    ledger_ids = [
        list(model.objects.order_by("pk").values_list("pk", flat=True))
        for model in (
            m.ProfitCommissionClaim,
            m.ProfitCommissionAllocation,
            m.ProfitCommissionLossEntry,
        )
    ]

    def read(*people):
        return confirmed_performance_for_monthly_salary(
            month=MONTH_DATE, person_ids=[p.pk for p in people]
        )

    assert _month_queries(MONTH_DATE)[2].filter(pk=ordinary.pk).exists()
    assert read(f.pm, ordinary)["rows"] == {f.pm.pk: {"AH": "250"}}
    staff = {
        "employee_no": ordinary.employee_no,
        "kind": "STAFF",
        "base_amount": "200",
        "factor": "0.6",
        "amount": "120",
        "basis": "已核职能考核 Q1",
    }
    v2_inputs = [
        {"person_id": f.pm.pk, "kind": "NOT_APPLICABLE", "basis": "PM 不适用职能绩效 Q2"},
        staff,
    ]
    key = uuid4()
    preview = completion(f, 1, v2_inputs, key=key)
    assert preview["can_confirm"] and preview["project_version"] == 1
    assert preview == completion(f, 1, v2_inputs, key=key)
    assert read(f.pm, ordinary)["version"] == 1 and ordinary.pk not in service.confirmed_people(
        MONTH_DATE
    )
    confirm_key = uuid4()
    with pytest.raises(HttpError, match="用途"):
        confirm(f, 2, key=confirm_key)
    assert confirm_completion(f, 2, key=confirm_key)["status"] == "CONFIRMED"
    assert confirm_completion(f, 2, key=confirm_key)["version"] == 2
    facts = read(f.pm, ordinary)
    assert facts["version"] == 2 and facts["rows"] == {
        f.pm.pk: {"AH": "250", "AI": "0"},
        ordinary.pk: {"AI": "120"},
    }
    draft.refresh_from_db()
    assert (draft.state, draft.revision) == ("COLLECTING", 5)
    later = who(81)
    profile(later, f.entity)  # 一次补充之后才进入算薪名单，旧版不推定其两列为零。
    assert _month_queries(MONTH_DATE)[2].filter(pk=later.pk).exists() and read(later)["rows"] == {}
    v3_inputs = [
        {
            "employee_no": ordinary.employee_no,
            "kind": "PROJECT_ONLY",
            "no_project_commission": True,
            "basis": "本月无项目及保底 Q3",
        },
        {
            "employee_no": later.employee_no,
            "kind": "NOT_APPLICABLE",
            "no_project_commission": True,
            "basis": "入册补核：本月无提成、无保底且绩效不适用 Q4",
        },
    ]
    assert completion(f, 2, v3_inputs)["can_confirm"]
    confirm_completion(f, 3)
    assert read(f.pm, ordinary, later)["rows"] == {
        f.pm.pk: {"AH": "250", "AI": "0"},
        ordinary.pk: {"AH": "0", "AI": "120"},
        later.pk: {"AH": "0", "AI": "0"},
    }
    source = confirmed_source_inputs(MONTH_DATE, [f.pm.pk, ordinary.pk])
    assert source[ordinary.pk].references["performance"] == f"{facts['source_ref']}@3"
    assert source[f.pm.pk].references["performance"] == f"{facts['source_ref']}@2"
    assert source[ordinary.pk].values["AH"] == 0 and source[ordinary.pk].values["AI"] == 120
    assert service.get_batch(f.actor, MONTH, version=1) == base
    assert service.get_batch(f.actor, MONTH, version=2)["fingerprint"] == preview["fingerprint"]
    assert service.export_results(f.actor, MONTH) == frozen and service.positive_manager_pool(
        MONTH_DATE
    ) == [(f.pm.pk, "250")]
    assert ledger_ids == [
        list(model.objects.order_by("pk").values_list("pk", flat=True))
        for model in (
            m.ProfitCommissionClaim,
            m.ProfitCommissionAllocation,
            m.ProfitCommissionLossEntry,
        )
    ]
    assert m.ProfitCommissionCompletion.objects.count() == 2
    with pytest.raises(DatabaseError), transaction.atomic():
        m.ProfitCommissionCompletion.objects.filter(revision_id=preview["revision_id"]).delete()


def test_december_trial_au_requires_both_columns_from_confirmed_source(case, monkeypatch):
    from modules.payroll.use_cases.monthly_salary_inputs import (
        confirmed_source_inputs,
        finish_trial_columns,
    )

    f, month, start = case, "2026-12", date(2026, 12, 1)
    monkeypatch.setattr(
        "modules.payroll.use_cases.commission_workflow.timezone.now",
        lambda: datetime(2027, 1, 9, tzinfo=UTC),
    )
    a.SettlementInvoice.objects.filter(pk=f.line.invoice_id).update(issued_on=date(2026, 11, 21))
    f.inputs["cost_evidence_sha256"] = publish(f, month=month)
    m.PayrollAttendanceCycle.objects.create(month=start)
    trial(f, month=month)
    confirm(f, month=month)

    def salary():
        # 仅其余列是合成已知对照；AH / AI 取真实月薪读口，并运行下游 AU 公式。
        facts = confirmed_source_inputs(start, [f.pm.pk])[f.pm.pk]
        cols = {f"A{x}": "0" for x in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
        cols.update(AA="1000", AH=None, AI=None, AU=None)
        missing = finish_trial_columns(cols, facts, None, {}, [], eligible_period=True)
        return cols["AH"], cols["AI"], cols["AU"], missing

    assert salary() == ("250", None, None, ["AI"])
    completion(
        f,
        1,
        [
            {
                "employee_no": f.pm.employee_no,
                "kind": "STAFF",
                "base_amount": "200",
                "factor": "0.6",
                "amount": "120",
                "basis": "独立考核单",
            }
        ],
        month=month,
    )
    assert salary() == ("250", None, None, ["AI"])
    confirm_completion(f, 2, month=month)
    assert salary() == ("250", "120", "1370.00", [])


def test_completion_refuses_role_inputs_overwrites_false_zero_stale_offer_and_locked_salary(case):
    f = case
    trial(f)
    confirm(f)
    only_ah = {
        "person_id": f.pm.pk,
        "kind": "PROJECT_ONLY",
        "no_project_commission": True,
        "basis": "不能覆盖原项目",
    }
    with pytest.raises(HttpError, match="不能用补充发布覆盖"):
        completion(f, 1, [only_ah])
    with pytest.raises(HttpError, match="不接受"):
        completion(f, 1, [only_ah], openings=f.inputs["openings"])
    with pytest.raises(HttpError, match="已确认"):
        trial(f, version=1)
    p = who(83)
    offer = profile(p, f.entity, guarantee=400, until=date(2026, 11, 30))
    with pytest.raises(HttpError, match="Offer"):
        completion(f, 1, [{**only_ah, "person_id": p.pk}])
    inputs = [{"person_id": p.pk, "kind": "NOT_APPLICABLE", "basis": "月末保底档、职能不适用"}]
    pre = completion(f, 1, inputs)
    assert not pre["can_confirm"] and any("考勤周期" in s for s in pre["issues"])
    cycle = m.PayrollAttendanceCycle.objects.create(month=MONTH_DATE)
    draft = m.MonthlyPayrollDraft.objects.create(cycle=cycle, state="LOCKED")
    with pytest.raises(HttpError, match="本月工资已归档，请联系有权限的人员发起更正"):
        confirm_completion(f, 2)
    m.MonthlyPayrollDraft.objects.filter(pk=draft.pk).update(state="COLLECTING")
    m.PayrollProfileVersion.objects.filter(pk=offer.pk).update(pm_guaranteed_performance=500)
    with pytest.raises(HttpError, match="已变更"):
        confirm_completion(f, 2)
    assert service.confirmed_performance(month=MONTH_DATE, person_ids=[p.pk])["rows"] == {}
    assert completion(f, 2, inputs)["can_confirm"]
    with pytest.raises(HttpError, match="更新"):
        confirm_completion(f, 2)
    confirm_completion(f, 3)
    assert service.confirmed_performance(month=MONTH_DATE, person_ids=[p.pk])["rows"] == {
        p.pk: {"AH": "500", "AI": "0"}
    }
    with pytest.raises(HttpError, match="不能用补充发布覆盖"):
        completion(f, 3, inputs)
    assert m.ProfitCommissionCompletion.objects.count() == 1


def test_real_projection_allocation_role_guarantee_and_export(case):
    f = case
    key = uuid4()
    draft = trial(f, key=key)
    assert CommissionBatchOut.model_validate(draft).can_confirm, draft["issues"]
    assert draft == trial(f, key=key)
    assert draft["parents"] == [
        {
            "parent_id": f.parent.pk,
            "name": f.parent.project_name,
            "income": "60000",
            "profit": "15000",
        }
    ]
    line = draft["lines"][0]
    assert (line["income"], line["costs"], line["profit"]) == (
        "60000",
        {
            "part_time": "2000",
            "employee_theory": "40000",
            "overage": "600",
            "subsidy": "1000",
            "performance": "500",
            "other": "900",
        },
        "15000",
    )
    (ledger,) = draft["losses"]
    assert (
        ledger["opening"],
        ledger["mpr"],
        ledger["rate"],
        ledger["offset"],
        ledger["closing"],
        ledger["commission"],
    ) == ("10000", "0.25", "0.05", "10000", "0", "250")
    assert not m.ProfitCommissionClaim.objects.exists()
    assert (
        service.confirmed_performance(month=MONTH_DATE, person_ids=[f.pm.pk])["state"]
        == "NOT_PUBLISHED"
    )
    ck = uuid4()
    assert confirm(f, key=ck) == confirm(f, key=ck)
    rows = service.confirmed_performance(
        month=MONTH_DATE, person_ids=[p.pk for p in (f.pm, f.pa, f.pa2, f.qa, f.qc)]
    )["rows"]
    assert rows == {
        f.pm.pk: {"AH": "250"},
        f.pa.pk: {"AH": "225"},
        f.pa2.pk: {"AH": "225"},
        f.qa.pk: {"AH": "250"},
        f.qc.pk: {"AH": "120"},
    }
    assert service.positive_manager_pool(MONTH_DATE) == [(f.pm.pk, "250")]
    assert (
        m.ProfitCommissionClaim.objects.count() == 4
        and m.ProfitCommissionLossEntry.objects.count() == 1
    )
    exported = service.export_results(f.actor, MONTH)
    assert hashlib.sha256(exported["csv_content"].encode()).hexdigest() == exported["sha256"]
    assert [f.pm.name, f.pm.employee_no, "经理", "250"] in list(
        csv.reader(io.StringIO(exported["csv_content"].lstrip("﻿")))
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        m.ProfitCommissionLossEntry.objects.update(closing="1")


def test_version_drift_and_missing_inputs_block_without_writing(case, settings):
    f = case
    missing = trial(f, inputs={})
    assert not missing["can_confirm"] and missing["lines"][0]["profit"] is None
    assert missing["lines"][0]["costs"]["employee_theory"] == "40000"
    assert any("overage" in issue for issue in missing["issues"])
    v2 = trial(f, version=1)
    assert v2["can_confirm"]
    a.OperatingWeeklyReport.objects.filter(pk=f.report.pk).update(extra_cost="901", version=2)
    with pytest.raises(HttpError, match="变更"):
        confirm(f, version=2)
    assert not m.ProfitCommissionLossEntry.objects.exists()
    assert service.get_batch(f.actor, MONTH, version=1)["fingerprint"] == missing["fingerprint"]
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {
        MONTH: {"performance": {"source_ref": "manual-after-loss"}}
    }
    v3 = trial(f, version=2)
    assert any("已扣亏损" in s for s in v3["issues"])
    with pytest.raises(HttpError):
        confirm(f, version=3)


def test_partial_across_two_periods_cost_once_and_no_second_opening(case):
    f = case
    a.InvoiceAllocation.objects.filter(pk=f.line.pk).update(amount=33708)
    a.SettlementInvoice.objects.filter(pk=f.line.invoice_id).update(
        amount=33708, issued_on=date(2026, 10, 30)
    )
    line2 = add_invoice(f, 33708, day=date(2026, 11, 20))
    assert trial(f)["lines"][0]["profit"] == "7500"
    inputs = {"cost_evidence_sha256": publish(f, month="2026-12")}
    premature = trial(f, month="2026-12", inputs={**f.inputs, **inputs})
    assert any("不能跳过" in issue for issue in premature["issues"])
    assert confirm(f)["losses"][0]["closing"] == "2500"
    # 后期即使尚未截止也可试算，但期初只能来自已过账的前期。
    second = trial(f, month="2026-12", inputs=inputs, version=1)
    assert len(second["lines"]) == 1 and second["lines"][0]["line"] == f"allocation:{line2.pk}"
    assert second["losses"][0]["opening"] == "2500" and second["losses"][0]["commission"] == "250"
    assert not second["issues"]
    with pytest.raises(HttpError, match="覆盖期初"):
        trial(f, month="2026-12", inputs={**f.inputs, **inputs}, version=2)


def test_manual_mentor_isolated_guarantee_and_approved_assessment(case):
    f = case
    # 带教亏损不改变本人利润、样本和结转；一次性成果补贴独立于 Offer。
    m.PayrollProfileVersion.objects.filter(pk=f.profile.pk).update(
        pm_guaranteed_performance=4000, pm_guaranteed_until=date(2026, 11, 30)
    )
    inputs = {
        **f.inputs,
        "teaching": [
            {
                "manager_id": f.pm.pk,
                "learner_income": "10000",
                "learner_profit": "-3000",
                "amount": "0",
                "basis": "学员已备案",
            }
        ],
        "awards": [
            {
                "manager_id": f.pm.pk,
                "learner_id": f.pa.pk,
                "review_date": "2026-11-08",
                "passed_and_employed": True,
                "basis": "结业评审号 S1，当时在职",
            }
        ],
        "assessments": [
            {
                "person_id": f.pa2.pk,
                "kind": "STAFF",
                "base_amount": "1200",
                "factor": "0.85",
                "amount": "1020",
                "basis": "专员已核定考核表",
            }
        ],
    }
    out = trial(f, inputs)
    assert not out["issues"]
    results = {r["person_id"]: r for r in out["results"]}
    assert (
        results[f.pm.pk]["salary_columns"] == {"AH": "7000"}
        and results[f.pm.pk]["manager_sample"] == "250"
    )
    assert results[f.pa2.pk]["salary_columns"] == {"AH": "225", "AI": "1020"}
    assert out["losses"][0]["profit"] == "15000"
    inputs["teaching"][0].update(learner_profit="4500", amount="360")
    assert (
        next(r for r in trial(f, inputs, version=1)["results"] if r["person_id"] == f.pm.pk)[
            "manager_sample"
        ]
        == "610"
    )


def test_merge_invoice_roles_and_pm_split_per_person(case):
    f = case
    # 同一张票的两条开票分摊在同一子项目内；QA 上限与质检保底不能按票行发两次。
    b2 = a.AcceptanceBatch.objects.create(
        project=f.project,
        sequence=2,
        title="第二笔",
        amount=10600,
        tax_basis="INCLUSIVE",
        tax_amount=600,
        tax_confirmed_by=f.actor,
        tax_confirmed_at=STAMP,
        period_start=date(2026, 10, 30),
        period_end=date(2026, 11, 5),
        recorded_by=f.actor,
        status="ACCEPTED",
    )
    a.InvoiceAllocation.objects.create(invoice_id=f.line.invoice_id, batch=b2, amount=10600)
    a.SettlementInvoice.objects.filter(pk=f.line.invoice_id).update(amount=78016)
    other = who(6)
    profile(other, f.entity)
    inputs = {
        "cost_evidence_sha256": publish(
            f,
            rows=[
                {
                    "subject": f"acceptance:{f.batch.pk}",
                    "project_id": f.project.pk,
                    "period_start": str(START),
                    "period_end": str(END),
                    "costs": {"overage": "600", "performance": "500"},
                    "basis": "原交付段",
                },
                {
                    "subject": f"acceptance:{b2.pk}",
                    "project_id": f.project.pk,
                    "period_start": str(b2.period_start),
                    "period_end": str(b2.period_end),
                    "costs": dict.fromkeys(
                        [
                            "employee_theory",
                            "overage",
                            "part_time",
                            "performance",
                            "other",
                            "subsidy",
                        ],
                        "0",
                    ),
                    "basis": "第二笔单独结算，逐项核实无发生",
                },
            ],
        ),
        "openings": [
            {"person_id": p.pk, "balance": "0", "basis": "首次核准"} for p in (f.pm, other)
        ],
        "splits": [
            {
                "project_id": f.project.pk,
                "role": "PM",
                "shares": [{"person_id": p.pk, "percent": "50"} for p in (f.pm, other)],
                "basis": "两名经理共同负责，财务审定 F22",
            }
        ],
    }
    result = trial(f, inputs)
    assert not result["issues"]
    assert [r["commission"] for r in result["losses"]] == ["1000", "1000"]
    assert len(result["projects"]) == 1 and len(result["lines"]) == 2
    confirm(f)
    assert m.ProfitCommissionClaim.objects.count() == 4
    assert m.ProfitCommissionAllocation.objects.filter(claim__role="PM").count() == 4
    qa = next(r for r in result["results"] if r["person_id"] == f.qa.pk)
    assert qa["components"]["QA"] == "300" and qa["components"]["QC"] == "0"


def test_loss_only_trial_with_no_invoice_carries_and_no_negative_bonus(case):
    f = case
    a.SettlementInvoice.objects.filter(pk=f.line.invoice_id).update(status="REVERSED")
    t = a.ProjectTrial.objects.create(
        project=f.project,
        status="FAILED",
        result="FAILURE",
        started_at=datetime(2026, 11, 7, 4, tzinfo=UTC),
        first_result_at=datetime(2026, 11, 13, 4, tzinfo=UTC),
    )
    inputs = {
        **f.inputs,
        "cost_evidence_sha256": publish(
            f,
            rows=[
                {
                    "subject": f"trial:{t.pk}",
                    "project_id": f.project.pk,
                    "period_start": "2026-11-07",
                    "period_end": "2026-11-13",
                    "costs": {
                        "employee_theory": "1850",
                        "part_time": "0",
                        "overage": "0",
                        "performance": "0",
                        "other": "150",
                        "subsidy": "0",
                    },
                    "basis": "试标实际经营成本核定",
                }
            ],
        ),
    }
    out = trial(f, inputs)
    assert not out["issues"]
    assert out["lines"][0]["income"] == "0" and out["lines"][0]["profit"] == "-2000"
    assert out["losses"][0]["closing"] == "12000" and out["losses"][0]["mpr"] is None
    assert all(row["amount"] == "0" for row in out["allocations"])
    confirm(f)
    assert m.ProfitCommissionLossEntry.objects.get().closing == "12000"


def test_permissions_replay_sensitive_session_via_ordinary_finance(case, settings):
    f = case
    activate_granular_permissions()
    actor, p = create_ready_actor(settings, suffix="commission-fin")
    attach_company_fixture(p)
    view = grant_operation(p, service.VIEW)
    manage = grant_operation(p, service.MANAGE)
    params = {
        "month": MONTH,
        "inputs": f.inputs,
        "expected_version": 0,
        "idempotency_key": str(uuid4()),
    }
    ref, out = cli.cli_write(actor, cli.TRIAL, params)
    assert ref == {"revision_id": out["revision_id"]}
    with pytest.raises(PermissionDenied):
        cli.cli_sensitive_preview(actor, cli.CONFIRM, {"month": MONTH, "expected_version": 1})
    with pytest.raises(PermissionDenied):
        service.export_results(actor, MONTH)
    grant_operation(p, service.CONFIRM)
    preview = cli.cli_sensitive_preview(actor, cli.CONFIRM, {"month": MONTH, "expected_version": 1})
    assert f.pm.employee_no not in repr(preview) and "10000" not in repr(preview)
    conf_ref, _ = cli.cli_sensitive_execute(
        actor,
        cli.CONFIRM,
        {"month": MONTH, "expected_version": 1},
        key="finance-confirm",
        prepared=None,
    )
    assert conf_ref == ref
    manage.delete()
    with pytest.raises(PermissionDenied):
        cli.cli_write_result(actor, cli.TRIAL, ref)
    view.delete()
    with pytest.raises(PermissionDenied):
        cli.cli_sensitive_result(actor, cli.CONFIRM, conf_ref)
    with pytest.raises(PermissionDenied):
        service.get_batch(actor, MONTH)


def test_content_addressed_costs_cannot_override_db_or_cross_month(case):
    f = case
    row = {
        "subject": f"acceptance:{f.batch.pk}",
        "project_id": f.project.pk,
        "period_start": str(START),
        "period_end": str(END),
        "costs": {"employee_theory": "1"},
        "basis": "错误试图覆盖已有理论成本",
    }
    with pytest.raises(HttpError, match="不能覆盖"):
        trial(f, {**f.inputs, "cost_evidence_sha256": publish(f, rows=[row])})
    with pytest.raises(HttpError):
        trial(f, {**f.inputs, "cost_evidence_sha256": "c" * 64})
    assert not m.ProfitCommissionRevision.objects.exists()


def test_18_positive_managers_get_one_sample_each_and_unassessed_ai_is_missing(case):
    f = case
    rows = []
    for i in range(17):
        p = who(10 + i)
        profile(p, f.entity)
        income = 10000 * (i + 1)
        profit = income // 2
        rows.append(
            {
                "manager_id": p.pk,
                "learner_income": str(income),
                "learner_profit": str(profit),
                "amount": str(D(profit) * D(".08")),
                "basis": "手工带教独立核定",
            }
        )
    inputs = {
        **f.inputs,
        "teaching": rows,
        "assessments": [
            {
                "person_id": f.pa.pk,
                "kind": "MANAGER",
                "leverage": "1.25",
                "base_score": "0.8",
                "evidence_score": "0.1",
                "basis": "岗位及考核批准版本",
            }
        ],
    }
    out = trial(f, inputs)
    assert not out["issues"]
    confirm(f)
    pool = [D(x[1]) for x in service.positive_manager_pool(MONTH_DATE)]
    assert len(pool) == 18 and pool == sorted(pool, reverse=True)
    e = (sum(pool[2:-2]) / 14).quantize(D("0.01"))
    assert trimmed_manager_mean(pool) == e
    wages = service.confirmed_performance(month=MONTH_DATE, person_ids=[f.pm.pk, f.pa.pk])["rows"]
    assert D(wages[f.pa.pk]["AI"]) == e * D("1.25") * D("0.85") and "AI" not in wages[f.pm.pk]
    m.PayrollAttendanceCycle.objects.create(month=MONTH_DATE)
    late = {**inputs["assessments"][0], "person_id": f.pm.pk}
    assert completion(f, 1, [late])["can_confirm"]
    confirm_completion(f, 2)
    published = service.confirmed_performance(month=MONTH_DATE, person_ids=[f.pm.pk])
    assert published["rows"][f.pm.pk]["AI"] == wages[f.pa.pk]["AI"]
    assert len(service.positive_manager_pool(MONTH_DATE)) == 18


@pytest.mark.parametrize(
    ("margin", "rate"),
    [
        ("-0.01", "0"),
        ("0", ".03"),
        (".1999999", ".03"),
        (".20", ".05"),
        (".30", ".05"),
        (".3000001", ".08"),
    ],
)
def test_pm_tiers(margin, rate):
    assert tier(D(margin)) == D(rate)


def test_http_finance_upload_trial_confirm_export_and_salary_port(case, client, settings):
    from modules.iam.models import FeishuIdentity

    f = case
    url = f"/api/v1/payroll/commissions/{MONTH}"
    assert client.get(url).status_code == 401
    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix="commission-http")
    attach_company_fixture(person)
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    assert client.get(url).status_code == 403
    grant_operation(person, service.VIEW)
    read = client.get(url)
    assert read.status_code == 200 and read["Cache-Control"] == "private, no-store"
    ref = f.inputs["cost_evidence_sha256"]
    path = f"payroll/commission-costs/{MONTH}/{ref}.json"
    with default_storage.open(path, "rb") as stream:
        raw = stream.read()
    default_storage.delete(path)
    upload = {
        "content_base64": base64.b64encode(raw).decode(),
        "sha256": ref,
        "idempotency_key": str(uuid4()),
    }

    def post(tail, body):
        return client.post(url + tail, data=json.dumps(body), content_type="application/json")

    assert post("/cost-evidence", upload).status_code == 403
    grant_operation(person, service.MANAGE)
    receipt = post("/cost-evidence", upload)
    assert receipt.status_code == 200, receipt.content
    assert (
        receipt.json()["row_count"] == 1 and receipt.json() == post("/cost-evidence", upload).json()
    )
    assert default_storage.exists(path) and not m.ProfitCommissionResult.objects.exists()
    assert post("/cost-evidence", {**upload, "sha256": "d" * 64}).status_code == 422
    ordinary = who(88)
    profile(ordinary, f.entity)
    inputs = {
        **f.inputs,
        "assessments": [
            {
                "employee_no": ordinary.employee_no,
                "kind": "STAFF",
                "base_amount": "200",
                "factor": "0.6",
                "amount": "120",
                "no_project_commission": True,
                "basis": "F-77 职能绩效核定及无项目提成确认",
            }
        ],
    }
    draft = post(
        "/trial", {"expected_version": 0, "idempotency_key": str(uuid4()), "inputs": inputs}
    )
    assert draft.status_code == 200 and draft.json()["can_confirm"]
    confirm_args = {"expected_version": 1, "idempotency_key": str(uuid4())}
    assert post("/confirm", confirm_args).status_code == 403
    confirm_access = grant_operation(person, service.CONFIRM)
    confirmed = post("/confirm", confirm_args)
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "CONFIRMED"
    assert client.get(url + "/export").status_code == 403
    grant_operation(person, service.EXPORT)
    exported = client.get(url + "/export")
    assert exported.status_code == 200 and f.pm.employee_no in exported.json()["csv_content"]
    from modules.payroll.services import confirmed_performance_for_monthly_salary

    release = confirmed_performance_for_monthly_salary(month=MONTH_DATE, person_ids=[ordinary.pk])
    assert release["state"] == "CONFIRMED" and release["version"] == 1
    assert release["rows"] == {ordinary.pk: {"AH": "0", "AI": "120"}}
    # 同一个 HTTP 办理入口仍区分试算/确认权限；旧操作用途也不能误认补充版。
    confirm_access.delete()
    m.PayrollAttendanceCycle.objects.create(month=MONTH_DATE)
    purpose = "PERFORMANCE_COMPLETION"
    pending = post(
        "/trial",
        {
            "expected_version": 1,
            "idempotency_key": str(uuid4()),
            "purpose": purpose,
            "inputs": {
                "assessments": [
                    {"person_id": f.pm.pk, "kind": "NOT_APPLICABLE", "basis": "岗位不适用"}
                ]
            },
        },
    )
    assert pending.status_code == 200 and pending.json()["project_version"] == 1
    action = {"expected_version": 2, "purpose": purpose, "idempotency_key": str(uuid4())}
    assert post("/confirm", action).status_code == 403
    grant_operation(person, service.CONFIRM)
    assert post("/confirm", {**action, "purpose": "PROJECT"}).status_code == 409
    assert post("/confirm", action).json()["status"] == "CONFIRMED"
    assert confirmed_performance_for_monthly_salary(month=MONTH_DATE, person_ids=[f.pm.pk])[
        "rows"
    ] == {f.pm.pk: {"AH": "250", "AI": "0"}}


def test_block_unconfirmed_invoice_and_reject_wrong_person_template(case):
    f = case
    a.SettlementInvoice.objects.filter(pk=f.line.invoice_id).update(
        confirmed_at=None, confirmed_by=None
    )
    output = trial(f)
    assert not output["can_confirm"] and any("财务确认" in s for s in output["issues"])
    with pytest.raises(HttpError, match="不一致"):
        trial(
            f,
            {
                **f.inputs,
                "assessments": [
                    {
                        "kind": "NOT_APPLICABLE",
                        "basis": "核定表",
                        "person_id": f.pm.pk,
                        "employee_no": f.pa.employee_no,
                    }
                ],
            },
            version=1,
        )


@pytest.mark.django_db(transaction=True)
def test_parallel_confirmation_posts_one_ledger(case):
    f = case
    assert trial(f)["can_confirm"]
    barrier = Barrier(2)

    def worker(version):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return (confirm(f) if version == 1 else confirm_completion(f, version))["status"]
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(worker, [1, 1])) == {"CONFIRMED", 409}
        m.PayrollAttendanceCycle.objects.create(month=MONTH_DATE)
        assert completion(
            f, 1, [{"person_id": f.pm.pk, "kind": "NOT_APPLICABLE", "basis": "独立核定"}]
        )["can_confirm"]
        assert set(pool.map(worker, [2, 2])) == {"CONFIRMED", 409}
    assert (
        m.ProfitCommissionLossEntry.objects.count()
        == m.ProfitCommissionCompletion.objects.count()
        == 1
    )
    assert m.ProfitCommissionClaim.objects.count() == 4


def test_supplement_rejects_future_non_period_hire_and_preserves_mid_month_offer_half_cent_au(
    case, monkeypatch
):
    from modules.payroll.use_cases.monthly_salary_formulas import salary_base_columns
    from modules.payroll.use_cases.monthly_salary_inputs import (
        confirmed_source_inputs,
        finish_trial_columns,
    )

    f, month, start = case, "2026-12", date(2026, 12, 1)
    monkeypatch.setattr(
        "modules.payroll.use_cases.commission_workflow.timezone.now",
        lambda: datetime(2027, 1, 9, tzinfo=UTC),
    )
    workdays = [date(2026, 12, d) for d in range(1, 24)]
    monkeypatch.setattr(
        "modules.payroll.use_cases.commission_performance.payroll_calendar_evidence",
        lambda s, e: (workdays, "cal-digest"),
    )
    a.SettlementInvoice.objects.filter(pk=f.line.invoice_id).update(issued_on=date(2026, 11, 21))
    f.inputs["cost_evidence_sha256"] = publish(f, month=month)
    m.PayrollAttendanceCycle.objects.create(month=start)

    # 第 10 个工作日到期的保底：4000.10*10/23 + 6300.03*17.5/23 = 6532.675 -> 6532.68
    offer_pm = who(190)
    profile(offer_pm, f.entity, guarantee=D("4000.10"), until=date(2026, 12, 10))
    future_hire = Person.objects.create(
        name="次月入职人员", employee_no="MCE-FUTURE-1", hire_date=date(2027, 1, 5)
    )
    from modules.hr.models import PersonnelChange, Resignation
    from modules.integration.models import FeishuPersonalAttendanceRead

    exited_offer_pm = Person.objects.create(
        name="往月离职保底经理",
        employee_no="MCE-EXITED-PM",
        hire_date=date(2026, 10, 1),
        employment_status="LEFT",
    )
    profile(exited_offer_pm, f.entity, guarantee=D("4000.00"), until=date(2026, 12, 31))
    exit_stamp = datetime(2026, 11, 15, 16, tzinfo=UTC)
    exit_change = PersonnelChange.objects.create(
        person=exited_offer_pm,
        change_type="RESIGNATION",
        status="APPLIED",
        applied_at=exit_stamp,
        effective_at=exit_stamp,
    )
    Resignation.objects.create(
        person=exited_offer_pm,
        change=exit_change,
        status="APPLIED",
        last_working_date=date(2026, 11, 15),
    )
    FeishuPersonalAttendanceRead.objects.create(
        person=exited_offer_pm,
        state="SUCCESS",
        month=start,
        total_days="0",
        daily=[],
        attempted_at=exit_stamp,
        read_at=exit_stamp,
    )

    bad_initial = service.trial(
        f.actor,
        month,
        expected_version=0,
        idempotency_key=uuid4(),
        inputs={
            **f.inputs,
            "assessments": [
                {
                    "employee_no": future_hire.employee_no,
                    "kind": "NOT_APPLICABLE",
                    "no_project_commission": True,
                    "basis": "误选次月入职人员",
                },
                {
                    "employee_no": exited_offer_pm.employee_no,
                    "kind": "NOT_APPLICABLE",
                    "basis": "误选往月已离职保底经理",
                },
            ],
        },
    )
    assert not bad_initial["can_confirm"]
    assert any(f"#{future_hire.pk}" in s for s in bad_initial["issues"])
    assert any(f"#{exited_offer_pm.pk}" in s for s in bad_initial["issues"])

    good_initial = service.trial(
        f.actor,
        month,
        expected_version=1,
        idempotency_key=uuid4(),
        inputs={
            **f.inputs,
            "assessments": [
                {
                    "employee_no": offer_pm.employee_no,
                    "kind": "NOT_APPLICABLE",
                    "basis": "保底 PM 职能不适用",
                }
            ],
        },
    )
    assert good_initial["can_confirm"]
    confirm(f, version=2, month=month)
    assert exited_offer_pm.pk not in service.confirmed_people(start)

    # 补充阶段同样拒绝无本期依据的次月入职人员
    bad_supp = completion(
        f,
        2,
        [
            {
                "employee_no": future_hire.employee_no,
                "kind": "NOT_APPLICABLE",
                "no_project_commission": True,
                "basis": "补充误选次月入职",
            }
        ],
        month=month,
    )
    assert not bad_supp["can_confirm"] and any(
        f"#{future_hire.pk}" in s for s in bad_supp["issues"]
    )

    # 给 f.pm 补充 AI 不得改变 offer_pm 的绩效指纹或精确分数，且 AU 精确舍入为 6532.68
    before = confirmed_source_inputs(start, [offer_pm.pk])[offer_pm.pk]
    assert completion(
        f,
        3,
        [{"person_id": f.pm.pk, "kind": "NOT_APPLICABLE", "basis": "补齐 f.pm"}],
        month=month,
    )["can_confirm"]
    confirm_completion(f, 4, month=month)
    after = confirmed_source_inputs(start, [offer_pm.pk])[offer_pm.pk]
    assert after.references["performance"] == before.references["performance"]
    assert after.basis_digests["performance"] == before.basis_digests["performance"]

    base = salary_base_columns(
        kind="FULL_TIME",
        required_days=23,
        attendance_days=D("17.5"),
        statutory_days=0,
        annual_days=0,
        segments=[
            {
                "p_amount": D("6300.03"),
                "p_unit": "MONTHLY",
                "a_amount": D(0),
                "a_unit": "MONTHLY",
                "m_amount": D(0),
                "m_unit": "MONTHLY",
                "days_before_next": None,
            }
        ],
    )
    cols = {f"A{x}": "0" for x in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
    cols.update(
        L="23",
        O="17.5",
        AA=base["AA"],
        AB=base["AB"],
        AC=base["AC"],
        AD=base["AD"],
        AE=base["AE"],
        AH=None,
        AI=None,
        AU=None,
    )
    from fractions import Fraction

    from modules.payroll.use_cases.salary_precision import _Quotient

    assert isinstance(after.values["AH"], _Quotient)
    assert after.values["AH"].exact == Fraction(40001, 23)
    missing = finish_trial_columns(cols, after, None, {}, [], eligible_period=True)
    assert (
        missing == []
        and D(cols["AH"]).quantize(D("0.01")) == D("1739.17")
        and cols["AU"] == "6532.68"
    )
