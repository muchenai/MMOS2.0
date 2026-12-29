"""Fresh request-local IAM decisions; callers retain all domain object checks."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from types import MappingProxyType

from django.core.exceptions import PermissionDenied

from ..finance_field_catalog import FINANCE_FIELDS, FINANCE_WORKSPACE, requires_finance_workspace
from ..models import User
from ..read_scope import memoized_immutable_read
from .active_users import active_user
from .business_authorization import business_authorization_summary, business_permissions_enabled


@dataclass(frozen=True)
class FinanceAuthorization:
    """Use within one service call only; recreate after locks or between requests."""

    actor_id: int | None
    granular: bool
    valid_actor: bool
    person_id: int | None
    scopes: Mapping[str, str]


@memoized_immutable_read
def finance_authorization(actor) -> FinanceAuthorization:
    granular = business_permissions_enabled()
    # Do not accept caller-supplied flags, duck-typed IDs, or integration users.
    user = None
    if isinstance(actor, User) and actor.pk is not None and not actor._state.adding:
        user = active_user(actor, exclude_access_ended=True)
    summary = business_authorization_summary(user, granular=True) if granular and user else {}
    valid = bool(user and (not granular or user.is_superuser or summary.get("person_id")))
    return FinanceAuthorization(
        actor_id=user.pk if user else None,
        granular=granular,
        valid_actor=valid,
        person_id=summary.get("person_id"),
        scopes=MappingProxyType(dict(summary.get("scopes", {}))),
    )


def _context(actor, context):
    if context is None:
        return finance_authorization(actor)
    if (
        not isinstance(context, FinanceAuthorization)
        or not isinstance(actor, User)
        or actor._state.adding
        or actor.pk != context.actor_id
    ):
        return FinanceAuthorization(None, True, False, None, MappingProxyType({}))
    return context


def _scope_allows(context, code, owner_person_id=None):
    scope = context.scopes.get(code, "none")
    if scope == "all":
        return True
    # Unknown ownership is not a functional-capability query. In particular,
    # all minus self cannot prove that the unknown record is not the actor's.
    if owner_person_id is None or context.person_id is None:
        return False
    own = owner_person_id == context.person_id
    return scope == "self" and own or scope == "all_except_self" and not own


def finance_workspace_allowed(actor, *, context=None) -> bool:
    context = _context(actor, context)
    return bool(
        context.valid_actor and (not context.granular or _scope_allows(context, FINANCE_WORKSPACE))
    )


def require_finance_workspace(actor, *, context=None) -> FinanceAuthorization:
    context = _context(actor, context)
    if not finance_workspace_allowed(actor, context=context):
        raise PermissionDenied("无财务模块访问权限")
    return context


def require_finance_resource(actor, resource, *, context=None) -> FinanceAuthorization:
    """Customer records share field controls, but have their own business operations."""
    if requires_finance_workspace(resource):
        return require_finance_workspace(actor, context=context)
    context = _context(actor, context)
    if not context.valid_actor:
        raise PermissionDenied
    return context


def finance_field_access(actor, resource, *, owner_person_id=None, context=None) -> dict:
    context = _context(actor, context)
    definitions = FINANCE_FIELDS.get(resource, {})
    workspace = (
        finance_workspace_allowed(actor, context=context)
        if requires_finance_workspace(resource)
        else context.valid_actor
    )
    manual_fields = resource in {"cash_balance", "bank"}

    @cache
    def current():
        # Only manual legacy fields consult Django grants; read the user once, on demand.
        return User.objects.filter(pk=context.actor_id).first()

    def legacy_allowed(field, action="view"):
        manual = manual_fields or (
            resource == "cash"
            and field.key
            in {
                "balance_before",
                "inclusion_state",
                "recorded_actor",
                "bank_account_id",
                "account_label",
                "account_balance",
                "transfer_id",
                "transfer_status",
                "bank_import_batch_id",
                "bank_import_row_id",
            }
        )
        if not manual:
            return True
        user = current()
        return bool(user and user.has_perm(field.code(action)))

    full_grants = {
        key: workspace
        and (
            not context.granular
            and legacy_allowed(field)
            or context.granular
            and _scope_allows(context, field.code(), owner_person_id)
        )
        for key, field in definitions.items()
    }
    reads = {}

    def read(key):
        if key in reads:
            return reads[key]
        field = definitions[key]
        result = "hidden"
        if workspace:
            if not context.granular:
                result = (
                    "full"
                    if legacy_allowed(field)
                    and all(read(dependency) == "full" for dependency in field.dependencies)
                    else "masked"
                    if resource == "bank"
                    and "mask" in field.actions
                    and legacy_allowed(field, "mask")
                    else "hidden"
                )
            elif all(read(dependency) == "full" for dependency in field.dependencies):
                if full_grants[key] and all(
                    full_grants[dependency] for dependency in field.full_grant_dependencies
                ):
                    result = "full"
                elif "mask" in field.actions and _scope_allows(
                    context, field.code("mask"), owner_person_id
                ):
                    result = "masked"
        reads[key] = result
        return result

    def action_allowed(field, action):
        return (
            action in field.actions
            and read(field.key) == "full"
            and (
                not context.granular
                and legacy_allowed(field, action)
                or context.granular
                and _scope_allows(context, field.code(action), owner_person_id)
            )
        )

    return {
        key: {
            "read": read(key),
            "editable": action_allowed(field, "edit"),
            "exportable": action_allowed(field, "export")
            and all(read(dependency) == "full" for dependency in field.original_dependencies),
        }
        for key, field in definitions.items()
    }


def require_finance_fields(
    actor, resource, fields, *, action="edit", owner_person_id=None, context=None
):
    context = require_finance_resource(actor, resource, context=context)
    if resource not in FINANCE_FIELDS or action not in {"view", "mask", "edit", "export"}:
        raise PermissionDenied("未知财务字段或操作")
    access = finance_field_access(actor, resource, owner_person_id=owner_person_id, context=context)
    for key in fields:
        item = access.get(key)
        allowed = (
            item
            and action in FINANCE_FIELDS[resource][key].actions
            and {
                "view": item["read"] == "full",
                "mask": item["read"] in {"masked", "full"},
                "edit": item["editable"],
                "export": item["exportable"],
            }[action]
        )
        if not allowed:
            raise PermissionDenied("无财务字段操作权限")
