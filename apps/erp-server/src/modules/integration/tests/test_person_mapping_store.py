"""Single FeishuPersonMapping writer, historical link through it, and login drift report."""

import ast
import json
import logging
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity, User, UserPersonLink
from modules.integration import services
from modules.integration.models import FeishuPersonMapping
from modules.integration.tests.test_sso_person_mapping import (
    _create_internal_person,
    _setup_company_and_sync,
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


def _upsert(actor, env, person, open_id, *, expected_version=None, **ids):
    return services.upsert_person_mapping(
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
    assert (
        BusinessOperation.objects.filter(
            object_type="feishu_person_mapping", object_id=row.pk
        ).count()
        == 2
    )

    with pytest.raises(services.PersonMappingConflict) as stale:
        _upsert(actor, env, person, "ou_store_1c", expected_version=1)
    assert (stale.value.status_code, stale.value.code) == (409, "mapping_changed")

    other = _create_internal_person(env, employee_no="MCS0002")
    with pytest.raises(services.PersonMappingConflict) as missing:
        _upsert(actor, env, other, "ou_store_2", expected_version=3)
    assert missing.value.code == "mapping_missing"
    assert not FeishuPersonMapping.objects.filter(person=other).exists()


def test_upsert_enforces_login_identity_and_occupied_ids(env, actor):
    bound = _create_internal_person(env, employee_no="MCS0011")
    _login_identity(bound, "ou_login_11", feishu_user_id="uid_11")

    with pytest.raises(services.PersonMappingConflict) as mismatch:
        _upsert(actor, env, bound, "ou_not_the_login")
    assert (mismatch.value.status_code, mismatch.value.code) == (409, "identity_mismatch")
    with pytest.raises(services.PersonMappingConflict) as stable:
        _upsert(actor, env, bound, "ou_login_11", user_id="uid_other")
    assert stable.value.code == "stable_id_mismatch"
    assert _upsert(actor, env, bound, "ou_login_11", user_id="uid_11").version == 1

    free = _create_internal_person(env, employee_no="MCS0012")
    _upsert(actor, env, free, "ou_free_12")
    rival = _create_internal_person(env, employee_no="MCS0013")
    with pytest.raises(services.PersonMappingConflict) as occupied:
        _upsert(actor, env, rival, "ou_free_12")
    assert (occupied.value.status_code, occupied.value.code) == (409, "external_id_occupied")
    # The failed insert rolled back to its savepoint; the outer transaction stays usable.
    assert not FeishuPersonMapping.objects.filter(person=rival).exists()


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


def test_reconcile_login_mappings_reports_drift_and_command_is_read_only_json(env, settings):
    settings.FEISHU_CLIENT_ID = APP
    same = _create_internal_person(env, employee_no="MCS0041")
    _login_identity(same, "ou_41", union_id="on_41")
    drift = _create_internal_person(env, employee_no="MCS0042")
    _login_identity(drift, "ou_42", union_id="on_42")
    unmapped = _create_internal_person(env, employee_no="MCS0043")
    _login_identity(unmapped, "ou_43")
    loose = User.objects.create(username="no-person")
    FeishuIdentity.objects.create(
        user=loose, app_id=APP, tenant_key=TENANT, open_id="ou_44", employee_no="MCS0044"
    )
    for person, open_id, union_id in ((same, "ou_41", "on_41"), (drift, "ou_42", "on_x")):
        FeishuPersonMapping.objects.create(
            app_id=APP,
            tenant=env.tenant,
            person=person,
            open_id=open_id,
            union_id=union_id,
            employee_no_snapshot=person.employee_no,
        )

    report = services.reconcile_login_mappings()

    assert report["counts"] == {
        "active_identities": 4,
        "identity_without_person_link": 1,
        "linked_without_login_mapping": 1,
        "paired": 2,
        "union_id_differs": 1,
    }
    assert report["consistent"] is False
    assert report["sample_person_ids"] == {
        "linked_without_login_mapping": [unmapped.pk],
        "union_id_differs": [drift.pk],
    }
    out = StringIO()
    call_command("check_feishu_login_mappings", stdout=out)
    assert json.loads(out.getvalue()) == report
    assert "ou_4" not in out.getvalue()


WRITE_METHODS = {
    "bulk_create",
    "bulk_update",
    "create",
    "delete",
    "get_or_create",
    "update",
    "update_or_create",
}


def _rooted_at_mapping(node):
    while True:
        if isinstance(node, ast.Attribute):
            if node.attr == "person_mappings":
                return True
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            return isinstance(node, ast.Name) and node.id == "FeishuPersonMapping"


def test_feishu_person_mapping_rows_are_written_only_by_the_store():
    modules = Path(__file__).resolve().parents[2]
    store = modules / "integration" / "use_cases" / "person_mapping_store.py"
    offences = []
    scanned = 0
    for path in sorted(modules.rglob("*.py")):
        relative = path.relative_to(modules)
        if path == store or {"tests", "migrations"} & set(relative.parts):
            continue
        if path.name.startswith("test_"):
            continue
        scanned += 1
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "FeishuPersonMapping":
                offences.append(f"{relative}:{node.lineno} constructor")
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in WRITE_METHODS
                and _rooted_at_mapping(func.value)
            ):
                offences.append(f"{relative}:{node.lineno} {func.attr}")
    assert scanned > 100
    assert offences == []
