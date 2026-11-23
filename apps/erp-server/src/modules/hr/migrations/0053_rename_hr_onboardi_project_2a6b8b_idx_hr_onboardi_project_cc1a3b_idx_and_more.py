from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0052_onboarding_handoffs"),
    ]

    operations = [
        migrations.RenameIndex(
            model_name="onboardinghandoff",
            new_name="hr_onboardi_project_cc1a3b_idx",
            old_name="hr_onboardi_project_2a6b8b_idx",
        ),
        migrations.RenameIndex(
            model_name="onboardinghandoff",
            new_name="hr_onboardi_onboard_71701b_idx",
            old_name="hr_onboardi_onboard_6f84c1_idx",
        ),
    ]
