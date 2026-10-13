from django.db import migrations
from django.db.models import Exists, F, OuterRef, Subquery


def forwards(apps, schema_editor):
    Requirement = apps.get_model("annotation", "ProjectRequirement")
    Application = apps.get_model("annotation", "ProjectInitiationRequest")
    Project = apps.get_model("annotation", "Project")
    alias = schema_editor.connection.alias
    current = (
        Application.objects.using(alias)
        .filter(
            requirement_id=OuterRef("pk"),
            status__in=("EDITING", "RETURNED", "SUBMITTED", "APPROVED"),
        )
        .order_by("-id")
    )
    Requirement.objects.using(alias).filter(is_legacy=False, status="CLAIMED").alias(
        _current_status=Subquery(current.values("status")[:1]),
        _current_project=Subquery(current.values("project_id")[:1]),
        _has_project=Exists(Project.objects.using(alias).filter(requirement_id=OuterRef("pk"))),
    ).filter(
        _current_status__in=("EDITING", "RETURNED", "SUBMITTED"),
        _has_project=False,
        _current_project__isnull=True,
    ).update(status="CLAIMING", version=F("version") + 1)


def backwards(apps, schema_editor):
    Requirement = apps.get_model("annotation", "ProjectRequirement")
    Requirement.objects.using(schema_editor.connection.alias).filter(
        is_legacy=False,
        status="CLAIMING",
    ).update(status="CLAIMED", version=F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("annotation", "0046_projectrequirement_expires_at_and_more")]
    operations = [migrations.RunPython(forwards, backwards)]
