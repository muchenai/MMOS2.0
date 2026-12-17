"""另建分主体税单事实，不迁移、不改写已确认税单或五险一金。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0035_fund_supplement")]
    operations = [
        migrations.CreateModel(
            name="PayrollTaxSegmentPosting",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("salary_month", models.DateField()),
                ("fee_month", models.DateField()),
                ("tax_type", models.CharField(max_length=16)),
                ("monthly_wage", models.DecimalField(max_digits=24, decimal_places=2)),
                ("segment_wage", models.DecimalField(max_digits=24, decimal_places=2)),
                ("personal", models.DecimalField(max_digits=22, decimal_places=2)),
                ("expected_entities", models.JSONField()),
                ("basis_digest", models.CharField(max_length=64)),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="tax_segments",
                        to="payroll.payrollstatutorybatch",
                    ),
                ),
                (
                    "entity",
                    models.ForeignKey(
                        on_delete=models.PROTECT, related_name="+", to="payroll.payrollentity"
                    ),
                ),
                (
                    "person",
                    models.ForeignKey(on_delete=models.PROTECT, related_name="+", to="hr.person"),
                ),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("person", "salary_month", "entity"),
                        name="tax_segment_salary_person_owner",
                    ),
                    models.UniqueConstraint(
                        fields=("person", "fee_month", "entity"),
                        name="tax_segment_fee_person_owner",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            salary_month__day=1,
                            fee_month__day=1,
                            tax_type__in=("工资薪金", "连续劳务", "非连续劳务"),
                        ),
                        name="tax_segment_months_and_type",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            """
            CREATE FUNCTION payroll_tax_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                -- 两表、两种月份共享人员锁；不同工资月映射到同一费款月也不能穿透。
                PERFORM pg_advisory_xact_lock(hashtextextended('payroll.tax.person:' || NEW.person_id, 0));
                IF TG_TABLE_NAME = 'payroll_payrollstatutoryposting' THEN
                    IF NOT EXISTS (SELECT FROM payroll_payrolltaxsegmentposting s
                        WHERE s.person_id=NEW.person_id AND (s.salary_month=NEW.salary_month OR s.fee_month=NEW.fee_month))
                    THEN RETURN NEW; END IF;
                ELSE
                    IF NOT EXISTS (SELECT FROM payroll_payrollstatutoryposting s WHERE s.kind='TAX'
                        AND s.person_id=NEW.person_id AND (s.salary_month=NEW.salary_month OR s.fee_month=NEW.fee_month))
                    AND NOT EXISTS (SELECT FROM payroll_payrolltaxsegmentposting s WHERE s.person_id=NEW.person_id
                        AND (s.salary_month=NEW.salary_month OR s.fee_month=NEW.fee_month)
                        AND (s.salary_month,s.fee_month,s.basis_digest,s.expected_entities,s.monthly_wage)
                            IS DISTINCT FROM (NEW.salary_month,NEW.fee_month,NEW.basis_digest,NEW.expected_entities,NEW.monthly_wage))
                    THEN RETURN NEW; END IF;
                END IF;
                RAISE EXCEPTION 'conflicting tax posting scope' USING ERRCODE='23505', CONSTRAINT='tax_segment_scope_conflict';
            END $$;
            CREATE TRIGGER payroll_tax_whole_scope BEFORE INSERT ON payroll_payrollstatutoryposting
                FOR EACH ROW WHEN (NEW.kind='TAX') EXECUTE FUNCTION payroll_tax_scope_guard();
            CREATE TRIGGER payroll_tax_segment_scope BEFORE INSERT ON payroll_payrolltaxsegmentposting
                FOR EACH ROW EXECUTE FUNCTION payroll_tax_scope_guard();
            CREATE TRIGGER payroll_tax_segment_fixed BEFORE UPDATE OR DELETE ON payroll_payrolltaxsegmentposting
                FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite();

            CREATE FUNCTION payroll_verify_tax_segment() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE valid_rows boolean;
            BEGIN
                IF jsonb_typeof(NEW.expected_entities) <> 'array' THEN
                    RAISE EXCEPTION 'invalid tax group' USING ERRCODE='23514';
                END IF;
                IF NEW.fee_month NOT IN (NEW.salary_month, (NEW.salary_month + interval '1 month')::date)
                    OR NEW.basis_digest !~ '^[a-f0-9]{64}$' OR jsonb_array_length(NEW.expected_entities)<2
                    OR NOT NEW.expected_entities @> jsonb_build_array(NEW.entity_id)
                    OR (SELECT count(DISTINCT x) FROM jsonb_array_elements(NEW.expected_entities) x
                        WHERE jsonb_typeof(x)='number' AND x::text ~ '^[1-9][0-9]*$') <> jsonb_array_length(NEW.expected_entities)
                    OR NOT EXISTS (SELECT FROM payroll_payrollstatutorybatch b JOIN payroll_payrollstatutorycandidate h ON h.batch_id=b.id
                        WHERE b.id=NEW.batch_id AND b.status='REVIEW' AND b.entity_id=NEW.entity_id
                            AND b.salary_month=NEW.salary_month AND b.fee_month=NEW.fee_month
                            AND h.person_id=NEW.person_id AND h.taxable_wage=NEW.segment_wage)
                THEN RAISE EXCEPTION 'unverified tax segment' USING ERRCODE='23514'; END IF;
                SELECT count(*)>0 AND count(*)=count(DISTINCT f.id) AND count(*)=count(r.reported_tax)
                    AND (count(*)=1 OR bool_and(r.merge_approved)) AND sum(r.reported_tax)=NEW.personal
                    AND bool_and(f.claimed AND f.issue='' AND r.issue='' AND CASE f.template
                        WHEN 'TAX_B2' THEN NEW.tax_type='非连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.segment_wage
                        WHEN 'TAX_B3' THEN NEW.tax_type='连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.segment_wage
                        WHEN 'TAX_B1' THEN NEW.tax_type='工资薪金' ELSE f.template='TAX_A' END)
                INTO valid_rows FROM payroll_payrollstatutoryfile f
                JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                WHERE f.batch_id=NEW.batch_id AND r.person_id=NEW.person_id AND f.template IN ('TAX_A','TAX_B1','TAX_B2','TAX_B3');
                IF valid_rows IS NOT TRUE THEN RAISE EXCEPTION 'unverified tax source rows' USING ERRCODE='23514'; END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER payroll_tax_verify_segment BEFORE INSERT ON payroll_payrolltaxsegmentposting
                FOR EACH ROW EXECUTE FUNCTION payroll_verify_tax_segment();
            """,
            """
            DROP TRIGGER payroll_tax_verify_segment ON payroll_payrolltaxsegmentposting;
            DROP FUNCTION payroll_verify_tax_segment();
            DROP TRIGGER payroll_tax_segment_fixed ON payroll_payrolltaxsegmentposting;
            DROP TRIGGER payroll_tax_segment_scope ON payroll_payrolltaxsegmentposting;
            DROP TRIGGER payroll_tax_whole_scope ON payroll_payrollstatutoryposting;
            DROP FUNCTION payroll_tax_scope_guard();
            """,
        ),
    ]
