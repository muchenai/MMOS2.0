from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    ct, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="project")
    )
    for code, name in [
        ("review_project_output_backfill", "审核项目产出补采"),
        ("bypass_project_output_backfill", "直接补采项目产出"),
    ]:
        apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
            content_type=ct, codename=code, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0019_register_output_permissions")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
