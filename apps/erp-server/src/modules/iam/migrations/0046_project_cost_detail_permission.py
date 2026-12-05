"""Register standalone permission for project personnel cost details; no automatic grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    ct, _ = ContentType.objects.using(alias).get_or_create(
        app_label="annotation", model="operatingweeklyreport"
    )
    Permission.objects.using(alias).get_or_create(
        content_type=ct,
        codename="view_project_cost_details",
        defaults={"name": "查看项目人员成本明细"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0045_retire_v1_project_workflow_permissions")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
