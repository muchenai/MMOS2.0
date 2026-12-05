"""Position cost history is append-only and missing is never zero."""

from datetime import date
from decimal import Decimal
from io import StringIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction

from modules.iam.models import User
from modules.payroll import services

HEADER = "生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n"


def csv(*rows):
    return HEADER + "\n".join(rows) + "\n"


@pytest.fixture
def admin(db):
    from modules.organization.models import Organization, Position

    company = Organization.objects.create(
        organization_code="cost-versions",
        organization_name="cost-versions",
        organization_type="COMPANY",
    )
    for name in ("A", "B", "C", "D"):
        Position.objects.create(position_code="cost-" + name, position_name=name, company=company)
    return User.objects.create_user(username="cost-admin", is_superuser=True)


def test_csv_preserves_exact_name_and_hourly_precision():
    rows = services.parse_position_cost_csv(csv("2026-07,标注（A）,182.73,22.84"))
    assert rows[0].position_name == "标注（A）"
    assert rows[0].daily_cost == Decimal("182.73")


@pytest.mark.parametrize(
    "row",
    [
        "2026-7,A,1,",
        "2026-13,A,1,",
        "0000-01,A,1,",
        "2026-01,,1,",
        "2026-01,A,-1,",
        "2026-01,A,NaN,",
        "2026-01,A,Infinity,",
        "2026-01,A,1.001,",
        "2026-01,A,10000000000000000,",
        "2026-01,A,182.73,22.85",
        "2026-01,A,1,NaN",
    ],
)
def test_invalid_csv_rejected(row):
    with pytest.raises(ValueError):
        services.parse_position_cost_csv(csv(row))


def test_duplicate_keys_rejected():
    with pytest.raises(ValueError):
        services.parse_position_cost_csv(csv("2026-07,A,1,", "2026-07,A,1,"))


@pytest.mark.django_db
def test_preview_apply_and_idempotency(admin):
    from modules.payroll.models import PositionCostVersion

    payload = csv("2026-07,A,182.73,22.84", "2026-09,A,200,25", "2026-10,B,,0")
    preview = services.import_position_cost_csv(actor=admin, content=payload)
    assert preview.created_count == 3 and preview.preview
    assert PositionCostVersion.objects.count() == 0
    result = services.import_position_cost_csv(actor=admin, content=payload, apply=True)
    assert result.created_count == 3 and not result.preview
    assert (
        services.import_position_cost_csv(actor=admin, content=payload, apply=True).unchanged_count
        == 3
    )
    assert PositionCostVersion.objects.count() == 3
    with pytest.raises(ValueError):
        services.import_position_cost_csv(
            actor=admin, content=csv("2026-08,C,10,", "2026-07,A,183,"), apply=True
        )
    assert not PositionCostVersion.objects.filter(position_name="C").exists()


@pytest.mark.django_db
def test_effective_month_missing_and_hourly(admin):
    from modules.organization.models import Position

    services.import_position_cost_csv(
        actor=admin,
        content=csv("2025-07,A,182.73,22.84", "2025-09,A,200,25", "2025-11,A,,0", "2025-12,B,0,0"),
        apply=True,
    )
    positions = {
        pos.position_name: pos for pos in Position.objects.filter(position_name__in=("A", "B", "C"))
    }

    def resolve(name, business_month):
        pos = positions[name]
        return services.resolve_position_cost(
            position_id=pos.pk, company_id=pos.company_id, business_month=business_month
        )

    assert resolve("A", date(2025, 6, 30)).reason == "no_standard"
    for month in (7, 8):
        result = resolve("A", date(2025, month, 25))
        assert result.daily_cost == Decimal("182.73")
        assert result.hourly_cost == Decimal("22.84125")
        assert result.effective_month == date(2025, 7, 1)
    for month in (9, 10):
        assert resolve("A", date(2025, month, 1)).daily_cost == 200
    assert resolve("A", date(2026, 1, 1)).reason == "missing_standard"
    assert resolve("B", date(2026, 1, 1)).status == "available"
    assert resolve("B", date(2026, 1, 1)).daily_cost == 0
    assert resolve("C", date(2026, 1, 1)).reason == "no_standard"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        {"is_superuser": False},
        {"is_active": False},
        {"is_integration_principal": True, "is_superuser": False, "password": "!"},
    ],
)
def test_actor_is_freshly_authorized(admin, change):
    User.objects.filter(pk=admin.pk).update(**change)
    with pytest.raises(PermissionDenied):
        services.import_position_cost_csv(actor=admin, content=csv("2026-07,A,1,"), apply=True)


@pytest.mark.django_db
def test_anonymous_rejected():
    with pytest.raises(PermissionDenied):
        services.import_position_cost_csv(actor=None, content=csv("2026-07,A,1,"), apply=True)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes", [{"effective_month": date(2026, 1, 2)}, {"daily_cost": Decimal("-1")}]
)
def test_database_constraints(changes):
    from modules.payroll.models import PositionCostVersion

    with pytest.raises(IntegrityError), transaction.atomic():
        PositionCostVersion.objects.create(
            **(dict(position_name="A", effective_month=date(2026, 1, 1), daily_cost=1) | changes)
        )


@pytest.mark.django_db
def test_database_unique():
    from modules.payroll.models import PositionCostVersion

    values = dict(position_name="A", effective_month=date(2026, 1, 1), daily_cost=1)
    PositionCostVersion.objects.create(**values)
    with pytest.raises(IntegrityError), transaction.atomic():
        PositionCostVersion.objects.create(**values)


@pytest.mark.django_db
def test_command_default_preview_and_apply_guard(admin, tmp_path):
    from modules.payroll.models import PositionCostVersion

    path = tmp_path / "input.csv"
    path.write_text(csv("2026-07,A,182.73,22.84"), encoding="utf-8")
    out = StringIO()
    call_command("import_position_costs", str(path), actor_id=admin.pk, stdout=out)
    assert not PositionCostVersion.objects.exists()
    assert "182.73" not in out.getvalue()
    with pytest.raises(CommandError):
        call_command("import_position_costs", str(path), apply=True)
    call_command("import_position_costs", str(path), apply=True, actor_id=admin.pk, stdout=out)
    assert PositionCostVersion.objects.count() == 1


@pytest.mark.django_db
def test_preview_and_noop_do_not_write_audit(admin):
    from modules.audit.models import BusinessOperation

    payload = csv("2026-07,A,1,")
    baseline = BusinessOperation.objects.count()
    services.import_position_cost_csv(actor=admin, content=payload)
    assert BusinessOperation.objects.count() == baseline
    services.import_position_cost_csv(actor=admin, content=payload, apply=True)
    audit = BusinessOperation.objects.get(action="position_cost_batch.applied")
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
    assert audit.actor_id == admin.pk
    services.import_position_cost_csv(actor=admin, content=payload, apply=True)
    assert BusinessOperation.objects.count() == baseline + 1


@pytest.mark.django_db
def test_audit_failure_rolls_back_import(admin, monkeypatch):
    from modules.payroll.models import PositionCostVersion

    def fail(**kwargs):
        raise ValueError("audit unavailable")

    monkeypatch.setattr(
        "modules.payroll.use_cases.position_cost_commands.record_business_operation", fail
    )
    with pytest.raises(ValueError):
        services.import_position_cost_csv(actor=admin, content=csv("2026-07,A,1,"), apply=True)
    assert not PositionCostVersion.objects.exists()


@pytest.mark.django_db
def test_full_precision_ignores_ambient_decimal_context(admin):
    from decimal import Inexact, Rounded, localcontext

    from modules.organization.models import Position

    pos_a = Position.objects.get(position_name="A")
    with localcontext() as context:
        context.prec = 3
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        services.import_position_cost_csv(
            actor=admin,
            content=csv("2026-07,A,9999999999999999.99,1250000000000000.00"),
            apply=True,
        )
        result = services.resolve_position_cost(
            position_id=pos_a.pk, company_id=pos_a.company_id, business_month=date(2026, 8, 1)
        )
        assert result.hourly_cost == Decimal("1249999999999999.99875")
        services.parse_position_cost_csv(csv("2026-07,B,182.73,22.84"))


def test_malformed_csv_header_is_validation_error():
    with pytest.raises(ValueError):
        services.parse_position_cost_csv('"unterminated header')


@pytest.mark.django_db
def test_omitted_positions_continue_and_invalid_payload_never_partially_writes(admin):
    from modules.audit.models import BusinessOperation
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    pos_a = Position.objects.get(position_name="A")
    services.import_position_cost_csv(
        actor=admin, content=csv("2025-12,A,182.73,22.84"), apply=True
    )
    services.import_position_cost_csv(actor=admin, content=csv("2026-01,B,10,1.25"), apply=True)
    assert services.resolve_position_cost(
        position_id=pos_a.pk, company_id=pos_a.company_id, business_month=date(2026, 2, 28)
    ).daily_cost == Decimal("182.73")
    baseline = BusinessOperation.objects.count()
    with pytest.raises(ValueError):
        services.import_position_cost_csv(
            actor=admin, content=csv("2026-02,C,1,", "2026-02,D,NaN,"), apply=True
        )
    assert PositionCostVersion.objects.count() == 2
    assert BusinessOperation.objects.count() == baseline


@pytest.mark.parametrize(
    "payload", [HEADER, HEADER + "2026-07,A,1\n", HEADER + "2026-07,A,1,,extra\n"]
)
def test_empty_and_malformed_row_shapes_rejected(payload):
    with pytest.raises(ValueError):
        services.parse_position_cost_csv(payload)


def test_blank_cost_and_bom_are_supported_without_normalizing_name():
    rows = services.parse_position_cost_csv("\ufeff" + csv("2026-07, A（甲） , ,0"))
    assert rows[0].position_name == " A（甲） "
    assert rows[0].daily_cost is None
