from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("payroll", "0033_closing_sources_and_notices")]
    operations = [
        migrations.RunSQL(
            sql="""
        CREATE TRIGGER salary_native_source_append_only BEFORE UPDATE OR DELETE ON payroll_payrollnativeinputs
        FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite();
        CREATE TRIGGER salary_late_company_append_only BEFORE UPDATE OR DELETE ON payroll_payrollcompanybornesocial
        FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite();
        CREATE TRIGGER salary_completion_audit_append_only BEFORE UPDATE OR DELETE ON payroll_sensitive_audit_log
        FOR EACH ROW WHEN (OLD.action LIKE 'funding.%' OR OLD.action LIKE 'COMMISSION_%' OR OLD.action LIKE 'salary_close.%' OR OLD.action LIKE 'payslip%' OR OLD.action LIKE 'coverage.%') EXECUTE FUNCTION payroll_deny_stat_rewrite();
        """,
            reverse_sql="""
        DROP TRIGGER salary_completion_audit_append_only ON payroll_sensitive_audit_log;
        DROP TRIGGER salary_late_company_append_only ON payroll_payrollcompanybornesocial;
        DROP TRIGGER salary_native_source_append_only ON payroll_payrollnativeinputs;
        """,
        )
    ]
