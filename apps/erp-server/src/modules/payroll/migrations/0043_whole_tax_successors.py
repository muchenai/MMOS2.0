"""整月税单后继链与原件明细谱系：支持多张原件按单替代、首锁前及反锁后连续追加。"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0042_commission_completion")]
    operations = [
        migrations.AddField(
            model_name="payrollstatutorybatch",
            name="correction_draft_revision",
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="payrollwholetaxrevision",
            name="previous_batch",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="payroll.payrollstatutorybatch",
            ),
        ),
        migrations.AddField(
            model_name="payrollwholetaxrevision",
            name="lineage",
            field=models.JSONField(null=True),
        ),
        migrations.RemoveConstraint(
            model_name="payrollwholetaxrevision",
            name="whole_tax_post_version",
        ),
        migrations.AddConstraint(
            model_name="payrollwholetaxrevision",
            constraint=models.UniqueConstraint(
                condition=models.Q(("previous_batch__isnull", True)),
                fields=("posting",),
                name="whole_tax_single_initial",
            ),
        ),
        migrations.AddConstraint(
            model_name="payrollwholetaxrevision",
            constraint=models.UniqueConstraint(
                condition=models.Q(("previous_batch__isnull", False)),
                fields=("posting", "previous_batch"),
                name="whole_tax_single_successor",
            ),
        ),
        migrations.RunSQL(
            """
            CREATE OR REPLACE FUNCTION payroll_verify_whole_tax() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE p payroll_payrollstatutoryposting%ROWTYPE; b payroll_payrollstatutorybatch%ROWTYPE;
                    prev_rev payroll_payrollwholetaxrevision%ROWTYPE; expected_prev_batch bigint;
                    at_close_batch bigint; close_ref text; latest_version integer;
                    prior_ids bigint[]; key_ids bigint[]; active_ids bigint[];
                    batch_ids bigint[]; replaced_ids bigint[]; valid_rows boolean; batch_merged boolean;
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
                SELECT COALESCE(array_agg(r.id ORDER BY r.id), ARRAY[]::bigint[]),
                       (count(*)=1 OR COALESCE(bool_and(r.merge_approved), false))
                INTO batch_ids, batch_merged
                FROM payroll_payrollstatutoryfile f JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                WHERE f.batch_id=b.id AND r.person_id=p.person_id AND f.template LIKE 'TAX%';
                IF cardinality(batch_ids)=0 OR batch_merged IS NOT TRUE THEN
                    RAISE EXCEPTION 'unverified whole tax batch rows' USING ERRCODE='23514';
                END IF;
                IF p.batch_id=b.id THEN
                    IF NEW.reopen_action_id IS NOT NULL OR NEW.previous_batch_id IS NOT NULL
                        OR b.corrects_version IS NOT NULL OR b.correction_draft_revision IS NOT NULL
                        OR p.personal<>NEW.personal
                    THEN RAISE EXCEPTION 'invalid original tax receipt' USING ERRCODE='23514'; END IF;
                    IF NEW.lineage IS NOT NULL THEN
                        IF jsonb_typeof(NEW.lineage) <> 'object' OR EXISTS (
                            SELECT FROM jsonb_each_text(NEW.lineage) t(k, val)
                            WHERE k !~ '^[1-9][0-9]*$' OR val <> k)
                        THEN RAISE EXCEPTION 'invalid initial whole tax lineage' USING ERRCODE='23514'; END IF;
                        SELECT COALESCE(array_agg(val::bigint ORDER BY val::bigint), ARRAY[]::bigint[])
                        INTO active_ids FROM jsonb_each_text(NEW.lineage) t(k, val);
                        IF active_ids <> batch_ids THEN
                            RAISE EXCEPTION 'initial whole tax lineage mismatch' USING ERRCODE='23514';
                        END IF;
                    ELSE
                        active_ids := batch_ids;
                    END IF;
                ELSE
                    SELECT * INTO prev_rev FROM payroll_payrollwholetaxrevision
                        WHERE posting_id=p.id ORDER BY id DESC LIMIT 1;
                    expected_prev_batch := COALESCE(prev_rev.batch_id, p.batch_id);
                    IF NEW.previous_batch_id IS DISTINCT FROM expected_prev_batch OR NEW.previous_batch_id IS NULL
                        OR b.corrects_version IS DISTINCT FROM latest_version OR b.correction_draft_revision IS NULL
                        OR NOT EXISTS (
                            SELECT FROM payroll_payrollstatutorybatch pb
                            WHERE pb.id=expected_prev_batch AND pb.status='CONFIRMED' AND pb.entity_id=b.entity_id
                                AND (pb.salary_month, pb.fee_month)=(b.salary_month, b.fee_month))
                    THEN RAISE EXCEPTION 'invalid whole tax successor chain' USING ERRCODE='23514'; END IF;
                    IF b.corrects_version = 0 THEN
                        IF NEW.reopen_action_id IS NOT NULL OR prev_rev.id IS NULL OR NOT EXISTS (
                            SELECT FROM payroll_monthlypayrolldraft d JOIN payroll_attendance_cycle cyc ON cyc.id=d.cycle_id
                            WHERE cyc.month=b.salary_month AND cyc.status='SEALED' AND cyc.sealed_at IS NOT NULL
                                AND d.state<>'LOCKED' AND d.revision=b.correction_draft_revision)
                        THEN RAISE EXCEPTION 'invalid pre-lock tax correction' USING ERRCODE='23514'; END IF;
                    ELSE
                        SELECT COALESCE((SELECT batch_id FROM payroll_payrollwholetaxrevision
                            WHERE posting_id=p.id AND salary_version<=b.corrects_version ORDER BY id DESC LIMIT 1), p.batch_id)
                        INTO at_close_batch;
                        SELECT id::text||'@'||version::text||':'||to_char(fee_month,'YYYY-MM') INTO close_ref
                            FROM payroll_payrollstatutorybatch WHERE id=at_close_batch AND status='CONFIRMED' AND entity_id=b.entity_id;
                        IF NEW.reopen_action_id IS NULL OR NOT EXISTS (
                            SELECT FROM payroll_payrollcloseaction a JOIN payroll_payrollcloseversion c ON c.id=a.reference AND c.draft_id=a.draft_id
                            JOIN payroll_monthlypayrolldraft d ON d.id=c.draft_id
                            WHERE a.id=NEW.reopen_action_id AND a.action='REOPEN' AND a.evidence_ref<>'' AND d.state<>'LOCKED'
                                AND d.revision=b.correction_draft_revision AND c.month=b.salary_month AND c.version=b.corrects_version
                                AND (
                                    (close_ref IS NOT NULL AND EXISTS (
                                        SELECT FROM payroll_payrollcloserow cr
                                        WHERE cr.close_id=c.id AND cr.person_id=p.person_id
                                            AND cr.snapshot#>>'{source_refs,tax}'=close_ref))
                                    OR EXISTS (
                                        SELECT FROM payroll_payrollwholetaxrevision ir
                                        WHERE ir.posting_id=p.id AND ir.previous_batch_id IS NULL AND ir.salary_version=latest_version+1)
                                ))
                        THEN RAISE EXCEPTION 'invalid reopened tax version' USING ERRCODE='23514'; END IF;
                    END IF;
                    IF prev_rev.id IS NOT NULL AND prev_rev.lineage IS NOT NULL THEN
                        SELECT COALESCE(array_agg(val::bigint ORDER BY val::bigint), ARRAY[]::bigint[])
                        INTO prior_ids FROM jsonb_each_text(prev_rev.lineage) t(k, val);
                    ELSE
                        SELECT COALESCE(array_agg(r.id ORDER BY r.id), ARRAY[]::bigint[])
                        INTO prior_ids
                        FROM payroll_payrollstatutoryfile f JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                        WHERE f.batch_id=expected_prev_batch AND f.claimed AND f.issue='' AND r.person_id=p.person_id
                            AND f.template IN ('TAX_A','TAX_B1','TAX_B2','TAX_B3') AND r.issue='' AND r.reported_tax IS NOT NULL;
                    END IF;
                    IF cardinality(prior_ids)=0 OR NEW.lineage IS NULL OR jsonb_typeof(NEW.lineage) <> 'object'
                        OR EXISTS (
                            SELECT FROM jsonb_each_text(NEW.lineage) t(k, val)
                            WHERE k !~ '^[1-9][0-9]*$' OR val !~ '^[1-9][0-9]*$')
                    THEN RAISE EXCEPTION 'invalid whole tax lineage' USING ERRCODE='23514'; END IF;
                    SELECT COALESCE(array_agg(k::bigint ORDER BY k::bigint), ARRAY[]::bigint[]),
                           COALESCE(array_agg(val::bigint ORDER BY val::bigint), ARRAY[]::bigint[]),
                           COALESCE(array_agg(val::bigint ORDER BY val::bigint) FILTER (WHERE val::bigint <> k::bigint), ARRAY[]::bigint[])
                    INTO key_ids, active_ids, replaced_ids
                    FROM jsonb_each_text(NEW.lineage) t(k, val);
                    IF key_ids <> prior_ids OR replaced_ids <> batch_ids
                        OR cardinality(active_ids) <> (SELECT count(DISTINCT x) FROM unnest(active_ids) x)
                    THEN RAISE EXCEPTION 'whole tax lineage does not cover prior and replacement rows' USING ERRCODE='23514'; END IF;
                END IF;
                SELECT count(*)=cardinality(active_ids) AND count(*)=count(DISTINCT f.id)
                    AND count(*)=count(DISTINCT f.fingerprint) AND count(*)=count(r.reported_tax)
                    AND sum(r.reported_tax)=NEW.personal
                    AND (bool_or(f.template IN ('TAX_B2','TAX_B3')) = (NEW.reported_wage IS NOT NULL))
                    AND bool_and(r.person_id=p.person_id AND f.claimed AND f.issue='' AND r.issue='' AND CASE f.template
                        WHEN 'TAX_B1' THEN NEW.tax_type='工资薪金'
                        WHEN 'TAX_B2' THEN NEW.tax_type='非连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.reported_wage
                        WHEN 'TAX_B3' THEN NEW.tax_type='连续劳务' AND r.reported_wage IS NOT DISTINCT FROM NEW.reported_wage
                        ELSE f.template='TAX_A' END)
                INTO valid_rows
                FROM payroll_payrollstatutoryfile f JOIN payroll_payrollstatutoryrow r ON r.file_id=f.id
                WHERE r.id = ANY(active_ids) AND f.template LIKE 'TAX%';
                IF valid_rows IS NOT TRUE OR NOT EXISTS (SELECT FROM payroll_payrollstatutorycandidate h
                    WHERE h.batch_id=b.id AND h.person_id=p.person_id AND (NEW.reported_wage IS NULL OR h.taxable_wage=NEW.reported_wage))
                THEN RAISE EXCEPTION 'unverified whole tax source rows' USING ERRCODE='23514'; END IF;
                RETURN NEW;
            END $$;
            """,
            """
            DO $$ BEGIN IF EXISTS (SELECT FROM payroll_payrollwholetaxrevision WHERE previous_batch_id IS NOT NULL OR lineage IS NOT NULL)
                OR EXISTS (SELECT FROM payroll_payrollstatutorybatch WHERE corrects_version = 0 OR correction_draft_revision IS NOT NULL) THEN
                RAISE EXCEPTION 'whole tax successor lineage prevents downgrade'; END IF; END $$;
            CREATE OR REPLACE FUNCTION payroll_verify_whole_tax() RETURNS trigger LANGUAGE plpgsql AS $$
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
            """,
        ),
    ]
