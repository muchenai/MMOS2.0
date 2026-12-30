from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.annotation.models import (
    Customer,
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from modules.annotation.services import recalculate_operating_report
from modules.hr.services import import_monthly_cost_label
from modules.iam.models import FeishuIdentity
from modules.organization.models import CompanyCalendarDay


@pytest.mark.django_db
def test_manual_correction_reprices_two_projects_and_import_replay_keeps_it(
    client, settings, monkeypatch
):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 15, tzinfo=UTC))
    activate_granular_permissions()
    viewer, worker = create_ready_actor(settings, suffix="cost-month")
    viewer.is_superuser = True
    viewer.save(update_fields=["is_superuser"])
    company = attach_company_fixture(worker)
    worker.person_type = "INTERNAL"
    worker.save(update_fields=["person_type"])
    editor, administrator = create_ready_actor(settings, suffix="cost-editor")
    grant_operation(administrator, "hr.view_people")
    grant_operation(administrator, "hr.maintain_monthly_cost_label")
    month = date(2026, 12, 1)
    source = dict(
        person_id=worker.pk, month=month, delivery_line="方言交付线", source_record_id="rec-251"
    )
    initial = import_monthly_cost_label(**source, label="")
    customer = Customer.objects.create(customer_code="C251", customer_name="测试客户")
    reports = []
    for day, week, entries in [
        (date(2026, 12, 3), date(2026, 11, 27), 1),
        (date(2026, 12, 8), date(2026, 12, 4), 8),
    ]:
        code = f"DEC-{day.day}"
        project = Project.objects.create(
            project_code=code,
            project_name=code,
            pm=worker,
            customer=customer,
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
            status="WAITING_TRIAL",
            started_on=week,
            ended_on=week + timedelta(days=6),
        )
        config = ProjectOutputConfiguration.objects.create(
            project=project, logical_source_id=code, source_status="CONFIGURED", updated_by=viewer
        )
        job = ProjectOutputSyncJob.objects.create(
            project=project,
            actor=viewer,
            date_from=week,
            date_to=project.ended_on,
            source_version=config.version,
            logical_source_id=code,
            status="SUCCEEDED",
        )
        for i in range(entries):
            ProjectOutputFact.objects.create(
                project=project,
                source_version=config.version,
                logical_source_id=code,
                source_record_key=f"{code}-{i}",
                business_key=f"{code}-{i}",
                last_job=job,
                person_key=worker.employee_no,
                person=worker,
                employee_no=worker.employee_no,
                person_name=worker.name,
                person_type="INTERNAL",
                work_date=day,
                work_type="标注",
                attendance_hours=8 // entries,
                settlement_hours=8 // entries,
            )
        for offset in range(7):
            CompanyCalendarDay.objects.create(
                company=company,
                day=week + timedelta(days=offset),
                is_working_day=True,
                updated_by=viewer,
            )
        report = OperatingWeeklyReport.objects.create(
            project=project,
            week_start=week,
            first_submitted_at=timezone.now(),
            checked_quantity="8",
            subsidy="0",
            extra_cost="0",
            created_by=viewer,
            idempotency_key=code,
            request_digest=code,
        )
        reports.append((report, entries))

    def sign_in(actor):
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    def check_projects(label, expected, pending):
        sign_in(viewer)
        for report, entries in reports:
            report.refresh_from_db()
            version = report.desired_version
            assert recalculate_operating_report(report.pk, version) in {"SUCCEEDED", "CURRENT"}
            response = client.get(
                f"/api/v1/annotation-projects/projects/{report.project_id}/cost-profit"
            )
            assert response.status_code == 200, response.content
            result = response.json()
            assert result["pending_cost_label_count"] == pending
            assert len(result["rows"]) == entries
            for line in result["rows"]:
                assert line["cost_label"] == label
                if expected is None:
                    assert line["amount"] is None
                else:
                    assert Decimal(line["amount"]) == Decimal(expected) / entries
            if expected is None:
                assert result["totals"]["cost"]["value"] is None
            else:
                assert Decimal(result["totals"]["cost"]["value"]) == Decimal(expected)
        return list(
            OperatingWeeklyReport.objects.order_by("pk").values_list("desired_version", flat=True)
        )

    before = check_projects(None, None, 1)
    url = f"/api/v1/hr/people/{worker.pk}/monthly-cost-label"
    sign_in(editor)
    edit = {
        "month": str(month),
        "label": "QA",
        "expected_version": initial["version"],
        "reason": "十二月项目成本测试纠错",
    }
    response = client.put(url, edit, content_type="application/json")
    assert response.status_code == 200, response.content
    priced = check_projects("QA", "406.44", 0)
    assert all(new > old for new, old in zip(priced, before, strict=True))
    sign_in(editor)
    assert client.put(url, edit, content_type="application/json").status_code == 200
    assert import_monthly_cost_label(**source, label="")["label"] == "QA"
    assert check_projects("QA", "406.44", 0) == priced

    version = response.json()["version"]
    for label, daily in [("L2", "457.73"), ("L3", "517.50"), ("L0", "363.47")]:
        sign_in(editor)
        response = client.put(
            url,
            {**edit, "label": label, "expected_version": version},
            content_type="application/json",
        )
        assert response.status_code == 200, response.content
        version = response.json()["version"]
        check_projects(label, daily, 0)
