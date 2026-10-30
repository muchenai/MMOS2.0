"""Discriminate source identities without rewriting or repairing existing bindings."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0096_merge_external_output_and_rates")]

    operations = [
        migrations.AddField(
            model_name="externalsourceidentity",
            name="source_identity_key",
            field=models.CharField(max_length=64, null=True, blank=True),
        ),
        migrations.RemoveConstraint(
            model_name="externalsourceidentity", name="external_source_name_uq"
        ),
        migrations.AddConstraint(
            model_name="externalsourceidentity",
            constraint=models.UniqueConstraint(
                fields=["project", "logical_source_id", "source_identity_key"],
                name="external_source_identity_uq",
            ),
        ),
    ]
