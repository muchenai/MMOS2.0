"""Register standalone permission for manual project closure; no automatic grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    ct, _ = ContentType.objects.using(alias).get_or_create(app_label="annotation", model="project")
    Permission.objects.using(alias).get_or_create(
        content_type=ct,
        codename="close_project_manually",
        defaults={"name": "手动结束项目"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0048_fresh_install_granular"),
        ("annotation", "0181_manual_closure_and_supplementary_quotation"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
