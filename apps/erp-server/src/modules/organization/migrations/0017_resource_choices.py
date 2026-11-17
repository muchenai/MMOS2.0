from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("organization", "0016_preserve_existing_assignment_access")]
    operations = [
        # 选项元数据不等于数据库CHECK；不在此清洗或拒绝未知历史状态。
        migrations.AlterField(
            model_name="organization",
            name="status",
            field=models.CharField(
                max_length=16, default="ACTIVE", choices=[("ACTIVE", "启用"), ("INACTIVE", "停用")]
            ),
        ),
        migrations.AlterField(
            model_name="position",
            name="status",
            field=models.CharField(
                max_length=16, default="ACTIVE", choices=[("ACTIVE", "启用"), ("INACTIVE", "停用")]
            ),
        ),
        migrations.AlterField(
            model_name="position",
            name="validity_mode",
            field=models.CharField(
                max_length=24,
                blank=True,
                choices=[
                    ("DATE_RANGE", "时间段"),
                    ("ALWAYS_ENABLED", "永久启用"),
                    ("ALWAYS_DISABLED", "永久停用"),
                ],
            ),
        ),
    ]
