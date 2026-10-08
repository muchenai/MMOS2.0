from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0010_person_employment_status_and_more")]

    operations = [
        migrations.AlterField(
            model_name="recruitmentdemand",
            name="demand_type",
            field=models.CharField(
                choices=[("LEGACY", "历史骨架"), ("TRIAL", "试标招聘"), ("EXECUTION", "执行招聘")],
                default="LEGACY",
                max_length=16,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="recruitmentdemand", name="trial_recruitment_required_fields_ck"
        ),
        migrations.AddConstraint(
            model_name="recruitmentdemand",
            constraint=models.CheckConstraint(
                condition=models.Q(demand_type="LEGACY")
                | (
                    models.Q(
                        demand_type="TRIAL",
                        project__isnull=False,
                        trial__isnull=False,
                        initiation_application__isnull=False,
                        requested_by__isnull=False,
                        headcount__gt=0,
                    )
                    & ~models.Q(requirement_text="")
                )
                | (
                    models.Q(
                        demand_type="EXECUTION",
                        project__isnull=False,
                        trial__isnull=True,
                        initiation_application__isnull=False,
                        requested_by__isnull=False,
                        headcount__gt=0,
                    )
                    & ~models.Q(requirement_text="")
                ),
                name="trial_recruitment_required_fields_ck",
            ),
        ),
        migrations.AddIndex(
            model_name="recruitmentdemand",
            index=models.Index(
                fields=["project", "demand_type", "created_at"], name="execution_recruitment_idx"
            ),
        ),
    ]
