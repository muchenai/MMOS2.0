from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0034_close_integrity")]
    operations = [
        migrations.CreateModel(
            name="CoverageFundSource",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "file",
                    models.OneToOneField(
                        to="payroll.payrollstatutoryfile",
                        on_delete=models.PROTECT,
                        related_name="fund_source",
                    ),
                ),
                ("contribution_type", models.CharField(max_length=8)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(contribution_type__in=("NORMAL", "BACKPAY")),
                        name="cov_fund_source_type",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageFundContribution",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "row",
                    models.OneToOneField(
                        to="payroll.payrollstatutoryrow",
                        on_delete=models.PROTECT,
                        related_name="fund_contribution",
                    ),
                ),
                (
                    "receipt",
                    models.ForeignKey(
                        to="payroll.coverageevidence", null=True, on_delete=models.PROTECT
                    ),
                ),
                ("person", models.ForeignKey(to="hr.person", on_delete=models.PROTECT)),
                ("entity", models.ForeignKey(to="payroll.payrollentity", on_delete=models.PROTECT)),
                ("fee_month", models.DateField()),
                ("salary_month", models.DateField()),
                ("contribution_type", models.CharField(max_length=8)),
                ("document_digest", models.CharField(max_length=64)),
                ("personal", models.DecimalField(max_digits=14, decimal_places=2)),
                ("employer", models.DecimalField(max_digits=14, decimal_places=2)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("person", "fee_month", "contribution_type"),
                        name="cov_contrib_person_fee",
                    ),
                    models.UniqueConstraint(
                        fields=("person", "salary_month", "contribution_type"),
                        name="cov_contrib_person_salary",
                    ),
                    models.UniqueConstraint(
                        fields=("entity", "fee_month", "document_digest", "contribution_type"),
                        name="cov_contrib_document_fee",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(personal__gte=0, employer__gte=0)
                        & (
                            models.Q(contribution_type="NORMAL")
                            | models.Q(contribution_type="BACKPAY", receipt__isnull=False)
                        ),
                        name="cov_contrib_receipt_type",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            """
          CREATE TRIGGER cov_fund_source_fixed BEFORE UPDATE OR DELETE ON payroll_coveragefundsource
            FOR EACH ROW EXECUTE FUNCTION payroll_cov_immutable();
          CREATE TRIGGER cov_fund_line_fixed BEFORE UPDATE OR DELETE ON payroll_coveragefundcontribution
            FOR EACH ROW EXECUTE FUNCTION payroll_cov_immutable();
          CREATE FUNCTION payroll_check_fund_line() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN
            IF NOT EXISTS (
              SELECT 1 FROM payroll_payrollstatutoryrow r
              JOIN payroll_payrollstatutoryfile f ON f.id=r.file_id
              JOIN payroll_coveragefundsource s ON s.file_id=f.id
              JOIN payroll_payrollstatutorybatch b ON b.id=f.batch_id
              WHERE r.id=NEW.row_id AND f.claimed AND b.status='REVIEW' AND r.issue=''
                AND r.person_id=NEW.person_id AND b.entity_id=NEW.entity_id
                AND b.fee_month=NEW.fee_month AND b.salary_month=NEW.salary_month
                AND s.contribution_type=NEW.contribution_type
                AND NEW.personal=CASE WHEN r.sealed THEN 0 ELSE r.reported_personal END
                AND NEW.employer=CASE WHEN r.sealed THEN 0 ELSE r.reported_employer END
            ) THEN RAISE EXCEPTION 'unverified fund source' USING ERRCODE='23514'; END IF;
            IF NEW.contribution_type='BACKPAY' AND NOT EXISTS (
              SELECT 1 FROM payroll_coverageevidence e JOIN payroll_coveragetask t ON t.id=e.task_id
              JOIN payroll_coverageprofile p ON p.id=t.profile_id
              WHERE e.id=NEW.receipt_id AND e.archive_state='READY' AND e.outcome='SUCCESS'
              AND t.status='SUCCESS' AND t.action='BACKPAY' AND t.fee_month=NEW.fee_month
              AND p.kind='FUND' AND p.entity_id=NEW.entity_id AND p.person_id=NEW.person_id
            ) THEN RAISE EXCEPTION 'unverified backpay receipt' USING ERRCODE='23514'; END IF;
            RETURN NEW;
          END $$;
          CREATE TRIGGER cov_fund_line_verified BEFORE INSERT ON payroll_coveragefundcontribution
            FOR EACH ROW EXECUTE FUNCTION payroll_check_fund_line();
        """,
            """
          DROP FUNCTION payroll_check_fund_line() CASCADE;
          DROP TRIGGER cov_fund_source_fixed ON payroll_coveragefundsource;
          DROP TRIGGER cov_fund_line_fixed ON payroll_coveragefundcontribution;
        """,
        ),
    ]
