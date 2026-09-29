from django.db import migrations
from django.db.models import F


def repair_pm_scope(apps, schema_editor):
    role_model = apps.get_model("iam", "RoleProfile")
    scope_model = apps.get_model("iam", "PermissionScope")
    revision_model = apps.get_model("iam", "AuthorizationRevision")
    permission_model = apps.get_model("auth", "Permission")

    role = role_model.objects.select_related("group").filter(group__name="PM").first()
    if role is None:
        return
    manage = permission_model.objects.filter(
        content_type__app_label="annotation", codename="manage_all_projects"
    ).first()
    if manage is None:
        return

    changed = False
    scopes = scope_model.objects.filter(binding__role=role, permission=manage)
    if scopes.exists():
        scopes.delete()
        changed = True
    if role.permissions.filter(pk=manage.pk).exists():
        role.permissions.remove(manage)
        changed = True
    if role.group.permissions.filter(pk=manage.pk).exists():
        role.group.permissions.remove(manage)
        changed = True
    if changed:
        role_model.objects.filter(pk=role.pk).update(version=F("version") + 1)
        revision, _ = revision_model.objects.get_or_create(pk=1)
        revision_model.objects.filter(pk=revision.pk).update(version=F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0007_projectauthorizationpolicy")]

    operations = [migrations.RunPython(repair_pm_scope, migrations.RunPython.noop)]
