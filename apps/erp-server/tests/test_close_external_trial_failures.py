"""Exercise the pre-0178 command with actual old project states and approval receipts."""

import json
from datetime import timedelta
from importlib import import_module
from io import StringIO

import pytest
from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.utils import timezone
from tests.trial_history_helpers import legacy_trial_task

from modules.annotation.models import (
    Customer,
    Project,
    ProjectTrial,
    ProjectTrialResultRevision,
    ProjectWorkItem,
)
from modules.annotation.models.settlement import SettlementInvoice
from modules.annotation.schemas import StatusEntry
from modules.annotation.use_cases.operations.trial_costs import _windows
from modules.annotation.use_cases.trial_failures import failure_facts
from modules.approval.models import ApprovalAction
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import User


@pytest.fixture
def old_schema(db):
    constraint = next(
        c for c in Project._meta.constraints if c.name == "project_status_valid_for_nonlegacy"
    )
    # Restore the old write boundary only within this rolled-back test transaction.
    with transaction.atomic():
        with connection.schema_editor() as editor:
            editor.remove_constraint(Project, constraint)
        yield User.objects.create(username="upgrade", is_superuser=True)
        transaction.set_rollback(True)


def seed(code, *, returned=False):
    owner = User.objects.create(username=code)
    now = timezone.now()
    project = Project.objects.create(
        project_code=code,
        project_name=code,
        customer=Customer.objects.create(customer_name=code, customer_code=code),
        pm=Person.objects.create(employee_no=code, name=code, person_type="INTERNAL"),
        is_legacy=False,
        requires_trial=True,
        flow_revision=7,
        status="RETROSPECTIVE" if returned else "TRIAL_FAILURE_REVIEW",
    )
    trial = ProjectTrial.objects.create(
        project=project,
        status="RETROSPECTIVE" if returned else "PENDING_PMO_CONFIRM",
        result="FAILURE",
        started_at=now - timedelta(days=5),
        first_result_at=now - timedelta(days=2),
        failure_flow="FULL",
        failure_category="EXTERNAL_NO_REVIEW",
        failure_reason_code="CLIENT_CANCELLED",
        failure_reason="客户取消需求",
        responsibility_code="CLIENT",
        responsibility="客户侧",
        evidence_text="客户取消需求邮件",
        confirmation_round=1,
        failure_revision=1,
        version=3 if returned else 2,
    )
    actions = ["REGISTERED", "RETURNED"] if returned else ["REGISTERED"]
    for revision, action in enumerate(actions, 1):
        ProjectTrialResultRevision.objects.create(
            trial=trial,
            revision=revision,
            result="FAILURE",
            failure_reason=trial.failure_reason,
            responsibility=trial.responsibility,
            action=action,
            recorded_by=owner,
            recorded_at=trial.first_result_at + timedelta(minutes=revision - 1),
            output_binding={"version": 4},
            **failure_facts(trial),
        )
    task = legacy_trial_task(
        trial, initiator_id=owner.pk, status="RETURNED" if returned else "PENDING"
    )
    if returned:
        # Returning the task advanced the trial once after the snapshot was frozen.
        task.details["snapshot"]["version"] = trial.version - 1
        task.save(update_fields=["details"])
        ProjectWorkItem.objects.create(
            project=project,
            kind="TRIAL_REVIEW",
            title="补充试标外因佐证",
            source_key=f"trial-review:{trial.pk}:2",
            evidence={"trial_id": trial.pk, "trial_version": trial.version, "revision": 2},
        )
    return project, trial, task


def run(actor, *, apply=False, issues=False):
    out = StringIO()
    args = ["close_external_trial_failures", "--actor-id", str(actor.pk)]
    if apply:
        args.append("--apply")
    if issues:
        with pytest.raises(CommandError, match="异常清单"):
            call_command(*args, stdout=out)
    else:
        call_command(*args, stdout=out)
    return json.loads(out.getvalue())


def test_upgrade_closes_both_paths_once_preserving_history_and_cost(old_schema):
    admin = old_schema
    waiting = seed("WAITING")
    returned = seed("RETURNED", returned=True)
    projects = [waiting[0].pk, returned[0].pk]
    costs = _windows(projects)
    check = import_module(
        "modules.annotation.migrations.0178_retire_trial_failure_confirmation"
    ).require_closed_confirmations
    with connection.schema_editor() as editor, pytest.raises(RuntimeError, match="close_external"):
        check(apps, editor)
    assert len(run(admin)["pending"]) == 2
    assert ProjectTrialResultRevision.objects.count() == 3
    assert not BusinessOperation.objects.exists()
    result = run(admin, apply=True)
    assert len(result["closed"]) == 2
    for project, trial, task in (waiting, returned):
        original_date = trial.first_result_at
        project.refresh_from_db()
        trial.refresh_from_db()
        task.refresh_from_db()
        assert project.status == "ENDED" and project.ended_on == timezone.localdate()
        assert trial.status == "FAILED" and trial.first_result_at == original_date
        assert trial.failure_revision == 1 and trial.evidence_text == "客户取消需求邮件"
        revision = trial.result_revisions.get(action="EXTERNAL_CLOSED")
        assert revision.output_binding == {"version": 4} and revision.recorded_by_id == admin.pk
        expected = "CANCELLED" if project == waiting[0] else "RETURNED"
        assert task.status == task.instance.status == expected
        history = project.status_history.get()
        assert StatusEntry.model_validate(history).to_status == "ENDED"
    assert ProjectWorkItem.objects.get(kind="TRIAL_REVIEW").status == "RETIRED"
    assert not ApprovalAction.objects.filter(instance=waiting[2].instance).exists()
    assert BusinessOperation.objects.filter(action="trial.failure_external_closed").count() == 2
    assert not BusinessOperation.objects.filter(action__startswith="trial.cost_").exists()
    assert _windows(projects) == costs
    assert not run(admin, apply=True)["closed"]
    with connection.schema_editor() as editor:
        check(apps, editor)


def test_upgrade_reports_financial_and_stale_exceptions_without_partial_changes(old_schema):
    admin = old_schema
    project, trial, task = seed("FINANCE")
    SettlementInvoice.objects.create(
        project=project,
        actor=admin,
        invoice_no="INV-1",
        amount="1.00",
        evidence_url="https://example.com/invoice",
        idempotency_key="inv",
        request_hash="seed",
        issued_on=timezone.localdate(),
    )
    _, stale, _ = seed("STALE")
    ProjectTrial.objects.filter(pk=stale.pk).update(version=99)
    _, internal, _ = seed("INTERNAL", returned=True)
    ProjectTrial.objects.filter(pk=internal.pk).update(failure_category="INTERNAL_NEED_REVIEW")
    _, good, _ = seed("GOOD")
    with pytest.raises(CommandError, match="管理员"):
        run(User.objects.create(username="other"), apply=True)
    assert len(run(admin, issues=True)["issues"]) == 2
    result = run(admin, apply=True, issues=True)
    assert len(result["issues"]) == 2
    assert [row["trial_id"] for row in result["closed"]] == [good.pk]
    trial.refresh_from_db()
    task.refresh_from_db()
    assert task.status == "PENDING" and trial.status == "PENDING_PMO_CONFIRM"
    assert not trial.result_revisions.filter(action="EXTERNAL_CLOSED").exists()
    assert ProjectWorkItem.objects.get(kind="TRIAL_REVIEW").status == "OPEN"


def test_upgrade_preview_and_apply_reject_inconsistent_approval_receipts(old_schema):
    wrong_round, _, task = seed("BAD_ROUND")
    task.instance.current_round = 2
    task.instance.save(update_fields=["current_round"])
    wrong_project, _, task = seed("BAD_PROJECT")
    task.details["snapshot"]["project_id"] = wrong_round.pk
    task.save(update_fields=["details"])
    wrong_parent, _, task = seed("BAD_RETURN", returned=True)
    task.details["snapshot"]["trial_id"] = -1
    task.save(update_fields=["details"])
    preview = run(old_schema, issues=True)
    result = run(old_schema, apply=True, issues=True)
    assert not preview["pending"] and not result["closed"]
    assert preview["issues"] == result["issues"]
    assert [row["project_id"] for row in result["issues"]] == [
        wrong_round.pk,
        wrong_project.pk,
        wrong_parent.pk,
    ]
    assert not ProjectTrialResultRevision.objects.filter(action="EXTERNAL_CLOSED").exists()
    assert not BusinessOperation.objects.exists()


def test_upgrade_blocks_pending_instance_without_task_on_an_ended_project(old_schema):
    project, trial, task = seed("ORPHAN")
    task.delete()
    Project.objects.filter(pk=project.pk).update(status="ENDED")
    ProjectTrial.objects.filter(pk=trial.pk).update(status="FAILED")
    for apply in (False, True):
        report = run(old_schema, apply=apply, issues=True)
        assert [issue["project_id"] for issue in report["issues"]] == [project.pk]
    check = import_module(
        "modules.annotation.migrations.0178_retire_trial_failure_confirmation"
    ).require_closed_confirmations
    with connection.schema_editor() as editor, pytest.raises(RuntimeError, match="close_external"):
        check(apps, editor)
