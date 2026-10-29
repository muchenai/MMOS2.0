from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0084_invoice_file_and_tax")]

    operations = [
        migrations.AlterField(
            model_name="settlementreceivable",
            name="due_date",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="settlementinvoice",
            name="is_tax_inclusive",
            field=models.BooleanField(blank=True, null=True),
        ),
    ]
