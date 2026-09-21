import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Count


def ensure_no_duplicate_active_internal_members(apps, schema_editor):
    project_member = apps.get_model("annotation", "ProjectMember")
    duplicate = (
        project_member.objects.filter(
            member_type="INTERNAL",
            status="ACTIVE",
            exited_at__isnull=True,
            person__isnull=False,
        )
        .values("project_id", "person_id")
        .annotate(total=Count("id"))
        .filter(total__gt=1)
        .order_by("project_id", "person_id")
        .first()
    )
    if duplicate:
        raise RuntimeError("存在重复的有效内部项目成员，请先清理后再执行 annotation.0020")


class Migration(migrations.Migration):
    dependencies = [("annotation", "0019_idle_secondment_source")]

    operations = [
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="decision_reason",
            field=models.CharField(blank=True, max_length=1000),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="project_member",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="secondment_request",
                to="annotation.projectmember",
            ),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="resolved_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="result_hash",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="result_key",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.RunPython(
            ensure_no_duplicate_active_internal_members,
            migrations.RunPython.noop,
        ),
        migrations.AddConstraint(
            model_name="projectmember",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    member_type="INTERNAL",
                    status="ACTIVE",
                    exited_at__isnull=True,
                ),
                fields=("project", "person"),
                name="annotation_active_project_person_uq",
            ),
        ),
    ]
