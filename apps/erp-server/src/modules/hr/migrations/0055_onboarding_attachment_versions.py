import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0054_personbankaccount_personbankaccountsource_and_more")]

    operations = [
        migrations.AlterModelOptions(
            name="onboardingmaterialintake",
            options={
                "permissions": [
                    ("review_onboarding_materials", "核对已提交的入职资料"),
                    ("correct_onboarding_material_contacts", "更正未建档入职联系资料"),
                    ("correct_onboarding_material_education", "更正未建档入职学历与能力资料"),
                    ("correct_onboarding_material_attachments", "更正未建档入职资料附件"),
                ]
            },
        ),
        migrations.CreateModel(
            name="OnboardingMaterialAttachmentVersion",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("field", models.CharField(max_length=32)),
                ("version", models.PositiveIntegerField()),
                ("storage_path", models.CharField(max_length=500)),
                ("original_name", models.CharField(blank=True, max_length=255)),
                ("content_type", models.CharField(blank=True, max_length=128)),
                ("size", models.PositiveBigIntegerField(default=0)),
                ("reason", models.CharField(max_length=300)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "actor",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="iam.user"),
                ),
                (
                    "intake",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="attachment_versions",
                        to="hr.onboardingmaterialintake",
                    ),
                ),
            ],
            options={"default_permissions": ()},
        ),
        migrations.AddConstraint(
            model_name="onboardingmaterialattachmentversion",
            constraint=models.UniqueConstraint(
                fields=("intake", "field", "version"),
                name="hr_material_attachment_version_uq",
            ),
        ),
        migrations.AddIndex(
            model_name="onboardingmaterialattachmentversion",
            index=models.Index(
                fields=["intake", "field", "-version"], name="hr_onboardi_intake__99e641_idx"
            ),
        ),
    ]
