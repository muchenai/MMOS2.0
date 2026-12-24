"""Single FeishuPersonMapping writer, its callers, and the login drift report."""

import ast
import json
import logging
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection

from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity, User, UserPersonLink
from modules.integration import services
from modules.integration.models import FeishuPersonMapping
from modules.integration.tests.test_sso_person_mapping import (
    _create_internal_person,
    _setup_company_and_sync,
)
from modules.integration.use_cases.person_mapping_store import (
    PersonMappingConflict,
    upsert_person_mapping,
)

pytestmark = pytest.mark.django_db

APP, TENANT = "store-app", "tenant-store"


@pytest.fixture
def env(settings):
    return _setup_company_and_sync(settings, app_id=APP, tenant_key=TENANT)


@pytest.fixture
def actor():
    return User.objects.create(username="mapping-store-actor")


def _login_identity(person, open_id, **extra):
    user = User.objects.create(username=f"login-{person.employee_no}")
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    FeishuIdentity.objects.create(
        user=user,
        app_id=APP,
        tenant_key=TENANT,
        open_id=open_id,
        employee_no=person.employee_no,
        **extra,
    )
    return user


def _unlinked_identity(username, open_id, employee_no, **extra):
    return FeishuIdentity.objects.create(
        user=User.objects.create(username=username),
        app_id=APP,
        tenant_key=TENANT,
        open_id=open_id,
        employee_no=employee_no,
        **extra,
    )


def _mapping(env, person, open_id, **ids):
    return FeishuPersonMapping.objects.create(
        app_id=APP,
        tenant=env.tenant,
        person=person,
        open_id=open_id,
        employee_no_snapshot=person.employee_no,
        **ids,
    )


def _upsert(actor, env, person, open_id, *, expected_version=None, **ids):
    return upsert_person_mapping(
        actor,
        env.sync,
        person,
        open_id=open_id,
        user_id=ids.get("user_id"),
        union_id=ids.get("union_id"),
        expected_version=expected_version,
    )


def test_upsert_creates_replaces_and_audits_with_optimistic_version(env, actor):
    person = _create_internal_person(env, employee_no="MCS0001")

    row = _upsert(actor, env, person, "ou_store_1", user_id="uid_store_1")
    assert (row.version, row.employee_no_snapshot, row.union_id) == (1, "MCS0001", None)
    created = BusinessOperation.objects.get(action="feishu_mapping.saved", object_id=row.pk)
    assert created.before == {}
    assert "ou_store_1" not in json.dumps(created.after)

    row = _upsert(actor, env, person, "ou_store_1b", expected_version=1, union_id="on_1")
    row.refresh_from_db()
    assert (row.version, row.open_id, row.user_id, row.union_id) == (2, "ou_store_1b", None, "on_1")
    audits = BusinessOperation.objects.filter(object_type="feishu_person_mapping", object_id=row.pk)
    assert audits.count() == 2

    with pytest.raises(PersonMappingConflict) as stale:
        _upsert(actor, env, person, "ou_store_1c", expected_version=1)
    assert (stale.value.status_code, stale.value.code) == (409, "mapping_changed")

    other = _create_internal_person(env, employee_no="MCS0002")
    with pytest.raises(PersonMappingConflict) as missing:
        _upsert(actor, env, other, "ou_store_2", expected_version=3)
    assert missing.value.code == "mapping_missing"
    assert not FeishuPersonMapping.objects.filter(person=other).exists()


def test_upsert_enforces_login_identity_and_occupied_ids(env, actor):
    bound = _create_internal_person(env, employee_no="MCS0011")
    _login_identity(bound, "ou_login_11", feishu_user_id="uid_11")

    with pytest.raises(PersonMappingConflict) as mismatch:
        _upsert(actor, env, bound, "ou_not_the_login")
    assert (mismatch.value.status_code, mismatch.value.code) == (409, "identity_mismatch")
    with pytest.raises(PersonMappingConflict) as stable:
        _upsert(actor, env, bound, "ou_login_11", user_id="uid_other")
    assert stable.value.code == "stable_id_mismatch"
    assert _upsert(actor, env, bound, "ou_login_11", user_id="uid_11").version == 1

    free = _create_internal_person(env, employee_no="MCS0012")
    _upsert(actor, env, free, "ou_free_12")
    rival = _create_internal_person(env, employee_no="MCS0013")
    with pytest.raises(PersonMappingConflict) as occupied:
        _upsert(actor, env, rival, "ou_free_12")
    assert (occupied.value.status_code, occupied.value.code) == (409, "external_id_occupied")
    # The failed insert rolled back to its savepoint; the outer transaction stays usable.
    assert not FeishuPersonMapping.objects.filter(person=rival).exists()


def test_sso_fill_is_refused_when_stored_user_id_belongs_to_another_login(env):
    """The store validates the merged row, so a stored user_id claimed by another login
    identity now blocks the SSO fill instead of being carried forward."""
    person = _create_internal_person(env, employee_no="MCS0051")
    _login_identity(person, "ou_51", union_id="on_51")
    mapping = _mapping(env, person, "ou_51", user_id="uid_shared")
    _unlinked_identity("rival-52", "ou_52", "MCS0052", feishu_user_id="uid_shared")

    result = services.sync_person_mapping_from_sso(person.pk)

    assert (result.status, result.reason, result.mapping_id) == (
        "conflict",
        "identity_validation_conflict",
        mapping.pk,
    )
    mapping.refresh_from_db()
    assert (mapping.version, mapping.union_id) == (1, None)


def test_historical_link_is_written_through_the_store(env, actor, settings):
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": TENANT}
    person = _create_internal_person(env, employee_no="MCS0021")
    evidence = {
        "feishu_app_id": APP,
        "feishu_open_id": "ou_hist_21",
        "feishu_user_id": "uid_hist_21",
        "feishu_union_id": None,
    }

    services.link_verified_feishu_mapping(person, evidence, actor=actor)

    mapping = FeishuPersonMapping.objects.get(person=person, app_id=APP)
    assert (mapping.open_id, mapping.user_id, mapping.version) == ("ou_hist_21", "uid_hist_21", 1)
    operation = BusinessOperation.objects.get(object_id=mapping.pk, action="feishu_mapping.saved")
    assert operation.actor_id == actor.pk
    assert operation.reason == "已核验的历史人员补录关联飞书账号"


def test_historical_link_skips_login_identity_conflict_without_leaking_ids(
    env, actor, settings, caplog
):
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": TENANT}
    person = _create_internal_person(env, employee_no="MCS0031")
    _login_identity(person, "ou_login_31")
    evidence = {"feishu_app_id": APP, "feishu_open_id": "ou_other_31"}
    caplog.set_level(
        logging.WARNING, logger="modules.integration.use_cases.historical_person_source"
    )

    services.link_verified_feishu_mapping(person, evidence, actor=actor)

    assert not FeishuPersonMapping.objects.filter(person=person).exists()
    assert "reason=identity_mismatch" in caplog.text
    assert "ou_other_31" not in caplog.text and "ou_login_31" not in caplog.text


def test_reconcile_login_mappings_reports_drift_and_store_rejections(env):
    same = _create_internal_person(env, employee_no="MCS0041")
    _login_identity(same, "ou_41", union_id="on_41")
    _mapping(env, same, "ou_41", union_id="on_41")
    drift = _create_internal_person(env, employee_no="MCS0042")
    _login_identity(drift, "ou_42", union_id="on_42")
    _mapping(env, drift, "ou_42", union_id="on_x")
    unmapped = _create_internal_person(env, employee_no="MCS0043")
    _login_identity(unmapped, "ou_43")
    _unlinked_identity("no-person", "ou_44", "MCS0044")
    # An unlinked login identity holds this person's employee number with another open_id:
    # the store would refuse any write, although no identity is linked to the person.
    shadow = _create_internal_person(env, employee_no="MCS0045")
    _mapping(env, shadow, "ou_45")
    _unlinked_identity("shadow-login", "ou_45x", "MCS0045")

    report = services.reconcile_login_mappings()

    assert report["counts"] == {
        "active_identities": 5,
        "identity_without_person_link": 2,
        "linked_without_login_mapping": 1,
        "login_mappings": 3,
        "paired": 2,
        "store_rejects_identity_mismatch": 1,
        "store_rejects_stable_id_mismatch": 1,
        "union_id_differs": 1,
    }
    assert report["consistent"] is False
    assert report["sample_person_ids"] == {
        "linked_without_login_mapping": [unmapped.pk],
        "store_rejects_identity_mismatch": [shadow.pk],
        "store_rejects_stable_id_mismatch": [drift.pk],
        "union_id_differs": [drift.pk],
    }
    out = StringIO()
    call_command("check_feishu_login_mappings", stdout=out)
    assert json.loads(out.getvalue()) == report
    assert "ou_4" not in out.getvalue()


def test_reconcile_reports_consistent_data_as_consistent(env):
    person = _create_internal_person(env, employee_no="MCS0061")
    _login_identity(person, "ou_61", feishu_user_id="uid_61")
    _mapping(env, person, "ou_61", user_id="uid_61")

    report = services.reconcile_login_mappings()

    assert report["consistent"] is True
    assert report["counts"] == {"active_identities": 1, "login_mappings": 1, "paired": 1}


def test_reconcile_counts_inactive_and_cross_person_conflicts(env):
    # An inactive login identity still blocks store writes for its employee number.
    dormant = _create_internal_person(env, employee_no="MCS0071")
    _mapping(env, dormant, "ou_71")
    _unlinked_identity("dormant-login", "ou_71x", "MCS0071", is_active=False)
    # This mapping carries the open_id of another person's login; that person has no mapping.
    owner = _create_internal_person(env, employee_no="MCS0081")
    _login_identity(owner, "ou_80")
    holder = _create_internal_person(env, employee_no="MCS0082")
    _mapping(env, holder, "ou_80")

    report = services.reconcile_login_mappings()

    assert report["counts"] == {
        "active_identities": 1,
        "inactive_identities": 1,
        "linked_without_login_mapping": 1,
        "login_mappings": 2,
        "store_rejects_identity_mismatch": 2,
    }
    assert report["consistent"] is False
    assert report["sample_person_ids"] == {
        "linked_without_login_mapping": [owner.pk],
        "store_rejects_identity_mismatch": [dormant.pk, holder.pk],
    }


@pytest.mark.django_db(transaction=True)
def test_check_command_runs_in_one_read_only_snapshot(monkeypatch):
    from modules.integration.management.commands import check_feishu_login_mappings as command

    def probe(**_kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SHOW transaction_read_only")
            read_only = cursor.fetchone()[0]
            cursor.execute("SHOW transaction_isolation")
            return {"read_only": read_only, "isolation": cursor.fetchone()[0]}

    monkeypatch.setattr(command, "reconcile_login_mappings", probe)
    out = StringIO()
    call_command("check_feishu_login_mappings", stdout=out)
    assert json.loads(out.getvalue()) == {"read_only": "on", "isolation": "repeatable read"}


# --- Static guard: FeishuPersonMapping rows are written only by person_mapping_store ---
#
# Catches calls rooted at the model name (also module-qualified), at its related managers or
# FK attributes, and at names a function binds to such expressions. Known blind spots, which
# need code review instead: rows passed in as parameters or returned by helpers
# (`for row in _source(config): row.save()`), import aliases, module-level querysets,
# async ORM calls (`asave`/`acreate`), reverse `.add()`, `getattr`/`type(row)` and raw SQL.

WRITE_METHODS = {
    "bulk_create",
    "bulk_update",
    "create",
    "delete",
    "get_or_create",
    "save",
    "update",
    "update_or_create",
}
# Model name, related managers (Person.feishu_mappings, FeishuTenant.person_mappings) and the
# foreign keys pointing at it (ApprovalEvidence/ApprovalDisplayMetadata.person_mapping,
# DirectoryAccountReceipt.mapping). Position mappings also use "feishu_mappings"; no module
# writes through that manager or calls a write method on a "mapping" attribute today.
MAPPING_ATTRIBUTES = {
    "FeishuPersonMapping",
    "feishu_mappings",
    "mapping",
    "person_mapping",
    "person_mappings",
}


def _rooted_at_mapping(node, tracked):
    while True:
        if isinstance(node, ast.Attribute):
            if node.attr in MAPPING_ATTRIBUTES:
                return True
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Name):
            return node.id == "FeishuPersonMapping" or node.id in tracked
        else:
            return False


def _bound_names(target):
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _bound_names(element)


def _tracked_names(scope):
    """Names bound inside the scope to an expression rooted at the mapping model."""
    tracked = set()
    while True:
        known = len(tracked)
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign):
                pairs = [(target, node.value) for target in node.targets]
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                pairs = [(node.target, node.iter)]
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                pairs = [(node.optional_vars, node.context_expr)]
            else:
                continue
            for target, value in pairs:
                if _rooted_at_mapping(value, tracked):
                    tracked.update(_bound_names(target))
        if len(tracked) == known:
            return tracked


def _mapping_writes(tree):
    found = set()
    functions = [
        n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    for scope in [tree, *functions]:
        tracked = set() if scope is tree else _tracked_names(scope)
        for node in ast.walk(scope):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (isinstance(func, ast.Name) and func.id == "FeishuPersonMapping") or (
                isinstance(func, ast.Attribute) and func.attr == "FeishuPersonMapping"
            ):
                found.add((node.lineno, "constructor"))
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in WRITE_METHODS
                and _rooted_at_mapping(func.value, tracked)
            ):
                found.add((node.lineno, func.attr))
    return sorted(found)


def test_guard_scanner_finds_every_write_shape_and_ignores_reads():
    writes = """
def writes(person):
    row = FeishuPersonMapping.objects.get(pk=1)
    row.user_id = "x"
    row.save()
    rows = FeishuPersonMapping.objects.filter(person=person)
    rows.update(user_id=None)
    for item in FeishuPersonMapping.objects.all():
        item.delete()
    models.FeishuPersonMapping(app_id="a")
    person.feishu_mappings.create(open_id="b")
    FeishuPersonMapping.objects.bulk_create([])
    receipt.mapping.save()
"""
    reads = """
def reads(person):
    row = FeishuPersonMapping.objects.filter(person=person).first()
    other = FeishuSyncConfig.objects.get(pk=1)
    other.save()
    return list(FeishuPersonMapping.objects.values_list("pk", flat=True)), row.open_id
"""
    assert [kind for _, kind in _mapping_writes(ast.parse(writes))] == [
        "save",
        "update",
        "delete",
        "constructor",
        "create",
        "bulk_create",
        "save",
    ]
    assert _mapping_writes(ast.parse(reads)) == []


def test_feishu_person_mapping_rows_are_written_only_by_the_store():
    modules = Path(__file__).resolve().parents[2]
    store = modules / "integration" / "use_cases" / "person_mapping_store.py"
    offences, scanned = [], 0
    for path in sorted(modules.rglob("*.py")):
        relative = path.relative_to(modules)
        if path == store or {"tests", "migrations"} & set(relative.parts):
            continue
        if path.name.startswith("test_"):
            continue
        scanned += 1
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offences += [f"{relative}:{line} {kind}" for line, kind in _mapping_writes(tree)]
    assert scanned > 100
    assert offences == []
