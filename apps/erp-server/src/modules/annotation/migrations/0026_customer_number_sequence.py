from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0025_external_provider_namespace"),
    ]

    operations = [
        migrations.CreateModel(
            name="CustomerNumberSequence",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("code_value", models.PositiveBigIntegerField(default=0)),
                ("prefix_value", models.PositiveBigIntegerField(default=0)),
            ],
            options={
                "db_table": "customer_number_sequence",
            },
        ),
    ]
