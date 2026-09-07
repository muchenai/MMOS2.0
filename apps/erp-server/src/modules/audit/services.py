from django.core.exceptions import PermissionDenied

from .models import AuditEvent

SECURITY_ACTIONS = {
    "login_started",
    "login_succeeded",
    "login_failed",
    "logout",
    "session_revoked",
    "access_provisioned",
    "access_disabled",
}


def record_security_event(action, outcome="ok", *, actor=None, target_user=None, request_id=None):
    if action not in SECURITY_ACTIONS:
        raise ValueError("Unknown security action")
    return AuditEvent.objects.create(
        action=action,
        outcome=outcome,
        actor=actor,
        target_user=target_user,
        request_id=request_id,
    )


def visible_security_events(actor):
    """权限和范围必须在 count、分页和明细查询之前应用。"""
    if not actor.is_active or not actor.has_perm("audit.view_auditevent"):
        raise PermissionDenied
    query = AuditEvent.objects.order_by("-created_at", "-id")
    if not actor.has_perm("audit.view_all_audit_events"):
        query = query.filter(actor=actor)
    return query
