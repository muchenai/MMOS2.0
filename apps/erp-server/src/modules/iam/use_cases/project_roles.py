from django.contrib.auth.models import Group, Permission
from django.db import transaction


@transaction.atomic
def initialize_project_roles():
    """Create role templates only; never assign users or elevate existing broad groups."""
    roles = {
        "ERP Project PMO": (
            "annotation.manage_all_projects",
            "annotation.view_quotation",
            "annotation.change_quotation",
            "annotation.review_quotation",
            "annotation.bypass_quotation_review",
        ),
        "ERP Project PM": (
            "annotation.view_project",
            "annotation.change_project",
            "annotation.view_quotation",
        ),
        "ERP Project Administrator": (
            "hr.manage_people",
            "iam.manage_person_links",
            "annotation.manage_customers",
        ),
    }
    from .business_authorization import business_permissions_enabled

    if business_permissions_enabled():
        return list(roles)
    for name, permissions in roles.items():
        group, created = Group.objects.get_or_create(name=name)
        if not created:
            continue
        for label in permissions:
            app, codename = label.split(".")
            group.permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=codename)
            )
    return list(roles)
