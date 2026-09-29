from django.db import migrations, models


def backfill_requirement_codes(apps, schema_editor):
    requirement_model = apps.get_model("annotation", "ProjectRequirement")
    for requirement in requirement_model.objects.order_by("pk").iterator(chunk_size=1000):
        requirement_model.objects.filter(pk=requirement.pk).update(
            requirement_code=str(requirement.pk)
        )


class Migration(migrations.Migration):
    dependencies = [("annotation", "0033_project_risk_level")]

    operations = [
        migrations.AddField(
            model_name="projectrequirement",
            name="requirement_code",
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
        migrations.RunPython(backfill_requirement_codes, migrations.RunPython.noop),
    ]
