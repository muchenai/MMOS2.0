from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("annotation", "0013_project_trial_results")]

    operations = [
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION project_trial_result_revision_reject_mutation() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    RAISE EXCEPTION 'Trial result revisions are immutable';
                END; $$;
                CREATE TRIGGER project_trial_result_revision_immutable
                BEFORE UPDATE OR DELETE ON project_trial_result_revision
                FOR EACH ROW EXECUTE FUNCTION project_trial_result_revision_reject_mutation();
            """,
            reverse_sql="""
                DROP TRIGGER project_trial_result_revision_immutable
                ON project_trial_result_revision;
                DROP FUNCTION project_trial_result_revision_reject_mutation();
            """,
        )
    ]
