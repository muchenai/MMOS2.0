import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0011_add_application_claim_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="projecttrial",
            name="project",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="trial",
                to="annotation.project",
            ),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
