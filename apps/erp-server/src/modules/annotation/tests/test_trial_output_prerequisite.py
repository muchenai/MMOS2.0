import pytest
from tests.test_project_trials import _approved_trial, _record_result

from modules.annotation.models import Project, ProjectWorkItem

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.parametrize("result", ["SUCCESS", "FAILURE"])
def test_new_result_requires_saved_output_without_mutation(result):
    _, pm, project, trial = _approved_trial(commercial_workflow_version=2)
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    response = _record_result(pm, trial, result=result, failure_reason="失败")
    assert response.status_code == 409, response.content
    trial.refresh_from_db()
    project.refresh_from_db()
    assert trial.result == ""
    assert trial.version == 1
    assert project.status == "TRIAL"
    assert trial.result_revisions.count() == 0


def test_startup_creates_only_management_and_explicit_repair(output_fixture):
    from modules.annotation.use_cases.project_work_items import ensure_startup_work_items

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "WAITING_START"
    f.project.save()
    ensure_startup_work_items(f.project)
    assert not ProjectWorkItem.objects.filter(project=f.project, kind="STARTUP_OUTPUT").exists()
    assert (
        ProjectWorkItem.objects.filter(
            project=f.project, kind="OUTPUT_REPAIR", status="OPEN"
        ).count()
        == 1
    )


def test_trial_source_save_completes_same_item_and_preserves_result_evidence(output_fixture):
    from modules.annotation.models import ProjectTrial
    from modules.annotation.schemas import TrialResultInput
    from modules.annotation.use_cases.trial_output import ensure_trial_output_work
    from modules.annotation.use_cases.trial_revision7 import save_trial_result

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "TRIAL"
    f.project.save()
    trial = ProjectTrial.objects.create(project=f.project, status="IN_PROGRESS")
    ensure_trial_output_work(trial)
    item = ProjectWorkItem.objects.get(source_key=f"trial-output:{trial.pk}")
    assert item.status == "OPEN"
    f.configure()
    item.refresh_from_db()
    assert item.status == "DONE"
    assert item.evidence["source_version"] == 1
    save_trial_result(
        f.actor,
        f.project,
        trial,
        TrialResultInput(
            version=trial.version,
            result="FAILURE",
            failure_reason_code="SELF_QUALITY_FAIL",
            responsibility_code="DELIVERY",
        ).model_dump(),
    )
    evidence = trial.result_revisions.get().output_binding
    assert evidence["source_version"] == 1
    f.configure(version=1)
    assert trial.result_revisions.get().output_binding == evidence


def test_reconciliation_preview_preserves_history_and_apply_retires_only_open(output_fixture):
    from modules.annotation.use_cases.trial_output import reconcile_trial_output_work

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "WAITING_START"
    f.project.save()
    old = ProjectWorkItem.objects.create(
        project=f.project, kind="STARTUP_OUTPUT", source_key="old-output", title="旧任务"
    )
    done = ProjectWorkItem.objects.create(
        project=f.project,
        kind="STARTUP_OUTPUT",
        source_key="done-output",
        title="历史任务",
        status="DONE",
        evidence={"history": True},
    )
    before = list(ProjectWorkItem.objects.values())
    preview = reconcile_trial_output_work()
    assert preview["retire"] == [old.pk]
    assert list(ProjectWorkItem.objects.values()) == before
    reconcile_trial_output_work(apply=True)
    old.refresh_from_db()
    done.refresh_from_db()
    assert old.status == "RETIRED"
    assert done.status == "DONE"
    assert done.evidence == {"history": True}
    f.project.refresh_from_db()
    assert f.project.status == "WAITING_START"


def test_disabled_binding_reopens_same_active_trial_task(output_fixture):
    from modules.annotation.models import ProjectTrial
    from modules.annotation.use_cases.trial_output import ensure_trial_output_work

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "TRIAL"
    f.project.save()
    trial = ProjectTrial.objects.create(project=f.project, status="IN_PROGRESS")
    ensure_trial_output_work(trial)
    f.configure()
    item = ProjectWorkItem.objects.get(source_key=f"trial-output:{trial.pk}")
    from modules.annotation.use_cases.output_sources import save_output_source

    save_output_source(f.actor, f.project.pk, {"version": 1, "table_url": ""})
    item.refresh_from_db()
    assert item.status == "OPEN"
    assert item.completed_at is None
    assert item.evidence == {}
    f.configure(version=2)
    item.refresh_from_db()
    assert item.status == "DONE"
    assert ProjectWorkItem.objects.filter(source_key=f"trial-output:{trial.pk}").count() == 1


def test_approval_creates_exactly_one_trial_upload_task():
    from tests.test_project_review import _submitted_application

    from modules.annotation.models import ProjectInitiationRequest, ProjectTrial
    from modules.annotation.use_cases.trial_output import ensure_trial_output_work

    pmo, _, application_id, submitted = _submitted_application()
    ProjectInitiationRequest.objects.filter(pk=application_id).update(flow_revision=7)
    assert not ProjectWorkItem.objects.filter(kind="TRIAL_OUTPUT").exists()
    response = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    project = Project.objects.get(pk=response.json()["project_id"])
    trial = ProjectTrial.objects.get(project=project)
    assert ProjectWorkItem.objects.filter(source_key=f"trial-output:{trial.pk}").count() == 1
    ensure_trial_output_work(trial)
    ensure_trial_output_work(trial)
    item = ProjectWorkItem.objects.get(source_key=f"trial-output:{trial.pk}")
    assert item.assignee_id == project.pm_id
    assert item.status == "OPEN"
    assert item.kind == "TRIAL_OUTPUT"


def test_trial_todo_and_edit_authority_follow_current_pm(output_fixture, settings):
    from django.contrib.auth.models import Permission
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import create_ready_actor

    from modules.annotation.models import ProjectTrial
    from modules.annotation.use_cases.output_sources import save_output_source
    from modules.annotation.use_cases.project_work_items import pending_startup_count
    from modules.annotation.use_cases.trial_output import ensure_trial_output_work

    f = output_fixture
    from modules.annotation.models import ProjectRequirement

    f.project.is_legacy = False
    f.project.requirement = ProjectRequirement.objects.create(
        name="Trial", customer=f.project.customer, status="CLAIMED", is_legacy=False
    )
    f.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    f.project.flow_revision = 7
    f.project.status = "TRIAL"
    f.project.save()
    trial = ProjectTrial.objects.create(project=f.project, status="IN_PROGRESS")
    ensure_trial_output_work(trial)
    assert pending_startup_count(f.actor) == 1
    new_actor, new_pm = create_ready_actor(settings, suffix="trial-transfer")
    new_actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation", codename__in=["view_project", "change_project"]
        )
    )
    Project.objects.filter(pk=f.project.pk).update(pm=new_pm)
    f.project.refresh_from_db()
    trial.project = f.project
    ensure_trial_output_work(trial)
    assert pending_startup_count(f.actor) == 0
    assert pending_startup_count(new_actor) == 1
    assert (
        ProjectWorkItem.objects.get(source_key=f"trial-output:{trial.pk}").assignee_id == new_pm.pk
    )
    with pytest.raises(PermissionDenied):
        save_output_source(
            f.actor,
            f.project.pk,
            {"version": 0, "table_url": "https://tenant.feishu.cn/sheets/doc1"},
        )


def test_failed_source_validation_keeps_trial_work_open(output_fixture, monkeypatch):
    from ninja.errors import HttpError

    from modules.annotation.models import ProjectTrial
    from modules.annotation.use_cases import output_sources
    from modules.annotation.use_cases.trial_output import ensure_trial_output_work

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "TRIAL"
    f.project.save()
    trial = ProjectTrial.objects.create(project=f.project, status="IN_PROGRESS")
    ensure_trial_output_work(trial)
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: output_sources.integration.ProjectTableSnapshot(
            ("wrong",), (), True, "SCHEMA", ()
        ),
    )
    with pytest.raises(HttpError):
        f.configure()
    item = ProjectWorkItem.objects.get(source_key=f"trial-output:{trial.pk}")
    assert item.status == "OPEN"
    assert item.completed_at is None
    assert item.evidence == {}


def test_successful_result_replay_survives_later_disabled_binding(output_fixture):
    from modules.annotation.models import ProjectOutputConfiguration, ProjectTrial
    from modules.annotation.use_cases.trial_revision7 import save_trial_result

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "TRIAL"
    f.project.save()
    trial = ProjectTrial.objects.create(project=f.project, status="IN_PROGRESS")
    f.configure()
    payload = {"version": trial.version, "result": "SUCCESS", "idempotency_key": "success-replay"}
    save_trial_result(f.actor, f.project, trial, payload)
    ProjectOutputConfiguration.objects.filter(project=f.project).update(source_status="DISABLED")
    result = save_trial_result(f.actor, f.project, trial, payload)
    assert result["result"] == "SUCCESS"
    assert trial.result_revisions.count() == 1


def test_waiting_start_creates_management_todo_before_worker(output_fixture, monkeypatch):
    from types import SimpleNamespace

    from modules.annotation.use_cases import project_startup

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "QUOTING"
    f.project.save()
    monkeypatch.setattr(project_startup, "enqueue_project_startup", lambda _: None)
    quote = SimpleNamespace(project_id=f.project.pk, status="SUCCEEDED", pk=1)
    project_startup.mark_project_waiting_start(f.actor, f.project, quote, "报价完成")
    f.project.refresh_from_db()
    assert f.project.status == "WAITING_START"
    item = ProjectWorkItem.objects.get(project=f.project, kind="STARTUP_MANAGEMENT")
    assert item.status == "OPEN"
    assert item.assignee_id == f.project.pm_id
    project_startup.mark_project_waiting_start(f.actor, f.project, quote, "重试")
    assert ProjectWorkItem.objects.filter(project=f.project, kind="STARTUP_MANAGEMENT").count() == 1
