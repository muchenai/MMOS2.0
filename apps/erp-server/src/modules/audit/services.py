from django.core.exceptions import PermissionDenied

from .models import AuditEvent, BusinessOperation

SECURITY_ACTIONS = {
    "login_started",
    "login_succeeded",
    "login_failed",
    "logout",
    "session_revoked",
    "access_provisioned",
    "access_disabled",
}

# Explicit business fields only; credentials, raw JSON, profiles and payroll are excluded.
BUSINESS_FIELDS = {
    "person": {"employee_no", "name", "status"},
    "person_link": {"user_id", "person_id"},
    "customer": {"customer_code", "customer_name", "project_prefix", "status"},
    "requirement": {
        "name",
        "customer_id",
        "business_type",
        "confidentiality_level",
        "business_tags",
        "domain_knowledge",
        "languages",
        "tool_capabilities",
        "rule_document_url",
        "claim_deadline",
        "personnel_profile",
        "headcount",
        "personnel_level",
        "expected_city",
        "resource_start_date",
        "resource_end_date",
        "target_efficiency",
        "target_accuracy",
        "accepts_part_time",
        "daily_hours",
        "version",
    },
    "project": {
        "project_name",
        "project_code",
        "requirement_id",
        "purpose",
        "customer_id",
        "parent_id",
        "pm_id",
        "remarks",
        "management_document_url",
        "key_progress",
        "business_type",
        "confidentiality_level",
        "started_on",
        "ended_on",
        "status",
        "version",
    },
}
BUSINESS_ACTIONS = {
    "person.created",
    "person.updated",
    "person_link.created",
    "customer.created",
    "customer.updated",
    "requirement.created",
    "requirement.updated",
    "project.created",
    "project.updated",
    "project.reassigned",
    "project.voided",
}


def record_business_operation(
    *, actor, action, object_type, object_id, before=None, after=None, reason=""
):
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    before, after = before or {}, after or {}
    allowed = BUSINESS_FIELDS.get(object_type, set())
    if action not in BUSINESS_ACTIONS or not (set(before) | set(after)) <= allowed:
        raise ValueError("Unapproved business audit fields or action")
    return BusinessOperation.objects.create(
        actor=actor,
        action=action,
        object_type=object_type,
        object_id=object_id,
        before=json.loads(json.dumps(before, cls=DjangoJSONEncoder)),
        after=json.loads(json.dumps(after, cls=DjangoJSONEncoder)),
        reason=reason,
    )


def business_operations_for_object(*, actor, object_type, object_id):
    """Internal read projection; calling domain must authorize its object first."""
    if not actor.is_active:
        raise PermissionDenied
    return BusinessOperation.objects.filter(object_type=object_type, object_id=object_id).order_by(
        "id"
    )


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
