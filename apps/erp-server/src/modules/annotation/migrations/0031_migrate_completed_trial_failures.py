from django.db import migrations
from django.utils import timezone

MIGRATION_REASON = "状态规则升级：旧试标失败记录已完成复盘，迁移为项目结束"


def move_completed_failures_to_ended(apps, schema_editor):
    Project = apps.get_model("annotation", "Project")
    ProjectTrial = apps.get_model("annotation", "ProjectTrial")
    ProjectStatusHistory = apps.get_model("annotation", "ProjectStatusHistory")
    database = schema_editor.connection.alias
    old_terminal = Project.objects.using(database).filter(is_legacy=False, status="TRIAL_FAILED")
    for project in old_terminal.iterator():
        trial = ProjectTrial.objects.using(database).filter(project_id=project.pk).first()
        if (
            trial is None
            or trial.status != "FAILED"
            or trial.result != "FAILURE"
            or trial.retrospective_completed_at is None
        ):
            raise RuntimeError(
                f"项目 {project.pk} 为旧试标失败终态，但缺少已完成的失败复盘；请先核对数据"
            )
        project.status = "ENDED"
        had_end_date = project.ended_on is not None
        if project.ended_on is None:
            project.ended_on = timezone.localdate(trial.retrospective_completed_at)
        project.version += 1
        project.save(using=database, update_fields=["status", "ended_on", "version"])
        ProjectStatusHistory.objects.using(database).create(
            project_id=project.pk,
            from_status="TRIAL_FAILED",
            to_status="ENDED",
            reason=f"{MIGRATION_REASON}；原结束日期={'已有' if had_end_date else '为空'}",
        )


def restore_completed_failures(apps, schema_editor):
    Project = apps.get_model("annotation", "Project")
    ProjectStatusHistory = apps.get_model("annotation", "ProjectStatusHistory")
    database = schema_editor.connection.alias
    rows = ProjectStatusHistory.objects.using(database).filter(
        from_status="TRIAL_FAILED",
        to_status="ENDED",
        changed_by_id__isnull=True,
        reason__startswith=MIGRATION_REASON,
    )
    for history in rows.iterator():
        project = Project.objects.using(database).get(pk=history.project_id)
        if project.status != "ENDED":
            raise RuntimeError(f"项目 {project.pk} 迁移后又变更状态，无法安全回退")
        project.status = "TRIAL_FAILED"
        if history.reason.endswith("原结束日期=为空"):
            project.ended_on = None
        project.version -= 1
        project.save(using=database, update_fields=["status", "ended_on", "version"])
        history.delete(using=database)


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0030_remove_project_project_status_valid_for_nonlegacy_and_more"),
    ]

    operations = [
        migrations.RunPython(move_completed_failures_to_ended, restore_completed_failures)
    ]
