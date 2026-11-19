from django.db import migrations
from django.db.models import Count, F, Min, Subquery


def requeue_cross_project_days(apps, schema_editor):
    observations = apps.get_model("annotation", "PersonnelOutputObservation").objects.using(
        schema_editor.connection.alias
    )
    groups = (
        observations.filter(
            current=True, reason="", person_id__isnull=False, evidence__verified=True
        )
        .values("person_id", "work_date")
        .annotate(projects=Count("project_id", distinct=True), first_row=Min("pk"))
        .filter(projects__gte=2)
    )
    observations.filter(pk__in=Subquery(groups.values("first_row"))).update(
        processed=False, processing_version=F("processing_version") + 1
    )


class Migration(migrations.Migration):
    dependencies = [("annotation", "0155_personnel_schedule_execution_failure_count")]
    operations = [migrations.RunPython(requeue_cross_project_days, migrations.RunPython.noop)]
