"""结构化预览只记录证据，不导入、不开账号、不更新权威源。"""

from copy import deepcopy

import pytest
from django.test import TestCase

from granular_helpers import grant_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, LoginGrant, User, UserPersonLink
from modules.integration import services
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.oauth_client import FeishuError
from modules.integration.models import (
    FeishuPersonMapping,
    IntegrationSyncBatch,
)
from modules.organization.models import FeishuDepartmentMapping, FeishuPositionMapping, Position
from test_sync_queries import sync_roster as query_roster  # noqa: F401 - 注册共享 fixture

pytestmark = pytest.mark.django_db
BASE = "/api/v1/integrations/feishu/directory/batches"
PREVIEW_CODES = (
    "integration.preview_sync",
    "integration.view_sync",
    "hr.view_people",
    "organization.view_departments",
    "organization.view_positions",
)


@pytest.fixture
def preview_roster(request, monkeypatch):
    r = request.getfixturevalue("query_roster")
    for code in PREVIEW_CODES:
        grant_operation(r.person, code, "all")
    r.config.read_enabled = True
    r.config.save()
    r.position = Position.objects.create(
        position_code="preview-engineer", position_name="工程师", company=r.company
    )
    r.person.position = r.position
    r.person.save()
    r.person.assignments.update(position=r.position)
    r.department_mapping = FeishuDepartmentMapping.objects.create(
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        external_id="od-visible",
        organization=r.person.organization,
    )
    r.position_mapping = FeishuPositionMapping.objects.create(
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        external_value="工程师",
        external_value_type="JOB_TITLE",
        position=r.position,
    )
    identity = FeishuIdentity.objects.get(user=r.actor)
    r.person_mapping = FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=r.person,
        open_id=identity.open_id,
        employee_no_snapshot=r.person.employee_no,
    )
    r.snapshot = {
        "scope": {"department_ids": ["D1"], "user_ids": [identity.open_id], "complete": True},
        "departments": [
            {
                "external_id": "od-visible",
                "name": r.person.organization.organization_name,
                "parent_external_id": "0",
            }
        ],
        "users": [
            {
                "open_id": identity.open_id,
                "employee_no": r.person.employee_no,
                "name": r.person.name,
                "status": "ACTIVE",
                "department_ids": ["od-visible"],
                "job_title": "工程师",
                "user_id": identity.feishu_user_id,
                "union_id": identity.union_id,
            }
        ],
    }
    r.queued = []
    # Broker 和上游 HTTP 是外部边界；数据库/鉴权/分类/状态/摘要均运行真实实现。
    import modules.integration.tasks as tasks

    monkeypatch.setattr(tasks.read_directory_preview_task, "delay", r.queued.append)
    monkeypatch.setattr(
        FeishuContactClient, "organization_snapshot", lambda self: deepcopy(r.snapshot)
    )
    return r


def request_preview(r, key="preview-1"):
    with TestCase.captureOnCommitCallbacks(execute=True):
        response = r.client.post(
            BASE,
            data={
                "config_id": r.config.pk,
                "config_version": r.config.version,
                "idempotency_key": key,
            },
            content_type="application/json",
        )
    assert response.status_code == 200, response.content
    return IntegrationSyncBatch.objects.get(pk=response.json()["id"])


def complete(r, key="preview-1"):
    batch = request_preview(r, key)
    services.read_directory_preview(batch.pk)
    batch.refresh_from_db()
    return batch


def test_preview_records_structured_items_and_never_writes_master_or_accounts(preview_roster):
    r = preview_roster
    counts = [
        m.objects.count()
        for m in (Person, EmploymentAssignment, User, LoginGrant, FeishuIdentity, UserPersonLink)
    ]
    batch = complete(r)
    assert batch.schema_version == 2 and batch.status == "PREVIEW"
    assert batch.config_version == 1 and len(batch.preview_digest) == 64
    assert batch.master_data_digest and batch.authorization_version is not None
    assert set(batch.sync_items.values_list("classification", flat=True)) == {"UNCHANGED"}
    assert batch.sync_items.count() == 3
    assert counts == [
        m.objects.count()
        for m in (Person, EmploymentAssignment, User, LoginGrant, FeishuIdentity, UserPersonLink)
    ]
    r.config.refresh_from_db()
    assert r.config.authority_mode == "INITIALIZING"
    assert r.queued == [batch.pk]
    detail = r.client.get(f"{BASE}/{batch.pk}").json()
    assert detail["preview_digest"] == batch.preview_digest
    items = r.client.get(f"{BASE}/{batch.pk}/items").json()["items"]
    assert {item["classification"] for item in items} == {"UNCHANGED"}
    assert all("after_snapshot" not in item for item in items)


def test_preview_persists_safe_scope_proof_and_binds_it_into_digest(preview_roster):
    from modules.integration.use_cases.directory_fingerprint import digest

    r = preview_roster
    first = complete(r, "scope-proof-1")
    proof = first.details.get("scope_proof")
    assert proof == {
        "complete": True,
        "department_scope_count": 1,
        "explicit_user_count": 1,
        "department_count": 1,
        "user_count": 1,
        "scope_digest": digest(r.snapshot["scope"]),
    }
    assert "D1" not in str(first.details) and r.snapshot["users"][0]["open_id"] not in str(
        first.details
    )
    # 同一主库、映射及逐项载荷，但不同外部授权范围不能生成相同确认依据。
    r.snapshot["scope"]["department_ids"].append("D2")
    second = complete(r, "scope-proof-2")
    assert second.preview_digest != first.preview_digest
    assert second.details["scope_proof"]["department_scope_count"] == 2


def test_snapshot_without_department_scope_cannot_claim_complete(preview_roster):
    r = preview_roster
    r.snapshot["scope"].pop("department_ids")
    batch = complete(r)
    assert batch.status == "FAILED" and batch.error_code == "snapshot_incomplete"
    assert not batch.sync_items.exists()


def test_union_id_collision_is_conflict_even_when_number_and_open_id_differ(preview_roster):
    r = preview_roster
    identity = FeishuIdentity.objects.get(user=r.actor)
    identity.union_id = "union-owned"
    identity.save(update_fields=["union_id"])
    r.snapshot["users"][0]["union_id"] = identity.union_id
    row = deepcopy(r.snapshot["users"][0])
    row.update(open_id="ou_union_collision", employee_no="new-union-worker", user_id="u-new")
    r.snapshot["users"].append(row)
    batch = complete(r)
    item = batch.sync_items.get(entity_kind="PERSON", external_id=row["open_id"])
    assert item.classification == "CONFLICT" and item.error_code == "identity_conflict"
    assert item.action == "KEEP" and item.person_id is None


@pytest.mark.parametrize("missing", PREVIEW_CODES)
def test_preview_requires_independent_permission_intersection(preview_roster, missing):
    r = preview_roster
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(permission__codename=missing.split(".")[1]).delete()
    count = IntegrationSyncBatch.objects.count()
    response = r.client.post(
        BASE,
        data={"config_id": r.config.pk, "config_version": 1, "idempotency_key": "denied"},
        content_type="application/json",
    )
    assert response.status_code == 403
    assert IntegrationSyncBatch.objects.count() == count and not r.queued


def test_preview_denied_partial_scope_cannot_read_unknown_external_people(preview_roster):
    r = preview_roster
    grant_operation(r.person, "hr.view_people", "people", effect="deny").people.add(r.outsider)
    count = IntegrationSyncBatch.objects.count()
    assert (
        r.client.post(
            BASE,
            data={"config_id": r.config.pk, "config_version": 1, "idempotency_key": "denied"},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert IntegrationSyncBatch.objects.count() == count


def test_preview_idempotency_creates_one_batch_and_queues_once(preview_roster):
    r = preview_roster
    first = request_preview(r)
    assert request_preview(r).pk == first.pk
    assert r.queued == [first.pk]


@pytest.mark.parametrize(
    "field,value,expected", [("read_enabled", False, 503), ("version", 2, 409)]
)
def test_config_closed_or_changed_does_not_queue(preview_roster, field, value, expected):
    r = preview_roster
    setattr(r.config, field, value)
    r.config.save()
    count = IntegrationSyncBatch.objects.count()
    response = r.client.post(
        BASE,
        data={"config_id": r.config.pk, "config_version": 1, "idempotency_key": "closed"},
        content_type="application/json",
    )
    assert response.status_code == expected
    assert IntegrationSyncBatch.objects.count() == count and not r.queued


@pytest.mark.parametrize(
    "change,error",
    [
        ("number", "employee_no_missing"),
        ("multiple", "primary_department_ambiguous"),
        ("identity", "identity_conflict"),
        ("title", "position_mapping_required"),
    ],
)
def test_person_conflicts_do_not_bind_by_name_or_erase_current_data(preview_roster, change, error):
    r = preview_roster
    user = r.snapshot["users"][0]
    if change == "number":
        user["employee_no"] = ""
    elif change == "multiple":
        user["department_ids"] += ["od-extra"]
        r.snapshot["departments"].append(
            {"external_id": "od-extra", "name": "额外部门", "parent_external_id": "0"}
        )
    elif change == "identity":
        user["employee_no"] = "other-code"
    else:
        user["job_title"] = "未映射职务"
    batch = complete(r)
    item = batch.sync_items.get(entity_kind="PERSON")
    assert item.classification == "CONFLICT" and item.error_code == error
    r.person.refresh_from_db()
    assert r.person.employee_no != "other-code" and r.person.position_id == r.position.pk


def test_missing_person_is_not_visible_not_departure(preview_roster):
    r = preview_roster
    r.snapshot["scope"]["user_ids"] = []
    r.snapshot["users"] = []
    batch = complete(r)
    item = batch.sync_items.get(entity_kind="PERSON")
    assert item.classification == "NOT_VISIBLE" and item.action == "KEEP"
    r.person.refresh_from_db()
    assert r.person.status == "ACTIVE"


def test_snapshot_failure_is_recorded_without_partial_items_or_raw_error(
    preview_roster, monkeypatch
):
    r = preview_roster

    def fail(self):
        raise FeishuError("snapshot_incomplete")

    monkeypatch.setattr(FeishuContactClient, "organization_snapshot", fail)
    batch = complete(r)
    assert batch.status == "FAILED" and batch.error_code == "snapshot_incomplete"
    assert not batch.sync_items.exists()
    assert batch.failures.get().error_code == "snapshot_incomplete"


def test_preview_digest_changes_if_mapping_changes_even_without_config_bump(preview_roster):
    r = preview_roster
    first = complete(r)
    r.position_mapping.version += 1
    r.position_mapping.save()
    second = complete(r, "preview-2")
    assert first.preview_digest != second.preview_digest
    assert first.master_data_digest != second.master_data_digest


def test_worker_rechecks_permissions_before_reading_and_does_not_use_saved_actor(
    preview_roster, monkeypatch
):
    r = preview_roster
    batch = request_preview(r)
    r.actor.is_active = False
    r.actor.save()
    services.read_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "FAILED" and batch.error_code == "authorization_changed"
    assert not batch.sync_items.exists()


def test_repeated_worker_does_not_replace_finished_preview(preview_roster):
    r = preview_roster
    batch = complete(r)
    ids = list(batch.sync_items.values_list("pk", flat=True))
    digest, version = batch.preview_digest, batch.version
    services.read_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.preview_digest == digest and batch.version == version
    assert list(batch.sync_items.values_list("pk", flat=True)) == ids


def test_invalidated_config_is_failed_not_left_pending(preview_roster):
    r = preview_roster
    batch = request_preview(r)
    r.config.app_id = "different-app"
    r.config.save()
    services.read_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "FAILED" and not batch.sync_items.exists()


def test_master_change_during_external_read_rejects_stale_preview(preview_roster, monkeypatch):
    r = preview_roster

    def changed(self):
        Person.objects.filter(pk=r.person.pk).update(name="真实已改名")
        return deepcopy(r.snapshot)

    monkeypatch.setattr(FeishuContactClient, "organization_snapshot", changed)
    batch = complete(r)
    assert batch.status == "FAILED" and batch.error_code == "preview_expired"
    assert not batch.sync_items.exists()


def test_queue_failure_is_visible_and_idempotency_does_not_duplicate(preview_roster, monkeypatch):
    from modules.integration.tasks import read_directory_preview_task

    r = preview_roster

    def unavailable(batch_id):
        raise RuntimeError("secret-broker-url")

    monkeypatch.setattr(read_directory_preview_task, "delay", unavailable)
    batch = request_preview(r)
    batch.refresh_from_db()
    assert batch.status == "FAILED" and batch.error_code == "queue_unavailable"
    assert "secret-broker-url" not in r.client.get(f"{BASE}/{batch.pk}").content.decode()
    assert request_preview(r).pk == batch.pk
    assert batch.failures.count() == 1


def test_reading_worker_timeout_can_be_closed_without_replacing_preview(preview_roster):
    from datetime import timedelta

    from django.utils import timezone

    r = preview_roster
    batch = request_preview(r)
    IntegrationSyncBatch.objects.filter(pk=batch.pk).update(
        status="READING", version=2, updated_at=timezone.now() - timedelta(minutes=30)
    )
    assert services.recover_directory_previews(stale_seconds=900, limit=10) == 1
    services.read_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "FAILED" and batch.error_code == "preview_timeout"
    assert not batch.sync_items.exists()


@pytest.mark.parametrize(
    "changed", ["new", "renamed", "duplicate", "no_mapping", "ambiguous_title"]
)
def test_stable_id_classification_never_matches_names(preview_roster, changed):
    r = preview_roster
    expected = {
        "new": "NEW",
        "renamed": "CHANGED",
        "duplicate": "CONFLICT",
        "no_mapping": "CONFLICT",
        "ambiguous_title": "CONFLICT",
    }[changed]
    if changed in {"new", "duplicate"}:
        user = deepcopy(r.snapshot["users"][0])
        user.update(
            open_id="ou_new",
            employee_no="new-employee" if changed == "new" else r.person.employee_no,
        )
        user.pop("user_id", None)
        user.pop("union_id", None)
        r.snapshot["users"].append(user)
    elif changed == "renamed":
        r.snapshot["users"][0]["name"] = "新显示名"
    elif changed == "no_mapping":
        r.person_mapping.delete()
    else:
        position = Position.objects.create(
            position_code="other-engineer", position_name="工程师", company=r.company
        )
        FeishuPositionMapping.objects.create(
            app_id=r.config.app_id,
            tenant_key=r.tenant.tenant_key,
            external_value="工程师",
            external_value_type="JOB_TITLE",
            position=position,
        )
    batch = complete(r)
    assert batch.status == "PREVIEW"
    item = batch.sync_items.get(
        entity_kind="PERSON",
        external_id="ou_new"
        if changed in {"new", "duplicate"}
        else r.snapshot["users"][0]["open_id"],
    )
    assert item.classification == expected
    if changed in {"new", "no_mapping"}:
        assert item.person_id is None
    r.person.refresh_from_db()
    assert r.person.name != "新显示名"


def test_failed_snapshot_does_not_persist_partial_classifications(preview_roster):
    r = preview_roster
    r.snapshot["scope"]["user_ids"].append("ou_missing")
    batch = complete(r)
    assert batch.status == "FAILED" and batch.error_code == "snapshot_incomplete"
    assert not batch.sync_items.exists()


def test_preview_strips_unapproved_fields_and_logs_only_safe_audit(preview_roster):
    from modules.audit.models import BusinessOperation

    r = preview_roster
    r.snapshot["users"][0].update(phone="do-not-store-phone", token="do-not-store-token")
    batch = complete(r)
    assert batch.status == "PREVIEW"
    assert "do-not-store" not in str(
        list(batch.sync_items.values("before_snapshot", "after_snapshot"))
    )
    logs = BusinessOperation.objects.filter(
        object_type="feishu_directory_batch", object_id=batch.pk
    )
    assert set(logs.values_list("action", flat=True)) == {
        "feishu_directory.requested",
        "feishu_directory.previewed",
    }
    assert "do-not-store" not in str(list(logs.values("after")))


@pytest.mark.parametrize("problem", ["unknown_company", "inactive"])
def test_unusable_local_person_is_conflict_not_failed_batch_or_import(preview_roster, problem):
    r = preview_roster
    Person.objects.filter(pk=r.outsider.pk).update(
        company=None if problem == "unknown_company" else r.company,
        status="INACTIVE" if problem == "inactive" else "ACTIVE",
    )
    FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=r.outsider,
        open_id="ou_other",
        employee_no_snapshot=r.outsider.employee_no,
    )
    row = deepcopy(r.snapshot["users"][0])
    row.update(open_id="ou_other", employee_no=r.outsider.employee_no, name=r.outsider.name)
    r.snapshot["users"].append(row)
    batch = complete(r)
    assert batch.status == "PREVIEW"
    item = batch.sync_items.get(entity_kind="PERSON", external_id="ou_other")
    assert item.classification == "CONFLICT" and item.error_code == "target_invalid"
    if problem == "unknown_company":
        assert item.person_id is None


def test_preview_audit_failure_rolls_back_all_items_before_failure_record(
    preview_roster, monkeypatch
):
    import modules.integration.use_cases.directory_snapshot as snapshot_module

    original = snapshot_module.record_business_operation

    def audited(**kwargs):
        if kwargs["action"] == "feishu_directory.previewed":
            raise ValueError("audit-unavailable")
        return original(**kwargs)

    monkeypatch.setattr(snapshot_module, "record_business_operation", audited)
    batch = complete(preview_roster)
    assert batch.status == "FAILED" and batch.error_code == "preview_failed"
    assert not batch.sync_items.exists() and batch.failures.count() == 1


def test_preview_validates_many_items_without_per_item_database_reads(preview_roster):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    r = preview_roster
    small = request_preview(r, "small-preview")
    with CaptureQueriesContext(connection) as baseline:
        services.read_directory_preview(small.pk)
    small.refresh_from_db()
    assert small.status == "PREVIEW" and small.sync_items.count() == 3
    for i in range(30):
        row = deepcopy(r.snapshot["users"][0])
        row.update(open_id=f"ou_new_{i}", employee_no=f"NEW-{i}")
        r.snapshot["users"].append(row)
    batch = request_preview(r)
    with CaptureQueriesContext(connection) as queries:
        services.read_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "PREVIEW" and batch.sync_items.count() == 33
    # 关系对象已在结构锁内批量读取；不要为每项重新扫描配置、身份和唯一约束。
    assert len(queries) <= len(baseline) + 5


@pytest.mark.parametrize("extra_count", [0, 9, 49])
def test_preview_identity_comparisons_scale_with_matching_candidates(
    preview_roster, monkeypatch, extra_count
):
    import json
    import tracemalloc
    from time import perf_counter

    from modules.integration.use_cases.directory_preview import classify_snapshot

    r = preview_roster
    batch = request_preview(r, "identity-growth")
    original = FeishuIdentity.from_db.__func__
    comparisons = []

    class CountedNumber(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            comparisons.append(1)
            return super().__eq__(other)

    def counted_identity(cls, db, field_names, values):
        identity = original(cls, db, field_names, values)
        identity.employee_no = CountedNumber(identity.employee_no)
        return identity

    monkeypatch.setattr(FeishuIdentity, "from_db", classmethod(counted_identity))
    for i in range(extra_count):
        user = User.objects.create(username=f"identity-growth-{i}")
        FeishuIdentity.objects.create(
            user=user,
            app_id=r.config.app_id,
            tenant_key=r.tenant.tenant_key,
            open_id=f"ou_unrelated_{i}",
            employee_no=f"UNRELATED-{i}",
        )
        row = deepcopy(r.snapshot["users"][0])
        row.update(open_id=f"ou_new_{i}", employee_no=f"NEW-{i}")
        r.snapshot["users"].append(row)
    tracemalloc.start()
    started = perf_counter()
    items = classify_snapshot(batch, r.config, r.snapshot)
    elapsed = perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(items) == 3 + extra_count
    assert len(comparisons) < 4 * (extra_count + 1), len(comparisons)
    print(
        "DIRECTORY_IDENTITY_INDEX="
        + json.dumps(
            dict(
                users=extra_count + 1,
                identities=extra_count + 1,
                comparisons=len(comparisons),
                elapsed_ms=round(elapsed * 1000, 2),
                peak_bytes=peak,
            )
        )
    )
