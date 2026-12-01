"""Operating scopes from current IAM context; no role-name or PA/mentor expansion."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from modules.iam.services import business_permissions_enabled, project_authorization_summary

from ...models import Project

SHANGHAI = ZoneInfo("Asia/Shanghai")
OPERATING_CODES = (
    "view_cash_balance",
    "confirm_cash_opening",
    "correct_cash_opening",
    "review_cash_history",
    "correct_cash_entry",
    "reconcile_cash_balance",
    "view_operating_reports",
    "submit_operating_reports",
    "comment_operating_reports",
    "view_operating_finance",
    "manage_operating_sources",
    "view_cash_journal",
    "manage_cash_journal",
    "create_cash_entry",
    "allocate_cash_entry",
    "manage_operating_external_rates",
    "manage_operating_month_days",
)


def current_week():
    today = timezone.localdate(timezone.now(), timezone=SHANGHAI)
    start = today - timedelta(days=(today.weekday() - 4) % 7)
    return start, start + timedelta(days=6)


def authorization(actor):
    from ..member_permissions import member_permissions_by_project

    granular = business_permissions_enabled()
    summary = project_authorization_summary(
        actor,
        granular=granular,
        permission_codes=tuple("annotation." + code for code in OPERATING_CODES),
    )
    summary["granular"] = granular
    summary["member_permissions"] = member_permissions_by_project(actor) if granular else {}
    return summary


def _scope(auth, code):
    return auth["scopes"].get("annotation." + code, "none")


def _owner_filter(scope, person_id):
    if scope == "all":
        return Q(pk__isnull=False)
    if scope == "self" and person_id:
        return Q(pm_id=person_id)
    if scope == "all_except_self":
        return ~Q(pm_id=person_id) if person_id else Q(pk__isnull=False)
    return Q(pk__in=[])


def _matches(scope, pm_id, person_id):
    own = person_id is not None and person_id == pm_id
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def _denials(auth, codes):
    return {
        scope
        for code in codes
        for scope in auth.get("denied_scopes", {}).get("annotation." + code, [])
    }


def _denied(auth, code, owner_id):
    person_id = auth["routing_subject"]["person_id"]
    return any(_matches(scope, owner_id, person_id) for scope in _denials(auth, (code,)))


def _parts(scope):
    return {"all": {"self", "other"}, "self": {"self"}, "all_except_self": {"other"}}.get(
        scope, set()
    )


def _permission_parts(auth, codes, fallback=()):
    allowed = set().union(*(_parts(_scope(auth, code)) for code in codes))
    if not auth["granular"]:
        allowed |= set().union(*(_parts(_scope(auth, code)) for code in fallback))
    for denied in _denials(auth, codes):
        allowed -= _parts(denied)
    return allowed


def read_filter(auth, *, member_actions=()):
    person_id = auth["routing_subject"]["person_id"]
    result = _owner_filter(_scope(auth, "view_operating_reports"), person_id)
    result |= _owner_filter(_scope(auth, "view_operating_finance"), person_id)
    if not auth["granular"]:
        result |= _owner_filter(_scope(auth, "view_project"), person_id)
    if member_actions:
        result |= Q(
            pk__in=[
                project_id
                for project_id, keys in auth.get("member_permissions", {}).items()
                if not keys.isdisjoint(member_actions)
            ]
        )
    for denied in _denials(auth, ("view_operating_reports", "view_operating_finance")):
        result &= ~_owner_filter(denied, person_id)
    return result


def standing_read(auth, project):
    own = auth["routing_subject"]["person_id"] == project.pm_id and project.pm_id is not None
    return ("self" if own else "other") in _permission_parts(
        auth, ("view_operating_reports", "view_operating_finance"), ("view_project",)
    )


def visible_operating_projects(actor, *, auth=None, member_actions=()):
    auth = auth or authorization(actor)
    return Project.objects.filter(
        read_filter(auth, member_actions=member_actions), is_legacy=False
    ).select_related("pm", "requirement", "parent", "mentor_pm")


def can_edit(auth, project):
    if not standing_read(auth, project) or _denied(auth, "submit_operating_reports", project.pm_id):
        return False
    person_id = auth["routing_subject"]["person_id"]
    if _matches(_scope(auth, "submit_operating_reports"), project.pm_id, person_id):
        return True
    if auth["granular"]:
        return False
    # Existing legacy PM rights remain tied to the real PM relation. PA/mentor do not qualify.
    return _matches(_scope(auth, "change_project"), project.pm_id, person_id) and (
        _scope(auth, "manage_all_projects") == "all"
        or person_id is not None
        and person_id == project.pm_id
    )


def can_comment(auth, project):
    if not standing_read(auth, project) or _denied(
        auth, "comment_operating_reports", project.pm_id
    ):
        return False
    person_id = auth["routing_subject"]["person_id"]
    return _matches(_scope(auth, "comment_operating_reports"), project.pm_id, person_id) or (
        not auth["granular"] and _scope(auth, "manage_all_projects") == "all"
    )


def require_project(actor, project_id, write=False, *, auth=None, lock=False, member_actions=()):
    auth = auth or authorization(actor)
    rows = visible_operating_projects(actor, auth=auth, member_actions=member_actions)
    if lock:
        rows = rows.select_for_update(of=("self",))
    project = get_object_or_404(rows, pk=project_id)
    if write and not can_edit(auth, project):
        raise PermissionDenied
    return project


def source_operation_capabilities(auth):
    legacy = not auth["granular"] and _scope(auth, "manage_operating_sources") == "all"
    return {
        "can_manage_external_rates": legacy
        or (auth["granular"] and _scope(auth, "manage_operating_external_rates") == "all"),
        "can_manage_month_days": legacy
        or (auth["granular"] and _scope(auth, "manage_operating_month_days") == "all"),
        "can_manage_calendar": legacy
        or (
            auth["granular"]
            and auth["scopes"].get("organization.manage_operating_calendar") == "all"
        ),
    }


def require_source_permission(actor, operation=None):
    capabilities = source_operation_capabilities(authorization(actor))
    key = {
        "rates": "can_manage_external_rates",
        "month_days": "can_manage_month_days",
        "calendar": "can_manage_calendar",
    }.get(operation)
    allowed = capabilities.get(key, False) if operation else any(capabilities.values())
    if not allowed:
        raise PermissionDenied


def require_source_project(actor, project_id, write=False, *, operation=None):
    if write:
        # Write callers must name their operation; aggregate entry visibility is not authority.
        if operation not in {"rates", "month_days"}:
            raise PermissionDenied
        require_source_permission(actor, operation)
    return require_project(actor, project_id)


def cash_operation_capabilities(scopes, *, granular=True):
    """Create and allocate are independent; linked creation also requires allocate."""
    view = scopes.get("annotation.view_cash_journal") == "all"
    legacy = not granular and scopes.get("annotation.manage_cash_journal") == "all"
    create = view and (legacy or granular and scopes.get("annotation.create_cash_entry") == "all")
    allocate = view and (
        legacy or granular and scopes.get("annotation.allocate_cash_entry") == "all"
    )
    return {
        "annotation.view_cash_journal": view,
        "annotation.create_cash_entry": create,
        "annotation.allocate_cash_entry": allocate,
        # Aggregate navigation only; never authorize a mutation using this flag.
        "annotation.manage_cash_journal": allocate,
    }


def require_cash_permission(actor, write=False, *, operation=None):
    from modules.iam.services import require_finance_workspace

    finance = require_finance_workspace(actor)
    if finance.granular:
        scopes = finance.scopes
    else:
        scopes = project_authorization_summary(
            actor,
            permission_codes=("annotation.view_cash_journal", "annotation.manage_cash_journal"),
        )["scopes"]
    operations = cash_operation_capabilities(scopes, granular=finance.granular)
    code = {
        "create": "annotation.create_cash_entry",
        "allocate": "annotation.allocate_cash_entry",
    }.get(operation)
    if not write:
        code = "annotation.view_cash_journal"
    if not code or not operations[code]:
        raise PermissionDenied


def _can_supervise(auth):
    read = _permission_parts(
        auth, ("view_operating_reports", "view_operating_finance"), ("view_project",)
    )
    comment = _permission_parts(auth, ("comment_operating_reports",), ("manage_all_projects",))
    return read & comment == {"self", "other"}


def require_operating_supervision(actor):
    if not _can_supervise(authorization(actor)):
        raise PermissionDenied


def capabilities(actor, *, auth=None):
    auth = auth or authorization(actor)
    from ..finance_capabilities import finance_capabilities

    return finance_capabilities(actor, operating_flags(actor, auth=auth), scopes=auth["scopes"])


def operating_flags(actor, *, auth=None):
    """Operating-only flags; finance menu and field capabilities never change these keys."""
    auth = auth or authorization(actor)
    read_parts = _permission_parts(
        auth, ("view_operating_reports", "view_operating_finance"), ("view_project",)
    )
    scope = (
        "all"
        if read_parts == {"self", "other"}
        else "self"
        if read_parts == {"self"}
        else "all_except_self"
        if read_parts
        else "none"
    )
    if scope != "all" and any(
        "weekly_read" in actions for actions in auth.get("member_permissions", {}).values()
    ):
        expanded = visible_operating_projects(actor, auth=auth, member_actions=("weekly_read",))
        if expanded.exclude(read_filter(auth)).exists():
            scope = "member"
    submit = bool(
        read_parts & _permission_parts(auth, ("submit_operating_reports",), ("change_project",))
    )
    comment = bool(
        read_parts
        & _permission_parts(auth, ("comment_operating_reports",), ("manage_all_projects",))
    )
    start, end = current_week()
    cash_operations = cash_operation_capabilities(auth["scopes"], granular=auth["granular"])
    source_operations = source_operation_capabilities(auth)
    result = {
        **source_operations,
        "can_create_cash": cash_operations["annotation.create_cash_entry"],
        "can_allocate_cash": cash_operations["annotation.allocate_cash_entry"],
        "can_view": scope != "none",
        "can_submit": scope != "none" and submit,
        "can_comment": scope != "none" and comment,
        "can_supervise": _can_supervise(auth),
        "is_finance": _scope(auth, "view_operating_finance") == "all",
        "can_manage_sources": any(source_operations.values()),
        "can_view_cash": cash_operations["annotation.view_cash_journal"],
        "can_manage_cash": cash_operations["annotation.manage_cash_journal"],
        "scope": scope,
        "current_week_start": start,
        "current_week_end": end,
    }
    return result
