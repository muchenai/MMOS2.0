from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0015_december_reference_salary_ranges")]
    operations = [
        migrations.AddField(
            model_name="monthlycostlabelrate",
            name="manually_maintained",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="monthlycostlabelrate",
            name="version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AlterModelOptions(
            name="monthlycostlabelrate",
            options={
                "default_permissions": (),
                "permissions": [("maintain_cost_grade_rates", "维护全局分级成本标准")],
            },
        ),
        migrations.CreateModel(
            name="CostGradeRateChange",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("previous_month", models.DateField(null=True)),
                ("previous_rate", models.DecimalField(max_digits=12, decimal_places=2, null=True)),
                ("daily_rate", models.DecimalField(max_digits=12, decimal_places=2)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=models.PROTECT, to="iam.user")),
                (
                    "rate",
                    models.ForeignKey(on_delete=models.PROTECT, to="payroll.monthlycostlabelrate"),
                ),
            ],
            options={"default_permissions": ()},
        ),
    ]
