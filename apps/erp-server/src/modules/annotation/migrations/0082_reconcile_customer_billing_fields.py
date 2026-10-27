"""Reconcile customer billing columns that an uncommitted local migration already created.

The database carries an ``0081_customer_billing_fields`` row that this repository never
contained: a previous local worktree applied its own migration, then the checkout was
replaced.  Those columns hold real business data (contact name, invoice project name and
tax classification code) and must be kept, while the phantom row has to go so the applied
graph matches the committed files again.

Every step is conditional, so this migration is safe both on a database that already has
the columns and on a clean one.  No business row is rewritten.
"""

from django.db import migrations, models

PHANTOM = "0081_customer_billing_fields"

# column name -> DDL used when the column has to be created from scratch
COLUMNS = {
    "contact_name": "varchar(100) NOT NULL DEFAULT ''",
    "invoice_project_name": "varchar(200) NOT NULL DEFAULT ''",
    "tax_classification_code": "varchar(64) NOT NULL DEFAULT ''",
    "version": "integer NOT NULL DEFAULT 1",
}


def add_missing_columns(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'customer'"
        )
        present = {row[0] for row in cursor.fetchall()}
        for name, ddl in COLUMNS.items():
            if name in present:
                continue
            cursor.execute(f"ALTER TABLE customer ADD COLUMN {name} {ddl}")


def drop_phantom_record(apps, schema_editor):
    # Only the bookkeeping row is removed; no business data is touched.
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM django_migrations WHERE app = %s AND name = %s",
            ["annotation", PHANTOM],
        )


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0081_customer_name_unique"),
    ]

    operations = [
        migrations.RunPython(add_missing_columns, migrations.RunPython.noop),
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AddField(
                    model_name="customer",
                    name="contact_name",
                    field=models.CharField(max_length=100, blank=True, default=""),
                ),
                migrations.AddField(
                    model_name="customer",
                    name="invoice_project_name",
                    field=models.CharField(max_length=200, blank=True, default=""),
                ),
                migrations.AddField(
                    model_name="customer",
                    name="tax_classification_code",
                    field=models.CharField(max_length=64, blank=True, default=""),
                ),
                migrations.AddField(
                    model_name="customer",
                    name="version",
                    field=models.PositiveIntegerField(default=1),
                ),
            ],
        ),
        migrations.RunPython(drop_phantom_record, migrations.RunPython.noop),
    ]
