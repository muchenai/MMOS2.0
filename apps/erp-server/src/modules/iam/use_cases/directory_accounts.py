"""Directory sync eligibility and retired raw-records provisioning tombstone."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from .business_authorization import business_authorization_summary, business_permissions_enabled

DIRECTORY_SYNC_OPERATIONS = (
    "hr.view_people",
    "hr.create_person",
    "hr.edit_person",
    "hr.set_person_status",
    "hr.view_assignment_history",
    "hr.change_primary_assignment",
    "organization.view_departments",
    "organization.create_department",
    "organization.edit_department",
    "organization.reparent_department",
    "organization.set_department_status",
    "organization.view_positions",
    "organization.create_position",
    "organization.edit_position",
    "organization.set_position_status",
)


def directory_sync_eligible(actor, *, scopes=None) -> bool:
    """Shared exact migrated conjunction; no legacy grants in granular mode."""
    if business_permissions_enabled():
        if scopes is None:
            scopes = business_authorization_summary(actor, granular=True)["scopes"]
        return all(scopes[code] == "all" for code in DIRECTORY_SYNC_OPERATIONS)
    return bool(
        actor
        and actor.is_active
        and all(
            actor.has_perm(code)
            for code in (
                "hr.manage_people",
                "hr.manage_assignment",
                "organization.manage_structure",
            )
        )
    )


def sync_directory_accounts(actor, *, tenant_key, app_id, records):
    if (
        not directory_sync_eligible(actor)
        or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or app_id != settings.FEISHU_CLIENT_ID
    ):
        raise PermissionDenied
    raise HttpError(503, "旧 raw-records 开通入口已停用，请使用独立账号确认")
