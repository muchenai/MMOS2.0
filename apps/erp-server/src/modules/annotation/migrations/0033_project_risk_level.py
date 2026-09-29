from django.db import migrations, models


def backfill_risk_level(apps, schema_editor):
    Project = apps.get_model("annotation", "Project")
    Application = apps.get_model("annotation", "ProjectInitiationRequest")
    database = schema_editor.connection.alias
    applications = Application.objects.using(database).filter(
        status="APPROVED", project_id__isnull=False
    )
    for application in applications.iterator():
        snapshot = application.snapshot
        value = snapshot.get("risk_level") if isinstance(snapshot, dict) else None
        if isinstance(value, str) and (value := value.strip()) and len(value) <= 100:
            Project.objects.using(database).filter(
                pk=application.project_id, risk_level__isnull=True
            ).update(risk_level=value)


class Migration(migrations.Migration):
    dependencies = [("annotation", "0032_trial_outcome_and_retrospective_flow")]

    operations = [
        migrations.AddField(
            model_name="project",
            name="risk_level",
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.RunPython(backfill_risk_level, migrations.RunPython.noop),
    ]
