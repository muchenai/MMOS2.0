from django.db import migrations, models


def pk():
    return (
        "id",
        models.BigAutoField(
            auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
        ),
    )


def fk(target, **kwargs):
    return models.ForeignKey(target, on_delete=models.PROTECT, **kwargs)


def options(*constraints):
    return {"default_permissions": (), "constraints": list(constraints)}


def unique(name, *fields):
    return models.UniqueConstraint(fields=fields, name=name)


IMMUTABLE = ("revision", "claim", "allocation", "lossentry", "result")
PROTECT = (
    """
CREATE FUNCTION payroll_commission_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'confirmed commission facts and trial revisions are append only'; END $$;
"""
    + "\n".join(
        f"CREATE TRIGGER commission_immutable BEFORE UPDATE OR DELETE ON payroll_profitcommission{table} "
        "FOR EACH ROW EXECUTE FUNCTION payroll_commission_immutable();"
        for table in IMMUTABLE
    )
    + """
CREATE TRIGGER commission_confirmed_immutable BEFORE UPDATE OR DELETE ON payroll_profitcommissionbatch
FOR EACH ROW WHEN (OLD.confirmed_at IS NOT NULL) EXECUTE FUNCTION payroll_commission_immutable();
"""
)
UNPROTECT = (
    "\n".join(
        f"DROP TRIGGER commission_immutable ON payroll_profitcommission{t};" for t in IMMUTABLE
    )
    + """
DROP TRIGGER commission_confirmed_immutable ON payroll_profitcommissionbatch;
DROP FUNCTION payroll_commission_immutable();
"""
)


class Migration(migrations.Migration):
    dependencies = [("payroll", "0026_merge_subsidies_and_drafts")]
    operations = [
        migrations.CreateModel(
            name="ProfitCommissionBatch",
            fields=[
                pk(),
                ("month", models.DateField(unique=True)),
                ("version", models.PositiveIntegerField(default=0)),
                ("confirmed_at", models.DateTimeField(null=True)),
                ("confirmed_by", fk("iam.user", null=True)),
                ("confirm_key", models.UUIDField(null=True)),
            ],
            options={
                **options(
                    models.CheckConstraint(
                        condition=models.Q(month__day=1), name="commission_month_first"
                    ),
                    unique("commission_confirm_key", "confirmed_by", "confirm_key"),
                ),
                "permissions": [
                    ("view_profit_commissions", "查看项目利润提成"),
                    ("manage_profit_commissions", "试算与核对项目利润提成"),
                    ("confirm_profit_commissions", "确认项目利润提成与亏损结转"),
                    ("export_profit_commissions", "导出已确认项目利润提成"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ProfitCommissionRevision",
            fields=[
                pk(),
                ("batch", fk("payroll.profitcommissionbatch", related_name="revisions")),
                ("version", models.PositiveIntegerField()),
                ("actor", fk("iam.user")),
                ("request_key", models.UUIDField()),
                ("request_digest", models.CharField(max_length=64)),
                ("inputs", models.JSONField()),
                ("snapshot", models.JSONField()),
                ("fingerprint", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options=options(
                unique("commission_revision_uq", "batch", "version"),
                unique("commission_trial_key", "actor", "request_key"),
            ),
        ),
        migrations.CreateModel(
            name="ProfitCommissionClaim",
            fields=[
                pk(),
                ("revision", fk("payroll.profitcommissionrevision")),
                ("source", models.CharField(max_length=80)),
                ("role", models.CharField(max_length=16)),
            ],
            options=options(unique("commission_source_role_uq", "source", "role")),
        ),
        migrations.CreateModel(
            name="ProfitCommissionAllocation",
            fields=[
                pk(),
                ("claim", fk("payroll.profitcommissionclaim", related_name="allocations")),
                ("line", models.CharField(max_length=80)),
                ("project_id", models.PositiveBigIntegerField(null=True)),
                ("person", fk("hr.person")),
                ("amount", models.TextField()),
                ("basis", models.JSONField()),
            ],
            options=options(unique("commission_allocation_uq", "claim", "line", "person")),
        ),
        migrations.CreateModel(
            name="ProfitCommissionLossEntry",
            fields=[
                pk(),
                ("revision", fk("payroll.profitcommissionrevision")),
                ("month", models.DateField()),
                ("person", fk("hr.person")),
                ("opening", models.TextField()),
                ("profit", models.TextField()),
                ("closing", models.TextField()),
                ("basis", models.CharField(max_length=240)),
            ],
            options=options(unique("commission_loss_person_month", "person", "month")),
        ),
        migrations.CreateModel(
            name="ProfitCommissionResult",
            fields=[
                pk(),
                ("revision", fk("payroll.profitcommissionrevision")),
                ("person", fk("hr.person")),
                ("employee_no", models.CharField(max_length=64)),
                ("name", models.CharField(max_length=200)),
                ("components", models.JSONField()),
                ("salary_columns", models.JSONField()),
                ("manager_sample", models.TextField(null=True)),
            ],
            options=options(unique("commission_result_person_uq", "revision", "person")),
        ),
        migrations.RunSQL(PROTECT, UNPROTECT),
    ]
