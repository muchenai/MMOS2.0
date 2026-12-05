from django.db import migrations
from django.db.models import F

RETIRED_V1_CODENAMES = (
    "establish_project",
    "start_project_execution",
    "request_final_acceptance",
    "reopen_project_execution",
    "start_project_settlement",
    "close_project",
    "update_project_execution_plan",
    "confirm_acceptance",
    "return_customer_acceptance",
    "void_acceptance",
)


def retire_v1_workflow_permissions(apps, schema_editor):
    """Detach retired V1 workflow permissions from live roles & non-legacy scopes.

    Keeps auth.Permission rows/IDs and is_legacy_source=True audit snapshots intact.
    """
    Permission = apps.get_model("auth", "Permission")
    RoleProfile = apps.get_model("iam", "RoleProfile")
    PermissionScope = apps.get_model("iam", "PermissionScope")
    AuthorizationRevision = apps.get_model("iam", "AuthorizationRevision")

    perm_ids = list(
        Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=RETIRED_V1_CODENAMES,
        ).values_list("id", flat=True)
    )
    if not perm_ids:
        return

    through = RoleProfile.permissions.through
    role_ids = list(
        through.objects.filter(permission_id__in=perm_ids)
        .values_list("roleprofile_id", flat=True)
        .distinct()
    )
    removed_role_links, _ = through.objects.filter(permission_id__in=perm_ids).delete()
    if role_ids:
        RoleProfile.objects.filter(pk__in=role_ids).update(version=F("version") + 1)

    removed_scopes, _ = (
        PermissionScope.objects.filter(
            permission_id__in=perm_ids,
            is_legacy_source=False,
        )
        .exclude(binding__is_legacy_source=True)
        .delete()
    )

    if removed_role_links or removed_scopes:
        rev, _ = AuthorizationRevision.objects.get_or_create(pk=1, defaults={"version": 0})
        AuthorizationRevision.objects.filter(pk=rev.pk).update(version=F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0044_personnel_approval_and_archive"),
    ]

    operations = [
        migrations.RunPython(retire_v1_workflow_permissions, migrations.RunPython.noop),
    ]
