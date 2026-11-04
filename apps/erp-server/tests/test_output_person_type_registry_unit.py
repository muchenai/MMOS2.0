"""Matching is pure: frozen snapshots require no database or Django identity access."""

from modules.annotation.use_cases.output_person_type_registry import (
    normalize_type_alias,
    resolve_type,
)


def test_registry_resolution_is_full_trimmed_casefold_match():
    item = {"id": 7, "name": "供应商", "aliases": ["Vendor A"], "enabled": True}
    snapshot = {"version": 3, "types": [item]}
    assert resolve_type("  VENDOR A  ", snapshot) == item
    assert resolve_type("vendor", snapshot) is None
    assert resolve_type("vendor  a", snapshot) is None
    assert resolve_type(None, snapshot) is None
    assert resolve_type(" ", snapshot) is None
    assert normalize_type_alias("  Straẞe  ") == "strasse"


def test_disabled_types_require_explicit_historical_lookup():
    item = {"id": 7, "name": "供应商", "aliases": [], "enabled": False}
    snapshot = {"version": 4, "types": [item]}
    assert resolve_type("供应商", snapshot) is None
    assert resolve_type("供应商", snapshot, include_disabled=True) == item


def test_settings_read_scope_unions_complementary_denies(monkeypatch):
    from modules.annotation.use_cases import output_person_type_settings as service

    monkeypatch.setattr(service, "business_permissions_enabled", lambda: False)
    monkeypatch.setattr(
        service,
        "project_authorization_summary",
        lambda *args, **kwargs: {
            "scopes": {service.VIEW: "all"},
            "denied_scopes": {service.VIEW: ["self", "all_except_self"]},
        },
    )
    assert service.person_type_permissions(None) == {"can_view": False, "can_manage": False}
