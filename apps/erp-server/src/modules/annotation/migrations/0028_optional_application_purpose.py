from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0027_customernumbersequence"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="project",
            name="project_v1_required_links",
        ),
        migrations.AddConstraint(
            model_name="project",
            constraint=models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(requirement__isnull=False, pm__isnull=False),
                name="project_v1_required_links",
            ),
        ),
    ]
