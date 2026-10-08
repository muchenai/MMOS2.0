from django.db import migrations
from django.db.models import F


def grant_quotation_roles(apps, schema_editor):
    """Only the explicit PM/PMO roles; no finance or broad-group inference."""
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    Group = apps.get_model("auth", "Group")
    Role = apps.get_model("iam", "RoleProfile")
    Scope = apps.get_model("iam", "PermissionScope")
    Revision = apps.get_model("iam", "AuthorizationRevision")
    Policy = apps.get_model("iam", "ProjectAuthorizationPolicy")
    content_type, _ = ContentType.objects.get_or_create(
        app_label="annotation", model="projectquote"
    )
    permissions = {}
    for codename, name in (
        ("view_quotation", "查看报价"),
        ("change_quotation", "编辑提交报价"),
        ("review_quotation", "审核报价"),
    ):
        permissions[codename], _ = Permission.objects.get_or_create(
            content_type=content_type, codename=codename, defaults={"name": name}
        )
    pmo_ids = set(Policy.objects.values_list("role_id", flat=True))
    roles = Role.objects.select_related("group").filter(
        group__name__in=["PM", "PMO", "ERP Project PM", "ERP Project PMO"]
    )
    roles = roles | Role.objects.select_related("group").filter(pk__in=pmo_ids)
    changed = False
    for role in roles.distinct():
        changed = True
        pmo = role.pk in pmo_ids or role.group.name in {"PMO", "ERP Project PMO"}
        codes = list(permissions) if pmo else ["view_quotation", "change_quotation"]
        for code in codes:
            permission = permissions[code]
            role.permissions.add(permission)
            # Keep all existing scope restrictions. Only explicitly authorized
            # project bindings inherit the matching quotation operation.
            basis = (
                "manage_all_projects"
                if pmo
                else "view_project"
                if code == "view_quotation"
                else "change_project"
            )
            for old in Scope.objects.filter(
                binding__role=role,
                permission__content_type__app_label="annotation",
                permission__codename=basis,
            ):
                Scope.objects.get_or_create(
                    binding_id=old.binding_id,
                    permission=permission,
                    defaults={
                        "scope": old.scope,
                        "effect": old.effect,
                        "is_active": old.is_active,
                        "valid_from": old.valid_from,
                        "valid_until": old.valid_until,
                        "reason": "报价权限继承明确PM/PMO项目授权",
                    },
                )
        Role.objects.filter(pk=role.pk).update(version=F("version") + 1)
    for group in Group.objects.filter(name__in=["ERP Project PM", "ERP Project PMO"]):
        changed = True
        codes = (
            list(permissions)
            if group.name.endswith("PMO")
            else ["view_quotation", "change_quotation"]
        )
        group.permissions.add(*(permissions[code] for code in codes))
    if changed:
        revision, _ = Revision.objects.get_or_create(pk=1)
        Revision.objects.filter(pk=revision.pk).update(version=F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0008_safe_pm_project_scope"),
        ("annotation", "0039_quotation_workflow"),
    ]
    operations = [migrations.RunPython(grant_quotation_roles, migrations.RunPython.noop)]
