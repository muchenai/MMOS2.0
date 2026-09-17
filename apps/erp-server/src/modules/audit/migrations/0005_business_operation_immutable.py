from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0004_project_v1")]
    operations = [
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION audit_reject_business_mutation() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    RAISE EXCEPTION 'Business operations are immutable';
                END; $$;
                CREATE TRIGGER audit_business_immutable
                BEFORE UPDATE OR DELETE ON audit_businessoperation
                FOR EACH ROW EXECUTE FUNCTION audit_reject_business_mutation();
            """,
            reverse_sql="""
                DROP TRIGGER audit_business_immutable ON audit_businessoperation;
                DROP FUNCTION audit_reject_business_mutation();
            """,
        )
    ]
