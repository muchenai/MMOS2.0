"""薪资读取合同签约主体：优先 company_id / 签约主体配置，旧合同回退文本（P1-06 / WP 1.3）。"""

from datetime import date

import pytest

from modules.hr import services as hr
from modules.hr.models import ContractSigningEntityConfig, EmploymentContract, Person
from modules.organization.models import Organization

START, END = date(2026, 12, 1), date(2026, 12, 31)


def company(code, name, *, signing_config=False):
    org = Organization.objects.create(
        organization_code=code, organization_name=name, organization_type="COMPANY"
    )
    config = (
        ContractSigningEntityConfig.objects.create(
            company=org, fadada_corp_open_id=f"corp-{code}", default_seal_id="seal-1"
        )
        if signing_config
        else None
    )
    return org, config


def person(name="合成员工"):
    return Person.objects.create(name=name)


def signed_main(owner, starts_on="2026-12-05", **details):
    return EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": owner.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "state": "signed",
            "signed_at": f"{starts_on}T10:00:00+08:00",
            "terms": {"starts_on": starts_on},
            **details,
        },
    )


def companies(people, **kwargs):
    return hr.payroll_latest_contract_companies(
        [item.pk for item in people], start=START, end=END, **kwargs
    )


@pytest.mark.django_db
def test_dispatched_contract_with_only_company_id_resolves_signing_company():
    org, _ = company("SYN-A", "合成甲公司")
    staff = person()
    signed_main(staff, company_id=org.pk)
    assert companies([staff]) == {
        staff.pk: {
            "starts_on": date(2026, 12, 5),
            "company_id": org.pk,
            "company_name": "合成甲公司",
        }
    }


@pytest.mark.django_db
def test_signing_entity_config_resolves_company_when_id_missing():
    org, config = company("SYN-B", "合成乙公司", signing_config=True)
    staff = person()
    signed_main(staff, signing_entity_config_id=config.pk)
    resolved = companies([staff])[staff.pk]
    assert (resolved["company_id"], resolved["company_name"]) == (org.pk, "合成乙公司")


@pytest.mark.django_db
def test_company_id_wins_over_text_but_corrected_text_wins_over_original_id():
    first, _ = company("SYN-C", "合成丙公司")
    second, _ = company("SYN-D", "合成丁公司")
    stale_text, corrected = person("文本过期"), person("台账更正")
    signed_main(stale_text, company_id=first.pk, signing_company="合成丁公司")
    signed_main(corrected, company_id=first.pk, ledger_correction={"affiliation": "合成丁公司"})
    resolved = companies([stale_text, corrected])
    assert resolved[stale_text.pk]["company_id"] == first.pk
    assert (resolved[corrected.pk]["company_id"], resolved[corrected.pk]["company_name"]) == (
        second.pk,
        "合成丁公司",
    )


@pytest.mark.django_db
def test_same_company_by_id_and_exact_name_is_one_subject_but_two_companies_conflict():
    first, _ = company("SYN-E", "合成戊公司")
    second, _ = company("SYN-F", "合成己公司")
    same, conflicting = person("同一主体"), person("两个主体")
    signed_main(same, company_id=first.pk)
    signed_main(same, signing_company="合成戊公司")
    signed_main(conflicting, company_id=first.pk)
    signed_main(conflicting, company_id=second.pk)

    resolved = companies([same, conflicting], include_conflicts=True)
    assert resolved[same.pk]["company_id"] == first.pk
    assert resolved[conflicting.pk] == {
        "starts_on": date(2026, 12, 5),
        "company_id": None,
        "company_name": None,
    }
    assert conflicting.pk not in companies([conflicting])


@pytest.mark.django_db
def test_legacy_text_without_matching_company_is_kept_and_never_fuzzy_matched():
    company("SYN-G", "合成庚公司")
    staff = person()
    signed_main(staff, signing_company="合成庚")
    assert companies([staff])[staff.pk] == {
        "starts_on": date(2026, 12, 5),
        "company_id": None,
        "company_name": "合成庚",
    }


@pytest.mark.django_db
def test_duplicate_company_names_are_not_used_for_name_lookup():
    company("SYN-H", "合成同名公司")
    company("SYN-I", "合成同名公司")
    staff = person()
    signed_main(staff, signing_company="合成同名公司")
    resolved = companies([staff])[staff.pk]
    assert (resolved["company_id"], resolved["company_name"]) == (None, "合成同名公司")
