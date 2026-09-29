from datetime import UTC, datetime
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import connection
from django.utils import timezone
from tests.test_project_trials import _approved_trial

from modules.annotation.models import ProjectStatusHistory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_completed_old_failure_becomes_ended_with_history_once():
    _pmo, _pm, project, trial = _approved_trial()
    completed_at = datetime(2026, 9, 23, 23, 30, tzinfo=UTC)
    trial.status = "FAILED"
    trial.result = "FAILURE"
    trial.retrospective_completed_at = completed_at
    trial.save(update_fields=["status", "result", "retrospective_completed_at"])
    project.status = "TRIAL_FAILED"
    project.save(update_fields=["status"])
    before = ProjectStatusHistory.objects.filter(project=project).count()
    original_version = project.version

    migration = import_module("modules.annotation.migrations.0031_migrate_completed_trial_failures")
    editor = SimpleNamespace(connection=connection)
    migration.move_completed_failures_to_ended(apps, editor)
    migration.move_completed_failures_to_ended(apps, editor)

    project.refresh_from_db()
    assert project.status == "ENDED"
    assert project.ended_on == timezone.localdate(completed_at)
    assert project.version == original_version + 1
    histories = ProjectStatusHistory.objects.filter(project=project)
    assert histories.count() == before + 1
    migrated = histories.order_by("-history_id").first()
    assert migrated.from_status == "TRIAL_FAILED"
    assert migrated.to_status == "ENDED"
    assert migrated.changed_by_id is None

    migration.restore_completed_failures(apps, editor)
    project.refresh_from_db()
    assert project.status == "TRIAL_FAILED"
    assert project.ended_on is None
    assert project.version == original_version
    assert ProjectStatusHistory.objects.filter(project=project).count() == before


def test_old_success_and_pending_failure_move_to_new_stages_and_reverse():
    migration = import_module(
        "modules.annotation.migrations.0032_trial_outcome_and_retrospective_flow"
    )
    editor = SimpleNamespace(connection=connection)
    _pmo, _pm, project, trial = _approved_trial()
    original_version = project.version
    trial.status = "SUCCEEDED"
    trial.result = "SUCCESS"
    trial.save(update_fields=["status", "result"])
    project.status = "TRIAL_SUCCEEDED"
    project.save(update_fields=["status"])

    migration.upgrade_trial_flow(apps, editor)
    project.refresh_from_db()
    assert project.status == "QUOTING"
    assert project.version == original_version + 1
    migration.restore_trial_flow(apps, editor)
    project.refresh_from_db()
    assert project.status == "TRIAL_SUCCEEDED"
    assert project.version == original_version

    trial.status = "RETROSPECTIVE"
    trial.result = "FAILURE"
    trial.failure_reason = "样本不足"
    trial.lessons_learned = "预检不足"
    trial.improvement_actions = "增加预检"
    trial.save(
        update_fields=[
            "status",
            "result",
            "failure_reason",
            "lessons_learned",
            "improvement_actions",
        ]
    )
    project.status = "TRIAL_FAILED"
    project.save(update_fields=["status"])
    migration.upgrade_trial_flow(apps, editor)
    project.refresh_from_db()
    trial.refresh_from_db()
    assert project.status == "RETROSPECTIVE"
    assert trial.retrospective_content == "经验总结：预检不足\n改进措施：增加预检"
    migration.restore_trial_flow(apps, editor)
    project.refresh_from_db()
    trial.refresh_from_db()
    assert project.status == "TRIAL_FAILED"
    assert trial.retrospective_content == ""
