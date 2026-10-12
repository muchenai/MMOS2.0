import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("organization", "0005_company_permissions")]

    operations = [
        migrations.AlterField(
            model_name="position",
            name="organization",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="positions",
                to="organization.organization",
            ),
        ),
    ]
