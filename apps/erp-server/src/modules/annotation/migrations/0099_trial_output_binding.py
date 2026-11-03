from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0098_merge_cash_and_external_output")]
    operations = [
        migrations.AddField(
            model_name="projecttrialresultrevision",
            name="output_binding",
            field=models.JSONField(default=dict),
        ),
        migrations.RemoveConstraint(model_name="projectworkitem", name="project_work_status_valid"),
        migrations.AddConstraint(
            model_name="projectworkitem",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["OPEN", "DONE", "RETIRED"]),
                name="project_work_status_valid",
            ),
        ),
    ]
