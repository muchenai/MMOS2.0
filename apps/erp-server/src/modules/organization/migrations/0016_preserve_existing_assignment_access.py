from django.db import migrations, models


def protect_old_inactive(apps, schema_editor):
    # 在切换新规则前，旧停用/已删除/未知状态一律不自动恢复资格。
    alias = schema_editor.connection.alias
    for name in ("Organization", "Position"):
        model = apps.get_model("organization", name)
        model.objects.using(alias).exclude(status="ACTIVE").update(
            assignment_access_preserved=False
        )
        model.objects.using(alias).filter(deleted_at__isnull=False).update(
            assignment_access_preserved=False
        )


class Migration(migrations.Migration):
    dependencies = [("organization", "0015_normalized_organization_names")]
    operations = [
        migrations.AddField(
            model_name="organization",
            name="assignment_access_preserved",
            field=models.BooleanField(default=True, editable=False),
        ),
        migrations.AddField(
            model_name="position",
            name="assignment_access_preserved",
            field=models.BooleanField(default=True, editable=False),
        ),
        migrations.RunPython(protect_old_inactive, migrations.RunPython.noop),
    ]
