from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone

from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
)
from modules.annotation.use_cases.project_metrics import summarize_metrics


@pytest.fixture
def metrics_fixture(output_fixture):
    f = output_fixture
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.status = "OPERATING"
    f.project.save(update_fields=["is_legacy", "project_origin", "status"])
    return f


def row(pk, kind="DETAIL", person_type="内部", quantity="10", hours="2", work_type="标注"):
    return SimpleNamespace(
        pk=pk,
        record_kind=kind,
        person_type=person_type,
        output_quantity=Decimal(quantity) if quantity is not None else None,
        attendance_hours=Decimal(hours) if hours is not None else None,
        effective_quantity=None,
        work_date=date(2026, 10, 1),
        subproject_identifier="",
        work_type=work_type,
    )


def test_summary_and_details_are_not_added_twice():
    data = summarize_metrics(
        [
            row(1, quantity="6"),
            row(2, person_type="外部", quantity="4"),
            row(3, kind="SUMMARY", quantity="10"),
        ]
    )
    assert data["metrics"]["total_output"]["value"] == "10"
    assert data["metrics"]["internal_output"]["value"] == "6"
    assert data["metrics"]["external_output"]["value"] == "4"
    assert data["metrics"]["efficiency"]["value"] == "2.500000"


def test_blank_hours_are_zero_and_zero_denominator_does_not_produce_efficiency():
    data = summarize_metrics([row(1, hours=None)])
    assert data["metrics"]["internal_hours"]["value"] == "0"
    assert data["metrics"]["efficiency"]["value"] is None


def test_real_zero_quantity_is_displayed_as_zero():
    data = summarize_metrics([row(1, quantity="0")])
    assert data["metrics"]["total_output"]["value"] == "0"
    assert data["metrics"]["efficiency"]["value"] == "0.000000"


def test_mixed_types_disable_efficiency_and_summary_mismatch_is_explained():
    data = summarize_metrics(
        [row(1), row(2, work_type="审核"), row(3, kind="SUMMARY", quantity="50", work_type="")]
    )
    assert data["metrics"]["efficiency"]["reason"] == "MIXED_WORK_TYPES"
    assert "SUMMARY_MISMATCH" in data["warnings"]


def test_empty_rows_show_no_data_not_zero():
    assert all(item["value"] is None for item in summarize_metrics([])["metrics"].values())


def test_metrics_use_current_source_month_and_confirmed_rows(metrics_fixture):
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob

    f = metrics_fixture
    config = f.configure()
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
        source_version=1,
        logical_source_id=config["logical_source_id"],
    )
    for key, day, source, status, quantity in [
        ("a", date(2026, 10, 1), config["logical_source_id"], "已确认", "10"),
        ("b", date(2026, 10, 2), config["logical_source_id"], "待确认", "20"),
        ("old-source", date(2026, 10, 1), "old", "已确认", "1000"),
        ("old-month", date(2026, 9, 1), config["logical_source_id"], "已确认", "1000"),
    ]:
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=job,
            logical_source_id=source,
            source_record_key=key,
            business_key=key,
            person_key=key,
            source_version=1,
            work_date=day,
            work_type="标注",
            person_type="内部",
            output_quantity=quantity,
            attendance_hours="2",
            confirmation_status=status,
        )
    result = services.project_metrics(
        f.actor, f.project.pk, month="2026-10", confirmation_status="已确认"
    )
    assert result["output"]["metrics"]["total_output"]["value"] == "10.000000"
    assert result["output"]["detail_count"] == 1
    assert result["output"]["coverage_from"] == date(2026, 10, 1)
    assert set(result["output"]["confirmation_statuses"]) == {"已确认", "待确认"}


def test_output_and_attendance_permissions_do_not_leak_each_other(metrics_fixture, monkeypatch):
    from modules.annotation.use_cases import project_metrics as domain

    f = metrics_fixture
    monkeypatch.setattr(domain, "output_project_allowed", lambda *a, **kw: False)
    result = domain.project_metrics(f.actor, f.project.pk, month="2026-10")
    assert result["output"] is None and result["attendance"] is None


def test_attendance_counts_only_visible_effectives_and_marks_missing_days(metrics_fixture):
    from modules.annotation import services
    from modules.hr.models import Person

    f = metrics_fixture
    f.actor.user_permissions.add(Permission.objects.get(codename="view_monthly_attendance"))
    month = AttendanceMonth.objects.create(owner_pm=f.person, month=date(2026, 10, 1))
    stamp = timezone.now()
    change = AttendanceMonthChange.objects.create(
        month=month, actor=f.actor, status="APPLIED", submitted_at=stamp, idempotency_key=uuid4()
    )
    for ordinal, (state, days) in enumerate(
        [("old", "8"), ("current", "10"), ("removed", "30"), ("current", None)], start=1
    ):
        person = Person.objects.create(name=f"Metric {ordinal}")
        row = AttendanceMonthRow.objects.create(
            change=change,
            ordinal=ordinal,
            person=person,
            project=f.project,
            action="REMOVE" if state == "removed" else "UPSERT",
            values={"attendance_days": days},
        )
        if state != "old":
            AttendanceMonthEffective.objects.create(
                month=month,
                person=person,
                project=f.project,
                row=row,
                values=row.values,
                is_removed=state == "removed",
                submitted_at=stamp,
                effective_at=stamp,
            )

    def summary():
        return services.project_metrics(f.actor, f.project.pk, month="2026-10")["attendance"]

    assert summary()["row_count"] == summary()["people_count"] == 2
    assert summary()["total_days"] == {"value": "10", "reason": "MISSING_FIELD", "partial": True}
    assert services.effective_project_attendance(f.actor, f.project.pk, "2026-10", {})["count"] == 2
    AttendanceMonthEffective.objects.filter(month=month, values__attendance_days="10").update(
        values={}
    )
    assert summary()["total_days"] == {"value": None, "reason": "MISSING_FIELD", "partial": True}


def test_invalid_month_is_rejected(metrics_fixture):
    import pytest
    from ninja.errors import HttpError

    from modules.annotation import services

    with pytest.raises(HttpError) as error:
        services.project_metrics(metrics_fixture.actor, metrics_fixture.project.pk, month="2026-13")
    assert error.value.status_code == 422


def test_output_date_range_is_independent_from_attendance_month(metrics_fixture, monkeypatch):
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.annotation.use_cases import project_metrics as domain

    f = metrics_fixture
    config = f.configure()
    source = config["logical_source_id"]
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        source_version=1,
        logical_source_id=source,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 11, 30),
    )
    for key, work_date, quantity in (
        ("before", date(2026, 9, 30), "3"),
        ("in-range", date(2026, 10, 15), "7"),
        ("after", date(2026, 11, 1), "11"),
    ):
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=job,
            logical_source_id=source,
            source_record_key=key,
            business_key=key,
            person_key=key,
            source_version=1,
            work_date=work_date,
            work_type="标注",
            person_type="内部",
            output_quantity=quantity,
            attendance_hours="1",
            confirmation_status="已确认",
        )
    attendance_starts = []
    monkeypatch.setattr(
        domain,
        "modern_metric_attendance",
        lambda actor, project_id, start, person_scope: attendance_starts.append(start) or [],
    )

    result = services.project_metrics(
        f.actor,
        f.project.pk,
        attendance_month="2026-11",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
    )

    assert result["date_from"] == date(2026, 10, 1)
    assert result["date_to"] == date(2026, 10, 31)
    assert result["output"]["metrics"]["total_output"]["value"] == "7.000000"
    assert attendance_starts == [date(2026, 11, 1)]


def test_metrics_without_output_dates_use_all_history_and_validate_date_pairs(metrics_fixture):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob

    f = metrics_fixture
    config = f.configure()
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        source_version=1,
        logical_source_id=config["logical_source_id"],
        date_from=date(2026, 9, 1),
        date_to=date(2026, 11, 30),
    )
    for key, work_date, quantity in (
        ("old", date(2026, 9, 30), "3"),
        ("new", date(2026, 11, 1), "11"),
    ):
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=job,
            logical_source_id=config["logical_source_id"],
            source_record_key=key,
            business_key=key,
            person_key=key,
            source_version=1,
            work_date=work_date,
            work_type="标注",
            person_type="内部",
            output_quantity=quantity,
            attendance_hours="1",
        )

    result = services.project_metrics(f.actor, f.project.pk, attendance_month="2026-11")

    assert result["date_from"] is None and result["date_to"] is None
    assert result["output"]["metrics"]["total_output"]["value"] == "14.000000"
    with pytest.raises(HttpError) as error:
        services.project_metrics(f.actor, f.project.pk, date_from=date(2026, 10, 1))
    assert error.value.status_code == 422


def test_metric_issue_endpoints_share_explicit_output_date_range(metrics_fixture):
    from modules.annotation import services

    f = metrics_fixture
    f.configure()
    query = {
        "date_from": date(2026, 10, 1),
        "date_to": date(2026, 10, 31),
        "offset": 0,
        "limit": 20,
    }

    data_issues = services.project_metric_data_issues(f.actor, f.project.pk, **query)
    person_issues = services.project_person_type_issues(f.actor, f.project.pk, **query)

    assert data_issues == {"count": 0, "items": []}
    assert person_issues == {"count": 0, "items": []}


def test_metrics_http_contract(metrics_fixture):
    from ninja.testing import TestClient

    from modules.annotation.output_api import router

    f = metrics_fixture
    response = TestClient(router).get(
        f"/projects/{f.project.pk}/metrics?month=2026-10", auth=f.actor
    )
    assert response.status_code == 200
    data = response.json()
    assert data["date_from"] == "2026-10-01"
    assert data["date_to"] == "2026-10-31"
    assert data["output"]["metrics"]["total_output"]["value"] is None
    assert data["output"]["source_status"] == "UNCONFIGURED"


def test_project_scope_cannot_be_bypassed_by_metrics(metrics_fixture):
    from django.http import Http404

    from modules.annotation import services
    from modules.annotation.models import Project
    from modules.hr.models import Person

    f = metrics_fixture
    outsider = Person.objects.create(name="Other", employee_no="METRIC-OTHER")
    project = Project.objects.create(
        project_code="METRIC-OTHER",
        project_name="Other",
        customer=f.project.customer,
        pm=outsider,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status="OPERATING",
    )
    with pytest.raises(Http404):
        services.project_metrics(f.actor, project.pk, month="2026-10")
    with pytest.raises(Http404):
        services.project_person_type_issues(f.actor, project.pk, month="2026-10")


def test_zero_hours_and_unclassified_people_are_explicit():
    assert summarize_metrics([row(1, hours="0")])["metrics"]["efficiency"]["reason"] == "ZERO_HOURS"
    data = summarize_metrics([row(1, person_type="")])
    assert data["metrics"]["internal_output"]["value"] == "0"
    assert data["metrics"]["internal_output"]["partial"] is True
    assert "UNKNOWN_PERSON_TYPE" in data["warnings"]


@pytest.mark.parametrize("source_type", ["全职", "QA", "项目经理", "线上实习生", ""])
def test_metrics_keep_frozen_identity_after_a_person_changes_type(source_type):
    fact = row(1, person_type=source_type)
    fact.person_id = 9
    fact.person = SimpleNamespace(person_type="EXTERNAL")
    fact.person_type_snapshot = {"source_kind": "internal"}
    result = summarize_metrics([fact])
    assert result["warnings"] == []
    assert result["unknown_type_rows"] == result["unknown_type_people"] == 0
    assert result["metrics"]["internal_output"]["value"] == "10"
    assert result["metrics"]["external_output"]["value"] == "0"


def test_unknown_or_conflicting_people_do_not_hide_known_subtotals():
    known = row(1)
    conflict = row(2, person_type="外部")
    conflict.person_id = 10
    conflict.person = SimpleNamespace(person_type="INTERNAL")
    conflict.person_type_snapshot = {"source_kind": "unknown", "reason": "IDENTITY_CONFLICT"}
    missing = row(3, person_type="未知")
    missing.person_key = "unknown-person"
    missing2 = row(4, person_type="未知")
    missing2.person_key = "unknown-person"
    external = row(5, person_type="兼职")
    result = summarize_metrics([known, conflict, missing, missing2, external])
    assert result["unknown_type_rows"] == 3
    assert result["unknown_type_people"] == 2
    assert result["metrics"]["internal_output"] == {
        "value": "10",
        "reason": "",
        "partial": True,
    }
    assert result["metrics"]["external_hours"]["value"] == "2"
    assert result["metrics"]["total_output"]["value"] == "50"


def test_issue_details_share_source_month_confirmation_and_authorization(
    metrics_fixture, monkeypatch
):
    from django.core.exceptions import PermissionDenied
    from ninja.testing import TestClient

    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.annotation.output_api import router
    from modules.annotation.use_cases import project_metrics as domain

    f = metrics_fixture
    config = f.configure()
    source = config["logical_source_id"]
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        source_version=1,
        logical_source_id=source,
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
    )
    for key, day, src, status, source_type in [
        ("good", date(2026, 10, 1), source, "已确认", "全职"),
        ("conflict-a", date(2026, 10, 2), source, "已确认", "外部"),
        ("conflict-b", date(2026, 10, 3), source, "已确认", "外部"),
        ("pending", date(2026, 10, 1), source, "待确认", "外部"),
        ("old-month", date(2026, 9, 1), source, "已确认", "外部"),
        ("old-source", date(2026, 10, 1), "old", "已确认", "外部"),
    ]:
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=job,
            source_version=1,
            logical_source_id=src,
            source_record_key=key,
            business_key=key,
            person_key="same-employee",
            person=f.person,
            employee_no=f.person.employee_no,
            person_type=source_type,
            person_type_snapshot={
                "source_kind": "internal" if source_type == "全职" else "unknown",
                "reason": "" if source_type == "全职" else "IDENTITY_CONFLICT",
            },
            work_date=day,
            confirmation_status=status,
            output_quantity="10",
            attendance_hours="2",
        )
    query = {"month": "2026-10", "confirmation_status": "已确认"}
    result = services.project_metrics(f.actor, f.project.pk, **query)["output"]
    assert result["unknown_type_rows"] == 2 and result["unknown_type_people"] == 1
    assert result["metrics"]["internal_output"]["value"] == "10.000000"
    issues = services.project_person_type_issues(f.actor, f.project.pk, **query, offset=1, limit=1)
    assert issues["count"] == 2 and len(issues["items"]) == 1
    item = issues["items"][0]
    assert item["work_date"] == date(2026, 10, 3)
    assert item["reason"] == "IDENTITY_CONFLICT"
    assert item["source_person_type"] == "外部" and item["master_person_type"] == "INTERNAL"
    response = TestClient(router).get(
        f"/projects/{f.project.pk}/metrics/person-type-issues?month=2026-10&limit=1", auth=f.actor
    )
    assert response.status_code == 200 and response.json()["count"] == 3
    monkeypatch.setattr(domain, "output_project_allowed", lambda *a, **kw: False)
    with pytest.raises(PermissionDenied):
        services.project_person_type_issues(f.actor, f.project.pk, **query)


def test_overlapping_summaries_cannot_produce_a_total():
    first = row(1, kind="SUMMARY", work_type="")
    first.subproject_identifier = "child"
    second = row(2, kind="SUMMARY", work_type="标注")
    data = summarize_metrics([first, second])
    assert data["metrics"]["total_output"]["value"] is None
    assert data["metrics"]["total_output"]["reason"] == "overlapping_summary_scopes"


def test_unfrozen_job_category_does_not_inherit_current_master():
    fact = row(1, person_type="全职")
    fact.person_id = 12
    fact.person = SimpleNamespace(person_type="INTERNAL")
    assert summarize_metrics([fact])["unknown_type_rows"] == 1
    assert summarize_metrics([fact], person_scope="internal")["detail_count"] == 0


def test_scoped_results_do_not_use_project_summaries_or_mix_units():
    first = row(1, quantity="5")
    first.raw_fields = {"单位": "条", "产出量": "5", "出勤工时": "2"}
    second = row(2, quantity="8")
    second.raw_fields = {"单位": "页", "产出量": "8", "出勤工时": "2"}
    third = row(3, kind="SUMMARY", quantity="100")
    scopes = summarize_metrics([first, second, third], person_scope="internal")
    assert scopes["summary_count"] == 0
    assert scopes["metrics"]["total_output"]["reason"] == "MIXED_UNITS"
    assert scopes["metrics"]["efficiency"]["reason"] == "MIXED_UNITS"
    assert scopes["metrics"]["internal_hours"]["value"] == "4"


def test_output_metric_scope_matches_cross_page_details_with_failed_source(metrics_fixture):
    from django.utils import timezone
    from ninja.testing import TestClient

    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.annotation.output_api import router

    f = metrics_fixture
    source = f.configure()["logical_source_id"]
    stamp = timezone.now()
    run = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        source_version=1,
        status="FAILED",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
        logical_source_id=source,
        finished_at=stamp,
    )
    for index, (kind, quantity, type_snapshot, confirmation) in enumerate(
        [("DETAIL", "2", "external", "已确认")] * 23
        + [
            ("DETAIL", "0", "internal", "已确认"),
            ("DETAIL", "3", "unknown", "已确认"),
            ("SUMMARY", "49", "", "已确认"),
            ("DETAIL", "100", "external", "待确认"),
        ]
    ):
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=run,
            source_version=1,
            logical_source_id=source,
            source_record_key=f"scope:{index}",
            business_key=f"scope:{index}",
            person_key=f"person:{index + 1}",
            work_date=date(2026, 10, 1),
            record_kind=kind,
            work_type="标注",
            person_type="全职",
            person_type_snapshot={"source_kind": type_snapshot} if type_snapshot else {},
            confirmation_status=confirmation,
            output_quantity=quantity,
            attendance_hours="1",
            normalized_fields={"产出量": quantity, "出勤工时": "1", "产出单位": "条"},
        )
    client = TestClient(router)
    root = f"/projects/{f.project.pk}"
    filter_query = "month=2026-10&confirmation_status=已确认"

    def metrics(scope):
        response = client.get(
            root + "/metrics?" + filter_query + "&person_scope=" + scope, auth=f.actor
        )
        assert response.status_code == 200
        return response.json()

    external = metrics("external")["output"]
    assert external["detail_count"] == external["people_count"] == 23
    assert external["summary_count"] == 0 and external["metrics"]["total_output"]["value"] == "46"
    assert external["last_sync_status"] == "FAILED"
    assert "internal_output" not in external["metrics"]
    internal = metrics("internal")["output"]
    assert internal["metrics"]["total_output"]["value"] == "0"
    assert metrics("all")["output"]["unknown_type_rows"] == 1
    assert metrics("external")["attendance"] is None
    url = (
        root + f"/output-records?logical_source_id={source}&date_from=2026-10-01"
        "&date_to=2026-10-31&confirmation_status=已确认&person_scope=external"
    )
    pages = [client.get(url + f"&offset={offset}", auth=f.actor).json() for offset in (0, 20)]
    assert [page["count"] for page in pages] == [23, 23]
    details = [row for page in pages for row in page["items"]]
    assert len(details) == len({r["id"] for r in details}) == 23
    assert set(r["person_category"] for r in details) == {"external"}
    assert sum(int(r["normalized_fields"]["产出量"]) for r in details) == 46


def test_project_attendance_filter_uses_pm_month_scope_and_record_time_identity(
    metrics_fixture, monkeypatch
):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services
    from modules.annotation.use_cases import project_metrics as domain
    from modules.hr.models import Person

    f = metrics_fixture
    monkeypatch.setattr(domain, "output_project_allowed", lambda *args: False)
    f.actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation",
            codename="view_monthly_attendance",
        )
    )
    month = date(2026, 10, 1)
    stamp = timezone.now()
    owner_month = AttendanceMonth.objects.create(month=month, owner_pm=f.person)
    change = AttendanceMonthChange.objects.create(
        month=owner_month,
        actor=f.actor,
        status="APPLIED",
        submitted_at=stamp,
        idempotency_key=uuid4(),
    )
    groups = ["internal"] + ["external"] * 21 + ["unknown", "conflict"]
    for index, category in enumerate(groups, start=1):
        # The current type deliberately disagrees with the immutable identity captured on the row.
        person = Person.objects.create(
            name=f"记录{index}", person_type="EXTERNAL" if category == "internal" else "INTERNAL"
        )
        number = {
            "internal": f"MCE{index:08}",
            "external": f"EXT{index:010}",
            "unknown": "LEGACY" + str(index),
            "conflict": f"MCE{index:08}",
        }[category]
        days = {
            "attendance_days": "0"
            if category == "internal"
            else "2"
            if category == "external"
            else "1"
        }
        detail = AttendanceMonthRow.objects.create(
            change=change,
            ordinal=index,
            person=person,
            project=f.project,
            role="OPERATOR",
            employee_no=number if index != 2 else "historical-number",
            name=person.name,
            scope_snapshot={"person_kind": "external"}
            if index == 2 or category == "conflict"
            else {},
        )
        AttendanceMonthEffective.objects.create(
            month=owner_month,
            project=f.project,
            person=person,
            row=detail,
            values=days,
            effective_at=stamp,
            submitted_at=stamp,
        )
    # Same project/person under a different PM month is not visible merely because this PM
    # now owns the project. Metrics and both detail pages must all omit the hidden record.
    foreign_month = AttendanceMonth.objects.create(owner_pm=person, month=month)
    foreign = AttendanceMonthChange.objects.create(
        month=foreign_month,
        actor=f.actor,
        status="APPLIED",
        submitted_at=stamp,
        idempotency_key=uuid4(),
    )
    hidden = AttendanceMonthRow.objects.create(
        change=foreign, ordinal=1, person=person, project=f.project, employee_no="EXT0000000999"
    )
    AttendanceMonthEffective.objects.create(
        month=foreign_month,
        project=f.project,
        person=person,
        row=hidden,
        values={"attendance_days": "900"},
        effective_at=stamp,
        submitted_at=stamp,
    )
    results = services.project_metrics(
        f.actor, f.project.pk, month="2026-10", person_scope="external"
    )
    summary = results["attendance"]
    assert results["output"] is None
    assert summary["row_count"] == summary["people_count"] == 21
    assert summary["total_days"]["value"] == "42" and not summary["unknown_type_rows"]
    pages = [
        services.effective_project_attendance(
            f.actor, f.project.pk, "2026-10", {"person_scope": "external", "offset": offset}
        )
        for offset in (0, 20)
    ]
    assert [p["count"] for p in pages] == [21, 21]
    rows = [entry for page in pages for entry in page["items"]]
    assert len({entry["person_key"] for entry in rows}) == 21
    assert {entry["person_category"] for entry in rows} == {"external"}
    assert sum(int(entry["values"]["attendance_days"]) for entry in rows) == 42
    all_rows = services.effective_project_attendance(f.actor, f.project.pk, "2026-10", {})
    assert all_rows["count"] == 24
    all_summary = services.project_metrics(f.actor, f.project.pk, month="2026-10")["attendance"]
    assert all_summary["row_count"] == 24 and all_summary["unknown_type_rows"] == 2
    zero = services.project_metrics(f.actor, f.project.pk, month="2026-10", person_scope="internal")
    assert zero["attendance"]["total_days"]["value"] == "0"
    empty = services.project_metrics(
        f.actor, f.project.pk, month="2026-11", person_scope="external"
    )
    assert empty["attendance"]["total_days"]["reason"] == "NO_DATA"
    f.actor.user_permissions.remove(
        Permission.objects.get(
            content_type__app_label="annotation",
            codename="view_monthly_attendance",
        )
    )
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(
            f.actor, f.project.pk, "2026-10", {"person_scope": "all"}
        )
