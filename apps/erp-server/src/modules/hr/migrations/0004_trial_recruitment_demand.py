import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0016_trial_resource_candidates"),
        ("hr", "0003_project_v1"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="recruitmentdemand",
            name="demand_type",
            field=models.CharField(
                choices=[("LEGACY", "历史骨架"), ("TRIAL", "试标招聘")],
                default="LEGACY",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="dispatch_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("PENDING", "待投递"),
                    ("SENT", "已投递"),
                    ("FAILED", "投递失败"),
                    ("NOT_CONFIGURED", "未配置"),
                ],
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="error_code",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="headcount",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="idempotency_key",
            field=models.CharField(blank=True, max_length=128, null=True),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="initiation_application",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="recruitment_demands",
                to="annotation.projectinitiationrequest",
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="project",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="recruitment_demands",
                to="annotation.project",
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="request_hash",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="requested_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="trial_recruitment_demands",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="requirement_text",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="trial",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="recruitment_demands",
                to="annotation.projecttrial",
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddIndex(
            model_name="recruitmentdemand",
            index=models.Index(
                fields=["trial", "status", "created_at"],
                name="trial_recruitment_status_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="recruitmentdemand",
            constraint=models.UniqueConstraint(
                condition=models.Q(idempotency_key__isnull=False),
                fields=("requested_by", "idempotency_key"),
                name="recruitment_actor_key_uq",
            ),
        ),
        migrations.AddConstraint(
            model_name="recruitmentdemand",
            constraint=models.CheckConstraint(
                condition=models.Q(demand_type="LEGACY")
                | (
                    models.Q(
                        project__isnull=False,
                        trial__isnull=False,
                        initiation_application__isnull=False,
                        requested_by__isnull=False,
                        headcount__gt=0,
                    )
                    & ~models.Q(requirement_text="")
                ),
                name="trial_recruitment_required_fields_ck",
            ),
        ),
    ]
