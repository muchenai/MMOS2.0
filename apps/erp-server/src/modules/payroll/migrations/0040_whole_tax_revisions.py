"""在原整月唯一占用上追加税单证据，历史批次不从当前身份、税类回填。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0039_tax_class_segments")]
    operations = [
        migrations.AddField(
            model_name="payrollstatutorybatch",
            name="corrects_version",
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.CreateModel(
            name="PayrollWholeTaxRevision",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("salary_version", models.PositiveIntegerField()),
                ("tax_type", models.CharField(max_length=16)),
                ("document_digest", models.CharField(max_length=64)),
                ("basis_digest", models.CharField(max_length=64)),
                ("personal", models.DecimalField(max_digits=22, decimal_places=2)),
                ("reported_wage", models.DecimalField(max_digits=14, decimal_places=2, null=True)),
                (
                    "posting",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="tax_revisions",
                        to="payroll.payrollstatutoryposting",
                    ),
                ),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="whole_tax_revisions",
                        to="payroll.payrollstatutorybatch",
                    ),
                ),
                (
                    "reopen_action",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="+",
                        null=True,
                        to="payroll.payrollcloseaction",
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "permissions": [("correct_statutory_tax", "按反锁工资版本更正确认整月税单")],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("posting", "salary_version"), name="whole_tax_post_version"
                    ),
                    models.UniqueConstraint(
                        fields=("posting", "batch"), name="whole_tax_post_batch"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            salary_version__gte=1,
                            tax_type__in=("工资薪金", "连续劳务", "非连续劳务"),
                        ),
                        name="whole_tax_valid_version_class",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            """
            CREATE TRIGGER payroll_whole_tax_fixed BEFORE UPDATE OR DELETE ON payroll_payrollwholetaxrevision
                FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite();
            CREATE FUNCTION payroll_verify_whole_tax() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE p payroll_payrollstatutoryposting%ROWTYPE; b payroll_payrollstatutorybatch%ROWTYPE;
                    previous_batch bigint; previous_ref text; valid_rows boolean; latest_version integer;
            BEGIN
                SELECT * INTO STRICT p FROM payroll_payrollstatutoryposting WHERE id=NEW.posting_id FOR UPDATE;
                SELECT * INTO STRICT b FROM payroll_payrollstatutorybatch WHERE id=NEW.batch_id;
                SELECT COALESCE(max(version), 0) INTO latest_version FROM payroll_payrollcloseversion WHERE month=b.salary_month;
                IF p.kind <> 'TAX' OR b.status <> 'REVIEW' OR (p.salary_month,p.fee_month) <> (b.salary_month,b.fee_month)
                    OR b.fee_month NOT IN (b.salary_month,(b.salary_month + interval '1 month')::date)
                    OR NEW.document_digest !~ '^[a-f0-9]{64}$' OR NEW.basis_digest !~ '^[a-f0-9]{64}$'
                    OR NOT EXISTS (SELECT FROM payroll_person_identity i WHERE i.person_id=p.person_id AND i.id_number_digest=NEW.document_digest)
                    OR NEW.salary_version <> latest_version+1
                THEN RAISE EXCEPTION 'invalid whole tax basis' USING ERRCODE='23514'; END IF;
                IF p.batch_id=b.id THEN
                    IF NEW.reopen_action_id IS NOT NULL OR b.corrects_version IS NOT NULL OR p.personal<>NEW.personal
                    THEN RAISE EXCEPTION 'invalid original tax receipt' USING ERRCODE='23514'; END IF;
                ELSE
                    SELECT COALESCE((SELECT batch_id FROM payroll_payrollwholetaxrevision WHERE posting_id=p.id
                        ORDER BY salary_version DESC LIMIT 1), p.batch_id) INTO previous_batch;
                    SELECT id::text||'@'||version::text||':'||to_char(fee_month,'YYYY-MM') INTO previous_ref
                        FROM payroll_payrollstatutorybatch WHERE id=previous_batch AND status='CONFIRMED' AND entity_id=b.entity_id;
                    IF latest_version IS DISTINCT FROM b.corrects_version OR previous_ref IS NULL OR NOT EXISTS (
                        SELECT FROM payroll_payrollstatutoryfile f JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                        WHERE f.batch_id=previous_batch AND f.claimed AND f.issue='' AND r.person_id=p.person_id
                            AND f.template IN ('TAX_A','TAX_B1','TAX_B2','TAX_B3') AND r.issue='' AND r.reported_tax IS NOT NULL)
                    OR NOT EXISTS (
                        SELECT FROM payroll_payrollcloseaction a JOIN payroll_payrollcloseversion c ON c.id=a.reference AND c.draft_id=a.draft_id
                        JOIN payroll_monthlypayrolldraft d ON d.id=c.draft_id JOIN payroll_payrollcloserow r ON r.close_id=c.id
                        WHERE a.id=NEW.reopen_action_id AND a.action='REOPEN' AND a.evidence_ref<>'' AND d.state<>'LOCKED'
                            AND c.month=b.salary_month AND c.version=b.corrects_version AND r.person_id=p.person_id
                            AND r.snapshot#>>'{source_refs,tax}'=previous_ref)
                    THEN RAISE EXCEPTION 'invalid reopened tax version' USING ERRCODE='23514'; END IF;
                END IF;
                SELECT count(*)>0 AND count(*)=count(DISTINCT f.id) AND count(*)=count(r.reported_tax)
                    AND sum(r.reported_tax)=NEW.personal AND (count(*)=1 OR bool_and(r.merge_approved))
                    AND (bool_or(f.template IN ('TAX_B2','TAX_B3')) = (NEW.reported_wage IS NOT NULL))
                    AND bool_and(f.claimed AND f.issue='' AND r.issue='' AND CASE f.template
                        WHEN 'TAX_B1' THEN NEW.tax_type='工资薪金'
                        WHEN 'TAX_B2' THEN NEW.tax_type='非连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.reported_wage
                        WHEN 'TAX_B3' THEN NEW.tax_type='连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.reported_wage
                        ELSE f.template='TAX_A' END)
                INTO valid_rows FROM payroll_payrollstatutoryfile f JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                WHERE f.batch_id=b.id AND r.person_id=p.person_id AND f.template LIKE 'TAX%';
                IF valid_rows IS NOT TRUE OR NOT EXISTS (SELECT FROM payroll_payrollstatutorycandidate h
                    WHERE h.batch_id=b.id AND h.person_id=p.person_id AND (NEW.reported_wage IS NULL OR h.taxable_wage=NEW.reported_wage))
                THEN RAISE EXCEPTION 'unverified whole tax source rows' USING ERRCODE='23514'; END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER payroll_whole_tax_validate BEFORE INSERT ON payroll_payrollwholetaxrevision
                FOR EACH ROW EXECUTE FUNCTION payroll_verify_whole_tax();
            """,
            """
            DO $$ BEGIN IF EXISTS (SELECT FROM payroll_payrollwholetaxrevision)
                OR EXISTS (SELECT FROM payroll_payrollstatutorybatch WHERE corrects_version IS NOT NULL) THEN
                RAISE EXCEPTION 'whole tax evidence prevents downgrade'; END IF; END $$;
            DROP TRIGGER payroll_whole_tax_validate ON payroll_payrollwholetaxrevision;
            DROP FUNCTION payroll_verify_whole_tax();
            DROP TRIGGER payroll_whole_tax_fixed ON payroll_payrollwholetaxrevision;
            """,
        ),
    ]
