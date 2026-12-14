"""Real PostgreSQL command boundaries: authorization, replay and atomic timelines."""

import re
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.iam.finance_field_catalog import FINANCE_FIELDS, FINANCE_WORKSPACE
from modules.iam.models import FeishuIdentity, PermissionScope, User
from modules.organization.models import Organization, Position
from modules.payroll import services
from modules.payroll.models import PositionCostVersion

pytestmark = pytest.mark.django_db
SUMMARY_FIELDS = {"position_name", "month", "daily_cost", "hourly_cost"}


def grant_position_cost_finance(person, *, view_only=False):
    """Position costs sit behind the independent finance workspace (6020e102).

    Granted inline: tests/finance_test_helpers imports bare ``granular_helpers`` and so
    depends on tests/ being collected first.
    """
    grant_operation(person, FINANCE_WORKSPACE)
    for field in FINANCE_FIELDS["position_cost"].values():
        for action in ("view",) if view_only else field.actions:
            grant_operation(person, field.code(action))


@pytest.fixture
def roster(settings):
    actor, person = create_ready_actor(settings)
    company = attach_company_fixture(person)
    activate_granular_permissions()
    grant_position_cost_finance(person)
    for action in ("view", "create", "change", "delete", "import"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(PositionCostVersion),
            codename=f"{action}_position_costs",
        )
        grant_operation(person, f"payroll.{action}_position_costs")
    return actor, person, company, person.position


def test_permissions_registered_without_fixture_or_role_expansion():
    assert set(
        Permission.objects.filter(
            content_type__app_label="payroll", codename__endswith="position_costs"
        ).values_list("codename", flat=True)
    ) >= {
        "view_position_costs",
        "create_position_costs",
        "change_position_costs",
        "delete_position_costs",
        "import_position_costs",
    }


def command(
    position, month="2026-10", *, operation="CREATE", value="150", mode="FORWARD", version=0
):
    return dict(
        position_id=position.pk,
        operation=operation,
        month=month,
        mode=mode if operation != "DELETE" else None,
        daily_cost=value if operation != "DELETE" else None,
        expected_version=version,
    )


def apply(actor, commands, *, key=None):
    preview = services.preview_position_cost_batch(actor, commands)
    return services.apply_position_cost_batch(
        actor, commands, preview_digest=preview["digest"], idempotency_key=key or uuid4()
    )


def test_month_only_restores_missing_and_provenance(roster):
    actor, _, _, position = roster
    result = apply(actor, [command(position, mode="MONTH_ONLY", value="0")])
    assert result["groups"][0]["status"] == "APPLIED"
    rows = list(PositionCostVersion.objects.order_by("effective_month"))
    assert [(r.effective_month, r.daily_cost) for r in rows] == [
        (date(2026, 10, 1), Decimal("0")),
        (date(2026, 11, 1), None),
    ]
    assert rows[1].restores_id == rows[0].pk
    assert rows[1].change_kind == "RESTORE"
    assert rows[0].change_reference == rows[1].change_reference
    change = services.get_position_cost_change(rows[0].change_reference)
    assert change["intervals"] == [{"start": "2026-10-01", "end": "2026-11-01"}]
    assert change["recalculation_status"] == "PENDING"


def test_existing_boundary_unchanged_and_delete_only_selected(roster):
    actor, _, _, position = roster
    old = PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 7, 1),
        daily_cost="100",
    )
    future = PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 11, 1),
        daily_cost="200",
    )
    apply(actor, [command(position, mode="MONTH_ONLY")])
    future.refresh_from_db()
    assert future.daily_cost == Decimal("200") and future.version == 1
    selected = PositionCostVersion.objects.get(effective_month=date(2026, 10, 1))
    apply(actor, [command(position, operation="DELETE", version=selected.version)])
    selected.refresh_from_db()
    assert selected.deleted_at and selected.version == 2
    assert PositionCostVersion.objects.get(pk=old.pk).daily_cost == Decimal("100")
    assert PositionCostVersion.objects.get(pk=future.pk).deleted_at is None
    apply(actor, [command(position)])
    assert PositionCostVersion.objects.filter(effective_month=date(2026, 10, 1)).count() == 2


def test_replay_reauthorizes_and_rejects_changed_payload(roster):
    actor, person, _, position = roster
    commands, key = [command(position)], uuid4()
    preview = services.preview_position_cost_batch(actor, commands)
    first = services.apply_position_cost_batch(
        actor, commands, preview_digest=preview["digest"], idempotency_key=key
    )
    assert (
        services.apply_position_cost_batch(
            actor, commands, preview_digest=preview["digest"], idempotency_key=key
        )
        == first
    )
    assert PositionCostVersion.objects.count() == 1
    with pytest.raises(HttpError) as caught:
        services.apply_position_cost_batch(
            actor,
            [command(position, value="160")],
            preview_digest=preview["digest"],
            idempotency_key=key,
        )
    assert caught.value.status_code == 409
    PermissionScope.objects.filter(
        person=person, permission__codename="create_position_costs"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.apply_position_cost_batch(
            actor, commands, preview_digest=preview["digest"], idempotency_key=key
        )


def test_preview_stales_on_any_timeline_row_and_actor_scope(roster):
    actor, _, _, position = roster
    commands = [command(position)]
    preview = services.preview_position_cost_batch(actor, commands)
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2027, 1, 1),
        daily_cost="100",
    )
    with pytest.raises(HttpError) as caught:
        services.apply_position_cost_batch(
            actor, commands, preview_digest=preview["digest"], idempotency_key=uuid4()
        )
    assert caught.value.status_code == 409
    assert PositionCostVersion.objects.count() == 1


def test_group_failure_rolls_back_other_position_succeeds(roster):
    actor, _, company, position = roster
    peer = Position.objects.create(position_code="peer", position_name="peer", company=company)
    commands = [
        command(position, mode="MONTH_ONLY"),
        command(position, "2026-12", operation="UPDATE", version=1),
        command(peer),
    ]
    result = apply(actor, commands)
    assert [g["status"] for g in result["groups"]] == ["FAILED", "APPLIED"]
    assert not PositionCostVersion.objects.filter(position=position).exists()
    assert PositionCostVersion.objects.filter(position=peer).count() == 1


def test_audit_failure_rolls_back_soft_delete_and_recovery(roster, monkeypatch):
    actor, _, _, position = roster
    apply(actor, [command(position)])
    before = BusinessOperation.objects.count()

    def fail(**kwargs):
        raise ValueError("audit unavailable")

    monkeypatch.setattr(
        "modules.payroll.use_cases.position_cost_commands.record_business_operation", fail
    )
    result = apply(actor, [command(position, operation="DELETE", version=1)])
    assert result["groups"][0]["status"] == "FAILED"
    assert PositionCostVersion.objects.get(position=position).deleted_at is None
    assert BusinessOperation.objects.count() == before


def test_company_scope_even_all_permission_and_unscoped_admin_only(roster):
    actor, person, _, _ = roster
    company = Organization.objects.create(
        organization_code="other", organization_name="other", organization_type="COMPANY"
    )
    peer = Position.objects.create(position_code="other", position_name="peer", company=company)
    assert peer.pk not in [r["id"] for r in services.position_cost_options(actor)["items"]]
    with pytest.raises(PermissionDenied):
        services.preview_position_cost_batch(actor, [command(peer)])
    with pytest.raises(PermissionDenied):
        services.list_position_costs(actor, position_id=peer.pk)
    person.company = None
    person.save(update_fields=["company"])
    with pytest.raises(PermissionDenied):
        services.position_cost_options(actor)


def test_summary_only_has_four_business_fields_and_never_full_history(roster):
    actor, person, _, position = roster
    PermissionScope.objects.filter(person=person).delete()
    grant_position_cost_finance(person, view_only=True)
    grant_operation(person, "payroll.view_current_position_costs")
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2020, 1, 1),
        daily_cost="182.73",
    )
    result = services.current_position_cost_summary(actor)
    # ``field_access`` is per-row disclosure metadata (6020e102), not a business field.
    assert set(result["items"][0]) == SUMMARY_FIELDS | {"field_access"}
    assert result["items"][0]["hourly_cost"] == "22.84125"
    assert not services.can_manage_position_costs(actor)
    with pytest.raises(PermissionDenied):
        services.list_position_costs(actor, mode="history")
    with pytest.raises(PermissionDenied):
        services.preview_position_cost_batch(actor, [command(position)])


def test_metadata_only_change_records_without_numeric_work(roster):
    actor, _, _, position = roster
    apply(actor, [command(position)])
    result = apply(actor, [command(position, operation="UPDATE", version=1)])
    change = services.get_position_cost_change(result["groups"][0]["change_id"])
    assert change["intervals"] == []
    assert change["recalculation_status"] == "NOT_REQUIRED"
    assert PositionCostVersion.objects.get(position=position).version == 2


@pytest.mark.parametrize(
    "overrides",
    [
        {"daily_cost": None},
        {"daily_cost": "-1"},
        {"daily_cost": "1.001"},
        {"daily_cost": "1e999999"},
        {"month": "2026-13"},
        {"expected_version": -1},
        {"unknown": 1},
    ],
)
def test_invalid_command_rejected(roster, overrides):
    actor, _, _, position = roster
    payload = {**command(position), **overrides}
    if "unknown" in overrides:
        with pytest.raises(HttpError):
            services.preview_position_cost_batch(actor, [payload])
    else:
        preview = services.preview_position_cost_batch(actor, [payload])
        assert preview["groups"][0]["error"] == "INVALID_COMMAND"
    assert not PositionCostVersion.objects.exists()


def test_bounds_and_stopped_future(roster):
    actor, _, _, position = roster
    with pytest.raises((ValueError, HttpError)):
        services.preview_position_cost_batch(actor, [command(position)] * 301)
    position.status = "INACTIVE"
    position.save(update_fields=["status"])
    result = apply(actor, [command(position, month="2099-01")])
    assert result["groups"][0]["status"] == "FAILED"
    assert not PositionCostVersion.objects.exists()


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def test_api_options_preview_apply_history_and_summary(roster, client):
    actor, _, _, position = roster
    login(client, actor)
    root = "/api/v1/payroll/position-costs"
    assert client.get(root + "/options").status_code == 200
    commands = [command(position, mode="MONTH_ONLY")]
    preview = client.post(
        root + "/batch/preview", {"commands": commands}, content_type="application/json"
    )
    assert preview.status_code == 200
    payload = {
        "commands": commands,
        "preview_digest": preview.json()["digest"],
        "idempotency_key": str(uuid4()),
    }
    response = client.post(root + "/batch/apply", payload, content_type="application/json")
    assert response.status_code == 200
    change_id = response.json()["groups"][0]["change_id"]
    assert client.get(root + "/changes").json()["items"][0]["change_id"] == change_id
    assert set(client.get(root + "/summary/current").json()["items"][0]) == SUMMARY_FIELDS | {
        "field_access"
    }
    for invalid in (
        {**payload, "unknown": 1},
        {**payload, "idempotency_key": "invalid"},
        {**payload, "commands": [command(position)] * 301},
    ):
        assert (
            client.post(root + "/batch/apply", invalid, content_type="application/json").status_code
            == 422
        )
    assert client.get(root + "/summary/current?month=2020-01").status_code == 422


def test_full_options_expose_codes_for_same_name_positions(roster, client):
    actor, _, company, position = roster
    peer = Position.objects.create(
        position_code="distinguishable-peer", position_name=position.position_name, company=company
    )
    login(client, actor)
    response = client.get("/api/v1/payroll/position-costs/options")
    assert response.status_code == 200
    items = {item["id"]: item["position_code"] for item in response.json()["items"]}
    assert items[position.pk] == position.position_code
    assert items[peer.pk] == "distinguishable-peer"


def test_options_and_history_name_the_company_and_operator(roster, client):
    actor, person, company, position = roster
    apply(actor, [command(position)])
    login(client, actor)
    options = client.get("/api/v1/payroll/position-costs/options")
    assert options.status_code == 200
    names = {item["id"]: item["company_name"] for item in options.json()["items"]}
    assert names[position.pk] == company.organization_name
    history = client.get("/api/v1/payroll/position-costs/changes")
    assert history.status_code == 200
    row = history.json()["items"][0]
    assert (row["actor_id"], row["actor_name"]) == (actor.pk, person.name)


def test_hidden_operator_field_hides_both_operator_id_and_name(roster):
    actor, person, _, position = roster
    apply(actor, [command(position)])
    grant_operation(person, "iam.fin_position_cost_actor_name_view", effect="deny")
    row = services.list_position_cost_changes(actor)["items"][0]
    assert row["field_access"]["actor_name"]["read"] != "full"
    assert (row["actor_id"], row["actor_name"]) == (None, None)


def test_history_page_reads_operator_names_in_bounded_queries(roster):
    actor, _, company, position = roster
    peers = [
        Position.objects.create(
            position_code=f"history-{index}", position_name=f"history {index}", company=company
        )
        for index in range(5)
    ]
    apply(actor, [command(item) for item in (position, *peers)])
    services.list_position_cost_changes(actor, limit=1)  # Warm per-process caches first.
    counts = []
    for limit in (1, 6):
        with CaptureQueriesContext(connection) as queries:
            page = services.list_position_cost_changes(actor, limit=limit)
        assert len(page["items"]) == limit
        counts.append(len(queries))
    assert counts[0] == counts[1]


def test_noninteractive_principal_and_legacy_ordinary_rejected(roster):
    actor, _, _, position = roster
    User.objects.filter(pk=actor.pk).update(is_integration_principal=True, password="!")
    with pytest.raises(PermissionDenied):
        services.preview_position_cost_batch(actor, [command(position)])


def test_safe_general_audit_has_no_amounts(roster):
    actor, _, _, position = roster
    result = apply(actor, [command(position)])
    audit = BusinessOperation.objects.get(action="position_cost_batch.applied")
    assert audit.before == {}
    assert set(audit.after) == {
        "change_id",
        "position_id",
        "company_id",
        "changed_count",
        "interval_count",
        "before_version",
        "after_version",
        "permission_codes",
    }
    assert audit.after["change_id"] == result["groups"][0]["change_id"]
    assert audit.after["position_id"] == position.pk
    assert audit.after["company_id"] == position.company_id
    assert audit.after["changed_count"] == 1
    assert audit.after["interval_count"] == 1
    for key in ("before_version", "after_version"):
        assert re.fullmatch(r"[0-9a-f]{64}", audit.after[key])
    non_digest_fields = {
        key: value
        for key, value in audit.after.items()
        if key not in {"before_version", "after_version", "change_id", "position_id", "company_id"}
    }
    assert "150" not in str(non_digest_fields)


def test_mixed_modes_restore_evolving_batch_timeline(roster):
    actor, _, _, position = roster
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 7, 1),
        daily_cost="100",
    )
    commands = [
        command(position, "2026-09", value="180"),
        command(position, "2026-10", value="200", mode="MONTH_ONLY"),
    ]
    result = apply(actor, commands)
    assert result["groups"][0]["status"] == "APPLIED"
    rows = dict(
        PositionCostVersion.objects.filter(position=position, deleted_at__isnull=True).values_list(
            "effective_month", "daily_cost"
        )
    )
    assert rows[date(2026, 11, 1)] == Decimal("180")


@pytest.mark.parametrize(
    ("months", "expected"),
    [
        (("2026-08", "2026-09", "2026-10"), {date(2026, 11, 1): Decimal("100")}),
        (
            ("2026-08", "2026-10"),
            {date(2026, 9, 1): Decimal("100"), date(2026, 11, 1): Decimal("100")},
        ),
    ],
)
def test_single_month_batch_preserves_restoration_background(roster, months, expected):
    actor, _, _, position = roster
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 7, 1),
        daily_cost="100",
    )
    commands = [
        command(position, month, value=str(180 + 20 * index), mode="MONTH_ONLY")
        for index, month in enumerate(months)
    ]
    result = apply(actor, commands)
    assert result["groups"][0]["status"] == "APPLIED"
    rows = dict(
        PositionCostVersion.objects.filter(position=position, deleted_at__isnull=True).values_list(
            "effective_month", "daily_cost"
        )
    )
    for month, value in expected.items():
        assert rows[month] == value


def test_month_only_and_delete_next_boundary_conflict_isolated_to_position(roster):
    actor, _, company, position = roster
    peer = Position.objects.create(
        position_code="conflict-peer", position_name="conflict-peer", company=company
    )
    original = PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 11, 1),
        daily_cost="100",
    )
    result = apply(
        actor,
        [
            command(position, mode="MONTH_ONLY"),
            command(position, "2026-11", operation="DELETE", version=1),
            command(peer),
        ],
    )
    assert result["groups"][0]["error"] == "MONTH_ONLY_DELETE_BOUNDARY_CONFLICT"
    assert result["groups"][1]["status"] == "APPLIED"
    original.refresh_from_db()
    assert original.deleted_at is None and original.version == 1
    assert PositionCostVersion.objects.filter(position=position).count() == 1


def test_month_only_and_delete_later_boundary_remain_allowed(roster):
    actor, _, _, position = roster
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 7, 1),
        daily_cost="100",
    )
    later = PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 11, 1),
        daily_cost="200",
    )
    result = apply(
        actor,
        [
            command(position, "2026-09", mode="MONTH_ONLY"),
            command(position, "2026-11", operation="DELETE", version=1),
        ],
    )
    assert result["groups"][0]["status"] == "APPLIED"
    later.refresh_from_db()
    assert later.deleted_at is not None
    assert PositionCostVersion.objects.get(
        position=position, effective_month=date(2026, 10, 1), deleted_at__isnull=True
    ).daily_cost == Decimal("100")


def test_grade_cutover_closes_legacy_writes_and_implicit_restoration(roster):
    actor, _, _, position = roster
    preview = services.preview_position_cost_batch(actor, [command(position, "2026-12")])
    assert preview["groups"][0]["error"] == "USE_GRADE_COST_STANDARD"
    result = apply(actor, [command(position, "2026-11", mode="MONTH_ONLY")])
    assert result["groups"][0]["status"] == "APPLIED"
    change = services.get_position_cost_change(result["groups"][0]["change_id"])
    assert change["intervals"] == [{"start": "2026-11-01", "end": "2026-12-01"}]
    assert not PositionCostVersion.objects.filter(effective_month__gte=date(2026, 12, 1)).exists()


@pytest.mark.parametrize("filter_key", ["search", "position_name"])
def test_current_listing_uses_position_identity_after_rename(roster, filter_key):
    actor, _, _, position = roster
    PositionCostVersion.objects.create(
        position=position, position_name="old", effective_month=date(2026, 7, 1), daily_cost="100"
    )
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 8, 1),
        daily_cost="200",
    )
    result = services.list_position_costs(actor, month="2026-10")
    assert result["total"] == 1
    assert result["items"][0]["daily_cost"] == "200.00"
    current = services.list_position_costs(actor, month="2026-10", **{filter_key: "old"})
    assert current["items"] == []
    history = services.list_position_costs(actor, mode="history", **{filter_key: "old"})
    assert [row["daily_cost"] for row in history["items"]] == ["100.00"]


def test_legacy_create_requires_real_exact_position(roster, client):
    actor, _, _, position = roster
    login(client, actor)
    root = "/api/v1/payroll/position-costs/versions"
    missing = client.post(
        root,
        {"position_name": "not-a-position", "effective_month": "2026-10", "daily_cost": "100"},
        content_type="application/json",
    )
    assert missing.status_code in (403, 409, 422)
    assert not PositionCostVersion.objects.exists()
    response = client.post(
        root,
        {
            "position_name": position.position_name,
            "effective_month": "2026-10",
            "daily_cost": "100",
        },
        content_type="application/json",
    )
    assert response.status_code == 200
    assert PositionCostVersion.objects.get().position_id == position.pk


def test_group_persistence_creates_durable_change(roster):
    from modules.payroll.models import PositionCostBatchRequest
    from modules.payroll.use_cases.position_cost_commands import (
        _normalize,
        _persist_group,
        _prepare,
    )

    actor, _, _, position = roster
    commands = _normalize([command(position)])
    actor, _, codes, _, groups = _prepare(actor, commands)
    receipt = PositionCostBatchRequest.objects.create(
        actor=actor, key=uuid4(), payload_digest="a" * 64
    )
    position, rows, preview = groups[0]
    item = _persist_group(actor, receipt, position, rows, preview, commands, codes, "")
    assert services.get_position_cost_change(item["change_id"])["recalculation_status"] == "PENDING"


def test_csv_blank_history_is_mapped_and_creates_pending_change(roster, client, settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.LEGACY_MEDIA_ROOT = str(tmp_path)
    actor, _, _, position = roster
    content = (
        "生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n2026-10,"
        + position.position_name
        + ",,\n"
    )
    preview = services.import_position_costs(actor, content=content)
    result = services.import_position_costs(
        actor, content=content, apply=True, preview_digest=preview["digest"]
    )
    assert result["created_count"] == 1
    row = PositionCostVersion.objects.get(position=position)
    assert row.daily_cost is None
    assert (
        services.get_position_cost_change(row.change_reference)["recalculation_status"]
        == "NOT_REQUIRED"
    )
    repeated = services.import_position_costs(
        actor, content=content, apply=True, preview_digest=preview["digest"]
    )
    assert repeated == result
    login(client, actor)
    history = client.get("/api/v1/payroll/position-costs/changes")
    assert history.status_code == 200
    assert history.json()["items"][0]["commands"][0]["daily_cost"] is None


def test_csv_unknown_or_ambiguous_name_never_creates_fake_position(roster):
    actor, _, company, position = roster
    header = "生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n"
    with pytest.raises((ValueError, HttpError)):
        services.import_position_costs(actor, content=header + "2026-10,unknown,1,\n")
    Position.objects.create(
        position_code="same-name", position_name=position.position_name, company=company
    )
    with pytest.raises((ValueError, HttpError)):
        services.import_position_costs(
            actor, content=header + "2026-10," + position.position_name + ",1,\n"
        )
    assert not PositionCostVersion.objects.exists()


def test_leaving_actor_with_active_iam_access_retains_company_scope(roster):
    from datetime import timedelta

    from django.utils import timezone

    from modules.hr.models import PersonnelChange
    from modules.iam.models import IntegrationAuthorityGrant
    from modules.integration.models import (
        ApprovalEvidence,
        FeishuPersonMapping,
        FeishuSyncConfig,
        FeishuTenant,
        IntegrationInboxEvent,
    )

    actor, person, company, position = roster
    cutoff = timezone.now() + timedelta(days=7)
    tenant = FeishuTenant.objects.create(tenant_key="cost-leaving-tenant", name="离职测试租户")
    config = FeishuSyncConfig.objects.create(
        app_id="cost-leaving-app", tenant=tenant, company=company
    )
    mapping = FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=person,
        open_id="ou_cost_leaving",
        employee_no_snapshot=person.employee_no,
    )
    authority = IntegrationAuthorityGrant.objects.create(
        principal=User.objects.create_user(
            username="cost-leaving-worker", is_integration_principal=True
        ),
        company=company,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        operation="RESIGNATION",
        valid_until=cutoff + timedelta(days=1),
    )
    inbox = IntegrationInboxEvent.objects.create(
        config=config,
        config_version=config.version,
        tenant=tenant,
        app_id=config.app_id,
        external_event_id="cost-leaving-event",
        event_id="cost-leaving-event",
        instance_code="cost-leaving-instance",
        approval_code="RESIGNATION",
        approval_status="APPROVED",
        event_version=1,
        provider="FEISHU_APPROVAL_V1",
        transport="HTTP_SIGNED",
        status="PROCESSED",
        verified_at=timezone.now(),
        occurred_at=timezone.now(),
        payload_hash="a" * 64,
        correlation_key="cost-leaving-instance",
    )
    evidence = ApprovalEvidence.objects.create(
        event=inbox,
        person_mapping=mapping,
        mapping_version=mapping.version,
        authority=authority,
        authority_version=authority.version,
        person=person,
        assignment_version=person.assignment_version,
        change_type="RESIGNATION",
        subject_source="SELF_APPLICANT",
        effective_at=cutoff,
        detail_digest="a" * 64,
    )
    PersonnelChange.objects.create(
        person=person,
        company=company,
        source_event=inbox,
        approval_evidence=evidence,
        source_key=inbox.correlation_key,
        expected_version=person.assignment_version,
        change_type="RESIGNATION",
        status="WAITING",
        effective_at=cutoff,
        access_cutoff_at=cutoff,
    )
    person.employment_status = "LEAVING"
    person.save(update_fields=["employment_status"])
    assert position.pk in [item["id"] for item in services.position_cost_options(actor)["items"]]


def test_invalid_amount_fails_only_its_position_group(roster, client):
    actor, _, company, position = roster
    peer = Position.objects.create(
        position_code="valid-peer", position_name="valid-peer", company=company
    )
    login(client, actor)
    root = "/api/v1/payroll/position-costs/batch"
    commands = [command(position, value="-1"), command(peer, value="5")]
    preview = client.post(
        root + "/preview", {"commands": commands}, content_type="application/json"
    )
    assert preview.status_code == 200
    response = client.post(
        root + "/apply",
        {
            "commands": commands,
            "preview_digest": preview.json()["digest"],
            "idempotency_key": str(uuid4()),
        },
        content_type="application/json",
    )
    assert response.status_code == 200
    assert [group["status"] for group in response.json()["groups"]] == ["FAILED", "APPLIED"]
    assert not PositionCostVersion.objects.filter(position=position).exists()
    assert PositionCostVersion.objects.get(position=peer).daily_cost == Decimal("5")


def test_batch_change_ids_can_be_recovered_after_response_loss(roster):
    actor, _, company, position = roster
    peer = Position.objects.create(
        position_code="recovery-peer", position_name="recovery-peer", company=company
    )
    commands, key = [command(position), command(peer)], uuid4()
    preview = services.preview_position_cost_batch(actor, commands)
    result = services.apply_position_cost_batch(
        actor, commands, preview_digest=preview["digest"], idempotency_key=key
    )
    recovered = services.position_cost_batch_change_ids(actor_id=actor.pk, idempotency_key=key)
    assert set(recovered) == {item["change_id"] for item in result["groups"]}
    assert all(
        services.get_position_cost_change(item)["recalculation_status"] == "PENDING"
        for item in recovered
    )


def test_summary_excludes_other_companies(roster):
    actor, person, _, position = roster
    PermissionScope.objects.filter(person=person).delete()
    grant_position_cost_finance(person, view_only=True)
    grant_operation(person, "payroll.view_current_position_costs")
    other = Organization.objects.create(
        organization_code="foreign", organization_name="foreign", organization_type="COMPANY"
    )
    Position.objects.create(
        position_code="foreign-position", position_name="foreign-position", company=other
    )
    assert [
        item["position_name"] for item in services.current_position_cost_summary(actor)["items"]
    ] == [position.position_name]


def test_project_view_permission_alone_does_not_allow_cost_summary(roster):
    actor, person, _, _ = roster
    PermissionScope.objects.filter(person=person).delete()
    # Keep the finance gate open so the denial comes from the missing summary grant.
    grant_position_cost_finance(person, view_only=True)
    grant_operation(person, "annotation.view_project", "self")
    with pytest.raises(PermissionDenied):
        services.current_position_cost_summary(actor)


def test_position_rate_view_does_not_unlock_sensitive_project_cost_gate(roster):
    actor, _, _, _ = roster
    assert services.position_cost_capabilities(actor)["view_position_costs"]
    assert not services.can_manage_position_costs(actor)
