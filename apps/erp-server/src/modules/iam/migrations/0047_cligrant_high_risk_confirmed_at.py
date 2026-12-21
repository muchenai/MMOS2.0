from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0046_project_cost_detail_permission")]

    operations = [
        migrations.AddField(
            model_name="cligrant",
            name="high_risk_confirmed_at",
            field=models.DateTimeField(null=True),
        ),
    ]
