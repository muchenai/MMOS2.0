"""覆盖规则与稳岗月标准额各自只有一个来源（WP 1.1 / P1-19，WP 1.11 / P1-18）。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from ninja.errors import HttpError

from modules.iam.models import User
from modules.payroll.models import CoverageRuleConfig, PayrollSubsidyPolicyConfig
from modules.payroll.use_cases.coverage_common import policy
from modules.payroll.use_cases.monthly_salary_formulas import prorated_allowance
from modules.payroll.use_cases.monthly_salary_trial import _retention
from modules.payroll.use_cases.salary_employment import retention_standard_amount

DECEMBER = date(2026, 12, 1)
JANUARY = date(2027, 1, 1)


def rule(version, entity_id=1):
    return {
        "version": version,
        "source_ref": f"synthetic-{version}",
        "source_entities": {f"payroll:{entity_id}": entity_id},
    }


def publish(kind, month, version):
    actor, _ = User.objects.get_or_create(username="coverage-rule-admin")
    return CoverageRuleConfig.objects.create(
        kind=kind,
        effective_from_month=month,
        version_label=version,
        source_ref=f"published-{version}",
        config_json={"source_entities": {"payroll:2": 2}},
        updated_by=actor,
    )


@pytest.fixture
def environment_rules(settings):
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {
        "months": {"2026-12": {"FUND": rule("env-v1"), "LIABILITY": rule("env-v1")}}
    }


@pytest.mark.django_db
def test_published_rule_wins_over_environment_for_the_same_month(environment_rules):
    publish("FUND", DECEMBER, "published-v2")
    resolved = policy("FUND", DECEMBER)
    assert (resolved["version"], resolved["source_ref"]) == (
        "published-v2",
        "published-published-v2",
    )
    # 未发布规则的保障类型仍可由环境变量初始化。
    assert policy("LIABILITY", DECEMBER)["version"] == "env-v1"


@pytest.mark.django_db
def test_environment_initialises_months_not_covered_by_published_rules(environment_rules):
    publish("FUND", JANUARY, "published-2027")
    assert policy("FUND", DECEMBER)["version"] == "env-v1"
    assert policy("FUND", JANUARY)["version"] == "published-2027"


@pytest.mark.django_db
def test_missing_rule_is_still_a_conflict(settings):
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {}
    with pytest.raises(HttpError) as error:
        policy("FUND", DECEMBER)
    assert error.value.status_code == 409


RETENTION = PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY


@pytest.mark.django_db
def test_retention_standard_follows_the_policy_effective_month():
    # 迁移预置的默认稳岗策略（500 元、未设生效月）对所有月份生效。
    assert retention_standard_amount(DECEMBER) == Decimal("500.00")
    PayrollSubsidyPolicyConfig.objects.update_or_create(
        policy_key=RETENTION,
        defaults={
            "monthly_amount": Decimal("600.00"),
            "threshold_days": Decimal("50.00"),
            "effective_from_month": JANUARY,
        },
    )
    assert retention_standard_amount(DECEMBER) == Decimal("500.00")
    assert retention_standard_amount(date(2027, 1, 15)) == Decimal("600.00")


@pytest.mark.django_db
def test_retention_standard_defaults_to_500_without_a_policy_row():
    PayrollSubsidyPolicyConfig.objects.filter(policy_key=RETENTION).delete()
    assert retention_standard_amount(JANUARY) == Decimal("500.00")


def test_proration_uses_the_given_standard_and_keeps_the_default_precision():
    default = prorated_allowance(eligible=True, required_days=22, paid_days=11)
    stored = prorated_allowance(
        eligible=True, required_days=22, paid_days=11, monthly_amount=Decimal("500.00")
    )
    assert str(default) == str(stored) == "250"
    assert prorated_allowance(
        eligible=True, required_days=20, paid_days=10, monthly_amount=Decimal("600.00")
    ) == Decimal(300)


def eligible_profile(amount):
    return SimpleNamespace(
        retention_subsidy_effective_month=DECEMBER,
        retention_subsidy_cancelled_month=None,
        retention_subsidy_active=True,
        retention_subsidy_amount=Decimal(amount),
    )


def test_trial_retention_uses_the_month_policy_instead_of_a_fixed_500():
    values = {"L": Decimal(20), "O": Decimal(10)}
    issues = []
    amount = _retention(
        eligible_profile("600.00"), [], "INTERN", JANUARY, True, values, issues, Decimal("600.00")
    )
    assert amount == Decimal(300)
    assert issues == []

    stale = _retention(
        eligible_profile("600.00"), [], "INTERN", JANUARY, True, values, issues, Decimal("500.00")
    )
    assert stale is None
    assert issues == ["稳岗档案标准与月薪折算规则不一致，须核对。"]
