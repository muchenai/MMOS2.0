"""Exercise revision7 recovery through the existing source ingestion and deletion path."""

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Permission

from modules.annotation import models, services


def test_sync_persists_recovery_event_and_repeated_sync_does_not_reopen(sync_fixture):
    f = sync_fixture
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    f.project.requirement = models.ProjectRequirement.objects.create(
        name="Recovery", customer=f.project.customer, status="AVAILABLE", is_legacy=False
    )
    f.project.is_legacy = False
    f.project.flow_revision = 7
    f.project.status = "OPERATING"
    f.project.save(update_fields=["flow_revision", "status", "is_legacy", "requirement"])
    with patch(
        "modules.annotation.use_cases.project_maintenance.timezone.now",
        return_value=datetime(2026, 10, 9, 10, tzinfo=ZoneInfo("Asia/Shanghai")),
    ):
        services.project_delivery_action(
            f.actor,
            f.project.pk,
            {
                "action": "PAUSE",
                "reason": "等待产出",
                "version": f.project.version,
                "idempotency_key": "pause",
            },
        )
    job = f.sync([f.row()])
    event = models.ProjectFlowEvent.objects.get(source_key=f"output-check:{job.pk}")
    assert services.process_project_maintenance_event(event.pk)
    f.project.refresh_from_db()
    assert f.project.status == "OPERATING"
    assert (
        models.ProjectFlowEvent.objects.filter(project=f.project, kind="OUTPUT_RECOVERY").count()
        == 1
    )
    f.project.status = "CLOSED"
    f.project.save(update_fields=["status"])
    f.sync([f.row()])
    services.recover_project_maintenance_events()
    f.project.refresh_from_db()
    assert f.project.status == "CLOSED"
    assert (
        models.ProjectFlowEvent.objects.filter(project=f.project, kind="OUTPUT_RECOVERY").count()
        == 1
    )
