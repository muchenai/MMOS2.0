"""Release only stranded ordinary claims; never reclaim them on rollback."""

from django.db import migrations
from django.utils import timezone


def release_withdrawn_requirements(apps, schema_editor):
    alias = schema_editor.connection.alias
    Requirement = apps.get_model("annotation", "ProjectRequirement")
    Application = apps.get_model("annotation", "ProjectInitiationRequest")
    Project = apps.get_model("annotation", "Project")
    Audit = apps.get_model("audit", "BusinessOperation")
    applications = Application.objects.using(alias)
    candidates = applications.filter(
        project_type="ORDINARY", flow_revision__gte=7, status="WITHDRAWN", project_id=None
    ).values("requirement_id")
    at = timezone.now()
    rows = (
        Requirement.objects.using(alias)
        .filter(pk__in=candidates, status="CLAIMING", is_legacy=False)
        .select_for_update()
    )
    for row in rows.iterator():
        if applications.filter(requirement_id=row.pk).exclude(status="WITHDRAWN").exists():
            continue
        if applications.filter(requirement_id=row.pk, project_id__isnull=False).exists():
            continue
        if Project.objects.using(alias).filter(requirement_id=row.pk).exists():
            continue
        before = {"status": row.status, "version": row.version}
        expired = row.expires_at is not None and row.expires_at <= at
        row.status = "OFFLINE" if expired else "AVAILABLE"
        row.version += 1
        fields = ["status", "version", "updated_at"]
        if expired:
            row.unpublished_at = at
            row.unpublish_source = "DEADLINE"
            row.unpublish_reason = "需求截止时间已到，系统自动下架"
            fields += ["unpublished_at", "unpublish_source", "unpublish_reason"]
        row.save(using=alias, update_fields=fields)
        Audit.objects.using(alias).create(
            action="requirement.withdrawal_repaired",
            object_type="requirement",
            object_id=row.pk,
            before=before,
            after={"status": row.status, "version": row.version},
            reason="修复已撤回普通立项申请遗留的承接状态",
        )


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0090_merge_finance_project_signing"),
        ("audit", "0006_alter_businessoperation_actor"),
    ]
    operations = [migrations.RunPython(release_withdrawn_requirements, migrations.RunPython.noop)]
