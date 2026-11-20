from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError


def reject_unsafe_rollback(apps, schema_editor):
    correction = apps.get_model("hr", "OnboardingMaterialCorrection")
    if (
        correction.objects.using(schema_editor.connection.alias)
        .exclude(category="contact")
        .exists()
    ):
        raise IrreversibleError(
            "Education correction history exists. Preserve its field permissions before rollback."
        )


class Migration(migrations.Migration):
    dependencies = [("hr", "0046_onboarding_signing_receipt")]

    operations = [
        migrations.AddField(
            model_name="onboardingmaterialintake",
            name="education_overrides",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="onboardingmaterialcorrection",
            name="category",
            field=models.CharField(default="contact", max_length=16),
        ),
        migrations.AlterModelOptions(
            name="onboardingmaterialintake",
            options={
                "permissions": [
                    ("review_onboarding_materials", "核对已提交的入职资料"),
                    ("correct_onboarding_material_contacts", "更正未建档入职联系资料"),
                    ("correct_onboarding_material_education", "更正未建档入职学历与能力资料"),
                ],
            },
        ),
        migrations.RunPython(migrations.RunPython.noop, reject_unsafe_rollback),
    ]
