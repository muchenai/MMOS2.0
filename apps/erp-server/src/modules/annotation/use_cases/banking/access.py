"""Fresh action permissions and finite bank facts."""

from django.core.exceptions import PermissionDenied

from modules.iam.models import User
from modules.iam.services import (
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


def allowed(actor, action):
    context = require_finance_workspace(actor)
    code = "annotation." + ALIASES.get(action, action).removeprefix("annotation.")
    return (
        context.scopes.get(code) == "all"
        if context.granular
        else User.objects.get(pk=actor.pk).has_perm(code)
    )


def require_bank_action(actor, action):
    if not allowed(actor, action):
        raise PermissionDenied("无银行账户操作权限")
    return actor


def access(actor):
    return finance_field_access(actor, "bank")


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
