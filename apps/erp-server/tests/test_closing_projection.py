"""正式归档的经营投影只使用冻结的跨项目分摊，退回更正期间不投影旧成本。"""

from decimal import Decimal
from fractions import Fraction
from uuid import uuid4

import pytest
from ninja.errors import HttpError
from tests.test_salary_closing import MONTH, START, prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.annotation.models import (
    Customer,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from modules.annotation.use_cases.operations.actual_costs import actual_costs
from modules.annotation.use_cases.operations.periods import DateRange
from modules.hr.models import EmploymentContract
from modules.payroll import models as m
from modules.payroll import services

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def test_frozen_project_cost_cannot_follow_post_close_worklogs(prepared_case):
    user, person, _, evidence = prepared_case
    end = START.replace(day=31)
    customer = Customer.objects.create(customer_code="close-fin", customer_name="合成客户")
    projects = []
    jobs = []
    for i, hours in enumerate([3, 5]):
        pr = Project.objects.create(
            project_code=f"close-{i}",
            project_name=f"合成项目{i}",
            customer=customer,
            status="WAITING_TRIAL",
        )
        source = ProjectOutputConfiguration.objects.create(
            project=pr,
            logical_source_id=f"cost-{i}",
            source_status="CONFIGURED",
            updated_by=user,
        )
        job = ProjectOutputSyncJob.objects.create(
            project=pr,
            actor=user,
            status="SUCCEEDED",
            logical_source_id=source.logical_source_id,
            source_version=source.version,
            date_from=START,
            date_to=end if i == 0 else START,
        )
        ProjectOutputFact.objects.create(
            project=pr,
            last_job=job,
            source_version=source.version,
            logical_source_id=source.logical_source_id,
            source_record_key="1",
            business_key="b",
            person=person,
            person_type="INTERNAL",
            person_key=person.employee_no,
            work_date=START,
            work_type="标注",
            attendance_hours=hours,
        )
        projects.append(pr)
        jobs.append(job)
    # 真实封口能看到两个项目：任一项目仅局部同步 1 天或工时为 0，均不能提前固化偏斜权重。
    fusion = m.PayrollAttendanceFusionRow.objects.get(person=person)
    fusion.project_attendance_days = 10
    fusion.project_details_json = [
        {"project_code": p.project_code, "attendance_days": "5"} for p in projects
    ]
    fusion.save(update_fields=["project_attendance_days", "project_details_json"])
    with pytest.raises(HttpError, match="缺有效项目成本分摊工时"):
        prep(user)
    assert not m.PayrollCalculation.objects.exists()
    ProjectOutputSyncJob.objects.filter(pk=jobs[1].pk).update(date_to=end)
    ProjectOutputFact.objects.filter(project=projects[1]).update(attendance_hours=0)
    with pytest.raises(HttpError, match="缺有效项目成本分摊工时"):
        prep(user)
    assert not m.PayrollCalculation.objects.exists()
    ProjectOutputFact.objects.filter(project=projects[1]).update(attendance_hours=5)
    args = prep(user)
    evidence["project-lock"] = {"digest": args["digest"]}
    services.close_salary_month(user, **args, approval_ref="project-lock")
    assert sum(
        services.approved_project_costs([p.pk for p in projects], START, START).values()
    ) == Decimal("7917.97")
    assert set(services.approved_project_costs([p.pk for p in projects], START, START)) == {
        (p.pk, START) for p in projects
    }
    ProjectOutputFact.objects.filter(project=projects[0]).update(attendance_hours=160)
    result = actual_costs(projects, DateRange(START, START))
    parts = services.approved_project_costs([p.pk for p in projects], START, START)
    for p in projects:
        assert result[p.pk, START].known == parts[p.pk, START]
    # 2.19 只按冻结应发分摊，改变工时后仍是 3:5；单选不截断分母。
    columns = m.PayrollCloseRow.objects.get(person=person).snapshot["columns"]
    expected = Fraction(columns["AU"]) - Fraction(columns["AS"])
    assert expected != sum(parts.values())
    for project, hours in zip(projects, (3, 5), strict=True):
        selected = actual_costs([project], DateRange(START, START), wages_only=True)
        amount = selected[project.pk, START]
        assert amount.known == expected * hours / 8
        assert not amount.issues
    evidence["project-correct"] = {"digest": args["digest"], "code": "correction-approved"}
    services.reopen_salary_month(
        user,
        month=MONTH,
        expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
        version=1,
        reason="合成更正",
        approval_ref="project-correct",
        idempotency_key=uuid4(),
    )
    assert not services.approved_project_costs([p.pk for p in projects], START, START)
    omitted = actual_costs(projects, DateRange(START, START), wages_only=True)
    for project in projects:
        assert omitted[project.pk, START].issues == {"missing:approved_pay"}
        assert omitted[project.pk, START].known == 0
    assert services.approved_pay_facts([person.pk], [START])["status"] == "NOT_AVAILABLE"
    assert (
        services.locked_salary_snapshot(MONTH, version=1, current_only=False)["rows"][0][
            "approved_cost"
        ]
        == "7917.97"
    )


def test_uses_current_department_and_only_signed_main_contract(prepared_case, identity):
    actor, person, _, _ = prepared_case
    person.organization = identity[1].organization
    person.position = identity[1].position
    person.save(update_fields=["organization", "position"])
    entity = m.PayrollPersonProfile.objects.get(person=person).payroll_entity
    for i, category in enumerate(["MAIN", "AUXILIARY"]):
        EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "person_id": person.pk,
                "state": "signed",
                "signing_status": "signed",
                "contract_category": category,
                "signing_company": entity.name if category == "MAIN" else "合成附属合同主体",
                "terms": {"starts_on": f"2026-10-0{i + 1}"},
            },
        )
    prep(actor)
    row = services.calculated_salary_snapshot(MONTH)["rows"][0]["columns"]
    assert (row["H"], row["I"], row["K"]) == (
        person.organization.organization_name,
        person.position.position_name,
        "2026-10-01",
    )
