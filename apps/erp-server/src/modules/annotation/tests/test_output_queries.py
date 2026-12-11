import pytest
from django.contrib.auth.models import Permission
from ninja.testing import TestClient

from modules.annotation import services
from modules.annotation.output_api import router
from modules.iam.models import User


def test_ninja_records_pagination_and_summary(sync_fixture):
    f = sync_fixture
    f.sync([f.row(确认状态="待确认"), f.row(日期="2026-10-11", 确认状态="已确认")])
    client = TestClient(router)
    result = client.get(f"/projects/{f.project.pk}/output-records?limit=1", auth=f.actor)
    assert result.status_code == 200
    assert result.json()["count"] == 2 and len(result.json()["items"]) == 1
    key = result.json()["items"][0]["person_key"]
    person = client.get(f"/projects/{f.project.pk}/output-people/{key}/records", auth=f.actor)
    assert person.status_code == 200 and person.json()["count"] == 2
    assert (
        client.get(f"/projects/{f.project.pk}/output-records?limit=0", auth=f.actor).status_code
        == 422
    )


def test_output_records_ordered_newest_first_across_pages_and_scopes(sync_fixture):
    from datetime import UTC, datetime

    from modules.annotation.models import ProjectOutputFact

    f = sync_fixture
    f.sync(
        [
            f.row(日期="2026-10-03", 子任务名称="早日任务"),
            f.row(日期="2026-10-12", 子任务名称="同日较早更新"),
            f.row(日期="2026-10-08", 子任务名称="中间任务"),
            f.row(日期="2026-10-12", 子任务名称="同日较晚更新"),
            f.row(日期="2026-10-14", 子任务名称="当天记录"),
        ]
    )
    earlier = ProjectOutputFact.objects.get(
        project=f.project, work_date="2026-10-12", normalized_fields__子任务名称="同日较早更新"
    )
    later = ProjectOutputFact.objects.get(
        project=f.project, work_date="2026-10-12", normalized_fields__子任务名称="同日较晚更新"
    )
    ProjectOutputFact.objects.filter(pk=earlier.pk).update(
        updated_at=datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    )
    ProjectOutputFact.objects.filter(pk=later.pk).update(
        updated_at=datetime(2026, 10, 12, 18, 0, tzinfo=UTC)
    )

    client = TestClient(router)
    page1 = client.get(
        f"/projects/{f.project.pk}/output-records?date_from=2026-09-29&date_to=2026-10-13&offset=0&limit=2",
        auth=f.actor,
    )
    page2 = client.get(
        f"/projects/{f.project.pk}/output-records?date_from=2026-09-29&date_to=2026-10-13&offset=2&limit=2",
        auth=f.actor,
    )
    assert page1.status_code == 200 and page2.status_code == 200
    assert page1.json()["count"] == 4
    combined = page1.json()["items"] + page2.json()["items"]
    assert [(item["work_date"], item["normalized_fields"]["子任务名称"]) for item in combined] == [
        ("2026-10-12", "同日较晚更新"),
        ("2026-10-12", "同日较早更新"),
        ("2026-10-08", "中间任务"),
        ("2026-10-03", "早日任务"),
    ]

    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])
    f.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    scoped_actor = User.objects.get(pk=f.actor.pk)
    scoped = client.get(
        f"/projects/{f.project.pk}/output-records?date_from=2026-09-29&date_to=2026-10-13&person_scope=internal",
        auth=scoped_actor,
    )
    assert scoped.status_code == 200
    assert [
        (item["work_date"], item["normalized_fields"]["子任务名称"])
        for item in scoped.json()["items"]
    ] == [
        ("2026-10-12", "同日较晚更新"),
        ("2026-10-12", "同日较早更新"),
        ("2026-10-08", "中间任务"),
        ("2026-10-03", "早日任务"),
    ]


def test_source_editor_cannot_sync_or_read_facts(output_fixture):
    from django.core.exceptions import PermissionDenied

    f = output_fixture
    editor = User.objects.create_user(username="source-only")
    editor.user_permissions.add(
        Permission.objects.get(
            codename="manage_project_output_configuration", content_type__app_label="annotation"
        )
    )
    assert not services.output_sync_allowed(editor, f.project)
    with pytest.raises(PermissionDenied):
        services.output_records(editor, f.project.pk, {})


def test_outsider_denied_and_stale_superuser_loss(sync_fixture):
    from django.core.exceptions import PermissionDenied

    outsider = User.objects.create_user(username="outsider-facts")
    with pytest.raises(PermissionDenied):
        services.output_projects(outsider, {})
    admin = User.objects.create_superuser(username="facts-admin")
    assert services.output_projects(admin, {})["count"] == 1
    User.objects.filter(pk=admin.pk).update(is_superuser=False)
    assert admin.is_superuser
    with pytest.raises(PermissionDenied):
        services.output_projects(admin, {})


def test_intersecting_nonnested_summary_scopes_do_not_publish_guessed_total(sync_fixture):
    from modules.annotation.models import Project

    f = sync_fixture
    child = Project.objects.create(
        project_code="CROSS-CHILD",
        project_name="Child",
        parent=f.project,
        customer=f.project.customer,
    )
    f.sync(
        [
            f.row(人员类型="项目汇总", 工号="", 姓名="", 产出量="20"),
            f.row(
                人员类型="项目汇总",
                工号="",
                姓名="",
                子项目标识=str(child.pk),
                工作类型="",
                产出量="15",
            ),
        ]
    )
    result = services.output_summary(f.actor, f.project.pk, {})
    assert result["basis"] == "AMBIGUOUS_SOURCE_SUMMARIES"
    assert result["totals"] == {} and result["error_code"] == "overlapping_summary_scopes"


class CountedScope(str):
    comparisons = 0
    __hash__ = str.__hash__

    def __eq__(self, other):
        type(self).comparisons += 1
        return super().__eq__(other)


@pytest.mark.parametrize("size", [1, 10, 50])
def test_summary_scope_lookup_work_is_linear(sync_fixture, size, record_property):
    from copy import copy

    from modules.annotation.models import ProjectOutputFact
    from modules.annotation.use_cases.output_queries import summarize_output_rows

    f = sync_fixture
    f.sync([f.row(人员类型="项目汇总", 工号="", 姓名="", 产出量="20")])
    original = ProjectOutputFact.objects.get(project=f.project)
    facts = []
    for index in range(size):
        fact = copy(original)
        fact.pk = None
        fact.source_record_key = f"scale-{index}"
        fact.business_key = f"scale-{index}"
        fact.subproject_identifier = f"subproject-{index}"
        fact.work_type = "work"
        facts.append(fact)
    ProjectOutputFact.objects.filter(project=f.project).delete()
    ProjectOutputFact.objects.bulk_create(facts)
    rows = list(ProjectOutputFact.objects.filter(project=f.project))
    for row in rows:
        row.subproject_identifier = CountedScope(row.subproject_identifier)
    CountedScope.comparisons = 0
    result = summarize_output_rows(f.project.pk, rows, include_fact_ids=True)
    assert result["totals"]["output_quantity"] == str(original.output_quantity * size)
    assert len(result["contributing_fact_ids"]) == size
    record_property("scope_comparisons", CountedScope.comparisons)
    print({"summary_count": size, "scope_comparisons": CountedScope.comparisons})
    assert CountedScope.comparisons <= 12 * size


def test_indexed_summary_scopes_match_coverage_for_every_scope_combination():
    from datetime import date, timedelta
    from decimal import Decimal
    from itertools import product
    from types import SimpleNamespace

    from modules.annotation.use_cases.output_queries import summarize_output_rows

    day = date(2026, 10, 10)
    scopes = list(product(("", "a", "b"), ("", "x", "y")))
    metrics = ("output_quantity", "effective_quantity", "attendance_hours")

    def fact(pk, subproject, work_type, kind="SUMMARY", work_date=day):
        return SimpleNamespace(
            pk=pk,
            work_date=work_date,
            subproject_identifier=subproject,
            work_type=work_type,
            record_kind=kind,
            output_quantity=Decimal(pk),
            effective_quantity=None if pk % 2 else Decimal(pk),
            attendance_hours=Decimal(0),
        )

    def covers(summary, row):
        return (
            summary.work_date == row.work_date
            and (
                not summary.subproject_identifier
                or summary.subproject_identifier == row.subproject_identifier
            )
            and (not summary.work_type or summary.work_type == row.work_type)
        )

    details = [fact(20 + i, sub, work, "DETAIL") for i, (sub, work) in enumerate(scopes)]
    details.append(fact(40, "a", "x", "DETAIL", day + timedelta(days=1)))
    for mask in range(1 << len(scopes)):
        summaries = [fact(i + 1, *scope) for i, scope in enumerate(scopes) if mask & (1 << i)]
        selected = [
            row
            for row in summaries
            if not any(
                parent.pk != row.pk
                and covers(parent, row)
                and (parent.subproject_identifier, parent.work_type)
                != (row.subproject_identifier, row.work_type)
                for parent in summaries
            )
        ]
        ambiguous = any(
            (
                not a.subproject_identifier
                or not b.subproject_identifier
                or a.subproject_identifier == b.subproject_identifier
            )
            and (not a.work_type or not b.work_type or a.work_type == b.work_type)
            and not covers(a, b)
            and not covers(b, a)
            for index, a in enumerate(selected)
            for b in selected[index + 1 :]
        )
        result = summarize_output_rows(
            1, summaries + details, include_completeness=True, include_fact_ids=True
        )
        if ambiguous:
            assert result["error_code"] == "overlapping_summary_scopes", mask
            assert result["totals"] == {}
            continue
        contributing = selected + [
            row for row in details if not any(covers(s, row) for s in selected)
        ]
        totals = {}
        for row in contributing:
            for metric in metrics:
                value = getattr(row, metric)
                if value is not None:
                    totals[metric] = totals.get(metric, 0) + value
        assert result["totals"] == {key: str(value) for key, value in totals.items()}, mask
        assert result["contributing_fact_ids"] == [row.pk for row in contributing], mask
        assert result["incomplete_metrics"] == [
            metric
            for metric in metrics
            if any(getattr(row, metric) is None for row in contributing)
        ], mask


def test_output_projects_ordered_newest_first_across_pages_and_search(output_fixture):
    from datetime import UTC, datetime

    from modules.annotation.models import Project

    f = output_fixture
    nov = Project.objects.create(
        project_code="OP-20261110-1",
        project_name="同步列表十一月",
        customer=f.project.customer,
        pm=f.person,
    )
    dec_first = Project.objects.create(
        project_code="OP-20261201-1",
        project_name="同步列表十二月甲",
        customer=f.project.customer,
        pm=f.person,
    )
    dec_second = Project.objects.create(
        project_code="OP-20261201-2",
        project_name="同步列表十二月乙",
        customer=f.project.customer,
        pm=f.person,
    )
    older_higher_id = Project.objects.create(
        project_code="OP-20261028-1",
        project_name="同步列表十月补录",
        customer=f.project.customer,
        pm=f.person,
    )
    Project.objects.filter(pk=f.project.pk).update(
        created_at=datetime(2026, 10, 27, 8, 0, tzinfo=UTC)
    )
    Project.objects.filter(pk=older_higher_id.pk).update(
        created_at=datetime(2026, 10, 28, 8, 0, tzinfo=UTC)
    )
    Project.objects.filter(pk=nov.pk).update(created_at=datetime(2026, 11, 10, 8, 0, tzinfo=UTC))
    same_time = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    Project.objects.filter(pk__in=(dec_first.pk, dec_second.pk)).update(created_at=same_time)

    expected_ids = [dec_second.pk, dec_first.pk, nov.pk, older_higher_id.pk, f.project.pk]
    client = TestClient(router)
    p1 = client.get("/output-projects?offset=0&limit=3", auth=f.actor)
    p2 = client.get("/output-projects?offset=3&limit=3", auth=f.actor)
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["count"] == 5
    assert [row["project_id"] for row in p1.json()["items"] + p2.json()["items"]] == expected_ids

    filtered = client.get("/output-projects?search=同步列表&offset=0&limit=20", auth=f.actor)
    assert filtered.status_code == 200
    assert [row["project_id"] for row in filtered.json()["items"]] == [
        dec_second.pk,
        dec_first.pk,
        nov.pk,
        older_higher_id.pk,
    ]
