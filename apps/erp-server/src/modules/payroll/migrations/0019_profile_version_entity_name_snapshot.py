from django.db import migrations, models


def backfill_entity_name_snapshots(apps, schema_editor):
    db = schema_editor.connection.alias
    PayrollProfileVersion = apps.get_model("payroll", "PayrollProfileVersion")
    for ver in (
        PayrollProfileVersion.objects.using(db)
        .filter(payroll_entity_name_snapshot="")
        .select_related("payroll_entity")
    ):
        ver.payroll_entity_name_snapshot = ver.payroll_entity.name
        ver.save(update_fields=["payroll_entity_name_snapshot"])


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0018_seed_payroll_entities"),
    ]

    operations = [
        migrations.AddField(
            model_name="payrollprofileversion",
            name="payroll_entity_name_snapshot",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.RunPython(backfill_entity_name_snapshots, migrations.RunPython.noop),
    ]
