"""正式算薪版本、快照与程序级不可改写的入账证据。"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def ident():
    return (
        "id",
        models.BigAutoField(
            auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
        ),
    )


def fk(to, related_name="+", **kwargs):
    return models.ForeignKey(
        to=to, on_delete=django.db.models.deletion.PROTECT, related_name=related_name, **kwargs
    )


def amount():
    return models.DecimalField(max_digits=22, decimal_places=2)


IMMUTABLE = (
    "payroll_payrollcalculation",
    "payroll_payrollcloseversion",
    "payroll_payrollcloserow",
    "payroll_payrollapprovedcost",
    "payroll_payrolltaxwaiver",
    "payroll_payrollcloseaction",
)


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0026_merge_subsidies_and_drafts"),
        ("annotation", "0170_merge_personnel_digest_and_feishu_master_sync"),
    ]
    operations = [
        migrations.CreateModel(
            name="PayrollCalculation",
            fields=[
                ident(),
                ("version", models.PositiveIntegerField()),
                ("revision", models.PositiveIntegerField()),
                ("digest", models.CharField(max_length=64)),
                ("snapshot", models.JSONField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("draft", fk("payroll.monthlypayrolldraft", "calculations")),
                ("actor", fk(settings.AUTH_USER_MODEL)),
            ],
            options={
                "default_permissions": (),
                "permissions": [
                    ("prepare_monthly_salary", "固化月薪试算并送审"),
                    ("lock_monthly_salary", "飞书终审后锁定工资月"),
                    ("reopen_monthly_salary", "有依据地反锁并更正工资月"),
                    ("waive_monthly_income_tax", "确认本月个税豁免"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("draft", "version", "revision", "digest"),
                        name="salary_calculation_unique_proof",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="PayrollCloseVersion",
            fields=[
                ident(),
                ("month", models.DateField()),
                ("version", models.PositiveIntegerField()),
                ("digest", models.CharField(max_length=64)),
                ("approval_ref", models.CharField(max_length=128, unique=True)),
                ("approval_evidence", models.JSONField()),
                ("reason", models.CharField(blank=True, max_length=500)),
                ("totals", models.JSONField()),
                ("locked_at", models.DateTimeField(auto_now_add=True)),
                ("locked_by", fk(settings.AUTH_USER_MODEL)),
                ("draft", fk("payroll.monthlypayrolldraft", "closed_versions")),
                (
                    "calculation",
                    models.OneToOneField(
                        to="payroll.payrollcalculation", on_delete=django.db.models.deletion.PROTECT
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("month", "version"), name="salary_close_month_version"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="PayrollCloseRow",
            fields=[
                ident(),
                ("snapshot", models.JSONField()),
                ("identity_ciphertext", models.TextField()),
                ("key_version", models.CharField(max_length=64)),
                ("close", fk("payroll.payrollcloseversion", "salary_rows")),
                ("person", fk("hr.person")),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("close", "person"), name="salary_close_person_row"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="PayrollApprovedCost",
            fields=[
                ident(),
                ("day", models.DateField()),
                ("hours", models.DecimalField(max_digits=24, decimal_places=6)),
                ("taxable", amount()),
                ("net", amount()),
                ("employer_social", amount()),
                ("employer_fund", amount()),
                ("company_borne", amount()),
                ("row", fk("payroll.payrollcloserow", "cost_facts")),
                ("project", fk("annotation.project", null=True)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("row", "project", "day"),
                        nulls_distinct=False,
                        name="salary_cost_row_project_date",
                    )
                ],
                "indexes": [models.Index(fields=("project", "day"), name="salary_cost_scope_idx")],
            },
        ),
        migrations.CreateModel(
            name="PayrollTrainingReservation",
            fields=[
                ident(),
                (
                    "payable",
                    models.OneToOneField(
                        to="payroll.trainingsubsidypayable",
                        on_delete=django.db.models.deletion.PROTECT,
                    ),
                ),
                ("row", fk("payroll.payrollcloserow")),
            ],
            options={"default_permissions": ()},
        ),
        migrations.CreateModel(
            name="PayrollTaxWaiver",
            fields=[
                ident(),
                ("taxable", amount()),
                ("active", models.BooleanField()),
                ("reason", models.CharField(max_length=500)),
                ("authority_ref", models.CharField(max_length=128)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "draft",
                    models.ForeignKey(
                        to="payroll.monthlypayrolldraft",
                        on_delete=django.db.models.deletion.PROTECT,
                    ),
                ),
                (
                    "person",
                    models.ForeignKey(to="hr.person", on_delete=django.db.models.deletion.PROTECT),
                ),
                ("actor", fk(settings.AUTH_USER_MODEL)),
            ],
            options={
                "default_permissions": (),
                "indexes": [
                    models.Index(fields=("draft", "person", "-id"), name="salary_waiver_lookup")
                ],
            },
        ),
        migrations.CreateModel(
            name="PayrollCloseAction",
            fields=[
                ident(),
                ("key", models.UUIDField()),
                ("action", models.CharField(max_length=24)),
                ("payload_digest", models.CharField(max_length=64)),
                ("reference", models.PositiveBigIntegerField()),
                ("reason", models.CharField(max_length=500, blank=True)),
                ("evidence_ref", models.CharField(max_length=128, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "draft",
                    models.ForeignKey(
                        to="payroll.monthlypayrolldraft",
                        on_delete=django.db.models.deletion.PROTECT,
                    ),
                ),
                ("actor", fk(settings.AUTH_USER_MODEL)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("actor", "key"), name="salary_close_request_key"
                    )
                ],
            },
        ),
        migrations.RunSQL(
            sql=[
                f"CREATE TRIGGER salary_frozen_no_rewrite BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite()"
                for table in IMMUTABLE
            ],
            reverse_sql=[
                f"DROP TRIGGER salary_frozen_no_rewrite ON {table}" for table in reversed(IMMUTABLE)
            ],
        ),
    ]
