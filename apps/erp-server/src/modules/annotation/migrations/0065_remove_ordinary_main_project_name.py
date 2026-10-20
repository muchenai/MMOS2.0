from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("annotation", "0064_pmo_initiation_permission")]

    operations = [
        # Remove only the ordinary application's mutable business field. Child
        # inheritance and immutable submission/audit evidence must remain intact.
        # Reversal cannot reconstruct a deliberately removed free-text value.
        migrations.RunSQL(
            sql="""
                UPDATE project_initiation_request
                SET snapshot = snapshot - 'main_project_name'
                WHERE project_type = 'ORDINARY'
                  AND snapshot ? 'main_project_name'
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
