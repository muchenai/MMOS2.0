"""REQ-0039 计件项目报价人效：报价保存当次提交值，项目保存当前值。

两列均为可空新增列，不回填历史数据；历史报价和项目即为“未填写”。
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0176_personnel_scheduling_dual_rest"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="quoted_efficiency",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True),
        ),
        migrations.AddField(
            model_name="projectquote",
            name="quoted_efficiency",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True),
        ),
        migrations.AddConstraint(
            model_name="project",
            constraint=models.CheckConstraint(
                condition=models.Q(quoted_efficiency__isnull=True)
                | models.Q(quoted_efficiency__gt=0),
                name="project_quoted_efficiency_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="projectquote",
            constraint=models.CheckConstraint(
                condition=models.Q(quoted_efficiency__isnull=True)
                | models.Q(quoted_efficiency__gt=0),
                name="quote_quoted_efficiency_positive",
            ),
        ),
    ]
