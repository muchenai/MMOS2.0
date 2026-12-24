"""Certificate recipient check when the HR bot app is (or is not) the login app.

Login identities exist only for the login app. When HR is a separate Feishu app, the bot's
receive id must come from the HR-app person mapping; the login identity only proves the
account is bound, active and matches the employee number.
"""

from types import SimpleNamespace

import pytest

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, User, UserPersonLink
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, FeishuTenant
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db

LOGIN, HR, TENANT = "cli_login_cert", "cli_hr_cert", "tenant-cert"


@pytest.fixture
def world(settings):
    settings.FEISHU_CLIENT_ID = LOGIN
    settings.FEISHU_HR_APP_ID = HR
    settings.FEISHU_HR_APP_SECRET = "hr-cert-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]
    company = Organization.objects.create(
        organization_code="CERT-CO",
        organization_name="证明公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    tenant = FeishuTenant.objects.create(tenant_key=TENANT, name="证明租户", status="ACTIVE")
    return SimpleNamespace(company=company, tenant=tenant)


def _person(world, employee_no):
    person = Person.objects.create(
        employee_no=employee_no,
        name="证明员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=world.company,
    )
    account = User.objects.create(username=f"cert-{employee_no}")
    UserPersonLink.objects.create(user=account, person=person, created_by=account)
    return person, account


def _identity(account, app_id, open_id, employee_no, **extra):
    return FeishuIdentity.objects.create(
        user=account,
        app_id=app_id,
        tenant_key=TENANT,
        open_id=open_id,
        employee_no=employee_no,
        **extra,
    )


def _hr_mapping(world, person, open_id, **ids):
    return FeishuPersonMapping.objects.create(
        app_id=HR,
        tenant=world.tenant,
        person=person,
        open_id=open_id,
        employee_no_snapshot=person.employee_no,
        **ids,
    )


def _verify(person):
    return services.verify_unique_active_hr_feishu_recipient(person.pk)


def test_split_apps_push_to_the_hr_mapping_user_id(world):
    person, account = _person(world, "C001")
    _identity(account, LOGIN, "ou_login_1", "C001", feishu_user_id="u_1")
    _hr_mapping(world, person, "ou_hr_1", user_id="u_1")

    result = _verify(person)

    assert result["ok"] is True, result
    assert (result["app_id"], result["receive_id_type"], result["receive_id"]) == (
        HR,
        "user_id",
        "u_1",
    )


def test_split_apps_fall_back_to_the_hr_open_id_never_the_login_open_id(world):
    person, account = _person(world, "C002")
    _identity(account, LOGIN, "ou_login_2", "C002")
    _hr_mapping(world, person, "ou_hr_2")

    result = _verify(person)

    assert result["ok"] is True, result
    assert (result["receive_id_type"], result["receive_id"]) == ("open_id", "ou_hr_2")


def test_split_apps_require_an_hr_mapping(world):
    person, account = _person(world, "C003")
    _identity(account, LOGIN, "ou_login_3", "C003", feishu_user_id="u_3")

    result = _verify(person)

    assert (result["ok"], result["error_code"]) == (False, "FEISHU_MAPPING_MISSING")
    assert result["receive_id"] == ""


@pytest.mark.parametrize(
    ("identity", "code"),
    [(None, "FEISHU_ACCOUNT_UNACTIVATED"), (False, "FEISHU_ACCOUNT_DISABLED")],
)
def test_split_apps_still_require_an_active_login_identity(world, identity, code):
    person, account = _person(world, "C004")
    if identity is not None:
        _identity(account, LOGIN, "ou_login_4", "C004", is_active=identity)
    _hr_mapping(world, person, "ou_hr_4", user_id="u_4")

    assert _verify(person)["error_code"] == code


def test_split_apps_cross_check_the_tenant_stable_user_id(world):
    person, account = _person(world, "C005")
    _identity(account, LOGIN, "ou_login_5", "C005", feishu_user_id="u_5")
    _hr_mapping(world, person, "ou_hr_5", user_id="u_someone_else")

    assert _verify(person)["error_code"] == "FEISHU_IDENTITY_MISMATCH"


def test_split_apps_block_a_user_id_shared_with_another_login(world):
    person, account = _person(world, "C006")
    _identity(account, LOGIN, "ou_login_6", "C006", feishu_user_id="u_6")
    _hr_mapping(world, person, "ou_hr_6", user_id="u_6")
    other = User.objects.create(username="cert-other-login")
    _identity(other, LOGIN, "ou_login_other", "C099", feishu_user_id="u_6")

    assert _verify(person)["error_code"] == "FEISHU_ACCOUNT_SHARED"


def test_split_apps_never_take_the_receive_user_id_from_the_login_identity(world):
    person, account = _person(world, "C008")
    _identity(account, LOGIN, "ou_login_8", "C008", feishu_user_id="u_login_8")
    _hr_mapping(world, person, "ou_hr_8")

    result = _verify(person)

    assert result["ok"] is True, result
    assert (result["receive_id_type"], result["receive_id"]) == ("open_id", "ou_hr_8")


def test_split_apps_require_identity_and_mapping_in_the_same_tenant(world, settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT, "tenant-cert-b"]
    person, account = _person(world, "C009")
    FeishuIdentity.objects.create(
        user=account,
        app_id=LOGIN,
        tenant_key="tenant-cert-b",
        open_id="ou_login_9",
        employee_no="C009",
        feishu_user_id="u_9",
    )
    _hr_mapping(world, person, "ou_hr_9", user_id="u_9")

    assert _verify(person)["error_code"] == "FEISHU_IDENTITY_MISMATCH"


def test_split_apps_block_a_user_id_mapped_to_another_person_in_the_login_app(world):
    person, account = _person(world, "C010")
    _identity(account, LOGIN, "ou_login_10", "C010", feishu_user_id="u_10")
    _hr_mapping(world, person, "ou_hr_10", user_id="u_10")
    other = Person.objects.create(
        employee_no="C011",
        name="另一员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=world.company,
    )
    FeishuPersonMapping.objects.create(
        app_id=LOGIN,
        tenant=world.tenant,
        person=other,
        open_id="ou_login_11",
        user_id="u_10",
        employee_no_snapshot="C011",
    )

    assert _verify(person)["error_code"] == "FEISHU_ACCOUNT_SHARED"


def test_split_apps_still_block_a_shared_login_user_id_when_the_mapping_has_none(world):
    person, account = _person(world, "C014")
    _identity(account, LOGIN, "ou_login_14", "C014", feishu_user_id="u_14")
    _hr_mapping(world, person, "ou_hr_14")
    other = User.objects.create(username="cert-other-14")
    _identity(other, LOGIN, "ou_login_other_14", "C098", feishu_user_id="u_14")

    assert _verify(person)["error_code"] == "FEISHU_ACCOUNT_SHARED"


def test_split_apps_ignore_the_same_user_id_in_another_tenant(world, settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT, "tenant-cert-b"]
    person, account = _person(world, "C013")
    _identity(account, LOGIN, "ou_login_13", "C013", feishu_user_id="u_13")
    _hr_mapping(world, person, "ou_hr_13", user_id="u_13")
    elsewhere = User.objects.create(username="cert-tenant-b-13")
    FeishuIdentity.objects.create(
        user=elsewhere,
        app_id=LOGIN,
        tenant_key="tenant-cert-b",
        open_id="ou_login_b_13",
        employee_no="B013",
        feishu_user_id="u_13",
    )

    result = _verify(person)

    assert result["ok"] is True, result
    assert result["receive_id"] == "u_13"


def test_empty_login_app_falls_back_to_same_app_rules(world, settings):
    settings.FEISHU_CLIENT_ID = ""
    person, account = _person(world, "C012")
    _identity(account, HR, "ou_hr_12", "C012")

    result = _verify(person)

    assert result["ok"] is True, result
    assert (result["receive_id_type"], result["receive_id"]) == ("open_id", "ou_hr_12")


def test_same_app_keeps_the_identity_as_recipient_and_compares_open_ids(world, settings):
    settings.FEISHU_CLIENT_ID = HR
    person, account = _person(world, "C007")
    _identity(account, HR, "ou_same_7", "C007")

    result = _verify(person)
    assert result["ok"] is True, result
    assert (result["receive_id_type"], result["receive_id"]) == ("open_id", "ou_same_7")

    _hr_mapping(world, person, "ou_other_7")
    assert _verify(person)["error_code"] == "FEISHU_IDENTITY_MISMATCH"
