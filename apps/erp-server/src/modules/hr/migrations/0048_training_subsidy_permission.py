from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("hr", "0047_material_education_corrections")]

    operations = [
        migrations.AlterModelOptions(
            name="candidate",
            options={
                "permissions": [
                    ("correct_candidate_training", "更正候选人培训结果及补贴"),
                    ("view_training_subsidy_amount", "查看培训补贴金额及更正历史"),
                    ("manage_candidate_training_scope", "管理候选人培训及归属"),
                    ("view_onboarding_candidates", "查看候选人培训记录"),
                    ("assess_onboarding_candidates", "评定候选人培训"),
                    ("manage_onboarding_candidate_scope", "核对候选人及培训归属"),
                    ("correct_onboarding_training", "更正培训结果及补贴"),
                ],
            },
        ),
    ]
