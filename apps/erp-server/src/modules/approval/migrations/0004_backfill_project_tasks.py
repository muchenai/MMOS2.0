from django.db import migrations


def backfill(apps, schema_editor):
    Application = apps.get_model("annotation", "ProjectInitiationRequest")
    Instance = apps.get_model("approval", "ApprovalInstance")
    Task = apps.get_model("approval", "ApprovalTask")
    Person = apps.get_model("hr", "Person")
    for application in Application.objects.filter(
        status="SUBMITTED",
        project__isnull=True,
        requirement__isnull=False,
        responsible_pm__isnull=False,
    ).iterator():
        submissions = application.details.get("submissions", [])
        round_number = max(1, len(submissions))
        if not submissions:
            application.details = {
                **application.details,
                "submissions": [
                    {
                        "round": 1,
                        "version": application.version,
                        "snapshot": application.snapshot,
                        "submitted_at": application.updated_at.isoformat(),
                    }
                ],
            }
            application.save(update_fields=["details"])
        instance, _ = Instance.objects.update_or_create(
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application.pk,
            defaults={"status": "PENDING", "current_round": round_number, "decided_at": None},
        )
        snapshot = dict(
            submissions[-1].get("snapshot", application.snapshot)
            if submissions
            else application.snapshot
        )
        person = (
            Person.objects.filter(pk=application.responsible_pm_id)
            .select_related("organization")
            .first()
        )
        snapshot.update(
            initiator_name=snapshot.get("pm_name") or (person.name if person else ""),
            initiator_department=person.organization.organization_name
            if person and person.organization_id
            else "",
            identity_snapshot_source="MIGRATION_CURRENT_PROFILE",
        )
        Task.objects.get_or_create(
            instance=instance,
            round=round_number,
            defaults={
                "status": "PENDING",
                "initiator_id": application.actor_id,
                "details": {"snapshot": snapshot},
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("approval", "0003_approvaltask_handled_at_approvaltask_handled_by_and_more"),
        ("annotation", "0028_optional_application_purpose"),
    ]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
