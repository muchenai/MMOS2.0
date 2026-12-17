"""为同一主体多税类追加复合键，0036 的原件、指纹与金额保持原值。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0038_arrears_import")]
    operations = [
        migrations.AddField(
            model_name="payrolltaxsegmentposting",
            name="expected_parts",
            field=models.JSONField(null=True),
        ),
        migrations.RemoveConstraint(
            model_name="payrolltaxsegmentposting", name="tax_segment_salary_person_owner"
        ),
        migrations.RemoveConstraint(
            model_name="payrolltaxsegmentposting", name="tax_segment_fee_person_owner"
        ),
        migrations.AddConstraint(
            model_name="payrolltaxsegmentposting",
            constraint=models.UniqueConstraint(
                fields=("person", "salary_month", "entity"),
                condition=models.Q(expected_parts__isnull=True),
                name="tax_segment_whole_owner_salary",
            ),
        ),
        migrations.AddConstraint(
            model_name="payrolltaxsegmentposting",
            constraint=models.UniqueConstraint(
                fields=("person", "fee_month", "entity"),
                condition=models.Q(expected_parts__isnull=True),
                name="tax_segment_whole_owner_fee",
            ),
        ),
        migrations.AddConstraint(
            model_name="payrolltaxsegmentposting",
            constraint=models.UniqueConstraint(
                fields=("person", "salary_month", "entity", "tax_type"),
                name="tax_segment_salary_class",
            ),
        ),
        migrations.AddConstraint(
            model_name="payrolltaxsegmentposting",
            constraint=models.UniqueConstraint(
                fields=("person", "fee_month", "entity", "tax_type"), name="tax_segment_fee_class"
            ),
        ),
        migrations.RunSQL(
            """
            -- 原校验仍用于每主体一税类的老路径；新路径同样先经 0036 的跨表人员锁和月份互斥。
            DROP TRIGGER payroll_tax_verify_segment ON payroll_payrolltaxsegmentposting;
            CREATE TRIGGER payroll_tax_verify_segment BEFORE INSERT ON payroll_payrolltaxsegmentposting
                FOR EACH ROW WHEN (NEW.expected_parts IS NULL) EXECUTE FUNCTION payroll_verify_tax_segment();
            CREATE FUNCTION payroll_verify_tax_class() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE valid_rows boolean; members jsonb; n integer; n_pairs integer;
            BEGIN
                IF EXISTS (SELECT FROM payroll_payrolltaxsegmentposting s WHERE s.person_id=NEW.person_id
                    AND (s.salary_month=NEW.salary_month OR s.fee_month=NEW.fee_month) AND s.expected_parts IS DISTINCT FROM NEW.expected_parts)
                THEN RAISE EXCEPTION 'conflicting tax classes' USING ERRCODE='23505', CONSTRAINT='tax_segment_scope_conflict'; END IF;
                IF NEW.expected_parts IS NULL THEN RETURN NEW; END IF;
                IF jsonb_typeof(NEW.expected_parts) <> 'array' OR jsonb_typeof(NEW.expected_entities) <> 'array'
                THEN RAISE EXCEPTION 'invalid tax classes' USING ERRCODE='23514'; END IF;
                IF EXISTS(SELECT FROM jsonb_array_elements(NEW.expected_parts) p WHERE jsonb_typeof(p)<>'array')
                THEN RAISE EXCEPTION 'invalid tax class key' USING ERRCODE='23514'; END IF;
                SELECT jsonb_agg(DISTINCT (p->0) ORDER BY (p->0)), count(*), count(DISTINCT p) INTO members, n, n_pairs
                    FROM jsonb_array_elements(NEW.expected_parts) p WHERE jsonb_array_length(p)=2 AND jsonb_typeof(p->0)='number'
                    AND (p->>0) ~ '^[1-9][0-9]*$' AND p->>1 IN ('工资薪金','连续劳务','非连续劳务');
                IF n<>jsonb_array_length(NEW.expected_parts) OR n<>n_pairs OR n<=jsonb_array_length(NEW.expected_entities)
                    OR members IS DISTINCT FROM NEW.expected_entities
                    OR NOT EXISTS (SELECT FROM jsonb_array_elements(NEW.expected_parts) p WHERE p=jsonb_build_array(NEW.entity_id, NEW.tax_type))
                    OR NEW.fee_month NOT IN (NEW.salary_month,(NEW.salary_month+interval '1 month')::date) OR NEW.basis_digest !~ '^[a-f0-9]{64}$'
                    OR NOT EXISTS (SELECT FROM payroll_payrollstatutorybatch b JOIN payroll_payrollstatutorycandidate h ON h.batch_id=b.id
                        WHERE b.id=NEW.batch_id AND b.status='REVIEW' AND b.entity_id=NEW.entity_id AND b.salary_month=NEW.salary_month
                        AND b.fee_month=NEW.fee_month AND h.person_id=NEW.person_id AND h.taxable_wage=NEW.segment_wage)
                THEN RAISE EXCEPTION 'unverified tax class scope' USING ERRCODE='23514'; END IF;
                SELECT count(*)>0 AND count(*)=count(DISTINCT f.id) AND count(*)=count(r.reported_tax)
                    AND (count(*)=1 OR bool_and(r.merge_approved)) AND sum(r.reported_tax)=NEW.personal
                    AND bool_and(f.claimed AND f.issue='' AND r.issue='' AND CASE f.template
                        WHEN 'TAX_B2' THEN NEW.tax_type='非连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.segment_wage
                        WHEN 'TAX_B3' THEN NEW.tax_type='连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.segment_wage
                        WHEN 'TAX_B1' THEN NEW.tax_type='工资薪金' ELSE f.template='TAX_A' END)
                INTO valid_rows FROM payroll_payrollstatutoryfile f JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                WHERE f.batch_id=NEW.batch_id AND r.person_id=NEW.person_id AND f.template IN ('TAX_A','TAX_B1','TAX_B2','TAX_B3');
                IF valid_rows IS NOT TRUE THEN RAISE EXCEPTION 'unverified tax class source' USING ERRCODE='23514'; END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER payroll_tax_segment_typing BEFORE INSERT ON payroll_payrolltaxsegmentposting FOR EACH ROW EXECUTE FUNCTION payroll_verify_tax_class();
            """,
            """
            -- 旧版无法表示同主体的两类税；有新版事实时拒绝降级而不是丢失其范围声明。
            DO $$ BEGIN IF EXISTS (SELECT FROM payroll_payrolltaxsegmentposting WHERE expected_parts IS NOT NULL)
                THEN RAISE EXCEPTION 'tax class facts prevent downgrade'; END IF; END $$;
            DROP TRIGGER payroll_tax_segment_typing ON payroll_payrolltaxsegmentposting;
            DROP FUNCTION payroll_verify_tax_class();
            DROP TRIGGER payroll_tax_verify_segment ON payroll_payrolltaxsegmentposting;
            CREATE TRIGGER payroll_tax_verify_segment BEFORE INSERT ON payroll_payrolltaxsegmentposting FOR EACH ROW EXECUTE FUNCTION payroll_verify_tax_segment();
            """,
        ),
    ]
