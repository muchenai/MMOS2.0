import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0020_secondment_results_and_member_uniqueness"),
        ("hr", "0005_trial_recruitment_people"),
    ]

    operations = [
        migrations.AlterField(
            model_name="trialsecondmentrequest",
            name="candidate",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="secondment_requests",
                to="annotation.trialresourcecandidate",
            ),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="recruitment_person",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="secondment_requests",
                to="hr.recruitmentdemandperson",
            ),
        ),
        migrations.AddConstraint(
            model_name="trialsecondmentrequest",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(candidate__isnull=False, recruitment_person__isnull=True)
                    | models.Q(candidate__isnull=True, recruitment_person__isnull=False)
                ),
                name="trial_secondment_one_source_ck",
            ),
        ),
    ]
