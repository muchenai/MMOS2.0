"""Register monetary read boundaries; no automatic grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    ct, _ = ContentType.objects.using(alias).get_or_create(
        app_label="annotation", model="operatingweeklyreport"
    )
    for code, name in (
        ("view_operating_value", "查看经营产值"),
        ("view_operating_cost", "查看经营成本及明细"),
        ("view_operating_profit", "查看经营利润及利润率"),
    ):
        Permission.objects.using(alias).get_or_create(
            content_type=ct, codename=code, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0029_permission_refinements")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
