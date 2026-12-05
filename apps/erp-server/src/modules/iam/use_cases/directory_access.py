"""已核验的 HR 离职标记撤权；覆盖预开通但尚未关联人员的账号。"""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_security_event
from modules.hr.models import Person
from modules.organization.services import lock_structure_mutation

from ..models import LoginGrant, User, UserPersonLink


@transaction.atomic
def revoke_directory_person_access(actor, *, person_id, tenant_key, employee_no):
    from .assignment_authorization import advance_authorization_revision
    from .business_authorization import (
        business_permissions_enabled,
        interactive_user,
        require_business_permission,
    )

    lock_structure_mutation()
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    user = interactive_user(actor)
    if not user or not user.is_superuser:
        raise PermissionDenied
    if business_permissions_enabled():
        require_business_permission(user, "hr.set_person_status")
    if (
        tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or not Person.objects.filter(
            pk=person_id,
            employee_no=employee_no,
            person_type="INTERNAL",
            status="INACTIVE",
            employment_status="LEFT",
        ).exists()
    ):
        raise HttpError(409, "人员离职状态或允许租户不一致")
    linked = set(
        UserPersonLink.objects.filter(person_id=person_id).values_list("user_id", flat=True)
    )
    matching = set(
        LoginGrant.objects.filter(tenant_key=tenant_key, employee_no=employee_no).values_list(
            "user_id", flat=True
        )
    )
    ids = linked | matching
    if UserPersonLink.objects.filter(user_id__in=ids).exclude(person_id=person_id).exists():
        raise HttpError(409, "账号已关联其他人员，需要人工核实")
    changed = 0
    for user_id in sorted(ids):
        grants = list(LoginGrant.objects.select_for_update().filter(user_id=user_id))
        if any(g.tenant_key != tenant_key or g.employee_no != employee_no for g in grants):
            raise HttpError(409, "关联账号与人员工号或租户不一致")
        user = User.objects.select_for_update().get(pk=user_id)
        if user.is_active or any(g.is_active for g in grants):
            LoginGrant.objects.filter(user_id=user_id).update(
                is_active=False, updated_at=timezone.now()
            )
            User.objects.filter(pk=user_id).update(
                is_active=False, auth_version=F("auth_version") + 1
            )
            record_security_event("access_disabled", actor=actor, target_user=user)
            changed += 1
    if changed:
        advance_authorization_revision()
    return changed
