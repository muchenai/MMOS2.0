import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0020_probation_status"),
        ("organization", "0016_preserve_existing_assignment_access"),
    ]
    operations = [
        # 只加可空引用，保留所有旧文字，不猜匹配、不改现有任职。
        migrations.AddField(
            model_name="person",
            name="work_location_ref",
            field=models.ForeignKey(
                to="organization.worklocation",
                null=True,
                blank=True,
                editable=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="referencing_people",
            ),
        ),
    ]
