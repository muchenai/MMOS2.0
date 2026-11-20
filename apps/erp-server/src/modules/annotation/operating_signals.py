"""Record invalidation in the source transaction; dispatch only after commit."""

from django.apps import apps
from django.db.models.signals import post_delete, post_save, pre_save


def remember_previous(sender, instance, raw=False, **kwargs):
    if raw or not instance.pk:
        return
    instance._operating_previous_project = (
        sender.objects.filter(pk=instance.pk).values_list("project_id", flat=True).first()
    )
    if sender._meta.model_name == "projectoutputsyncjob":
        fields = (
            "status",
            "date_from",
            "date_to",
            "source_version",
            "deletion_status",
            "deleted_count",
            "error_count",
        )
        instance._operating_previous_job = (
            sender.objects.filter(pk=instance.pk).values(*fields).first()
        )


def project_dependency_changed(sender, instance, raw=False, **kwargs):
    if raw:
        return
    from .services import invalidate_operating_sources

    previous = getattr(instance, "_operating_previous_job", None)
    if (
        kwargs.get("signal") is post_save
        and previous
        and all(getattr(instance, field) == value for field, value in previous.items())
    ):
        return

    ids = {instance.project_id, getattr(instance, "_operating_previous_project", None)}
    for project_id in ids - {None}:
        invalidate_operating_sources(project_id)


def project_changed(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or (
        update_fields
        and update_fields <= {"member_permission_defaults", "member_permission_revision"}
    ):
        return
    from .services import invalidate_operating_sources

    invalidate_operating_sources(instance.pk)


def personnel_changed(sender, instance, raw=False, **kwargs):
    if raw:
        return
    from .models import ProjectOutputFact
    from .services import invalidate_operating_sources

    rows = ProjectOutputFact.objects.all()
    if sender._meta.model_name == "person":
        rows = rows.filter(person_id=instance.pk)
    elif sender._meta.model_name == "position":
        rows = rows.filter(person__position_id=instance.pk)
    for project_id in rows.values_list("project_id", flat=True).distinct():
        invalidate_operating_sources(project_id)


def connect():
    # A job publishes all its fact writes/deletes atomically before its final save.
    # Observe that boundary instead of scheduling once per imported row.
    for name in (
        "ProjectOutputConfiguration",
        "ProjectOutputSyncJob",
        "ProjectQuote",
    ):
        model = apps.get_model("annotation", name)
        pre_save.connect(remember_previous, sender=model, dispatch_uid=f"operating-before-{name}")
        post_save.connect(
            project_dependency_changed, sender=model, dispatch_uid=f"operating-save-{name}"
        )
        post_delete.connect(
            project_dependency_changed, sender=model, dispatch_uid=f"operating-delete-{name}"
        )
    post_save.connect(
        project_changed,
        sender=apps.get_model("annotation", "Project"),
        dispatch_uid="operating-project",
    )
    for app, name in (("hr", "Person"), ("organization", "Position")):
        post_save.connect(
            personnel_changed, sender=apps.get_model(app, name), dispatch_uid=f"operating-{name}"
        )
