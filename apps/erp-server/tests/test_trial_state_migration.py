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
