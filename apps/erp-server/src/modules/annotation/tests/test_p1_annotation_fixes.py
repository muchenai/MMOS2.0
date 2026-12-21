"""Regression tests for Annotation P1 review fixes (P1-11 and P1-14)."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from modules.annotation import models as ann_models
from modules.annotation import services as annotation_services
from modules.annotation.models import PersonnelArrangement
from modules.hr.models import Person
from modules.integration import services as integration

from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster
from .test_project_metrics import metrics_fixture as metrics_fixture
from .test_scheduling_workspace import ROOT, authenticated_client

pytestmark = pytest.mark.django_db


def test_p1_11_shared_base_project_rename_and_non_numeric_error_exclude_stale_output_facts(
    metrics_fixture, sync_fixture, monkeypatch
):
    """[P1-11] 共享 BASE 跨项目改名须清理原项目旧产出；后续非数字行错误须隔离且不得复活旧数量。"""
    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )

    def sync_rows(rows):
        snapshot = integration.ProjectTableSnapshot(
            tuple(integration.OUTPUT_COLUMNS),
            tuple(rows),
            True,
            "SOURCE",
            (),
        )
        monkeypatch.setattr(integration, "read_project_table_source", lambda *a, **kw: snapshot)
        job = f.job()
        ann_models.ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
            date_from=date(2026, 10, 10), date_to=date(2026, 10, 10)
        )
        annotation_services.execute_output_sync(job.pk)
        return ann_models.ProjectOutputSyncJob.objects.get(pk=job.pk)

    r1_orig = f.row(日期="2026-10-10", 确认状态="已确认", 工作类型="标注", 产出量="100")
    r2_keep = f.row(日期="2026-10-10", 确认状态="已确认", 工作类型="标注", 产出量="5")
    sync_rows(
        [
            integration.ProjectTableRow("r1", dict(r1_orig.values)),
            integration.ProjectTableRow("r2", dict(r2_keep.values)),
        ]
    )
    assert ann_models.ProjectOutputFact.objects.filter(project=f.project).count() == 2

    # r1 改归其他项目，r2 先出现数字错误再变为非法工作类型 -> r1 被删除，r2 持续被隔离不得复活
    r1_moved = {**dict(r1_orig.values), "项目名称": "其他共享项目乙"}
    r2_num_err = dict(
        f.row(日期="2026-10-10", 确认状态="已确认", 工作类型="标注", 产出量="bad").values
    )
    sync_rows(
        [
            integration.ProjectTableRow("r1", r1_moved),
            integration.ProjectTableRow("r2", r2_num_err),
        ]
    )
    assert not ann_models.ProjectOutputFact.objects.filter(
        project=f.project, source_record_key="r1"
    ).exists()

    r2_type_err = dict(
        f.row(日期="2026-10-10", 确认状态="已确认", 工作类型="非法工作类型", 产出量="bad").values
    )
    j3 = sync_rows([integration.ProjectTableRow("r2", r2_type_err)])
    assert j3.row_errors.get().code == "invalid_work_type"
    output = annotation_services.project_metrics(
        f.actor, f.project.pk, month="2026-10", confirmation_status="已确认"
    )["output"]
    assert output["detail_count"] == 0
    assert output["metrics"]["total_output"]["value"] is None


def test_p1_14_resignation_closes_work_arrangement_and_excludes_from_live_roster(loan_roster):
    """[P1-14] 员工离职生效后关闭在岗 WORK 排班并从当前排班名册（view='roster'）中剔除。"""
    f = loan_roster
    arr, _ = PersonnelArrangement.objects.get_or_create(
        person=f.worker,
        project=f.source,
        kind="WORK",
        status="ACTIVE",
        defaults={"manager": f.original_person, "starts_on": TODAY - timedelta(days=10)},
    )
    annotation_services.end_person_project_members(
        actor=f.original,
        person_id=f.worker.pk,
        effective_at=timezone.now() - timedelta(days=1),
        source_change_id=14,
    )
    f.worker.employment_status = Person.EmploymentStatus.LEFT
    f.worker.save(update_fields=["employment_status"])
    arr.refresh_from_db()
    assert arr.status == "ENDED"

    client = authenticated_client(f.original)
    live_roster = client.get(ROOT + "rows", {"view": "roster", "project_id": f.source.pk}).json()
    person_ids = [row["person_id"] for row in live_roster["items"]]
    assert f.worker.pk not in person_ids


def test_n05_resignation_closes_active_secondment_and_rehire_does_not_revive_it(
    loan_roster, monkeypatch
):
    """[N05] 离职生效时必须关闭 ACTIVE/待生效借调（SECONDMENT），同档复聘不得复活旧借调关系。"""
    from modules.annotation.tests import test_personnel_loans as loans
    from modules.annotation.tests.test_personnel_transfers import release, set_date

    f = loan_roster
    pending = loans.request(f, release(f, starts_on=TODAY))
    confirmed = loans.decide(f, pending, actor=f.pa)
    active = loans.start(confirmed)
    assert PersonnelArrangement.objects.filter(
        pk=active["arrangement_id"], kind="SECONDMENT", status="ACTIVE"
    ).exists()

    def target_roster_ids():
        res = authenticated_client(f.receiver).get(
            ROOT + "rows", {"view": "roster", "project_id": f.target.pk}
        )
        assert res.status_code == 200
        return [row["person_id"] for row in res.json()["items"]]

    assert f.worker.pk in target_roster_ids()
    set_date(monkeypatch, TODAY + timedelta(days=1))
    annotation_services.end_person_project_members(
        actor=f.original,
        person_id=f.worker.pk,
        effective_at=timezone.now().replace(hour=0),
        source_change_id=505,
    )
    f.worker.employment_status = Person.EmploymentStatus.LEFT
    f.worker.save(update_fields=["employment_status"])
    loan_row = PersonnelArrangement.objects.get(pk=active["arrangement_id"])
    assert loan_row.status == "ENDED"
    assert f.worker.pk not in target_roster_ids()

    set_date(monkeypatch, TODAY + timedelta(days=20))
    f.worker.employment_status = Person.EmploymentStatus.EMPLOYED
    f.worker.hire_date = TODAY + timedelta(days=20)
    f.worker.save(update_fields=["employment_status", "hire_date"])
    assert f.worker.pk not in target_roster_ids()


def test_n08_terminal_project_withdraws_published_release_allowing_republish(roster):
    """[N08] 项目进入终态结项时应撤回该项目的有效预释放，不得阻断员工在另一在项项目重新发布。"""
    from modules.annotation.tests.test_personnel_transfers import pool, release

    f = roster
    assert release(f)["status"] == "SUCCEEDED"
    assert len(pool(f)) == 1
    f.source.status = "CLOSED"
    f.source.save(update_fields=["status"])
    annotation_services.end_project_members(
        actor=f.original,
        project_id=f.source.pk,
        effective_at=timezone.now(),
        source="project_status:OPERATING->CLOSED",
    )
    assert not pool(f)
    after = release(f, key="n08-republish", project_id=f.extra.pk)
    assert after["status"] == "SUCCEEDED"
