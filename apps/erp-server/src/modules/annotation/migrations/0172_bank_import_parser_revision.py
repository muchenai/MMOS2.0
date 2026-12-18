from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0171_bank_company_and_statement_checks")]

    operations = [
        migrations.AddField(
            model_name="bankimportbatch",
            name="parser_revision",
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AlterField(
            model_name="bankimportbatch",
            name="parser_revision",
            field=models.PositiveSmallIntegerField(default=2),
        ),
    ]
