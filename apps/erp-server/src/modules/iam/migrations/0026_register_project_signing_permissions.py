"""Register independent signing permissions without changing existing user grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    ct, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="projectsigning")
    )
    permission = apps.get_model("auth", "Permission")
    for codename, label in (
        ("view_project_signing", "查看项目签单"),
        ("manage_project_signing", "维护项目签单"),
    ):
        permission.objects.using(alias).get_or_create(
            content_type=ct, codename=codename, defaults={"name": label}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0025_application_assigned_scope"),
        ("annotation", "0089_project_signing"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
