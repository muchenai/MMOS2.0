"""Copy acceptance-arrangement authority exactly, including denies and scoped bindings."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="billingapplication")
    )
    Permission = apps.get_model("auth", "Permission")
    permission, _ = Permission.objects.using(alias).get_or_create(
        content_type=content_type,
        codename="manage_billing_applications",
        defaults={"name": "安排和提交开票申请"},
    )
    old = (
        Permission.objects.using(alias)
        .filter(content_type__app_label="annotation", codename="approve_acceptance")
        .first()
    )
    if old is not None:
        for label, model, field in (
            ("auth", "Group", "permissions"),
            ("iam", "RoleProfile", "permissions"),
            ("iam", "User", "user_permissions"),
        ):
            for owner in apps.get_model(label, model).objects.using(alias).filter(**{field: old}):
                getattr(owner, field).add(permission)
        Scope = apps.get_model("iam", "PermissionScope")
        for scope in Scope.objects.using(alias).filter(permission=old):
            departments = list(scope.departments.values_list("pk", flat=True))
            people = list(scope.people.values_list("pk", flat=True))
            scope.pk = None
            scope.permission_id = permission.pk
            scope.save(using=alias)
            scope.departments.set(departments)
            scope.people.set(people)
    Revision = apps.get_model("iam", "AuthorizationRevision")
    row, _ = Revision.objects.using(alias).get_or_create(pk=1)
    Revision.objects.using(alias).filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0035_merge_finance_and_diagnostics"),
        ("annotation", "0117_billing_applications"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
