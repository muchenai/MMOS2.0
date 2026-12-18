from datetime import date, datetime, timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases import output_dispatch, output_requests, output_sources
from modules.integration.dto.project_tables import OUTPUT_COLUMNS, ProjectTableSnapshot
from modules.integration.use_cases.project_tables import _snapshot

from . import test_intern_rests as rests
from . import test_personnel_loans as loans
from . import test_personnel_transfers as transfers
from .test_intern_rests import intern as intern
from .test_personnel_reconciliation import configure, publish
from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster
from .test_scheduling_workspace import ROOT, authenticated_client

pytestmark = pytest.mark.django_db


def test_hxfp067_decide_after_cancel_returns_version_conflict_not_forbidden(roster):
    """HXFP-067: 取消与审批并发时，原审批侧后到请求返回 VERSION_CONFLICT 而非 FORBIDDEN。"""
    f = roster
    pending = transfers.request(f, transfers.release(f, starts_on=TODAY))
    cancelled = services.cancel_personnel_transfers(
        f.receiver, request_key="cancel-first", rows=[transfers.edit_row(f, pending)]
    )[0]
    assert cancelled["status"] == "SUCCEEDED"

    # 原 PM 持旧版本审批 -> 返回 VERSION_CONFLICT（不返回 FORBIDDEN）
    late = transfers.decide(f, pending, key="late-approve")
    assert late["status"] == "FAILED"
    assert late["error_code"] == "VERSION_CONFLICT"
    plan = PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"])
    assert plan.status == "CANCELLED"
    assert plan.version == 2


def test_hxfp098_active_rest_without_output_shows_needs_verification(intern):
    """HXFP-098: 调休区间内无产出时，详情返回独立 output_check=NEEDS_VERIFICATION。"""
    f = intern
    active = rests.start(rests.plan(f, starts_on=TODAY))
    assert active["status"] == "ACTIVE"
    client = authenticated_client(f.original)
    res = client.get(
        ROOT + "rows",
        {
            "view": "rests",
            "project_id": f.source.pk,
            "arrangement_id": active["arrangement_id"],
        },
    )
    assert res.status_code == 200
    item = res.json()["items"][0]
    assert item["output_check"] == {
        "work_date": TODAY.isoformat(),
        "status": "NEEDS_VERIFICATION",
        "projects": [],
    }


def test_hxfp103_same_pm_attendance_without_work_does_not_create_backfill_todo(roster):
    """HXFP-103: 同 PM 同日出勤（即便无 WORK 安排）不生成跨 PM UNCOVERED 补办待办，产出保持不变。"""
    f = roster
    configure(f)
    # 制造同 PM 下的另一项目但没有为 worker 建立 WORK 安排
    f.extra.pm = f.original_person
    f.extra.save(update_fields=["pm"])
    PersonnelArrangement.objects.filter(person=f.worker, project=f.extra, kind="WORK").delete()
    SchedulingProjectManagerPeriod.objects.get_or_create(
        project=f.extra,
        manager=f.original_person,
        starts_on=TODAY - timedelta(days=5),
        defaults={"evidence": f.evidence, "confirmed_by": f.original},
    )
    fact = loans.create_hours(f, f.extra, "8", day=TODAY)
    publish(fact)

    assert not PersonnelOutputCase.objects.filter(
        project=f.extra, person_id=f.worker.pk, reason="UNCOVERED", closed_at__isnull=True
    ).exists()
    assert not services.personnel_schedule_todos(f.original, category="cases")
    assert services.scheduling_pending_inbox_items(f.original) == []
    fact.refresh_from_db()
    assert fact.project_id == f.extra.pk
    assert str(fact.attendance_hours) == "8.000000"


def test_hxfp120_cases_exposes_source_sync_status_on_failure(roster):
    """HXFP-120: 产出来源整体同步失败时，核实页返回上次成功时间与最新失败原因。"""
    f = roster
    now = timezone.now()
    ProjectOutputSyncJob.objects.create(
        project=f.source,
        status="SUCCEEDED",
        date_from=TODAY - timedelta(days=3),
        date_to=TODAY,
        source_version=1,
        logical_source_id="src-120",
        finished_at=now - timedelta(hours=2),
    )
    ProjectOutputSyncJob.objects.create(
        project=f.source,
        status="FAILED",
        date_from=TODAY - timedelta(days=1),
        date_to=TODAY,
        source_version=1,
        logical_source_id="src-120",
        error_code="upstream_timeout",
        finished_at=now - timedelta(minutes=10),
    )
    client = authenticated_client(f.original)
    body = client.get(ROOT + "rows", {"view": "cases", "project_id": f.source.pk}).json()
    sync = body["source_sync"]
    assert sync is not None
    assert sync["last_success_at"] is not None
    assert sync["latest_failed_at"] is not None
    assert sync["latest_error_code"] == "upstream_timeout"
    assert sync["failed_project_names"] == [f.source.project_name]

    # 多选框只有一个值时，来源提示应与原单项目查询一致。
    def source_status(*projects):
        response = client.get(
            ROOT + "rows", {"view": "cases", "project_ids": [p.pk for p in projects]}
        )
        assert response.status_code == 200
        return response.json()["source_sync"]

    assert source_status(f.extra) is None
    assert source_status(f.source) == sync
    assert source_status(f.source, f.extra) == sync
    for status, minutes in (("PARTIAL", 5), ("FAILED", 3), ("SUCCEEDED", 1)):
        ProjectOutputSyncJob.objects.create(
            project=f.source,
            status=status,
            date_from=TODAY,
            date_to=TODAY,
            source_version=1,
            logical_source_id="src-120",
            finished_at=now - timedelta(minutes=minutes),
        )
    recovered = source_status(f.source, f.extra)
    assert recovered["failed_project_names"] is None
    assert datetime.fromisoformat(recovered["last_success_at"]) == now - timedelta(minutes=1)


def test_hxfp151_delivery_line_fields_do_not_fallback_to_unrelated_project_fields(output_fixture):
    """HXFP-151: 交付线归属四字段缺失时返回 None，不回退 project_tag / remarks / requirement。"""
    fixture = output_fixture
    fixture.project.is_legacy = False
    fixture.project.project_origin = "HISTORICAL_IMPORT"
    fixture.project.business_type = "主交付线"
    fixture.project.project_tag = "普通项目标签"
    fixture.project.remarks = "普通项目通用备注"
    fixture.project.historical_import_metadata = {}
    fixture.project.save(
        update_fields=[
            "is_legacy",
            "project_origin",
            "business_type",
            "project_tag",
            "remarks",
            "historical_import_metadata",
        ]
    )
    fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )

    row = next(
        item
        for item in services.person_project_associations(fixture.actor, fixture.person.pk)
        if item["project_id"] == fixture.project.pk
    )
    assert row["delivery_line"] == "主交付线"
    assert row["delivery_line_auto"] is None
    assert row["delivery_line_backup"] is None
    assert row["delivery_line_note"] is None


def test_hxfp183_output_sync_respects_sync_effective_from_cutoff(sync_fixture, monkeypatch):
    """HXFP-183: 配置生效日截断定时调度、手动请求和同步执行，早于生效日的记录与补填均不读取。"""
    f = sync_fixture
    cutoff = date(2026, 10, 10)
    saved = f.configure(version=f.config.version, sync_effective_from=cutoff)
    assert saved["sync_effective_from"] == cutoff
    config = ProjectOutputConfiguration.objects.get(project=f.project)

    # 1. 手动请求早于生效日 -> 422 拒绝
    with pytest.raises(HttpError) as exc:
        output_requests.request_output_sync(
            f.actor,
            f.project.pk,
            {
                "version": config.version,
                "date_from": cutoff - timedelta(days=1),
                "date_to": cutoff,
                "idempotency_key": uuid4(),
                "reason": "test",
            },
        )
    assert exc.value.status_code == 422

    # 2. 定时调度：早于生效日不调度；生效日后截断 date_from 至 sync_effective_from
    monkeypatch.setattr(output_dispatch, "enqueue_output_sync", lambda _pk: True)
    before_at = timezone.make_aware(
        timezone.datetime(cutoff.year, cutoff.month, cutoff.day, 12, 0)
    ) - timedelta(days=1)
    assert output_dispatch.schedule_output_sync(slot="DAILY", at=before_at) == 0

    after_at = timezone.make_aware(
        timezone.datetime(cutoff.year, cutoff.month, cutoff.day, 12, 0)
    ) + timedelta(days=3)
    assert output_dispatch.schedule_output_sync(slot="DAILY", at=after_at) >= 1
    scheduled_job = (
        ProjectOutputSyncJob.objects.filter(project=f.project, trigger="SCHEDULED")
        .order_by("-pk")
        .first()
    )
    assert scheduled_job is not None
    assert scheduled_job.date_from == cutoff
    scheduled_job.status = "CANCELED"
    scheduled_job.save(update_fields=["status"])

    # 3. 执行同步时，即便来源表补填了早于生效日的正常/异常行，也只入库生效日及之后的记录
    early_row = f.row(日期=(cutoff - timedelta(days=2)).isoformat())
    early_bad_row = f.row(日期=(cutoff - timedelta(days=1)).isoformat(), 产出量="bad")
    valid_row = f.row(日期=cutoff.isoformat())
    snapshot = ProjectTableSnapshot(
        tuple(OUTPUT_COLUMNS),
        (early_row, early_bad_row, valid_row),
        True,
        "SOURCE",
        (),
        deletion_verified=True,
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        trigger="MANUAL",
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        frozen_source=output_sources._state(config),
        date_from=cutoff - timedelta(days=3),
        date_to=cutoff,
    )
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED"
    saved_dates = list(
        ProjectOutputFact.objects.filter(project=f.project).values_list("work_date", flat=True)
    )
    assert saved_dates == [cutoff]


def test_hxfp198_parent_record_key_populated_for_internal_and_external_rows(sync_fixture):
    """HXFP-198: 来源列「人员产出记录标识」写入结构化 parent_record_key，外部人员不关联人员主库。"""
    f = sync_fixture
    headers = [*OUTPUT_COLUMNS, "人员产出记录标识"]
    internal = f.row(工作类型="标注")
    external = f.row(
        工号="EXT-99", 姓名="外部员", 人员类型="外包", 外部人员类型="外包", 工作类型="标注"
    )
    rows_matrix = [
        headers,
        [internal.values.get(c) if c != "人员产出记录标识" else "PARENT-INT-1" for c in headers],
        [external.values.get(c) if c != "人员产出记录标识" else "PARENT-EXT-1" for c in headers],
    ]
    snap = _snapshot(rows_matrix, "SOURCE")
    assert [r.parent_record_key for r in snap.rows] == ["PARENT-INT-1", "PARENT-EXT-1"]

    job = f.sync(snap.rows, headers=headers)
    assert job.status == "SUCCEEDED"
    facts = list(ProjectOutputFact.objects.filter(project=f.project).order_by("parent_record_key"))
    assert len(facts) == 2
    by_parent = {fact.parent_record_key: fact for fact in facts}
    assert set(by_parent) == {"PARENT-INT-1", "PARENT-EXT-1"}
    assert by_parent["PARENT-INT-1"].person_id == f.person.pk
    assert by_parent["PARENT-EXT-1"].person_id is None
    assert by_parent["PARENT-EXT-1"].person_type == "外包"
    assert by_parent["PARENT-EXT-1"].person_key != ""
