from datetime import date
from decimal import Decimal
from io import StringIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.hr.services import operating_position_projection
from modules.iam.models import User
from modules.organization.models import Organization, Position
from modules.payroll import services
from modules.payroll.models import PositionCost, PositionCostHistory, PositionCostVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create_user(username="mapping-admin", is_superuser=True)


UNSET = object()


def position(code="A", name="标注", company=UNSET, status="ACTIVE"):
    if company is UNSET:
        company, _ = Organization.objects.get_or_create(
            organization_code="default-company",
            defaults={"organization_name": "Default", "organization_type": "COMPANY"},
        )
    return Position.objects.create(
        position_code=code, position_name=name, company=company, status=status
    )


def cost(name="标注", month=1, amount="80", **kwargs):
    return PositionCostVersion.objects.create(
        position_name=name,
        effective_month=date(2026, month, 1),
        daily_cost=Decimal(amount) if amount is not None else None,
        source_reference="original.csv",
        **kwargs,
    )


def test_mapping_preview_preserves_values_and_apply_is_idempotent(admin):
    selected = position()
    row = cost()
    before_mapping = services.resolve_position_cost(
        position_id=selected.pk, company_id=selected.company_id, business_month=date(2026, 2, 1)
    )
    assert before_mapping.status == "missing"
    assert before_mapping.reason == "mapping_required"
    with pytest.raises(TypeError):
        services.resolve_position_cost(position_name="标注", business_month=date(2026, 2, 1))
    preview = services.preview_position_cost_mapping(actor=admin)
    row.refresh_from_db()
    assert row.position_id is None
    assert preview["mappings"] == [{"row_id": row.pk, "position_id": selected.pk}]
    assert preview["anomalies"] == []
    assert not BusinessOperation.objects.exists()
    applied = services.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])
    assert applied["mapped_count"] == 1
    row.refresh_from_db()
    assert (
        row.position_id,
        row.position_name,
        row.daily_cost,
        row.source_reference,
        row.version,
    ) == (selected.pk, "标注", Decimal("80"), "original.csv", 2)
    resolved = services.resolve_position_cost(
        position_id=selected.pk, company_id=selected.company_id, business_month=date(2026, 2, 1)
    )
    assert resolved.status == "available"
    assert resolved.effective_month == date(2026, 1, 1)
    assert resolved.daily_cost == Decimal("80")
    assert resolved.hourly_cost == Decimal("10")
    audit = BusinessOperation.objects.get(action="position_cost_mapping.applied")
    assert audit.actor_id == admin.pk
    assert set(audit.after) == {"mapped_count", "anomaly_count", "digest"}
    again = services.preview_position_cost_mapping(actor=admin)
    assert (
        services.apply_position_cost_mapping(actor=admin, preview_digest=again["digest"])[
            "mapped_count"
        ]
        == 0
    )
    assert BusinessOperation.objects.count() == 1


def test_duplicates_across_companies_and_inactive_history_are_not_guessed(admin):
    companies = [
        Organization.objects.create(
            organization_code=str(i), organization_name=str(i), organization_type="COMPANY"
        )
        for i in range(2)
    ]
    first = position("A", company=companies[0])
    second = position("B", company=companies[1], status="INACTIVE")
    ambiguous = cost()
    unmatched = cost("unknown")
    inactive = position("C", "history", status="INACTIVE")
    historical = cost("history")
    preview = services.preview_position_cost_mapping(actor=admin)
    assert preview["mappings"] == [{"row_id": historical.pk, "position_id": inactive.pk}]
    assert preview["anomalies"] == [
        {
            "row_id": ambiguous.pk,
            "reason": "ambiguous_position",
            "candidate_ids": [first.pk, second.pk],
        },
        {"row_id": unmatched.pk, "reason": "no_position", "candidate_ids": []},
    ]
    services.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])
    ambiguous.refresh_from_db()
    assert ambiguous.position_id is None


@pytest.mark.parametrize("change", ["catalogue", "amount", "deleted", "new_row"])
def test_stale_preview_rejected_before_any_mapping(admin, change):
    selected = position()
    row = cost()
    preview = services.preview_position_cost_mapping(actor=admin)
    if change == "catalogue":
        Position.objects.filter(pk=selected.pk).update(position_name="renamed")
    elif change == "amount":
        PositionCostVersion.objects.filter(pk=row.pk).update(daily_cost=90)
    elif change == "deleted":
        PositionCostVersion.objects.filter(pk=row.pk).update(deleted_at=timezone.now())
    else:
        cost(month=2)
    with pytest.raises(ValueError, match="preview"):
        services.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])
    row.refresh_from_db()
    assert row.position_id is None
    assert not BusinessOperation.objects.exists()


def test_unique_candidate_without_company_remains_an_explicit_anomaly(admin):
    selected = position(company=None)
    row = cost()
    preview = services.preview_position_cost_mapping(actor=admin)
    assert preview["mappings"] == []
    assert preview["anomalies"] == [
        {"row_id": row.pk, "reason": "position_company_missing", "candidate_ids": [selected.pk]}
    ]


def test_id_read_requires_real_company_ownership_even_for_previously_mapped_rows():
    selected = position(company=None)
    cost("mapped", position=selected, month=2)
    assert (
        services.resolve_position_cost(
            position_id=selected.pk, company_id=None, business_month=date(2026, 3, 1)
        ).reason
        == "position_company_missing"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"is_active": False},
        {"is_superuser": False},
        {"is_integration_principal": True, "is_superuser": False, "password": "!"},
    ],
)
def test_mapping_rechecks_actor(admin, change):
    preview = services.preview_position_cost_mapping(actor=admin)
    User.objects.filter(pk=admin.pk).update(**change)
    with pytest.raises(PermissionDenied):
        services.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])


def test_mapping_audit_failure_rolls_back(admin, monkeypatch):
    selected = position()
    row = cost()
    preview = services.preview_position_cost_mapping(actor=admin)

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        "modules.payroll.use_cases.position_cost_mapping.record_business_operation", fail
    )
    with pytest.raises(RuntimeError):
        services.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])
    assert selected.pk
    row.refresh_from_db()
    assert row.position_id is None and row.version == 1


def test_id_reads_survive_rename_inactive_and_preserve_missing_zero_and_deleted():
    selected = position(status="INACTIVE")
    cost(position=selected)
    missing = cost(month=3, amount=None, position=selected)
    zero = cost(month=5, amount="0", position=selected)
    cost(month=12, amount="999", position=selected)
    selected.position_name = "renamed"
    selected.save(update_fields=["position_name"])

    def resolve(month):
        return services.resolve_position_cost(
            position_id=selected.pk,
            company_id=selected.company_id,
            business_month=date(2026, month, 18),
        )

    assert resolve(2).daily_cost == Decimal("80")
    assert resolve(4).reason == "missing_standard"
    assert resolve(6).daily_cost == 0 and resolve(6).status == "available"
    zero.deleted_at = timezone.now()
    zero.save(update_fields=["deleted_at"])
    assert resolve(6).reason == "missing_standard"
    missing.deleted_at = timezone.now()
    missing.save(update_fields=["deleted_at"])
    assert resolve(6).daily_cost == Decimal("80")
    assert resolve(11).daily_cost == Decimal("80")


def test_id_reads_never_fallback_to_company_peer_or_legacy_json():
    company = Organization.objects.create(
        organization_code="CO", organization_name="CO", organization_type="COMPANY"
    )
    selected = position(company=company)
    peer = position("B")
    cost(position=peer)
    PositionCost.objects.create(details={"position_name": "标注", "daily_cost": 99})
    PositionCostHistory.objects.create(details={"position_name": "标注", "daily_cost": 99})
    assert (
        services.resolve_position_cost(
            position_id=selected.pk, company_id=company.pk, business_month=date(2026, 2, 1)
        ).reason
        == "no_standard"
    )
    assert (
        services.resolve_position_cost(
            position_id=peer.pk, company_id=company.pk, business_month=date(2026, 2, 1)
        ).reason
        == "position_company_mismatch"
    )


def test_unmapped_active_boundary_blocks_id_read_without_silent_rate_loss():
    selected = position()
    cost(position=selected)
    cost(month=3, amount="120")
    assert (
        services.resolve_position_cost(
            position_id=selected.pk, company_id=selected.company_id, business_month=date(2026, 4, 1)
        ).reason
        == "mapping_required"
    )
    assert (
        services.resolve_position_cost(
            position_id=selected.pk, company_id=selected.company_id, business_month=date(2026, 2, 1)
        ).daily_cost
        == 80
    )


def test_database_uniqueness_and_protected_history():
    selected = position()
    row = cost(position=selected)
    with pytest.raises(IntegrityError), transaction.atomic():
        cost("renamed", position=selected)
    row.deleted_at = timezone.now()
    row.save(update_fields=["deleted_at"])
    replacement = cost(position=selected, restores=row)
    assert replacement.pk != row.pk
    with pytest.raises(ProtectedError):
        selected.delete()
    with pytest.raises(ProtectedError):
        row.delete()
    cost("unmapped")
    with pytest.raises(IntegrityError), transaction.atomic():
        cost("unmapped")


def test_hr_projection_adds_real_position_identity():
    selected = position()
    person = Person.objects.create(employee_no="mapping-person", name="person", position=selected)
    projection = operating_position_projection([person.pk])[person.pk]
    assert projection["position_id"] == selected.pk
    assert projection["position_name"] == "标注"


def test_mapping_command_is_preview_by_default_and_requires_digest(admin):
    position()
    row = cost()
    output = StringIO()
    call_command("map_position_costs", actor_id=admin.pk, stdout=output)
    assert "digest=" in output.getvalue() and "80.00" not in output.getvalue()
    row.refresh_from_db()
    assert row.position_id is None
    with pytest.raises(CommandError):
        call_command("map_position_costs", actor_id=admin.pk, apply=True)
    preview = services.preview_position_cost_mapping(actor=admin)
    call_command(
        "map_position_costs",
        actor_id=admin.pk,
        apply=True,
        preview_digest=preview["digest"],
        stdout=StringIO(),
    )
    row.refresh_from_db()
    assert row.position_id is not None
