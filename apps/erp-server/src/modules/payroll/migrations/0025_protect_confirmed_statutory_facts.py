"""已确认的代扣、来源和审计回执不可原位改写；未来更正须新增可追溯事实。"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("payroll", "0024_statutory_batches")]
    operations = [
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION payroll_deny_stat_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'confirmed statutory evidence is immutable'; END; $$;
                CREATE TRIGGER payroll_stat_post_no_rewrite BEFORE UPDATE OR DELETE ON payroll_payrollstatutoryposting
                    FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite();
                CREATE TRIGGER payroll_stat_op_no_rewrite BEFORE UPDATE OR DELETE ON payroll_payrollstatutoryrequest
                    FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite();
                CREATE TRIGGER payroll_stat_batch_no_rewrite BEFORE UPDATE OR DELETE ON payroll_payrollstatutorybatch
                    FOR EACH ROW WHEN (OLD.status = 'CONFIRMED') EXECUTE FUNCTION payroll_deny_stat_rewrite();
                CREATE FUNCTION payroll_stat_batch_child_guard() RETURNS trigger LANGUAGE plpgsql AS $$
                DECLARE targets bigint[];
                BEGIN
                    IF TG_OP = 'INSERT' THEN targets := ARRAY[NEW.batch_id];
                    ELSIF TG_OP = 'DELETE' THEN targets := ARRAY[OLD.batch_id];
                    ELSE targets := ARRAY[OLD.batch_id,NEW.batch_id]; END IF;
                    IF EXISTS(SELECT 1 FROM payroll_payrollstatutorybatch WHERE id=ANY(targets) AND status='CONFIRMED')
                    THEN RAISE EXCEPTION 'confirmed statutory evidence is immutable'; END IF;
                    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
                END; $$;
                CREATE TRIGGER payroll_stat_file_guard BEFORE INSERT OR UPDATE OR DELETE ON payroll_payrollstatutoryfile
                    FOR EACH ROW EXECUTE FUNCTION payroll_stat_batch_child_guard();
                CREATE TRIGGER payroll_stat_candidate_guard BEFORE INSERT OR UPDATE OR DELETE ON payroll_payrollstatutorycandidate
                    FOR EACH ROW EXECUTE FUNCTION payroll_stat_batch_child_guard();
                CREATE TRIGGER payroll_stat_post_insert_guard BEFORE INSERT ON payroll_payrollstatutoryposting
                    FOR EACH ROW EXECUTE FUNCTION payroll_stat_batch_child_guard();
                CREATE FUNCTION payroll_stat_source_row_guard() RETURNS trigger LANGUAGE plpgsql AS $$
                DECLARE targets bigint[];
                BEGIN
                    IF TG_OP = 'INSERT' THEN targets := ARRAY[NEW.file_id];
                    ELSIF TG_OP = 'DELETE' THEN targets := ARRAY[OLD.file_id];
                    ELSE targets := ARRAY[OLD.file_id,NEW.file_id]; END IF;
                    IF EXISTS(SELECT 1 FROM payroll_payrollstatutoryfile WHERE id=ANY(targets) AND claimed)
                    THEN RAISE EXCEPTION 'claimed statutory source row is immutable'; END IF;
                    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
                END; $$;
                CREATE TRIGGER payroll_stat_line_guard BEFORE INSERT OR UPDATE OR DELETE ON payroll_payrollstatutoryrow
                    FOR EACH ROW EXECUTE FUNCTION payroll_stat_source_row_guard();
            """,
            reverse_sql="""
                DROP TRIGGER payroll_stat_line_guard ON payroll_payrollstatutoryrow;
                DROP FUNCTION payroll_stat_source_row_guard();
                DROP TRIGGER payroll_stat_post_insert_guard ON payroll_payrollstatutoryposting;
                DROP TRIGGER payroll_stat_candidate_guard ON payroll_payrollstatutorycandidate;
                DROP TRIGGER payroll_stat_file_guard ON payroll_payrollstatutoryfile;
                DROP FUNCTION payroll_stat_batch_child_guard();
                DROP TRIGGER payroll_stat_batch_no_rewrite ON payroll_payrollstatutorybatch;
                DROP TRIGGER payroll_stat_op_no_rewrite ON payroll_payrollstatutoryrequest;
                DROP TRIGGER payroll_stat_post_no_rewrite ON payroll_payrollstatutoryposting;
                DROP FUNCTION payroll_deny_stat_rewrite();
            """,
        ),
    ]
