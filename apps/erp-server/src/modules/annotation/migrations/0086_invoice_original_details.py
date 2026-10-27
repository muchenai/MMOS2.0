from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0085_invoice_unknown_terms")]

    operations = [
        migrations.AddField(
            model_name="settlementinvoice",
            name="invoice_serial_number",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="settlementinvoice",
            name="quantity",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True),
        ),
        migrations.AddField(
            model_name="settlementinvoice",
            name="unit_price",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True),
        ),
        migrations.AddField(
            model_name="settlementinvoice",
            name="unit_price_source",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="invoiceallocation",
            name="customer_full_name",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
        migrations.AddField(
            model_name="invoiceallocation",
            name="taxpayer_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="invoiceallocation",
            name="invoice_project_name",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
        migrations.AddField(
            model_name="invoiceallocation",
            name="tax_classification_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
