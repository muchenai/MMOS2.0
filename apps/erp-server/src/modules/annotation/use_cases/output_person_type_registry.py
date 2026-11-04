"""Capture once; resolve many facts against an immutable, query-free dictionary."""

from copy import deepcopy

from ..models import OutputPersonTypeRegistry, OutputPersonTypeRegistryRevision


def normalize_type_alias(value):
    return value.strip().casefold() if isinstance(value, str) else ""


def registry_snapshot():
    # One SQL statement avoids a version/revision race without locking a GET.
    return deepcopy(
        OutputPersonTypeRegistryRevision.objects.get(
            version=OutputPersonTypeRegistry.objects.filter(pk=1).values("version")[:1]
        ).snapshot
    )


def resolve_type(value, snapshot, *, include_disabled=False):
    normalized = normalize_type_alias(value)
    if not normalized:
        return None
    for item in snapshot["types"]:
        if (include_disabled or item["enabled"]) and normalized in {
            normalize_type_alias(item["name"]),
            *(normalize_type_alias(alias) for alias in item["aliases"]),
        }:
            return item
    return None


def billing_type_options():
    return [
        {"value": item["billing_key"], "label": item["name"], "enabled": item["enabled"]}
        for item in registry_snapshot()["types"]
    ]
