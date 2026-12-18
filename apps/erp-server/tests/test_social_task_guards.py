import json
from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from tests.test_payroll_phase1_loop4 import (
    MINIMAL_PNG,
    VALID_ID_1,
    _build_biff5_xls,
    _client_for,
)
from tests.test_payroll_phase1_loop4 import (
    identity_keys as identity_keys,
)
from tests.test_payroll_phase1_loop4 import (
    loop4_env as loop4_env,
)

from modules.hr.models import Resignation
from modules.payroll import models as m

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-11-31", "2026-11-30"), ("", "2026-11-30"), ("2026-11-01", "2026-11-31")],
)
def test_cq16_rejects_invalid_or_inverted_payment_period(loop4_env, start, end):
    c = _client_for(loop4_env["manager"])
    owner = loop4_env["entity_cq"]
    p = loop4_env["emp_a"]
    sheet = [
        [
            "序号",
            "姓名",
            "身份证件类型",
            "身份证件号码",
            "社保经办机构",
            "单位编号",
            "人员编号",
            "参保费种",
            "征收品目",
            "征收子目",
            "费款所属日期起",
            "费款所属日期止",
            "职工工资",
            "缴费基数",
            "费率",
            "本期应缴费额",
        ],
        [
            1,
            p.name,
            "居民身份证",
            VALID_ID_1,
            "重庆两江新区社保局",
            "S001",
            "P001",
            "企业职工基本养老保险",
            "基本养老保险费",
            "个人缴纳",
            start,
            end,
            5500,
            5000,
            0.08,
            400,
        ],
    ]

    def send(action):
        return c.post(
            f"/api/v1/payroll/social-security/payments/{action}?payroll_entity_id={owner.pk}&default_month=2026-12",
            data={"files": [SimpleUploadedFile("cq16-invalid.xls", _build_biff5_xls(sheet))]},
        )

    preview = send("preview")
    assert preview.status_code == 200
    result = send("confirm")
    assert not preview.json()["can_confirm"]
    assert result.status_code in (409, 422)
    assert not m.PayrollSocialPaymentDetail.objects.filter(person=p).exists()


@pytest.mark.parametrize("start", ["2026-11-31", "202611"])
def test_cq10_tax_receipt_rejects_invalid_period_and_reads_compact_month(loop4_env, start):
    c = _client_for(loop4_env["manager"])
    owner = loop4_env["entity_cq"]
    sheet = [
        [
            "电子税票号码",
            "征收项目",
            "征收品目",
            "实缴金额",
            "费款所属期起",
            "费款所属期止",
            "入库日期",
            "缴款日期",
            "开票日期",
            "经办机构",
        ],
        [
            "CQTAX2026110001",
            "社会保险费",
            "五险合计",
            3050.00,
            start,
            "2026-11-30",
            "2026-11-20",
            "2026-11-20",
            "2026-11-20",
            "重庆税务",
        ],
    ]
    response = c.post(
        f"/api/v1/payroll/social-security/payments/confirm?payroll_entity_id={owner.pk}&default_month=2026-12",
        data={"files": [SimpleUploadedFile("cq10.xls", _build_biff5_xls(sheet))]},
    )
    if start == "202611":
        assert response.status_code == 200
        assert m.PayrollSocialTaxReceipt.objects.get().period_start == date(2026, 11, 1)
    else:
        assert response.status_code in (409, 422)
        assert not m.PayrollSocialTaxReceipt.objects.exists()


def sync(c, period):
    result = c.post(
        "/api/v1/payroll/social-security/tasks/sync",
        data=json.dumps({"month": period}),
        content_type="application/json",
    )
    assert result.status_code == 200


def submit_task(c, task):
    return c.post(
        f"/api/v1/payroll/social-security/tasks/{task.pk}/submit",
        data=json.dumps({"version": task.version}),
        content_type="application/json",
    )


def complete(c, task, *, submit=True):
    if submit:
        response = submit_task(c, task)
        assert response.status_code == 200
        task.refresh_from_db()
        assert task.status == "SUBMITTED"
    return c.post(
        f"/api/v1/payroll/social-security/tasks/{task.pk}/complete",
        data={
            "version": str(task.version),
            "effective_month": task.effective_month.isoformat()[:7],
            "receipt": SimpleUploadedFile(
                "test-receipt.png", MINIMAL_PNG, content_type="image/png"
            ),
        },
    )


def test_old_add_receipt_must_not_reactivate_stopped_coverage(loop4_env):
    c = _client_for(loop4_env["manager"])
    p = loop4_env["emp_a"]
    sync(c, "2026-11")
    first = m.PayrollSocialChangeTask.objects.get(person=p, task_type="ADD")
    assert submit_task(c, first).status_code == 200
    first.refresh_from_db()
    sync(c, "2026-12")
    second = m.PayrollSocialChangeTask.objects.get(
        person=p, task_type="ADD", month=date(2026, 12, 1)
    )
    assert complete(c, second).status_code == 200
    p.employment_status = "LEFT"
    p.save(update_fields=["employment_status"])
    Resignation.objects.create(person=p, last_working_date=date(2026, 12, 24), status="APPLIED")
    sync(c, "2026-12")
    removal = m.PayrollSocialChangeTask.objects.get(person=p, task_type="REMOVE")
    assert complete(c, removal).status_code == 200
    profile = m.PayrollSocialSecurityProfile.objects.get(person=p)
    assert profile.status == "STOPPED" and profile.stop_month == date(2026, 12, 1)
    assert complete(c, first, submit=False).status_code == 409
    profile.refresh_from_db()
    assert profile.status == "STOPPED" and profile.stop_month == date(2026, 12, 1)


def test_late_hire_does_not_generate_two_actionable_entries_for_same_effective_month(
    loop4_env,
):
    c = _client_for(loop4_env["manager"])
    p = loop4_env["emp_b"]
    assert p.hire_date == date(2026, 11, 20)
    sync(c, "2026-11")
    sync(c, "2026-12")
    tasks = list(
        m.PayrollSocialChangeTask.objects.filter(
            person=p,
            task_type="ADD",
            status="PENDING",
            effective_month=date(2026, 12, 1),
        ).order_by("month")
    )
    assert len(tasks) == 1
    assert complete(c, tasks[0]).status_code == 200


def test_merge_links_existing_next_month_task_and_blocks_duplicate_submission(loop4_env):
    c = _client_for(loop4_env["manager"])
    p = loop4_env["emp_b"]
    sync(c, "2026-11")
    original = m.PayrollSocialChangeTask.objects.get(person=p, task_type="ADD")
    target = m.PayrollSocialChangeTask.objects.create(
        person=p,
        month=original.effective_month,
        effective_month=original.effective_month,
        profile=original.profile,
        payroll_entity=original.payroll_entity,
        task_type="ADD",
        batch_round="FIRST_HALF",
        status="PENDING",
    )
    assert submit_task(c, target).status_code == 200
    assert submit_task(c, original).status_code == 409
    response = c.post(
        "/api/v1/payroll/social-security/tasks/merge-next-month",
        data=json.dumps({"month": "2026-11", "task_ids": [original.pk]}),
        content_type="application/json",
    )
    assert response.status_code == 200 and response.json()["merged_count"] == 1
    original.refresh_from_db()
    assert original.batch_round == "MERGED_NEXT_FIRST_HALF"
    assert submit_task(c, original).status_code == 409
    target.refresh_from_db()
    assert complete(c, target, submit=False).status_code == 200


@pytest.mark.parametrize("rehired", [False, True])
def test_entity_transfer_uses_the_trigger_month_for_a_mid_month_hire(loop4_env, rehired):
    c = _client_for(loop4_env["manager"])
    p = loop4_env["emp_a"]
    assert p.hire_date == date(2026, 11, 10)
    m.PayrollPersonProfile.objects.create(
        person=p, payroll_entity=loop4_env["entity_cq"], salary_line="PROJECT"
    )
    sync(c, "2026-11")
    addition = m.PayrollSocialChangeTask.objects.get(person=p, task_type="ADD")
    assert complete(c, addition).status_code == 200
    m.PayrollPersonProfile.objects.filter(person=p).update(payroll_entity=loop4_env["entity_cc"])
    sync(c, "2026-11")
    task = m.PayrollSocialChangeTask.objects.get(person=p, task_type="ENTITY_TRANSFER")
    assert submit_task(c, task).status_code == 200
    task.refresh_from_db()
    if rehired:
        p.hire_date = date(2026, 12, 1)
        p.save(update_fields=["hire_date"])
    response = complete(c, task, submit=False)
    profile = m.PayrollSocialSecurityProfile.objects.get(person=p)
    if rehired:
        assert response.status_code == 409
        assert profile.payroll_entity == loop4_env["entity_cq"]
    else:
        assert response.status_code == 200
        assert profile.payroll_entity == loop4_env["entity_cc"]
    assert profile.status == "INSURED" and profile.start_month == date(2026, 11, 1)


def test_returning_employee_does_not_receive_previous_tenure_receipt(loop4_env):
    c = _client_for(loop4_env["manager"])
    p = loop4_env["emp_a"]
    sync(c, "2026-11")
    task = m.PayrollSocialChangeTask.objects.get(person=p, task_type="ADD")
    assert submit_task(c, task).status_code == 200
    p.hire_date = date(2026, 12, 10)
    p.save(update_fields=["hire_date"])
    task.refresh_from_db()
    assert complete(c, task, submit=False).status_code == 409
    assert m.PayrollSocialSecurityProfile.objects.get(person=p).status == "PENDING_ADD"


def test_unsubmitted_cannot_complete(loop4_env):
    c = _client_for(loop4_env["manager"])
    p = loop4_env["emp_a"]
    sync(c, "2026-11")
    task = m.PayrollSocialChangeTask.objects.get(person=p, task_type="ADD")
    assert task.status == "PENDING"
    response = complete(c, task, submit=False)
    task.refresh_from_db()
    profile = m.PayrollSocialSecurityProfile.objects.get(person=p)
    assert (
        response.status_code == 409 and task.status == "PENDING" and profile.status == "PENDING_ADD"
    )
