"""User-supplied July–October schedule can be backfilled without repricing history."""

from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from modules.iam.models import User
from modules.payroll import services
from modules.payroll.models import PositionCostVersion

MANIFEST = (
    Path(__file__).resolve().parents[3]
    / "docs/superpowers/specs/2026-10-26-operating-position-cost-history.csv"
)

pytestmark = pytest.mark.django_db


def create_manifest_positions():
    from modules.organization.models import Organization, Position

    company = Organization.objects.create(
        organization_code="manifest", organization_name="manifest", organization_type="COMPANY"
    )
    names = sorted(
        {
            row.position_name
            for row in services.parse_position_cost_csv(MANIFEST.read_text(encoding="utf-8"))
        }
    )
    Position.objects.bulk_create(
        [
            Position(position_code=f"manifest-{index}", position_name=name, company=company)
            for index, name in enumerate(names)
        ]
    )


def test_user_history_preserves_latest_missing_and_continuing_roles():
    create_manifest_positions()
    actor = User.objects.create_user(username="cost-manifest-admin", is_superuser=True)
    content = MANIFEST.read_text(encoding="utf-8")
    parsed = services.parse_position_cost_csv(content)
    assert Counter(row.effective_month.month for row in parsed) == {7: 19, 8: 16, 9: 16, 10: 14}
    assert sum(row.daily_cost is None for row in parsed) == 2
    assert services.import_position_cost_csv(actor=actor, content=content).created_count == 65
    assert not PositionCostVersion.objects.exists()
    assert (
        services.import_position_cost_csv(actor=actor, content=content, apply=True).created_count
        == 65
    )
    assert (
        services.import_position_cost_csv(actor=actor, content=content, apply=True).unchanged_count
        == 65
    )

    for month, daily in ((7, "404.11"), (8, "404.11"), (9, "531.27"), (10, "531.27")):
        resolved = services.resolve_position_cost(
            position_name="项目经理", business_month=date(2026, month, 15)
        )
        assert resolved.daily_cost == Decimal(daily)
    latest = services.resolve_position_cost(
        position_name="AI训练与评测专员(线上实习生)", business_month=date(2026, 11, 1)
    )
    assert latest.hourly_cost == Decimal("22.84125")
    assert latest.effective_month == date(2026, 10, 1)
    assert (
        services.resolve_position_cost(
            position_name="德阳实习生（本科）", business_month=date(2026, 10, 1)
        ).reason
        == "missing_standard"
    )
    continuing = services.resolve_position_cost(
        position_name="晨星计划全职", business_month=date(2026, 10, 1)
    )
    assert continuing.daily_cost == Decimal("298.37")
    assert continuing.effective_month == date(2026, 7, 1)
    assert (
        services.resolve_position_cost(
            position_name="项目经理", business_month=date(2026, 6, 30)
        ).reason
        == "no_standard"
    )


def test_historical_backfill_after_current_import_keeps_current_rates():
    create_manifest_positions()
    actor = User.objects.create_user(username="cost-backfill-admin", is_superuser=True)
    header, *lines = MANIFEST.read_text(encoding="utf-8").splitlines()
    current = "\n".join([header, *(line for line in lines if line.startswith("2026-10,"))])
    historical = "\n".join([header, *(line for line in lines if not line.startswith("2026-10,"))])
    assert (
        services.import_position_cost_csv(actor=actor, content=current, apply=True).created_count
        == 14
    )
    assert (
        services.import_position_cost_csv(actor=actor, content=historical, apply=True).created_count
        == 51
    )
    assert PositionCostVersion.objects.count() == 65
    assert services.resolve_position_cost(
        position_name="项目经理", business_month=date(2026, 10, 1)
    ).daily_cost == Decimal("531.27")
    assert services.resolve_position_cost(
        position_name="项目经理", business_month=date(2026, 8, 1)
    ).daily_cost == Decimal("404.11")
