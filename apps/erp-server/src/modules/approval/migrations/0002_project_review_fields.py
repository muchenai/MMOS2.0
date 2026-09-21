import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("approval", "0001_move_owned_models"),
        ("iam", "0004_project_v1"),
    ]

    operations = [
        migrations.AddField(
            model_name="approvalinstance",
            name="approval_type",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="approvalinstance",
            name="object_type",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="approvalinstance",
            name="object_id",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="approvalinstance",
            name="current_round",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="approvalinstance",
            name="decided_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="instance",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="actions",
                to="approval.approvalinstance",
            ),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="approval_actions",
                to="iam.user",
            ),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="decision",
            field=models.CharField(blank=True, max_length=32),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="reason",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="round",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="application_version",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="approvalaction",
            name="decided_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="approvalinstance",
            constraint=models.UniqueConstraint(
                condition=models.Q(("object_id__isnull", False)),
                fields=("approval_type", "object_type", "object_id"),
                name="approval_instance_business_object_uq",
            ),
        ),
        migrations.AddConstraint(
            model_name="approvalaction",
            constraint=models.UniqueConstraint(
                condition=models.Q(("instance__isnull", False)),
                fields=("instance", "round"),
                name="approval_action_instance_round_uq",
            ),
        ),
    ]
