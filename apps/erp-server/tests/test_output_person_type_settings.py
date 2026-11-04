"""Versioned registry behavior and independent configuration authority."""

import importlib

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import models
from modules.iam.models import User

pytestmark = pytest.mark.django_db
CONFIGURE = "annotation.configure_output_person_types"
SEEDS = {
    "智数",
    "方案一",
    "方案二",
    "台湾晶赞",
    "Kol嫉俗-方案2",
    "成都爱智",
    "博智领才",
    "洛阳拓启",
    "大地",
    "学校",
    "旌渝",
    "兼职",
    "外包",
}


def registry():
    assert hasattr(models, "OutputPersonType"), "versioned registry models are missing"
    return importlib.import_module("modules.annotation.use_cases.output_person_type_registry")


def settings_service():
    registry()
    return importlib.import_module("modules.annotation.use_cases.output_person_type_settings")


@pytest.fixture
def admin():
    return User.objects.create(username="registry-admin", is_superuser=True)


def create(admin, **overrides):
    data = dict(
        name="新供应商",
        aliases=[" New Supplier "],
        enabled=True,
        notes="",
        registry_version=registry().registry_snapshot()["version"],
    )
    data.update(overrides)
    return settings_service().create_output_person_type(admin, **data)


def update(admin, row, **changes):
    data = {key: row[key] for key in ("name", "aliases", "enabled", "notes", "version")}
    data.update(registry_version=registry().registry_snapshot()["version"])
    data.update(changes)
    return settings_service().update_output_person_type(admin, row["id"], **data)


def test_seeded_registry_and_normalization_are_read_only(django_assert_num_queries):
    r = registry()
    snapshot = r.registry_snapshot()
    assert snapshot["version"] == 1
    assert {t["billing_key"] for t in snapshot["types"]} == SEEDS
    assert models.OutputPersonTypeRegistryRevision.objects.count() == 1
    assert r.normalize_type_alias("  Ab C  ") == "ab c"
    assert r.resolve_type(" kol嫉俗-方案2 ", snapshot)["billing_key"] == "Kol嫉俗-方案2"
    with django_assert_num_queries(0):
        assert r.resolve_type("智数", snapshot)["name"] == "智数"


@pytest.mark.parametrize(
    "name,aliases",
    [
        (" Internal ", []),
        ("新增", ["外部"]),
        ("新增", ["智数"]),
        ("新增", ["A", " a "]),
        ("", []),
        ("n" * 65, []),
        ("新增", ["a" * 129]),
    ],
)
def test_invalid_or_reserved_aliases_are_atomic(admin, name, aliases):
    service = settings_service()
    before = registry().registry_snapshot()
    with pytest.raises(HttpError) as error:
        service.create_output_person_type(
            admin,
            name=name,
            aliases=aliases,
            enabled=True,
            notes="",
            registry_version=before["version"],
        )
    assert error.value.status_code in (409, 422)
    assert registry().registry_snapshot() == before


def test_rename_preserves_billing_key_old_alias_and_immutable_revision(admin):
    row = create(admin)
    r = registry()
    frozen = r.registry_snapshot()
    renamed = update(admin, row, name="改名", aliases=[])
    current = r.registry_snapshot()
    assert renamed["billing_key"] == row["billing_key"] == row["code"]
    assert r.resolve_type("新供应商", current)["id"] == row["id"]
    assert r.resolve_type("new supplier", current) is None
    assert (
        models.OutputPersonTypeRegistryRevision.objects.get(version=frozen["version"]).snapshot
        == frozen
    )
    with pytest.raises(HttpError):
        settings_service().create_output_person_type(
            admin,
            name="别家",
            aliases=["NEW SUPPLIER"],
            enabled=True,
            notes="",
            registry_version=current["version"],
        )


def test_optimistic_versions_and_enable_state(admin):
    row = create(admin)
    initial = registry().registry_snapshot()
    disabled = update(admin, row, enabled=False)
    current = registry().registry_snapshot()
    assert registry().resolve_type(row["name"], current) is None
    assert registry().resolve_type(row["name"], current, include_disabled=True)["id"] == row["id"]
    for changes in ({"version": row["version"]}, {"registry_version": initial["version"]}):
        with pytest.raises(HttpError) as error:
            update(admin, disabled, **changes)
        assert error.value.status_code == 409
        assert registry().registry_snapshot() == current
    update(admin, disabled, enabled=True)
    assert registry().resolve_type(row["name"], registry().registry_snapshot())


@pytest.mark.parametrize("granular", [False, True])
def test_viewer_cannot_manage_and_explicit_deny_is_honored(settings, granular):
    actor, person = create_ready_actor(settings, suffix=f"registry-{granular}")
    if granular:
        activate_granular_permissions()
        grant_operation(person, "annotation.view_project_output", "self")
    else:
        from django.contrib.auth.models import Permission

        actor.user_permissions.add(
            Permission.objects.get(codename="change_project", content_type__app_label="annotation")
        )
    s = settings_service()
    assert s.person_type_permissions(actor) == {"can_view": True, "can_manage": False}
    assert s.list_output_person_types(actor)["total"] == 13
    with pytest.raises(PermissionDenied):
        create(actor)
    grant_operation(person, CONFIGURE)
    assert s.person_type_permissions(actor)["can_manage"]
    grant_operation(person, CONFIGURE, effect="deny")
    assert not s.person_type_permissions(actor)["can_manage"]
    with pytest.raises(PermissionDenied):
        create(actor)


def test_inactive_stale_superuser_is_denied(admin):
    s = settings_service()
    assert s.person_type_permissions(admin)["can_manage"]
    User.objects.filter(pk=admin.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        s.list_output_person_types(admin)


def test_report_calculation_archive_model_exists():
    assert hasattr(models, "OperatingReportCalculationSnapshot"), (
        "successful calculation archive is missing"
    )


def test_pm_explicit_output_read_deny_does_not_use_legacy_fallback(settings):
    actor, person = create_ready_actor(settings, suffix="registry-read-deny")
    from django.contrib.auth.models import Permission

    actor.user_permissions.add(
        Permission.objects.get(codename="change_project", content_type__app_label="annotation")
    )
    grant_operation(person, "annotation.view_project_output", "all", effect="deny")
    assert settings_service().person_type_permissions(actor) == {
        "can_view": False,
        "can_manage": False,
    }
    grant_operation(person, CONFIGURE)
    assert settings_service().person_type_permissions(actor) == {
        "can_view": True,
        "can_manage": True,
    }


def test_granular_project_manager_cannot_bypass_configure_deny(settings):
    actor, person = create_ready_actor(settings, suffix="registry-config-deny")
    grant_operation(person, "annotation.manage_all_projects")
    grant_operation(person, CONFIGURE)
    grant_operation(person, CONFIGURE, effect="deny")
    activate_granular_permissions()
    assert not settings_service().person_type_permissions(actor)["can_manage"]


def test_list_editor_name_queries_are_batched(admin):
    s = settings_service()
    for index in range(7):
        create(admin, name=f"预算供应商{index}", aliases=[])
    models.OutputPersonType.objects.update(updated_by=admin)
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as one:
        s.list_output_person_types(admin, limit=1)
    with CaptureQueriesContext(connection) as many:
        page = s.list_output_person_types(admin, limit=20)
    assert len(page["items"]) == 20
    assert len(many) == len(one)


def test_stale_create_does_not_mutate_types_aliases_revision_or_audit(admin):
    from modules.audit.models import BusinessOperation

    stale_version = registry().registry_snapshot()["version"]
    create(admin)
    counts = (
        models.OutputPersonType.objects.count(),
        models.OutputPersonTypeAlias.objects.count(),
        models.OutputPersonTypeRegistryRevision.objects.count(),
        BusinessOperation.objects.count(),
    )
    with pytest.raises(HttpError) as error:
        create(admin, name="并发第二家", aliases=[], registry_version=stale_version)
    assert error.value.status_code == 409
    assert counts == (
        models.OutputPersonType.objects.count(),
        models.OutputPersonTypeAlias.objects.count(),
        models.OutputPersonTypeRegistryRevision.objects.count(),
        BusinessOperation.objects.count(),
    )


def test_removed_alias_can_only_be_reactivated_by_original_type(admin):
    item = create(admin)
    removed = update(admin, item, aliases=[])
    assert not models.OutputPersonTypeAlias.objects.get(normalized="new supplier").enabled
    enabled = update(admin, removed, aliases=["NEW SUPPLIER"])
    assert (
        registry().resolve_type("new supplier", registry().registry_snapshot())["id"]
        == enabled["id"]
    )


def test_get_only_reads_and_filters_search_and_status(admin):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    item = create(admin)
    update(admin, item, enabled=False)
    with CaptureQueriesContext(connection) as captured:
        page = settings_service().list_output_person_types(
            admin, search="supplier", status="disabled"
        )
    assert page["total"] == 1
    assert page["items"][0]["id"] == item["id"]
    assert not any(
        query["sql"].lstrip().split()[0] in {"INSERT", "UPDATE", "DELETE"} for query in captured
    )


def test_registry_revisions_reject_database_mutations():
    from django.db import DatabaseError, transaction

    registry()
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic():
        models.OutputPersonTypeRegistryRevision.objects.filter(version=1).update(snapshot={})


def test_configuration_permission_has_no_automatic_grants():
    from django.contrib.auth.models import Permission

    registry()
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="configure_output_person_types"
    )
    assert not permission.user_set.exists()
    assert not permission.group_set.exists()
