from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("integration", "0001_move_owned_models"),
    ]

    operations = [
        migrations.AddField(
            model_name="integrationinboxevent",
            name="attempt_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="correlation_key",
            field=models.CharField(blank=True, max_length=256, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="error_code",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="event_key",
            field=models.CharField(blank=True, max_length=256, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="event_version",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="external_request_id",
            field=models.CharField(blank=True, max_length=128, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="last_error_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="occurred_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="payload_hash",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="processed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="provider",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="resource_kind",
            field=models.CharField(blank=True, max_length=32, null=True),
        ),
        migrations.AddField(
            model_name="integrationinboxevent",
            name="verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="integrationinboxevent",
            name="status",
            field=models.CharField(
                choices=[
                    ("ACTIVE", "历史记录"),
                    ("RECEIVED", "已接收"),
                    ("PROCESSING", "处理中"),
                    ("PROCESSED", "已处理"),
                    ("FAILED", "处理失败"),
                    ("IGNORED_STALE", "已忽略旧版本"),
                    ("CONFLICT", "事件冲突"),
                ],
                default="ACTIVE",
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="integrationinboxevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("event_key__isnull", False),
                    ("provider__isnull", False),
                ),
                fields=("provider", "event_key"),
                name="inbox_provider_event_uq",
            ),
        ),
        migrations.AddIndex(
            model_name="integrationinboxevent",
            index=models.Index(
                fields=["status", "updated_at"],
                name="inbox_status_updated_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="integrationinboxevent",
            index=models.Index(
                fields=["provider", "correlation_key", "event_version"],
                name="inbox_corr_version_idx",
            ),
        ),
    ]
