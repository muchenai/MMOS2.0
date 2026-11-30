"""PG18 Session API lifecycle with fixed external HTTP and whole-model fingerprints."""

import hashlib
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from psycopg import sql

from granular_helpers import grant_operation
from modules.hr.models import PersonnelChange
from modules.iam.models import IntegrationAuthorityGrant, RoleProfile, User
from modules.integration import services
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import (
    ApprovalDisplayMetadata,
    ApprovalEvidence,
    FeishuPersonMapping,
    FeishuSyncConfig,
    PersonIdentityLinkBatch,
)
from test_hr_display import event
from test_person_link_api import ROOT, post, session_client
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db
REAL_HTTP_CLIENT = httpx.Client


@pytest.fixture
def case(request):
    return request.getfixturevalue("preview_case")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("preview_upstream")


def assert_owned_test_database():
    """Use the Pytest-owned database; the standalone runner has stricter guards."""
    assert os.environ.get("DJANGO_SETTINGS_MODULE") == "erp_server.settings.test"
    assert connection.pg_version // 10000 == 18
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"].startswith("test_mmos_granular_")
    port = int(connection.settings_dict["PORT"])
    assert 1024 <= port <= 65535
    return port


def fingerprint_models():
    """Include through tables and complete rows, not just counts or selected columns."""
    allowed = {
        "integration.feishupersonmapping",
        "integration.feishusyncconfig",
        "integration.personidentitylinkbatch",
        "integration.personidentitylinkitem",
        "integration.approvaldisplaymetadata",
        "audit.businessoperation",
        "audit.auditevent",
        "iam.authorizationrevision",
    }
    result = {}
    for model in apps.get_models(include_auto_created=True):
        if not model._meta.managed or model._meta.proxy or model._meta.label_lower in allowed:
            continue
        rows = list(model.objects.order_by("pk").values())
        encoded = json.dumps(rows, cls=DjangoJSONEncoder, sort_keys=True).encode()
        result[model._meta.label_lower] = hashlib.sha256(encoded).hexdigest()
    return result


def existing_business_evidence(case):
    """Nonempty protected rows make forbidden updates/deletions observable too."""
    principal = User(username="synthetic-history-worker", is_integration_principal=True)
    principal.set_unusable_password()
    principal.save()
    authority = IntegrationAuthorityGrant.objects.create(
        principal=principal,
        app_id="synthetic-history-app",
        tenant_key="test-tenant",
        company=case.company,
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=1),
    )
    mapping = FeishuPersonMapping.objects.create(
        person=case.owner,
        tenant=case.tenant,
        app_id="synthetic-history-app",
        open_id="ou_synthetic_history",
        user_id="synthetic-history",
        employee_no_snapshot=case.owner.employee_no,
    )
    old_event = event(
        SimpleNamespace(config=case.configs["hr"], tenant=case.tenant), instance="existing-history"
    )
    evidence = ApprovalEvidence.objects.create(
        event=old_event,
        person_mapping=mapping,
        mapping_version=1,
        authority=authority,
        authority_version=1,
        person=case.owner,
        assignment_version=case.owner.assignment_version,
        change_type="RESIGNATION",
        subject_source="SELF_APPLICANT",
        effective_at=timezone.now(),
        detail_digest="a" * 64,
    )
    PersonnelChange.objects.create(
        person=case.owner,
        company=case.company,
        source_event=old_event,
        approval_evidence=evidence,
        change_type="RESIGNATION",
        effective_at=timezone.now(),
        expected_version=case.owner.assignment_version,
        status="APPLIED",
        source_key="synthetic-existing-history",
    )
    group = Group.objects.create(name="synthetic-existing-role")
    permission = Permission.objects.filter(codename="view_people").get()
    group.permissions.add(permission)
    RoleProfile.objects.create(group=group).permissions.add(permission)
    case.actor.groups.add(group)
    case.actor.user_permissions.add(permission)
    return FeishuPersonMapping.objects.values().get(pk=mapping.pk)


def test_pg18_http_preview_confirm_refresh_preserves_all_business_rows(
    case, upstream, settings, monkeypatch
):
    assert_owned_test_database()
    settings.SESSION_COOKIE_SECURE = False
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    for code in (
        "integration.manage_mapping",
        "hr.edit_person",
        "integration.view_approval_events",
    ):
        grant_operation(case.owner, code)
    client = session_client(case.actor)  # Local synthetic actor, no browser/real Session.
    old_mapping = existing_business_evidence(case)
    observation = event(SimpleNamespace(config=case.configs["hr"], tenant=case.tenant))
    before = fingerprint_models()
    configs = {row["id"]: row for row in FeishuSyncConfig.objects.values()}
    response = post(
        client,
        "/previews",
        dict(person_ids=[case.person.pk], profiles=["login", "hr"], idempotency_key="acceptance"),
    )
    assert response.status_code == 202
    batch_id = response.json()["id"]
    services.read_person_link_preview(batch_id)
    batch = client.get(f"{ROOT}/previews/{batch_id}").json()
    assert batch["status"] == "READY"
    item = client.get(f"{ROOT}/previews/{batch_id}/items").json()["items"][0]
    assert item["classification"] == "READY"
    assert not FeishuPersonMapping.objects.filter(person=case.person).exists()
    assert fingerprint_models() == before
    response = post(
        client,
        f"/previews/{batch_id}/confirm",
        dict(version=batch["version"], item_ids=[item["id"]], idempotency_key="acceptance-confirm"),
    )
    assert response.status_code == 202 and response.json()["status"] == "CONFIRMED"
    assert not FeishuPersonMapping.objects.filter(person=case.person).exists()
    services.execute_person_link_batch(batch_id)
    assert client.get(f"{ROOT}/previews/{batch_id}").json()["status"] == "SUCCEEDED"
    assert set(
        FeishuPersonMapping.objects.filter(person=case.person).values_list("app_id", "open_id")
    ) == {
        ("granular-tests", "ou_granular-tests"),
        ("hr-tests", "ou_hr-tests"),
    }
    directory_reads = [(r.method, r.url.path, dict(r.url.params)) for r in upstream.calls]
    assert any(path.endswith("/scopes") for _, path, _ in directory_reads)
    assert any(
        path.endswith("/stable-one") and query["user_id_type"] == "user_id"
        for _, path, query in directory_reads
    )
    # Keep real token/approval parser. Substitute only external HTTP transport.
    approval_reads = []
    real_client = httpx.Client

    def approval_response(request):
        approval_reads.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": dict(
                    instance_code=request.url.path.rsplit("/", 1)[-1],
                    approval_code=MAPPINGS["RESIGNATION"].approval_code,
                    status="APPROVED",
                    reverted=False,
                    open_id="ou_hr-tests"
                    if request.url.path.endswith("synthetic-instance")
                    else "ou_unrelated_history",
                    serial_number="202610190001",
                    form="[]",
                ),
            },
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: REAL_HTTP_CLIENT(
            *a, **{**kw, "transport": httpx.MockTransport(approval_response)}
        ),
    )
    services.refresh_person_link_approvals(item["id"])
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.source_event_id == observation.pk
    assert projection.person_mapping.person_id == case.person.pk
    assert projection.status == "READ"
    assert approval_reads == [
        ("POST", "/open-apis/auth/v3/tenant_access_token/internal"),
        ("GET", "/open-apis/approval/v4/instances/existing-history"),
        ("POST", "/open-apis/auth/v3/tenant_access_token/internal"),
        ("GET", "/open-apis/approval/v4/instances/synthetic-instance"),
    ]
    assert (
        client.get(f"{ROOT}/previews/{batch_id}/items").json()["items"][0]["display_refresh_status"]
        == "SUCCEEDED"
    )
    assert client.get(f"{ROOT}/people/{case.person.pk}").json()["login_access"] == "NOT_PROVISIONED"
    assert fingerprint_models() == before
    assert FeishuPersonMapping.objects.values().get(pk=old_mapping["id"]) == old_mapping
    display = client.get("/api/v1/integrations/feishu/approvals").json()
    matched = next(row for row in display["items"] if row["instance_code"] == "synthetic-instance")
    assert (
        matched["person_id"],
        matched["person_name"],
        matched["employee_no"],
        matched["erp_status"],
        matched["read_only"],
    ) == (case.person.pk, "Alice", "E-001", "OBSERVED", True)
    for config in case.configs.values():
        config.refresh_from_db()
        old = configs[config.pk]
        assert config.version > old["version"]
        current = FeishuSyncConfig.objects.values().get(pk=config.pk)
        assert {k: v for k, v in current.items() if k not in {"version", "updated_at"}} == {
            k: v for k, v in old.items() if k not in {"version", "updated_at"}
        }
    assert PersonIdentityLinkBatch.objects.count() == 1
    # Avoid retaining a fixture replacement across teardown/import consumers.
    monkeypatch.setattr(httpx, "Client", real_client)


@pytest.mark.django_db(transaction=True)
def test_forward_upgrade_preserves_mapping_and_grants():
    assert_owned_test_database()
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    old_target = [(app, name) for app, name in latest if app != "integration"] + [
        ("integration", "0020_projectgroupconfiguration_and_more")
    ]
    try:
        executor.migrate(old_target)
        # Rolling integration back also unapplies its dependants in other apps (hr,
        # annotation, iam, ...). Replaying old_target would project their later
        # migrations back into the state, so build it from what is really applied.
        loader = MigrationExecutor(connection).loader
        old = loader.project_state(
            [key for key in loader.applied_migrations if key in loader.graph.nodes]
        ).apps
        person = old.get_model("hr", "Person").objects.create(
            name="Synthetic legacy", employee_no="SYNTH-OLD"
        )
        tenant = old.get_model("integration", "FeishuTenant").objects.create(tenant_key="synthetic")
        mapping = old.get_model("integration", "FeishuPersonMapping").objects.create(
            person_id=person.pk,
            tenant_id=tenant.pk,
            app_id="synthetic-old",
            open_id="ou_legacy",
            user_id="legacy-user",
            employee_no_snapshot="SYNTH-OLD",
        )
        user = old.get_model("iam", "User").objects.create(
            username="synthetic-upgrade", password="!"
        )
        group = old.get_model("auth", "Group").objects.create(name="synthetic-existing-role")
        content_type, _ = old.get_model("contenttypes", "ContentType").objects.get_or_create(
            app_label="hr", model="person"
        )
        permission, _ = old.get_model("auth", "Permission").objects.get_or_create(
            content_type=content_type, codename="view_people", defaults={"name": "查看人员"}
        )
        user.groups.add(group)
        user.user_permissions.add(permission)
        group.permissions.add(permission)
        before_mapping = (
            old.get_model("integration", "FeishuPersonMapping").objects.values().get(pk=mapping.pk)
        )
        before_user = old.get_model("iam", "User").objects.values().get(pk=user.pk)
        MigrationExecutor(connection).migrate(latest)
        final = MigrationExecutor(connection).loader.project_state(latest).apps
        assert (
            final.get_model("integration", "FeishuPersonMapping")
            .objects.values()
            .get(pk=mapping.pk)
            == before_mapping
        )
        assert final.get_model("iam", "User").objects.values().get(pk=user.pk) == before_user
        new_user = final.get_model("iam", "User").objects.get(pk=user.pk)
        assert list(new_user.groups.values_list("pk", flat=True)) == [group.pk]
        assert list(new_user.user_permissions.values_list("pk", flat=True)) == [permission.pk]
        assert list(
            final.get_model("auth", "Group")
            .objects.get(pk=group.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        assert final.get_model("iam", "PermissionScope").objects.count() == 0
        assert final.get_model("iam", "IntegrationAuthorityGrant").objects.count() == 0
        assert final.get_model("integration", "PersonIdentityLinkBatch").objects.count() == 0
        assert final.get_model("integration", "PersonIdentityLinkItem").objects.count() == 0
    finally:
        MigrationExecutor(connection).migrate(latest)


@pytest.mark.django_db(transaction=True)
def test_empty_database_migrates_entire_graph_without_default_grants():
    port = assert_owned_test_database()
    # A fresh owned database avoids assuming every historical migration supports
    # full reversal. The child runs the whole graph with ordinary manage.py.
    database = "mmos_person_link_acceptance_" + uuid4().hex[:12]
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    try:
        result = subprocess.run(
            [sys.executable, "manage.py", "migrate", "--noinput"],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "POSTGRES_DB": database},
            capture_output=True,
            text=True,
            # Hang guard only: the full graph takes ~130 s alone and up to ~15 min
            # beside 7 other pytest-xdist workers on a 16-core machine.
            timeout=1800,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        import psycopg

        with (
            psycopg.connect(
                host="127.0.0.1",
                port=port,
                dbname=database,
                user=connection.settings_dict["USER"],
                password=connection.settings_dict["PASSWORD"],
            ) as fresh,
            fresh.cursor() as cursor,
        ):
            cursor.execute(
                "SELECT count(*) FROM django_migrations WHERE app='integration' "
                "AND name='0024_person_link_lease_recovery'"
            )
            assert cursor.fetchone() == (1,)
            for table in (
                "iam_permissionscope",
                "iam_integrationauthoritygrant",
                "person_identity_link_batch",
                "person_identity_link_item",
            ):
                cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                assert cursor.fetchone() == (0,)
    finally:
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database))
            )
