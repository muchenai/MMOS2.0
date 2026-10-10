from django.contrib.auth.models import Group, Permission
from django.db import transaction


@transaction.atomic
def initialize_hr_roles():
    """Seed a narrow template; assigning a user is a separate administrator action."""
    from .business_authorization import business_permissions_enabled

    if business_permissions_enabled():
        return ["ERP HR Administrator"]
    group, _ = Group.objects.get_or_create(name="ERP HR Administrator")
    for app, codename in (
        ("hr", "manage_people"),
        ("hr", "manage_assignment"),
        ("organization", "manage_structure"),
    ):
        group.permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=codename)
        )
    return [group.name]
