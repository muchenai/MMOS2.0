from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    ct, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="project")
    )
    for code, name in [
        ("view_project_output", "查看项目产出"),
        ("sync_project_output", "同步项目产出"),
    ]:
        apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
            content_type=ct, codename=code, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0018_register_output_source_read")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
