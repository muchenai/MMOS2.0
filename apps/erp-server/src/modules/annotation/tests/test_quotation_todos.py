"""Rev7 quotation todos in pending_inbox and pre-start output reconciliation guards."""

import json
from datetime import UTC, date, datetime
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    bind_project_pmo,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import (
    Project,
    ProjectOutputConfiguration,
    ProjectOutputSyncJob,
    ProjectTrial,
    ProjectWorkItem,
)
from modules.annotation.use_cases.delivery import _transition
from modules.annotation.use_cases.operations.week_scope import project_week_scope
from modules.annotation.use_cases.operations.work_items import (
    reconcile_operating_source_state,
    source_operating_work_items,
)
from modules.annotation.use_cases.project_work_items import (
    ensure_startup_work_items,
    pending_startup_rows,
)
from modules.annotation.use_cases.trial_output import ensure_trial_output_work
from modules.approval import services as approval_services
from modules.hr.models import EmploymentAssignment
from modules.iam.models import FeishuIdentity
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableLocator,
    ProjectTableSnapshot,
)

from . import test_rev7_subprojects as subproject_foundation

subproject_fixture = subproject_foundation.subproject_fixture
review_fixture = subproject_foundation.review_fixture
rev7 = subproject_foundation.rev7

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _client(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


def _grant_granular_quoter(person, *, write_scope="all", read_scope="all"):
    attach_company_fixture(person)
    grant_operation(person, "annotation.view_project", read_scope)
    grant_operation(person, "annotation.view_quotation", read_scope)
    grant_operation(person, "annotation.change_quotation", write_scope)
    grant_operation(person, "annotation.perform_project_quotation", "all")


def _grant_trial_registrar(person):
    _grant_granular_quoter(person)
    bind_project_pmo(person)
    grant_operation(person, "annotation.view_trial")
    grant_operation(person, "annotation.record_trial_result")


def _grant_granular_pm(person):
    for code in (
        "view_project",
        "edit_project_basics",
        "view_trial",
        "view_project_output_configuration",
        "manage_project_output_configuration",
        "view_operating_reports",
        "submit_operating_reports",
    ):
        grant_operation(person, "annotation." + code, "self")


def _bind_output(actor, project):
    with (
        patch(
            "modules.integration.services.resolve_project_output_source",
            return_value=ProjectTableLocator("SHEETS", f"book-{project.pk}", "output"),
        ),
        patch(
            "modules.integration.services.read_project_table_source",
            return_value=ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ()),
        ),
    ):
        return services.save_output_source(
            actor,
            project.pk,
            {
                "version": 0,
                "table_url": f"https://tenant.feishu.cn/sheets/book-{project.pk}?sheet=output",
            },
        )


def _rev7_trial_project(settings, *, suffix="flow"):
    from modules.annotation.models import Customer, ProjectRequirement

    pm_user, pm_person = create_ready_actor(settings, suffix=f"pm-{suffix}")
    pmo_user, pmo_person = create_ready_actor(settings, suffix=f"pmo-{suffix}")
    customer = Customer.objects.create(
        customer_name=f"客户-{suffix}",
        project_prefix=f"Q{suffix[:3].upper()}",
        status="ACTIVE",
    )
    requirement = ProjectRequirement.objects.create(
        name=f"需求-{suffix}",
        customer=customer,
        status="CLAIMED",
        is_legacy=False,
    )
    project = Project.objects.create(
        project_code=f"QT-{suffix}-001",
        project_name=f"报价待办项目-{suffix}",
        customer=customer,
        requirement=requirement,
        pm=pm_person,
        status="TRIAL",
        flow_revision=7,
        commercial_workflow_version=2,
        is_legacy=False,
    )
    trial = ProjectTrial.objects.create(project=project, status="IN_PROGRESS")
    ensure_trial_output_work(trial)
    return pm_user, pm_person, pmo_user, pmo_person, project, trial


def test_rev7_ordinary_trial_pass_to_quote_to_startup_todos_end_to_end(settings):
    pm_user, pm_person, pmo_user, pmo_person, project, trial = _rev7_trial_project(
        settings, suffix="e2e"
    )
    activate_granular_permissions()
    _grant_granular_pm(pm_person)
    _grant_trial_registrar(pmo_person)

    # 1. TRIAL: bind validated output -> TRIAL_OUTPUT done, NO OPERATING_RECONCILE created.
    _bind_output(pm_user, project)
    assert ProjectWorkItem.objects.get(source_key=f"trial-output:{trial.pk}").status == "DONE"
    source_operating_work_items(project.pk)
    assert not ProjectWorkItem.objects.filter(project=project, kind="OPERATING_RECONCILE").exists()
    assert services.operating_issues(pm_user)["count"] == 0

    # 2. Trial passes -> WAITING_QUOTE -> PROJECT_QUOTATION work item appears for PMO, not PM.
    services.record_trial_result(
        pmo_user,
        trial.pk,
        {"version": trial.version, "result": "SUCCESS", "idempotency_key": str(uuid4())},
    )
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
    work = ProjectWorkItem.objects.get(source_key=f"project-quotation:{project.pk}")
    assert (work.kind, work.audience, work.assignee_id, work.status) == (
        "PROJECT_QUOTATION",
        "PMO",
        None,
        "OPEN",
    )

    # Idempotency check on repeated sync.
    services.sync_project_quotation_work(project)
    assert ProjectWorkItem.objects.filter(source_key=f"project-quotation:{project.pk}").count() == 1

    pmo_inbox = _client(pmo_user).get("/api/v1/approvals/pending-inbox")
    assert pmo_inbox.status_code == 200
    inbox_data = pmo_inbox.json()
    assert inbox_data["count"] == 1
    item = inbox_data["items"][0]
    assert item["key"] == f"PROJECT_QUOTATION:{project.pk}"
    assert item["kind"] == "PROJECT_QUOTATION"
    assert item["title"] == project.project_name
    assert item["target_url"] == f"/quotations/{project.pk}"
    assert item["person_name"] == pm_person.name
    assert item["reason_label"] == "试标通过待报价"
    assert item["approval"] is None

    pmo_summary = _client(pmo_user).get("/api/v1/approvals/todos/count-summary").json()
    assert pmo_summary["quotation"] == 1
    assert pmo_summary["approval"] == 1
    assert pmo_summary["count"] == 1
    assert approval_services.todo_count(pmo_user)["count"] == 1

    # PM has no quotation todo.
    assert approval_services.pending_inbox(pm_user)["count"] == 0
    assert approval_services.todo_count_summary(pm_user)["quotation"] == 0

    # 3. Draft quotation keeps todo OPEN until actually submitted.
    draft = services.quotation_create(
        pmo_user,
        {
            "project_id": project.pk,
            "idempotency_key": str(uuid4()),
            "pricing_method": "计件",
            "unit_price": "2.500000",
            "submit": False,
        },
    )
    assert draft["status"] == "DRAFT"
    assert approval_services.todo_count_summary(pmo_user)["quotation"] == 1

    # 4. Submit quotation -> WAITING_START, quotation todo closes, NO false output todo.
    submitted = services.quotation_submit(
        pmo_user,
        draft["quote_id"],
        {"version": draft["version"], "idempotency_key": str(uuid4())},
    )
    assert submitted["status"] == "SUCCEEDED"
    project.refresh_from_db()
    assert project.status == "WAITING_START"

    work.refresh_from_db()
    assert work.status == "DONE"
    assert work.completed_at is not None
    assert work.evidence["close_reason"] == "QUOTED"
    assert work.evidence["quote_id"] == draft["quote_id"]
    assert approval_services.pending_inbox(pmo_user)["count"] == 0
    assert approval_services.todo_count_summary(pmo_user)["quotation"] == 0

    # No OPERATING_RECONCILE / OUTPUT_REPAIR / STARTUP_OUTPUT should appear after quotation.
    source_operating_work_items(project.pk)
    assert not ProjectWorkItem.objects.filter(project=project, kind="OPERATING_RECONCILE").exists()
    assert services.project_work_items(pm_user, pending_startup=True)["count"] == 0
    assert services.operating_issues(pm_user)["count"] == 0

    # 5. The startup worker advances from the validated source and effective quote alone.
    services.evaluate_project_startup(project.pk)
    project.refresh_from_db()
    assert project.status == "OPERATING"
    pm_startup = services.project_work_items(pm_user, pending_startup=True)
    assert pm_startup["count"] == 1
    assert pm_startup["items"][0]["kind"] == "STARTUP_MANAGEMENT"
    services.submit_project_startup_link(
        pm_user,
        project.pk,
        {
            "kind": "MANAGEMENT",
            "url": "https://example.com/management",
            "version": project.version,
            "idempotency_key": str(uuid4()),
        },
    )
    services.evaluate_project_startup(project.pk)
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_rev7_subproject_without_and_with_initial_quote_todo_lifecycle(rev7):
    f = rev7
    grant_operation(f.person, "annotation.perform_project_quotation")

    # Direct subproject without initial quote -> WAITING_QUOTE -> creates quotation todo.
    draft_deferred = f.save(project_name="无报价直立子项目", quotation=None)
    approved_deferred = services.direct_initiate_subproject_application(
        f.creator, draft_deferred["id"], subproject_foundation.command(draft_deferred)
    )
    deferred_project = Project.objects.get(pk=approved_deferred["project_id"])
    assert deferred_project.status == "WAITING_QUOTE"
    inbox = approval_services.pending_inbox(f.creator)
    matching = [
        row for row in inbox["items"] if row["key"] == f"PROJECT_QUOTATION:{deferred_project.pk}"
    ]
    assert len(matching) == 1
    assert matching[0]["reason_label"] == "子项目立项待报价"
    assert matching[0]["target_url"] == f"/quotations/{deferred_project.pk}"

    # Direct subproject WITH initial quote -> WAITING_START -> NO quotation todo created.
    draft_quoted = f.save(
        project_name="含报价直立子项目",
        idempotency_key=str(uuid4()),
        quotation={"pricing_method": "计件", "unit_price": "5.000000"},
    )
    approved_quoted = services.direct_initiate_subproject_application(
        f.creator, draft_quoted["id"], subproject_foundation.command(draft_quoted)
    )
    quoted_project = Project.objects.get(pk=approved_quoted["project_id"])
    assert quoted_project.status == "WAITING_START"
    assert not ProjectWorkItem.objects.filter(
        project=quoted_project, kind="PROJECT_QUOTATION"
    ).exists()

    # PM-submitted subproject approved via review without initial quote -> creates quotation todo.
    subproject_foundation.pm_only(f)
    pm_draft = f.save(
        project_name="审核通过待报价子项目",
        idempotency_key=str(uuid4()),
        quotation=None,
    )
    pm_submitted = f.submit(pm_draft)
    pm_approved = f.approve(pm_submitted)
    reviewed_project = Project.objects.get(pk=pm_approved["project_id"])
    assert reviewed_project.status == "WAITING_QUOTE"
    assert ProjectWorkItem.objects.filter(
        source_key=f"project-quotation:{reviewed_project.pk}",
        kind="PROJECT_QUOTATION",
        status="OPEN",
    ).exists()


def test_quotation_todo_permissions_scopes_denies_and_isolation(settings):
    pm_user, pm_person, pmo_user, pmo_person, project, trial = _rev7_trial_project(
        settings, suffix="perm"
    )
    from modules.annotation.models import ProjectRequirement

    other_pm_user, other_pm_person = create_ready_actor(settings, suffix="other-pm")
    other_requirement = ProjectRequirement.objects.create(
        name="他人需求",
        customer=project.customer,
        status="CLAIMED",
        is_legacy=False,
    )
    other_project = Project.objects.create(
        project_code="QT-OTHER-001",
        project_name="他人待报价项目",
        customer=project.customer,
        requirement=other_requirement,
        pm=other_pm_person,
        status="TRIAL",
        flow_revision=7,
        commercial_workflow_version=2,
        is_legacy=False,
    )
    other_trial = ProjectTrial.objects.create(project=other_project, status="IN_PROGRESS")

    activate_granular_permissions()
    _grant_granular_pm(pm_person)
    _grant_granular_pm(other_pm_person)
    _grant_trial_registrar(pmo_person)
    _bind_output(pm_user, project)
    _bind_output(other_pm_user, other_project)
    services.record_trial_result(
        pmo_user,
        trial.pk,
        {"version": trial.version, "result": "SUCCESS", "idempotency_key": str(uuid4())},
    )
    services.record_trial_result(
        pmo_user,
        other_trial.pk,
        {"version": other_trial.version, "result": "SUCCESS", "idempotency_key": str(uuid4())},
    )

    # Viewer with ONLY view_project_notifications never sees PROJECT_QUOTATION
    # in project_work_items.
    watcher, watcher_person = create_ready_actor(settings, suffix="watcher")
    grant_operation(watcher_person, "annotation.view_project", "all")
    grant_operation(watcher_person, "annotation.view_project_notifications", "all")
    assert approval_services.todo_count_summary(watcher)["quotation"] == 0
    for cat in ("ALL", "PROJECT"):
        kinds = {row["kind"] for row in services.project_work_items(watcher, category=cat)["items"]}
        assert "PROJECT_QUOTATION" not in kinds

    # Scoped write_scope="self" sees only own project.
    self_quoter, self_person = create_ready_actor(settings, suffix="self-quoter")
    _grant_granular_quoter(self_person, write_scope="self", read_scope="all")
    Project.objects.filter(pk=project.pk).update(pm=self_person)
    assert [row["key"] for row in services.quotation_pending_inbox_items(self_quoter)] == [
        f"PROJECT_QUOTATION:{project.pk}"
    ]
    assert services.quotation_todo_count(self_quoter) == 1

    # Explicit deny on self -> sees only other_project (all_except_self).
    Project.objects.filter(pk=project.pk).update(pm=pmo_person)
    assert services.quotation_todo_count(pmo_user) == 2
    self_deny = grant_operation(pmo_person, "annotation.change_quotation", "self", effect="deny")
    assert [row["key"] for row in services.quotation_pending_inbox_items(pmo_user)] == [
        f"PROJECT_QUOTATION:{other_project.pk}"
    ]
    self_deny.delete()

    # Explicit deny on change_quotation (all) -> 0.
    write_deny = grant_operation(pmo_person, "annotation.change_quotation", "all", effect="deny")
    assert services.quotation_todo_count(pmo_user) == 0
    write_deny.delete()

    # Explicit deny on perform_project_quotation -> 0.
    resp_deny = grant_operation(
        pmo_person, "annotation.perform_project_quotation", "all", effect="deny"
    )
    assert services.quotation_todo_count(pmo_user) == 0
    resp_deny.delete()

    # Missing company assignment -> 0.
    EmploymentAssignment.objects.filter(person=pmo_person).delete()
    assert services.quotation_todo_count(pmo_user) == 0


def test_quotation_todo_legacy_mode_terminal_close_and_reconcile_command(settings):
    pm_user, pm_person, pmo_user, pmo_person, project, trial = _rev7_trial_project(
        settings, suffix="leg"
    )
    attach_company_fixture(pmo_person)
    bind_project_pmo(pmo_person)
    # Legacy mode grants.
    pm_user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["view_project", "change_project"],
        )
    )
    pmo_user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=[
                "view_project",
                "change_project",
                "manage_all_projects",
                "direct_create_project",
                "assign_application_pm",
                "view_quotation",
                "change_quotation",
            ],
        )
    )
    _bind_output(pm_user, project)
    services.record_trial_result(
        pmo_user,
        trial.pk,
        {"version": trial.version, "result": "SUCCESS", "idempotency_key": str(uuid4())},
    )
    project.refresh_from_db()
    assert services.quotation_todo_count(pmo_user) == 1
    assert services.quotation_todo_count(pm_user) == 0

    # Delete work item to simulate pre-fix historical WAITING_QUOTE project -> dry-run & apply.
    ProjectWorkItem.objects.filter(source_key=f"project-quotation:{project.pk}").delete()
    out_preview = StringIO()
    call_command("reconcile_quotation_work_items", stdout=out_preview)
    preview = json.loads(out_preview.getvalue())
    assert preview == {"open": [project.pk], "close": [], "applied": False}
    assert not ProjectWorkItem.objects.filter(source_key=f"project-quotation:{project.pk}").exists()

    out_apply = StringIO()
    call_command("reconcile_quotation_work_items", "--apply", stdout=out_apply)
    applied = json.loads(out_apply.getvalue())
    assert applied == {"open": [project.pk], "close": [], "applied": True}
    assert services.quotation_todo_count(pmo_user) == 1
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"

    # Terminal transition closes quotation todo with PROJECT_TERMINAL.
    _transition(pmo_user, project, "CLOSED", "终止项目", {})
    work = ProjectWorkItem.objects.get(source_key=f"project-quotation:{project.pk}")
    assert work.status == "DONE"
    assert work.evidence["close_reason"] == "PROJECT_TERMINAL"
    assert services.quotation_todo_count(pmo_user) == 0

    # Stale OPEN item on non-WAITING_QUOTE project is closed by reconciliation.
    ProjectWorkItem.objects.filter(pk=work.pk).update(status="OPEN", completed_at=None)
    assert services.reconcile_quotation_work_items(apply=False) == {
        "open": [],
        "close": [project.pk],
        "applied": False,
    }
    assert services.reconcile_quotation_work_items(apply=True) == {
        "open": [],
        "close": [project.pk],
        "applied": True,
    }
    work.refresh_from_db()
    assert work.status == "DONE"
    assert work.evidence["close_reason"] == "PROJECT_TERMINAL"


@pytest.mark.parametrize("status", ["TRIAL", "WAITING_QUOTE", "QUOTING", "WAITING_START"])
def test_prestart_statuses_suppress_unattempted_source_state_unverified_but_keep_failed_jobs(
    output_fixture, monkeypatch, status
):
    now = datetime(2026, 12, 4, 4, tzinfo=UTC)
    week = date(2026, 12, 4)
    prior_week = date(2026, 11, 27)
    monkeypatch.setattr("django.utils.timezone.now", lambda: now)

    from modules.annotation.models import ProjectRequirement

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = status
    f.project.is_legacy = False
    f.project.requirement = ProjectRequirement.objects.create(
        name=f"Prestart-{status}",
        customer=f.project.customer,
        status="CLAIMED",
        is_legacy=False,
    )
    f.project.save(update_fields=["flow_revision", "status", "is_legacy", "requirement"])
    f.configure()

    # No sync jobs yet -> no source_state_unverified.
    scope = project_week_scope(f.project, week, now=now)
    assert scope.required is False
    assert scope.reconciliation_required is False
    assert scope.issues == ()
    source_operating_work_items(f.project.pk)
    assert not ProjectWorkItem.objects.filter(
        project=f.project, kind="OPERATING_RECONCILE", status="OPEN"
    ).exists()

    # Stale pre-existing OUTPUT_SYNC items (prior week and current week) are cleanly closed.
    stale_old = ProjectWorkItem.objects.create(
        project=f.project,
        kind="OPERATING_RECONCILE",
        assignee=f.person,
        title="核对项目产出来源",
        source_key=f"operating:{f.project.pk}:{prior_week}",
        status="OPEN",
        evidence={
            "week_start": str(prior_week),
            "source": "OUTPUT_SYNC",
            "issues": [{"code": "source_state_unverified", "message": "旧项"}],
        },
    )
    stale_cur = ProjectWorkItem.objects.create(
        project=f.project,
        kind="OPERATING_RECONCILE",
        assignee=f.person,
        title="核对项目产出来源",
        source_key=f"operating:{f.project.pk}:{week}",
        status="OPEN",
        evidence={
            "week_start": str(week),
            "source": "OUTPUT_SYNC",
            "issues": [{"code": "source_state_unverified", "message": "当周旧项"}],
        },
    )
    reconcile_operating_source_state(f.project.pk)
    stale_old.refresh_from_db()
    stale_cur.refresh_from_db()
    assert stale_old.status == "DONE"
    assert stale_old.evidence["resolution"] == "NO_LONGER_APPLICABLE"
    assert stale_cur.status == "DONE"
    assert stale_cur.evidence["resolution"] == "NO_LONGER_APPLICABLE"

    # Explicit FAILED sync job STILL surfaces incomplete:latest_output_sync.
    config = ProjectOutputConfiguration.objects.get(project=f.project)
    ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        date_from=week,
        date_to=week,
        status="FAILED",
    )
    failed_scope = project_week_scope(f.project, week, now=now)
    assert failed_scope.reconciliation_required is True
    assert failed_scope.issues == ("incomplete:latest_output_sync",)


def test_startup_work_items_retire_stale_output_and_isolate_operating_from_project_category(
    output_fixture,
):
    from modules.annotation.models import ProjectRequirement

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "WAITING_START"
    f.project.is_legacy = False
    f.project.requirement = ProjectRequirement.objects.create(
        name="Startup-Work",
        customer=f.project.customer,
        status="CLAIMED",
        is_legacy=False,
    )
    f.project.save(update_fields=["flow_revision", "status", "is_legacy", "requirement"])
    f.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    f.configure()

    # Create stale OPEN STARTUP_OUTPUT, DONE STARTUP_OUTPUT, OPEN TRIAL_OUTPUT, OPEN OUTPUT_REPAIR.
    stale_startup = ProjectWorkItem.objects.create(
        project=f.project,
        kind="STARTUP_OUTPUT",
        assignee=f.person,
        title="提交项目产出表链接",
        source_key=f"startup:{f.project.pk}:OUTPUT",
        status="OPEN",
    )
    done_startup = ProjectWorkItem.objects.create(
        project=f.project,
        kind="STARTUP_OUTPUT",
        assignee=f.person,
        title="历史产出表",
        source_key=f"startup:{f.project.pk}:OUTPUT:done",
        status="DONE",
        completed_at=timezone.now(),
    )
    stale_trial = ProjectWorkItem.objects.create(
        project=f.project,
        kind="TRIAL_OUTPUT",
        assignee=f.person,
        title="配置试标产出表",
        source_key=f"trial-output:stale-{f.project.pk}",
        status="OPEN",
    )
    stale_repair = ProjectWorkItem.objects.create(
        project=f.project,
        kind="OUTPUT_REPAIR",
        assignee=f.person,
        title="修复项目产出来源",
        source_key=f"output-repair:{f.project.pk}",
        status="OPEN",
    )

    # Even BEFORE ensure_startup_work_items runs, pending_startup_rows excludes
    # OUTPUT_REPAIR/TRIAL_OUTPUT because validated_output_configurations() matches.
    assert not pending_startup_rows(f.actor).exists()

    # ensure_startup_work_items retires OPEN STARTUP_OUTPUT, preserves DONE,
    # and closes stale TRIAL_OUTPUT & OUTPUT_REPAIR.
    ensure_startup_work_items(f.project)
    stale_startup.refresh_from_db()
    done_startup.refresh_from_db()
    stale_trial.refresh_from_db()
    stale_repair.refresh_from_db()
    assert stale_startup.status == "RETIRED"
    assert done_startup.status == "DONE"
    assert stale_trial.status == "DONE"
    assert stale_repair.status == "DONE"
    assert not pending_startup_rows(f.actor).exists()

    # OPERATING_RECONCILE / OPERATING_STAFFING are excluded from category="PROJECT", kept in "ALL".
    ProjectWorkItem.objects.create(
        project=f.project,
        kind="OPERATING_RECONCILE",
        assignee=f.person,
        title="核对项目周经营数据",
        source_key=f"operating:{f.project.pk}:2026-12-04",
        status="OPEN",
        evidence={"week_start": "2026-12-04"},
    )
    project_cat_kinds = {
        row["kind"] for row in services.project_work_items(f.actor, category="PROJECT")["items"]
    }
    all_cat_kinds = {
        row["kind"] for row in services.project_work_items(f.actor, category="ALL")["items"]
    }
    assert "OPERATING_RECONCILE" not in project_cat_kinds
    assert "OPERATING_RECONCILE" in all_cat_kinds
    assert "STARTUP_MANAGEMENT" not in project_cat_kinds


@pytest.mark.parametrize("fail_first", [False, True])
def test_recovery_starts_old_deferred_trial_without_startup_event_once(settings, fail_first):
    from modules.annotation.models import ProjectFlowEvent, ProjectStatusHistory

    pm, owner, pmo, manager, project, trial = _rev7_trial_project(settings, suffix="oldwait")
    activate_granular_permissions()
    _grant_granular_pm(owner)
    _grant_trial_registrar(manager)
    project.requires_trial = True
    project.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    project.save()
    _bind_output(pm, project)
    # Previously the trial evaluated startup directly, with only a management task left.
    with patch(
        "modules.annotation.use_cases.project_startup._missing", return_value=["MANAGEMENT"]
    ):
        services.record_trial_result(pmo, trial.pk, {"version": trial.version, "result": "SUCCESS"})
    project.refresh_from_db()
    assert project.status == "WAITING_START" and project.first_started_at is None
    events = ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}")
    assert not events.exists()
    assert services.recover_project_flow_events() == 0
    task = ProjectWorkItem.objects.create(
        project=project,
        kind="STARTUP_MANAGEMENT",
        source_key=f"startup:{project.pk}:MANAGEMENT",
        assignee=owner,
        title="提交项目管理表链接",
    )
    if fail_first:
        with patch(
            "modules.annotation.use_cases.delivery._transition",
            side_effect=RuntimeError("injected transition failure"),
        ):
            assert services.recover_project_flow_events() == 1
        failed = events.get()
        assert failed.status == "FAILED" and failed.attempts == 1
        settings.PROJECT_FLOW_RETRY_ATTEMPTS = 1
        assert services.recover_project_flow_events() == 0
        settings.PROJECT_FLOW_RETRY_ATTEMPTS = 2
    assert services.recover_project_flow_events() == 1
    assert services.recover_project_flow_events() == 0
    project.refresh_from_db()
    task.refresh_from_db()
    assert project.status == "OPERATING" and project.first_started_at is not None
    assert events.get().status == "COMPLETE"
    assert task.status == "OPEN" and task.title == "补齐项目管理表"
    assert (
        ProjectStatusHistory.objects.filter(
            project=project, from_status="WAITING_START", to_status="OPERATING"
        ).count()
        == 1
    )


@pytest.mark.parametrize(
    "phase", ["WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"]
)
def test_deferred_quote_does_not_rewind_project(settings, phase):
    pm, owner, pmo, manager, project, trial = _rev7_trial_project(settings, suffix="deferred")
    activate_granular_permissions()
    _grant_granular_pm(owner)
    _grant_trial_registrar(manager)
    project.requires_trial = True
    project.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    project.save()
    _bind_output(pm, project)
    services.record_trial_result(pmo, trial.pk, {"version": trial.version, "result": "SUCCESS"})
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert services.project_startup(pm, project.pk)["missing_conditions"] == []
    assert ProjectWorkItem.objects.filter(
        project=project, kind="STARTUP_MANAGEMENT", status="OPEN"
    ).exists()
    work = ProjectWorkItem.objects.get(project=project, kind="PROJECT_QUOTATION")
    assert work.is_deferred and work.status == "OPEN"
    if phase != "OPERATING":
        # Simulate the quote arriving while a project is in a different lifecycle phase.
        Project.objects.filter(pk=project.pk).update(status=phase)
    todo = services.quotations(pmo, stage="WAITING_QUOTE")
    assert any(item["project_id"] == project.pk and item["is_deferred"] for item in todo["items"])
    draft = services.quotation_create(
        pmo,
        {
            "project_id": project.pk,
            "idempotency_key": str(uuid4()),
            "pricing_method": "计件",
            "unit_price": "1.25",
            "submit": False,
        },
    )
    quote = services.quotation_submit(
        pmo, draft["quote_id"], {"version": draft["version"], "idempotency_key": str(uuid4())}
    )
    assert quote["is_deferred_completion"] is True
    work.refresh_from_db()
    project.refresh_from_db()
    assert project.status == phase
    assert work.status == "DONE"
