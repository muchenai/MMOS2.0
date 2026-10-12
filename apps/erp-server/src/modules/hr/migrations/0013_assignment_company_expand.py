"""扩展当前公司投影及任职快照，不改旧身份/任职事实。"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0012_merge_permission_runtime"),
        ("organization", "0004_company_position_expand"),
    ]

    operations = [
        migrations.AddField(
            model_name="person",
            name="company",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="company_people",
                to="organization.organization",
            ),
        ),
        migrations.AddField(
            model_name="person",
            name="assignment_version",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="employmentassignment",
            name="company",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="company_assignments",
                to="organization.organization",
            ),
        ),
        *[
            migrations.AddField(
                model_name="employmentassignment",
                name=name,
                field=models.CharField(blank=True, max_length=128, null=True),
            )
            for name in [
                "company_name_snapshot",
                "department_name_snapshot",
                "position_name_snapshot",
                "manager_name_snapshot",
            ]
        ],
    ]
