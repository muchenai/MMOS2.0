"""Finite human cost DTOs; internal timelines and rate resolvers stay raw."""

from functools import wraps

from django.core.exceptions import PermissionDenied

from modules.iam.services import (
    authorization_read_scope,
    finance_field_access,
    require_finance_fields,
    require_finance_workspace,
)

ALIASES = {
    "month": "effective_month",
    "hourly_cost_display": "hourly_cost",
    "position_id": "position_name",
    "actor_id": "actor_name",
    "original_file_id": "original_file",
    "original_name": "original_file",
    "submitted_file_id": "submitted_file",
    "start": "interval_start",
    "end": "interval_end",
}
TECHNICAL = {
    "row": ("id", "company_id", "company_name", "version", "restores_id"),
    "snapshot": ("id", "version", "restores_id"),
    "command": ("operation", "mode", "expected_version"),
    "change": (
        "change_id",
        "company_id",
        "before_version",
        "after_version",
        "recalculation_status",
        "recalculation_generation",
        "recalculation_error_code",
        "created_at",
    ),
    "group": ("before_version", "error"),
    "interval": (),
    "impact": (),
    "archive": ("id", "created_at", "archive_id"),
    "import": (
        "preview",
        "created_count",
        "unchanged_count",
        "missing_count",
        "total_count",
        "digest",
        "archive_id",
    ),
    "preview": ("digest",),
}
FIELDS = {
    "row": (
        "position_name",
        "position_code",
        "position_id",
        "effective_month",
        "month",
        "daily_cost",
        "hourly_cost",
        "hourly_cost_display",
        "status",
        "source_reference",
        "is_carried",
        "change_kind",
    ),
    "snapshot": (
        "month",
        "daily_cost",
        "change_kind",
        "change_reference",
        "deleted_at",
        "position_name",
        "source_reference",
        "restores_month",
    ),
    "command": ("position_id", "month", "daily_cost"),
    "change": ("position_id", "actor_id", "actor_name"),
    "group": ("position_id",),
    "interval": ("start", "end"),
    "impact": (
        "affected_project_count",
        "saved_report_count",
        "unsubmitted_week_count",
        "blocked_source_count",
    ),
    "archive": ("original_name", "actor_name", "original_file_id", "submitted_file_id"),
    "import": ("original_file_id", "submitted_file_id", "original_name"),
    "preview": (),
}
CHILDREN = {
    "preview": {"commands": "command", "groups": "group"},
    "group": {
        "before": "snapshot",
        "after": "snapshot",
        "intervals": "interval",
        "impact": "impact",
    },
    "change": {
        "commands": "command",
        "before": "snapshot",
        "after": "snapshot",
        "intervals": "interval",
    },
}


def cost_dto(raw, kind, access):
    result = {key: raw[key] for key in TECHNICAL[kind] if key in raw}
    for key in FIELDS[kind]:
        if key not in raw:
            continue
        field = ALIASES.get(key, key)
        allowed = access[field]["read"] == "full"
        if field in {"original_file", "submitted_file"}:
            allowed &= access[field]["exportable"]
        result[key] = raw[key] if allowed else None
    for key, child_kind in CHILDREN.get(kind, {}).items():
        value = raw.get(key)
        result[key] = (
            [cost_dto(item, child_kind, access) for item in value]
            if isinstance(value, list)
            else cost_dto(value, child_kind, access)
            if isinstance(value, dict)
            else None
        )
    if kind == "change":
        result["recalculation_summary"] = {}  # Job internals are not a financial schema.
    return {**result, "field_access": access}


def cost_response(kind, *, page=False, read_only=False):
    """Project position-cost DTOs through the actor's finance field access.

    ``read_only`` calls run in one authorization read scope, so the finance context and
    field access are built once per call. Never set it on a command that locks or writes.
    """

    def decorate(function):
        @wraps(function)
        def execute(actor, *args, **kwargs):
            context = require_finance_workspace(actor)
            access = finance_field_access(actor, "position_cost", context=context)
            for query, field in (
                ("search", "position_name"),
                ("position_name", "position_name"),
                ("month", "effective_month"),
            ):
                if kwargs.get(query) and access[field]["read"] != "full":
                    raise PermissionDenied
            raw = function(actor, *args, **kwargs)
            if not read_only:
                # Commands lock and write; project with the access that holds afterwards.
                access = finance_field_access(actor, "position_cost")
            if page:
                return {
                    **{key: raw[key] for key in ("total", "offset", "limit", "mode") if key in raw},
                    **(
                        {
                            "month": raw["month"]
                            if access["effective_month"]["read"] == "full"
                            else None
                        }
                        if "month" in raw
                        else {}
                    ),
                    "items": [cost_dto(item, kind, access) for item in raw["items"]],
                    "field_access": access,
                }
            return cost_dto(raw, kind, access)

        return authorization_read_scope(execute) if read_only else execute

    return decorate


def require_cost_input(actor, fields=("position_name", "effective_month", "daily_cost")):
    require_finance_fields(actor, "position_cost", fields)


def require_cost_original(actor, purpose):
    field = "original_file" if purpose == "POSITION_COST_IMPORT_SOURCE" else "submitted_file"
    require_finance_fields(actor, "position_cost", (field,), action="export")


def cost_order(actor, *, timeline=False):
    access = finance_field_access(actor, "position_cost")
    if access["position_name"]["read"] != "full" or (
        timeline and access["effective_month"]["read"] != "full"
    ):
        return ("pk",)
    return ("position_name", "-effective_month", "pk") if timeline else ("position_name", "pk")
