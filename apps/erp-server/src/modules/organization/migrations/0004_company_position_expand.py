"""仅扩展结构；公司节点和归属必须通过确认清单另行建立。"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("organization", "0003_granular_business_permissions")]

    operations = [
        migrations.AddField(
            model_name="organization",
            name="company",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="company_departments",
                to="organization.organization",
            ),
        ),
        migrations.AddField(
            model_name="organization",
            name="version",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="position",
            name="company",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="company_positions",
                to="organization.organization",
            ),
        ),
        migrations.AddField(
            model_name="position",
            name="version",
            field=models.PositiveIntegerField(default=0),
        ),
    ]
