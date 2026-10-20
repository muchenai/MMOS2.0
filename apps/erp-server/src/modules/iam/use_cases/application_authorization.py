"""Application object decisions retain every allow and explicit deny source."""

from .business_authorization import business_explanation, business_permissions_enabled
from .project_authorization import runtime_context

APPLICATION_OPERATIONS = frozenset(
    "annotation." + operation
    for operation in ("view_application", "approve_application", "return_application")
)


def application_authorization(actor):
    user, person, _, _, context, now = runtime_context(actor)
    if not user or not business_permissions_enabled():
        return {"person_id": None, "operations": {}}
    if user.is_superuser:
        return {
            "person_id": person.pk if person else None,
            "operations": {
                code: {"allows": [{"scope": "all"}], "denies": []}
                for code in APPLICATION_OPERATIONS
            },
        }
    info = business_explanation(person, now, context) if person else None
    return {
        "person_id": person.pk if person else None,
        "operations": {row["permission_code"]: row for row in info["operations"]}
        if info and info["login_ready"]
        else {},
    }


def application_scope_allows(context, code, *, owner_person_id, assigned=False):
    if code not in APPLICATION_OPERATIONS:
        return False
    row = context["operations"].get(code, {})
    own = context["person_id"] is not None and context["person_id"] == owner_person_id

    def matches(scope):
        return scope == "all" or scope == "self" and own or scope == "assigned" and assigned

    return any(matches(s["scope"]) for s in row.get("allows", [])) and not any(
        matches(s["scope"]) for s in row.get("denies", [])
    )


def application_has_permission(actor, code, *, owner_person_id, assigned=False):
    return application_scope_allows(
        application_authorization(actor), code, owner_person_id=owner_person_id, assigned=assigned
    )


def routing_identity_ready(person):
    return business_explanation(person)["login_ready"]


def application_scope_filter(context, code, *, owner_field, assigned_ids=()):
    """Object-query counterpart; assigned IDs are established by the domain, never request input."""
    from django.db.models import Q

    if code not in APPLICATION_OPERATIONS:
        return Q(pk__in=[])

    def match(scope):
        if scope == "all":
            return Q(pk__isnull=False)
        if scope == "self" and context["person_id"] is not None:
            return Q(**{owner_field: context["person_id"]})
        if scope == "assigned":
            return Q(pk__in=assigned_ids)
        return Q(pk__in=[])

    row = context["operations"].get(code, {})
    allows, denies = Q(pk__in=[]), Q(pk__in=[])
    for item in row.get("allows", []):
        allows |= match(item["scope"])
    for item in row.get("denies", []):
        denies |= match(item["scope"])
    return allows & ~denies
