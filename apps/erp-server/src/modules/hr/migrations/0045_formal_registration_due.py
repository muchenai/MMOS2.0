from django.db import migrations, models
from django.utils import timezone


def queue_existing_formal_cases(apps, schema_editor):
    case = apps.get_model("hr", "PendingOnboarding")
    case.objects.using(schema_editor.connection.alias).filter(
        status="ACTIVE", person__isnull=True, details__has_key="formal_candidate_source"
    ).update(registration_due_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("hr", "0044_onboarding_account_creation_receipt")]
    operations = [
        migrations.AddField(
            model_name="pendingonboarding",
            name="registration_due_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.RunPython(queue_existing_formal_cases, migrations.RunPython.noop),
    ]
