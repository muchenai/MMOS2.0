"""Fresh action permissions and finite bank facts."""

from contextvars import ContextVar
from copy import deepcopy
from functools import wraps

from django.core.exceptions import PermissionDenied

from modules.iam.models import User
from modules.iam.services import (
    authorization_read_scope,
    business_permission_dependencies,
    finance_field_access,
    mask_finance_value,
    require_finance_fields,
    require_finance_workspace,
)

ALIASES = {
    "view": "view_bank_accounts",
    "import": "import_bank_statements",
    "post": "post_bank_statements",
    "match": "match_bank_statements",
    "cancel": "cancel_bank_imports",
    "source": "view_bank_sources",
    "manage": "manage_bank_accounts",
    "reconcile": "reconcile_bank_accounts",
    "transfer": "manage_bank_transfers",
}
JOURNAL_VIEW = "annotation.view_cash_journal"


_bank_read_cache = ContextVar("bank_read_permissions", default=None)


def bank_read_scope(function):
    """Cache only within an explicit read; never wrap a write command."""

    @wraps(function)
    @authorization_read_scope
    def wrapped(*args, **kwargs):
        token = _bank_read_cache.set({})
        try:
            return function(*args, **kwargs)
        finally:
            _bank_read_cache.reset(token)

    return wrapped


def _read_value(key, calculate):
    cache = _bank_read_cache.get()
    if cache is None:
        return calculate()
    if key not in cache:
        cache[key] = calculate()
    return deepcopy(cache[key])


def allowed(actor, action):
    return _read_value(("action", actor.pk, action), lambda: _allowed(actor, action))


def _allowed(actor, action):
    context = require_finance_workspace(actor)
    code = "annotation." + ALIASES.get(action, action).removeprefix("annotation.")
    granted = (
        context.scopes.get(code) == "all"
        if context.granular
        else User.objects.get(pk=actor.pk).has_perm(code)
    )
    if granted and JOURNAL_VIEW in business_permission_dependencies(code):
        # Imports are entered from, and write to, the cash journal in both permission modes.
        from ..operations.access import require_cash_permission

        try:
            require_cash_permission(actor)
        except PermissionDenied:
            return False
    return granted


def require_bank_action(actor, action):
    if not allowed(actor, action):
        raise PermissionDenied("无银行账户操作权限")
    return actor


def access(actor):
    return _read_value(("fields", actor.pk), lambda: finance_field_access(actor, "bank"))


def project(actor, value):
    fields = access(actor)
    technical = {"id", "version", "opening_version", "created_at", "account_id", "is_stale"}
    result = {key: val for key, val in value.items() if key in technical}
    for key, val in value.items():
        if key in fields:
            mode = fields[key]["read"]
            result[key] = (
                val
                if mode == "full"
                else mask_finance_value("bank", key, val)
                if mode == "masked"
                else None
            )
    result["field_access"] = fields
    return result


def require_fields(actor, keys, *, action="edit"):
    require_finance_fields(actor, "bank", tuple(keys), action=action)
