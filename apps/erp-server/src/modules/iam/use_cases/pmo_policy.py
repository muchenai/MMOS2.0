"""Explicit, audited PMO reviewer-policy configuration that does not depend on LEGACY.

The policy is only a pointer to one department and one role. Reviewer eligibility,
PMO initiation and approval routing read it; the role's permissions and bindings stay
managed in the permission editor. Configuring it never grants a permission by itself.
"""

from django.core.exceptions import PermissionDenied
from django.db import transaction

from modules.audit.services import record_business_operation
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import ProjectAuthorizationPolicy, RoleProfile, User

REASON_MAX_LENGTH = 1000


def _configuration(policy):
    return {"department_id": policy.department_id, "role_id": policy.role_id}


@transaction.atomic
def configure_pmo_policy(*, actor, department_id, role_id, reason, replace=False):
    """Create the singleton policy, or replace it only when explicitly confirmed."""
    from .assignment_authorization import advance_authorization_revision
    from .business_authorization import interactive_user

    lock_structure_mutation()
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    user = interactive_user(actor)
    if not user or not user.is_superuser:
        raise PermissionDenied
    reason = reason.strip() if isinstance(reason, str) else ""
    if not reason or len(reason) > REASON_MAX_LENGTH:
        raise ValueError("配置原因必填且不超过1000字")
    department = Organization.objects.filter(
        pk=department_id, status="ACTIVE", deleted_at__isnull=True
    ).first()
    if department is None:
        raise ValueError("PMO 部门不存在或未启用")
    role = RoleProfile.objects.filter(pk=role_id, is_active=True).first()
    if role is None:
        raise ValueError("PMO 角色不存在或已停用")
    after = {"department_id": department.pk, "role_id": role.pk}
    policy = ProjectAuthorizationPolicy.objects.select_for_update().filter(pk=1).first()
    if policy is not None and _configuration(policy) == after:
        return {"changed": False, "created": False, **after}
    if policy is not None and not replace:
        raise ValueError("PMO 审核人策略已指向其他部门或角色；确认影响后需显式替换")
    before = _configuration(policy) if policy is not None else None
    if policy is None:
        ProjectAuthorizationPolicy.objects.create(pk=1, department=department, role=role)
    else:
        policy.department = department
        policy.role = role
        policy.save(update_fields=["department", "role"])
    revision = advance_authorization_revision()
    record_business_operation(
        actor=user,
        action="authorization.pmo_policy_configured",
        object_type="authorization",
        object_id=1,
        before={"configuration": before} if before else None,
        after={"configuration": after},
        reason=reason,
    )
    return {"changed": True, "created": before is None, "revision": revision, **after}
