"""Finite contract source slots share the list and original-access decisions."""

from modules.iam.finance_field_catalog import CONTRACT_FIELD_KEYS, FINANCE_FIELDS
from modules.iam.services import mask_finance_value


def contract_value(access, key, value):
    decision = access[key]
    if decision["read"] == "masked":
        return mask_finance_value("contract", key, value)
    if decision["read"] != "full":
        return None
    if "export" in FINANCE_FIELDS["contract"][key].actions and not decision["exportable"]:
        return None
    return value


def project_contract(result, access):
    result = dict(result)
    aliases = {"source_updated_at": "updated_at"}
    for key in result.keys() & (set(access) | set(aliases)):
        result[key] = contract_value(access, aliases.get(key, key), result[key])
    if "values" in result:
        result["values"] = {
            name: contract_value(access, key, result["values"].get(name))
            for name, key in CONTRACT_FIELD_KEYS.items()
        }
        result["field_status"] = {
            name: result["field_status"].get(name) if access[key]["read"] == "full" else None
            for name, key in CONTRACT_FIELD_KEYS.items()
        }
    return {**result, "field_access": access}
