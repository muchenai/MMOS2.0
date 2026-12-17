from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0041_payroll_source_claims")]
    operations = [
        migrations.CreateModel(
            name="ProfitCommissionCompletion",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "revision",
                    models.OneToOneField(
                        on_delete=models.PROTECT,
                        related_name="completion",
                        to="payroll.profitcommissionrevision",
                    ),
                ),
                ("confirmed_by", models.ForeignKey(on_delete=models.PROTECT, to="iam.user")),
                ("confirm_key", models.UUIDField()),
                ("confirmed_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=["confirmed_by", "confirm_key"], name="commission_completion_key_uq"
                    )
                ],
            },
        ),
        migrations.RunSQL(
            "CREATE TRIGGER commission_immutable BEFORE UPDATE OR DELETE "
            "ON payroll_profitcommissioncompletion FOR EACH ROW "
            "EXECUTE FUNCTION payroll_commission_immutable();",
            "DROP TRIGGER commission_immutable ON payroll_profitcommissioncompletion;",
        ),
    ]
