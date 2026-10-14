from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    ct, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="project")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=ct,
        codename="view_project_output_configuration",
        defaults={"name": "查看产出配置"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0017_directory_account_confirmation")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
