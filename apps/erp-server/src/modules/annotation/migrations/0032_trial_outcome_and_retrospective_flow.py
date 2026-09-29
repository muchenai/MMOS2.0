from django.db import migrations, models

MIGRATION_REASON = "试标流程升级：历史结果进入新阶段"


def legacy_content(trial):
    parts = []
    if trial.lessons_learned.strip():
        parts.append(f"经验总结：{trial.lessons_learned.strip()}")
    if trial.improvement_actions.strip():
        parts.append(f"改进措施：{trial.improvement_actions.strip()}")
    return "\n".join(parts)


def upgrade_trial_flow(apps, schema_editor):
    Project = apps.get_model("annotation", "Project")
    ProjectTrial = apps.get_model("annotation", "ProjectTrial")
    History = apps.get_model("annotation", "ProjectStatusHistory")
    db = schema_editor.connection.alias
    rows = Project.objects.using(db).filter(
        is_legacy=False, status__in=["TRIAL_SUCCEEDED", "TRIAL_FAILED", "RETROSPECTIVE"]
    )
    for project in rows.iterator():
        trial = ProjectTrial.objects.using(db).filter(project_id=project.pk).first()
        if trial is None:
            raise RuntimeError(f"项目 {project.pk} 缺少试标记录，无法升级状态")
        if project.status == "TRIAL_SUCCEEDED":
            if trial.status != "SUCCEEDED" or trial.result != "SUCCESS":
                raise RuntimeError(f"项目 {project.pk} 的成功状态与试标结果不一致")
            target = "QUOTING"
        else:
            if (
                trial.status != "RETROSPECTIVE"
                or trial.result != "FAILURE"
                or trial.retrospective_completed_at
            ):
                raise RuntimeError(f"项目 {project.pk} 的待复盘状态与试标结果不一致")
            target = "RETROSPECTIVE"
            trial.retrospective_content = legacy_content(trial)
            trial.save(using=db, update_fields=["retrospective_content"])
        if target == project.status:
            continue
        old_status = project.status
        project.status = target
        project.version += 1
        project.save(using=db, update_fields=["status", "version"])
        History.objects.using(db).create(
            project_id=project.pk,
            from_status=old_status,
            to_status=target,
            reason=MIGRATION_REASON,
        )


def restore_trial_flow(apps, schema_editor):
    Project = apps.get_model("annotation", "Project")
    ProjectTrial = apps.get_model("annotation", "ProjectTrial")
    History = apps.get_model("annotation", "ProjectStatusHistory")
    db = schema_editor.connection.alias
    history_rows = History.objects.using(db).filter(
        changed_by_id__isnull=True, reason=MIGRATION_REASON
    )
    for history in history_rows.iterator():
        project = Project.objects.using(db).get(pk=history.project_id)
        if project.status != history.to_status:
            raise RuntimeError(f"项目 {project.pk} 升级后状态已变化，无法安全回退")
        project.status = history.from_status
        project.version -= 1
        project.save(using=db, update_fields=["status", "version"])
        history.delete(using=db)
    for trial in ProjectTrial.objects.using(db).exclude(retrospective_content="").iterator():
        if trial.retrospective_content != legacy_content(trial) or trial.status != "RETROSPECTIVE":
            raise RuntimeError(f"试标 {trial.pk} 的复盘内容已变更，无法安全回退")
        trial.retrospective_content = ""
        trial.save(using=db, update_fields=["retrospective_content"])


class Migration(migrations.Migration):
    dependencies = [("annotation", "0031_migrate_completed_trial_failures")]

    operations = [
        migrations.AddField(
            model_name="projecttrial",
            name="retrospective_content",
            field=models.TextField(blank=True),
        ),
        migrations.RunPython(upgrade_trial_flow, restore_trial_flow),
    ]
