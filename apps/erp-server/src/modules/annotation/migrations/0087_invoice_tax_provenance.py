from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0086_invoice_original_details")]

    operations = [
        migrations.AddField(
            model_name="settlementinvoice",
            name="is_tax_inclusive_verified",
            field=models.BooleanField(default=False),
        ),
    ]
