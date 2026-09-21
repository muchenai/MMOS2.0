import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0020_secondment_results_and_member_uniqueness"),
        ("hr", "0004_trial_recruitment_demand"),
    ]

    operations = [
        migrations.CreateModel(
            name="RecruitmentDemandPerson",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("result_key", models.CharField(max_length=128)),
                ("result_hash", models.CharField(max_length=64)),
                ("confirmed_at", models.DateTimeField()),
                (
                    "demand",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="confirmed_people",
                        to="hr.recruitmentdemand",
                    ),
                ),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_recruitment_confirmations",
                        to="hr.person",
                    ),
                ),
            ],
            options={
                "db_table": "recruitment_demand_person",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("demand", "person"),
                        name="recruitment_demand_person_uq",
                    ),
                    models.UniqueConstraint(
                        fields=("demand", "result_key"),
                        name="recruitment_demand_result_key_uq",
                    ),
                ],
            },
        )
    ]
